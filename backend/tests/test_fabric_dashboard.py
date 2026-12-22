from fabric_paper_fixtures import paper_requirements
import importlib
from datetime import datetime
from decimal import Decimal
from uuid import uuid4

from test_fabric_master_chase import master
from test_fabric_manual_receipts import INTAKE, manual_body, registered, supplier_record
from test_fabric_procurement import BASE as PURCHASE, book, row, stored
from test_fabric_procurement_tracking import save
from test_fabric_receiving import receive, request
from test_fabric_receipt_history import history
from test_material_handover import BASE as HANDOVER, client, confirmed, issuer, workbook
from test_material_handover_procurement import linked_part, send, source_book
from test_molding_sample_api import login_as
from test_raw_material_api import create_fixed_position_user, login_fixed_position_user
from test_warehouse_operations import BASE, payload, post, workspace
from warehouse_location_fixtures import make_client


FACTORY = 'huakang-c'
DAY = '2026-09-18'
PARAMS = {'factory_id': FACTORY}
DASHBOARD = BASE + '/fabric/dashboard-summary'
BUDGET = BASE + '/fabric/receipt-budget'
SUBCONTRACT = BASE + '/fabric/subcontract'


def result(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def test_foreign_budget_uses_month_rate_at_full_decimal_precision():
    from app.services.fabric_dashboard import budget_total
    rates = dict(hkd_to_cny='0.92', usd_to_cny='7.2')
    assert budget_total({'CNY': Decimal('2517.20')}, rates, 'USD') == Decimal('349.61')
    assert budget_total({'CNY': Decimal('2517.20')}, rates, 'HKD') == Decimal('2736.09')
    assert budget_total({'CNY': Decimal('999999999999999998000000.00')}, {'usd_to_cny': '0.000001'}, 'USD') == Decimal('999999999999999998000000000000.00')


def test_budget_uses_current_effective_purchase_receipts_in_cny(monkeypatch):
    orders = [
        ('PLAN-1', '码', '10', '50', 'CNY', DAY),
        ('PLAN-10', '码', '4', '100', 'CNY', DAY),
        ('PLAN-2', '码', '6', '20', 'CNY', DAY),
        ('PLAN-3', '千克（按供应商送货单的复合计量单位）', '7', '', '', DAY),
        ('PLAN-4', '码', '5', '500', 'CNY', '2026-08-30'),
    ]
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        dashboard = importlib.import_module('app.services.fabric_dashboard')
        monkeypatch.setattr(dashboard, 'business_now', lambda: datetime(2026, 9, 20, 10))
        save(client, book([row(订单号=order, 采购明细ID=order, 基本单位=unit,
                              订单数量=qty, 交货明细='', 入库数量=0, 单价='')
                           for order, unit, qty, _, _, _ in orders]))
        lines = {line['facts']['order_no']: line for line in stored(client)['items']}
        posted = {}
        for order, unit, qty, price, currency, day in orders:
            line = lines[order]
            receipt = request(line, receipt_date=day, delivery_reference=order + '-DN',
                delivery_quantity=qty, batches=[dict(quantity=qty, location='A01', dye_lot=order)],
                **(dict(unit_price=price, currency=currency, price_unit=unit) if price else {}))
            posted[order] = result(receive(client, line, receipt))
        post(client, payload(client, 'RECEIPT', source_no='UNLINKED', business_date=DAY))

        view = result(client.get(DASHBOARD, params=PARAMS))
        assert view['month'] == '2026-09' and view['budget'] is None
        assert view['receipts'] == {
            'priced': [{'currency': 'CNY', 'amount': '3520.00'}],
            'unpriced': [{'unit': orders[3][1], 'quantity': '7'}], 'unpriced_count': 1,
        }
        closed = stored(client, located_order_no='PLAN-1')['items']
        assert [(line['id'], Decimal(line['warehouse_outstanding_quantity'])) for line in closed] == [
            (lines['PLAN-1']['id'], Decimal(0)),
        ]
        assert not stored(client, view='OUTSTANDING', purchase_id=closed[0]['id'])['items']
        linked = history(client, purchase_id=closed[0]['id'])['items']
        assert [(r['id'], r['purchase_source_id']) for r in linked] == [(posted['PLAN-1']['id'], closed[0]['id'])]
        assert result(client.get(PURCHASE + '/lines/' + linked[0]['purchase_source_id'], params=PARAMS))['id'] == closed[0]['id']

        original = posted['PLAN-10']
        reverse_path = PURCHASE + '/receipts/' + original['id']
        preview = result(client.get(reverse_path + '/reversal-preview', params=PARAMS))
        result(client.post(reverse_path + '/reverse', json={**PARAMS, 'request_id': str(uuid4()),
            'business_date': DAY, 'expected_revision': preview['expected_revision'], 'reason': '测试冲销', 'confirmed': True}))
        totals = result(client.get(DASHBOARD, params=PARAMS))['receipts']
        assert totals['priced'] == [{'currency': 'CNY', 'amount': '3120.00'}]


def test_budget_maintains_its_own_revisions_and_enforces_scope(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        current = result(client.get(DASHBOARD, params=PARAMS))
        revision = workspace(client)['revision']
        command = {**PARAMS, 'month': current['month'], 'currency': 'CNY', 'amount': '1000',
                   'expected_revision': 0, 'request_id': str(uuid4())}
        saved = result(client.post(BUDGET, json=command))
        assert saved['amount'] == '1000.00' and saved['revision'] == 1
        assert result(client.post(BUDGET, json=command)) == saved
        result(client.post(BUDGET, json={**command, 'amount': '1100'}), 409)
        result(client.post(BUDGET, json={**command, 'request_id': str(uuid4())}), 409)
        result(client.post(BUDGET, json={**command, 'factory_id': 'huakang-b'}), 422)
        result(client.post(BUDGET, json={**command, 'amount': '0', 'expected_revision': 1, 'request_id': str(uuid4())}), 422)
        updated = result(client.post(BUDGET, json={**command, 'currency': 'HKD', 'amount': '1100.50',
            'expected_revision': 1, 'request_id': str(uuid4())}))
        assert updated['revision'] == 2 and updated['currency'] == 'HKD'
        view = result(client.get(DASHBOARD, params=PARAMS))
        assert view['budget'] == updated
        assert view['budget_rate_missing'] and view['budget_spent'] is None
        assert workspace(client)['revision'] == revision

        create_fixed_position_user('budget_keeper', 'position_warehouse_keeper', 'pmc-warehouse', factory_id=FACTORY)
        create_fixed_position_user('budget_other', 'position_warehouse_keeper', 'pmc-warehouse', factory_id='huakang-b')
        login_fixed_position_user(client, 'budget_keeper')
        assert result(client.get(DASHBOARD, params=PARAMS))['can_manage_budget'] is False
        result(client.post(BUDGET, json={**command, 'expected_revision': 2, 'request_id': str(uuid4())}), 403)
        login_fixed_position_user(client, 'budget_other')
        result(client.get(DASHBOARD, params=PARAMS), 403)


def test_pending_purchase_reminder_matches_history_across_receipt_types_and_reversals(client, monkeypatch):
    from test_material_handover import receipt
    dashboard = importlib.import_module('app.services.fabric_dashboard')
    monkeypatch.setattr(dashboard, 'business_now', lambda: datetime(2026, 8, 3, 10))

    def check(expected):
        before = workspace(client)['revision']
        count = result(client.get(DASHBOARD, params=PARAMS))['pending_purchase_count']
        assert count == history(client, purchase_status='PENDING')['total'] == expected
        assert workspace(client)['revision'] == before

    _, headers = issuer(client)
    check(0)
    body = manual_body(client, supplier_record(client), delivery_reference='MANUAL-Q')
    refused_body = {**body, 'delivery_reference': 'MANUAL-Q-REFUSED'}
    refused = registered(client, {**refused_body, 'request_id': str(uuid4()), 'batches': [
        {**body['batches'][0], 'quantity': '0', 'counted_quantity': '10', 'rejected_quantity': '10'}]})
    assert not refused['stock_posted']
    check(0)
    # Reusing a fully returned roll is blocked. The redelivery has its own delivery note.
    blocked = client.post(INTAKE, json={**refused_body, 'request_id': str(uuid4())})
    assert blocked.status_code == 409 and '已退回供应商' in blocked.json()['detail']
    check(0)
    manual = registered(client, body)
    assert len(manual['batches']) == 2
    check(1)
    doc = confirmed(client, headers, workbook(rows=[['02-02', '其他布料', 4, '码', 'LOT-1']]), source='SCAN-Q')
    posted, _ = send(client, doc, [dict(receipt(amount='4'), roll_no='S1', procurement_pending_reason='采购单号待核对')])
    check(2)
    post(client, payload(client, 'CORRECTION', original_id=posted['movements'][0]['operation_id'],
                         reason='收货凭证录错', confirmed=True))
    check(1)
    route = importlib.import_module('app.api.warehouse_operations')
    original_can = route.can
    monkeypatch.setattr(route, 'can', lambda actor, permission, *args:
                        permission != 'fabric_warehouse:read' and original_can(actor, permission, *args))
    assert 'pending_purchase_count' not in result(client.get(DASHBOARD, params=PARAMS))


def test_receipt_budget_distinguishes_confirmed_intake_price_from_scan_reference(client, monkeypatch):
    dashboard = importlib.import_module('app.services.fabric_dashboard')
    monkeypatch.setattr(dashboard, 'business_now', lambda: datetime(2026, 7, 20, 10))
    save(client, source_book())
    _, headers = issuer(client)
    document = confirmed(client, headers, workbook(
        ['物料编码', '物料名称', '数量', '单位', '单价', '计价单位', '币种', '单价依据'],
        [['01-01-00001', '测试布料', '40', '码', '50', '码', 'HKD', '送货单参考价']]))
    first = dict(linked_part(client, document, '3'), roll_no='SCAN-1')
    second = dict(linked_part(client, document, '5'), location_id='fabric-A02', roll_no='SCAN-2')
    send(client, document, [first, second])
    assert result(client.get(DASHBOARD, params=PARAMS))['receipts'] == {
        'priced': [{'currency': 'CNY', 'amount': '31.92'}], 'unpriced': [], 'unpriced_count': 0,
    }

    manual = registered(client, manual_body(client, supplier_record(client),
        delivery_reference='M1-ACTUAL-PRICE', unit_price='5', price_unit='码', currency='CNY'))
    assert result(client.get(DASHBOARD, params=PARAMS))['pending_purchase_count'] == 1
    url = HANDOVER + '/receipts/' + manual['operation_id']
    review = result(client.get(url + '/purchase-review', params=PARAMS))
    choice, = review['sources']
    result(client.post(url + '/purchase-link', json={**PARAMS, 'request_id': str(uuid4()),
        'expected_revision': review['expected_revision'], 'operation_ids': review['operation_ids'],
        'purchase_source_id': choice['id'], 'expected_source_revision': choice['revision'],
        'expected_receipt_count': choice['receipt_count']}))
    assert result(client.get(DASHBOARD, params=PARAMS))['pending_purchase_count'] == 0
    assert result(client.get(DASHBOARD, params=PARAMS))['receipts'] == {
        'priced': [{'currency': 'CNY', 'amount': '81.92'}], 'unpriced': [], 'unpriced_count': 0,
    }


def test_subcontract_summary_keeps_unclosed_orders_and_exact_vouchers(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        def view():
            return result(client.get(SUBCONTRACT, params=PARAMS))

        def command(path, **fields):
            return result(client.post(SUBCONTRACT + path, json={**PARAMS, 'expected_revision': view()['revision'],
                'request_id': str(uuid4()), **fields}))

        raw = post(client, payload(client, 'RECEIPT', quantity='50'))
        product = result(client.post('/api/fabric-warehouse/master', json=master(code='QA-SUB', name='样本成品',
            data={'category': 'ACCESSORY', 'unit': '码'})))
        processor = command('/processors', code='QA-FAC', name='样本加工厂', processes=['捆条'])
        labels = ('未发', '已送待点收', '已收齐待结案', '已结案', '欠料')
        orders = {label: command('/orders', process='捆条', processor_id=processor['id'],
            business_date='2026-09-10', due_date='2026-09-17', source_no=label,
            inputs=[], requirements=paper_requirements(client, [{'id': raw['id'], 'quantity': '10'}]), outputs=[{'revision': 1, 'id': product['id'], 'quantity': '10'}])
            for label in labels}

        def act(label, kind, target, qty=None, **fields):
            return command('/orders/' + orders[label]['id'] + '/actions', kind=kind, target_id=target,
                           business_date=DAY, quantity=qty, voucher=uuid4().hex, **fields)

        act('欠料', 'SEND', raw['id'], '10')
        act('已送待点收', 'DELIVER', product['id'], '10')
        for label in ('已收齐待结案', '已结案'):
            act(label, 'SEND', raw['id'], '10')
            act(label, 'DELIVER_AND_RECEIVE', product['id'], '10', received_quantity='10', location_id='fabric-辅料位')
        act('已结案', 'CLOSE', orders['已结案']['id'])
        summary = result(client.get(DASHBOARD, params=PARAMS))['subcontract']
        assert (summary['total'], summary['outside'], summary['late'], summary['waiting']) == (4, 1, 1, 1)
        assert [item['id'] for item in summary['items'][:2]] == [orders['欠料']['id'], orders['已送待点收']['id']]
        assert summary['items'][0]['undelivered'] == [{'unit': '码', 'quantity': '10'}]
        assert summary['items'][1]['waiting'] == [{'unit': '码', 'quantity': '10'}]
        assert orders['已结案']['id'] not in {item['id'] for item in summary['items']}
        queue = result(client.get(DASHBOARD, params={**PARAMS, 'include_queue': True}))['subcontract']
        assert len(summary['items']) == 3 and queue['items'][:3] == summary['items']
        assert {item['id'] for item in queue['items']} == {v['id'] for k, v in orders.items() if k != '已结案'}
