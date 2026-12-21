from fabric_paper_fixtures import paper_requirements, restore_pre_fee_order
from decimal import Decimal
from io import BytesIO
from uuid import uuid4

from openpyxl import load_workbook

from test_fabric_master_chase import master
from test_fabric_procurement import book, row
from test_fabric_subcontract import DAY, FACTORY, ROOT
from test_molding_sample_api import TEST_USER_SPECS, login_as
from test_warehouse_operations import payload, post
from warehouse_location_fixtures import make_client


def request(client, path, **fields):
    response = client.get(ROOT, params={'factory_id': FACTORY})
    assert response.status_code == 200, response.text
    return client.post(ROOT + path, json=dict(factory_id=FACTORY, request_id=str(uuid4()),
        expected_revision=response.json()['revision'], **fields))


def named_raw_book(prefix):
    workbook = load_workbook(BytesIO(book([row(采购明细ID=f'{prefix}-{name}', 物料编码=f'{prefix}-RAW-{name}',
        物料名称=f'原布{name}', 订单数量=40, 交货明细='', 入库数量=0) for name in ('A', 'B')])))
    sheet = workbook['未回物料']
    column = sheet.max_column + 1
    sheet.cell(2, column, '客名')
    for index, name in enumerate(('A', 'B'), 3):
        sheet.cell(index, column, f'客户{name}')
    content = BytesIO()
    workbook.save(content)
    return content.getvalue()


def test_warehouse_keeper_cannot_use_old_close_to_write_subcontract_loss(monkeypatch):
    monkeypatch.setitem(TEST_USER_SPECS, 'subcontract_keeper', (
        'test-subcontract-keeper', '验收仓管', 'position_warehouse_keeper', FACTORY, 'pmc-warehouse'))
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        raw = post(client, payload(client, 'RECEIPT', quantity='10'))
        material = client.post('/api/fabric-warehouse/master', json=master(
            code='NEW-LAMINATED', name='压合新料', data={'category': 'FABRIC', 'unit': '码'})).json()
        processor = request(client, '/processors', code='LAM-4', name='合成贴合加工厂', processes=['贴合']).json()
        order = request(client, '/orders', process='贴合', processor_id=processor['id'], business_date=DAY, due_date=DAY, source_no='ENG-M4',
            inputs=[], requirements=paper_requirements(client, [dict(id=raw['id'], quantity='10')]), outputs=[dict(revision=1, id=material['id'], quantity='10')]).json()
        endpoint = '/orders/' + order['id'] + '/actions'
        sent = request(client, endpoint, kind='SEND', target_id=raw['id'], quantity='10', voucher='LAM-发',
                       business_date=DAY)
        assert sent.status_code == 200, sent.text
        login_as(client, 'subcontract_keeper')
        denied = request(client, endpoint, kind='CLOSE', target_id=order['id'], business_date=DAY, reason='少回需生产确认')
        assert denied.status_code == 403, denied.text
        active, = client.get(ROOT, params={'factory_id': FACTORY}).json()['orders']
        assert active['closure'] is None and active['outputs'][0]['outstanding'] == '10'

