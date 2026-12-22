"""Independent synthetic cross-period calculations for the HKC processing ledger."""
from decimal import Decimal
from io import BytesIO
from uuid import uuid4

import pytest
from openpyxl import load_workbook

from fabric_paper_fixtures import paper_requirements
from test_fabric_approvals import command, login, propose, role, success
from test_fabric_master_chase import master
from test_fabric_subcontract_m4 import FACTORY, ROOT, request
from test_molding_sample_api import login_as
from test_warehouse_operations import BASE, payload, post, workspace
from warehouse_location_fixtures import make_client

NOV = '2026-11-10'
DEC = '2026-12-02'
FKB = 'FKB-000123-A'


def setup_order(client, planned, *, fee='0.70', minimum='35', raw_price='9.80', split=False, by_roll=False):
    login_as(client, 'admin')
    raw = post(client, payload(client, 'RECEIPT', quantity=planned, business_date=NOV))
    success(propose(client, 'PRICE', raw['id'], command(client, business_date=NOV,
        unit_price=raw_price, currency='CNY'), mode='DIRECT'))
    material = success(client.post('/api/fabric-warehouse/master', json=master(
        code='FEE-OUT', name='模拟成品', data={'category': 'FABRIC', 'unit': '码'})))
    processor = success(request(client, '/processors', code='FEE-JG', name='模拟加工厂',
                                processes=['捆条'], cutoff_day=28))
    if fee is not None:
        success(request(client, '/quotes', processor_id=processor['id'], process='捆条',
                        item_code='FEE-OUT', unit='匹' if by_roll else '码', unit_price=fee, minimum=minimum,
                        basis='模拟含税报价', effective_date=NOV))
    order = success(request(client, '/orders', fee_version=1, process='捆条', processor_id=processor['id'],
        business_date=NOV, due_date=DEC, source_no='ENG-0007', fkb_no=FKB, inputs=[],
        requirements=paper_requirements(client, [dict(id=raw['id'], quantity=planned)]),
        outputs=[dict(id=material['id'], revision=1, quantity=planned,
                      **({'billing_quantity':'3'} if by_roll else {}))]))
    assert order['fkb_no'] == FKB and order['source_no'] == 'ENG-0007' and order['id'].startswith('WW-')
    endpoint = ROOT + '/orders/' + order['id'] + '/actions'

    def act(kind, target, day, **fields):
        params = dict(factory_id=FACTORY, expected_revision=workspace(client)['revision'],
                      request_id=str(uuid4()), kind=kind, target_id=target, business_date=day,
                      voucher=f'FEE-{uuid4().hex[:10]}', **fields)
        result = success(client.post(endpoint, json=params))
        assert success(client.post(endpoint, json=params)) == result
        current, = success(client.get(ROOT, params={'factory_id': FACTORY}))['orders']
        event_kind = 'RECEIVE' if kind == 'DELIVER_AND_RECEIVE' else kind
        return next(row for row in current['events'] if row['voucher'] == params['voucher'] and row['kind'] == event_kind)

    if split:
        moved = post(client, payload(client, 'TRANSFER', batch_id=raw['id'], quantity='8',
                                    location='A02', business_date=NOV))
        send = act('SEND', raw['id'], NOV, quantity=str(Decimal(planned)-8))
        act('SEND', moved['id'], NOV, quantity='8')
    else:
        send = act('SEND', raw['id'], NOV, quantity=planned)
    role('fee-lead', 'supervisor')
    return processor, order, send, act


def receive(order, act, day, quantity, **fields):
    return act('DELIVER_AND_RECEIVE', order['outputs'][0]['id'], day, quantity=quantity,
               received_quantity=quantity, location_id='fabric-A01', lot=day, **fields)


def view_bill(client, processor, through):
    return success(client.get(ROOT + '/settlements', params=dict(
        factory_id=FACTORY, processor_id=processor['id'], through=through)))


