"""COUNT03: exercises actual auth/router and isolated synthetic ledger."""

import json, os
from pathlib import Path
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
from semi_test_client import login_as, ROLES
from test_semi_rework_and_closures import submit, snapshot
from test_semi_batch3 import inventory, lines, create_count, URL, FACTORY
from test_semi_batch4 import read
from semi_test_client import make_client


def targets(client, q):
    r = client.get(URL + '/assignees', params={**FACTORY, 'q': q})
    assert r.status_code == 200, r.text
    return r.json()['assignees']


def run(client, d, kind, code=200, **extra):
    body = {
        **FACTORY,
        'request_id': str(uuid4()),
        'action': kind,
        'expected_revision': d['revision'],
        'business_date': d['business_date'],
        'confirmed': True,
        **extra,
    }
    r = client.post(URL + '/counts/' + d['count_no'], json=body)
    assert r.status_code == code, (kind, r.status_code, r.text)
    print(kind, code, r.json().get('status', r.json().get('detail')))
    return r.json(), body


def test_count03_initial_chain(monkeypatch):
    monkeypatch.setitem(ROLES, 'keeper2', ('huakang-c', ['read', 'operate'], False))
    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        a = submit(c, 'RECEIPT', lot='COUNT03-A', quantity='100', unit='片')
        b = submit(c, 'RECEIPT', lot='COUNT03-B', quantity='40', unit='片')
        d = create_count(c, a['id'], b['id'])
        d, _ = run(c, d, 'SAVE', lines=lines(d, ['100', '41']))
        no = d['count_no']
        login_as(c, 'keeper2')
        create_count(c, a['id'], status=409)
        run(c, d, 'SAVE', 403, lines=lines(d, ['98', '41']))
        login_as(c, 'supervisor')
        month = d['business_date'][:7]
        m = read(c, 'records', month=month)
        assert m['metrics']['drafts'] == 1 and m['unfinished_counts'] == [
            {
                'count_no': no,
                'status': 'DRAFT',
                'blocking_month': month,
                'latest_date': d['business_date'],
                'latest_status': 'DRAFT',
                'historical_mismatch': False,
            }
        ]
        lock = {
            **FACTORY,
            'month': month,
            'expected_version': m['verification_version'],
            'request_id': str(uuid4()),
            'confirmed': True,
            'note': '隔离验证',
        }
        rr = c.post('/api/warehouse-operations/semi/closing/lock', json=lock)
        assert rr.status_code == 409, rr.text
        target = next(x['id'] for x in targets(c, 'keeper2') if x['name'] == '隔离模拟 keeper2')
        d, _ = run(c, d, 'HANDOVER', target_id=target, reason='模拟交班')
        assert [x['actual'] for x in d['lines']] == ['100', '41']
        login_as(c, 'keeper')
        run(c, d, 'SAVE', 403, lines=lines(d, ['98', '41']))
        login_as(c, 'keeper2')
        issue = submit(c, 'ISSUE', batch_id=a['id'], quantity='10', business_date=d['business_date'])
        login_as(c, 'supervisor')
        submit(c, 'CORRECTION', original_id=issue['id'], business_date=d['business_date'])
        stock = snapshot(c)[0]
        assert stock[a['id']]['quantity'] == '100' and stock[b['id']]['quantity'] == '40'
        login_as(c, 'keeper2')
        d = inventory(c)['counts'][0]
        assert d['changed_batch_ids'] == [a['id']]
        run(c, d, 'SUBMIT', 409, lines=lines(d, ['100', '41']))
        d, _ = run(c, d, 'REFRESH')
        assert [x['actual'] for x in d['lines']] == ['', '41'] and d['lines'][1]['reason'] == '复核差异'
        d, _ = run(c, d, 'SUBMIT', lines=lines(d, ['98', '41']))
        assert d['status'] == 'PENDING'
        run(c, d, 'CANCEL', 409, reason='尚待审批')
        login_as(c, 'supervisor')
        assert read(c, 'records', month=month)['metrics']['drafts'] == 1
        d, body = run(c, d, 'POST', review_pending=True)
        assert d['status'] == 'POSTED' and d['review_pending']
        followup = read(c, 'records', month=month)
        assert followup['metrics']['drafts'] == 0 and followup['pending_reviews'] == [
            {'count_no': no, 'status': 'POSTED'}
        ]
        reopened = create_count(c, a['id'])
        run(c, reopened, 'CANCEL', reason='核查待复核不占批后取消新草稿')
        replay = c.post(URL + '/counts/' + no, json=body)
        assert replay.json() == d
        assert [x['difference'] for x in d['lines']] == ['-2', '1']
        d, _ = run(c, d, 'REVIEW', reason='复核完成，差异已清')
        assert not d['review_pending']
        st, docs, _ = snapshot(c)
        assert [st[x['id']]['quantity'] for x in (a, b)] == ['98', '41']
        assert {
            x['data']['batch_id']: x['data']['quantity']
            for x in docs.values()
            if x['kind'] == 'STOCKTAKE' and x['data']['source_no'] == no
        } == {a['id']: '-2', b['id']: '1'}
        m = read(c, 'records', month=month)
        assert m['metrics']['drafts'] == 0
        r = c.get(
            '/api/warehouse-operations/semi/documents', params={**FACTORY, 'view': 'activity', 'search': no}
        )
        assert r.status_code == 200
        events = r.json()['rows']
        assert {'STOCKTAKE_HANDOVER', 'STOCKTAKE_SUBMIT', 'STOCKTAKE_REVIEW', 'STOCKTAKE_POST'} <= {
            e['kind'] for e in events
        }
        from openpyxl import load_workbook
        from io import BytesIO

        movements = c.get(
            '/api/warehouse-operations/semi/documents',
            params={**FACTORY, 'view': 'movements', 'kind': 'STOCKTAKE', 'search': no},
        ).json()
        excel = c.get(
            '/api/warehouse-operations/semi/documents/export',
            params={**FACTORY, 'kind': 'STOCKTAKE', 'search': no, 'version': movements['revision']},
        )
        assert excel.status_code == 200
        rows = list(load_workbook(BytesIO(excel.content)).active.values)[1:]
        assert {row[4]: row[10] for row in rows} == {'1': -2, '2': 1}
        assert all(row[11] == '半成品一仓／A01' and not row[12] and not row[15] for row in rows)
        print('ledger', no, 'A98 B41', json.dumps(d, ensure_ascii=False))
        target_dir = os.environ.get('COUNT03_EVIDENCE')
        if target_dir:
            p = Path(target_dir)
            p.mkdir(exist_ok=True, parents=True)
            for name, obj in [
                ('initial-count', d),
                ('initial-stock', [st[a['id']], st[b['id']]]),
                ('initial-log', events),
                ('initial-month', m),
            ]:
                (p / (name + '.json')).write_text(json.dumps(obj, ensure_ascii=False, indent=2))


