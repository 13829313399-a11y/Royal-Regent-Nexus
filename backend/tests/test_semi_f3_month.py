from datetime import datetime
from zoneinfo import ZoneInfo
from uuid import uuid4
from pathlib import Path
import json, os
from semi_test_client import login_as, ROLES, create_app
from test_semi_batch3 import create_count, lines, FACTORY
from test_semi_batch4 import read, URL
from test_semi_count03 import run
from test_semi_rework_and_closures import submit, snapshot
from semi_test_client import make_client
from fastapi.testclient import TestClient
from threading import Barrier
from concurrent.futures import ThreadPoolExecutor
from app.services import semi_inventory_setup as service


def save(name, data):
    dest = os.environ.get('F3_EVIDENCE')
    if dest:
        Path(dest, name).write_bytes(
            data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False, indent=2).encode()
        )


def lock(c, m, ver, status=200):
    r = c.post(
        URL + '/lock',
        json={
            **FACTORY,
            'month': m,
            'request_id': str(uuid4()),
            'expected_version': ver,
            'confirmed': True,
            'confirmed_early': True,
            'note': '虚构数量月结',
        },
    )
    assert r.status_code == status, r.text
    return r.json()


def download(c, m, archive=None):
    params = {**FACTORY, 'month': m, **({'archive_version': archive} if archive else {})}
    result = read(c, 'monthly', month=m, **({'archive_version': archive} if archive else {}))
    r = c.get(URL + '/monthly/export', params={**params, 'version': result['version']})
    assert r.status_code == 200, r.text
    return r.content