def test_laminate_changes_code_and_keeps_raw_customer_cost_through_rework_and_loss(monkeypatch):
    from test_fabric_customer_inventory import report
    from test_fabric_inventory_setup import act as count_action, count
    from test_fabric_procurement import stored
    from test_fabric_procurement_tracking import save
    from test_fabric_receiving import receive, request as receipt_request
    from test_warehouse_operations import workspace

    for role in ('keeper', 'supervisor'):
        monkeypatch.setitem(TEST_USER_SPECS, f'laminate_{role}', (
            f'test-laminate-{role}', f'验收{role}', f'position_warehouse_{role}', FACTORY, 'pmc-warehouse'))

    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        save(client, named_raw_book('M4'))
        sources = {line['facts']['material_code']: line for line in stored(client)['items']}
        raw = {}
        for name, quantity, currency, price in [('A', '60', 'CNY', '8'), ('B', '40', 'CNY', '5')]:
            source = sources[f'M4-RAW-{name}']
            response = receive(client, source, receipt_request(
                source, receipt_date='2026-07-27', delivery_reference=f'M4-INPUT-{name}', delivery_quantity=quantity,
                unit_price=price, price_unit='码', currency=currency,
                difference_reason='原料多送按免费' if name == 'A' else '',
                batches=[dict(quantity=quantity, location='A01', dye_lot=f'RAW-LOT-{name}', roll_no=f'RAW-ROLL-{name}')]))
            assert response.status_code == 200, response.text
            assert response.json()['customer_name'] == f'客户{name}'
            raw[name] = response.json()['batches'][0]['id']

        product = client.post('/api/fabric-warehouse/master', json=master(
            code='M4-LAMINATE', name='换号贴合成品', data={'category': 'FABRIC', 'unit': '码'})).json()
        processor = request(client, '/processors', code='M4-LAM', name='合成贴合加工厂', processes=['贴合', '捆条']).json()
        order = request(client, '/orders', process='贴合', processor_id=processor['id'],
            business_date='2026-07-29', due_date='2026-08-04', source_no='M4-ORDER',
            inputs=[], requirements=paper_requirements(client, [dict(id=raw[name], quantity=amount) for name, amount in [('A', '60'), ('B', '40')]]),
            outputs=[dict(revision=1, id=product['id'], quantity='90')]).json()
        order = restore_pre_fee_order(order)
        path = f"/orders/{order['id']}/actions"

        def view():
            data = client.get(ROOT, params={'factory_id': FACTORY}).json()
            return next(row for row in data['orders'] if row['id'] == order['id'])

        def act(kind, target, quantity, day, status=200, **fields):
            voucher = fields.pop('voucher', uuid4().hex)
            response = request(client, path, kind=kind, target_id=target, quantity=quantity,
                business_date=day, voucher=voucher, **fields)
            assert response.status_code == status, response.text
            if status != 200:
                return response.json()
            return next((row for row in reversed(view()['events']) if row['voucher'] == voucher), response.json())

        def allocation(send, qty, finished):
            return dict(send_id=send['id'], quantity=qty, output_quantity=finished)

        sent_a = act('SEND', raw['A'], '60', '2026-07-29')
        sent_b = act('SEND', raw['B'], '40', '2026-07-29')
        arrive = act('DELIVER', product['id'], '62', '2026-07-30')
        first_a = act('RECEIVE', arrive['id'], '36', '2026-07-30', location_id='fabric-A01', lot='M4-A',
                      allocations=[allocation(sent_a, '40', '36')])
        first_b = act('RECEIVE', arrive['id'], '24', '2026-07-30', location_id='fabric-A01', lot='M4-B',
                      allocations=[allocation(sent_b, '24', '24')])
        assert first_a['allocations'][0]['priced_quantity'] == '40'
        assert first_b['allocations'][0]['batch_id'] == raw['B']
        act('VOID', sent_a['id'], None, '2026-07-30', status=409, reason='原长期记录')
        act('RAW_RETURN', sent_a['id'], '21', '2026-07-30', status=409, location_id='fabric-A01')
        damaged = act('REWORK', first_b['stock_id'], '10', '2026-08-01', reason='贴合不牢靠')
        repaired = act('DELIVER_AND_RECEIVE', product['id'], '8', '2026-08-02', received_quantity='8',
                       location_id='fabric-A01', lot='M4-REPAIRED', rework_id=damaged['id'])
        assert {code: Decimal(amount) for code, amount in repaired['attribution']['shares'][0]['amounts'].items()} == {'CNY': 40}
        act('VOID', damaged['id'], None, '2026-08-02', status=409, reason='有回修占额度')
        act('RECEIVE', arrive['id'], '2', '2026-08-02', location_id='fabric-A01', lot='M4-B-TAIL',
            allocations=[allocation(sent_b, '2', '2')])
        mixed = act('DELIVER_AND_RECEIVE', product['id'], '26', '2026-08-03', received_quantity='26',
                    location_id='fabric-A01', lot='M4-AB', roll_no='AB-01',
                    allocations=[allocation(sent_a, '18', '16'), allocation(sent_b, '12', '10')])
        assert {row['customer_name']: Decimal(row['quantity']) for row in mixed['attribution']['shares']} == {
            '客户A': 16, '客户B': 10}
        assert next(row for row in workspace(client)['stock'] if row['id'] == mixed['stock_id'])['quantity'] == '26'
        product_rows = report(client, search='M4-LAMINATE')
        assert {group['customer_name']: (Decimal(group['units'][0]['quantity']), group['currency'], Decimal(group['amount']))
                for group in product_rows['groups']} == {'客户A': (52, 'CNY', 320), '客户B': (34, 'CNY', 180)}
        assert Decimal(product_rows['units'][0]['quantity']) == 86
        denied_return = act('RAW_RETURN', sent_a['id'], '3', '2026-08-03',
                            status=409, location_id='fabric-A01')
        assert '未分摊数量' in denied_return['detail']

        def factory_report(month):
            result = client.get(ROOT + '/export', params={'factory_id': FACTORY, 'processor_id': processor['id'],
                                                         'month': month})
            assert result.status_code == 200, result.text
            sheet = list(load_workbook(BytesIO(result.content), data_only=True)['原委外单明细'].values)
            return next(dict(zip(sheet[1], row, strict=True)) for row in sheet[2:]
                        if order['id'] in row and 'M4-LAMINATE' in row)

        july = factory_report('2026-07')
        assert [july[name] for name in ('实收回仓', '期末在厂欠料', '期末待点收', '期末总欠')] == [60, 28, 2, 30]
        august = factory_report('2026-08')
        assert [august[name] for name in ('实收回仓', '退厂返工', '期末在厂欠料')] == [36, 10, 4]

        login_as(client, 'laminate_keeper')
        def propose():
            response = request(client, path, kind='CLOSE', target_id=order['id'], business_date='2026-08-04',
                               reason='已同生产核对，尾差不再下单', approval_action='SUBMIT')
            assert response.status_code == 200, response.text
            return response.json()['approval']

        proposal = propose()
        assert proposal['status'] == 'PENDING' and proposal['shortfalls'][0]['quantity'] == '4'
        assert view()['closure'] is None and view()['outputs'][0]['outstanding'] == '4'
        decision_url = ROOT + f"/orders/{order['id']}/loss-approvals/"
        command = dict(factory_id=FACTORY, decision='APPROVE')
        assert client.post(decision_url + proposal['id'], json=command).status_code == 403
        act('SIGN', sent_b['id'], '1', '2026-08-04')
        login_as(client, 'laminate_supervisor')
        stale = client.post(decision_url + proposal['id'], json=command)
        assert stale.status_code == 200 and stale.json()['status'] == 'RETURNED', stale.text
        login_as(client, 'laminate_keeper')
        next_proposal = propose()
        login_as(client, 'laminate_supervisor')
        decided = client.post(decision_url + next_proposal['id'], json=command)
        assert decided.status_code == 200 and decided.json()['status'] == 'APPROVED', decided.text
        assert client.post(decision_url + next_proposal['id'], json=command).json() == decided.json()
        close = view()['closure']
        assert close['approval_id'] == next_proposal['id'] and close['approved_by']
        assert Decimal(next(row['shares'][0]['amounts']['CNY'] for row in close['raw_loss']
                            if row['send_id'] == sent_b['id'])) == 10
        assert Decimal(close['rework_loss'][0]['shares'][0]['amounts']['CNY']) == 10
        assert [factory_report('2026-08')[name] for name in ('损耗结案', '未修回损耗', '期末总欠')] == [4, 2, 0]
        loss = next(row for row in workspace(client)['documents'] if row['id'] == close['id'])
        assert loss['kind'] == 'SUB_LOSS' and not loss['reversed']
        assert sum(Decimal(row['quantity']) for row in loss['data']['subcontract_loss']['raw_loss']) == 4
        result = client.get(ROOT + '/export', params={'factory_id': FACTORY, 'processor_id': processor['id'], 'month': '2026-08'})
        values = list(load_workbook(BytesIO(result.content), data_only=True)['加工厂汇总'].values)
        assert {row[3]: row[values[1].index('原料损耗')] for row in values[2:] if row[2] == '原料'} == {
            'M4-RAW-A': 2, 'M4-RAW-B': 2}
        assert report(client, search='M4-LAMINATE')['groups'] == product_rows['groups']
        split = post(client, payload(client, 'TRANSFER', batch_id=mixed['stock_id'], location='A02', quantity='13',
                                     business_date='2026-08-05'))
        positions = {row['id']: row for row in workspace(client)['stock']}
        for identifier in (split['id'], mixed['stock_id']):
            assert {row['customer_name']: Decimal(row['quantity'])
                    for row in positions[identifier]['subcontract_attribution']['shares']} == {'客户A': 8, '客户B': 5}
        login_as(client, 'admin')
        posted, _ = count_action(client, count(client, [mixed['stock_id']]), actual='15')
        assert posted.status_code == 200, posted.text
        stock_after_count = report(client, search='M4-LAMINATE')
        assert Decimal(stock_after_count['units'][0]['quantity']) == 88
        assert {row['customer_name']: Decimal(row['amount']) for row in stock_after_count['groups']} == {
            '客户A': 320, '客户B': 180}
        act('VOID', close['id'], None, '2026-08-06', reason='主管核对恢复追收')
        assert view()['closure'] is None
        assert next(row for row in workspace(client)['documents'] if row['id'] == close['id'])['reversed']
        assert [factory_report('2026-08')[name] for name in ('损耗结案', '未修回损耗', '期末总欠')] == [0, 0, 4]


