from fabric_paper_fixtures import paper_requirements
"""All stock entry channels reconcile once, with distinct counterparties/units."""
import importlib
from decimal import Decimal
from io import BytesIO
from uuid import uuid4

import pytest
from openpyxl import load_workbook
from test_material_handover import client, issuer, confirmed, posting, receipt, workspace, workbook, BASE, FACTORY
from test_warehouse_operations import payload, post
from test_fabric_procurement import book, row, stored
from test_fabric_procurement_tracking import save
from test_fabric_receiving import request, receive
from test_fabric_receipt_corrections import original
from test_fabric_order_summary import report as order_report, total as stock_total

MONTHLY = '/api/warehouse-operations/fabric/monthly'


def test_export_preserves_excel_number_types_exact_decimals_and_identifier_text():
    from app.services.fabric_quantity_monthly import export_xlsx
    from zipfile import ZipFile

    result = dict(month='2026-11', version='001', summary=[dict(direction='IN', item_code='0012',
        document_count=2, net_received='8.8')], details=[
        dict(direction='IN', origin='PROCUREMENT_RECEIVING', kind='RECEIPT', correction=False, quantity='8.800001',
             source_no='0008', source_line='0009', id='0010', original_id='0001', item_code='0012',
             purchase_price=dict(unit_price='8.800000000000001', price_unit='米')),
        dict(direction='IN', origin='MATERIAL_HANDOVER', kind='SUPPLIER_RETURN', correction=True,
             quantity='-0.000001', supplier_return_policy='NO_REPLACEMENT')])
    output = export_xlsx(result)
    book = load_workbook(BytesIO(output))
    sheet, detail = book.worksheets
    assert (sheet['F3'].value, sheet['F3'].data_type) == (2, 'n')
    header = {cell.value: cell.column for cell in detail[2]}
    col = lambda label, row=3: detail.cell(row, header[label])
    quantity = '数量（按业务正负记载）'
    assert [col(quantity, row).data_type for row in (3, 4)] == ['n', 'n']
    assert sum(Decimal(str(col(quantity, row).value)) for row in (3, 4)) == Decimal('8.8')
    with ZipFile(BytesIO(output)) as archive:
        assert b'<v>8.800001</v>' in archive.read('xl/worksheets/sheet2.xml')
    for label, value in [('原单号', '0008'), ('明细号', '0009'), ('库存凭证', '0010'),
                         ('关联原凭证', '0001'), ('物料编码', '0012')]:
        cell = col(label)
        assert (cell.value, cell.data_type, cell.number_format) == (value, 's', '@')
    assert [col(label).value for label in ('方向', '来源', '业务', '是否冲销', '追货表采购参考单价')] == [
        '收料', '采购收料', '供应商实收', '否', '8.8 元／米']
    assert [col(label, 4).value for label in ('来源', '业务', '是否冲销', '退货处理方式')] == [
        '单据交接', '退给供应商', '是', '退货不补 · 直接扣减对账']


def report(client, month='2026-07', **filters):
    result = client.get(MONTHLY, params=dict(factory_id=FACTORY, month=month, **filters))
    assert result.status_code == 200, result.text
    assert result.headers['cache-control'] == 'no-store'
    return result.json()


