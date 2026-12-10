"""MAXX source prices and save behavior with constructed POs and isolated SQLite."""
from copy import deepcopy
from io import BytesIO

import openpyxl
import pytest
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject

from test_customer_order_ledger import engine, db, client, user
from test_customer_order_huaxing_unified import data, template as huaxing_template
from test_customer_order_regional import template
from app.api import customer_order as mapping
from app.services.auth import get_current_user
from app.services import customer_order_ledger as ledger
from app.services.huaxing_order_legacy import multi_po_parser


def arguments(factory='huakang-d', amount='13,620.00', extra_lines=()):
    lines = ['MAXX MARKETING', 'P.O. NO. PO-HK-260999 (REVISION NO. 0)',
             'P.O. DATE 14/4/2026', 'TERMS OF DELIVERY FCA HK', 'DELIVERY 6/7/2026',
             'S.C. NO. SC-HK-260999', 'Project# 260999 Test Project',
             'ITEM NO. ITEM DESCRIPTION QUANTITY U/M USD UNIT PRICE USD AMOUNT',
             f'260999-001 Test Item 6000 Pieces 2.2700 {amount}', *extra_lines]
    writer = PdfWriter()
    page = writer.add_blank_page(width=900, height=800)
    font = DictionaryObject({NameObject('/Type'): NameObject('/Font'),
                             NameObject('/Subtype'): NameObject('/Type1'),
                             NameObject('/BaseFont'): NameObject('/Helvetica')})
    page[NameObject('/Resources')] = DictionaryObject({NameObject('/Font'): DictionaryObject({NameObject('/F1'): font})})
    escaped = [s.replace('(', r'\(').replace(')', r'\)') for s in lines]
    stream = DecodedStreamObject()
    stream.set_data(('BT /F1 9 Tf 12 TL 30 760 Td ' + ' T* '.join(f'({s}) Tj' for s in escaped) + ' ET').encode())
    page[NameObject('/Contents')] = writer._add_object(stream)
    output = BytesIO()
    writer.write(output)
    schedule = data(huaxing_template('maxx')) if factory == 'huaxing' else template()
    return dict(customer_code='maxx', factory_id=factory, received_date='2026-10-08',
                po_files=[('test-maxx.pdf', output.getvalue())], schedule_file_name='test.xlsx', schedule_content=schedule)


def test_huaxing_maxx_uses_printed_usd_amount_and_excludes_tooling_costs(client, db):
    args = arguments('huaxing', amount='13,619.50',
                     extra_lines=('510080 Tooling Cost 1 800.0000 800.00',
                                  '510080 Line Tooling 1 Lot 50.0000 50.00'))
    preview = mapping._create_mapped_customer_preview(**args)
    row, = preview['rows']
    assert row['product_no'] == '260999-001' and row['quantity'] == '6000'
    assert (row['unit_price_usd'], row['amount_usd']) == ('2.27', '13619.5')
    assert row['unit_price_hkd'] == row['amount_hkd'] == ''
    assert any('与金额' in warning for warning in preview['warnings'])
    content, _, _ = mapping._export_mapped_customer_schedule(**args)
    with BytesIO(content) as stream:
        exported = openpyxl.load_workbook(stream)
        try:
            order, review = (exported[name] for name in ('接单表', '正单评审表'))
            order_row = next(cell.row for cell in order['G'] if cell.value == '260999-001')
            review_row = next(cell.row for cell in review['G'] if cell.value == '260999-001')
            assert (order[f'P{order_row}'].value, order[f'Q{order_row}'].value) == (2.27, 13619.5)
            assert f"\'接单表\'!P{order_row}" in review[f'P{review_row}'].value
            assert f"\'接单表\'!Q{order_row}" in review[f'Q{review_row}'].value
            assert order[f'N{order_row}'].value is None
            assert f'LEN(N{order_row})=0' in order[f'O{order_row}'].value
        finally:
            exported.close()

    name, po = args['po_files'][0]
    source_only = client.post('/api/customer-order-ledger/preview/maxx',
        data={'factory_id': 'huaxing', 'received_date': args['received_date']},
        files={'po_files': (name, po, 'application/pdf')})
    assert source_only.status_code == 200, source_only.text
    source_row, = source_only.json()['rows']
    assert (source_row['unit_price_usd'], source_row['amount_usd']) == ('2.27', '13619.5')
    form = dict(factory_id='huaxing', received_date=args['received_date'], confirmed='true',
                preview_fingerprint=source_only.json()['preview_fingerprint'])
    for created in (1, 0):
        response = client.post('/api/customer-order-ledger/imports/maxx', data=form,
                               files={'po_files': (name, po, 'application/pdf')})
        assert response.status_code == 200, response.text
        result = response.json()
        assert result['created_count'] == created
        stored, = result['items']
        assert (stored['data']['unit_price_usd'], stored['data']['amount_usd']) == ('2.27', '13619.5')


