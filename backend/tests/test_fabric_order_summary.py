import importlib
from decimal import Decimal
from uuid import uuid4
from unittest.mock import patch
import pytest
from test_material_handover import client
from test_fabric_receipt_corrections import original, reverse
from test_warehouse_operations import workspace, payload, post
from test_material_handover_procurement import source_book, issuer, confirmed, workbook, linked_part, send
from test_fabric_procurement_tracking import save
from test_fabric_procurement import stored
from test_fabric_receiving import request, receive


def report(client, **params):
    response = client.get('/api/warehouse-operations/fabric/order-summary', params={'factory_id': 'huakang-c', **params})
    assert response.status_code == 200, response.text
    return response.json()


def total(client):
    return sum((Decimal(row['quantity']) for row in workspace(client)['stock']), Decimal(0))


def test_original_split_receipt_issue_reversal_return_transfer_and_period_balance(client):
    source, receipt, _, _ = original(client)
    batch = receipt['batches'][0]['id']
    issue = post(client, payload(client, 'ISSUE', batch_id=batch, quantity='8', business_date='2026-10-10', counterparty='裁床一'))
    wh = importlib.import_module('app.services.warehouse_operations')
    with patch.object(wh, 'initial_stock', wraps=wh.initial_stock) as read_batches:
        view = workspace(client)
    read_batches.assert_called_once()
    receipt_line = next(r for r in view['original_receipts'] if r['id'] == batch)
    balance = next(r for r in view['stock'] if r['id'] == batch)
    assert Decimal(receipt_line['data']['quantity']) == Decimal(balance['quantity']) + 8
    post(client, payload(client, 'CORRECTION', original_id=issue['id'], reason='领用方录错', business_date='2026-10-11'))
    issue2 = post(client, payload(client, 'ISSUE', batch_id=batch, quantity='6', business_date='2026-10-11', counterparty='车间二'))
    returned = post(client, payload(client, 'RETURN', original_id=issue2['id'], quantity='2', business_date='2026-10-11'))
    transfer = post(client, payload(client, 'TRANSFER', batch_id=returned['id'], quantity='1', location='A02', business_date='2026-10-12'))
    post(client, payload(client, 'CORRECTION', original_id=transfer['id'], reason='目标仓位录错', business_date='2026-10-12'))
    result = report(client, date_from='2026-10-01', date_to='2026-10-31')
    assert len(result['rows']) == 1
    row = result['rows'][0]
    assert row['source_line_id'] == source['id']
    assert {key: Decimal(row[key]) for key in ('opening', 'inbound', 'outbound', 'adjustment', 'balance')} == dict(opening=50, inbound=0, outbound=6, adjustment=2, balance=46)
    assert Decimal(row['balance']) == total(client)
    assert [Decimal(row['quantity']) for row in result['details'] if row['mode'] == 'OUTBOUND'] == [Decimal(6), Decimal(-8), Decimal(8)]
    assert len([row for row in result['details'] if row['mode'] == 'ADJUSTMENT']) == 3
    assert all(Decimal(row['quantity']) == 0 for row in result['details'] if '调仓' in row['label'])
    # Recipient search selects the order identity, never omits its earlier receipt.
    found = report(client, date_from='2026-10-01', search='车间二')
    assert found['rows'][0]['opening'] == row['opening'] and found['rows'][0]['balance'] == row['balance']
    assert len(found['details']) == len(result['details'])


def test_cross_month_original_receipt_correction_and_same_paper_reentry(client):
    source, receipt, _, _ = original(client)
    assert reverse(client, receipt)[0].status_code == 200
    source = stored(client)['items'][0]
    assert receive(client, source, request(source, receipt_date='2026-10-10', batches=[dict(quantity='7', location='A01', dye_lot='1')])).status_code == 200
    september = report(client, date_to='2026-09-30')['rows'][0]
    october = report(client, date_from='2026-10-01', date_to='2026-10-31')['rows'][0]
    assert Decimal(september['inbound']) == 50 and Decimal(september['balance']) == 50
    assert Decimal(october['opening']) == 50 and Decimal(october['inbound']) == -43 and Decimal(october['balance']) == total(client) == 7


def test_linked_scan_and_unlinked_manual_units_are_distinct_and_not_double_counted(client):
    save(client, source_book())
    _, headers = issuer(client)
    doc = confirmed(client, headers, workbook(rows=[['01-01-00001', '测试布料', '100', '码', 'LOT-1']]))
    send(client, doc, [linked_part(client, doc, '80')])
    direct = post(client, payload(client, 'RECEIPT', unit='件', material_category='ACCESSORY',
                                  location='辅料位', quantity='3', lot=''))
    post(client, payload(client, 'ISSUE', batch_id=direct['id'], quantity='1'))
    result = report(client)
    assert len(result['rows']) == 2
    assert {row['unit']: Decimal(row['balance']) for row in result['totals']} == {'码': Decimal(80), '件': Decimal(2)}
    assert sum(Decimal(row['balance']) for row in result['rows']) == total(client)
    assert any(not row['linked'] and not row['order_no'] for row in result['rows'])
    assert len([row for row in result['details'] if row['mode'] == 'INBOUND']) == 2
    linked = next(row for row in result['rows'] if row['linked'])
    assert linked['supplier'] == '测试供应商' and linked['order_no']
    subset = report(client, supplier='测试供应商')
    assert len(subset['rows']) == 1 and subset['rows'][0]['key'] == linked['key']


