"""Receipt endpoints only. All role bindings and data are isolated test fixtures."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from uuid import uuid4

import pytest

from app.services import cutting_period_guards, cutting_planning
from app.services.auth import AuthOverrideContext
from test_cutting_ops import BASE, client, user
from test_cutting_orders import flow
from test_cutting_planning import planned
from test_cutting_reporting import production, send, read, ok
from test_cutting_report_batches import BATCH, batch, row


def receiver(target='semi', factory='huakang-c', actor='clerk'):
    dept, codes = ('pmc-warehouse', {'semi_operations:read', 'semi_operations:operate', 'semi_operations:cutting_receive'}) if target == 'semi' else (
        'sewing', {'sewing:cutting_receive'})
    account = user(factory=factory, department=dept)
    grant = replace(account.grants[0], permissions=frozenset(codes))
    return replace(account, id=actor, username='operator-' + actor, grants=(grant,),
                   active_permission_codes=grant.permissions, permissions=grant.permissions)


def inbox(p, target='semi', **params):
    return p.get(f'{BASE}/handovers/{target}/pending', params={'factory_id': 'huakang-c', **params})


def receive(p, sent, target='semi', **changes):
    return p.post(f'{BASE}/handovers/{target}/receive', json=dict(
        factory_id='huakang-c', operation_id=uuid4().hex, handover_id=sent) | changes)


def issue(p, target='semi', **changes):
    params = dict(kind='handover', recipient=target, sets=6, evidence='', exception_reason='')
    return ok(send(p, **(params | changes)))['documents'][-1]['posted']


@pytest.mark.parametrize('target', ['sewing', 'semi'])
def test_round_trip_and_immutability(production, target):
    p = production
    sender = p.cutting_auth['user']
    ok(send(p))
    sent = issue(p, target)
    assert inbox(p, target).status_code == 403
    p.cutting_auth['user'] = receiver(target)
    queue = ok(inbox(p, target))
    assert len(queue['data']) == 1 and queue['data'][0]['handover_id'] == sent['id']
    assert queue['data'][0]['sets'] == 6 and queue['data'][0]['order_no']
    assert 'context' not in queue['data'][0] and 'sent_by' not in queue['data'][0]
    assert receive(p, sent['id'], target, received_by='someone').status_code == 422
    assert receive(p, sent['id'], target, sets=7).status_code == 422
    op = uuid4().hex
    ack = ok(receive(p, sent['id'], target, operation_id=op))
    assert ack == ok(receive(p, sent['id'], target, operation_id=op))
    assert ack['receipt']['received_by']['username'] == 'operator-clerk'
    assert ack['receipt']['sets'] == 6 and ack['receipt']['received_at']
    assert receive(p, uuid4().hex, target, operation_id=op).status_code == 409
    p.cutting_auth['user'] = receiver(target, actor='other')
    assert receive(p, sent['id'], target, operation_id=op).status_code == 409
    assert not ok(inbox(p, target))['data']
    assert receive(p, sent['id'], target).status_code == 404
    p.cutting_auth['user'] = sender
    view = read(p)
    record = view['documents'][-1]
    assert record['history'][0]['data']['handover_status'] == 'pending_receipt'
    assert record['posted']['data']['handover_status'] == 'received'
    assert record['posted']['data']['receipt'] == ack['receipt']
    assert record['posted']['actor_id'] == sender.id
    assert view['summary']['completed_unhanded'] == 4 and view['summary']['handed'] == 6
    balance = view['tasks'][0]['balance']
    assert not balance.get('pending_receipt') and balance['received'] == 6
    board = ok(p.get(BASE+'/workspace/tasks', params={'factory_id':'huakang-c','day':'2026-10-15','scope':'orders'}))
    assert any(r['received'] == 6 and not r['pending_receipt'] for r in board['data'])
    for action in ('save', 'post', 'void'):
        assert send(p, action, document_id=sent['document_id'], kind='handover', sets=4).status_code == 409


def test_recipient_scope_and_denials(production):
    p = production
    ok(send(p))
    sent = issue(p)['id']
    p.cutting_auth['user'] = receiver('sewing')
    assert inbox(p).status_code == 403 and not ok(inbox(p, 'sewing'))['data']
    assert receive(p, sent).status_code == 403
    assert receive(p, sent, 'sewing').status_code == 404
    local = receiver()
    deny = AuthOverrideContext(id='deny', permission_code='semi_operations:operate', effect='deny',
                               factory_id='huakang-c', department='pmc-warehouse')
    ordinary = replace(local.grants[0], permissions=frozenset({'semi_operations:read', 'semi_operations:operate'}))
    allow = replace(deny, permission_code='semi_operations:cutting_receive', effect='allow')
    for invalid in [replace(local, grants=(ordinary,)), replace(local, grants=(ordinary,), overrides=(allow,)),
                    replace(local, active_permission_codes=ordinary.permissions),
                    receiver(factory='huakang-b'), replace(local, overrides=(deny,)),
                    replace(local, grants=(replace(local.grants[0], department='*'),)),
                    replace(local, grants=(replace(local.grants[0], valid_until='2020-01-01T00:00:00Z'),)),
                    replace(local, account_available=False)]:
        p.cutting_auth['user'] = invalid
        assert inbox(p).status_code == 403
        assert receive(p, sent).status_code == 403
    p.cutting_auth['user'] = receiver(actor='test-user')
    assert receive(p, sent).status_code == 403
    assert inbox(p, factory_id='huakang-d').status_code == 422
    assert receive(p, sent, factory_id='huakang-d').status_code == 422


def test_drafts_reassignment_and_void(production):
    p = production
    sender = p.cutting_auth['user']
    ok(send(p))
    assert send(p, recipient='semi').status_code == 422
    assert send(p, kind='handover', recipient='other').status_code == 422
    sent = issue(p)
    doc = sent['document_id']
    ok(send(p, 'save', document_id=doc, kind='handover', sets=5, recipient='sewing'))
    p.cutting_auth['user'] = receiver()
    assert not ok(inbox(p))['data'] and receive(p, sent['id']).status_code == 404
    p.cutting_auth['user'] = sender
    ok(send(p, 'discard', document_id=doc))
    p.cutting_auth['user'] = receiver()
    assert ok(inbox(p))['data'][0]['handover_id'] == sent['id']
    p.cutting_auth['user'] = sender
    revised = issue(p, 'sewing', document_id=doc, sets=5)
    p.cutting_auth['user'] = receiver()
    assert not ok(inbox(p))['data'] and receive(p, sent['id']).status_code == 404
    p.cutting_auth['user'] = receiver('sewing')
    assert ok(inbox(p, 'sewing'))['data'][0]['sets'] == 5
    p.cutting_auth['user'] = sender
    ok(send(p, 'void', document_id=doc))
    p.cutting_auth['user'] = receiver('sewing')
    assert receive(p, revised['id'], 'sewing').status_code == 404


def test_routed_batch_legacy_and_concurrent_receipts(production):
    p = production
    sender = p.cutting_auth['user']
    ok(send(p))
    ok(send(p, kind='handover', sets=1))
    ok(send(p, task_id='external', sets=4))
    ok(send(p, task_id='external', kind='return', sets=4))
    ok(send(p, task_id='external', kind='accept', sets=4))
    ok(p.post(BATCH, json=batch(row(p, kind='handover', recipient='semi', sets=4),
                                row(p, task_id='external', kind='handover', recipient='sewing', sets=3))))
    p.cutting_auth['user'] = receiver('sewing')
    routed = ok(inbox(p, 'sewing'))['data']
    assert len(routed) == 1 and routed[0]['sets'] == 3
    p.cutting_auth['user'] = receiver()
    pending = ok(inbox(p))['data']
    assert len(pending) == 1 and pending[0]['sets'] == 4
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: receive(p, pending[0]['handover_id']), range(2)))
    assert sorted(r.status_code for r in responses) == [200, 404]
    p.cutting_auth['user'] = sender
    balance = read(p)['tasks'][0]['balance']
    assert (balance['handed'], balance['received'], balance['pending_receipt']) == (5, 4, 1)


def test_legacy_draft_submission_keeps_destination_and_hides_unsent_rows(production):
    p = production
    sender = p.cutting_auth['user']
    ok(send(p))
    saved = ok(send(p, 'save', kind='handover', recipient='semi', sets=3))
    doc = saved['documents'][-1]['document_id']
    p.cutting_auth['user'] = receiver()
    assert not ok(inbox(p))['data']
    p.cutting_auth['user'] = sender
    posted = ok(send(p, document_id=doc, kind='handover', sets=3))
    assert posted['documents'][-1]['posted']['data']['entry']['recipient'] == 'semi'
    p.cutting_auth['user'] = receiver()
    assert ok(inbox(p))['data'][0]['sets'] == 3


def test_correction_preserves_sender_and_locked_month_of_original(production, monkeypatch):
    from datetime import date
    p = production
    sender = p.cutting_auth['user']
    monkeypatch.setattr(cutting_planning, 'business_today', lambda: date(2026, 11, 3))
    ok(send(p))
    first = issue(p)
    p.cutting_auth['user'] = replace(sender, id='editor', username='editor')
    revised = issue(p, document_id=first['document_id'], day='2026-11-02')
    for actor in (sender.id, 'editor'):
        p.cutting_auth['user'] = receiver(actor=actor)
        assert receive(p, revised['id']).status_code == 403
    p.cutting_auth['user'] = receiver()
    monkeypatch.setattr(cutting_period_guards, 'locked', lambda db: {'2026-10': object()})
    rejected = receive(p, revised['id'])
    assert rejected.status_code == 409 and '2026-10' in rejected.json()['detail']
    assert ok(inbox(p))['data'][0]['handover_id'] == revised['id']
    p.cutting_auth['user'] = sender
    assert read(p)['documents'][-1]['posted']['data']['handover_status'] == 'pending_receipt'
