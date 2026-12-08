from io import BytesIO
from decimal import Decimal

import openpyxl
import pytest

from app.services.huaxing_order_legacy import disney_schedule as disney
from app.services import customer_order_unified as unified
from test_customer_order_disney_factory import arguments
from test_customer_order_goliath import _pdf_document
from test_buzzbee_workbook_collaboration import accounts


def make_pdf(text):
    commands = []
    for index, line in enumerate(text.splitlines()):
        escaped = line.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')
        commands.append(f'BT /F1 8 Tf 20 {800-index*12} Td ({escaped}) Tj ET')
    return _pdf_document(commands)


HK = '''ORDER NUMBER ORIGINAL / CONFIRMATION PAGE
HK-50000001 ORIGINAL 1
EARLIEST SHIP DATE LATEST SHIP DATE ORDER DATE SUPPLIER NUMBER
12/14/2026 12/21/2026 10/1/2026 54000000
REVISION NUMBER
0
TOTAL ORDER COST: 26.760000 US DOLLARS
\fSUPPLIER STYLE DESCRIPTION ORDER QUANTITY
1000000001 SAMPLE PULLBACK MULTI 12 EA 1/EA 2.2300 400000000001 99.00
INNER/PK: 6/EA
CASE/PK: 12 TICKET: XE C/O: CN
'''

MO = '''Merchandise ORDER FORM
ORDER NUMBER
MO 24000001
EURODISNEY ASSOCIES S.A.S
Date : 17.11.2026
Date d'envoi 03/04/2027 Ship date
Date de livraison entrepôt 15/07/2027 EuroDisney
Style Number DLP Reference TVA % Number of items Unit buying Price
size
1000000001 270000000001 SAMPLE PULL BACK 12 20.000 24 2.362
SOUS-TOTAL 24 56.688
DEVISE / CURRENCY USD
TOTAL H.T. 56.688
\fCONDITIONS GENERALES DE VENTE
Article 1. All shipments subject to conditions.
'''

CP = '''Y 516
10/13/26 REVISION 01 1US CP123 DISNEY MERCH SRC & DIST
9/27/26 1/22/27 4/06/27 1/28/27 LAKE BUENA VISTA FL USA
ROYAL REGENT PRODUCTS (I) 05517
1000000001 BABY LARGE DOLL NO COLOR
1600-05517-0000-000-0000 416000000001 8.66 NO SIZE 1106
Character: OTHER:PARKS AND RESORTS GENERAL
PROMO CODE: * , CASE PACK = 2 , INNER PACK = 1
This is the last page of the PO
DISNEY STORES USA LLC
REFERENCE BLOCKOUT NO. CP123
1,106 9,577.96
COST IN US DOLLARS
BOOKING RQD BY 01/01/27
\fTERMS AND CONDITIONS
'''


@pytest.mark.parametrize('text,po,customer,qty,price,pack,ship', [
    (HK, 'HK-50000001', 'HKDL', 12, 2.23, 12, '2026-12-14'),
    (MO, 'MO 24000001', 'DLP', 24, 2.362, 12, '2027-04-03'),
    (CP, 'CP123', 'TDS_US', 1106, 8.66, 2, '2027-01-22'),
])
def test_new_disney_native_formats(text, po, customer, qty, price, pack, ship):
    parsed = disney.parse_text(text, 'unrelated-name.pdf')
    assert len(parsed['rows']) == 1
    row = parsed['rows'][0]
    assert (row['po_number'], row['customer_code'], row['quantity'], row['unit_price_usd'],
            row['case_pack'], row['ship_date']) == (po, customer, qty, price, pack, ship)
    assert row['item'] == '1000000001'


def test_paris_prices_are_not_repaired_from_mismatching_total_or_vat():
    parsed = disney.parse_text(MO.replace('TOTAL H.T. 56.688', 'TOTAL H.T. 56.900'), 'MO.pdf')
    row = disney.add_schedule_fields(parsed['rows'][0], {})
    assert row['unit_price_usd'] == 2.362
    assert row['quantity'] == 24
    assert row['case_pack'] == 12
    assert parsed['warnings'] and any('56.900' in f['text'] for f in row['flags'])