def test_subcontract_rework_and_raw_returns_balance_by_processor_unit_and_voucher_month(client):
    from test_fabric_master_chase import master
    from test_fabric_subcontract import ROOT

    def submit(path, **fields):
        body = dict(factory_id=FACTORY, expected_revision=workspace(client)['revision'], request_id=str(uuid4()), **fields)
        response = client.post(ROOT + path, json=body)
        assert response.status_code == 200, response.text
        return response.json()

    raw = post(client, payload(client, 'RECEIPT', quantity='30'))
    product = client.post('/api/fabric-warehouse/master', json=master(
        code='0012', name='返工捆条', data={'category': 'ACCESSORY', 'unit': '码'})).json()
    processor = submit('/processors', code='JG1', name='返工加工厂', processes=['捆条'])
    day = '2026-07-20'
    order = submit('/orders', process='捆条', processor_id=processor['id'], business_date=day, due_date=day, source_no='ENG-MONTH',
                   inputs=[], requirements=paper_requirements(client, [dict(id=raw['id'], quantity='10')]), outputs=[dict(revision=1, id=product['id'], quantity='20')])

    def act(kind, target, quantity=None, business_date=day, **fields):
        voucher = uuid4().hex
        submit('/orders/' + order['id'] + '/actions', kind=kind, target_id=target,
               quantity=quantity, voucher=voucher, business_date=business_date, **fields)
        view = client.get(ROOT, params=dict(factory_id=FACTORY)).json()
        events = next(o for o in view['orders'] if o['id'] == order['id'])['events']
        return next(event for event in events if event['voucher'] == voucher)

    sent = act('SEND', raw['id'], '10')
    act('SIGN', sent['id'], '10')
    returned = act('RAW_RETURN', sent['id'], '3', location_id='fabric-A01', reason='余料回仓')
    delivery = act('DELIVER', product['id'], '20')
    receipt = act('RECEIVE', delivery['id'], '20', location_id='fabric-辅料位',
                  allocations=[dict(send_id=sent['id'], quantity='7', output_quantity='20')])
    rework = act('REWORK', receipt['stock_id'], '2.125', responsibility='PROCESSOR', reason='加工尺寸有误')
    rework_void = act('VOID', rework['id'], business_date='2026-08-01', reason='退修记录有误')
    return_void = act('VOID', returned['id'], business_date='2026-08-01', reason='原料退回记录有误')

    for month, received, raw_return, reworked, outbound in [
            ('2026-07', '17.875', '3', '2.125', '7'), ('2026-08', '2.125', '-3', '-2.125', '3')]:
        month_report = report(client, month)
        by_party = {r['party_key']: r for r in month_report['summary']}
        inbound = by_party['processor-in:' + processor['id']]
        assert (inbound['unit'], inbound['net_received'], inbound['subcontract_reworked']) == ('码', received, reworked)
        assert inbound['supplier_returned'] == '0'
        outgoing = by_party['processor-out:' + processor['id']]
        assert (outgoing['unit'], outgoing['net_outbound'], outgoing['subcontract_raw_returned'], outgoing['returned']) == (
            '码', outbound, raw_return, '0')
        details = {row['id']: row for row in month_report['details']}
        ids = (rework, returned) if month == '2026-07' else (rework_void, return_void)
        for document, label, qty in zip(ids, ('委外退厂返工', '委外原料退回'), (-Decimal(reworked), Decimal(raw_return))):
            d = details[document['stock_id']]
            assert (d['kind_label'], d['party_name'], d['subcontract_order_id'], Decimal(d['quantity'])) == (
                label, processor['name'], order['id'], qty)
        exported = client.get(MONTHLY + '/export', params=dict(factory_id=FACTORY, month=month, version=month_report['version']))
        assert exported.status_code == 200
        detail = load_workbook(BytesIO(exported.content))['收发原单明细']
        rows = {row[9].value: row for row in list(detail.rows)[2:]}
        for document in ids:
            row = rows[document['stock_id']]
            assert row[11].value == details[document['stock_id']]['kind_label']
            assert row[15].data_type == 'n' and row[9].number_format == '@'
            assert row[12].value == ('是' if month == '2026-08' else '否')
        for total in month_report['totals']:
            unit_rows = [row for row in rows.values() if row[16].value == total['unit']]
            for column, expected in [(-2, 'net_received'), (-1, 'net_outbound')]:
                assert all(row[column].data_type == 'n' for row in unit_rows)
                assert sum(Decimal(str(row[column].value)) for row in unit_rows) == Decimal(total[expected])

    july_order = order_report(client, date_to='2026-07-31')
    assert {r['unit']: Decimal(r['balance']) for r in july_order['totals']} == {'码': Decimal('40.875')}
    august = order_report(client, date_from='2026-08-01')
    by_code = {row['id']: row for row in august['details']}
    assert (by_code[rework_void['stock_id']]['mode'], by_code[rework_void['stock_id']]['label']) == ('INBOUND', '委外退厂返工冲销')
    assert (by_code[return_void['stock_id']]['mode'], by_code[return_void['stock_id']]['label']) == ('OUTBOUND', '委外原料退回冲销')
    stock = workspace(client)['stock']
    for row in august['totals']:
        assert Decimal(row['balance']) == sum(Decimal(b['quantity']) for b in stock if b['unit'] == row['unit']) == 40
    assert next(r for r in august['rows'] if r['item_code'] == '0012')['subcontract_order_id'] == order['id']


