"""Order material requests and later schedules on isolated inventory."""
from uuid import uuid4
from decimal import Decimal
from fastapi import HTTPException
from test_cutting_ops import client, command, BASE
from test_cutting_orders import flow, read, amend, post
from test_cutting_coverage import stocked
from test_cutting_materials import actor, ledger, decision, send, warehouse_view, warehouse_post
from test_cutting_planning import resource, task, save, publish
from app.services import warehouse_operations as wh

URL = BASE + '/material-requests/'


def issue(p, request, quantity='4', status=200):
    return warehouse_post(p, 'ISSUE', original_id=request['id'], batch_id=p.stock_id,
                          quantity=quantity, counterparty='裁床部', status=status)


def prepare(p):
    p.cutting_auth['user'] = actor('material_request', 'material_receive', warehouse=False)
    sources = [dict(line_id='line-1', version=read(p)['current']['version'])]
    result = p.post(URL+'preview?factory_id=huakang-c', json={'orders': sources})
    assert result.status_code == 200, result.text
    data = result.json()
    return command(orders=sources, expected_version=data['revision'], fingerprint=data['fingerprint'],
                   business_date='2026-10-10', parts=[
                       dict(line_id=r['line_id'], row=r['row'], material_id=r['warehouse']['id'],
                            material_revision=r['warehouse']['revision'], quantity=r['remaining'])
                       for r in data['lines'] if float(r['remaining'])])


def test_order_issue_receive_then_assign_resource(stocked):
    p = stocked
    body = prepare(p)
    result = p.post(URL+'submit', json=body)
    assert result.status_code == 200, result.text
    assert Decimal(result.json()['groups'][0]['quantity']) == Decimal('12.50')
    assert len(result.json()['ids']) == 2
    assert p.post(URL+'submit', json=body).json() == result.json()
    assert p.post(URL+'recover', json=body).json()['state'] == 'committed'
    assert p.post(URL+'submit', json=dict(body, operation_id=uuid4().hex)).status_code == 409
    assert not read(p)['current']['data'].get('planning')
    assert prepare(p)['parts'] == []
    requests = ledger(p)['requests']
    assert len(requests) == 2 and requests[0]['context']['scope'] == 'order'
    p.cutting_auth['user'] = actor('master_write','plan_write','plan_publish','material_receive')
    assert warehouse_view(p)['stock'][0]['quantity'] == '20'
    sent = issue(p, requests[0])
    receipt = send(p, 'receive', decision(p, sent, quantity='4'))
    ref = resource(p)
    actual = task(ref, date_basis='actual', readiness_basis='')
    preview_url = BASE + '/orders/line-1/plan-supply'
    def preview(tasks):
        return p.post(preview_url, json=dict(factory_id='huakang-c', expected_version=read(p)['current']['version'],
            tasks=[{key: row[key] for key in ('task_id','resource_id','target_sets','date_basis')} for row in tasks]))
    check = preview([actual]).json()
    status = check['tasks']['task-1']
    assert not status['ready'] and status['supported'] == 32 and status['ids'] == [receipt['id']]
    assert Decimal(status['rows'][0]['shortage']) == Decimal('2.25') and len(status['rows']) == 1
    assert save(p, [dict(actual, readiness_basis='已齐料')]).status_code == 422
    parts = [dict(actual, task_id=name, target_sets=25, days=[dict(day='2026-10-15', sets=25)]) for name in ('one', 'two')]
    split = preview(parts).json()['tasks']
    assert split['one']['ready'] and split['two']['supported'] == 7
    assert save(p, parts).status_code == 422
    # A second task with no allocation cannot inherit readiness from the first.
    waiting = [dict(parts[0], target_sets=32), dict(parts[1], target_sets=18, days=[])]
    assert save(p, waiting).status_code == 200
    second = read(p)['current']['data']['planning']['draft']['tasks'][1]
    assert second['actual_review_pending'] and not second['material_receipts']
    assert not second['actual_readiness_date'] and not second['actual_supply_date']
    partial = [parts[0], dict(parts[1], days=[])]
    assert save(p, partial).status_code == 200
    second = read(p)['current']['data']['planning']['draft']['tasks'][1]
    assert second['material_receipts'] and second['actual_review_pending']
    assert not second['actual_readiness_date'] and not second['actual_supply_date']
    sent2 = issue(p, requests[0], '2.25')
    send(p, 'receive', decision(p, sent2, quantity='2.25'))
    assert save(p, [actual], receipt_snapshot=check['snapshot']).status_code == 409
    check = preview([actual]).json()
    assert check['tasks']['task-1']['ready']
    saved = save(p, [actual], receipt_snapshot=check['snapshot'])
    assert saved.status_code == 200, saved.text
    result = publish(p)
    assert result.status_code == 200, result.text
    first = read(p)['current']['data']['planning']['baseline']['tasks'][0]
    assert first['actual_issue_date'] == '2026-10-10' and first['material_coverage']['ready']
    assert len(first['material_receipts']) == 2 and first['readiness_basis']
    assert save(p, [actual], reason='复核本厂日计划').status_code == 200
    warehouse_post(p, 'RETURN', original_id=sent['id'], quantity='1', location_id='bin')
    assert preview([actual]).json()['tasks']['task-1']['supported'] == 42
    assert read(p)['planning_summary']['draft_stale']
    assert publish(p, reason='退仓复核').status_code == 409
    issue(p, requests[1], '1')
    amend(p, cancelled=True)
    issue(p, requests[1], '1', status=409)


