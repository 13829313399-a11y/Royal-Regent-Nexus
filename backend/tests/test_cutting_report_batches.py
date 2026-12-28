"""Batch production and handover API tests on independent temporary SQLite files."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
from uuid import uuid4

from sqlalchemy.orm import Session

from app.models.customer_order_ledger import OrderLedgerLine
from app.schemas.customer_order_ledger import DispatchIn
from app.services import customer_order_ledger as ledger
from test_cutting_ops import BASE, client, command, user
from test_cutting_orders import flow, read as read_order, amend
from test_cutting_planning import planned
from test_cutting_reporting import entry, ok, production, read, send
from test_cutting_initial_output import initial, unplanned


BATCH = BASE + '/report-batches'


def row(p, **changes):
    return dict(line_id='line-1', document_id=uuid4().hex, expected_version=read(p)['version'],
                entry=entry(p, **changes))


def batch(*rows):
    return dict(factory_id='huakang-c', operation_id=uuid4().hex, kind=rows[0]['entry']['kind'], rows=list(rows))


def test_daily_multi_task_replay_and_partial_handover(production):
    p = production
    before = read(p)['version']
    body = batch(row(p, sets=10, rejected=1), row(p, task_id='external', sets=13))
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: p.post(BATCH, json=body), range(2)))
    assert [ok(r) for r in responses] == [{'count': 2}, {'count': 2}]
    view = read(p)
    assert len(view['documents']) == 2 and view['version'] == before + 2
    assert view['summary']['completed'] == 10 and view['tasks'][1]['balance']['claimed'] == 13
    assert view['tasks'][0]['balance']['daily_rejected'] == 1
    assert p.post(BATCH, json=dict(body, operation_id=uuid4().hex)).status_code == 409
    assert p.post(BATCH, json=batch(row(p))).status_code == 422
    # An outsourced claim cannot be handed over until received and accepted.
    body = batch(row(p, kind='handover', sets=8), row(p, task_id='external', kind='handover', sets=2))
    response = p.post(BATCH, json=body)
    assert response.status_code == 422 and '第 2 行' in response.json()['detail']
    assert read(p) == view
    ok(send(p, task_id='external', kind='return', sets=5))
    ok(send(p, task_id='external', kind='accept', sets=4, rejected=1))
    body = batch(row(p, kind='handover', sets=8), row(p, task_id='external', kind='handover', sets=2))
    assert ok(p.post(BATCH, json=body)) == ok(p.post(BATCH, json=body)) == {'count': 2}
    view = read(p)
    assert view['summary']['handed'] == 10 and view['summary']['completed_unhanded'] == 4
    assert all(d['posted']['data']['entry']['evidence'] for d in view['documents'][-2:])
    assert len(set(d['posted']['id'] for d in view['documents'])) == 6
    assert p.post(BATCH, json=batch(row(p, kind='handover', sets=3))).status_code == 422
    assert read(p) == view


def test_batch_factory_permission_receipt_owner_and_fence(production):
    p = production
    body = batch(row(p))
    assert p.post(BATCH, json=dict(body, factory_id='huakang-b')).status_code == 422
    p.cutting_auth['user'] = user('read', 'report_write', factory='huakang-b')
    assert p.post(BATCH, json=body).status_code == 403
    p.cutting_auth['user'] = user('read', 'handover_write')
    assert p.post(BATCH, json=body).status_code == 403
    p.cutting_auth['user'] = user('read', 'report_write')
    ok(p.post(BATCH, json=body))
    assert p.post(BATCH, json=batch(row(p, kind='handover'))).status_code == 403
    changed = deepcopy(body)
    changed['rows'][0]['entry']['sets'] += 1
    assert p.post(BATCH, json=changed).status_code == 409
    p.cutting_auth['user'] = replace(user('read'), id='other')
    assert p.post(BATCH + '/recover', json={'command': body}).status_code == 409
    p.cutting_auth['user'] = user('read')
    assert ok(p.post(BATCH + '/recover', json={'command': body})) == {'state': 'committed', 'result': {'count': 1}}
    queued = batch(row(p, kind='handover'))
    assert ok(p.post(BATCH + '/recover', json={'command': queued})) == {'state': 'abandoned'}
    p.cutting_auth['user'] = user('read', 'handover_write')
    assert p.post(BATCH, json=queued).status_code == 409
    assert len(read(p)['documents']) == 1


def test_batch_rejects_blank_mixed_duplicate_or_future_and_requires_real_evidence(production):
    p = production
    first = row(p)
    blank = deepcopy(first)
    blank['entry'].pop('sets')
    for body in [
        batch(blank), batch(first, row(p)), batch(first, row(p, task_id='external', day='2026-10-14')),
        batch(first, row(p, task_id='external', kind='handover')),
        batch(first, dict(row(p, task_id='external'), expected_version=first['expected_version'] + 1)),
        batch(row(p, day='2026-11-01')), batch(row(p, kind='handover', handover_exception=True, exception_reason=' ')),
        batch(row(p, exception_reason='')), batch(row(p, kind='accept')),
    ]:
        assert p.post(BATCH, json=body).status_code == 422
    assert not read(p)['documents']
    ok(p.post(BATCH, json=batch(row(p, sets=0))))
    assert read(p)['documents'][0]['posted']['data']['entry']['sets'] == 0


def test_batch_handover_uses_authenticated_sender_and_per_row_exception(production):
    p = production
    ok(send(p, sets=12))
    first = row(p, kind='handover', sets=5, evidence='', exception_reason='')
    ok(p.post(BATCH, json=batch(first)))
    event = read(p)['documents'][-1]['posted']
    assert event['actor_id'] == 'test-user' and event['data']['sent_by']['username'] == 'synthetic'
    assert event['data']['handover_status'] == 'pending_receipt'
    assert not event['data']['entry']['evidence']
    exceptional = row(p, kind='handover', sets=3, handover_exception=True, evidence='', exception_reason='包装破损')
    ok(p.post(BATCH, json=batch(exceptional)))
    result = read(p)
    assert result['documents'][-1]['posted']['data']['entry']['exception_reason'] == '包装破损'
    assert result['tasks'][0]['balance']['pending_receipt'] == 8


def test_draft_and_existing_documents_cannot_be_overwritten(production):
    p = production
    ok(send(p, 'save'))
    original = read(p)
    assert p.post(BATCH, json=batch(row(p))).status_code == 409
    assert p.post(BATCH, json=batch(dict(row(p, day='2026-10-16'),
                                         document_id=original['documents'][0]['document_id']))).status_code == 409
    assert original == read(p)
    ok(send(p, document_id=original['documents'][0]['document_id']))
    ok(send(p, 'save', kind='handover', sets=4))
    assert p.post(BATCH, json=batch(row(p, kind='handover'))).status_code == 409
    assert read(p)['summary']['handed'] == 0


def test_batch_historical_handover_does_not_reopen_cancelled_production(production):
    p = production
    ok(send(p))
    amend(p, True)
    assert p.post(BATCH, json=batch(row(p, day='2026-10-16'))).status_code == 409
    ok(p.post(BATCH, json=batch(row(p, kind='handover', sets=7))))
    assert read(p)['summary']['completed_unhanded'] == 3


def test_two_unplanned_orders_rollback_first_output_and_stale_version(unplanned):
    p, resource = unplanned
    bom = read_order(p)['current']['data']['bom']
    with Session(p.engine) as db:
        other = OrderLedgerLine(id='line-2', factory_id='huakang-c', customer_code='sample',
            customer_name='合成洋行', identity_key='sample2', reference_no='000124', product_no='00012',
            quantity=100, status='active', data={'quantity': '100', 'requested_ship_date': '2026-10-30'},
            created_at='2026-10-09', updated_at='2026-10-09')
        db.add(other)
        db.flush()
        ledger.dispatch(db, other, DispatchIn(expected_revision=1, recipients=['cutting']), 'sales')
        db.commit()
    p.cutting_auth['user'] = user('read', 'bom_write')
    current = ok(p.post(BASE + '/orders/line-2/bom', json=command(
        expected_version=1, bom_id=bom['id'], bom_version=bom['version'], target_sets=50, quantity_basis='每套两件')))
    p.cutting_auth['user'] = user('read', 'report_write')

    def initial_row(line):
        raw = initial(p, resource)
        return dict(line_id=line, **{key: raw[key] for key in
                    ('expected_version', 'document_id', 'initial_resource', 'entry')})

    body = batch(initial_row('line-1'), initial_row('line-2'))
    assert current['current']['version'] == body['rows'][1]['expected_version']
    before = read(p)
    body['rows'][1]['expected_version'] += 1
    assert p.post(BATCH, json=body).status_code == 409
    assert read(p) == before
    body['rows'][1]['expected_version'] -= 1
    assert ok(p.post(BATCH, json=body)) == {'count': 2}
    assert read(p)['tasks'][0]['unplanned'] and read(p)['summary']['completed'] == 15
    other = ok(p.get(BASE + '/orders/line-2/reports', params={'factory_id': 'huakang-c'}))
    assert other['tasks'][0]['unplanned'] and other['summary']['completed'] == 15


def test_backdated_handover_respects_later_usage_and_locked_month(production, monkeypatch):
    p = production
    ok(send(p, sets=10))
    ok(send(p, day='2026-10-17', kind='handover', sets=8))
    before = read(p)
    # Eight sets already moved on a later day. As-of the 16th, ten are visible,
    # yet only two can safely be handed over without invalidating the 17th.
    response = p.post(BATCH, json=batch(row(p, day='2026-10-16', kind='handover', sets=3)))
    assert response.status_code == 422 and '交接数量超过' in response.json()['detail']
    monkeypatch.setattr('app.services.cutting_period_guards.locked', lambda db: {'2026-10': object()})
    for kind in ('daily', 'handover'):
        response = p.post(BATCH, json=batch(row(p, day='2026-10-16', kind=kind, sets=2)))
        assert response.status_code == 409 and '已锁至' in response.json()['detail']
    assert read(p) == before