@pytest.mark.parametrize('delivery_price,price,note', [
    (False, '3.99', '按本次采购版本的单价和币种入库'),
    (True, '4.25', '仓管确认原送货单价和币种入库'),
])
def test_scanned_return_and_free_replacement_keep_cross_month_receipt_evidence(client, delivery_price, price, note):
    from test_material_handover_procurement import linked_part, source_book
    supplier, headers = issuer(client)
    save(client, source_book(订单日期='2026/7/18'))
    doc = confirmed(client, headers, workbook(['物料编码', '物料名称', '数量', '单位', '单价', '计价单位', '币种', '单价依据'],
        [['01-01-00001', '测试布料', '40', '码', '4.25', '码', 'CNY', '原交接单报价']]))
    part = linked_part(client, doc, '15')
    if delivery_price:
        part['receipt_price'] = dict(source='DELIVERY', unit_price='4.25', price_unit='码', currency='CNY')
    body = posting(doc, workspace(client)['revision'], [part])
    result = client.post(BASE + '/documents/' + doc['id'] + '/post', json=body)
    assert result.status_code == 200, result.text
    batch = workspace(client)['stock'][0]
    line, = report(client, '2026-07', source='HANDOVER')['details']
    assert line['unit_price'] == price and Decimal(line['amount']) == 15 * Decimal(price)
    check_return_chain(client, batch['id'], supplier['supplier_id'], 'HANDOVER', doc['id'], price, note)


def check_return_chain(client, batch, supplier_id, source, doc_id, price, note):
    returned = post(client, payload(client, 'SUPPLIER_RETURN', original_id=batch, batch_id=batch,
                                    quantity='3', business_date='2026-08-01'))
    replaced = post(client, payload(client, 'SUPPLIER_REPLACEMENT', original_id=returned['id'],
                                    quantity='2', business_date='2026-09-01'))
    post(client, payload(client, 'CORRECTION', original_id=replaced['id'], business_date='2026-10-01'))
    post(client, payload(client, 'CORRECTION', original_id=returned['id'], business_date='2026-11-01'))
    master = '/api/fabric-warehouse/master'
    record = next(r for r in client.get(master, params=dict(factory_id=FACTORY, kind='SUPPLIER')).json()['items']
                  if r['id'] == supplier_id)
    changed = client.post(master, json=dict(factory_id=FACTORY, request_id=str(uuid4()), kind='SUPPLIER',
        id=supplier_id, expected_revision=record['revision'], code=record['code'], name='改名后的供应商', status='ACTIVE', data=record['data']))
    assert changed.status_code == 200, changed.text
    for month, qty, correction in [('08', '-3', False), ('09', '2', False), ('10', '-2', True), ('11', '3', True)]:
        monthly = report(client, '2026-' + month, source=source)
        line, = monthly['details']
        assert monthly['totals'][0]['net_received'] == qty == line['quantity']
        assert (line['party_key'], line['party_name'], line['document_id']) == ('supplier:' + supplier_id, '改名后的供应商', doc_id)
        assert (line['registration_source'], line['correction'], line['supplier_return_policy']) == (source, correction, 'SUPPLIER_FREE')
        assert (line['unit_price'], line['price_unit'], line['currency'], line['price_note']) == (price, '码', 'CNY', note)
        assert not line['amount']
        assert line['purchase_price']['unit_price'] == '3.99'
        assert not report(client, '2026-' + month, source='MANUAL' if source == 'HANDOVER' else 'HANDOVER')['details']