def test_receipts_by_account_partial_atomic_and_recover(stocked, monkeypatch):
    p = stocked
    assert p.post(URL+'submit', json=prepare(p)).status_code == 200
    p.cutting_auth['user'] = actor('material_receive')
    requests = ledger(p)['requests']
    sent = [issue(p, row, '1') for row in requests]
    lines = [dict(original_id=row['id'], quantity='1') for row in sent]
    lines[0]['quantity'] = '0.75'
    before = ledger(p)
    body = command(expected_version=before['revision'], business_date='2026-10-10', lines=lines, reason='')
    send(p, 'receive', dict(body, receiver='代签'), status=422)
    send(p, 'receive', dict(body, lines=lines[:1]*2), status=422)
    send(p, 'receive', dict(body, lines=[lines[0], dict(lines[1], quantity='1.000001')]), status=409)
    send(p, 'receive', dict(body, lines=[dict(lines[0], quantity='0')]), status=422)
    send(p, 'receive', dict(body, lines=[]), status=422)
    assert p.post(BASE+'/orders/line-2/materials/receive', json=body).status_code == 404
    p.cutting_auth['user'] = actor('material_request')
    send(p, 'receive', body, status=403)
    assert ledger(p)['receiver'] is None
    p.cutting_auth['user'] = actor('material_receive')
    post = wh.post
    def fail_second(db, user, warehouse, payload, **kwargs):
        if payload.original_id == sent[1]['id']:
            raise HTTPException(409, '签收中断')
        return post(db, user, warehouse, payload, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(wh, 'post', fail_second)
        assert send(p, 'receive', body, status=409)['detail'] == '签收中断'
    assert ledger(p) == before
    result = send(p, 'receive', body)
    assert len(set(result['ids'])) == 2
    assert send(p, 'receive', body) == result
    send(p, 'receive', dict(body, operation_id=uuid4().hex), status=409)
    recovery = p.post(BASE+'/orders/line-1/material-operations/recover', json=dict(action='receive', command=body))
    assert recovery.json()['state'] == 'committed'
    after = ledger(p)
    assert after['revision'] == before['revision'] + 2
    assert [r['issues'][0]['received_quantity'] for r in after['requests']] == ['0.75', '1']
    for row in after['requests']:
        receipt, = row['receipts']
        assert receipt['receiver'] == before['receiver'] == dict(username='synthetic', name='合成测试', department='生产部', role='Test')
        assert receipt['actor'] == '合成测试' and receipt['occurred_at']
    send(p, 'receive', decision(p, sent[0], quantity='0.25', reason=''))
    assert Decimal(ledger(p)['requests'][0]['issues'][0]['received_quantity']) == 1
    assert warehouse_view(p)['stock'][0]['quantity'] == '18'


def test_same_bom_cannot_change_target_while_order_requests_are_effective(stocked):
    p = stocked
    payload = prepare(p)
    assert p.post(URL+'submit', json=payload).status_code == 200
    current = read(p)['current']
    bom = current['data']['bom']
    args = dict(expected_version=current['version'], bom_id=bom['id'], bom_version=bom['version'],
                target_sets=60, quantity_basis='重新核定60套')
    p.cutting_auth['user'] = actor('bom_write')
    blocked = post(p, 'bom', **args)
    assert blocked.status_code == 409 and '有效领料' in blocked.text, blocked.text
    assert read(p)['current']['data']['target_sets'] == 50
    assert not prepare(p)['parts']
    for row in ledger(p)['requests']:
        send(p, 'close', decision(p, row))
    p.cutting_auth['user'] = actor('bom_write')
    changed = post(p, 'bom', **args)
    assert changed.status_code == 200, changed.text
    assert Decimal(prepare(p)['parts'][0]['quantity']) == Decimal('7.5')


def test_partial_close_and_stale_or_duplicate(stocked):
    p = stocked
    body = prepare(p)
    assert p.post(URL+'preview?factory_id=huakang-a', json=dict(orders=body['orders'])).status_code == 422
    dup = [body['parts'][0]] * 2
    assert p.post(URL+'submit', json=dict(body, parts=dup)).status_code == 422
    body['parts'][0]['quantity'] = '6.26'
    assert p.post(URL+'submit', json=body).status_code == 422
    body['parts'][0]['quantity'] = '1.025'
    p.cutting_auth['user'] = actor('plan_publish')
    assert p.post(URL+'submit', json=body).status_code == 403
    p.cutting_auth['user'] = actor('material_request')
    assert p.post(URL+'submit', json=body).status_code == 200
    assert Decimal(prepare(p)['parts'][0]['quantity']) == Decimal('5.225')
    row = ledger(p)['requests'][0]
    send(p, 'close', decision(p, row))
    assert Decimal(prepare(p)['parts'][0]['quantity']) == Decimal('6.25')


def test_atomic_failure_and_delayed_command(stocked, monkeypatch):
    p = stocked
    body = prepare(p)
    original = wh.post
    def fail_second(*args, **kwargs):
        if args[3].source_line == '2':
            raise HTTPException(409, '合成仓库冲突')
        return original(*args, **kwargs)
    monkeypatch.setattr(wh, 'post', fail_second)
    assert p.post(URL+'submit', json=body).status_code == 409
    assert ledger(p)['requests'] == []
    monkeypatch.setattr(wh, 'post', original)
    assert p.post(URL+'recover', json=body).json()['state'] == 'abandoned'
    assert p.post(URL+'submit', json=body).status_code == 409
    assert ledger(p)['requests'] == []
