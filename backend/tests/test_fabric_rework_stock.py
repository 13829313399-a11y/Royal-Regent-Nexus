from fabric_paper_fixtures import paper_requirements
from datetime import timedelta
from importlib import import_module
from uuid import uuid4

import pytest

from app.core.time import business_today
from test_fabric_inventory_setup import act as count_action, count
from test_fabric_master_chase import master
from test_fabric_quantity_monthly import report
from test_molding_sample_api import login_as
from test_warehouse_operations import payload, post, quality, workspace
from warehouse_location_fixtures import make_client


ROOT = '/api/warehouse-operations/fabric/subcontract'
DAY = '2026-07-15'


@pytest.fixture
def order(monkeypatch, request):
    day = business_today() if getattr(request, 'param', None) == 'today' else DAY
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        raw = post(client, payload(client, 'RECEIPT', quantity='18', business_date=day))['id']

        def submit(path, status=200, **fields):
            command = dict(factory_id='huakang-c', expected_revision=workspace(client)['revision'],
                           request_id=str(uuid4()), **fields)
            response = client.post(ROOT + path, json=command)
            assert response.status_code == status, response.text
            return response.json()

        material = client.post('/api/fabric-warehouse/master', json=master(
            code='PROD', name='测试贴合布', data={'category': 'FABRIC', 'unit': '码'}))
        assert material.status_code == 200, material.text
        product = material.json()['id']
        processor = submit('/processors', code='P1', name='贴合厂', processes=['贴合'])
        created = submit('/orders', process='贴合', business_date=day, due_date=day, processor_id=processor['id'],
                         source_no='ENG-REWORK',
                         inputs=[], requirements=paper_requirements(client, [dict(id=raw, quantity='18' if getattr(request, 'param', None) == 'open' else '10')]),
                         outputs=[dict(revision=1, id=product, quantity='13' if getattr(request, 'param', None) == 'open' else '12')])

        def action(kind, target, qty=None, day=day, status=200, **fields):
            if kind == 'REWORK':
                fields['responsibility'] = 'PROCESSOR'
            voucher = uuid4().hex
            result = submit('/orders/' + created['id'] + '/actions', status=status, kind=kind, target_id=target,
                            quantity=qty, business_date=day, voucher=voucher, reason='现场核对', **fields)
            if status != 200:
                return result
            view = client.get(ROOT, params={'factory_id': 'huakang-c'})
            assert view.status_code == 200, view.text
            return next(e for e in view.json()['orders'][0]['events'] if e['voucher'] == voucher and e['kind'] == (
                'RECEIVE' if kind == 'DELIVER_AND_RECEIVE' else kind))

        sent = action('SEND', raw, '10')
        receipt = action('DELIVER_AND_RECEIVE', product, '12', received_quantity='12',
                         location_id='fabric-A01', lot='成品缸', roll_no='成品卷',
                         allocations=[dict(send_id=sent['id'], quantity='10', output_quantity='12')])
        yield client, action, raw, receipt['stock_id']


def batch(client, identifier):
    return next(row for row in workspace(client)['stock'] if row['id'] == identifier)


@pytest.mark.parametrize('restricted', ['HOLD', 'REJECTED'])
def test_rework_can_return_restricted_transfer_stock_and_reverse_without_counting_issues(order, restricted):
    client, action, _, received = order
    moved = post(client, payload(client, 'TRANSFER', batch_id=received, quantity='6',
                                 location='A02', business_date='2026-07-17'))['id']
    quality(client, moved, state=restricted)
    draft = count(client, [moved])
    before = batch(client, moved)
    rejected = action('REWORK', moved, '1', day='2026-07-16', status=409)
    assert '原批次客户分摊或原币余额不足' in rejected['detail']
    assert batch(client, moved) == before
    sent = action('REWORK', moved, '2', day='2026-07-18')
    row = batch(client, moved)
    assert (row['quantity'], row['available_quantity'], row['quality_status']) == ('4', '0', restricted)
    assert (row['outbound_quantity'], row['rework_quantity']) == ('0', '2')
    response, _ = count_action(client, draft, actual='4')
    assert response.status_code == 409 and '记录发生变化' in response.json()['detail']
    post(client, payload(client, 'CORRECTION', original_id=sent['stock_id']), status=422)

    transferred = post(client, payload(client, 'TRANSFER', batch_id=moved, quantity='1', location='A01'))['id']
    assert batch(client, transferred).get('rework_quantity', '0') == '0'
    action('VOID', sent['id'], day='2026-07-19')
    restored = batch(client, moved)
    assert (restored['quantity'], restored['rework_quantity'], restored['outbound_quantity']) == ('5', '0', '0')
    assert restored['quality_status'] == restricted


