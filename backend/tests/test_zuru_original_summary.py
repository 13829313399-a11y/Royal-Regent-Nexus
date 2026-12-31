"""Synthetic original weekly layouts; private customer documents stay outside Git."""
from io import BytesIO
from copy import deepcopy
import pytest
import openpyxl
from app.services import customer_order_unified as service
from app.services import customer_order_zuru_native as native
from app.schemas.customer_order import CustomerOrderImportPreviewOut
from test_customer_order_zuru_unified import po_book, data


def original_book(item='9560-S001', role='orders'):
    w=openpyxl.Workbook(); s=w.active; s.title='Iteam表' if role=='item' else '9560接单表'
    s.append(['ZURU 原排期'])
    s.append(['第三方客户名称','来单日期','正单合同号','第三方客户 PO NO#','SKU','产品货号','产品名称','PO数量','外箱装箱数','总箱数','CRD','验货结果','单价HKD','金额HKD','备注'])
    s.append(['Example Retail','2026-01-01','4500000001','000001','4500000001-10',item,'玩具',40,4,'=H3/I3','2026-03-01','PASS',20,'=H3*M3','历史备注不继承'])
    return w


def arguments(factory='huakang-a', books=None):
    name,content=native.pack_references(books or [('原排期.xlsx', data(original_book()))])
    return dict(customer_code='zuru',factory_id=factory,received_date='2026-11-20',po_files=[('PO.xlsx',data(po_book()))],schedule_file_name=name,schedule_content=content)


@pytest.mark.parametrize('factory',['huakang-a','huaxing','huadeng'])
def test_original_layout_and_copy_ready_values(factory):
    args=arguments(factory); source=args['schedule_content']
    p=service.create_unified_customer_preview(**args)
    CustomerOrderImportPreviewOut.model_validate(dict(p,preview_fingerprint='fixture'))
    assert p['target_template']=='ZURU_ORIGINAL_NEW_ORDER_SUMMARY_V1'
    output,_,resolved=service.export_unified_customer_schedule(**args)
    w=openpyxl.load_workbook(BytesIO(output))
    assert w['新单数据'].max_column==18 and w['新单数据'].max_row==3
    assert w['新单数据']['E2'].value=='000100'
    assert w['新单数据']['R2'].value==250
    s=w['9560接单表_新单']
    assert s['F2'].value=='9560-S001' and s['J2'].value==25
    assert s['L2'].value is s['M2'].value is s['N2'].value is None
    assert not any(c.data_type=='f' for sheet in w for row in sheet for c in row)
    assert args['schedule_content']==source


def test_multi_reference_bundle_deterministic_and_tracks_every_file():
    books=[('一.xlsx',data(original_book())),('二.xlsx',data(original_book(role='item')))]
    args=arguments(books=books)
    assert native.pack_references(books)==native.pack_references(books)
    assert native.unpack_references(args['schedule_file_name'],args['schedule_content'])==books
    output,_,p=service.export_unified_customer_schedule(**args)
    w=openpyxl.load_workbook(BytesIO(output));assert {'9560接单表_新单','Iteam表_新单'}<=set(w.sheetnames)
    changed=original_book(role='item');changed.active['O3']='新备注'
    p2=service.create_unified_customer_preview(**arguments(books=[books[0],('二.xlsx',data(changed))]))
    assert p['source_schedule_sha256'] != p2['source_schedule_sha256']


def test_ambiguity_and_unknown_family_remain_in_summary_without_guessing():
    b=original_book(); b.active['P2']='另一版额外列'
    args=arguments(books=[('1.xlsx',data(original_book())),('2.xlsx',data(b))])
    out,_,p=service.export_unified_customer_schedule(**args)
    w=openpyxl.load_workbook(BytesIO(out));assert w.sheetnames==['新单数据','复制说明']
    assert p['summary']['blocked']==0 and len(p['rows'])==2


def test_archive_is_only_history_and_duplicates_never_become_new_orders():
    b=original_book();s=b.copy_worksheet(b.active);s.title='已走货订单';s['C3']='4500999001';s['D3']='000100';s['E3']='4500999001-10';s['H3']=100
    out,_,p=service.export_unified_customer_schedule(**arguments(books=[('旧表.xlsx',data(b))]))
    w=openpyxl.load_workbook(BytesIO(out));assert w['新单数据'].max_row==2
    assert w['已有订单参考']['F2'].value=='4500999001-10'
    assert not any('已走货' in n for n in w.sheetnames)