def test_count03_atomic_overlap(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'admin')
        a = submit(c, 'RECEIPT', lot='CONCURRENT-A', quantity='10')
        b = submit(c, 'RECEIPT', lot='CONCURRENT-B', quantity='10')

        def attempt(ids):
            with TestClient(c.app) as peer:
                login_as(peer, 'keeper')
                return peer.post(
                    URL + '/counts', json={**FACTORY, 'batch_ids': ids, 'request_id': str(uuid4())}
                )

        with ThreadPoolExecutor(max_workers=2) as ex:
            result = list(ex.map(attempt, [[a['id']], [a['id'], b['id']]]))
        assert sorted(r.status_code for r in result) == [200, 409], [r.text for r in result]
        assert len(inventory(c)['counts']) == 1
        print(
            'parallel results',
            [(r.status_code, r.json().get('count_no', r.json().get('detail'))) for r in result],
        )


def test_count03_return_cancel_reopen_zero_and_auth(monkeypatch):
    monkeypatch.setitem(ROLES, 'keeper2', ('huakang-c', ['read', 'operate'], False))
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        a = submit(c, 'RECEIPT', lot='COUNT03-ZERO', quantity='5')
        b = submit(c, 'RECEIPT', lot='COUNT03-HELD', quantity='4')
        hold = submit(c, 'STOCK_HOLD', batch_id=b['id'])
        d = create_count(c, a['id'], b['id'])
        old = d
        run(c, d, 'POST', 422, lines=lines(d, ['', '4']))
        run(
            c,
            d,
            'POST',
            422,
            lines=[
                {'batch_id': a['id'], 'actual': '0', 'reason': ''},
                {'batch_id': b['id'], 'actual': '4', 'reason': ''},
            ],
        )
        assert [snapshot(c)[0][x['id']]['quantity'] for x in (a, b)] == ['5', '4']
        d, _ = run(c, d, 'SAVE', lines=lines(d, ['0', '4']))
        run(c, old, 'SAVE', 409, lines=lines(old, ['5', '4']))
        d, body = run(c, d, 'POST', lines=lines(d, ['0', '4']))
        assert c.post(URL + '/counts/' + d['count_no'], json=body).json() == d
        st = snapshot(c)[0]
        assert (
            st[a['id']]['quantity'] == '0'
            and st[b['id']]['quantity'] == '4'
            and st[b['id']]['stock_hold_id'] == hold['id']
        )
        login_as(c, 'keeper')
        d = create_count(c, a['id'])
        d, _ = run(c, d, 'SUBMIT', lines=lines(d, ['0']))
        run(c, d, 'CANCEL', 409, reason='不得越过待批')
        login_as(c, 'readonly')
        run(c, d, 'RETURN', 403, reason='拒绝')
        login_as(c, 'other')
        assert c.get(URL, params=FACTORY).status_code == 403
        run(c, d, 'POST', 403)
        login_as(c, 'supervisor')
        d, _ = run(c, d, 'RETURN', reason='退回负责人')
        run(c, d, 'CANCEL', 403, reason='需先接管')
        target = next(x['id'] for x in targets(c, 'supervisor') if x['name'] == '隔离模拟 supervisor')
        d, _ = run(c, d, 'HANDOVER', target_id=target, reason='主管接管')
        d, _ = run(c, d, 'CANCEL', reason='现场未办')
        reopened = create_count(c, a['id'])
        assert reopened['count_no'] != d['count_no']