def test_binding_uses_yards_for_stock_dashboard_and_export_with_optional_packages(monkeypatch):
    from test_fabric_dashboard import DASHBOARD
    from test_warehouse_operations import workspace

    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        raw = post(client, payload(client, 'RECEIPT', item_code='BIND-RAW', quantity='50'))
        raw_kg = post(client, payload(client, 'RECEIPT', item_code='BIND-KG', unit='公斤', quantity='50'))
        product = client.post('/api/fabric-warehouse/master', json=master(
            code='BIND-YARD', name='捆条产物', data={'category': 'FABRIC', 'unit': '码'})).json()
        processor = request(client, '/processors', code='BIND-FACTORY', name='捆条加工厂', processes=['捆条']).json()
        plan = dict(process='捆条', processor_id=processor['id'], business_date=DAY, due_date=DAY, source_no='ENG-BIND',
                    outputs=[dict(revision=1, id=product['id'], quantity='50')])
        denied = request(client, '/orders', **plan, inputs=[], requirements=paper_requirements(client, [dict(id=raw_kg['id'], quantity='50')]))
        assert denied.status_code == 422, denied.text
        order = request(client, '/orders', **plan, inputs=[], requirements=paper_requirements(client, [dict(id=raw['id'], quantity='50')])).json()
        path = f"/orders/{order['id']}/actions"
        send_packages = [dict(kind='饼', count=2, quantity_per_package='25')]
        received_packages = [dict(kind='捆', count=1, quantity_per_package='42')]
        sent = request(client, path, kind='SEND', target_id=raw['id'], quantity='50',
                       business_date=DAY, voucher='BIND-SEND', packaging=send_packages)
        assert sent.status_code == 200 and sent.json()['packaging'] == send_packages, sent.text
        received = request(client, path, kind='DELIVER_AND_RECEIVE', target_id=product['id'], quantity='42',
            received_quantity='42', business_date=DAY, voucher='BIND-RECEIVE', location_id='fabric-A01',
            lot='BIND-LOT', packaging=received_packages)
        assert received.status_code == 200 and received.json()['packaging'] == received_packages, received.text
        stock = next(row for row in workspace(client)['stock'] if row['id'] == received.json()['stock_id'])
        assert (stock['item_code'], stock['quantity'], stock['unit']) == ('BIND-YARD', '42', '码')
        dashboard = client.get(DASHBOARD, params={'factory_id': FACTORY}).json()['subcontract']
        assert dashboard['items'][0]['id'] == order['id']
        assert dashboard['items'][0]['undelivered'] == [dict(quantity='8', unit='码')]
        xlsx = client.get(ROOT + '/export', params={'factory_id': FACTORY, 'processor_id': processor['id'], 'month': DAY[:7]})
        assert xlsx.status_code == 200, xlsx.text
        values = list(load_workbook(BytesIO(xlsx.content), data_only=True)['加工厂汇总'].values)
        rows = {row[2]: dict(zip(values[1], row, strict=True)) for row in values[2:]}
        assert (rows['原料']['原料实发'], rows['产物']['实收回仓'], rows['产物']['期末在厂欠料']) == (50, 42, 8)