def confirm_bill(client, processor, view):
    login(client, 'fee-lead')
    return success(client.post(ROOT + '/settlements', json=dict(factory_id=FACTORY,
        processor_id=processor['id'], through=view['through'], preview_hash=view['preview_hash'],
        expected_revision=view['revision'], evidence='模拟原单已核', confirmed_amount=view['payable'],
        request_id=str(uuid4()))))


def month(client, name):
    return success(client.get(BASE + '/fabric/month-close', params=dict(factory_id=FACTORY, month=name)))


def lock_request(client, name, preview):
    return client.post(BASE + '/fabric/monthly/lock', json=dict(factory_id=FACTORY, month=name,
        expected_revision=preview['period']['revision'], request_id=str(uuid4()),
        review_token=preview['lock_review']['token']))


@pytest.mark.parametrize('final_qty, december, total', [('20', '21.00', '35.00'), ('40', '28.00', '42.00')])
def test_minimum_is_a_single_cross_period_fee(monkeypatch, final_qty, december, total):
    with make_client(monkeypatch) as client:
        processor, order, _, act = setup_order(client, '60')
        receive(order, act, NOV, '20')
        november = view_bill(client, processor, '2026-11-28')
        assert november['payable'] == '14.00'
        confirmed = confirm_bill(client, processor, november)
        params = dict(factory_id=FACTORY, processor_id=processor['id'], statement_id=confirmed['id'])
        exported = client.get(ROOT + '/settlements/export', params=params)
        assert exported.status_code == 200, exported.text
        sheet = load_workbook(BytesIO(exported.content))['应付明细']
        assert (sheet['I2'].value, sheet['Q2'].value, sheet['R2'].value) == (14, FKB, 'ENG-0007')
        receive(order, act, DEC, final_qty)
        assert view_bill(client, processor, '2026-12-10')['payable'] == ('14.00' if final_qty == '20' else '28.00')
        closure = act('CLOSE', order['id'], DEC, reason='模拟主管同意少回' if final_qty == '20' else '')
        result = view_bill(client, processor, '2026-12-10')
        items = [(row['kind'], Decimal(row['amount'])) for row in result['lines']]
        expected = [('NORMAL', Decimal(final_qty) * Decimal('0.70'))]
        if final_qty == '20':
            expected.append(('MINIMUM', Decimal(7)))
            minimum, = [row for row in result['lines'] if row['kind'] == 'MINIMUM']
            assert minimum['physical_quantity'] == '0' and minimum['business_date'] == DEC
        assert items == expected
        assert result['payable'] == december and result['history'] == [confirmed]
        assert Decimal(confirmed['payable']) + Decimal(result['payable']) == Decimal(total)
        if final_qty == '20':
            confirmed_december = confirm_bill(client, processor, result)
            act('VOID', closure['id'], '2026-12-15', reason='模拟更正原少回结单')
            early = view_bill(client, processor, '2026-12-11')
            assert early['lines'] == [] and early['payable'] == '0.00' and not early['confirmable']
            adjusted = view_bill(client, processor, '2026-12-15')
            assert adjusted['lines'][0]['business_date'] == '2026-12-15'
            assert adjusted['history'] == [confirmed, confirmed_december]
            assert [(row['kind'], Decimal(row['amount'])) for row in adjusted['lines']] == [
                ('REVERSAL', Decimal('-7'))]
            assert adjusted['payable'] == '-7.00'


def test_legacy_request_cannot_skip_fees_and_signing_is_independent_of_consumption(monkeypatch):
    with make_client(monkeypatch) as client:
        processor, order, sent, act = setup_order(client, '60')
        receive(order, act, NOV, '40')
        act('SIGN', sent['id'], NOV, quantity='60')
        old_format = success(request(client, '/orders', process='捆条', processor_id=processor['id'],
            business_date=NOV, due_date=DEC, source_no='ENG-LEGACY', inputs=[],
            requirements=[dict(id=order['requirements'][0]['id'], revision=1, quantity='30')],
            outputs=[dict(id=order['outputs'][0]['id'], revision=1, quantity='30')]))
        assert old_format['fee_version'] == 1
        assert Decimal(old_format['outputs'][0]['pricing']['unit_price']) == Decimal('0.70')
        assert Decimal(old_format['outputs'][0]['estimated_amount']) == 35