def test_hidden_and_invoiced_sheets_are_history_only_even_without_an_active_sheet():
    book = original_book()
    archive = book.active
    archive.title = '已打票'
    archive['C3'], archive['E3'] = '4500999001', '4500999001-10'
    hidden = book.copy_worksheet(archive)
    hidden.title = '9560旧表'
    hidden.sheet_state = 'hidden'
    hidden['P2'] = '另一组归档列'

    args = arguments(factory='huaxing', books=[('原排期.xlsx', data(book))])
    output, _, preview = service.export_unified_customer_schedule(**args)
    assert preview['target_template'] == 'ZURU_ORIGINAL_NEW_ORDER_SUMMARY_V1'
    assert preview['summary']['blocked'] == 0
    assert any('只有归档或隐藏的订单页' in warning for warning in preview['warnings'])
    result = openpyxl.load_workbook(BytesIO(output))
    try:
        assert result.sheetnames == ['新单数据', '已有订单参考', '复制说明']
        assert result['已有订单参考']['F2'].value == '4500999001-10'
        assert result['新单数据']['F2'].value == '4500999001-20'
    finally:
        result.close()


def test_repeated_invoice_customer_header_does_not_displace_order_customer():
    source = original_book()
    sheet = source.active
    sheet['A2'] = sheet['P2'] = '客户名称'
    sheet['P3'] = '供发票使用的客户抬头'

    args = arguments(factory='huaxing', books=[('原排期.xlsx', data(source))])
    _, layouts, history = native.references(args['schedule_file_name'], args['schedule_content'])
    assert layouts[0]['fields']['customer_name'] == 'A'
    assert history[0]['customer_name'] == 'Example Retail'

    output, _, _ = service.export_unified_customer_schedule(**args)
    result = openpyxl.load_workbook(BytesIO(output))
    try:
        copied = result['9560接单表_新单']
        assert copied['A2'].value == 'Example Retail'
        assert copied['P2'].value is None
    finally:
        result.close()


def test_manual_change_recalculates_and_remaps_but_preserves_source_amount_without_edit():
    args=arguments();p=service.create_unified_customer_preview(**args);rid=p['rows'][0]['id']
    overrides=[dict(row_id=rid,issue_key='x',field='quantity',value='120'),dict(row_id=rid,issue_key='y',field='product_no',value='77903-S002')]
    out,_,p=service.export_unified_customer_schedule(**args,manual_overrides=overrides)
    w=openpyxl.load_workbook(BytesIO(out));assert w['新单数据']['L2'].value==30 and w['新单数据']['R2'].value==300
    assert w['9560接单表_新单'].max_row==2
    assert w['新单数据']['H2'].value is None


def test_formula_like_source_text_is_literal():
    b=po_book();b.active['E7']='@SUM(1)';b.active['AE15']='=1+1';b.active['AE15'].data_type='s'
    args=arguments();args['po_files']=[('PO.xlsx',data(b))]
    out,_,_=service.export_unified_customer_schedule(**args)
    w=openpyxl.load_workbook(BytesIO(out));assert w['新单数据']['E2'].data_type=='s'
    assert w['新单数据']['E2'].value=='=1+1'


def test_limits_and_factory_rejection():
    with pytest.raises(ValueError,match='最多10份'): native.pack_references([('x.xlsx',b'x')]*11)
    with pytest.raises(service.CustomerOrderUnifiedError): service.create_unified_customer_preview(**arguments(factory='huakang-b'))
    preview = service.create_unified_customer_preview(**arguments(factory='huadeng'))
    assert preview['factory_id'] == 'huadeng'
    assert preview['input_template'] == 'HUADENG_ZURU_PO_V2'
    assert preview['target_template'] == 'ZURU_ORIGINAL_NEW_ORDER_SUMMARY_V1'


# Real API test runs isolated worker and export audit, without warehouse posting.
from test_customer_order_zuru_api import client, actor

