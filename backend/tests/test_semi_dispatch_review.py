"""Borrowed stock and replenishment are only issued after approval."""

from uuid import uuid4
from semi_test_client import make_client, login_as
from test_semi_f3_approvals import action, req, read
from test_semi_rework_and_closures import submit, snapshot
from test_warehouse_operations import payload, workspace


def borrow(c):
    b = submit(
        c, 'RECEIPT', quantity='10', production_no='SC-A', source_no='RK-052', source_line='002', lot='0009'
    )
    q = submit(c, 'REQUEST', quantity='6', production_no='SC-B', source_no='LL-052', source_line='01')
    command = payload(
        c,
        'ISSUE',
        'semi',
        process_state='车缝完成',
        unit='件',
        original_id=q['id'],
        batch_id=b['id'],
        quantity='4',
        business_date='2026-12-08',
        reason='配件同料，请借用四件',
    )
    return b, q, command


def summary(c):
    return workspace(c, 'semi', include_order_progress=True)['semi_summary']


def test_borrow_batch_readback_and_dashboard_match_actual_issue(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        b, q, command = borrow(c)
        before = snapshot(c)
        request = req(c, 'BORROW', command)
        login_as(c, 'supervisor')
        data = read(c)['requests'][0]['data']
        assert (
            data.get('source_batch_no'),
            data.get('batch_line'),
            data.get('batch_lot'),
            data.get('batch_balance'),
        ) == ('RK-052', '002', '0009', '10')
        assert data['batch_location'].endswith('A01')
        assert summary(c)['reviews']['operations'] == 1
        action(c, 'decision', request['id'], approve=True, reason='核对同料和余额后，同意借用')
        assert snapshot(c) == before
        login_as(c, 'readonly')
        assert 'ready_to_issue' not in summary(c)
        login_as(c, 'keeper')
        assert summary(c)['ready_to_issue'] == 1
        _, done = action(c, 'execute', request['id'])
        assert summary(c)['ready_to_issue'] == 0
        stock, docs, _ = snapshot(c)
        assert stock[b['id']]['quantity'] == '6' and docs[q['id']]['issued_quantity'] == '4'
        assert docs[done['data']['result_id']]['data']['borrow_target_order'] == 'SC-B'


def test_approved_borrow_is_not_actionable_when_another_issue_changed_its_batch(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        b, q, command = borrow(c)
        request = req(c, 'BORROW', command)
        login_as(c, 'supervisor')
        action(c, 'decision', request['id'], approve=True, reason='只批原批次与数量')
        login_as(c, 'keeper')
        submit(c, 'ISSUE', batch_id=b['id'], quantity='3', business_date='2026-12-08')
        assert read(c)['requests'][0]['data']['stale']
        action(c, 'execute', request['id'], 409)
        assert summary(c).get('ready_to_issue') == 0
        stock, docs, _ = snapshot(c)
        assert (stock[b['id']]['quantity'], docs[q['id']]['issued_quantity']) == ('7', '0')


def test_closed_borrow_request_and_unavailable_batch_dates_block_at_application(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        b, q, command = borrow(c)
        submit(
            c,
            'REQUEST_CLOSE',
            original_id=q['id'],
            quantity='6',
            confirmed=True,
            reason='需求已取消',
            business_date='2026-12-08',
        )
        login_as(c, 'keeper')
        command.update(expected_revision=workspace(c, 'semi')['revision'])
        req(c, 'BORROW', command, 409)
        other = submit(
            c, 'REQUEST', quantity='5', production_no='SC-C', source_no='LL-052B', business_date='2026-12-09'
        )
        req(
            c,
            'BORROW',
            {
                **command,
                'original_id': other['id'],
                'request_id': str(uuid4()),
                'expected_revision': workspace(c, 'semi')['revision'],
            },
            422,
        )
        assert not read(c)['requests']
