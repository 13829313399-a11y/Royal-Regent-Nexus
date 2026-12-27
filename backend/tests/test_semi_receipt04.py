from uuid import uuid4
from pathlib import Path
import json
import os
from semi_test_client import login_as
from semi_test_client import make_client
from test_semi_rework_and_closures import submit, snapshot
from test_semi_r4_fees import partner, command, view, arrive, point
from test_warehouse_operations import workspace

F = {'factory_id': 'huakang-c'}
BASE = '/api/warehouse-operations/semi'
FLOW = BASE + '/receipt-flow'


def state(c):
    return c.get(FLOW, params=F).json()


def act(c, path, status=200, day='2026-08-09', **body):
    req = {
        **F,
        'request_id': str(uuid4()),
        'expected_revision': state(c)['revision'],
        'confirmed': True,
        'business_date': day,
        **body,
    }
    r = c.post(FLOW + '/' + path, json=req)
    assert r.status_code == status, (path, r.status_code, r.text)
    return r.json(), req


def save(name, value):
    if os.environ.get('F2_EVIDENCE'):
        Path(os.environ['F2_EVIDENCE'], name).write_text(json.dumps(value, ensure_ascii=False, indent=2))


def release(c, no, quantity='1000', part='头', **kw):
    return submit(
        c,
        'SEMI_RELEASE',
        business_date='2026-08-01',
        source_no=no,
        source_line='1',
        item_code='F2-P',
        item_name='虚构产品',
        process_state='车缝完成',
        unit='只',
        quantity=quantity,
        production_no=no,
        part=part,
        **({'semi_customer': '客户X', 'semi_price_reference': '核准价依据X'} | kw),
    )


def line(**kw):
    return dict(
        line='1',
        item_code='F2-P',
        item_name='虚构产品',
        process_state='车缝完成',
        unit='只',
        part='头',
        customer_ref='客户X',
        price_ref='核准价依据X',
        reported_quantity='800',
        actual_quantity='820',
        location_id='semi-A01',
        origin='PRODUCTION',
        difference_reason='实物复点820',
        **kw,
    )


def progress(c, rel):
    r = c.get(BASE, params={**F, 'include_order_progress': True})
    assert r.status_code == 200, r.text
    return next(x for x in r.json()['order_progress'] if x['release_id'] == rel['id'])