def test_later_receipt_cannot_absorb_the_first_period_half_cent(monkeypatch):
    with make_client(monkeypatch) as client:
        processor, order, _, act = setup_order(client, '2', fee='0.005', minimum='0')
        receive(order, act, DEC, '1')
        receive(order, act, NOV, '1')
        early = view_bill(client, processor, '2026-11-28')
        assert early['payable'] == '0.01'
        assert month(client, '2026-11')['warehouse'][0]['closing'] == '9.81'
        confirm_bill(client, processor, early)
        later = view_bill(client, processor, '2026-12-10')
        assert later['payable'] == '0.00'
        assert all(row['business_date'] == DEC for row in later['lines'])


def test_backdated_receipt_cannot_pull_next_month_minimum_into_opening_balance(monkeypatch):
    with make_client(monkeypatch) as client:
        processor, order, _, act = setup_order(client, '40')
        receive(order, act, DEC, '20')
        receive(order, act, NOV, '20')
        assert view_bill(client, processor, '2026-11-28')['payable'] == '14.00'
        assert month(client, '2026-11')['warehouse'][0]['closing'] == '210.00'
        december = month(client, '2026-12')['warehouse'][0]
        assert (december['opening'], december['closing']) == ('210.00', '427.00')


def test_backdated_minimum_follows_actual_issue_and_reversal_months(monkeypatch):
    monkeypatch.setitem(globals(), 'NOV', '2026-10-10')
    monkeypatch.setitem(globals(), 'DEC', '2026-11-02')
    with make_client(monkeypatch) as client:
        _, order, _, act = setup_order(client, '40')
        first = receive(order, act, '2026-10-18', '20')
        act('ISSUE', first['stock_id'], DEC, quantity='5', recipient='裁床', destination='分次领用')
        issued = act('ISSUE', first['stock_id'], '2026-11-03', quantity='15', recipient='裁床', destination='余量')
        act('VOID', issued['id'], '2026-12-04', reason='次月冲回第二笔')
        receive(order, act, NOV, '20')
        first_month = month(client, '2026-10')['warehouse'][0]
        issue_month = month(client, '2026-11')['warehouse'][0]
        return_month = month(client, '2026-12')['warehouse'][0]
        assert first_month['closing'] == issue_month['opening'] == '427.00'
        assert issue_month['outbound'] == '217.00'
        assert issue_month['closing'] == return_month['opening'] == '210.00'
        assert return_month['outbound'] == '-162.75' and return_month['closing'] == '372.75'


def test_first_period_is_replayable_after_later_void(monkeypatch):
    with make_client(monkeypatch) as client:
        processor, order, _, act = setup_order(client, '60')
        receipt = receive(order, act, NOV, '20')
        before = view_bill(client, processor, '2026-11-28')
        act('VOID', receipt['id'], DEC, reason='次月冲销')
        early = view_bill(client, processor, '2026-11-28')
        assert early['lines'] == before['lines'] and early['payable'] == '14.00'
        assert view_bill(client, processor, '2026-12-10')['payable'] == '0.00'