def test_http_extra_reference_fingerprint_and_non_zuru_rejection(client):
    import importlib
    auth=importlib.import_module('app.services.auth')
    client.test_app.dependency_overrides[auth.get_current_user]=lambda: actor(factory='huaxing')
    fields=dict(factory_id='huaxing',received_date='2026-11-20')
    files=[('po_files',('PO.xlsx',data(po_book()))),('schedule_file',('one.xlsx',data(original_book()))),('schedule_files',('two.xlsx',data(original_book(role='item'))))]
    r=client.post('/api/customer-orders/zuru/preview-batch',data=fields,files=files)
    assert r.status_code==200,r.text
    p=r.json();assert 'warehouse_sync' not in p
    controls=dict(fields,confirmed='true',preview_fingerprint=p['preview_fingerprint'])
    r=client.post('/api/customer-orders/zuru/export-batch',data=controls,files=files)
    assert r.status_code==200,r.text
    r=client.post('/api/customer-orders/zuru/export-batch',data=controls,files=files[:-1])
    assert r.status_code==409,r.text


def test_unidentified_history_never_suppresses_new_line_and_archives_not_targets():
    book=original_book();book.active.title='9560 SMASHERS 接单表'
    book.active['C3']='4500999001';book.active['D3']=None;book.active['E3']=None
    archived=book.copy_worksheet(book.active);archived.title='已出货订单';archived['P2']='归档栏'
    out,_,p=service.export_unified_customer_schedule(**arguments(books=[('参考.xlsx',data(book))]))
    w=openpyxl.load_workbook(BytesIO(out));assert w['新单数据'].max_row==3
    assert '9560 SMASHERS 接单表_新单' in w.sheetnames
    assert not any('已出货' in name for name in w.sheetnames)


def test_real_http_manual_missing_name_and_date_remain_authorized(client):
    import json, importlib
    auth=importlib.import_module('app.services.auth')
    client.test_app.dependency_overrides[auth.get_current_user]=lambda: actor(factory='huaxing')
    po=po_book();po.active['U15']=None;po.active['X5']=None
    files=[('po_files',('PO.xlsx',data(po))),('schedule_file',('参考.xlsx',data(original_book())))]
    fields=dict(factory_id='huaxing',received_date='2026-11-20')
    response=client.post('/api/customer-orders/zuru/preview-batch',data=fields,files=files)
    assert response.status_code==200,response.text
    p=response.json();edits=[]
    for row in p['rows']:
        for issue in row['issues']:
            if issue.get('can_edit') and issue['field'] in {'product_name_zh','requested_ship_date'}:
                edits.append(dict(row_id=row['id'],issue_key=issue['skip_key'],field=issue['edit_field'],
                    value='补录品名' if issue['field']=='product_name_zh' else '2027-01-05'))
    assert len(edits)==2
    fields.update(confirmed='true',preview_fingerprint=p['preview_fingerprint'],manual_overrides=json.dumps(edits))
    response=client.post('/api/customer-orders/zuru/export-batch',data=fields,files=files)
    assert response.status_code==200,response.text
    w=openpyxl.load_workbook(BytesIO(response.content))
    assert w['新单数据']['H3'].value=='补录品名'
    assert str(w['新单数据']['M2'].value).startswith('2027-01-05')


def test_style_only_cells_do_not_consume_data_limit_but_formulas_do(monkeypatch):
    from app.services import zuru_original
    monkeypatch.setattr(zuru_original, 'MAX_DATA_CELLS', 3)
    w=openpyxl.Workbook();s=w.active
    from openpyxl.styles import PatternFill
    for row in s.iter_rows(min_row=1,max_row=100,min_col=1,max_col=10):
        for cell in row:cell.fill=PatternFill('solid',fgColor='FFFFFF00')
    s['A2']='history';s['B2']=10;s['C2']='=B2'
    book=zuru_original.SourceBook(data(w),'test.xlsx')
    assert list(book.rows(s.title))==[(2,{'A':'history','B':'10'},{'C'})]
    book.close()
    s['A3']='=B2'
    book=zuru_original.SourceBook(data(w),'test.xlsx')
    with pytest.raises(ValueError,match='有效数据单元格过多'):list(book.rows(s.title))
    book.close()