def current_order(client):
    response = client.get(ROOT, params={'factory_id': 'huakang-c'})
    assert response.status_code == 200, response.text
    return response.json()['orders'][0]


@pytest.mark.parametrize('order', ['today'], indirect=True)
def test_rework_caps_stock_gains_at_actual_receipt_in_both_posting_paths(order):
    from app.db import SessionLocal
    from app.models.auth import AuthUser
    from app.schemas.warehouse_operations import WarehouseDocumentRequest
    from app.services import warehouse_operations as wh

    client, action, _, received = order
    day = business_today()
    response, _ = count_action(client, count(client, [received]), actual='15')
    assert response.status_code == 200, response.text
    current = current_order(client)
    pick, = current['rework_batches']
    assert (pick['available'], pick['rework_limit']) == ('15', '12')
    assert current['outputs'][0]['available'] == '15'
    assert '盘盈不计入可退厂上限' in action('REWORK', received, '15', status=409)['detail']
    direct = WarehouseDocumentRequest(**payload(client, 'SUB_REWORK', batch_id=received, quantity='15',
                                                source_system='FABRIC_SUBCONTRACT', business_date=day))
    with SessionLocal() as db, pytest.raises(wh.HTTPException) as blocked:
        wh.post(db, db.get(AuthUser, 'user-admin'), 'fabric', direct, _metadata={
            'subcontract_stage': 'REWORK', 'subcontract_receipt_id': received,
            'subcontract_order_id': current['id'], 'processor_id': current['processor']['id'],
            'subcontract_output_id': pick['output_id'],
        })
    assert blocked.value.status_code == 409 and '盘盈不计入可退厂上限' in blocked.value.detail

    rework = action('REWORK', received, '12')
    current = current_order(client)
    output, = current['outputs']
    assert (output['received'], output['outstanding'], output['undelivered'], output['uncounted']) == ('0', '12', '12', '0')
    assert output['available'] == '3' and batch(client, received)['quantity'] == '3'
    assert current['rework_batches'] == []
    assert '盘盈不计入可退厂上限' in action('REWORK', received, '1', status=409)['detail']
    monthly = report(client, day[:7])
    processor = next(row for row in monthly['summary'] if row['party_key'] == 'processor-in:' + current['processor']['id'])
    assert (processor['unit'], processor['net_received'], processor['subcontract_reworked']) == ('码', '0', '12')

    action('ISSUE', received, '3', recipient='车间', destination='生产领用')
    assert batch(client, received)['quantity'] == '0'
    action('VOID', current_order(client)['events'][-1]['id'])
    action('VOID', rework['id'])
    assert batch(client, received)['quantity'] == '15'
    restored, = current_order(client)['rework_batches']
    assert (restored['available'], restored['rework_limit']) == ('15', '12')


def test_rework_shares_receipt_allowance_across_split_transfers(order):
    client, action, _, received = order
    day = business_today()
    moved = post(client, payload(client, 'TRANSFER', batch_id=received, quantity='6', location='A02'))['id']
    split = post(client, payload(client, 'TRANSFER', batch_id=moved, quantity='2', location='A01'))['id']
    response, _ = count_action(client, count(client, [received]), actual='9')
    assert response.status_code == 200, response.text

    first = action('REWORK', moved, '4', day=day)
    action('REWORK', split, '2', day=day)
    root, = current_order(client)['rework_batches']
    assert (root['id'], root['available'], root['rework_limit']) == (received, '9', '6')
    assert '盘盈不计入可退厂上限' in action('REWORK', received, '7', day=day, status=409)['detail']
    action('REWORK', received, '6', day=day)
    assert current_order(client)['rework_batches'] == []
    action('VOID', first['id'], day=day)
    assert {r['id']: r['rework_limit'] for r in current_order(client)['rework_batches']} == {received: '3', moved: '4'}


def test_rework_cannot_use_later_reversal_allowance_on_an_earlier_date(order, monkeypatch):
    from app.services import fabric_subcontract, warehouse_operations as wh

    client, action, _, received = order
    response, _ = count_action(client, count(client, [received]), actual='15')
    assert response.status_code == 200, response.text
    clock = wh.business_now()
    for service in (wh, fabric_subcontract):
        monkeypatch.setattr(service, 'business_now', lambda: clock + timedelta(days=3))

    def day(offset):
        return (clock.date() + timedelta(days=offset)).isoformat()

    first = action('REWORK', received, '12', day=day(1))
    action('VOID', first['id'], day=day(3))
    assert '盘盈不计入可退厂上限' in action('REWORK', received, '3', day=day(2), status=409)['detail']
    action('REWORK', received, '12', day=day(3))
    assert batch(client, received)['quantity'] == '3'