def test_cutover_pending_return_counts_only_actual_movements_across_months(client):
    from test_fabric_cutover import BASE, CUTOVER, FACTORY, context, model, sample, success, upload, workbook

    # Net opening stock is 12 + 2. The old return is a claim on the supplier, already off-site.
    selected = {'unit-001', 'item-001', 'supplier-001', 'place-001', 'stock-001', 'stock-002', 'return-001'}
    template = client.get(CUTOVER + '/template', params=FACTORY)
    content = workbook(template.content, [row for row in sample() if row[1] in selected])
    fields = context()
    preview = success(upload(client, 'preview', content, fields))
    applied = success(upload(client, 'apply', content, fields, token=preview['token'],
                             confirmations=list(model.CHECK_KINDS)))
    batch = success(client.get(CUTOVER + '/batches/' + applied['id'], params=FACTORY))
    ids = {row['source_id']: row['target'] for row in batch['rows']}
    carry = ids['return-001']

    def check(balance, pending, month):
        result = report(client, search='CUT-RAW')
        unit, = result['totals']
        assert Decimal(unit['balance']) == total(client) == balance
        inventory = success(client.get(BASE + '/customer-inventory', params=FACTORY | dict(customer='客户甲')))
        assert sum(Decimal(row['quantity']) for row in inventory['units']) == balance
        assert carry not in {row['id'] for row in result['details']}
        close = success(client.get(BASE + '/month-close', params=FACTORY | dict(month=month, view='pending')))
        assert {r['id']: r['pending'] for r in close['pending']['records']} == pending

    def replace(day, lot):
        post(client, payload(client, 'SUPPLIER_REPLACEMENT', original_id=carry, quantity='1',
                             business_date=day, location='CUT-A01', location_id=ids['place-001'], lot=lot))

    check(14, {carry: '2'}, '2026-11')
    replace('2026-11-07', 'A')
    check(15, {carry: '1'}, '2026-11')
    replace('2026-12-01', 'B')
    check(16, {}, '2026-12')

    root = ids['stock-001']
    returned = post(client, payload(client, 'SUPPLIER_RETURN', original_id=root, batch_id=root,
                                    business_date='2026-12-02', quantity='3'))
    check(13, {returned['id']: '3'}, '2026-12')
    post(client, payload(client, 'CORRECTION', original_id=returned['id'], business_date='2026-12-03'))
    check(16, {}, '2026-12')

    november, = report(client, date_to='2026-11-30')['totals']
    december = report(client, date_from='2026-12-01', date_to='2026-12-31')
    assert november['balance'] == december['totals'][0]['opening'] == '15'
    assert [row['quantity'] for row in december['details']] == ['3', '-3', '1']


@pytest.mark.parametrize('next_action', ['ISSUE', 'CORRECTION'])
def test_cutover_unsigned_issue_and_later_cutting_return_share_the_new_batch(next_action):
    from app.services import warehouse_operations as wh
    from app.services.cutting_materials import SOURCE
    from app.services.fabric_order_summary import collect, summarize

    stock = {}
    entries = {'request': dict(id='request', kind='REQUEST', sequence=1, issued_quantity='0',
                               business_date='2026-11-01', data=dict(cutting_request={'line_id': 'C-1'}, quantity='4'))}

    def apply(key, kind, day, **data):
        entry = dict(id=key, kind=kind, business_date=day, sequence=len(entries) + 1,
                     data=dict(source_no='纸单-' + key, reason='核对原单', **data))
        wh.apply_entry(stock, entries, entry, 'fabric')

    snapshot = dict(id='old-roll', original_batch_id='old-roll', item_code='CUT-RAW', item_name='甲坯布',
                    material_category='FABRIC', unit='码', counterparty='裁床', lot='', roll_no='', process_state='',
                    source_document='旧裁床发料02')
    apply('old-issue', 'ISSUE', '2026-11-01', quantity='4', original_id='request', counterparty='裁床',
          source_system=SOURCE, batch_snapshot=snapshot, cutover_carry={'source_id': 'old-roll'}, carry_kind='裁床已发未签')
    apply('signed', 'CUTTING_RECEIPT', '2026-11-02', original_id='old-issue', quantity='4')
    apply('new-return', 'RETURN', '2026-12-01', original_id='old-issue', quantity='1', location='A01', lot='C1', roll_no='')
    if next_action == 'ISSUE':
        apply('reissue', 'ISSUE', '2026-12-02', batch_id='new-return', original_id='', quantity='1',
              counterparty='车间', allocations=[])
    else:
        apply('void', 'CORRECTION', '2026-12-02', original_id='new-return')

    events = collect([], entries, stock)
    assert [row['stock_change'] for row in events] == ['1', '-1']
    assert all(row['stock_batch_id'] == 'new-return' for row in events)
    result = summarize(events, date_from='2026-12-01', search='旧裁床发料02')
    row, = result['rows']
    assert row['document_count'] == 2
    assert row['opening'] == row['balance'] == stock['new-return']['quantity'] == '0'


def test_order_summary_scope_and_invalid_dates_are_read_only(client, monkeypatch):
    assert client.get('/api/warehouse-operations/fabric/order-summary', params={'factory_id': 'huakang-a'}).status_code == 422
    for params in ({'date_from': '2026-02-30'}, {'date_from': '2026-10-10', 'date_to': '2026-10-01'}):
        assert client.get('/api/warehouse-operations/fabric/order-summary', params={'factory_id': 'huakang-c', **params}).status_code == 422
    assert total(client) == 0
    api = importlib.import_module('app.api.warehouse_operations')
    monkeypatch.setattr(api, 'can', lambda *args, **kwargs: False)
    assert client.get('/api/warehouse-operations/fabric/order-summary', params={'factory_id': 'huakang-c'}).status_code == 403
