"""Worklist, summary and batch inputs must agree on the same isolated business facts."""
from test_cutting_ops import BASE, client, user
from test_cutting_orders import flow, amend, receive
from test_cutting_planning import planned, task, save, publish
from test_cutting_reporting import URL, production, send, ok, read
from test_cutting_initial_output import unplanned, initial


def board(p, scope='handover', day='2026-10-16', **kwargs):
    return ok(p.get(BASE + '/workspace/tasks', params=dict(
        factory_id='huakang-c', day=day, scope=scope, **kwargs)))


def test_handover_carries_forward_across_idle_days_and_tracks_drafts(production):
    p = production
    posted = ok(send(p, sets=13))
    assert board(p, day='2026-10-14')['total'] == 0
    current = board(p)
    row, = current['data']
    assert current['total'] == current['stats']['waiting_handover'] == 1
    assert current['stats']['unhanded'] == row['unhanded'] == 13
    assert current['stats']['completed'] == current['stats']['handed'] == row['planned'] == 0
    assert row['version'] == posted['version']
    assert row['mode'] == 'sets' and row['actual_review_pending'] and row['actual_supply'] is None
    assert row['settlement_version'] == row['plan_version'] == posted['tasks'][0]['plan_version']
    assert board(p, 'daily')['attention'] == current['attention'] == board(p, page=2)['attention']
    assert not board(p, page=2)['data'] and board(p, q='not-present')['attention'] == []
    assert board(p, execution='outsourced')['stats']['unhanded'] == 0
    draft_id = 'handover-draft-001'
    ok(send(p, 'save', document_id=draft_id, kind='handover', sets=4, day='2026-10-16'))
    assert board(p)['data'][0]['handover_draft_id'] == draft_id
    assert board(p, day='2026-10-15')['data'][0]['handover_draft_id'] is None
    ok(send(p, document_id=draft_id, kind='handover', sets=4, day='2026-10-16'))
    assert board(p)['data'][0]['handover_draft_id'] is None
    order, = board(p, 'orders')['orders']
    assert (order['completed'], order['handed'], order['unhanded']) == (13, 4, 9)
    assert board(p, 'reported', day='2026-10-16')['total'] == 0
    assert board(p, 'history', day='2026-10-16')['total'] == 1
    assert board(p, day='2026-10-15')['stats']['unhanded'] == 13
    assert board(p, day='2026-10-17')['stats']['unhanded'] == 9
    ok(send(p, kind='handover', sets=9, day='2026-10-17'))
    assert board(p, day='2026-10-17')['stats']['waiting_handover'] == 0
    assert board(p, day='2026-10-17')['total'] == 0


def test_only_accepted_outsourced_sets_count_and_alerts_group_by_order(production):
    p = production
    ok(send(p, sets=2))
    ok(send(p, task_id='external', sets=12))
    ok(send(p, task_id='external', kind='return', sets=10))
    assert board(p, execution='outsourced')['total'] == 0
    ok(send(p, task_id='external', kind='accept', sets=6, rejected=1))
    alerts = board(p, 'abnormal')
    assert alerts['total'] == alerts['stats']['abnormal'] == 2
    assert alerts['stats']['abnormal_orders'] == len(alerts['attention']) == 1
    assert alerts['stats']['waiting_handover'] == board(p)['total'] == 2
    assert alerts['stats']['pending_tasks'] == 2
    assert alerts['stats']['waiting_acceptance'] == 1
    assert board(p, execution='outsourced')['stats']['pending_tasks'] == 1
    assert alerts['stats']['unhanded'] == alerts['attention'][0]['unhanded'] == 8
    order, = board(p, 'orders')['orders']
    assert order['reasons'] == alerts['attention'][0]['reasons']
    assert order['reasons'].count('计划已逾期未完成') == 1
    assert '外发收回待验收' in order['reasons']
    filtered = board(p, execution='outsourced')
    assert filtered['attention'][0]['unhanded'] == 6
    external, = filtered['data']
    assert external['completed'] == 6
    progress = external['order_progress']
    assert progress['completed'] == order['completed'] == 8
    assert progress['target_sets'] == order['target_sets']
    assert progress['handed'] == order['handed']
    assert board(p, execution='internal')['data'][0]['order_progress'] == progress
    assert '外发收回待验收' not in board(p, execution='internal')['attention'][0]['reasons']
    ok(send(p, task_id='external', kind='accept', sets=3))
    assert '外发收回待验收' not in board(p)['attention'][0]['reasons']