def test_f3_month_A_B_C_defer_locked_review(monkeypatch):
    monkeypatch.setitem(ROLES, 'keeper2', ('huakang-c', ['read', 'operate'], False))
    with make_client(monkeypatch) as c, TestClient(create_app()) as other:
        login_as(c, 'keeper')
        a = submit(
            c, 'RECEIPT', lot='F3-A', quantity='100', source_no='F3-RECEIPT-A', business_date='2026-11-10'
        )
        b = submit(
            c, 'RECEIPT', lot='F3-B', quantity='40', source_no='F3-RECEIPT-B', business_date='2026-11-10'
        )
        cc = submit(
            c, 'RECEIPT', lot='F3-C', quantity='20', source_no='F3-RECEIPT-C', business_date='2026-11-10'
        )
        with monkeypatch.context() as mp:
            mp.setattr(
                service, 'business_now', lambda: datetime(2026, 11, 28, 8, tzinfo=ZoneInfo('Asia/Shanghai'))
            )
            A = create_count(c, a['id'])
            B = create_count(c, b['id'])
            C = create_count(c, cc['id'])
        B, _ = run(c, B, 'SUBMIT', lines=lines(B, ['41']))
        C, _ = run(c, C, 'SUBMIT', lines=lines(C, ['19']))
        login_as(c, 'supervisor')
        C, _ = run(c, C, 'POST', review_pending=True)
        initial = read(c, 'records', month='2026-11')
        assert (
            initial['metrics']['drafts'] == 2
            and len(initial['pending_reviews']) == 1
            and not initial['ready_to_lock']
        )
        index = {x['count_no']: x for x in initial['checks'] if x['count_no']}
        assert (
            index[A['count_no']]['assignee_id'] == 'r3-user-keeper'
            and index[A['count_no']]['level'] == 'REQUIRED'
        )
        assert index[B['count_no']]['level'] == 'REQUIRED' and index[C['count_no']]['level'] == 'FOLLOWUP'
        save('01-原月三单.json', initial)
        lock(c, '2026-11', initial['verification_version'], 409)
        login_as(c, 'keeper')
        run(c, A, 'DEFER', 403, reason='仓管不得延期')
        run(c, A, 'SAVE', 409, lines=lines(A, ['']), business_date='2026-12-01')
        login_as(c, 'supervisor')
        run(c, B, 'DEFER', 409, reason='已实盘不能延期')
        run(c, A, 'DEFER', 422, reason='夹带实盘', lines=lines(A, ['0']))
        login_as(other, 'supervisor')
        payload = {
            **FACTORY,
            'request_id': str(uuid4()),
            'action': 'DEFER',
            'expected_revision': A['revision'],
            'business_date': A['business_date'],
            'confirmed': True,
            'reason': '未到现场实盘，主管确认延期',
        }
        from test_semi_batch3 import URL as INV

        endpoint = INV + '/counts/' + A['count_no']
        gate = Barrier(2)

        def send(pack):
            cli, body = pack
            gate.wait(timeout=10)
            return cli.post(endpoint, json=body)

        with ThreadPoolExecutor(max_workers=2) as pool:
            rs = list(pool.map(send, [(c, payload), (other, {**payload, 'request_id': str(uuid4())})]))
        assert sorted(r.status_code for r in rs) == [200, 409], [r.text for r in rs]
        win = 0 if rs[0].status_code == 200 else 1
        A = rs[win].json()
        # Exact winning payload replay, no extra record.
        winning = payload if win == 0 else None
        if winning:
            assert c.post(endpoint, json=winning).json() == A
        assert A['business_date'] == '2026-12-01' and len(A['deferrals']) == 1
        old = read(c, 'records', month='2026-11')
        new = read(c, 'records', month='2026-12')
        assert (
            old['metrics']['drafts'] == 1
            and new['metrics']['drafts'] == 1
            and old['deferred_counts'][0]['to_month'] == '2026-12'
        )
        assert {x['count_no'] for x in old['unfinished_counts']} == {B['count_no']}
        save('02-延期原月.json', old)
        save('03-延期新月.json', new)
        lock(c, '2026-11', old['verification_version'], 409)
        B, _ = run(c, B, 'POST')
        ready = read(c, 'records', month='2026-11')
        assert ready['ready_to_lock'] and ready['metrics']['drafts'] == 0
        signed = lock(c, '2026-11', ready['verification_version'])
        before = download(c, '2026-11', signed['archive_version'])
        save('04-原月签时.xlsx', before)
        st = snapshot(c)[0]
        run(c, C, 'REVIEW', 422, lines=lines(C, ['99']), reason='夹带写量')
        login_as(c, 'keeper')
        run(c, C, 'REVIEW', 403, reason='越权')
        login_as(c, 'supervisor')
        C, body = run(c, C, 'REVIEW', reason='已核实差异依据，锁后补结论')
        assert not C['review_pending'] and snapshot(c)[0] == st
        assert c.post(INV + '/counts/' + C['count_no'], json=body).json() == C
        assert read(c, 'records', month='2026-11')['pending_reviews'] == []
        assert download(c, '2026-11', signed['archive_version']) == before
        login_as(c, 'keeper')
        A, _ = run(c, A, 'SUBMIT', lines=lines(A, ['98']), business_date='2026-12-02')
        login_as(c, 'supervisor')
        A, body = run(c, A, 'POST')
        assert c.post(INV + '/counts/' + A['count_no'], json=body).json() == A
        assert snapshot(c)[0][a['id']]['quantity'] == '98'
        assert snapshot(c)[0][b['id']]['quantity'] == '41' and snapshot(c)[0][cc['id']]['quantity'] == '19'
        assert download(c, '2026-11', signed['archive_version']) == before
        save('05-原签复下.xlsx', download(c, '2026-11', signed['archive_version']))
        save('06-新月实时.xlsx', download(c, '2026-12'))
        save(
            '07-原单与库存.json',
            {
                'A': A,
                'B': B,
                'C': C,
                'stock': snapshot(c)[0],
                'old': read(c, 'records', month='2026-11'),
                'new': read(c, 'records', month='2026-12'),
            },
        )


def test_f3_ever_counted_and_assignment_transfer(monkeypatch):
    monkeypatch.setitem(ROLES, 'keeper2', ('huakang-c', ['read', 'operate'], False))
    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        a = submit(c, 'RECEIPT', lot='F3-EVER', quantity='6')
        d = create_count(c, a['id'])
        d, _ = run(c, d, 'SAVE', lines=lines(d, ['0']))
        d, _ = run(c, d, 'SAVE', lines=lines(d, ['']))
        login_as(c, 'supervisor')
        run(c, d, 'DEFER', 409, reason='原实盘零也不能延期')
        d, _ = run(c, d, 'HANDOVER', target_id='r3-user-keeper2', reason='按权限交办')
        month = d['business_date'][:7]
        m = read(c, 'records', month=month)
        assert (
            next(x for x in m['checks'] if x['count_no'] == d['count_no'])['assignee_id'] == 'r3-user-keeper2'
        )
        from app import db
        from sqlalchemy import select
        from app.models.auth import AuthUserRole

        with db.SessionLocal() as s:
            binding = s.scalar(select(AuthUserRole).where(AuthUserRole.user_id == 'r3-user-keeper2'))
            s.delete(binding)
            s.commit()
        m = read(c, 'records', month=month)
        assert next(x for x in m['checks'] if x['count_no'] == d['count_no'])['assignee_id'] == ''
        login_as(c, 'keeper')
        run(c, d, 'SAVE', 403, lines=lines(d, ['6']))