def test_two_small_returns_conserve_customers_and_cents():
    from app.services.fabric_customer_inventory import round_attributed_amounts
    from app.services.fabric_subcontract_attribution import rework_part

    rework = dict(id='repair', attribution=dict(quantity='0.000002', sources=['original'], shares=[
        dict(customer_name='甲', quantity='0.000001', amounts={'CNY': '1'}, unpriced=False),
        dict(customer_name='乙', quantity='0.000001', amounts={'HKD': '2'}, unpriced=False)]))
    result = rework_part({'events': []}, rework, Decimal('0.000001'), '2026-12-02')
    first = dict(id='in-a', kind='RECEIVE', target_id='delivery', rework_id='repair',
                 attribution=result, business_date='2026-12-02')
    second = rework_part({'events': [first]}, rework, Decimal('0.000001'), '2026-12-03')
    assert result['shares'][0]['customer_name'] != second['shares'][0]['customer_name']
    assert Decimal(result['shares'][0]['amounts']['CNY']) == 1
    assert Decimal(second['shares'][0]['amounts']['HKD']) == 2
    from app.services.fabric_customer_inventory import stock_rows
    from app.services.warehouse_operations import new_batch

    stock = {}
    data = dict(source_no='贴合', location='A01', unit='码', item_code='成品', item_name='回仓布',
                subcontract_order_id='order', subcontract_attribution=dict(quantity='3', sources=['original'],
                shares=[dict(customer_name='客户', quantity='3', amounts={'CNY': '1.00'}, unpriced=False)]))
    new_batch(stock, dict(id='first-root', kind='RECEIPT', business_date='2026-12-01'), data, Decimal(3))
    rework = dict(id='repair', attribution=stock['first-root']['subcontract_attribution'])
    history, rows = [], []
    for index in range(3):
        identifier = f'repair-receipt-{index}'
        day = f'2026-12-0{index + 2}'
        part = rework_part({'events': history}, rework, Decimal(1), day)
        history.append(dict(id=identifier, kind='RECEIVE', target_id='delivery', rework_id='repair',
                            attribution=part, business_date=day))
        new_batch(stock, dict(id=identifier, kind='RECEIPT', business_date=day),
                  {**data, 'subcontract_attribution': part}, Decimal(1))
        batch = stock[identifier]
        assert batch['original_batch_id'] == identifier
        rows.extend(stock_rows(batch, batch, {}))
    round_attributed_amounts(rows)
    assert sum(Decimal(row['amount']) for row in rows) == Decimal('1.00')
