"""Synthetic Huakang C orders. No persistent warehouse or trial writes."""
import json
from sqlalchemy.orm import Session
import pytest

from app.api import warehouse_operations as warehouse_api
from app.models.fabric_master import FabricMasterRecord
from app.models.warehouse_operations import WarehouseOperation
from app.services.cutting_coverage import allocate
from test_cutting_ops import client, user, BASE
from test_cutting_orders import flow, read, bound, post
from test_cutting_materials import actor, warehouse_post, warehouse_view
from test_cutting_planning import resource, task, save, publish


@pytest.fixture
def stocked(flow):
    p = flow
    bound(p)
    p.app.include_router(warehouse_api.router)
    tables = [t for t in WarehouseOperation.metadata.sorted_tables if t.name.startswith(('fabric_', 'material_handover_')) or t.name == 'warehouse_operations_documents']
    WarehouseOperation.metadata.create_all(p.engine, tables=tables)
    with Session(p.engine) as db:
        for key, kind, code, name, data in [
          ('mat', 'MATERIAL', '001', '蓝布', dict(category='FABRIC', unit='米', spec='规格A', color='蓝')),
          ('bin', 'LOCATION', 'A01', 'A01', dict(warehouse='布料一仓', category='FABRIC'))]:
            db.add(FabricMasterRecord(id=key, factory_id='huakang-c', kind=kind, code=code, name=name,
                status='ACTIVE', revision=1, data_json=json.dumps(data), updated_at='2026-10-10'))
        db.commit()
    p.cutting_auth['user'] = actor('master_write', 'plan_write', 'plan_publish', 'requisition_submit')
    p.stock_id = warehouse_post(p, 'RECEIPT', quantity='20', source_no='test-stock', source_line='1',
        item_code='001', item_name='蓝布', unit='米', location_id='bin', lot='LOT-1', counterparty='测试供方')['id']
    return p


def consume(p, qty):
    warehouse_post(p, 'ISSUE', quantity=qty, batch_id=p.stock_id, counterparty='其他部门')


def dashboard(p, **params):
    response = p.get(BASE+'/workspace/planning', params={'factory_id':'huakang-c', **params})
    assert response.status_code == 200, response.text
    return response.json()['data'][0]


def test_dashboard_matches_ledger_without_bypassing_permissions(stocked):
    p = stocked
    for qty, expected in [(None, 'ready'), ('10', 'short')]:
        if qty:
            consume(p, qty)
        actual = dashboard(p)
        assert actual['workflow_status'] == 'awaiting_submission'
        assert actual['stock_check']['state'] == expected
        assert actual['stock_check'] == read(p)['stock_check']
        assert 'stock_check' not in dashboard(p, include_stock=False)
    p.cutting_auth['user'] = user('read')
    assert 'stock_check' not in dashboard(p)


def test_only_daily_plans_publish_and_change_guard(stocked):
    p = stocked
    check = read(p)['stock_check']
    assert check['state'] == 'ready' and [r['covered'] for r in check['lines']] == ['6.25', '6.25']
    assert '测试供方' not in str(check)
    ref = resource(p)
    assert save(p, [task(ref, days=[])], stock_check=check['token']).status_code == 200
    assert publish(p, stock_check=check['token']).status_code == 422
    data = read(p)['current']['data']
    assert not data['planning'].get('published') and not data['planning'].get('baseline')
    assert not data['requisition'] and warehouse_view(p)['stock'][0]['quantity'] == '20'
    assert save(p, [task(ref)], stock_check=check['token']).status_code == 200
    consume(p, '14')
    assert publish(p, stock_check=check['token']).status_code == 409


def test_shortage_only_and_permission(stocked):
    p = stocked
    consume(p, '10')
    order = read(p)
    check = order['stock_check']
    assert check['state'] == 'short' and [r['gap'] for r in check['lines']] == ['0', '2.5']
    lines = [dict(row=0, quantity='0', purchase_mode='no_purchase', no_purchase_reason='核对本单库存覆盖'),
             dict(row=1, quantity='3')]
    def submit():
        return post(p, 'requisition', expected_version=order['current']['version'], lines=lines, stock_check=check['token'])
    assert submit().status_code == 422
    lines[1]['quantity'] = '2.5'
    orig = p.cutting_auth['user']
    p.cutting_auth['user'] = user('read', 'requisition_submit')
    assert 'stock_check' not in read(p)
    assert submit().status_code == 403
    p.cutting_auth['user'] = orig
    result = submit()
    assert result.status_code == 200, result.text
    assert result.json()['current']['data']['requisition']['lines'][1]['quantity'] == '2.5'


