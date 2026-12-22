"""Cutover subcontract returns, including business dates and subsequent reversals."""
from decimal import Decimal
from io import BytesIO

import pytest
from openpyxl import load_workbook

from test_fabric_cutover import BASE, CUTOVER, FACTORY, context, model, sample, success, upload, workbook
from test_fabric_subcontract import ROOT
from test_fabric_subcontract_m4 import request
from test_molding_sample_api import login_as
from test_warehouse_operations import workspace
from warehouse_location_fixtures import make_client


@pytest.fixture
def carried(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        rows = [r for r in sample() if r[0] != model.SUBCONTRACT]
        mill = next(v for _, key, v in rows if key == 'processor-001')
        mill.update(processes='捆条', name='演练捆条厂')
        # A supplier with the same name must not receive the processor's returns.
        next(v for _, key, v in rows if key == 'supplier-001')['name'] = mill['name']

        def send(order, slip, customer, planned, raw='2'):
            return (model.SUBCONTRACT, slip, dict(
                processor='CUT-MILL', process='捆条', voucher=order, send_voucher=slip, customer=customer,
                code='CUT-RAW', output='CUT-FINISH', raw=raw, raw_outside='2', quantity=planned,
                uncounted='0', expected='2026-11-06', price_kind='计价', price='5', currency='CNY'))

        rows.extend([send('FULL', 'A', '客户甲', '2'), send('MIX', 'B', '客户甲', '4'),
                     send('MIX', 'C', '客户乙', '0'), send('LIMIT', 'D', '客户甲', '1', raw='3')])
        template = client.get(CUTOVER + '/template', params=FACTORY)
        content, fields = workbook(template.content, rows), context()
        preview = success(upload(client, 'preview', content, fields))
        success(upload(client, 'apply', content, fields, token=preview['token'], confirmations=list(model.CHECK_KINDS)))
        yield client


def order(client, source):
    view = success(client.get(ROOT, params=FACTORY))
    return next(row for row in view['orders'] if row['source_no'] == source)


def act(client, source, kind, target, day, voucher, **values):
    path = '/orders/' + order(client, source)['id'] + '/actions'
    return request(client, path, kind=kind, target_id=target, business_date=day, voucher=voucher, **values)


def put_back(client, source, slip, day, voucher, qty='1'):
    target = next(e['id'] for e in order(client, source)['events'] if e['kind'] == 'SEND' and e['voucher'] == slip)
    return act(client, source, 'RAW_RETURN', target, day, voucher, quantity=qty, lot=voucher, location_id='fabric-A01')


def reverse(client, source, voucher):
    event = next(e for e in order(client, source)['events'] if e['voucher'] == voucher)
    return success(act(client, source, 'VOID', event['id'], '2026-12-03', '更正' + voucher, reason='原退料有误'))


def test_full_return_clears_factory_balance_only_until_reversal(carried):
    client = carried
    key = order(client, 'FULL')['id']

    def check(month, opening, closing, current):
        summary = success(client.get(BASE + '/dashboard-summary', params=FACTORY | {'include_queue': True}))
        tracked = next(r for r in summary['subcontract']['items'] if r['id'] == key)
        assert tracked['outside'] == current
        output = order(client, 'FULL')['outputs'][0]
        assert output['outstanding'] == '2'
        response = client.get(ROOT + '/export', params=FACTORY | {'month': month})
        assert response.status_code == 200
        book = load_workbook(BytesIO(response.content), data_only=True)
        # MIX and LIMIT still owe 4 + 1 yards on both sides of the December boundary.
        for sheet, offset in [('原委外单明细', 0), ('加工厂汇总', 5)]:
            data = list(book[sheet].values)
            line, = [dict(zip(data[1], row, strict=True)) for row in data[2:]
                     if '产物' in row and (sheet == '加工厂汇总' or key in row)]
            assert (line['期初在厂'], line['期末在厂欠料'], line['期末总欠']) == (
                opening + (offset if month == '2026-12' else 0), closing + offset, 2 + offset)

    success(put_back(client, 'FULL', 'A', '2026-11-04', '退1'))
    check('2026-11', 0, 2, True)
    success(put_back(client, 'FULL', 'A', '2026-11-08', '退2'))
    check('2026-11', 0, 0, False)
    reverse(client, 'FULL', '退2')
    check('2026-12', 0, 2, True)
    check('2026-11', 0, 0, True)


def test_receipt_inherits_only_positive_sends_on_receipt_day(carried):
    client = carried

    def receive(day, voucher):
        output = order(client, 'MIX')['outputs'][0]['id']
        return success(act(client, 'MIX', 'DELIVER_AND_RECEIVE', output, day, voucher, quantity='1',
                           received_quantity='1', location_id='fabric-A01', lot=voucher))

    success(put_back(client, 'MIX', 'B', '2026-11-04', '甲退1'))
    assert order(client, 'MIX')['customer_name'] == ''
    success(put_back(client, 'MIX', 'B', '2026-11-08', '甲退2'))
    current = order(client, 'MIX')
    assert current['customer_name'] == '客户乙'
    assert {r['source_no']: r['customer_name'] for r in current['inputs']} == {'B': '客户甲', 'C': '客户乙'}
    remaining = next(e for e in current['events'] if e['voucher'] == 'C')
    first = receive('2026-11-09', '点收1')
    assert first['customer_name'] == '客户乙'
    assert receive('2026-11-06', '补录1')['customer_name'] == ''
    reverse(client, 'MIX', '甲退2')
    assert order(client, 'MIX')['customer_name'] == ''
    assert receive('2026-12-04', '点收2')['customer_name'] == ''
    assert receive('2026-11-10', '补录2')['customer_name'] == '客户乙'
    batch = next(b for b in workspace(client)['stock'] if b['id'] == first['stock_id'])
    assert batch['customer_name'] == '客户乙' and batch['subcontract_source_ids'] == [remaining['stock_id']]


def test_backdated_returns_cannot_spend_a_future_reversal(carried):
    client = carried
    success(put_back(client, 'LIMIT', 'D', '2026-11-10', '原退', '1.5'))
    reverse(client, 'LIMIT', '原退')
    before = workspace(client)
    for day in ('2026-11-05', '2026-11-15'):
        blocked = put_back(client, 'LIMIT', 'D', day, '补退', '0.500001')
        assert blocked.status_code == 409 and '可退' in blocked.json()['detail'], blocked.text
        duplicate = put_back(client, 'LIMIT', 'D', day, '原退', '0.25')
        assert duplicate.status_code == 409 and '已登记' in duplicate.json()['detail'], duplicate.text
    assert workspace(client)['revision'] == before['revision']
    success(put_back(client, 'LIMIT', 'D', '2026-11-05', '补退', '0.5'))
    success(put_back(client, 'LIMIT', 'D', '2026-12-03', '原退', '1.5'))
    assert Decimal(order(client, 'LIMIT')['inputs'][0]['net_sent']) == 1


def test_carried_return_cannot_be_partly_voided(carried):
    client = carried
    success(put_back(client, 'FULL', 'A', '2026-11-10', '原退'))
    event = next(e for e in order(client, 'FULL')['events'] if e['voucher'] == '原退')
    before = workspace(client)['revision']
    result = act(client, 'FULL', 'VOID', event['id'], '2026-11-11', '更正原退', reason='录错', quantity='0.5')
    assert result.status_code == 422 and '整笔' in result.json()['detail'], result.text
    assert workspace(client)['revision'] == before
    reverse(client, 'FULL', '原退')
    assert order(client, 'FULL')['inputs'][0]['net_sent'] == '2'


def test_carried_return_uses_processor_identity_and_stays_inbound(carried):
    client = carried
    processor = order(client, 'FULL')['processor']
    saved = success(put_back(client, 'FULL', 'A', '2026-11-04', '退料'))
    reversal = reverse(client, 'FULL', '退料')
    for month, operation, qty, closing in [('2026-11', saved, '1', '65.00'), ('2026-12', reversal, '-1', '60.00')]:
        query = FACTORY | {'month': month}
        report = success(client.get(BASE + '/monthly', params=query))
        row = next(r for r in report['details'] if r['id'] == operation['stock_id'])
        assert (row['party_key'], row['party_name'], row['supplier_id']) == (
            'processor-in:' + processor['id'], processor['name'], '')
        assert (row['direction'], row['kind_label'], row['quantity']) == ('IN', '委外原料退回', qty)
        group, = report['summary']
        assert group['net_received'] == qty and group['net_outbound'] == '0'
        exported = client.get(BASE + '/monthly/export', params=query | {'version': report['version']})
        assert exported.status_code == 200
        book = load_workbook(BytesIO(exported.content), data_only=True)
        summary = list(book['收发数量汇总'].values)
        data = dict(zip(summary[1], summary[2], strict=True))
        assert (data['往来方'], data['往来方类型'], data['净实收']) == (processor['name'], '加工厂', int(qty))
        sheet = list(book['收发原单明细'].values)
        detail = dict(zip(sheet[1], sheet[2], strict=True))
        assert (detail['库存凭证'], detail['分组依据'], detail['净实收'], detail['净发料']) == (
            operation['stock_id'], '委外加工厂编号', int(qty), 0)
        money, = success(client.get(BASE + '/month-close', params=query))['warehouse']
        assert money['closing'] == closing