def test_legacy_purchase_roll_resolves_frozen_price_and_supplier_for_later_months(client):
    supplier, _ = issuer(client, '采购供应商')
    source, inbound, _, _ = original(client, receipt_date='2026-07-18')
    assert len(inbound['batches']) == 2
    check_return_chain(client, inbound['batches'][1]['id'], supplier['supplier_id'], 'MANUAL', '', '5',
                       '本次入库录入；实收总量乘单价，整单四舍五入至两位小数')
    header, = report(client)['details']
    assert header['id'] == inbound['id'] and Decimal(header['quantity']) == 50


def test_unpriced_receipt_stays_unpriced_in_month_and_export(client):
    save(client, book([row(物料编码='NO-PRICE', 单价='', 订单日期='2026/7/18')]))
    source = stored(client)['items'][0]
    result = receive(client, source, request(source, receipt_date='2026-07-18'))
    assert result.status_code == 200, result.text
    month = report(client, '2026-07')
    line, = month['details']
    assert not line['unit_price'] and not line['amount']
    reply = client.get(MONTHLY + '/export', params=dict(factory_id=FACTORY, month='2026-07', version=month['version']))
    assert reply.status_code == 200, reply.text
    sheet = load_workbook(BytesIO(reply.content), data_only=True)['收发原单明细']
    assert '待补价' in [cell.value for cell in sheet[3]]


