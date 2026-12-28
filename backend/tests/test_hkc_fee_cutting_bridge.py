"""Cutting -> original issue return -> free subcontract repair, on synthetic SQLite."""
from dataclasses import replace
from decimal import Decimal
import json
from uuid import uuid4

from sqlalchemy.orm import Session

from app.models.warehouse_operations import WarehouseOperation
from app.services.permission_codes import FABRIC_STOCK_MANAGE
from fabric_paper_fixtures import paper_requirements
from test_cutting_materials import bridge, decision, issue, ledger, request_body, send, warehouse_post, warehouse_view
from test_cutting_planning import planned
from test_cutting_orders import flow
from test_cutting_ops import client
from test_fabric_subcontract import FACTORY, ROOT

DAY = '2026-10-10'


def test_return_defective_issued_fabric_for_free_processor_repair(bridge):
    client = bridge
    actor = client.cutting_auth['user']
    codes = actor.permissions | frozenset({'fabric_warehouse:read', FABRIC_STOCK_MANAGE})
    client.cutting_auth['user'] = replace(actor, permissions=codes, active_permission_codes=codes,
        grants=tuple(replace(grant, permissions=codes) for grant in actor.grants))
    # Add a known original receipt price only in the isolated bridge fixture.
    with Session(client.engine) as db:
        raw = db.get(WarehouseOperation, client.stock_id)
        raw.payload_json = json.dumps({**json.loads(raw.payload_json), 'unit_price':'5', 'price_unit':'米',
                                     'currency':'CNY', 'price_basis':'模拟原单价格'})
        db.commit()

    def subview():
        response = client.get(ROOT, params={'factory_id': FACTORY})
        assert response.status_code == 200, response.text
        return response.json()

    def cmd(path, **body):
        response = client.post(ROOT+path, json=dict(factory_id=FACTORY, request_id=str(uuid4()),
            expected_revision=subview()['revision'], **body))
        assert response.status_code == 200, response.text
        return response.json()

    def qty():
        return sum(Decimal(row['quantity']) for row in warehouse_view(client)['stock'])

    proc = cmd('/processors', code='FEE-BRIDGE', name='模拟贴合厂', processes=['贴合','捆条'])
    cmd('/quotes', processor_id=proc['id'], process='贴合', item_code='FAB-01', unit='米',
        unit_price='0.70', minimum='0', effective_date=DAY, basis='模拟报价')
    order = cmd('/orders', fee_version=1, process='贴合', processor_id=proc['id'], business_date=DAY,
        due_date=DAY, source_no='ENG-CUT-1', fkb_no='FKB-000-CUT-1', inputs=[],
        requirements=paper_requirements(client, [dict(id=client.stock_id, quantity='12')]),
        outputs=[dict(id='fabric-mat', revision=1, quantity='10')])
    bad_unit = client.post(ROOT+'/orders', json=dict(factory_id=FACTORY, request_id=str(uuid4()),
        expected_revision=subview()['revision'], fee_version=1, process='捆条',
        processor_id=proc['id'], business_date=DAY, due_date=DAY, source_no='BAD-METERS', inputs=[],
        requirements=paper_requirements(client, [dict(id=client.stock_id, quantity='12')]),
        outputs=[dict(id='fabric-mat', revision=1, quantity='10')]))
    assert bad_unit.status_code == 422 and '主账单位须为码' in bad_unit.text
    path = '/orders/'+order['id']+'/actions'
    output = order['outputs'][0]['id']

    def act(kind, target, voucher, **fields):
        cmd(path, kind=kind, target_id=target, business_date=DAY, voucher=voucher, **fields)
        current, = subview()['orders']
        expected = 'RECEIVE' if kind == 'DELIVER_AND_RECEIVE' else kind
        return next(r for r in current['events'] if r['kind'] == expected and r['voucher'] == voucher)

    sent = act('SEND', client.stock_id, 'INPUT', quantity='12')
    receipt = act('DELIVER_AND_RECEIVE', output, 'ORIGINAL-RECEIPT', quantity='10',
                  received_quantity='10', location_id='bin', lot='PROCESSED',
                  allocations=[dict(send_id=sent['id'],quantity='12',output_quantity='10')])
    assert receipt['allocations'][0]['quantity'] == '12'
    not_a_loss = client.post(ROOT+path, json=dict(factory_id=FACTORY, request_id=str(uuid4()),
        expected_revision=subview()['revision'], kind='CLOSE', target_id=order['id'], business_date=DAY,
        normal_loss=True, reason='不能把两种投入产出直接视作损耗'))
    assert not_a_loss.status_code == 422 and '贴合按' in not_a_loss.text
    requisition = send(client, 'request', request_body(client))
    client.stock_id = receipt['stock_id']
    original = issue(client, requisition, quantity='4')
    send(client, 'receive', decision(client, original, quantity='4'))
    returned = warehouse_post(client, 'RETURN', original_id=original['id'], quantity='2', location_id='bin')
    assert returned['data']['unit_price'] == '0'
    wrong_quantity = client.post(ROOT+path, json=dict(factory_id=FACTORY, request_id=str(uuid4()),
        expected_revision=subview()['revision'], kind='REWORK', target_id=returned['id'],
        business_date=DAY, voucher='TOO-MUCH', quantity='3', reason='不能多退',
        responsibility='PROCESSOR'))
    assert wrong_quantity.status_code == 409
    repair = act('REWORK', returned['id'], 'REPAIR-SEND', quantity='2', reason='裁床退回原批次坏布',
                 responsibility='PROCESSOR')
    before = qty()
    cmd('/incidents', order_id=order['id'], output_id=output, business_date=DAY, voucher='REMAKE-AGREED',
        reason='原批损坏', disposition='加工厂自购补做，不另收材料或返工费', quantity='2',
        responsibility='PROCESSOR', handling='REMAKE', rework_id=repair['id'], supplier='PROCESSOR',
        compensation='MONEY', deduction='1')
    assert qty() == before
    repaired = act('DELIVER_AND_RECEIVE', output, 'REPAIR-RECEIPT', quantity='2', received_quantity='2',
                   location_id='bin', lot='BACK', rework_id=repair['id'])
    assert qty() == before + 2
    stock = next(row for row in warehouse_view(client)['stock'] if row['id'] == repaired['stock_id'])
    assert Decimal(stock['processing_cost']['totals']['CNY']) == 0
    follow = send(client, 'request', request_body(client) | {'quantity':'1'})
    client.stock_id = repaired['stock_id']
    second_issue = issue(client, follow, quantity='1')
    send(client, 'receive', decision(client, second_issue, quantity='1'))
    assert qty() == before + 1
    assert Decimal(ledger(client)['totals'][0]['net_received_quantity']) == 3
    from test_hkc_fee_1830 import install_cutting_usage
    install_cutting_usage(client.engine)
    response = client.get('/api/cutting-operations/orders/line-1/usage', params={'factory_id':FACTORY})
    assert response.status_code == 200, response.text
    holding = {row['issue_id']: row for row in response.json()['issues']}
    assert holding[original['id']]['remaining_quantity'] == '2'
    assert holding[second_issue['id']]['remaining_quantity'] == '1'
    assert holding[second_issue['id']]['returned_quantity'] == '0'
    bill = client.get(ROOT+'/settlements', params=dict(factory_id=FACTORY,processor_id=proc['id'],through='2026-10-20')).json()
    assert bill['payable'] == '6.00'
    assert {row['kind']: Decimal(row['amount']) for row in bill['lines']} == {
        'NORMAL':Decimal('7.00'), 'REWORK':Decimal(0), 'DEDUCTION':Decimal(-1)}
