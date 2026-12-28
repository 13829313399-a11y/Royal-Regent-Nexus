"""F3 independent accounting-period and fail-closed financial tests, isolated new DB."""

from datetime import datetime
from zoneinfo import ZoneInfo
from uuid import uuid4
from decimal import Decimal
from io import BytesIO
from openpyxl import load_workbook
from semi_test_client import login_as
from test_semi_batch4 import read, URL, FACTORY
from test_semi_batch3 import create_count_on, lines
from test_semi_count03 import run
from test_semi_rework_and_closures import submit, snapshot
from semi_test_client import make_client
from app.services import semi_inventory_setup as inv
from test_semi_f3_month import lock, download, save


def rule(c, month, rday, iday, status=200, **fields):
    data = {
        **FACTORY,
        'month': month,
        'effective_month': month,
        'request_id': str(uuid4()),
        'expected_revision': read(c, 'records', month=month)['policy_revision'],
        'receipt_day': rday,
        'issue_day': iday,
        'reason': '虚构仓库主管截账设定',
        **fields,
    }
    res = c.post(URL + '/cutoffs', json=data)
    assert res.status_code == status, res.text
    return data, res.json()


def current(c, month):
    r = read(c, 'monthly', month=month)
    assert r['anomaly_count'] == 0, r
    return r


def assert_total(r, opening, ins, outs, adj, last):
    totals = r['totals'][0]
    assert [Decimal(totals[k]) for k in ('opening', 'inbound', 'outbound', 'adjustment', 'closing')] == list(
        map(Decimal, [opening, ins, outs, adj, last])
    ), r