def test_rework_daily_minimum_zero_count_and_generic_write_boundaries(order, monkeypatch):
    client, action, _, received = order
    used = post(client, payload(client, 'ISSUE', batch_id=received, original_id='', quantity='10',
                                business_date='2026-07-17'))
    post(client, payload(client, 'CORRECTION', original_id=used['id'], business_date='2026-07-19'))
    before = batch(client, received)
    rejected = action('REWORK', received, '3', day='2026-07-16', status=409)
    assert '原批次客户分摊或原币余额不足' in rejected['detail']
    assert batch(client, received) == before
    sent = action('REWORK', received, '2', day='2026-07-16')
    forbidden = payload(client, 'SUB_REWORK', batch_id=received, quantity='1')
    post(client, forbidden, status=422)
    post(client, {**forbidden, 'source_system': 'FABRIC_SUBCONTRACT'}, status=422)
    post(client, {**forbidden, 'subcontract_stage': 'REWORK'}, status=422)
    assert client.post('/api/warehouse-operations/fabric/documents/recover', json=forbidden).status_code == 422
    post(client, payload(client, 'SUB_REWORK', 'semi', batch_id=received), 'semi', status=422)
    with monkeypatch.context() as limited:
        limited.setattr(import_module('app.api.warehouse_operations'), 'can',
                        lambda actor, permission, *args: permission == 'fabric_operations:read')
        post(client, forbidden, status=403)
    clock = import_module('app.services.warehouse_operations').business_now()
    day = clock.date().isoformat()
    response, _ = count_action(client, count(client, [received]), actual='10')
    assert response.status_code == 200, response.text
    assert '盘点' in action('VOID', sent['id'], day=day, status=409)['detail']
    action('REWORK', received, '1', day=day)
    monkeypatch.setattr(import_module('app.services.warehouse_operations'), 'business_now', lambda: clock + timedelta(days=1))
    assert '盘点' in action('REWORK', received, '1', day=day, status=409)['detail']
    assert batch(client, received)['quantity'] == '9'


@pytest.mark.parametrize('order', ['open'], indirect=True)
def test_raw_returns_keep_old_exact_retries_and_block_generic_returns_and_corrections(order, monkeypatch):
    client, action, raw, _ = order
    action('ADD_INPUT', raw, '8', status=409)
    sent = action('SEND', raw, '8')
    legacy = payload(client, 'RETURN', original_id=sent['stock_id'], quantity='2', business_date=DAY)
    other = {**legacy, 'request_id': str(uuid4()), 'quantity': '1'}
    # These ordinary returns predate the subcontract entry point. Persist their original
    # shape and hashes, then verify replay/retry and new postings with today's guards.
    with monkeypatch.context() as older:
        older.setattr(import_module('app.services.warehouse_operations'), 'validate_subcontract_stock', lambda *args: None)
        first = post(client, legacy)
        other['expected_revision'] = workspace(client)['revision']
        second = post(client, other)
        old_void = payload(client, 'CORRECTION', original_id=second['id'], business_date=DAY)
        reversal = post(client, old_void)
    assert post(client, legacy) == first and post(client, old_void) == reversal
    new_body = payload(client, 'RETURN', original_id=sent['stock_id'], quantity='1')
    assert '委外单' in post(client, new_body, status=422)['detail']
    assert '委外单' in post(client, payload(client, 'CORRECTION', original_id=first['id']), status=422)['detail']
    assert batch(client, first['id'])['quantity'] == '2'
    action('VOID', first['id'])
    assert batch(client, first['id'])['quantity'] == '0'

    back = action('RAW_RETURN', sent['id'], '3', location_id='fabric-A02')
    returned = batch(client, back['stock_id'])
    assert (returned['original_batch_id'], returned['location_id'], returned['quantity']) == (raw, 'fabric-A02', '3')
    transfer = post(client, payload(client, 'TRANSFER', batch_id=back['stock_id'], quantity='1', location='A01'))
    message = action('VOID', back['id'], day='2026-07-18', status=409)['detail']
    assert '调仓' in message and transfer['id'] in message
    counted = action('RAW_RETURN', sent['id'], '1', location_id='fabric-A02')
    response, _ = count_action(client, count(client, [counted['stock_id']]), actual='1')
    assert response.status_code == 200, response.text
    today = import_module('app.services.warehouse_operations').business_now().date().isoformat()
    assert '盘点' in action('VOID', counted['id'], day=today, status=409)['detail']
