from semi_test_client import make_client
from semi_test_client import login_as, create_app
from test_semi_rework_and_closures import submit, snapshot
from test_warehouse_operations import payload
from test_semi_f3_processing import actual_setup
from test_semi_r4_fees import partner, arrive, point, command, view
from test_semi_f3_approvals import req, action, read, URL
from test_semi_f3_month import save, lock, download
from test_semi_batch4 import read as inventory_read
from fastapi.testclient import TestClient
from threading import Barrier
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

BASE = '/api/warehouse-operations/semi'
F = {'factory_id': 'huakang-c'}
LATE = BASE + '/late-review'


def late_read(c, id):
    r = c.get(LATE + '/' + id, params=F)
    assert r.status_code == 200, r.text
    return r.json()


def make_late(c, no, mode='none'):
    login_as(c, 'supervisor')
    p = partner(c)
    t, b = actual_setup(c, p, no, raw_quantity='1000')
    s = submit(
        c,
        'PROCESS_SEND',
        business_date='2026-08-04',
        task_id=t['id'],
        batch_id=b['id'],
        quantity='1000',
        counterparty=p['name'],
    )
    a = arrive(c, t, '980', no + '-ARR')
    first = point(c, t, s, a, '980', '1000', no + '-POINT')
    close = submit(
        c,
        'TASK_CLOSE',
        original_id=t['id'],
        confirmed=True,
        reason='少回20结案',
        quantity='',
        processing_close_scope='OUTPUT_ONLY',
        business_date='2026-08-07',
    )
    if mode == 'deduction':
        command(c, 'DEDUCTION', task_id=t['id'], source_no=no + '-赔200', amount='200', day='2026-08-08')
    if mode == 'confirmed':
        command(c, 'PRICE', day='2026-08-08', target_id=first['id'], amount='2')
        # statement route, not legacy row confirmation
        from test_semi_receipt04_repair01 import bill, confirm_bill

        confirm_bill(
            c,
            bill(c, '2026-08-08', p, [dict(id=first['id'], supplier_amount='1960')], no + '-BILL'),
            '2026-08-08',
        )
    if mode == 'disputed':
        command(c, 'PRICE', day='2026-08-08', target_id=first['id'], amount='2')
        command(c, 'DISPUTE', day='2026-08-08', target_id=first['id'])
    login_as(c, 'keeper')
    r = submit(
        c,
        'PROCESS_LATE_RETURN',
        original_id=t['id'],
        quantity='10',
        source_no=no + '-实际补回',
        source_line='01',
        reason='实补10',
        business_date='2026-08-09',
    )
    return t, r, close


def review_body(c, r, outcome='REVIEWED'):
    return dict(
        **F,
        original_id=r['id'],
        request_id=str(uuid4()),
        expected_revision=late_read(c, r['id'])['revision'],
        business_date='2026-12-08',
        confirmed=True,
        outcome=outcome,
        evidence='虚构原核对纸单-01',
        reason='核实原账，保留原赔偿和应付',
    )


def check_month(c, id, month='2026-08'):
    return [r for r in inventory_read(c, 'records', month=month)['checks'] if r['id'] == 'LATE:' + id]


def test_ordinary_late_and_dispute_not_duplicate_approval(monkeypatch):
    with make_client(monkeypatch) as c:
        t, r, close = make_late(c, 'R01-ORDINARY')
        assert late_read(c, r['id'])['status'] == 'NOT_REQUIRED'
        login_as(c, 'supervisor')
        assert not check_month(c, r['id'])
        assert c.post(LATE, json=review_body(c, r)).status_code == 409
        st, ds, _ = snapshot(c)
        assert (
            st[r['id']]['quantity'] == '10'
            and ds[t['id']]['received_quantity'] == '990'
            and ds[t['id']]['settled_output_difference'] == '10'
        )
        save(
            '普通补回-无需复核.json',
            dict(receipt=late_read(c, r['id']), task=ds[t['id']], old_close=ds[close['id']]),
        )
        submit(c, 'CORRECTION', original_id=r['id'], business_date='2026-08-10')
        assert snapshot(c)[1][t['id']]['received_quantity'] == '980'
        # Browser and workbook must show physical movement and actual bin both directions.
        from io import BytesIO
        from openpyxl import load_workbook

        page = c.get(BASE + '/documents', params={**F, 'view': 'movements'}).json()
        export = c.get(BASE + '/documents/export', params={**F, 'version': page['revision']})
        assert export.status_code == 200
        rows = list(load_workbook(BytesIO(export.content), data_only=True).active.values)
        relevant = [x for x in rows[1:] if x[20] == r['id'] or x[18] == r['id']]
        assert sorted(x[10] for x in relevant) == [-10, 10] and all(x[11] or x[12] for x in relevant), (
            relevant
        )
        save('普通补回与反向-实际收发原表.xlsx', export.content)