def test_count03_hundred_rows_only_two_changed(monkeypatch):
    from test_semi_batch3 import template, content, opening_row, upload, confirm

    with make_client(monkeypatch) as c:
        login_as(c, 'admin')
        data = content(
            template(c),
            [opening_row(line=f'{i:04}', lot=f'COUNT03-{i:03}', quantity='10') for i in range(1, 102)],
        )
        p = upload(c, 'preview', data)
        assert p['error_count'] == 0, p
        confirm(c, data, p)
        rows = sorted(inventory(c)['batches'], key=lambda x: x['lot'])
        ids = [x['id'] for x in rows[:100]]
        d = create_count(c, *ids)
        vals = ['11'] * 100
        d, _ = run(c, d, 'SAVE', lines=lines(d, vals))
        for idx in [0, 99]:
            issue = submit(c, 'ISSUE', batch_id=ids[idx], quantity='1', business_date=d['business_date'])
            submit(c, 'CORRECTION', original_id=issue['id'], business_date=d['business_date'])
        submit(c, 'ISSUE', batch_id=rows[-1]['id'], quantity='1', business_date=d['business_date'])
        assert set(inventory(c)['counts'][0]['changed_batch_ids']) == {ids[0], ids[-1]}
        d, _ = run(c, d, 'REFRESH')
        assert d['lines'][0]['actual'] == d['lines'][-1]['actual'] == ''
        assert all(l['actual'] == '11' and l['reason'] == '复核差异' for l in d['lines'][1:-1])
        print('100 batches: 2 cleared, 98 kept, outside batch ignored')


