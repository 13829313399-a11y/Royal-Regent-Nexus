"""Initial output via the real reporting API, using only the isolated cutting test DB."""
from datetime import date
from pathlib import Path
import runpy
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations

from test_cutting_ops import BASE, client, command, state, user
from test_cutting_orders import amend, bound, flow, post, read as order_view
from test_cutting_planning import planned, resource, task, save, publish
from test_cutting_reporting import URL, ok, production, read, send


DAY = '2026-10-13'
NEXT = '2026-10-14'


@pytest.fixture
def unplanned(flow, monkeypatch):
    monkeypatch.setattr('app.services.cutting_planning.business_today', lambda: date(2026, 10, 31))
    migration = runpy.run_path(str(
        Path(__file__).parents[1] / 'alembic/versions/20261010_0155_cutting_production_events.py'))
    with flow.engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            migration['upgrade']()
    bound(flow)  # Customer quantity 100, engineering target 50 sets. No plan or requisition.
    ref = resource(flow)
    flow.cutting_auth['user'] = user('read', 'report_write', 'handover_write')
    return flow, ref


def orders(p, day=DAY, **filters):
    return ok(p.get(BASE + '/workspace/tasks', params={
        'factory_id': 'huakang-c', 'scope': 'orders', 'day': day, **filters,
    }))


def initial(p, ref, **changes):
    version = read(p)['version']
    return command(
        expected_version=version,
        document_id=uuid4().hex,
        initial_resource=dict(id=ref['id'], version=ref['version']),
        entry=dict(task_id=str(uuid4()), plan_version=version, day=DAY, kind='daily',
                   mode='sets', sets=15, parts=[], rejected=0, scrap=0,
                   evidence='合成裁剪现场实绩单', exception_reason='提前裁剪，现场已核对实际完成量') | changes,
    )


def test_first_output_starts_unplanned_order_without_synthesizing_a_plan(unplanned):
    p, ref = unplanned
    board = orders(p)
    assert board['total'] == 1 and len(board['orders']) == 1
    row = board['orders'][0]
    assert row['line_id'] == 'line-1' and row['order_no'] == '000123'
    assert row['target_sets'] == 50 and row['started_on'] is None and not row['task_rows']
    assert orders(p, q='unmatched')['total'] == 0
    assert orders(p, q='00012')['total'] == 1

    body = initial(p, ref)
    posted = ok(p.post(URL + '/post', json=body))
    assert ok(p.post(URL + '/post', json=body)) == posted
    assert len(posted['documents']) == len(posted['tasks']) == 1
    task = posted['tasks'][0]
    assert task['task_id'] == body['entry']['task_id']
    assert task['target_sets'] == 50 and not task['historical']
    context = posted['documents'][0]['posted']['data']['context']
    assert context['resource_id'] == ref['id'] and context['execution'] == 'internal'
    assert context['bom_id'] == order_view(p)['current']['data']['bom']['id']
    assert posted['summary']['completed'] == 15 and posted['summary']['remaining'] == 35
    assert read(p, '2026-10-12')['summary']['completed'] == 0
    started = orders(p)['orders'][0]
    assert started['started_on'] == DAY and len(started['task_rows']) == 1
    assert started['task_rows'][0]['daily_document_id'] == body['document_id']

    assert send(p, day=DAY, sets=5).status_code == 422
    assert send(p, kind='handover', day=DAY, sets=16).status_code == 422
    finished = ok(send(p, day=NEXT, sets=35))
    assert finished['summary']['completed'] == 50 and finished['summary']['remaining'] == 0
    handed = ok(send(p, kind='handover', day=NEXT, sets=50))
    assert handed['summary']['actual_delivery'] == 50
    assert len(handed['documents']) == 3 and handed['summary']['planned'] == 0
    assert orders(p, NEXT)['orders'][0]['started_on'] == DAY
    assert not (order_view(p)['current']['data'].get('planning') or {}).get('published')
    daily = ok(p.get(BASE + '/workspace/tasks', params={'factory_id': 'huakang-c', 'day': NEXT}))
    assert daily['stats']['planned'] == daily['stats']['unreported'] == 0