def test_f3_noncount_assignment_carry_reassign_revoke_and_resolve(monkeypatch):
    from app import db
    from app.models.auth import AuthUserRole
    from sqlalchemy import select

    monkeypatch.setitem(ROLES, 'keeper2', ('huakang-c', ['read', 'operate'], False))
    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        a = submit(c, 'RECEIPT', lot='ASSIGN-PACK', quantity='20', business_date='2026-11-10')
        pkg = submit(
            c,
            'PACK_SEND',
            batch_id=a['id'],
            quantity='10',
            business_date='2026-11-11',
            source_no='F3-PACK-ORI',
        )

        def todo(month='2026-12'):
            r = c.get(URL + '/todos', params={**FACTORY, 'month': month})
            assert r.status_code == 200, r.text
            return r.json()['checks']

        initial = next(x for x in todo() if x['id'] == 'PACK:' + pkg['id'])
        assert initial['assignee_id'] == 'r3-user-keeper' and initial['origin_month'] == '2026-11'
        login_as(c, 'supervisor')
        r = read(c, 'records', month='2026-11')
        check = next(x for x in r['checks'] if x['id'] == initial['id'])

        def choose(q=''):
            return c.get(
                URL + '/assignees', params={**FACTORY, 'month': '2026-11', 'check_id': check['id'], 'q': q}
            )

        eligible = choose()
        assert eligible.status_code == 200, eligible.text
        available = {x['username'] for x in eligible.json()['assignees']}
        assert {'keeper', 'keeper2'} <= available and not {'other', 'readonly'} & available
        assert all(x['username'] in available for x in choose('隔离').json()['assignees'])

        def assign_body(target):
            return {
                **FACTORY,
                'month': '2026-11',
                'check_id': check['id'],
                'target_id': target,
                'expected_version': read(c, 'records', month='2026-11')['verification_version'],
                'request_id': str(uuid4()),
                'reason': '虚构包装交办',
            }

        bad = assign_body('r3-user-other')
        assert c.post(URL + '/assign', json=bad).status_code == 403
        cmd = assign_body('r3-user-keeper2')
        res = c.post(URL + '/assign', json=cmd)
        assert res.status_code == 200, res.text
        assert c.post(URL + '/assign', json=cmd).json() == res.json()
        assert c.post(URL + '/assign', json=assign_body('r3-user-keeper2')).status_code == 409
        save('交办-改派原事件.json', res.json())
        login_as(c, 'keeper2')
        old = todo()
        assert choose().status_code == 403
        assert (
            len([x for x in old if x['id'] == initial['id']]) == 1
            and next(x for x in old if x['id'] == initial['id'])['assignee_id'] == 'r3-user-keeper2'
        )
        assert todo() == old
        assert c.post(URL + '/assign', json=cmd).status_code == 403
        login_as(c, 'keeper')
        assert not any(x['id'] == initial['id'] for x in todo())
        with db.SessionLocal() as s:
            u = s.scalar(select(AuthUserRole).where(AuthUserRole.user_id == 'r3-user-keeper2'))
            s.delete(u)
            s.commit()
        login_as(c, 'supervisor')
        item = next(x for x in todo() if x['id'] == initial['id'])
        assert item['assignment_state'] == 'REVOKED' and not item['assignee_id']
        save('交办-撤权回主管.json', item)
        assert 'keeper2' not in {x['username'] for x in choose().json()['assignees']}
        cmd = assign_body('r3-user-keeper')
        assert c.post(URL + '/assign', json=cmd).status_code == 200
        login_as(c, 'keeper')
        assert any(x['id'] == initial['id'] for x in todo())
        from semi_packaging_fixture import source_submit

        submit(c, 'PACK_RECEIVE', 403, original_id=pkg['id'], quantity='1', responsible_person='仓管禁止代签')
        source_submit(
            c,
            'PACK_RECEIVE',
            original_id=pkg['id'],
            quantity='10',
            business_date='2026-12-02',
            responsible_person='虚构包装签收',
        )
        assert not any(x['id'] == initial['id'] for x in todo())
        assert not any(x['id'] == initial['id'] for x in read(c, 'records', month='2026-11')['checks'])
        save('交办-处理后原月.json', read(c, 'records', month='2026-11'))