def test_observed_total_schedule_aliases_long_numeric_family_and_stray_far_cell():
    book = original_book('100123A-S001')
    book.active.title = '100123接单表'
    book.active['E2'] = '序号'; book.active['F2'] = '货号'
    book.active['XFD2'] = 46357
    files, layouts, history = native.references('总排期.xlsx', data(book))
    assert layouts[0]['fields']['reference_no'] == 'E'
    assert layouts[0]['fields']['product_no'] == 'F'
    assert layouts[0]['families'] == ['100123']
    assert max(layouts[0]['labels']) == 15
    assert native.family('1001234A-S001') == '1001234'
    assert native.family('10012-S001') != native.family('100123-S001')
    # Routing is independent of PO parsing; preserve full SKU when resolving.
    row = dict(product_no='100123A-S009', contract_no='4500999999', reference_no='4500999999-10',
               customer_name='ZURU', country='', quantity='12', units_per_carton='4', issues=[])
    native.resolve([row], layouts, history)
    assert row['_zuru_targets'] == [(0, '100123接单表')]


@pytest.mark.anyio
async def test_reference_upload_limits_are_per_file_and_aggregate(monkeypatch):
    from starlette.datastructures import UploadFile
    from fastapi import HTTPException
    # Small fixtures exercise the same byte boundaries without giant test allocations.
    book = data(original_book())
    monkeypatch.setattr(native, 'MAX_FILE_BYTES', len(book))
    monkeypatch.setattr(native, 'MAX_BYTES', len(book) * 2)
    def upload(content=book): return UploadFile(filename='reference.xlsx', file=BytesIO(content))
    name, packed = await native.read_uploads('zuru', upload(), [upload()])
    assert len(native.unpack_references(name, packed)) == 2
    with pytest.raises(HTTPException) as exc:
        await native.read_uploads('zuru', upload(b''))
    assert '为空' in exc.value.detail
    with pytest.raises(HTTPException) as exc:
        await native.read_uploads('zuru', upload(book + b'x'))
    assert '单份' in exc.value.detail
    with pytest.raises(HTTPException) as exc:
        await native.read_uploads('zuru', upload(), [upload(), upload()])
    assert '合计' in exc.value.detail
    with pytest.raises(HTTPException) as exc:
        await native.read_uploads('edu', upload(), [upload()])
    assert '只有 ZURU' in exc.value.detail
    monkeypatch.setattr(native, 'MAX_FILE_BYTES', len(book)-1)
    with pytest.raises(ValueError, match='每份'):
        native.unpack_references(name, packed)


@pytest.fixture
def anyio_backend():
    return 'asyncio'


@pytest.mark.parametrize('contents', [b'bad', b'PK\x03\x04truncated', b'\xd0\xcf\x11\xe0wrong-format'])
@pytest.mark.parametrize('multiple', [True, False])
def test_incomplete_weekly_workbook_identified_by_name(contents, multiple):
    from app.api.customer_order import _create_mapped_customer_preview
    from app.services.customer_order_generation import UnreadableOrderInput
    books = [('good.xlsx', data(original_book()))] if multiple else []
    books.append(('invalid.xlsx', contents))
    with pytest.raises(UnreadableOrderInput, match=r'invalid\.xlsx.*另存为') as caught:
        _create_mapped_customer_preview(**arguments('huaxing', books))
    assert 'File is not a zip file' not in str(caught.value)


@pytest.mark.parametrize('variant, expected', [('玩具 （混装）', '玩具（混装）'), ('玩具（红盒）', '')])
def test_huaxing_wrapping_does_not_hide_or_merge_design_variants(variant, expected):
    original = original_book()
    original.active['G3'] = '玩具\n（混装）'
    item = original_book(role='item')
    item.active['G3'] = variant
    preview = service.create_unified_customer_preview(**arguments(
        'huaxing', [('order.xlsx', data(original)), ('item.xlsx', data(item))]))
    assert preview['rows'][0]['product_name_zh'] == expected


def test_only_unused_calculated_tail_is_ignored_for_weekly_references():
    book = original_book()
    book.active['R65422'] = '=0'
    assert len(native.references('book.xlsx', data(book), 'huaxing')[2]) == 1
    book.active['C65422'] = '4500777777'
    with pytest.raises(ValueError, match='50000'):
        native.references('book.xlsx', data(book), 'huaxing')


@pytest.mark.parametrize('multiple', [True, False])
def test_uncached_tail_identity_is_not_an_empty_formula(multiple):
    book = original_book()
    book.active['A65422'] = '="4500999111-10"'
    if multiple:
        book.active['B65422'] = '="12345SLT-S001"'
        book.active['K65422'] = '=4200'
    with pytest.raises(ValueError, match='50000'):
        native.references('book.xlsx', data(book), 'huaxing')