def test_priced_input_loss_allocated_to_actual_goods_preserves_locked_november(monkeypatch):
    with make_client(monkeypatch) as client:
        _, order, sent, act = setup_order(client, '100', fee='0', minimum='0')
        receive(order, act, NOV, '60')
        before = month(client, '2026-11')
        assert before['warehouse'][0]['closing'] == '588.00' and before['pricing_gaps']['count'] == 0
        assert success(lock_request(client, '2026-11', before))['locked']
        receive(order, act, DEC, '38', allocations=[
            dict(send_id=sent['id'], quantity='40', output_quantity='38')])
        act('CLOSE', order['id'], DEC, reason='实耗原布40码，合格38码，正常工艺损耗2码')
        after = month(client, '2026-11')
        december = month(client, '2026-12')
        assert after['warehouse'] == before['warehouse']
        assert december['warehouse'][0]['opening'] == '588.00'
        # Contract: previously issued raw value returns as negative net outward,
        # not a second supplier receipt. Zero fee adds no net inbound.
        assert december['warehouse'][0]['outbound'] == '-392.00'
        assert december['warehouse'][0]['closing'] == '980.00'
        batches = [r for r in workspace(client)['stock'] if r['item_code'] == 'FEE-OUT']
        assert sum(Decimal(r['quantity']) for r in batches) == 98
        assert sum(Decimal(r['processing_cost']['totals']['CNY']) for r in batches) / 98 == 10


def test_unpriced_allows_physical_movement_not_zero_fee_confirmation_or_stock_lock(monkeypatch):
    with make_client(monkeypatch) as client:
        processor, order, _, act = setup_order(client, '20', fee=None)
        received = receive(order, act, NOV, '20')
        act('ISSUE', received['stock_id'], NOV, quantity='4', recipient='裁床', destination='模拟工单')
        bill = view_bill(client, processor, '2026-11-28')
        assert bill['payable'] is None and not bill['confirmable']
        preview = month(client, '2026-11')
        assert preview['pricing_gaps']['count'] == 1
        failure = lock_request(client, '2026-11', preview)
        assert failure.status_code == 409
        assert failure.json()['detail']['code'] == 'FABRIC_MONTH_UNPRICED'


def test_fkb_comparison_keeps_leading_zero_and_refuses_ambiguous_mapping():
    from app.services.fabric_statement_excel import compare
    from test_fabric_settlements import xlsx

    row = dict(id='receipt-1', order_id='WW-1', fkb_no='FKB-001', voucher='DN-1', output_id='M1',
               kind='NORMAL', amount='14', quantity='20', unit='码', unit_price='0.70', minimum='35')
    view = dict(preview_hash='synthetic', lines=[row])
    assert compare(view, xlsx(['FKB 全号', '金额'], ['FKB-001', 14]))['checks'][0]['issues'] == []
    assert compare(view, xlsx(['FKB 全号', '金额'], ['FKB-1', 14]))['missing'] == ['receipt-1']
    view['lines'].append(dict(row, id='receipt-2', order_id='WW-2'))
    result = compare(view, xlsx(['FKB 全号', '金额'], ['FKB-001', 28]))
    assert result['checks'][0]['issues'] == ['FKB 全号对应多张内部单，请人工核对']


def test_blended_same_material_stays_on_original_sends_and_keeps_cost(monkeypatch):
    with make_client(monkeypatch) as client:
        _, order, _, act = setup_order(client, '20', fee='0.50', minimum='0', split=True)
        received = receive(order, act, NOV, '10', same_material_weighted=True)
        assert received['allocation_basis'] == 'SAME_MATERIAL_WEIGHTED'
        assert [(r['quantity'], r['output_quantity']) for r in received['allocations']] == [('6.000000','6.000000'), ('4.000000','4.000000')]
        assert len({r['stock_issue_id'] for r in received['allocations']}) == 2
        batch = next(r for r in workspace(client)['stock'] if r['id'] == received['stock_id'])
        assert batch['processing_cost']['raw'] == {'CNY':'98.00'}
        assert batch['processing_cost']['fee'] == '5.00'


def test_per_roll_quote_uses_actual_roll_count_not_yardage_or_planned_rolls(monkeypatch):
    with make_client(monkeypatch) as client:
        processor, order, _, act = setup_order(client, '20', fee='3', minimum='0', by_roll=True)
        assert order['outputs'][0]['pricing']['billing_quantity'] == '3'
        receive(order, act, NOV, '20', billing_quantity='2')
        line, = view_bill(client, processor, '2026-11-28')['lines']
        assert (line['physical_quantity'], line['physical_unit'], line['quantity'], line['unit'], line['amount']) == (
            '20','码','2','匹','6.00')