def test_all_channels_and_original_split_receipts_are_counted_once_and_exported(client, monkeypatch):
    party, headers = issuer(client)
    manual = post(client, payload(client, 'RECEIPT', item_code='01-01-00001', quantity='20',
                                 counterparty=party['name'], source_no='=SUM(1,1)', lot='LOT-1'))
    doc = confirmed(client, headers)
    url = BASE + '/documents/' + doc['id']
    detail = client.get(url, params={'factory_id': FACTORY})
    assert detail.status_code == 200, detail.text
    review = detail.json()['prior_receipts']['L1']
    body = posting(doc, 1, [receipt(amount='15')])
    body['manual_receipt_reviews'] = {'L1': review['review_token']}
    scan = client.post(url + '/post', json=body)
    assert scan.status_code == 200, scan.text
    # Purchasing-source physical receipt has two rolls/locations, but one header quantity.
    save(client, book([row(供应商=party['name'], 物料编码='01-01-00001', 单价=0, 订单日期='2026/7/18')]))
    source = stored(client)['items'][0]
    result = receive(client, source, request(source, receipt_date='2026-07-18'))
    assert result.status_code == 200, result.text
    first = post(client, payload(client, 'ISSUE', batch_id=manual['id'], quantity='5', counterparty='车间一'))
    _, request_headers = issuer(client, '车间一', 'REQUESTOR')
    issue_doc = confirmed(client, request_headers, source='ISSUE-SCAN-1')
    issue_body = posting(issue_doc, workspace(client)['revision'], [dict(line_id='L1', quantity='3', batch_id=manual['id'])])
    result = client.post(BASE + '/documents/' + issue_doc['id'] + '/post', json=issue_body)
    assert result.status_code == 200, result.text
    post(client, payload(client, 'RETURN', original_id=first['id'], quantity='1'))
    post(client, payload(client, 'TRANSFER', batch_id=manual['id'], location='A02', quantity='2'))
    post(client, payload(client, 'REQUEST', quantity='100', counterparty='车间一'))
    post(client, payload(client, 'RECEIPT', item_code='01-01-00001', unit='Pcs', material_category='ACCESSORY',
                         location='辅料位', quantity='2', counterparty='临时供应商'))
    before = workspace(client)
    result = report(client)
    total = next(r for r in result['totals'] if r['unit'] == '码')
    assert Decimal(total['net_received']) == 85
    assert Decimal(total['manual_received']) == 70 and Decimal(total['scan_received']) == 15
    assert total['net_issued'] == '8' and total['returned'] == '1' and total['net_outbound'] == '7'
    assert total['manual_outbound'] == '4' and total['scan_outbound'] == '3'
    assert Decimal(total['stock_change']) == 78
    assert next(r for r in result['totals'] if r['unit'] == 'Pcs')['net_received'] == '2'
    suppliers = [r for r in result['summary'] if r['direction'] == 'IN' and r['unit'] == '码']
    assert len(suppliers) == 1 and suppliers[0]['party_key'] == 'supplier:' + party['supplier_id']
    assert suppliers[0]['document_count'] == 3  # manual + scan + original header
    assert len(result['details']) == 7 and result['cutting_interface'] == 'PENDING'
    assert result['cutting_actuals_included'] is True
    procurement = next(r for r in result['details'] if r['origin'] == 'PROCUREMENT_RECEIVING')
    assert (procurement['unit_price'], procurement['price_unit'], procurement['currency']) == ('0', '码', 'CNY')
    assert procurement['purchase_price'] == {'unit_price': '0', 'price_unit': '码', 'currency': 'CNY'}
    assert workspace(client) == before  # a report does not write or advance a revision
    incoming = report(client, direction='IN', party_key='supplier:' + party['supplier_id'])
    assert Decimal(incoming['totals'][0]['net_received']) == 85
    scan_only = report(client, direction='IN', channel='SCAN')
    assert scan_only['totals'][0]['net_received'] == '15'
    assert report(client, direction='IN', source='HANDOVER')['details'] == scan_only['details']
    outgoing = report(client, direction='OUT')
    assert outgoing['summary'][0]['party_name'] == '车间一' and outgoing['totals'][0]['net_outbound'] == '7'
    assert not outgoing['closed'] and not outgoing['amounts_calculated']
    exported = client.get(MONTHLY + '/export', params=dict(factory_id=FACTORY, month='2026-07', version=result['version']))
    assert exported.status_code == 200, exported.text
    sheets = load_workbook(BytesIO(exported.content), data_only=False)
    source_cell = next(cell for cells in sheets['收发原单明细'] for cell in cells if cell.value == '=SUM(1,1)')
    assert source_cell.data_type == 's'
    assert any(cell.value == '01-01-00001' for cells in sheets['收发原单明细'] for cell in cells)
    assert any(cell.value == '0 元／码' for cells in sheets['收发原单明细'] for cell in cells)
    assert len(sheets['收发原单明细']['A']) == 9
    api = importlib.import_module('app.api.warehouse_operations')
    can = api.can
    with monkeypatch.context() as scoped_patch:
        scoped_patch.setattr(api, 'can', lambda actor, permission, *args: permission != 'fabric_warehouse:read' and can(actor, permission, *args))
        limited = report(client)
        assert all('purchase_price' not in item for item in limited['details'])
        assert next(item for item in limited['details'] if item['id'] == procurement['id'])['unit_price'] == '0'
        limited_export = client.get(MONTHLY + '/export', params=dict(factory_id=FACTORY, month='2026-07', version=limited['version']))
        assert limited_export.status_code == 200, limited_export.text
        limited_sheet = load_workbook(BytesIO(limited_export.content))['收发原单明细']
        assert all(cell.value != '追货表采购参考单价' for cell in limited_sheet[2])
    # The internal name grouping never grants public ownership of manual vouchers.
    public = client.get(BASE + '/external/monthly', headers=headers, params={'month': '2026-07'}).json()
    assert public['totals'][0]['month_net_received'] == '15' and public['unlinked_receipts'] == []
    # Same-name master identities cannot steal old manual vouchers or silently merge.
    database = importlib.import_module('app.db')
    master_model = importlib.import_module('app.models.fabric_master').FabricMasterRecord
    with database.SessionLocal() as db:
        db.add(master_model(id='same-name-other', factory_id=FACTORY, kind='SUPPLIER', code='OTHER',
            name=party['name'], status='ACTIVE', revision=1, data_json='{}', updated_at='2026-07-18'))
        db.commit()
    ambiguous = report(client, direction='IN')
    assert len([r for r in ambiguous['summary'] if r['unit'] == '码']) == 2
    unassigned = next(r for r in ambiguous['summary'] if r['party_key'] == 'supplier-name:' + party['name'])
    assert Decimal(unassigned['net_received']) == 20  # Old manual operation has no ID. Purchase receipt froze one.
    assert Decimal(ambiguous['totals'][1]['net_received']) == 85