def test_count03_month_lock_race_archive_and_cross_month(monkeypatch):
    from test_semi_batch4 import URL as CLOSING

    with make_client(monkeypatch) as c:
        login_as(c, 'admin')
        a = submit(c, 'RECEIPT', lot='COUNT03-LOCK-A', quantity='20', business_date='2026-11-10')
        b = submit(c, 'RECEIPT', lot='COUNT03-LOCK-B', quantity='10', business_date='2026-11-10')

        def lock(month, ver, status=200):
            r = c.post(
                CLOSING + '/lock',
                json={
                    **FACTORY,
                    'month': month,
                    'request_id': str(uuid4()),
                    'expected_version': ver,
                    'confirmed': True,
                    'confirmed_early': True,
                    'note': '虚构锁月',
                },
            )
            assert r.status_code == status, r.text
            return r.json()

        v = read(c, 'records', month='2026-11')['verification_version']
        old = lock('2026-11', v)
        archive = old['archive_version']
        read(c, 'monthly', month='2026-11', archive_version=archive)

        def download(month, archive=None):
            rr = read(c, 'monthly', month=month, **({'archive_version': archive} if archive else {}))
            params = {
                **FACTORY,
                'month': month,
                'version': rr['version'],
                **({'archive_version': archive} if archive else {}),
            }
            r = c.get(CLOSING + '/monthly/export', params=params)
            assert r.status_code == 200, r.text
            return r.content

        before = download('2026-11', archive)
        current = read(c, 'records', month='2026-12')
        stale = current['verification_version']
        d = create_count(c, a['id'])
        e = create_count(c, b['id'])
        assert read(c, 'records', month='2026-12')['metrics']['drafts'] == 2
        lock('2026-12', stale, 409)
        run(c, d, 'SAVE', 409, lines=lines(d, ['19']), business_date='2026-11-30')
        d, _ = run(c, d, 'POST', lines=lines(d, ['19']))
        assert read(c, 'records', month='2026-12')['metrics']['drafts'] == 1
        e, _ = run(c, e, 'CANCEL', reason='放弃虚构盘点')
        latest = read(c, 'records', month='2026-12')
        assert latest['metrics']['drafts'] == 0
        lock('2026-12', stale, 409)
        new = lock('2026-12', latest['verification_version'])
        after = download('2026-11', archive)
        assert before == after
        newbytes = download('2026-12', new['archive_version'])
        print('old archive unchanged', archive, len(before), 'new', new['archive_version'], len(newbytes))
        path = os.environ.get('COUNT03_EVIDENCE')
        if path:
            p = Path(path)
            (p / 'count03-old-signed-before.xlsx').write_bytes(before)
            (p / 'count03-old-signed-after.xlsx').write_bytes(after)
            (p / 'count03-new-signed.xlsx').write_bytes(newbytes)


def seed_legacy_cross_month_save(d, day, actual):
    """Only in a fresh test DB: replay the old version's historical SAVE shape.
    The live action is first verified to reject ordinary cross-month edits.
    """
    from copy import deepcopy
    from app import db
    from app.services import semi_inventory_setup as service, warehouse_operations as ops
    from app.services.identity_policy import fresh_actor

    with db.SessionLocal() as session:
        actor = fresh_actor(session, d['owner_id'])
        writer = service.InventoryWriter(session, actor)
        stock, entries = ops.projection(session, 'semi')
        doc = deepcopy(service.counts(entries)[d['count_no']])
        doc.update(business_date=day, revision=doc['revision'] + 1)
        for l in doc['lines']:
            l.update(actual=actual, reason='')
        return service.record_count(
            session, writer, stock, entries, doc, 'SAVE', day, '虚构旧版跨期遗留', uuid4(), 'legacy-fixture'
        )


def test_count03_cross_month_observation_not_policy(monkeypatch):
    import importlib
    from datetime import datetime
    from zoneinfo import ZoneInfo

    with make_client(monkeypatch) as c:
        login_as(c, 'admin')
        a = submit(c, 'RECEIPT', lot='COUNT03-DATE', quantity='5', business_date='2026-11-10')
        service = importlib.import_module('app.services.semi_inventory_setup')
        with monkeypatch.context() as mp:
            mp.setattr(
                service, 'business_now', lambda: datetime(2026, 11, 28, 8, tzinfo=ZoneInfo('Asia/Shanghai'))
            )
            d = create_count(c, a['id'])
        assert d['business_date'] == '2026-11-28'
        before = [read(c, 'records', month=m) for m in ('2026-11', '2026-12')]
        run(c, d, 'SAVE', 409, lines=lines(d, ['5']), business_date='2026-12-02')
        d = seed_legacy_cross_month_save(d, '2026-12-02', '5')
        after = [read(c, 'records', month=m) for m in ('2026-11', '2026-12')]
        # This records the inherited historical projection behavior; no new cross-period policy is imposed.
        assert [r['metrics']['drafts'] for r in before] == [1, 0]
        assert [r['metrics']['drafts'] for r in after] == [1, 1]
        d, _ = run(c, d, 'POST', lines=lines(d, ['5']))
        posted = [read(c, 'records', month=m) for m in ('2026-11', '2026-12')]
        assert [r['metrics']['drafts'] for r in posted] == [1, 0]
        print(
            'cross-month drafts before/after/post',
            [[r['metrics']['drafts'] for r in arr] for arr in (before, after, posted)],
        )
        if os.environ.get('COUNT03_EVIDENCE'):
            (Path(os.environ['COUNT03_EVIDENCE']) / 'cross-month-observation.json').write_text(
                json.dumps(dict(before=before, after=after, posted=posted), ensure_ascii=False, indent=2)
            )