def test_minimum_approved_after_statement_moves_once_to_next_open_period(monkeypatch):
    with make_client(monkeypatch) as client:
        processor, order, _, act = setup_order(client, '60')
        receive(order, act, NOV, '20')
        november = confirm_bill(client, processor, view_bill(client, processor, '2026-11-28'))
        assert november['payable'] == '14.00'
        receive(order, act, DEC, '20')
        december = confirm_bill(client, processor, view_bill(client, processor, '2026-12-10'))
        assert december['payable'] == '14.00' and len(december['lines']) == 1

        # Approve the original shortfall after its processing statement was confirmed.
        # The warehouse inventory period is a separate set of protection rules.
        act('CLOSE', order['id'], DEC, reason='双方结单，已确认账期不回写')
        next_view = view_bill(client, processor, '2026-12-13')
        assert next_view['start'] == '2026-12-11' and next_view['payable'] == '7.00'
        line, = next_view['lines']
        assert line['kind'] == 'MINIMUM' and line['carried'] is True
        assert line['business_date'] == DEC and line['physical_quantity'] == '0'
        assert next_view['history'] == [november, december]

        body = dict(factory_id=FACTORY, processor_id=processor['id'], through=next_view['through'],
                    preview_hash=next_view['preview_hash'], expected_revision=next_view['revision'],
                    evidence='模拟原结案凭证', confirmed_amount='7.00', request_id=str(uuid4()))
        saved = success(client.post(ROOT + '/settlements', json=body))
        assert success(client.post(ROOT + '/settlements', json=body)) == saved
        assert client.post(ROOT + '/settlements', json={**body, 'request_id':str(uuid4())}).status_code == 409
        later = view_bill(client, processor, '2026-12-16')
        assert later['history'] == [november, december, saved]
        assert later['lines'] == [] and later['payable'] == '0.00' and not later['confirmable']
        assert sum(Decimal(row['payable']) for row in later['history']) == Decimal('35')
        historical = client.get(ROOT+'/settlements/export', params=dict(
            factory_id=FACTORY, processor_id=processor['id'], statement_id=december['id'], through=december['through']))
        assert historical.status_code == 200, historical.text
        workbook = load_workbook(BytesIO(historical.content), read_only=True)
        assert workbook['对账确认']['D2'].value == 14 and workbook['应付明细'].max_row == 2


def install_cutting_usage(engine):
    import runpy
    from pathlib import Path
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    migration = runpy.run_path(str(Path(__file__).parents[1] /
        'alembic/versions/20261014_0156_cutting_material_usage.py'))
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        migration['upgrade']()