@pytest.mark.parametrize('text', [MO.replace('CURRENCY USD', 'CURRENCY EUR'), CP.replace('COST IN US DOLLARS', 'COST IN EURO')])
def test_non_usd_cost_is_never_put_in_usd_column(text):
    parsed = disney.parse_text(text, 'test.pdf')
    assert len(parsed['rows']) == 1
    assert parsed['rows'][0]['unit_price_usd'] is None
    assert parsed['warnings']


@pytest.mark.parametrize('text', [MO + '\nORDER NUMBER\nMO 24000002', CP + '\nREFERENCE BLOCKOUT NO. CP456'])
def test_ambiguous_order_identity_is_not_assigned_to_all_lines(text):
    parsed = disney.parse_text(text, 'test.pdf')
    assert parsed['rows'] == []
    assert parsed['warnings']


def test_cp_ticketing_letter_is_not_an_order_even_if_renamed():
    parsed = disney.parse_text('TDS NORTH AMERICA Ticketing Letter\nCP123 1106 USA 39.99', 'renamed.pdf')
    assert parsed['ignored'] and parsed['rows'] == []


def test_cp_revision_and_tl_do_not_duplicate_order():
    old = disney.parse_text(CP.replace('REVISION 01', 'REVISION 00'), 'old.pdf')
    new = disney.parse_text(CP, 'new.pdf')
    attachment = disney.parse_text(CP, 'TL CP123.pdf')
    rows, warnings = disney.merge_revisions([old, new, attachment])
    assert len(rows) == 1
    assert rows[0]['quantity'] == 1106
    assert any('最新修订' in w for w in warnings)
    assert any('TL/条款附件' in w for w in warnings)


def test_invalid_mo_date_remains_blank():
    parsed = disney.parse_text(MO.replace('03/04/2027', '31/02/2027'), 'MO.pdf')
    assert parsed['rows'][0]['ship_date'] is None


@pytest.mark.parametrize('factory', ['huaxing', 'huakang-d'])
def test_usd_price_survives_unified_mapping_and_is_written_without_factory_price(factory):
    source = make_pdf(MO.replace('\f', '\n').replace('entrepôt', 'entrepot'))
    args = arguments(factory, [('MO.pdf', source)])
    preview = unified.create_unified_customer_preview(**args)
    row = preview['rows'][0]
    assert Decimal(row['unit_price_usd']) == Decimal('2.362')
    assert Decimal(row['amount_usd']) == Decimal('56.688')
    output, _, exported = unified.export_unified_customer_schedule(**args)
    assert exported['rows'][0]['unit_price_usd'] == row['unit_price_usd']
    wb = openpyxl.load_workbook(BytesIO(output))
    order, review = wb['接单表'], wb['正单评审表']
    number = next(c.row for c in order['D'] if c.value == 'MO 24000001')
    assert order.cell(number, 16).value == 2.362
    assert order.cell(number, 14).value is None
    assert order.cell(number, 16).number_format == '#,##0.00#####'
    assert f'J{number}*P{number}' in order.cell(number, 17).value
    review_no = next(c.row for c in review['D'] if c.value == 'MO 24000001')
    assert f"'接单表'!P{number}" in review.cell(review_no, 16).value
    original = openpyxl.load_workbook(BytesIO(args['schedule_content']))
    assert original['接单表']['N4'].value is None


def test_missing_po_price_does_not_take_historical_or_retail_price():
    parsed = disney.parse_text(CP.replace('COST IN US DOLLARS', 'COST IN EURO'), 'CP.pdf')
    row = disney.add_schedule_fields(parsed['rows'][0], {'item_master': {'1000000001': {'unit_price_usd': 99}}})
    assert row['unit_price_usd'] is None


def test_disney_quantity_correction_recalculates_usd_without_repricing():
    args = arguments('huaxing', [('MO.pdf', make_pdf(MO.replace('entrepôt', 'entrepot')))])
    preview = unified.create_unified_customer_preview(**args)
    row = preview['rows'][0]
    row['quantity'] = '10'
    unified._recalculate_preview_row(row)
    assert Decimal(row['unit_price_usd']) == Decimal('2.362')
    assert Decimal(row['amount_usd']) == Decimal('23.62')