@pytest.mark.parametrize(('action', 'changes'), [
    ('save', {}),
    ('post', {'sets': 0}),
    ('post', {'day': '2026-11-01'}),
    ('post', {'exception_reason': ''}),
    ('post', {'kind': 'handover'}),
    ('post', {'plan_version': 9999}),
])
def test_rejected_first_entry_never_creates_work(unplanned, action, changes):
    p, ref = unplanned
    before = read(p)
    result = p.post(URL + '/' + action, json=initial(p, ref, **changes))
    assert result.status_code in (409, 422), result.text
    assert read(p) == before
    assert orders(p)['orders'][0]['started_on'] is None


def test_supplemental_schedule_preserves_started_work(unplanned):
    p, ref = unplanned
    body = initial(p, ref)
    first = ok(p.post(URL + '/post', json=body))
    task_id = first['tasks'][0]['task_id']
    p.cutting_auth['user'] = user('read', 'report_write', 'handover_write', 'plan_write', 'plan_publish')
    schedule = task(ref, date_basis='actual', actual_issue_date='2026-10-12', actual_issue_reference='现场核对依据')
    ok(save(p, [schedule]))
    assert publish(p).status_code == 409
    ok(save(p, [dict(schedule, task_id=task_id)]))
    assert orders(p, scope='production_orders')['total'] == 0
    ok(publish(p))
    assert orders(p, scope='production_orders')['total'] == 1
    assert len(read(p)['tasks']) == 1
    assert orders(p)['orders'][0]['scheduled']
    later = ok(send(p, day=NEXT, sets=12))
    assert later['summary']['completed'] == later['tasks'][0]['balance']['completed'] == 27
    settlement = later['tasks'][0]['settlement_context']
    assert settlement['plan_version'] == body['entry']['plan_version']
    assert send(p, kind='handover', day=NEXT, sets=27).status_code == 422
    handed = ok(send(p, kind='handover', day=NEXT, sets=27, plan_version=settlement['plan_version']))
    assert handed['summary']['actual_delivery'] == 27


def test_start_is_derived_from_effective_output_only(unplanned):
    p, ref = unplanned
    body = initial(p, ref)
    ok(p.post(URL + '/post', json=body))
    ok(send(p, document_id=body['document_id'], day=NEXT, sets=12))
    assert orders(p, NEXT)['orders'][0]['started_on'] == NEXT
    assert not orders(p)['orders'][0]['started_on']
    ok(send(p, 'void', document_id=body['document_id']))
    assert not orders(p, NEXT)['orders'][0]['started_on']


def test_active_first_output_protects_bom_and_void_releases_resource(unplanned):
    p, ref = unplanned
    body = initial(p, ref)
    ok(p.post(URL + '/post', json=body))
    p.cutting_auth['user'] = user('read', 'report_write', 'bom_write')
    current = order_view(p)['current']
    bom = current['data']['bom']
    changed = post(p, 'bom', expected_version=current['version'], bom_id=bom['id'],
                   bom_version=bom['version'], target_sets=49, quantity_basis='工程复核订单套数')
    assert changed.status_code == 409 and '未排期报产' in changed.json()['detail']
    ok(send(p, 'void', document_id=body['document_id']))
    assert not order_view(p)['current']['data'].get('unplanned_task')
    assert not orders(p)['orders'][0]['task_rows']
    again = ok(p.post(URL + '/post', json=initial(p, ref, sets=5)))
    assert again['summary']['completed'] == 5


def test_void_with_another_draft_keeps_original_task_until_discard(unplanned):
    p, ref = unplanned
    body = initial(p, ref)
    ok(p.post(URL + '/post', json=body))
    draft_id = uuid4().hex
    ok(send(p, 'save', day=NEXT, document_id=draft_id, sets=3))
    ok(send(p, 'void', document_id=body['document_id']))
    row = orders(p, NEXT)['orders'][0]
    assert not row['started_on'] and row['task_rows'][0]['daily_document_id'] == draft_id
    assert order_view(p)['current']['data']['unplanned_task']['task_id'] == body['entry']['task_id']
    ok(send(p, 'discard', document_id=draft_id))
    assert not order_view(p)['current']['data'].get('unplanned_task')