def test_dispute_remains_separate(monkeypatch):
    with make_client(monkeypatch) as c:
        _, r2, _ = make_late(c, 'R01-DISPUTED', 'disputed')
        login_as(c, 'supervisor')
        assert (
            late_read(c, r2['id'])['status'] == 'NOT_REQUIRED'
            and late_read(c, r2['id'])['basis']['disputed']
            and late_read(c, r2['id'])['basis']['unconfirmed']
        )
        assert not check_month(c, r2['id'])
        save(
            '争议与未确认独立跟进.json',
            dict(
                receipt=late_read(c, r2['id']), checks=inventory_read(c, 'records', month='2026-08')['checks']
            ),
        )


def test_compensation_late_review_preserves_signed_and_concurrency(monkeypatch):
    with make_client(monkeypatch) as c, TestClient(create_app()) as other:
        t, r, close = make_late(c, 'R01-COMP', 'deduction')
        before = late_read(c, r['id'])
        assert before['status'] == 'PENDING' and before['basis']['deduction']
        assert c.post(LATE, json=review_body(c, r)).status_code == 403
        original_body = review_body(c, r)
        login_as(c, 'readonly')
        assert c.post(LATE, json=original_body).status_code == 403
        login_as(c, 'other')
        assert (
            c.get(LATE + '/' + r['id'], params=F).status_code == 403
            and c.post(LATE, json=original_body).status_code == 403
        )
        login_as(c, 'supervisor')
        assert len(check_month(c, r['id'])) == 1
        st, docs, _ = snapshot(c)
        assert (
            st[r['id']]['quantity'] == '10'
            and docs[t['id']]['received_quantity'] == '990'
            and docs[t['id']]['settled_output_difference'] == '10'
            and docs[t['id']]['pending_output_quantity'] == '0'
        )
        fees = view(c)
        month = inventory_read(c, 'records', month='2026-08')
        signed = lock(c, '2026-08', month['verification_version'])
        original = download(c, '2026-08', signed['archive_version'])
        login_as(other, 'supervisor')
        body = review_body(c, r)
        second = {**body, 'request_id': str(uuid4())}
        gate = Barrier(2)

        def invoke(pair):
            cli, req = pair
            gate.wait(timeout=10)
            return cli.post(LATE, json=req)

        pairs = [(c, body), (other, second)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            res = list(pool.map(invoke, pairs))
        assert sorted(x.status_code for x in res) == [200, 409], [x.text for x in res]
        win = 0 if res[0].status_code == 200 else 1
        assert pairs[win][0].post(LATE, json=pairs[win][1]).json() == res[win].json()
        after = late_read(c, r['id'])
        assert after['status'] == 'REVIEWED' and not check_month(c, r['id'])
        assert snapshot(c)[0] == st and view(c)['rows'] == fees['rows']
        original2 = download(c, '2026-08', signed['archive_version'])
        assert original2 == original
        save('主管复核-原签不变.xlsx', original)
        save('主管复核-旧签复下.xlsx', original2)
        save(
            '已赔补回-原单及复核.json',
            dict(
                before=before,
                after=after,
                task=docs[t['id']],
                closure=docs[close['id']],
                statuses=[x.status_code for x in res],
                fees=fees,
            ),
        )
        # No payload smuggling, no second completion.
        assert c.post(LATE, json={**review_body(c, r), 'quantity': '9'}).status_code == 422
        assert c.post(LATE, json=review_body(c, r)).status_code == 409


def test_finance_handoff_cannot_be_erased(monkeypatch):
    with make_client(monkeypatch) as c:
        t, r, _ = make_late(c, 'R01-FINANCE', 'confirmed')
        login_as(c, 'supervisor')
        assert late_read(c, r['id'])['basis']['confirmed']
        before = snapshot(c)[0]
        fees = view(c)['rows']
        body = review_body(c, r, 'FINANCE_PENDING')
        res = c.post(LATE, json=body)
        assert res.status_code == 200, res.text
        assert c.post(LATE, json=body).json() == res.json()
        assert late_read(c, r['id'])['status'] == 'FINANCE_PENDING'
        assert len(check_month(c, r['id'])) == 1
        assert c.post(LATE, json=review_body(c, r)).status_code == 409
        submit(c, 'CORRECTION', 409, original_id=r['id'], business_date='2026-12-08')
        assert snapshot(c)[0] == before and view(c)['rows'] == fees
        save(
            '待财务不能仓库结项.json',
            dict(receipt=late_read(c, r['id']), checks=check_month(c, r['id']), fees=fees),
        )


def test_defect_application_reject_stale_then_approve_once(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        b = submit(
            c, 'DEFECT_RETURN', quantity='10', item_code='R01-BAD', source_no='R01-原不良', lot='R01-01'
        )

        def form(q):
            return payload(
                c,
                'DEFECT_SCRAP',
                'semi',
                batch_id=b['id'],
                quantity=q,
                reason='原不良实物核损依据',
                business_date='2026-12-08',
            )

        before = snapshot(c)
        assert c.post(BASE + '/documents', json=form('3')).status_code == 403
        req(c, 'REWORK_DISPOSAL', form('11'), 409)
        r = req(c, 'REWORK_DISPOSAL', form('3'))
        assert snapshot(c) == before
        action(c, 'decision', r['id'], 403, approve=True, reason='仓管无权')
        login_as(c, 'supervisor')
        action(c, 'decision', r['id'], approve=False, reason='先核查')
        assert snapshot(c) == before
        login_as(c, 'keeper')
        r = req(c, 'REWORK_DISPOSAL', form('3'))
        submit(
            c,
            'REWORK_SEND',
            batch_id=b['id'],
            quantity='1',
            counterparty='虚构承修',
            business_date='2026-12-08',
        )
        login_as(c, 'supervisor')
        action(c, 'decision', r['id'], 409, approve=True, reason='已动用必须重核')
        action(c, 'decision', r['id'], approve=False, reason='原批已动用，重核')
        login_as(c, 'keeper')
        r = req(c, 'REWORK_DISPOSAL', form('3'))
        login_as(c, 'supervisor')
        cmd, d = action(c, 'decision', r['id'], approve=True, reason='同意核损3')
        assert c.post(URL + '/decision', json=cmd).json() == d
        action(c, 'decision', r['id'], 409, approve=True, reason='重复')
        stock, docs, _ = snapshot(c)
        assert stock[b['id']]['quantity'] == '6' and docs[d['data']['result_id']]['data']['quantity'] == '3'
        save('不良报废-拒绝-变动-批准.json', dict(requests=read(c), stock=stock, docs=docs))


def test_100_repair_partial_total_free_pending(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p = partner(c)
        t, b = actual_setup(c, p, 'R01-QUALITY', raw_quantity='1000')
        s = submit(
            c,
            'PROCESS_SEND',
            business_date='2026-08-04',
            task_id=t['id'],
            batch_id=b['id'],
            quantity='1000',
            counterparty=p['name'],
        )
        a = arrive(c, t, '1000', 'R01-QUALITY-ARR')
        x = point(c, t, s, a, '1000', '1000', 'R01-QUALITY-POINT')
        login_as(c, 'keeper')
        sent = submit(
            c,
            'REWORK_SEND',
            batch_id=x['id'],
            quantity='100',
            counterparty=p['name'],
            source_no='R01-送修100',
            business_date='2026-08-07',
        )
        good = submit(
            c,
            'REWORK_RETURN',
            original_id=sent['id'],
            quantity='80',
            source_no='R01-良回80',
            business_date='2026-08-08',
        )
        bad = submit(
            c,
            'REWORK_RETURN',
            original_id=sent['id'],
            quantity='10',
            batch_bucket='DEFECT_PENDING',
            source_no='R01-仍不良10',
            business_date='2026-08-09',
        )
        submit(
            c,
            'REWORK_RETURN',
            409,
            original_id=sent['id'],
            quantity='11',
            source_no='R01-超回',
            business_date='2026-08-09',
        )
        stock, docs, _ = snapshot(c)
        assert (
            stock[x['id']]['quantity'] == '900'
            and stock[good['id']]['quantity'] == '80'
            and stock[bad['id']]['quantity'] == '10'
            and stock[bad['id']]['available_quantity'] == '0'
        )
        assert docs[sent['id']]['received_quantity'] == '90'
        login_as(c, 'supervisor')
        r = view(c)
        assert all(next(y for y in r['rows'] if y['id'] == z['id'])['amount'] is None for z in (good, bad))
        command(c, 'PRICE', day='2026-08-10', target_id=good['id'], amount='123')
        command(c, 'FREE_REWORK', target_id=bad['id'], amount='0', free=True, day='2026-08-10')
        # A second real returned repair remains unpriced, not a hidden zero.
        login_as(c, 'keeper')
        separate = submit(
            c,
            'REWORK_SEND',
            batch_id=x['id'],
            quantity='5',
            source_no='R01-另送修5',
            counterparty=p['name'],
            business_date='2026-08-11',
        )
        pending = submit(
            c,
            'REWORK_RETURN',
            original_id=separate['id'],
            quantity='5',
            source_no='R01-待核回5',
            business_date='2026-08-12',
        )
        login_as(c, 'supervisor')
        r = view(c)
        rows = {y['id']: y for y in r['rows']}
        assert rows[good['id']]['amount'] == '123.00' and rows[good['id']]['fee_total_basis']
        assert (
            rows[bad['id']]['amount'] == '0.00'
            and rows[bad['id']]['free']
            and rows[pending['id']]['amount'] is None
        )
        save('送修100-良80-不良10-在外10-三种费用.json', dict(stock=stock, documents=docs, fees=r))
        from test_semi_receipt04_repair01 import export

        export(c, BASE + '/fees/export', {**F, 'version': r['revision']}, '送修三种费用原表.xlsx')


def test_two_raw_batches_allocation_then_supplement_and_downstream_guard(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p = partner(c)
        t, a = actual_setup(c, p, 'R01-ALLOC', raw_quantity='600')
        b = submit(
            c,
            'RECEIPT',
            business_date='2026-08-02',
            release_id=t['data']['release_id'],
            item_code='F3-RAW',
            item_name='同批原料',
            unit='片',
            quantity='450',
            source_no='R01-RAW-B',
        )
        x = submit(
            c,
            'PROCESS_SEND',
            business_date='2026-08-04',
            task_id=t['id'],
            batch_id=a['id'],
            quantity='600',
            counterparty=p['name'],
        )
        y = submit(
            c,
            'PROCESS_SEND',
            business_date='2026-08-04',
            task_id=t['id'],
            batch_id=b['id'],
            quantity='400',
            counterparty=p['name'],
        )
        ar = arrive(c, t, '700', 'R01-ALLOC-ARR')
        pt = submit(
            c,
            'PROCESS_RETURN',
            business_date='2026-08-06',
            task_id=t['id'],
            arrival_id=ar['id'],
            original_id=x['id'],
            quantity='700',
            consumed_quantity='',
            source_no='R01-ALLOC-POINT',
            counterparty=p['name'],
            processing_allocations=[
                dict(send_id=x['id'], consumed_quantity='420', output_quantity='420'),
                dict(send_id=y['id'], consumed_quantity='280', output_quantity='280'),
            ],
        )
        login_as(c, 'keeper')

        def realloc(q1, q2):
            return payload(
                c,
                'PROCESS_REALLOCATE',
                'semi',
                original_id=pt['id'],
                business_date='2026-12-08',
                reason='核实原发两批',
                processing_allocations=[
                    dict(send_id=x['id'], consumed_quantity=q1, output_quantity='420'),
                    dict(send_id=y['id'], consumed_quantity=q2, output_quantity='280'),
                ],
            )

        st, docs, _ = snapshot(c)
        assert st[a['id']]['quantity'] == '0' and st[b['id']]['quantity'] == '50'
        assert [docs[x['id']]['input_pending_quantity'], docs[y['id']]['input_pending_quantity']] == [
            '180',
            '120',
        ]
        req(c, 'REALLOCATE', realloc('601', '99'), 409)
        r = req(c, 'REALLOCATE', realloc('600', '100'))
        login_as(c, 'supervisor')
        _, d = action(c, 'decision', r['id'], approve=True, reason='核实总耗700')
        s2, d2, _ = snapshot(c)
        assert s2 == st and [
            d2[x['id']]['input_pending_quantity'],
            d2[y['id']]['input_pending_quantity'],
        ] == ['0', '300']
        assert d2[t['id']]['received_quantity'] == '700'
        # Correct original output already issued must prohibit another allocation change.
        login_as(c, 'keeper')
        submit(c, 'ISSUE', batch_id=pt['id'], quantity='1', business_date='2026-12-08')
        req(c, 'REALLOCATE', realloc('590', '110'), 409)
        r = req(
            c,
            'SUPPLEMENT',
            payload(
                c,
                'PROCESS_SEND',
                'semi',
                task_id=t['id'],
                batch_id=b['id'],
                quantity='50',
                counterparty=p['name'],
                reason='虚构破损补50片',
                business_date='2026-12-08',
            ),
        )
        assert snapshot(c)[0][b['id']]['quantity'] == '50'
        login_as(c, 'supervisor')
        action(c, 'decision', r['id'], approve=True, reason='只批额外50片')
        assert snapshot(c)[0][b['id']]['quantity'] == '50'
        login_as(c, 'keeper')
        body, ex = action(c, 'execute', r['id'])
        assert c.post(URL + '/execute', json=body).json() == ex
        s3, d3, _ = snapshot(c)
        assert s3[b['id']]['quantity'] == '0' and d3[t['id']]['data']['quantity'] == '1000'
        assert sum(int(z['data']['quantity']) for z in d3.values() if z['kind'] == 'PROCESS_SEND') == 1050
        save(
            '两批原料余额-分摊-50实发.json',
            dict(
                before=docs,
                after=d2,
                stock_before=st,
                stock_after=s2,
                final_stock=s3,
                final_docs=d3,
                review=d,
                execution=ex,
            ),
        )