@pytest.mark.parametrize('factory_price', ['', '12.345'])
def test_disney_online_projection_and_direct_export_keep_factory_and_usd_separate(factory_price):
    from app.services import customer_schedule_adapter
    args = arguments('huaxing', [('MO.pdf', make_pdf(MO.replace('entrepôt', 'entrepot')))])
    preview = unified.create_unified_customer_preview(**args)
    row_id = preview['rows'][0]['id']
    args['manual_overrides'] = [dict(row_id=row_id, field='unit_price_usd', value='2.365')]
    if factory_price:
        args['manual_overrides'].append(dict(row_id=row_id, field='factory_unit_price_hkd', value=factory_price))
    for exporter in (lambda: unified.export_unified_customer_schedule(**args),
                     lambda: customer_schedule_adapter.process(args, exporting=True)):
        output, _, result = exporter()
        assert Decimal(result['rows'][0]['amount_usd']) == Decimal('56.76')
        assert Decimal(result['rows'][0]['unit_price_hkd']) == Decimal('18.32875')
        assert Decimal(result['rows'][0]['amount_hkd']) == Decimal('439.89')
        wb = openpyxl.load_workbook(BytesIO(output))
        sheet = wb['接单表']
        number = next(c.row for c in sheet['D'] if c.value == 'MO 24000001')
        assert sheet.cell(number, 16).value == 2.365
        assert sheet.cell(number, 16).number_format == '#,##0.00#####'
        assert sheet.cell(number, 14).value == (float(factory_price) if factory_price else None)
        assert wb['接单表']['N4'].number_format == openpyxl.load_workbook(BytesIO(args['schedule_content']))['接单表']['N4'].number_format
        if factory_price:
            assert 'N' in sheet.cell(number, 15).value


@pytest.mark.parametrize('factory', ['huaxing', 'huakang-d'])
def test_clearing_disney_usd_price_also_clears_converted_amount(factory):
    from app.services import customer_schedule_adapter
    args = arguments(factory, [('MO.pdf', make_pdf(MO.replace('entrepôt', 'entrepot')))])
    preview = unified.create_unified_customer_preview(**args)
    row = preview['rows'][0]
    assert row['amount_hkd']
    args['manual_overrides'] = [dict(row_id=row['id'], field='unit_price_usd', value='')]
    for exporter in (lambda: unified.export_unified_customer_schedule(**args),
                     lambda: customer_schedule_adapter.process(args, exporting=True)):
        output, _, result = exporter()
        actual = result['rows'][0]
        assert all(actual[field] == '' for field in
                   ('unit_price_usd', 'amount_usd', 'unit_price_hkd', 'amount_hkd'))
        sheet = openpyxl.load_workbook(BytesIO(output))['接单表']
        number = next(c.row for c in sheet['D'] if c.value == 'MO 24000001')
        assert sheet.cell(number, 16).value is None
        assert sheet.cell(number, 14).value is None


@pytest.mark.parametrize('customer', ['disney', 'edu'])
def test_online_export_snapshot_retains_customer_scope_for_price_format(accounts, customer):
    from test_customer_schedule_workbooks import upload, read, endpoint
    client = accounts('schedule_po')
    wb = openpyxl.Workbook()
    for title in ('接单表', '正单评审表', 'ITEM表'):
        sheet = wb.create_sheet(title)
        sheet.append(['PO号', '产品编号', '数量', '单价 USD'])
        sheet.append(['TEST-1', 'ITEM-1', 10, 2.36])
        sheet['D2'].number_format = '#,##0.00'
    out = BytesIO()
    wb.save(out)
    assert upload(client, customer, out.getvalue(), 0).status_code == 200
    row = read(client, customer)['rows'][0]
    edit = dict(sheet='order', row_id=row['id'], field='unit_price_usd',
                base_value=row['values']['unit_price_usd'], base_version=row['versions'].get('unit_price_usd', 0), value='2.362')
    response = client.patch(endpoint(customer)+'/cells', params={'factory_id':'huaxing'}, json={'edits':[edit]})
    assert response.status_code == 200, response.text
    exported = client.get(endpoint(customer)+'/export', params={'factory_id':'huaxing'})
    assert exported.status_code == 200, exported.text
    actual = openpyxl.load_workbook(BytesIO(exported.content))
    assert actual['接单表']['D2'].value == 2.362
    assert actual['接单表']['D2'].number_format == ('#,##0.00#####' if customer == 'disney' else '#,##0.00')