def test_outsourced_first_output_starts_but_does_not_accept_or_hand_over(unplanned):
    p, _ = unplanned
    p.cutting_auth['user'] = user('read', 'master_write', 'report_write', 'return_write',
                                  'acceptance_write', 'handover_write')
    ref = resource(p, 'R02', 'outsourced')
    ok(p.post(URL + '/post', json=initial(p, ref)))
    row = orders(p, execution='outsourced')['orders'][0]
    assert row['started_on'] == DAY and row['completed'] == 0
    assert row['task_rows'][0]['execution'] == 'outsourced'
    assert send(p, kind='handover', day=DAY, sets=1).status_code == 422
    ok(send(p, kind='return', day=DAY, sets=15))
    ok(send(p, kind='accept', day=DAY, sets=14, rejected=1))
    assert orders(p)['orders'][0]['completed'] == 14
    handed = ok(send(p, kind='handover', day=DAY, sets=14))
    assert handed['summary']['actual_delivery'] == 14


def test_resource_change_requires_review(unplanned):
    p, ref = unplanned
    ok(p.post(URL + '/post', json=initial(p, ref)))
    p.cutting_auth['user'] = user('read', 'master_write', 'report_write')
    ok(state(p, ref, 'inactive'))
    assert orders(p, NEXT)['orders'][0]['stale']
    assert send(p, day=NEXT).status_code == 409


def test_existing_task_cannot_be_replaced_by_another_initial_entry(unplanned):
    p, ref = unplanned
    first = ok(p.post(URL + '/post', json=initial(p, ref)))
    another = p.post(URL + '/post', json=initial(p, ref, day=NEXT))
    assert another.status_code in (409, 422), another.text
    assert read(p) == first


def test_unauthorized_stale_or_cancelled_start_writes_nothing(unplanned):
    p, ref = unplanned
    body = initial(p, ref)
    p.cutting_auth['user'] = user('read')
    assert p.post(URL + '/post', json=body).status_code == 403
    p.cutting_auth['user'] = user('read', 'report_write', factory='huakang-a')
    assert p.post(URL + '/post', json=body).status_code == 403
    p.cutting_auth['user'] = user('read', 'report_write', 'master_write')
    replacement = resource(p, code='R02')
    ok(state(p, ref, 'inactive'))
    stale = p.post(URL + '/post', json=initial(p, ref))
    assert stale.status_code in (409, 422), stale.text
    amend(p, cancelled=True)
    cancelled = p.post(URL + '/post', json=initial(p, replacement))
    assert cancelled.status_code in (409, 422), cancelled.text
    assert not read(p)['documents']


def test_production_orders_exclude_unplanned_work_even_after_output(unplanned):
    p, ref = unplanned
    assert orders(p, scope='production_orders')['orders'] == []
    ok(p.post(URL + '/post', json=initial(p, ref)))
    board = orders(p, scope='production_orders', q='00012')
    assert board['total'] == 0 and board['orders'] == board['data'] == []
    assert board['stats'] == orders(p)['stats']


def test_production_orders_include_published_future_tasks_and_filter_by_executor(production):
    p = production
    board = orders(p, scope='production_orders', q='00012')
    assert board['total'] == 1 and board['orders'][0]['scheduled']
    assert {row['task_id'] for row in board['data']} == {'task-1', 'external'}
    internal = orders(p, scope='production_orders', execution='internal')
    assert [row['task_id'] for row in internal['orders'][0]['task_rows']] == ['task-1']
    assert orders(p, scope='production_orders', q='unmatched')['total'] == 0


def test_published_order_groups_tasks_once_and_requires_its_existing_task(production):
    p = production
    board = orders(p)
    assert board['total'] == 1 and len(board['orders']) == 1
    assert {row['task_id'] for row in board['orders'][0]['task_rows']} == {'task-1', 'external'}
    p.cutting_auth['user'] = user('read', 'master_write', 'report_write')
    extra = resource(p, code='R03')
    before = read(p)
    rejected = p.post(URL + '/post', json=initial(p, extra))
    assert rejected.status_code in (409, 422), rejected.text
    assert read(p) == before
    ok(send(p, day=DAY, sets=25))
    assert orders(p)['orders'][0]['started_on'] == DAY
    assert orders(p, '2026-10-15')['total'] == 1