@pytest.mark.parametrize('same_source', [True, False])
def test_huaxing_maxx_old_blank_price_replay_requires_original_source(db, same_source):
    args = arguments('huaxing')
    preview = mapping._create_mapped_customer_preview(**args)
    legacy = deepcopy(preview)
    for field in ('unit_price_usd', 'amount_usd', '_maxx_source_usd_prices'):
        legacy['rows'][0].pop(field)
    name, po = args['po_files'][0]
    previous = ledger.import_preview(db, preview=legacy, files=[(name, po, 'formal')],
                                      source_kind='formal', actor='测试员', reason='', controls={})
    db.commit()
    result = ledger.import_preview(db, preview=preview, files=[(name, po if same_source else po + b'\n', 'formal')],
                                    source_kind='formal', actor='测试员', reason='', controls={})
    assert result['created_count'] == (0 if same_source else 1)
    if same_source:
        assert result['items'][0]['id'] == previous['items'][0]['id']
        assert 'unit_price_usd' not in result['items'][0]['data']
        assert '同一原件已保存' in result['warnings'][0]


@pytest.mark.parametrize('price_headers, currency', [
    (('USD UNIT PRICE', 'USD AMOUNT'), 'USD'),
    (('UNIT PRICE', 'AMOUNT'), ''),
])
def test_huaxing_maxx_excel_preserves_explicit_currency_and_zero(price_headers, currency):
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.append(['MAXX MARKETING'])
    sheet.append(['P.O. NO.', 'PO-HK-260999'])
    sheet.append(['ITEM NO.', 'ITEM DESCRIPTION', 'QUANTITY', 'U/M', *price_headers])
    sheet.append(['260999-001', 'Sample', 20, 'EA', 0, 0])
    parsed = multi_po_parser.parse_po(data(workbook), 'test-maxx.xlsx')
    product, = parsed['lines']
    assert product['source_currency'] == currency
    assert product['unit_price'] == product['amount'] == 0


@pytest.mark.parametrize('authorized', [True, False])
def test_maxx_http_save_missing_cartons_nonblocking_and_permissions(client, db, authorized):
    args = arguments()
    identity = user(['read', 'write'] if authorized else ['read'], factory='huakang-d')
    client.test_app.dependency_overrides[get_current_user] = lambda: identity
    preview = mapping._create_mapped_customer_preview(**args)
    assert preview['summary']['blocked'] == 0
    assert preview['rows'][0]['units_per_carton'] == preview['rows'][0]['carton_count'] == ''
    mapping._finalize_preview(preview, received_date=args['received_date'], current_user=identity, factory_id='huakang-d')
    form = dict(factory_id='huakang-d', received_date=args['received_date'], confirmed='true',
                source_kind='formal', preview_fingerprint=preview['preview_fingerprint'], confirmation_reason='合成订单测试核对')
    files = [('po_files', (n, c, 'application/pdf')) for n, c in args['po_files']]
    files.append(('schedule_file', (args['schedule_file_name'], args['schedule_content'],
                                  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')))
    response = client.post('/api/customer-order-ledger/imports/maxx', data=form, files=files)
    assert response.status_code == (200 if authorized else 403), response.text
    if authorized:
        assert response.json()['created_count'] == 1
        retry = client.post('/api/customer-order-ledger/imports/maxx', data=form, files=files)
        assert retry.status_code == 200, retry.text
        assert retry.json()['created_count'] == 0
        assert retry.json()['existing_count'] == 1


@pytest.mark.parametrize('merge_range', ['A4:B6', 'B4:B7'])
def test_maxx_export_preserves_blank_merged_rows(merge_range):
    args = arguments()
    workbook = openpyxl.load_workbook(BytesIO(args['schedule_content']))
    item = workbook['ITEM表']
    item['C4'] = None
    item.merge_cells(merge_range)
    schedule = BytesIO()
    workbook.save(schedule)
    workbook.close()
    args['schedule_content'] = schedule.getvalue()

    content, _, preview = mapping._export_mapped_customer_schedule(**args)
    exported = openpyxl.load_workbook(BytesIO(content))
    try:
        item = exported['ITEM表']
        assert merge_range in item.merged_cells
        if merge_range == 'B4:B7':
            assert preview['_generation_fallback']
            assert item['A7'].value == '取消单'
            assert '已识别字段明细' in exported.sheetnames
            return

        assert not preview.get('_generation_fallback')
        assert item['H7'].value == '260999-001'
        assert item['A8'].value == '取消单'
        for name in ('接单表', '正单评审表'):
            sheet = exported[name]
            row = next(cell.row for cell in sheet['G'] if cell.value == '260999-001')
            assert "'ITEM表'!K7" in sheet.cell(row, 10).value
    finally:
        exported.close()