def test_cross_month_receipt_and_issue_reversals_preserve_prior_month_and_source_channel(client):
    original = post(client, payload(client, 'RECEIPT', quantity='20', counterparty='供方A'))
    issue = post(client, payload(client, 'ISSUE', batch_id=original['id'], quantity='5', counterparty='裁床'))
    spare = post(client, payload(client, 'RECEIPT', quantity='4', counterparty='供方B'))
    july = report(client)
    post(client, payload(client, 'CORRECTION', original_id=issue['id'], business_date='2026-08-01'))
    post(client, payload(client, 'CORRECTION', original_id=spare['id'], business_date='2026-08-02'))
    assert report(client) == july
    august = report(client, '2026-08')
    assert august['totals'][0]['net_received'] == '-4'
    assert august['totals'][0]['net_outbound'] == '-5'
    assert august['totals'][0]['stock_change'] == '1'
    assert august['totals'][0]['issue_reversed'] == '5' and august['totals'][0]['receipt_reversed'] == '4'
    assert all(r['correction'] and r['channel'] == 'MANUAL' for r in august['details'])
    assert report(client, '2026-08', party_key='recipient:裁床')['totals'][0]['net_outbound'] == '-5'
    assert report(client, direction='OUT', party_key='supplier-name:供方A')['details'] == []
    old_version = july['version']
    post(client, payload(client, 'RECEIPT', item_code='NEW', quantity='1', counterparty='供方C'))
    assert client.get(MONTHLY + '/export', params=dict(factory_id=FACTORY, month='2026-07', version=old_version)).status_code == 409


def test_return_reversals_update_both_reports_in_their_own_month(client):
    source, inbound, _, _ = original(client)
    issue = post(client, payload(client, 'ISSUE', batch_id=inbound['batches'][0]['id'], quantity='6',
                                 business_date='2026-10-10', counterparty='车间一'))
    returned = post(client, payload(client, 'RETURN', original_id=issue['id'], quantity='2', business_date='2026-10-11'))
    same_month = post(client, payload(client, 'CORRECTION', original_id=returned['id'], business_date='2026-10-12'))
    replacement = post(client, payload(client, 'RETURN', original_id=issue['id'], quantity='2', business_date='2026-10-31'))
    next_month = post(client, payload(client, 'CORRECTION', original_id=replacement['id'], business_date='2026-11-01'))

    october = report(client, '2026-10', direction='OUT')
    assert october['totals'][0]['returned'] == '0' and october['totals'][0]['net_outbound'] == '6'
    assert {row['id']: Decimal(row['quantity']) for row in october['details'] if row['kind'] == 'RETURN'} == {
        returned['id']: Decimal(2), same_month['id']: Decimal(-2),
    }
    november = report(client, '2026-11')
    correction, = [row for row in november['details'] if row['correction']]
    assert {row['id'] for row in november['details']} == {replacement['id'], next_month['id']}
    assert correction['id'] == next_month['id'] and correction['original_id'] == replacement['id']
    assert correction['kind'] == 'RETURN' and correction['correction'] and correction['party_name'] == '车间一'
    assert correction['unit'] == '码' and Decimal(correction['quantity']) == -2
    assert november['totals'][0]['returned'] == '0' and november['totals'][0]['net_outbound'] == '0'
    assert november['totals'][0]['stock_change'] == '0'

    october_order = order_report(client, date_from='2026-10-01', date_to='2026-10-31')
    assert Decimal(october_order['rows'][0]['balance']) == 46
    november_order = order_report(client, date_from='2026-11-01', date_to='2026-11-30')
    row, = november_order['rows']
    correction, = november_order['details']
    assert row['source_line_id'] == source['id'] and Decimal(row['opening']) == 46
    assert Decimal(row['adjustment']) == -2 and Decimal(row['balance']) == stock_total(client) == 44
    assert correction['mode'] == 'ADJUSTMENT' and correction['label'] == '退料冲销'
    assert correction['id'] == next_month['id'] and correction['original_id'] == replacement['id']
    assert correction['recipient'] == '车间一' and correction['item_code'] == row['item_code']