def test_release_progress_and_plan_change(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        r = release(c, 'P10300', '10300')
        receipts = []
        for i, q in enumerate(['8886', '1420']):
            receipts.append(
                submit(
                    c,
                    'RECEIPT',
                    business_date='2026-08-02',
                    item_code='F2-P',
                    item_name='虚构产品',
                    process_state='车缝完成',
                    unit='只',
                    quantity=q,
                    release_id=r['id'],
                    source_no='R10300-' + str(i),
                )
            )
        pr = progress(c, r)
        assert (pr['received'], pr['extra_received'], pr['pending_receipt']) == ('10306', '6', '0')
        save('progress10300.json', pr)
        login_as(c, 'supervisor')
        other = release(c, 'P-OTHER', '600', part='身')
        task = submit(
            c,
            'TASK',
            business_date='2026-08-03',
            source_no='R10300-NEXT',
            source_line='1',
            release_id=r['id'],
            item_code='F2-P',
            item_name='虚构产品',
            process_state='待包装',
            unit='只',
            quantity='10306',
            counterparty='内部后道',
        )
        for i, rec in enumerate(receipts):
            q = rec['data']['quantity']
            send = submit(
                c,
                'PROCESS_SEND',
                business_date='2026-08-04',
                task_id=task['id'],
                batch_id=rec['id'],
                quantity=q,
                source_no='R10300-SEND-' + str(i),
                counterparty='内部后道',
            )
            submit(
                c,
                'PROCESS_RETURN',
                business_date='2026-08-05',
                original_id=send['id'],
                quantity=q,
                consumed_quantity=q,
                source_no='R10300-BACK-' + str(i),
                counterparty='内部后道',
            )
        pr2 = progress(c, r)
        assert pr2['received'] == '10306' and pr2['extra_received'] == '6'
        assert sum(int(x['quantity']) for x in pr2['stock'] if x['process_state'] == '车缝完成') == 0
        assert progress(c, other)['pending_receipt'] == '600'
        save('progress10300-next.json', pr2)
        login_as(c, 'keeper')
        act(c, 'plan', release_id=r['id'], quantity='10400', evidence='放产变更依据V2', reason='正常增量')
        assert progress(c, r)['pending_receipt'] == '94'
        act(
            c,
            'plan',
            release_id=r['id'],
            quantity='10000',
            evidence='放产正式变更V3',
            reason='低于累计，实收不变',
        )
        assert progress(c, r)['extra_received'] == '306'
        assert progress(c, r)['received'] == '10306'


def test_delivery_and_attribution(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        a = release(c, 'R-A')
        b = release(c, 'R-B')
        login_as(c, 'keeper')
        row = line()
        out, req = act(
            c, 'delivery', paper='F2-PAPER', sender='前道甲', source_department='来单甲', rows=[row]
        )
        assert c.post(FLOW + '/delivery', json=req).json() == out
        assert (
            c.post(
                FLOW + '/delivery',
                json={**req, 'request_id': str(uuid4()), 'expected_revision': state(c)['revision']},
            ).status_code
            == 409
        )
        id = out['data']['document_ids'][0]
        r, _ = act(
            c,
            'attribution',
            original_id=id,
            allocations=[{'release_id': a['id'], 'quantity': '820'}],
            reason='纸单与客户部位及计价依据吻合',
            evidence='交接原单',
        )
        assert r['data']['status'] == 'APPROVED'
        assert progress(c, a)['received'] == '820' and progress(c, a)['pending_receipt'] == '180'
        submit(c, 'ISSUE', business_date='2026-08-10', batch_id=id, quantity='300', counterparty='领用乙')
        assert snapshot(c)[0][id]['quantity'] == '520'
        r, _ = act(
            c,
            'attribution',
            day='2026-08-11',
            original_id=id,
            allocations=[{'release_id': b['id'], 'quantity': '820'}],
            reason='原归属错误',
            evidence='原交接V2',
        )
        assert r['data']['status'] == 'PENDING' and progress(c, a)['received'] == '820'
        act(c, 'decision', 403, day='2026-08-11', original_id=r['id'], approve=True, reason='无权限')
        login_as(c, 'supervisor')
        act(c, 'decision', day='2026-08-11', original_id=r['id'], approve=True, reason='核对同料原单')
        assert (
            snapshot(c)[0][id]['quantity'] == '520'
            and progress(c, b)['received'] == '820'
            and progress(c, a)['received'] == '0'
        )
        save('attribution-after.json', workspace(c, 'semi'))


def test_external_overdelivery_billable_cap(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p = partner(c)
        command(
            c,
            'QUOTE',
            day='2026-08-01',
            processor_id=p['id'],
            item_code='F2-OUT',
            process_state='待包装',
            unit='只',
            purpose='缝制',
            amount='2',
        )
        rel = release(c, 'F2-OUT-PLAN')
        raw = submit(
            c,
            'RECEIPT',
            business_date='2026-08-02',
            release_id=rel['id'],
            item_code='F2-P',
            item_name='虚构产品',
            process_state='车缝完成',
            unit='只',
            quantity='1000',
            source_no='F2-RAW',
        )
        t = submit(
            c,
            'TASK',
            business_date='2026-08-03',
            source_no='F2-OUT',
            source_line='1',
            source_version='V1',
            task_origin='EXTERNAL',
            semi_processor_id=p['id'],
            counterparty=p['name'],
            release_id=rel['id'],
            item_code='F2-OUT',
            item_name='虚构产物',
            process_state='待包装',
            unit='只',
            quantity='1000',
            purpose='缝制',
            due_date='2026-08-20',
            planned_inputs=[dict(item_code='F2-P', process_state='车缝完成', unit='只', quantity='1000')],
        )
        f = submit(
            c,
            'PROCESS_SEND',
            business_date='2026-08-04',
            task_id=t['id'],
            batch_id=raw['id'],
            quantity='1000',
            source_no='F2-SEND',
            counterparty=p['name'],
        )
        a = arrive(c, t, '1010', 'F2-ARR')
        point(c, t, f, a, '1000', '1000', 'F2-POINT-1')
        point(c, t, f, a, '10', '0', 'F2-POINT-2', day='2026-08-07')
        rows = view(c)['rows']
        assert [(r['quantity'], r['billable_quantity'], r['amount'], r['inventory_value']) for r in rows] == [
            ('1000', '1000', '2000.00', '2000.00'),
            ('10', '0', '0.00', '20.00'),
        ]
        assert view(c)['known_signed_amount'] == '2000.00'
        submit(
            c,
            'PROCESS_RETURN',
            409,
            business_date='2026-08-08',
            task_id=t['id'],
            arrival_id=a['id'],
            original_id=f['id'],
            quantity='1',
            consumed_quantity='',
            source_no='F2-POINT-3',
            counterparty=p['name'],
            processing_allocations=[dict(send_id=f['id'], consumed_quantity='0', output_quantity='1')],
        )
        save('external1010.json', view(c))
        x = c.get(BASE + '/fees/export', params={**F, 'version': view(c)['revision']})
        assert x.status_code == 200
        if os.environ.get('F2_EVIDENCE'):
            Path(os.environ['F2_EVIDENCE'], 'external1010.xlsx').write_bytes(x.content)


def test_mixed_delivery_rework_and_split(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        r = release(c, 'MIX')
        received = submit(
            c,
            'RECEIPT',
            business_date='2026-08-02',
            item_code='F2-P',
            item_name='虚构产品',
            process_state='车缝完成',
            unit='只',
            release_id=r['id'],
            quantity='700',
            source_no='FIRST700',
        )
        sent = submit(
            c,
            'REWORK_SEND',
            business_date='2026-08-03',
            batch_id=received['id'],
            quantity='200',
            counterparty='前道甲',
            source_no='SEND200',
        )
        first = {
            **line(),
            'reported_quantity': '300',
            'actual_quantity': '300',
            'difference_reason': '',
            'release_id': r['id'],
        }
        second = {
            **line(),
            'line': '2',
            'reported_quantity': '200',
            'actual_quantity': '200',
            'difference_reason': '',
            'receipt_class': 'REWORK',
            'production_no': 'MIX',
        }
        login_as(c, 'keeper')
        bad = {**second, 'location_id': 'invalid'}
        before = workspace(c, 'semi')
        act(c, 'delivery', 422, paper='MIX-REJECT', sender='前道甲', rows=[first, bad])
        assert workspace(c, 'semi')['stock'] == before['stock']
        out, _ = act(c, 'delivery', paper='SAME-TRIP', sender='前道甲', rows=[first, second])
        st, docs, _ = snapshot(c)
        assert sum(int(b['quantity']) for b in st.values()) == 1000
        assert docs[sent['id']]['received_quantity'] == '200' and progress(c, r)['received'] == '1000'
        save('mixed-delivery.json', out)
        login_as(c, 'supervisor')
        a = release(c, 'SPLIT-A')
        b = release(c, 'SPLIT-B')
        login_as(c, 'keeper')
        out, _ = act(
            c,
            'delivery',
            paper='SPLIT',
            sender='前道甲',
            rows=[
                {
                    **line(),
                    'reported_quantity': '800',
                    'actual_quantity': '780',
                    'difference_reason': '少送20',
                }
            ],
        )
        src = out['data']['document_ids'][0]
        act(
            c,
            'attribution',
            original_id=src,
            allocations=[
                {'release_id': a['id'], 'quantity': '300'},
                {'release_id': b['id'], 'quantity': '480'},
            ],
            evidence='原纸单两明细',
            reason='实物分配两单',
        )
        assert progress(c, a)['received'] == '300' and progress(c, b)['received'] == '480'
        st, docs, _ = snapshot(c)
        assert sum(int(b['quantity']) for b in st.values()) == 1780
        assert st[src]['quantity'] == '0'
        act(
            c,
            'attribution',
            409,
            original_id=src,
            allocations=[{'release_id': r['id'], 'quantity': '780'}],
            evidence='重复',
            reason='应拦',
        )
        login_as(c, 'supervisor')
        from test_semi_batch4 import read

        m = read(c, 'monthly', month='2026-08')
        assert m['anomaly_count'] == 0, m
        save('split-monthly.json', m)
        save('split-stock.json', list(st.values()))


def test_fee_dispute_9700(monkeypatch):
    from test_semi_r4_fees import order

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p = partner(c)
        command(
            c,
            'QUOTE',
            day='2026-08-01',
            processor_id=p['id'],
            item_code='00099',
            process_state='待包装',
            unit='只',
            purpose='缝制',
            amount='380',
        )
        command(
            c,
            'QUOTE',
            day='2026-08-01',
            processor_id=p['id'],
            item_code='00102',
            process_state='待包装',
            unit='只',
            purpose='缝制',
            amount='8',
        )
        a, f = order(c, p, 'F2-BILL-A')
        ar = arrive(c, a, '25', 'ARR-A')
        x = point(c, a, f, ar, '25', '40', 'POINT-A')
        b, g = order(c, p, 'F2-BILL-B', code='00102')
        br = arrive(c, b, '25', 'ARR-B')
        y = point(c, b, g, br, '25', '40', 'POINT-B')
        assert view(c)['known_signed_amount'] == '9700.00'
        login_as(c, 'keeper')

        def compare(act, id, **kw):
            result = c.get(BASE + '/fees/check', params=F)
            assert result.status_code == 200
            body = {
                **F,
                'action': act,
                'request_id': str(uuid4()),
                'expected_revision': result.json()['revision'],
                'business_date': '2026-08-08',
                'target_id': id,
                'reason': '供应商账单复核',
                **kw,
            }
            r = c.post(BASE + '/fees', json=body)
            assert r.status_code == 200, r.text
            return body

        compare('CHECK', x['id'], amount='9500', source_no='BILL-A')
        compare('CHECK', y['id'], amount='200', source_no='BILL-B')
        compare('DISPUTE', y['id'])
        assert c.get(BASE + '/fees', params=F).status_code == 403
        snap = c.get(BASE + '/fees/check', params=F).json()
        assert snap['disputed_amount'] == '200.00'
        save('fee-dispute-before.json', snap)
        login_as(c, 'supervisor')
        command(c, 'CONFIRM', target_id=x['id'], day='2026-08-09')
        command(c, 'CONFIRM', 409, target_id=y['id'], day='2026-08-09')
        result = view(c)
        assert result['confirmed_payable'] == '9500.00' and result['remaining_unconfirmed'] == '200.00'
        save('fee-dispute-after.json', result)
        command(c, 'RESOLVE_DISPUTE', target_id=y['id'], day='2026-08-10')
        command(c, 'CONFIRM', target_id=y['id'], day='2026-08-10')
        assert view(c)['confirmed_payable'] == '9700.00'
        save('fee-dispute-final.json', view(c))


def test_production_attribution_must_not_reprice_external(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p = partner(c)
        _, q1 = command(
            c,
            'QUOTE',
            day='2026-08-01',
            processor_id=p['id'],
            item_code='F2-OUT',
            process_state='待包装',
            unit='只',
            purpose='缝制',
            amount='2',
        )
        _, q2 = command(
            c,
            'QUOTE',
            day='2026-07-31',
            processor_id=p['id'],
            item_code='F2-OUT',
            process_state='待包装',
            unit='只',
            purpose='缝制',
            amount='3',
        )
        a = release(c, 'WRONG', '1000', semi_price_reference=q1['id'])
        b = release(c, 'RIGHT', '1000', semi_price_reference=q2['id'])
        out, _ = act(
            c,
            'delivery',
            day='2026-08-02',
            paper='WRONG-RECEIVE',
            sender='前道甲',
            rows=[
                {
                    **line(),
                    'release_id': a['id'],
                    'actual_quantity': '800',
                    'reported_quantity': '800',
                    'difference_reason': '',
                    'price_ref': q1['id'],
                }
            ],
        )
        raw = out['data']['document_ids'][0]
        t = submit(
            c,
            'TASK',
            business_date='2026-08-03',
            source_no='WRONG-TASK',
            source_line='1',
            source_version='V1',
            task_origin='EXTERNAL',
            semi_processor_id=p['id'],
            counterparty=p['name'],
            release_id=a['id'],
            item_code='F2-OUT',
            item_name='虚构产物',
            process_state='待包装',
            unit='只',
            quantity='100',
            purpose='缝制',
            due_date='2026-08-20',
            planned_inputs=[dict(item_code='F2-P', process_state='车缝完成', unit='只', quantity='100')],
        )
        f = submit(
            c,
            'PROCESS_SEND',
            business_date='2026-08-04',
            task_id=t['id'],
            batch_id=raw,
            quantity='100',
            source_no='WRONG-SEND',
            counterparty=p['name'],
        )
        ar = arrive(c, t, '100', 'WRONG-ARR')
        pt = point(c, t, f, ar, '100', '100', 'WRONG-POINT')
        assert view(c)['known_signed_amount'] == '200.00'
        command(c, 'CONFIRM', target_id=pt['id'], day='2026-08-07')
        act(
            c,
            'attribution',
            409,
            original_id=raw,
            allocations=[{'release_id': b['id'], 'quantity': '800'}],
            evidence='归属及报价原凭证',
            reason='错挂',
        )
        command(c, 'UNCONFIRM', target_id=pt['id'], day='2026-08-08')
        before = workspace(c, 'semi')
        login_as(c, 'keeper')
        req, _ = act(
            c,
            'attribution',
            original_id=raw,
            allocations=[{'release_id': b['id'], 'quantity': '800'}],
            evidence='归属及报价原凭证',
            reason='同料归属及原报价对应错',
        )
        assert req['data']['status'] == 'PENDING' and req['data']['fee_change_targets'] == []
        login_as(c, 'supervisor')
        assert view(c)['known_signed_amount'] == '200.00'
        act(c, 'decision', day='2026-08-10', original_id=req['id'], approve=True, reason='核对原报价及同料')
        assert view(c)['known_signed_amount'] == '200.00' and view(c)['confirmed_payable'] == '0'
        after = workspace(c, 'semi')
        assert [(x['id'], x['quantity']) for x in after['stock']] == [
            (x['id'], x['quantity']) for x in before['stock']
        ]
        assert progress(c, a)['received'] == '0' and progress(c, b)['received'] == '800'
        command(c, 'CONFIRM', target_id=pt['id'], day='2026-08-11')
        assert view(c)['confirmed_payable'] == '200.00'
        save('attribution-fee-after.json', view(c))


def test_actual_supplement_and_unauthorized_factory(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        row = {
            **line(),
            'reported_quantity': '800',
            'actual_quantity': '780',
            'difference_reason': '前道少20',
        }
        orig, _ = act(c, 'delivery', paper='F2-SHORT', sender='前道甲', rows=[row])
        id = orig['data']['document_ids'][0]
        assert snapshot(c)[1][id]['supplement_pending'] == '20'
        b = {
            **line(),
            'reported_quantity': '20',
            'actual_quantity': '20',
            'difference_reason': '',
            'supplement_of': id,
        }
        out, req = act(c, 'delivery', paper='F2-SUPPLEMENT', sender='前道甲', rows=[b])
        assert c.post(FLOW + '/delivery', json=req).json() == out
        assert sum(int(a['quantity']) for a in snapshot(c)[0].values()) == 800
        assert snapshot(c)[1][id]['supplement_pending'] == '0'
        act(c, 'delivery', 409, paper='F2-OVER-SUPPLEMENT', sender='前道甲', rows=[b])
        login_as(c, 'other')
        assert c.get(FLOW, params=F).status_code == 403
        login_as(c, 'readonly')
        assert c.post(FLOW + '/delivery', json={**req, 'request_id': str(uuid4())}).status_code == 403
        save('supplement.json', out)


def test_group_concurrent_same_paper_and_retry(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        payload = {
            **F,
            'request_id': str(uuid4()),
            'expected_revision': state(c)['revision'],
            'confirmed': True,
            'business_date': '2026-08-09',
            'paper': 'F2-RACE',
            'sender': '前道甲',
            'rows': [line()],
        }
        duplicate = {**payload, 'request_id': str(uuid4())}
        gate = Barrier(2)

        def request(body):
            gate.wait(timeout=10)
            r = c.post(FLOW + '/delivery', json=body)
            return r.status_code, r.json()

        with ThreadPoolExecutor(max_workers=2) as pool:
            a, b = pool.map(request, [payload, duplicate])
        assert sorted([a[0], b[0]]) == [200, 409], (a, b)
        original = payload if a[0] == 200 else duplicate
        result = a[1] if a[0] == 200 else b[1]
        assert c.post(FLOW + '/delivery', json=original).json() == result
        assert sum(int(x['quantity']) for x in snapshot(c)[0].values()) == 820
        save('concurrent-retry.json', {'results': [a, b], 'retry': result})