def test_first_output_and_replan_keep_original_handover_source(unplanned):
    p, resource = unplanned
    order, = board(p, 'orders')['orders']
    assert order['version'] == read(p)['version'] and not order['task_rows']
    body = initial(p, resource)
    ok(p.post(URL + '/post', json=body))
    assert board(p)['data'][0]['unhanded'] == 15
    p.cutting_auth['user'] = user('read', 'report_write', 'handover_write', 'plan_write', 'plan_publish')
    schedule = task(resource, task_id=body['entry']['task_id'], date_basis='actual',
                    actual_issue_date='2026-10-12', actual_issue_reference='现场核对依据')
    ok(save(p, [schedule]))
    ok(publish(p))
    ok(send(p, day='2026-10-16', sets=10))
    row, = board(p, day='2026-10-14')['data']
    assert row['settlement_version'] == body['entry']['plan_version'] < row['plan_version']
    assert row['actual_supply'] == '2026-10-15' and not row['actual_review_pending']
    assert row['reported_sets'] == 25 and row['unhanded'] == 15
    ok(send(p, day='2026-10-14', kind='handover', sets=15, plan_version=row['settlement_version']))
    assert board(p)['stats']['unhanded'] == 10


def test_cancellation_keeps_historical_parts_balance_without_an_active_order(production):
    p = production
    ok(send(p, mode='parts', sets=0, parts=[dict(code='P01', good=18), dict(code='P02', good=10)]))
    assert not board(p)['total']
    ok(send(p, kind='match', mode='parts', sets=9))
    amend(p, cancelled=True)
    receive(p)
    row, = board(p)['data']
    assert row['mode'] == 'parts' and row['historical'] and row['unhanded'] == 9
    assert board(p, 'orders')['total'] == 0 and not board(p, 'abnormal')['data']
    ok(send(p, day='2026-10-16', kind='handover', mode='parts', sets=9,
            plan_version=row['settlement_version']))
    assert board(p)['stats']['unhanded'] == 0


def test_changed_order_shows_one_alert_and_cannot_leak_across_factories(production):
    p = production
    ok(send(p, sets=8))
    amend(p)
    p.cutting_auth['user'] = user('read')
    alerts = board(p, 'abnormal')
    assert alerts['stats']['order_changes'] == alerts['stats']['abnormal_orders'] == 1
    assert alerts['attention'] == [dict(line_id='line-1', reasons=['计划依据已变更'], unhanded=8)]
    assert all(row['historical'] and row['planned'] == 0 for row in alerts['data'])
    assert board(p)['data'][0]['unhanded'] == 8
    path = BASE + '/workspace/tasks'
    params = dict(scope='handover', day='2026-10-16', factory_id='huakang-c')
    assert p.get(path, params=dict(params, factory_id='huakang-b')).status_code == 422
    p.cutting_auth['user'] = user('read', factory='huakang-b')
    assert p.get(path, params=params).status_code == 403


def test_missing_day_prefers_selected_day_then_earliest_gap_until_completion(unplanned):
    p, resource = unplanned
    p.cutting_auth['user'] = user('read', 'report_write', 'plan_write', 'plan_publish')
    schedule = task(resource, date_basis='actual', actual_issue_date='2026-10-12',
                    actual_issue_reference='现场核对依据', days=[
                        dict(day='2026-10-15', sets=10), dict(day='2026-10-16', sets=15),
                        dict(day='2026-10-19', sets=25)])
    ok(save(p, [schedule]))
    ok(publish(p))
    assert board(p, 'abnormal', '2026-10-14')['total'] == 0
    assert board(p, 'abnormal')['data'][0]['missing_day'] == '2026-10-16'
    assert board(p, 'abnormal', '2026-10-17')['data'][0]['missing_day'] == '2026-10-15'
    ok(send(p, day='2026-10-16', sets=0))
    assert board(p, 'abnormal')['data'][0]['missing_day'] == '2026-10-15'
    ok(send(p, day='2026-10-17', sets=50))
    assert board(p, 'abnormal', '2026-10-19')['total'] == 0
    assert board(p, 'unreported', '2026-10-19')['total'] == 0
    assert board(p, 'handover', '2026-10-19')['stats']['unhanded'] == 50