def cutting_accepts_issued_goods(client, stock_id, monkeypatch):
    """Use the real cutting order, requisition, warehouse issue and acceptance handlers."""
    from datetime import date
    from sqlalchemy.orm import Session
    from app.api import cutting_operations
    from app.db import engine
    from app.models.customer_order_ledger import OrderLedgerLine
    from app.schemas.customer_order_ledger import DispatchIn
    from app.services import customer_order_ledger, cutting_ops, cutting_orders, cutting_planning
    from test_cutting_materials import decision, request_body, send
    from test_cutting_ops import bom_body, create, material_body, state
    from test_cutting_orders import post as cutting_order, receive as cutting_receive
    from test_cutting_planning import publish, resource, save, task
    monkeypatch.setattr(cutting_operations.settings, 'cutting_ops_enabled', True)
    monkeypatch.setattr(cutting_planning, 'business_today', lambda: date(2026, 10, 31))
    OrderLedgerLine.metadata.create_all(engine, tables=[*cutting_ops.TABLES, *cutting_orders.TABLES])
    install_cutting_usage(engine)
    with Session(engine) as db:
        line = OrderLedgerLine(id='line-1', factory_id=FACTORY, customer_code='TEST', customer_name='模拟客户',
            identity_key='FEE-生产', reference_no='FEE-002', product_no='00012', quantity=Decimal('100'),
            shipped_quantity=0, status='active', version=1, revision=1,
            data={'quantity':'100','requested_ship_date':'2026-10-30'}, created_at='2026-10-09', updated_at='2026-10-09')
        db.add(line)
        db.flush()
        customer_order_ledger.dispatch(db, line, DispatchIn(expected_revision=1, recipients=['cutting','pmc']), '模拟业务')
        db.commit()
    source = cutting_receive(client)
    material = material_body('FEE-OUT')
    material['data'].update(name='模拟成品', unit='码')
    bom_form = bom_body(create(client, material))
    bom_form['data']['requirements'][0]['unit'] = '码'
    bom = success(state(client, create(client, bom_form), 'published'))
    binding = success(cutting_order(client, 'bom', expected_version=source['current']['version'], bom_id=bom['id'],
        bom_version=bom['version'], target_sets=50, quantity_basis='模拟纸单确认50套'))
    planned = success(cutting_order(client, 'requisition', expected_version=binding['current']['version'],
        lines=[dict(row=0, quantity='60')]))
    success(cutting_order(client, 'eta', expected_version=planned['current']['version'],
        requisition_version=planned['current']['data']['requisition']['version'],
        batches=[dict(row=0, quantity='60', expected_date='2026-10-12', supplier='模拟', purchase_reference='FEE')]))
    machine = resource(client)
    success(save(client, [task(machine)]))
    success(publish(client))
    material_id = next(row['id'] for row in success(client.get(ROOT, params={'factory_id':FACTORY}))['materials']
                       if row['item_code']=='FEE-OUT')
    requisition = send(client, 'request', request_body(client) | {
        'material_id':material_id,'business_date':NOV,'quantity':'60'})
    issued = post(client, payload(client, 'ISSUE', business_date=NOV, batch_id=stock_id, original_id=requisition['id'],
        quantity='60', counterparty='R01'))
    send(client, 'receive', decision(client, issued, quantity='60') | {'business_date':NOV})
    response = client.get('/api/cutting-operations/orders/line-1/usage', params={'factory_id':FACTORY})
    balance, = success(response)['issues']
    assert balance['issue_id']==issued['id'] and balance['remaining_quantity']=='60'
    return issued


def test_november_cutting_issued_and_signed_588_not_recosted_after_december_shortfall(monkeypatch):
    with make_client(monkeypatch) as client:
        _, order, sent, act = setup_order(client, '100', fee='0', minimum='0')
        november = receive(order, act, NOV, '60')
        issued = cutting_accepts_issued_goods(client, november['stock_id'], monkeypatch)

        def issue_money():
            data = success(client.get(BASE+'/fabric/month-close', params={
                'factory_id':FACTORY, 'month':'2026-11', 'view':'customer'}))
            rows = [r for r in data['details']['records'] if r['id']==issued['id'] and r['field']=='outbound']
            assert len(rows)==1
            return rows[0]['amount']

        assert Decimal(issue_money()) == 588
        before = month(client, '2026-11')
        assert before['warehouse'][0]['closing'] == '0.00'
        assert success(lock_request(client, '2026-11', before))['locked']
        receive(order, act, DEC, '38', allocations=[dict(send_id=sent['id'], quantity='40', output_quantity='38')])
        act('CLOSE', order['id'], DEC, normal_loss=True, reason='确认本期正常损耗2码，实际投入40码')
        after = month(client, '2026-11')
        assert after['warehouse'] == before['warehouse'] and Decimal(issue_money()) == 588
        december = month(client, '2026-12')
        assert december['warehouse'][0]['opening'] == '0.00'
        assert december['warehouse'][0]['closing'] == '392.00'
        batch, = [r for r in workspace(client)['stock'] if r['item_code']=='FEE-OUT' and Decimal(r['quantity'])>0]
        assert batch['quantity']=='38' and batch['processing_cost']['totals']=={'CNY':'392.00'}
        cost, = success(client.get(ROOT, params={'factory_id':FACTORY}))['orders'][0]['order_costs']
        assert (cost['quantity'], cost['totals']['CNY'], cost['average']) == ('98','980.00','10.00')