def test_internal_report_requires_scoped_read_and_never_accepts_supplier_token(client, monkeypatch):
    assert client.get(MONTHLY, params=dict(factory_id='huakang-d', month='2026-07')).status_code == 422
    assert client.get(MONTHLY, params=dict(factory_id=FACTORY, month='2026-13')).status_code == 422
    assert client.get(MONTHLY, params=dict(factory_id=FACTORY, month='2026-07', channel='CUTTING')).status_code == 422
    assert client.get(MONTHLY + '/export', params=dict(factory_id=FACTORY, month='2026-07', direction='OTHER')).status_code == 422
    api = importlib.import_module('app.api.warehouse_operations')
    with monkeypatch.context() as scoped_patch:
        scoped_patch.setattr(api, 'can', lambda *args, **kwargs: False)
        assert client.get(MONTHLY, params=dict(factory_id=FACTORY, month='2026-07')).status_code == 403
    _, headers = issuer(client)
    client.cookies.clear()
    assert client.get(MONTHLY, headers=headers, params=dict(factory_id=FACTORY, month='2026-07')).status_code == 401
    assert client.get(MONTHLY + '/export', headers=headers, params=dict(factory_id=FACTORY, month='2026-07')).status_code == 401


def test_search_unit_and_date_filters_aggregate_and_export_the_same_signed_evidence(client):
    original = post(client, payload(client, 'RECEIPT', quantity='0.100001', source_no='DN-0007', counterparty='供方甲'))
    post(client, payload(client, 'CORRECTION', original_id=original['id'], business_date='2026-07-20'))
    post(client, payload(client, 'RECEIPT', quantity='2', source_no='DN-0007', counterparty='供方甲',
                         item_code='PCS-1', unit='Pcs', material_category='ACCESSORY', location='辅料位'))
    post(client, payload(client, 'RECEIPT', quantity='100', source_no='DN-OTHER', counterparty='供方乙'))
    before = workspace(client)
    filters = dict(search=' dn-0007 ', unit='码', date_order='DESC')
    result = report(client, **filters)
    assert len(result['summary']) == 1 and len(result['details']) == 2
    assert result['summary'][0]['document_count'] == 1
    assert Decimal(result['totals'][0]['net_received']) == 0
    assert Decimal(result['totals'][0]['received']) == Decimal('0.100001')
    assert result['details'][0]['correction'] and result['details'][0]['quantity'] == '-0.100001'
    assert result['units'] == ['Pcs', '码']
    assert len(result['parties']) == 2  # narrowing must not lose the option to switch party
    assert len(report(client, search=original['id'])['details']) == 2
    assert len(report(client, search='供方甲', unit='Pcs')['details']) == 1
    assert report(client, search='not-present')['totals'] == []
    assert report(client, search='dn-0007', unit='码', date_order='ASC')['details'][0]['id'] == original['id']
    exported = client.get(MONTHLY + '/export', params=dict(factory_id=FACTORY, month='2026-07', version=result['version'], **filters))
    assert exported.status_code == 200, exported.text
    sheets = load_workbook(BytesIO(exported.content), data_only=False)
    assert sheets['收发原单明细'].max_row == 4
    assert sheets['收发数量汇总'].max_row == 3
    assert workspace(client) == before
    mismatch = client.get(MONTHLY + '/export', params=dict(factory_id=FACTORY, month='2026-07', version=result['version'], search='DN-OTHER'))
    assert mismatch.status_code == 409
    for query in ({'date_order': 'INVALID'}, {'search': 'x' * 129}, {'unit': 'x' * 33}):
        assert client.get(MONTHLY, params=dict(factory_id=FACTORY, month='2026-07', **query)).status_code == 422