def test_shared_stock_and_outstanding_requests():
    r = dict(material_id='m', material_version=1, quantity_per_set='0.1', unit='码')
    data = dict(dispatch_id='dispatch', target_sets=100, bom=dict(id='b', version=2, data=dict(requirements=[r]),
                 material_references={'m:1':dict(code='X', name='红布')}))
    stock = {'a':dict(item_code='X', unit='码', item_name='红布', quantity='14', quality_status='PENDING_INSPECTION',
                      location_id='bin', material_category='FABRIC')}
    docs = {'req':dict(kind='REQUEST', issued_quantity='2', data=dict(item_code='X', unit='码',
                      quantity='5', item_name='红布', cutting_request=dict(line_id='first', dispatch_id='dispatch', bom_id='b', bom_version=2,
                      cutting_material=dict(code='X', name='红布'))))}
    def checks():
        return allocate([('first',data),('next',data)], {'X':('红布','码')}, {'bin'}, stock, docs, {'first','next'})
    assert checks()['first']['state'] == 'ready'
    assert checks()['first']['has_material_activity']
    assert not checks()['next']['has_material_activity']
    assert checks()['next']['lines'][0]['gap'] == '4'
    committed = dict(data, planning=dict(published={'version':3, 'stock_check':'checked'}))
    priority = allocate([('first',data),('next',committed)], {'X':('红布','码')}, {'bin'}, stock, docs, {'first','next'})
    assert priority['next']['state'] == 'ready'
    assert priority['first']['lines'][0]['gap'] == '4'
    docs['req']['data']['cutting_request']['cutting_material']['name'] = '旧布'
    assert checks()['next']['state'] == 'unknown'
    docs['req']['data']['cutting_request']['cutting_material']['name'] = '红布'
    stock['a']['quality_status'] = 'HOLD'
    assert checks()['first']['state'] == 'unknown'
    docs.clear()
    assert checks()['first']['lines'][0]['gap'] == '10'
    stock['a']['location_id'] = 'unverified'
    assert checks()['first']['state'] == 'unknown'
    r['unit'] = '米'
    assert checks()['next']['lines'][0]['gap'] is None

@pytest.mark.parametrize('changed', [dict(dispatch_id='old'), dict(bom_id='old'), dict(bom_version=1)])
def test_reissued_order_cannot_claim_previous_material_activity(changed):
    need = dict(material_id='m', material_version=1, quantity_per_set='1', unit='码')
    order = dict(dispatch_id='new', target_sets=5, bom=dict(id='b', version=2,
        data=dict(requirements=[need]), material_references={'m:1':dict(code='X', name='红布')}))
    stock = {'a':dict(item_code='X', unit='码', item_name='红布', quantity='3',
                      quality_status='PENDING_INSPECTION', location_id='bin', material_category='FABRIC')}
    def request(sent, amount, **overrides):
        ref = dict(line_id='line', dispatch_id='new', bom_id='b', bom_version=2,
                   cutting_material=dict(code='X', name='红布'))
        ref.update(overrides)
        return dict(kind='REQUEST', issued_quantity=sent, data=dict(item_code='X', item_name='红布',
                    unit='码', quantity=amount, cutting_request=ref))
    docs = {'old':request('2', '5', **changed),
            'return':dict(kind='ISSUE', returned_quantity='1', data=dict(original_id='old'))}

    def coverage():
        return allocate([('line',order)], {'X':('红布','码')}, {'bin'}, stock, docs, {'line'})['line']

    # The three outstanding yards remain reserved, even though the owner changed.
    assert coverage()['state'] == 'short'
    assert coverage()['lines'][0]['gap'] == '5'
    assert not coverage()['has_material_activity']
    docs['new'] = request('5', '5')
    assert coverage()['state'] == 'ready'


def test_inconsistent_material_names_block_automatic_decisions():
    need = dict(material_id='m', material_version=1, quantity_per_set='1', unit='码')
    def order(name):
        return dict(dispatch_id='dispatch', target_sets=10, bom=dict(id='b', version=2, data=dict(requirements=[need]),
                    material_references={'m:1':dict(code='X', name=name)}))
    batch = dict(item_code='X', item_name='红布', unit='码', quantity='10', quality_status='PASSED',
                 location_id='bin', material_category='FABRIC')
    def check(orders):
        return allocate(orders, {'X':('红布','码')}, {'bin'}, {'a':batch}, {}, {'current'})['current']
    current, old = ('current',order('红布')), ('old',order('蓝布'))
    assert check([current])['state'] == 'ready'
    for claims in ([old,current], [current,old]):
        assert check(claims)['state'] == 'unknown'
        assert check(claims)['lines'][0]['gap'] is None
    batch['item_name'] = '蓝布'
    assert check([current])['state'] == 'unknown'
    sent = dict(kind='REQUEST', issued_quantity='10', data=dict(item_code='X', item_name='蓝布',
                quantity='10', unit='码', cutting_request=dict(line_id='current', dispatch_id='dispatch', bom_id='b', bom_version=2,
                cutting_material=dict(code='X', name='蓝布'))))
    result = allocate([current], {'X':('红布','码')}, {'bin'}, {}, {'req':sent}, {'current'})
    assert result['current']['state'] == 'unknown'
