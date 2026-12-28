from semi_test_client import make_client
from semi_test_client import login_as
from test_semi_rework_and_closures import submit, snapshot
from test_warehouse_operations import payload
from uuid import uuid4
from test_semi_f3_month import save

URL = '/api/warehouse-operations/semi/flow-reviews'
F = {'factory_id': 'huakang-c'}


def read(c):
    r = c.get(URL, params=F)
    assert r.status_code == 200, r.text
    return r.json()


def req(c, kind, command, status=200):
    r = c.post(URL + '/request', json={**F, 'kind': kind, 'command': command})
    assert r.status_code == status, r.text
    return r.json()


def action(c, path, id, status=200, **fields):
    p = {
        **F,
        'original_id': id,
        'request_id': str(uuid4()),
        'expected_revision': read(c)['revision'],
        'business_date': '2026-12-08',
        'confirmed': True,
        **fields,
    }
    r = c.post(URL + '/' + path, json=p)
    assert r.status_code == status, r.text
    return p, r.json()


def test_borrow_approval_then_actual_issue_once(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        b = submit(c, 'RECEIPT', quantity='10', production_no='原单A')
        q = submit(c, 'REQUEST', quantity='6', production_no='领用B')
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
            reason='虚构经办借料依据',
        )
        assert c.post('/api/warehouse-operations/semi/documents', json=command).status_code == 422
        before = snapshot(c)
        r = req(c, 'BORROW', command)
        assert req(c, 'BORROW', command) == r and snapshot(c) == before
        action(c, 'decision', r['id'], 403, approve=True, reason='仓管不准批')
        action(c, 'execute', r['id'], 409)
        login_as(c, 'supervisor')
        _, d = action(c, 'decision', r['id'], approve=True, reason='只批准该批4件')
        assert snapshot(c) == before
        login_as(c, 'keeper')
        cmd, done = action(c, 'execute', r['id'])
        assert c.post(URL + '/execute', json=cmd).json() == done
        action(c, 'execute', r['id'], 409)
        stock, docs, _ = snapshot(c)
        assert stock[b['id']]['quantity'] == '6' and docs[q['id']]['issued_quantity'] == '4'
        i = docs[done['data']['result_id']]
        assert i['data']['borrow_source_order'] == '原单A' and i['data']['borrow_target_order'] == '领用B'
        save(
            '借料-审批及实发原件.json',
            {'request': r, 'decision': d, 'issue': i, 'stock': stock, 'requests': read(c)},
        )


def test_manual_task_clerk_proposal_and_close_approval(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        b = submit(c, 'RECEIPT', quantity='40')
        t = payload(
            c,
            'TASK',
            'semi',
            process_state='车缝完成',
            unit='只',
            quantity='25',
            business_date='2026-12-08',
            reason='虚构无工程原单的加工方案',
        )
        assert c.post('/api/warehouse-operations/semi/documents', json=t).status_code == 403
        before = snapshot(c)
        r = req(c, 'TASK', t)
        assert snapshot(c) == before
        login_as(c, 'supervisor')
        _, d = action(c, 'decision', r['id'], approve=True, reason='审核加工方案')
        id = d['data']['result_id']
        login_as(c, 'keeper')
        s = submit(c, 'PROCESS_SEND', batch_id=b['id'], task_id=id, quantity='40', business_date='2026-12-08')
        submit(
            c,
            'PROCESS_RETURN',
            original_id=s['id'],
            quantity='7',
            consumed_quantity='12',
            business_date='2026-12-08',
        )
        submit(c, 'RETURN', original_id=s['id'], quantity='3', business_date='2026-12-08')
        close = payload(
            c,
            'TASK_CLOSE',
            'semi',
            original_id=id,
            quantity='',
            confirmed=True,
            processing_close_scope='OUTPUT_ONLY',
            due_date='2026-12-15',
            reason='同意产出少回继续追料',
            business_date='2026-12-08',
        )
        before = snapshot(c)
        r = req(c, 'TASK_CLOSE', close)
        assert snapshot(c) == before
        login_as(c, 'supervisor')
        review = next(v for v in read(c)['requests'] if v['id'] == r['id'])['data']
        assert review['quantity'] == '18', ('计划25只，已收7只，待结产出18只', review['quantity'])
        assert review['close_facts']['planned'] == '25' and review['close_facts']['received'] == '7'
        inputs = review['close_facts']['inputs']
        assert [(row['source_no'], row['quantity'], row['unit']) for row in inputs] == [
            (s['data']['source_no'], '25', s['data']['unit'])
        ]
        assert review['close_facts']['due_date'] == '2026-12-15'
        assert snapshot(c) == before
        action(c, 'decision', r['id'], approve=True, reason='只结产出')
        login_as(c, 'keeper')
        done = next(v for v in read(c)['requests'] if v['id'] == r['id'])['data']
        assert (
            done['quantity'] == '18'
            and done['approval']['reason'] == '只结产出'
            and done['approval']['actor_name']
        )
        assert done['close_facts'] == review['close_facts']
        stock, docs, _ = snapshot(c)
        assert (
            docs[s['id']]['raw_returned_quantity'] == '3'
            and docs[s['id']]['consumed_quantity'] == '12'
            and docs[id]['settled_output_difference'] == '18'
            and docs[s['id']]['input_pending_quantity'] == '25'
        )
        save('加工-审批留原料继续追.json', {'stock': stock, 'docs': docs, 'decisions': read(c)})