def test_same_month_measured_normal_loss_is_shared_by_all_qualified_receipts(monkeypatch):
    with make_client(monkeypatch) as client:
        _, order, sent, act = setup_order(client, '100', fee='0', minimum='0')
        first = receive(order, act, NOV, '60')
        second = receive(order, act, NOV, '38', allocations=[dict(send_id=sent['id'], quantity='40', output_quantity='38')])
        closed = act('CLOSE', order['id'], NOV, normal_loss=True, reason='按实际 100 码投入与 98 码产物均摊')
        assert set(closed['raw_cost_adjustments']) == {first['stock_id'], second['stock_id']}
        stock = {r['id']:r['processing_cost']['totals']['CNY'] for r in workspace(client)['stock'] if r['item_code']=='FEE-OUT'}
        assert stock == {first['stock_id']:'600.00',second['stock_id']:'380.00'}
        assert month(client, '2026-11')['warehouse'][0]['closing'] == '980.00'
        act('VOID', closed['id'], NOV, reason='模拟撤回结案，回到原成本分摊')
        stock = {r['id']:r['processing_cost']['totals']['CNY'] for r in workspace(client)['stock'] if r['item_code']=='FEE-OUT'}
        assert stock == {first['stock_id']:'588.00',second['stock_id']:'392.00'}


def test_minimum_after_final_batch_consumed_is_expensed_once_and_reversed(monkeypatch):
    with make_client(monkeypatch) as client:
        processor, order, _, act = setup_order(client, '60')
        receive(order, act, NOV, '20')
        confirm_bill(client, processor, view_bill(client, processor, '2026-11-28'))
        last = receive(order, act, DEC, '20')
        act('ISSUE', last['stock_id'], DEC, quantity='20', recipient='模拟生产', destination='已领完')
        before = month(client, '2026-12')
        closure = act('CLOSE', order['id'], DEC, reason='已发完最后一批，批准少回并补最低消费')
        after = month(client, '2026-12')
        assert after['warehouse'][0]['closing']==before['warehouse'][0]['closing']
        assert Decimal(after['warehouse'][0]['net_inbound'])-Decimal(before['warehouse'][0]['net_inbound'])==7
        assert Decimal(after['warehouse'][0]['outbound'])-Decimal(before['warehouse'][0]['outbound'])==7
        current = view_bill(client, processor, '2026-12-10')
        assert current['payable']=='21.00'
        confirm_bill(client, processor, current)
        act('VOID', closure['id'], '2026-12-11', reason='撤回本期结单')
        rolled_back = month(client, '2026-12')
        assert rolled_back['warehouse']==before['warehouse']
        assert view_bill(client, processor, '2026-12-13')['payable']=='-7.00'


def test_same_month_normal_loss_reaches_already_issued_qualified_goods(monkeypatch):
    with make_client(monkeypatch) as client:
        _, order, sent, act = setup_order(client, '100', fee='0', minimum='0')
        first = receive(order, act, NOV, '60')
        act('ISSUE', first['stock_id'], NOV, quantity='60', recipient='模拟生产', destination='先领用')
        receive(order, act, NOV, '38', allocations=[dict(send_id=sent['id'], quantity='40', output_quantity='38')])
        before = month(client, '2026-11')['warehouse'][0]
        act('CLOSE', order['id'], NOV, normal_loss=True, reason='同期两个合格批次按60:38分摊正常损耗')
        after = month(client, '2026-11')['warehouse'][0]
        assert before['closing'] == '392.00'
        assert after['closing'] == '380.00'
        assert Decimal(after['outbound']) - Decimal(before['outbound']) == 12
        details = success(client.get(BASE+'/fabric/month-close', params=dict(
            factory_id=FACTORY,month='2026-11',view='customer')))['details']['records']
        assert [Decimal(r['amount']) for r in details if r['name']=='正常损耗分摊到已领成本'] == [Decimal(12)]