def test_feedback_review_followup_not_lock_or_occupancy_and_pending_change(monkeypatch):
    from test_semi_batch4 import URL as CLOSING

    monkeypatch.setitem(ROLES, 'keeper2', ('huakang-c', ['read', 'operate'], False))
    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        a = submit(c, 'RECEIPT', lot='FB-STALE-A', quantity='100')
        b = submit(c, 'RECEIPT', lot='FB-STALE-B', quantity='40')
        d = create_count(c, a['id'], b['id'])
        d, _ = run(c, d, 'SUBMIT', lines=lines(d, ['100', '41']))
        login_as(c, 'supervisor')
        issue = submit(c, 'ISSUE', batch_id=a['id'], quantity='10', business_date=d['business_date'])
        submit(c, 'CORRECTION', original_id=issue['id'], business_date=d['business_date'])
        d = inventory(c)['counts'][0]
        assert d['changed_batch_ids'] == [a['id']]
        run(c, d, 'POST', 409)
        assert snapshot(c)[0][a['id']]['quantity'] == '100'
        create_count(c, a['id'], status=409)
        d, _ = run(c, d, 'RETURN', reason='账面变动须退回')
        # Cross-factory, reader targets must not be eligible, and cannot be assigned by API.
        options = [x for q in ('keeper', 'keeper2', 'supervisor', 'other', 'readonly') for x in targets(c, q)]
        assert {x['username'] for x in options} >= {'keeper', 'keeper2', 'supervisor'}
        assert not {'other', 'readonly'} & {x['username'] for x in options}
        run(c, d, 'HANDOVER', 403, target_id='r3-user-other', reason='越权负例')
        run(c, d, 'HANDOVER', 403, target_id='r3-user-readonly', reason='只读负例')
        login_as(c, 'keeper')
        # unsaved value on unchanged B must survive the refresh request
        d, _ = run(
            c,
            d,
            'REFRESH',
            lines=[
                dict(batch_id=a['id'], actual='100', reason='旧实数'),
                dict(batch_id=b['id'], actual='42', reason='未存B原因'),
            ],
        )
        assert [l['actual'] for l in d['lines']] == ['', '42'] and d['lines'][1]['reason'] == '未存B原因'
        d, _ = run(c, d, 'SUBMIT', lines=lines(d, ['98', '42']))
        login_as(c, 'supervisor')
        d, _ = run(c, d, 'POST', review_pending=True)
        month = d['business_date'][:7]
        m = read(c, 'records', month=month)
        assert m['metrics']['drafts'] == 0 and m['pending_reviews'][0]['count_no'] == d['count_no']
        again = create_count(c, a['id'])
        run(c, again, 'CANCEL', reason='同批允许再盘，独立新草稿取消')
        m = read(c, 'records', month=month)
        lock = c.post(
            CLOSING + '/lock',
            json={
                **FACTORY,
                'month': month,
                'request_id': str(uuid4()),
                'expected_version': m['verification_version'],
                'confirmed': True,
                'confirmed_early': True,
                'note': '待复核仅提示',
            },
        )
        assert lock.status_code == 200, lock.text
        final_stock = snapshot(c)[0]
        run(c, d, 'REVIEW', 422, reason='夹带实盘', lines=lines(d, ['99', '99']))
        login_as(c, 'keeper')
        run(c, d, 'REVIEW', 403, reason='越权补复核')
        login_as(c, 'supervisor')
        d, _ = run(c, d, 'REVIEW', reason='锁后只追加复核结论')
        after = read(c, 'records', month=month)
        assert (
            after['metrics']['drafts'] == 0
            and after['pending_reviews'] == []
            and snapshot(c)[0] == final_stock
        )
        print(
            'feedback: pending stale rejected; unchanged unsaved B42 kept; posted review does not occupy or block lock; locked metadata review only'
        )