def test_f3_cutoff_separate_real_dates_signed_opening_and_lock(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        with monkeypatch.context() as mp:
            mp.setattr(
                inv, 'business_now', lambda: datetime(2026, 11, 1, 8, tzinfo=ZoneInfo('Asia/Shanghai'))
            )
            rule(c, '2026-11', 28, 27, 403)
            login_as(c, 'supervisor')
            cmd, rr = rule(c, '2026-11', 28, 27)
            assert c.post(URL + '/cutoffs', json=cmd).json() == rr
            rule(c, '2026-11', 26, 26, 409)
        a = submit(
            c,
            'RECEIPT',
            source_no='F3-IN20',
            source_line='0001',
            lot='F3-CUT-1',
            business_date='2026-11-20',
            quantity='100',
            semi_source_table_month='2026-10',
        )
        issue27 = submit(
            c,
            'ISSUE',
            source_no='F3-OUT27',
            batch_id=a['id'],
            quantity='10',
            business_date='2026-11-27',
            semi_source_table_month='2026-11',
        )
        issue28 = submit(
            c, 'ISSUE', source_no='F3-OUT28', batch_id=a['id'], quantity='5', business_date='2026-11-28'
        )
        day28 = submit(
            c, 'RECEIPT', source_no='F3-IN28', lot='F3-CUT-2', business_date='2026-11-28', quantity='20'
        )
        day29 = submit(
            c, 'RECEIPT', source_no='F3-IN29', lot='F3-CUT-3', business_date='2026-11-29', quantity='30'
        )
        assert [x['data']['semi_accounting_period'] for x in (a, issue27, issue28, day28, day29)] == [
            '2026-11',
            '2026-11',
            '2026-12',
            '2026-11',
            '2026-12',
        ]
        assert [x['business_date'] for x in (issue28, day29)] == ['2026-11-28', '2026-11-29']
        nov = current(c, '2026-11')
        dec = current(c, '2026-12')
        assert_total(nov, 0, 120, 10, 0, 110)
        assert_total(dec, 110, 30, 5, 0, 135)
        assert len(nov['deferred_movements']) == 2
        save('截账-原月实时.json', nov)
        save('截账-下月实时.json', dec)
        assert (
            next(r for r in nov['rows'][0]['source_details'] if r['voucher'].startswith('F3-IN20'))[
                'source_table_month'
            ]
            == '2026-10'
        )
        assert sum(Decimal(r['quantity']) for r in snapshot(c)[0].values()) == 135
        n = read(c, 'records', month='2026-11')
        sign = lock(c, '2026-11', n['verification_version'])
        prior = download(c, '2026-11', sign['archive_version'])
        save('截账-原月签版.xlsx', prior)
        submit(c, 'RECEIPT', 409, source_no='LOCKED28', business_date='2026-11-28')
        late = submit(
            c, 'RECEIPT', source_no='LEGAL30', lot='F3-CUT-4', business_date='2026-11-30', quantity='5'
        )
        assert late['data']['semi_accounting_period'] == '2026-12'
        late_issue = submit(
            c, 'ISSUE', source_no='LEGAL-OUT29', batch_id=a['id'], quantity='2', business_date='2026-11-29'
        )
        assert late_issue['data']['semi_accounting_period'] == '2026-12'
        submit(c, 'CORRECTION', 409, original_id=issue27['id'], business_date='2026-12-01')
        assert download(c, '2026-11', sign['archive_version']) == prior
        dec = current(c, '2026-12')
        assert_total(dec, 110, 35, 7, 0, 138)
        # Correct a December-accounted issue without reclassifying any original.
        reverse = submit(c, 'CORRECTION', original_id=late_issue['id'], business_date='2026-12-01')
        assert reverse['data']['semi_accounting_period'] == '2026-12'
        dec = current(c, '2026-12')
        assert_total(dec, 110, 37, 7, 0, 140)
        # Actual count protects subsequent late/backdated corrections even though period is open.
        count = create_count_on(c, '2026-12-02', a['id'])
        count, _ = run(c, count, 'POST', lines=lines(count, ['84']))
        assert snapshot(c)[0][a['id']]['quantity'] == '84'
        submit(c, 'ISSUE', 409, batch_id=a['id'], quantity='1', business_date='2026-11-30')
        rule(c, '2026-12', 0, 0, 409)
        _, future = rule(c, '2027-01', 0, 0)
        assert future['effective_month'] == '2027-01'
        assert download(c, '2026-11', sign['archive_version']) == prior
        dec = current(c, '2026-12')
        export = download(c, '2026-12')
        save('截账-下月原表.xlsx', export)
        save('截账-原签复下.xlsx', download(c, '2026-11', sign['archive_version']))
        wb = load_workbook(BytesIO(export))
        assert '归期原始明细' in wb.sheetnames
        rows = list(wb['归期原始明细'].values)
        assert any(
            r[7] == '2026-11-29' and r[11] == '2026-12' and r[5].startswith('F3-IN29') for r in rows[1:]
        )
        assert any(r[7] == '2026-11-20' and r[10] == '2026-10' and r[11] == '2026-11' for r in rows[1:])
        report = c.get(
            '/api/warehouse-operations/semi/documents',
            params={**FACTORY, 'view': 'movements', 'search': 'F3-IN29'},
        ).json()
        exp = c.get(
            '/api/warehouse-operations/semi/documents/export',
            params={**FACTORY, 'search': 'F3-IN29', 'version': report['revision']},
        )
        assert exp.status_code == 200, exp.text
        rows = list(load_workbook(BytesIO(exp.content)).active.values)
        assert rows[1][0] == '2026-11-29' and rows[1][-2] == '2026-12'
        save('截账-原收发记录.xlsx', exp.content)
        save('截账-最终实物.json', snapshot(c)[0])
        save('截账-最终下月.json', dec)


def test_f3_finance_unknown_settled_and_reopen(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        submit(c, 'RECEIPT', quantity='10', business_date='2026-11-10', source_no='F3-FIN')
        n = read(c, 'records', month='2026-11')
        event = lock(c, '2026-11', n['verification_version'])
        signed = download(c, '2026-11', event['archive_version'])

        def body(**kw):
            return {
                **FACTORY,
                'month': '2026-11',
                'request_id': str(uuid4()),
                'expected_lock_version': event['lock_version'],
                'reason': '虚构待财务核对',
                **kw,
            }

        for b in [
            body(),
            body(financial_status='UNSETTLED'),
            body(financial_status='SETTLED', financial_reference='虚构已结', disposition='REOPEN'),
            body(
                financial_status='SETTLED',
                financial_reference='虚构已结',
                disposition='CURRENT_PERIOD_DIFFERENCE',
            ),
        ]:
            assert c.post(URL + '/unlock', json=b).status_code == 409
        assert (
            c.post(
                URL + '/unlock',
                json=body(financial_status='SETTLED', disposition=['REOPEN', 'CURRENT_PERIOD_DIFFERENCE']),
            ).status_code
            == 422
        )
        valid = body(
            financial_status='UNSETTLED',
            financial_reference='虚构可靠未结未付凭证-001',
            confirmed_unsettled=True,
        )
        login_as(c, 'keeper')
        assert c.post(URL + '/unlock', json=valid).status_code == 403
        login_as(c, 'other')
        assert c.post(URL + '/unlock', json=valid).status_code == 403
        login_as(c, 'supervisor')
        res = c.post(URL + '/unlock', json=valid)
        assert res.status_code == 200, res.text
        assert c.post(URL + '/unlock', json=valid).json() == res.json()
        assert (
            res.json()['original_lock_version'] == event['lock_version']
            and res.json()['financial_status'] == 'UNSETTLED'
        )
        assert download(c, '2026-11', event['archive_version']) == signed
        submit(c, 'RECEIPT', lot='F3-FIN-2', quantity='2', business_date='2026-11-11', source_no='F3-FIN-2')
        again = lock(c, '2026-11', read(c, 'records', month='2026-11')['verification_version'])
        assert c.post(URL + '/unlock', json={**valid, 'request_id': str(uuid4())}).status_code == 409
        # Later signed opening protects earlier period, no misleading partial unlock.
        lock(c, '2026-12', read(c, 'records', month='2026-12')['verification_version'])
        assert (
            c.post(
                URL + '/unlock',
                json={**valid, 'request_id': str(uuid4()), 'expected_lock_version': again['lock_version']},
            ).status_code
            == 409
        )
        save('财务边界-锁月历史.json', read(c, 'records', month='2026-11'))


def test_f3_cutoff_different_directions_negative_and_pending_fee(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        with monkeypatch.context() as mp:
            mp.setattr(
                inv, 'business_now', lambda: datetime(2026, 11, 1, 8, tzinfo=ZoneInfo('Asia/Shanghai'))
            )
            rule(c, '2026-11', 27, 29)
        a = submit(
            c,
            'RECEIPT',
            lot='BRIDGE-NEGATIVE',
            quantity='10',
            business_date='2026-11-28',
            source_no='NEGATIVE-PHYSICAL-IN',
        )
        submit(
            c,
            'ISSUE',
            batch_id=a['id'],
            quantity='2',
            business_date='2026-11-29',
            source_no='NEGATIVE-PRIOR-OUT',
        )
        r = read(c, 'monthly', month='2026-11')
        assert r['anomaly_count'] == 1 and r['rows'][0]['closing'] == '-2'
        checks = read(c, 'records', month='2026-11')
        assert not checks['ready_to_lock'] and any(
            x['level'] == 'REQUIRED' and x['destination'] == 'monthly' for x in checks['checks']
        )
        lock(c, '2026-11', checks['verification_version'], 409)
        save('截账-跨类勾稽异常.json', checks)


def test_f3_grouped_receipt_after_cutoff_and_fee_followup(monkeypatch):
    from test_semi_receipt04 import act, line
    from test_semi_r4_fees import partner, order, arrive, point, view

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        # Unpriced external point in August, separate fee follow-up and quantity lock.
        p = partner(c)
        t, f = order(c, p, 'F3-UNPRICED')
        a = arrive(c, t, '25', 'F3-ARR')
        point(c, t, f, a, '25', '40', 'F3-POINT')
        r = read(c, 'records', month='2026-08')
        assert r['ready_to_lock'] and any(
            x['level'] == 'FOLLOWUP' and '待核价' in x['reason'] for x in r['checks']
        )
        event = lock(c, '2026-08', r['verification_version'])
        assert event['quantity_only'] and view(c)['pending_count'] == 1
        assert (
            view(c, month='2026-08')['pending_count'] == 1
            and view(c, month='2026-08')['confirmed_payable'] == '0'
        )
        with monkeypatch.context() as mp:
            mp.setattr(
                inv, 'business_now', lambda: datetime(2026, 11, 1, 8, tzinfo=ZoneInfo('Asia/Shanghai'))
            )
            rule(c, '2026-11', 28, 27)
        event = lock(c, '2026-11', read(c, 'records', month='2026-11')['verification_version'])
        login_as(c, 'keeper')
        act(c, 'delivery', 409, day='2026-11-28', paper='F3-LOCKED-GROUP', sender='虚构交接', rows=[line()])
        # One actual group enters next accounting period without rewriting the signed prior period.
        out, body = act(
            c,
            'delivery',
            day='2026-11-29',
            paper='F3-NEXT-GROUP',
            sender='虚构交接',
            source_table_month='2026-10',
            rows=[line()],
        )
        from test_semi_receipt04 import FLOW

        assert c.post(FLOW + '/delivery', json=body).json() == out
        doc = snapshot(c)[1][out['data']['document_ids'][0]]
        assert (
            doc['data']['semi_accounting_period'] == '2026-12'
            and doc['data']['semi_source_table_month'] == '2026-10'
        )
        assert snapshot(c)[0][doc['id']]['quantity'] == '820'
        save('F3-新期混收原件.json', doc)


def test_f3_duplicate_source_actual_refs_and_resolution(monkeypatch):
    from app import db
    from app.models.warehouse_operations import WarehouseOperation

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        source = submit(
            c,
            'RECEIPT',
            source_no='DUP-F3',
            source_line='001',
            quantity='10',
            lot='DUP-F3',
            business_date='2026-11-10',
        )
        # Legacy pre-protection record replay: same original source twice in this entirely fictional DB.
        with db.SessionLocal() as s:
            original = s.get(WarehouseOperation, source['id'])
            fake = 'SF-' + uuid4().hex[:20]
            new = WarehouseOperation(
                id=fake,
                warehouse='semi',
                factory_id=original.factory_id,
                sequence=original.sequence + 1,
                request_id=str(uuid4()),
                request_hash='legacy-test-duplicate',
                kind=original.kind,
                business_date=original.business_date,
                payload_json=original.payload_json,
                actor_id=original.actor_id,
                actor_name=original.actor_name,
                occurred_at=original.occurred_at,
            )
            s.add(new)
            s.commit()
        r = read(c, 'records', month='2026-11')
        found = next(x for x in r['checks'] if x['id'].startswith('SOURCE:'))
        assert {z['id'] for z in found['refs']} == {source['id'], fake} and found['level'] == 'REQUIRED'
        lock(c, '2026-11', r['verification_version'], 409)
        save('重复来源-两份原件.json', r)
        submit(c, 'CORRECTION', original_id=fake, business_date='2026-11-11')
        r = read(c, 'records', month='2026-11')
        assert not any(x['id'].startswith('SOURCE:') for x in r['checks']) and r['ready_to_lock']
        assert snapshot(c)[0][source['id']]['quantity'] == '10' and snapshot(c)[0][fake]['quantity'] == '0'
        save('重复来源-核正后.json', r)
