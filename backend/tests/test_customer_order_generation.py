"""Readable input is enough to download; unresolved facts remain explicit."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

import openpyxl
import pytest

from app.api import customer_order as api
from app.schemas.customer_order import CustomerOrderImportPreviewOut
from app.services import customer_order_generation as generation
from app.services import customer_order_unified as unified
from app.services.customer_order_buzzbee import CustomerOrderWorkbookError, _encrypt_schedule, _decrypt_schedule
from test_customer_order_goliath import po, template
from test_customer_order_goliath_compact import pdf_page, compact, join


def workbook():
    book = openpyxl.Workbook()
    book.active.title = '人工原排期'
    book.active.append(['订单', '数量', '金额'])
    book.active.append(['OLD-001', 20, '=B2*4'])
    book.active['A2'].number_format = '@'
    book.active['A2'].comment = openpyxl.comments.Comment('业务人工维护', 'test')
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()


def arguments(**changes):
    args = dict(customer_code='goliath', factory_id='huadeng', received_date='2026-12-03',
        po_files=[('native.pdf', compact())], schedule_file_name='schedule.xlsx', schedule_content=template())
    args.update(changes)
    return args


def parsed_book(content):
    plain, _ = _decrypt_schedule(content) if not content.startswith(b'PK') else (content, False)
    return openpyxl.load_workbook(BytesIO(plain), data_only=False)


def test_all_unknown_readable_sources_generate_no_fake_rows():
    args = arguments(po_files=[('unknown.pdf', pdf_page([(50,50,'Unread mapped supplier fields')]))])
    before = sha256(args['schedule_content']).hexdigest()
    preview = api._create_mapped_customer_preview(**args)
    assert preview['summary']['total'] == 0 and preview['rows'] == []
    assert preview['generation_notice']['mode'] == 'pending'
    CustomerOrderImportPreviewOut.model_validate({**preview, 'preview_fingerprint': 'test'})
    output, name, resolved = api._export_mapped_customer_schedule(**args)
    assert name.endswith('.xlsx')
    assert api._preview_fingerprint(preview, args['received_date']) == api._preview_fingerprint(resolved, args['received_date'])
    book = parsed_book(output)
    assert {'本次识别结果', '待核对原文', '生成说明'} <= set(book.sheetnames)
    assert book['本次识别结果'].max_row == 1
    assert any('unknown.pdf' in str(c.value) for row in book['待核对原文'] for c in row)
    with ZipFile(BytesIO(args['schedule_content'])) as source, ZipFile(BytesIO(output)) as result:
        for part in source.namelist():
            if part not in {'xl/workbook.xml', 'xl/_rels/workbook.xml.rels', '[Content_Types].xml'}:
                assert source.read(part) == result.read(part)
    assert sha256(args['schedule_content']).hexdigest() == before


def test_unknown_schedule_retains_recognized_rows_without_guessing_mapping():
    args = arguments(schedule_content=workbook())
    preview = api._create_mapped_customer_preview(**args)
    assert len(preview['rows']) == 2
    assert preview['rows'][1]['unit_price_usd'] == '1.2345'
    assert preview['generation_notice']['mode'] == 'pending'
    CustomerOrderImportPreviewOut.model_validate({**preview, 'preview_fingerprint': 'test'})
    output, _, result = api._export_mapped_customer_schedule(**args)
    book = parsed_book(output)
    assert book['人工原排期']['C2'].value == '=B2*4'
    assert book['人工原排期']['A2'].comment.text == '业务人工维护'
    assert book['本次识别结果'].max_row == 3
    assert result['_generation_fallback']


def test_mixed_batch_keeps_success_and_reports_failed_file():
    args = arguments(po_files=[('good.pdf', po()), ('unknown.pdf', pdf_page([(50,50,'Unknown PO format')]))])
    preview = api._create_mapped_customer_preview(**args)
    assert len(preview['rows']) == 1
    assert preview['rows'][0]['product_no'] == '935373.002'
    assert preview['generation_notice']['unrecognized_file_count'] == 1
    output, _, resolved = api._export_mapped_customer_schedule(**args)
    book = parsed_book(output)
    assert '待核对原文' in book.sheetnames
    assert any('unknown.pdf' in str(c.value) for row in book['待核对原文'] for c in row)
    assert api._preview_fingerprint(preview, args['received_date']) == api._preview_fingerprint(resolved, args['received_date'])


def test_total_mismatch_and_unknown_page_keep_known_items():
    args = arguments(po_files=[('partial.pdf', join(compact(total='1.00'), compact(header=False, continuation=True,total='')))])
    preview = api._create_mapped_customer_preview(**args)
    assert len(preview['rows']) == 2
    assert preview['generation_notice']['mode'] == 'pending'
    output, _, resolved = api._export_mapped_customer_schedule(**args)
    book = parsed_book(output)
    assert '待核对资料' in book.sheetnames and '待核对原文' in book.sheetnames
    assert all(row['status'] != 'blocked' for row in resolved['rows'])


def test_writer_layout_failure_keeps_fingerprint_and_original_workbook(monkeypatch):
    args = arguments()
    preview = api._create_mapped_customer_preview(**args)
    def failure(**kwargs):
        raise CustomerOrderWorkbookError('三张表取消单边界不一致')
    monkeypatch.setattr(api, 'export_unified_customer_schedule', failure)
    output, filename, result = api._export_mapped_customer_schedule(**args)
    assert filename == 'schedule_识别结果待核对.xlsx'
    assert api._preview_fingerprint(preview, args['received_date']) == api._preview_fingerprint(result, args['received_date'])
    assert result['generation_notice']['mode'] == 'pending'
    book = parsed_book(output)
    assert book['本次识别结果'].max_row == 3
    assert any('边界不一致' in str(c.value) for row in book['生成说明'] for c in row)


@pytest.mark.parametrize('field,value', [('po_files',[('broken.pdf',b'not a pdf')]), ('schedule_content', b'broken xlsx')])
def test_actual_unreadable_files_still_stop(field, value):
    args = arguments(**{field: value})
    for function in (api._create_mapped_customer_preview, api._export_mapped_customer_schedule):
        with pytest.raises(generation.UnreadableOrderInput, match='无法读取'):
            function(**args)


def test_encrypted_readable_schedule_stays_encrypted_in_pending_copy():
    args = arguments(schedule_content=_encrypt_schedule(workbook()))
    output, _, preview = api._export_mapped_customer_schedule(**args)
    assert not output.startswith(b'PK') and preview['_schedule_encrypted']
    assert parsed_book(output)['人工原排期']['A2'].value == 'OLD-001'


def test_successful_native_export_preserves_source_workbook_encryption():
    args = arguments(schedule_content=_encrypt_schedule(template()))
    output, name, preview = api._export_mapped_customer_schedule(**args)
    assert not output.startswith(b'PK') and preview['_schedule_encrypted']
    assert not name.endswith('_识别结果待核对.xlsx')
    assert '本次识别结果' not in parsed_book(output).sheetnames


def test_readable_image_without_ocr_generates_review_copy():
    from PIL import Image
    stream = BytesIO()
    Image.new('RGB', (20,20), 'white').save(stream, format='PNG')
    args = arguments(customer_code='green-toys', factory_id='huakang-a', po_files=[('image.png', stream.getvalue())], schedule_content=workbook())
    output, _, preview = api._export_mapped_customer_schedule(**args)
    assert preview['rows'] == []
    assert '待核对原文' in parsed_book(output).sheetnames


@pytest.mark.parametrize('customer,factory', [(c, f) for c, factories in api.CUSTOMER_FACTORY_OPTIONS.items() for f in factories])
def test_every_registered_po_route_supports_readable_unknown_mapping(customer, factory, monkeypatch):
    def unrecognized(**kwargs):
        raise CustomerOrderWorkbookError('未识别客户订单布局')
    monkeypatch.setattr(api, 'create_unified_customer_preview', unrecognized)
    for name in ('create_buzzbee_batch_preview', 'create_dickie_batch_preview', 'create_caixing_batch_preview'):
        monkeypatch.setattr(api, name, unrecognized)
    monkeypatch.setattr(unified, '_create_customer_rows', lambda *a, **k: ([], ['未识别明细'], 'unknown'))
    args = arguments(customer_code=customer, factory_id=factory, schedule_content=workbook())
    create = api._create_special_batch_preview if customer in {'buzzbee','dickie','caixing'} else api._create_mapped_customer_preview
    export = api._export_special_batch_schedule if customer in {'buzzbee','dickie','caixing'} else api._export_mapped_customer_schedule
    preview = create(**args)
    output, _, resolved = export(**args)
    assert preview['rows'] == [] and '生成说明' in parsed_book(output).sheetnames
    assert api._preview_fingerprint(preview, args['received_date']) == api._preview_fingerprint(resolved, args['received_date'])


def test_single_legacy_route_and_scan_pdf_are_downloadable():
    args = arguments(customer_code='buzzbee', factory_id='huaxing', schedule_content=workbook(), po_files=[('scan.pdf', pdf_page([]))])
    name, content = args.pop('po_files')[0]
    args.update(po_file_name=name, po_content=content)
    preview = api._create_unified_single_preview(**args)
    output, _, result = api._export_unified_single_schedule(**args)
    assert preview['rows'] == [] and result['rows'] == []
    assert '待核对原文' in parsed_book(output).sheetnames


def test_zuru_multiple_readable_unknown_schedules_all_listed():
    from app.services.customer_order_zuru_native import pack_references
    name, data = pack_references([('first.xlsx',workbook()), ('second.xlsx',workbook())])
    args = arguments(customer_code='zuru', factory_id='huakang-a', schedule_file_name=name, schedule_content=data)
    output, _, preview = api._export_mapped_customer_schedule(**args)
    book = parsed_book(output)
    assert preview['generation_notice']['mode'] == 'pending'
    text = str(list(book['生成说明'].values))
    assert 'first.xlsx' in text and 'second.xlsx' in text
    assert book['人工原排期']['A2'].value == 'OLD-001'


def test_same_filename_different_sources_keep_distinct_ids_in_fallback():
    args = arguments(schedule_content=workbook(), po_files=[('same.pdf',compact()),('same.pdf',po())])
    preview = api._create_mapped_customer_preview(**args)
    assert len(preview['rows']) == 3
    assert len({r['id'] for r in preview['rows']}) == 3


def test_invalid_controls_scope_and_runtime_errors_not_bypassed(monkeypatch):
    args = arguments(schedule_content=workbook())
    with pytest.raises(CustomerOrderWorkbookError, match='已失效'):
        api._export_mapped_customer_schedule(**args, skipped_issue_keys={'stale'})
    with pytest.raises(CustomerOrderWorkbookError, match='厂区'):
        api._create_mapped_customer_preview(**{**args, 'factory_id': 'huakang-a'})
    with pytest.raises(CustomerOrderWorkbookError, match='来单日期'):
        api._create_mapped_customer_preview(**{**args, 'received_date':'bad'})
    def bug(**kwargs):
        try:
            raise KeyError('unexpected implementation bug')
        except KeyError as exc:
            raise CustomerOrderWorkbookError('wrapped bug') from exc
    monkeypatch.setattr(api, 'create_unified_customer_preview', bug)
    with pytest.raises(CustomerOrderWorkbookError, match='wrapped bug'):
        api._create_mapped_customer_preview(**args)


def test_pending_output_does_not_sync_warehouse():
    import asyncio
    from app.services.customer_order_carton_schedule import sync_report
    result = asyncio.run(sync_report(None, None, None, {'generation_notice': {'mode':'pending'}}, 'out.xlsx', b'', 'GENERATED'))
    assert result['status'] == 'SKIPPED'


def test_pending_usd_override_is_in_the_workbook():
    args = arguments(schedule_content=workbook(), po_files=[('po.pdf',compact(missing_price=True))])
    preview = api._create_mapped_customer_preview(**args)
    row = preview['rows'][1]
    issue = next(i for i in row['issues'] if i.get('edit_field') == 'unit_price_usd')
    control = {'row_id':row['id'], 'issue_key':issue['skip_key'], 'field':'unit_price_usd', 'value':'9.5'}
    output, _, resolved = api._export_mapped_customer_schedule(**args, manual_overrides=[control])
    assert resolved['rows'][1]['unit_price_usd'] == '9.5'
    sheet = parsed_book(output)['本次识别结果']
    assert sheet['M3'].value == '9.5'


def test_pending_customer_extra_override_is_not_lost():
    args = arguments(schedule_content=workbook())
    preview = api._create_mapped_customer_preview(**args)
    row = preview['rows'][0]
    issue = next(i for i in row['issues'] if i.get('edit_field') == 'date_code')
    control = {'row_id':row['id'], 'issue_key':issue['skip_key'], 'field':'date_code', 'value':'DATECODE-SENTINEL'}
    output, _, _ = api._export_mapped_customer_schedule(**args,manual_overrides=[control])
    assert any('DATECODE-SENTINEL' in str(c.value) for r in parsed_book(output)['已识别字段明细'] for c in r)


def test_same_name_coverage_is_not_assumed_for_different_bytes():
    args = arguments(po_files=[('same.pdf',po()), ('same.pdf', pdf_page([(50,50,'Unknown PO format')]))])
    output, _, preview = api._export_mapped_customer_schedule(**args)
    assert preview['generation_notice']['mode'] == 'pending'
    raw = parsed_book(output)['待核对原文']
    assert {sha256(data).hexdigest() for _,data in args['po_files']} <= {row[3] for row in raw.iter_rows(min_row=2,values_only=True)}


def test_readable_xls_schedule_generates_review_workbook():
    import xlwt
    book = xlwt.Workbook()
    sheet = book.add_sheet('历史排期')
    sheet.write(0,0,'OLD-012')
    sheet.write(0,1,123)
    stream = BytesIO()
    book.save(stream)
    args = arguments(customer_code='buzzbee',factory_id='huaxing',schedule_file_name='schedule.xls',schedule_content=stream.getvalue())
    output, _, preview = api._export_special_batch_schedule(**args)
    assert parsed_book(output)['历史排期']['B1'].value == 123
    assert any('旧版 XLS' in note for note in preview['warnings'])


def test_native_short_biff_xls_output_keeps_original_format():
    import xlwt
    from app.services.customer_order_generation import export_readable
    book = xlwt.Workbook()
    book.add_sheet('历史排期').write(0, 0, 'native-value')
    stream = BytesIO()
    book.save(stream)
    native_output = stream.getvalue()
    args = arguments()
    preview = api._create_mapped_customer_preview(**args)
    def native_export(**values):
        return native_output, 'native.xls', preview
    output, filename, result = export_readable(
        lambda **values: preview, native_export, **args)
    assert output == native_output and filename == 'native.xls'
    assert result['generation_notice']['mode'] == 'standard'
    assert result['_schedule_encrypted'] is False


def test_po_only_recovers_recognized_files_when_readable_batch_fails(monkeypatch):
    native_parse = unified._create_customer_rows

    def parse_batch(customer_code, factory_id, files, received_date, history):
        if any(name == 'unmapped.pdf' for name, _ in files):
            raise CustomerOrderWorkbookError('未识别订单')
        return native_parse(customer_code, factory_id, files, received_date, history)

    monkeypatch.setattr(unified, '_create_customer_rows', parse_batch)
    known, unknown = ('native.pdf', compact()), ('unmapped.pdf', pdf_page([(50, 50, 'Unknown PO')]))
    preview = generation.preview_ledger_only(customer_code='goliath', factory_id='huadeng',
        received_date='2026-12-03', po_files=[known, unknown], po_price_reference=None)
    assert preview['target_template'] == 'LEDGER_ONLY' and preview['summary']['total'] == 2
    assert all(row['source_po_file_name'] == 'native.pdf' for row in preview['rows'])
    assert any('unmapped.pdf' in warning for warning in preview['warnings'])


def test_ledger_only_huadeng_uses_native_currency_amount_without_legacy_exchange_rate():
    from app.services.customer_order_huadeng_usd import apply_preview

    row = dict(_huadeng_source_currency='USD', _huadeng_original_amounts={'usd': '13.50000000001'},
        quantity='10', unit_price_usd='1.35', amount_usd='13.50000000001',
        unit_price_hkd='10.4625', amount_hkd='104.625',
        lineage={'unit_price_hkd': '历史默认换算'})
    apply_preview(None, [row])
    assert row['amount_usd'] == '13.5'
    assert row['unit_price_hkd'] == row['amount_hkd'] == ''
    assert 'unit_price_hkd' not in row['lineage']

    row.update(_regional_manual_fields=['quantity'], quantity='20')
    apply_preview(None, [row])
    assert row['amount_usd'] == '27'
