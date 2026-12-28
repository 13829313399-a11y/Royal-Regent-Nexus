from semi_test_client import make_client
from semi_test_client import login_as
from test_semi_rework_and_closures import snapshot, submit
from test_semi_r4_fees import partner, order, view
from test_warehouse_operations import workspace
from test_semi_f3_month import save
from uuid import uuid4
from copy import deepcopy

URL = '/api/warehouse-operations/semi/processing-group'


def test_same_processor_group_atomic_and_zero_more_consumption(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p = partner(c)
        t1, s1 = order(c, p, 'F3-G1')
        t2, s2 = order(c, p, 'F3-G2')
        login_as(c, 'keeper')
        before = snapshot(c)
        rows = [
            dict(
                task_id=t['id'],
                source_line=str(i),
                arrived_quantity='25',
                point_quantity='7',
                point_no='F3-POINT-1',
                point_line=str(i),
                location_id='semi-A01',
                allocations=[dict(send_id=s['id'], consumed_quantity='40', output_quantity='7')],
            )
            for i, (t, s) in enumerate(((t1, s1), (t2, s2)), 1)
        ]
        body = {
            'factory_id': 'huakang-c',
            'request_id': str(uuid4()),
            'expected_revision': workspace(c, 'semi')['revision'],
            'business_date': '2026-08-05',
            'confirmed': True,
            'processor_id': p['id'],
            'paper': 'F3-GROUP-DEL',
            'rows': rows,
        }
        bad = deepcopy(body)
        bad['rows'][1]['allocations'][0]['consumed_quantity'] = '41'
        res = c.post(URL, json=bad)
        assert res.status_code == 409, res.text
        assert snapshot(c) == before
        res = c.post(URL, json=body)
        assert res.status_code == 200, res.text
        first = res.json()
        assert c.post(URL, json=body).json() == first
        a = first['data']['rows'][0]['arrival_id']
        rows = [
            dict(
                task_id=t1['id'],
                source_line='1',
                arrival_id=a,
                point_quantity='18',
                point_no='F3-POINT-2',
                point_line='1',
                location_id='semi-A01',
                allocations=[dict(send_id=s1['id'], consumed_quantity='0', output_quantity='18')],
            )
        ]
        second = {
            **body,
            'request_id': str(uuid4()),
            'expected_revision': workspace(c, 'semi')['revision'],
            'business_date': '2026-08-06',
            'rows': rows,
        }
        res = c.post(URL, json=second)
        assert res.status_code == 200, res.text
        stock, docs, _ = snapshot(c)
        assert docs[t1['id']]['received_quantity'] == '25' and docs[s1['id']]['consumed_quantity'] == '40'
        assert docs[t2['id']]['received_quantity'] == '7' and docs[s2['id']]['consumed_quantity'] == '40'
        save('同厂多单-原组点收.json', {'first': first, 'second': res.json(), 'stock': stock, 'docs': docs})


def actual_setup(c, p, no, raw_quantity='1050', planned='1000'):
    a = submit(
        c,
        'SEMI_RELEASE',
        business_date='2026-08-01',
        item_code='F3-RAW',
        item_name='同批原料',
        unit='片',
        quantity=raw_quantity,
        production_no=no,
        part='头',
        source_no='PLAN-' + no,
    )
    r = submit(
        c,
        'RECEIPT',
        business_date='2026-08-02',
        release_id=a['id'],
        item_code='F3-RAW',
        item_name='同批原料',
        unit='片',
        quantity=raw_quantity,
        source_no='RAW-' + no,
    )
    t = submit(
        c,
        'TASK',
        business_date='2026-08-03',
        source_no=no,
        source_line='001',
        source_version='V1',
        task_origin='EXTERNAL',
        semi_processor_id=p['id'],
        counterparty=p['name'],
        release_id=a['id'],
        item_code='F3-OUT',
        item_name='虚构输出',
        process_state='待包装',
        unit='只',
        quantity='1000',
        purpose='缝制',
        due_date='2026-08-20',
        planned_inputs=[dict(item_code='F3-RAW', process_state='车缝完成', unit='片', quantity=planned)],
    )
    return t, r


def test_allocation_only_and_supplement_actual(monkeypatch):
    from test_semi_f3_approvals import req, action
    from test_warehouse_operations import payload
    from test_semi_r4_fees import arrive

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p = partner(c)
        t, r = actual_setup(c, p, 'F3-ALLOC')
        a = submit(
            c,
            'PROCESS_SEND',
            business_date='2026-08-04',
            task_id=t['id'],
            batch_id=r['id'],
            quantity='600',
            counterparty=p['name'],
        )
        b = submit(
            c,
            'PROCESS_SEND',
            business_date='2026-08-04',
            task_id=t['id'],
            batch_id=r['id'],
            quantity='400',
            counterparty=p['name'],
        )
        ar = arrive(c, t, '700', 'F3-ALLOC-AR')
        point = submit(
            c,
            'PROCESS_RETURN',
            business_date='2026-08-06',
            task_id=t['id'],
            arrival_id=ar['id'],
            original_id=a['id'],
            quantity='700',
            consumed_quantity='',
            source_no='F3-ALLOC-POINT',
            counterparty=p['name'],
            processing_allocations=[
                dict(send_id=a['id'], consumed_quantity='420', output_quantity='420'),
                dict(send_id=b['id'], consumed_quantity='280', output_quantity='280'),
            ],
        )
        login_as(c, 'keeper')
        payload0 = payload(
            c,
            'PROCESS_REALLOCATE',
            'semi',
            original_id=point['id'],
            business_date='2026-08-07',
            reason='原料分摊重核',
            processing_allocations=[
                dict(send_id=a['id'], consumed_quantity='600', output_quantity='420'),
                dict(send_id=b['id'], consumed_quantity='100', output_quantity='280'),
            ],
        )
        before = snapshot(c)
        request = req(c, 'REALLOCATE', payload0)
        assert snapshot(c) == before
        login_as(c, 'supervisor')
        _, d = action(c, 'decision', request['id'], approve=True, reason='审核，仅调整投入')
        stock, docs, _ = snapshot(c)
        assert stock == before[0]
        assert [
            docs[a['id']]['consumed_quantity'],
            docs[b['id']]['consumed_quantity'],
            docs[t['id']]['received_quantity'],
        ] == ['600', '100', '700']
        assert [x['output_quantity'] for x in docs[point['id']]['data']['processing_allocations']] == [
            '420',
            '280',
        ]
        login_as(c, 'keeper')
        pc = payload(
            c,
            'PROCESS_SEND',
            'semi',
            business_date='2026-12-08',
            task_id=t['id'],
            batch_id=r['id'],
            quantity='50',
            counterparty=p['name'],
            reason='虚构破损补料申请',
        )
        assert c.post('/api/warehouse-operations/semi/documents', json=pc).status_code == 409
        request = req(c, 'SUPPLEMENT', pc)
        assert snapshot(c)[0][r['id']]['quantity'] == '50'
        login_as(c, 'supervisor')
        action(c, 'decision', request['id'], approve=True, reason='批准独立50片补料')
        assert snapshot(c)[0][r['id']]['quantity'] == '50'
        login_as(c, 'keeper')
        _, done = action(c, 'execute', request['id'])
        stock, docs, _ = snapshot(c)
        assert stock[r['id']]['quantity'] == '0' and docs[t['id']]['data']['quantity'] == '1000'
        assert sum(int(x['data']['quantity']) for x in docs.values() if x['kind'] == 'PROCESS_SEND') == 1050
        save('原料分摊及补料-前后.json', dict(before=before[1], after=docs, stock=stock, execution=done))


def test_late_output_after_closure_no_auto_fee_change(monkeypatch):
    from test_semi_r4_fees import arrive, point, command

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p = partner(c)
        command(
            c,
            'QUOTE',
            day='2026-08-01',
            processor_id=p['id'],
            item_code='F3-OUT',
            process_state='待包装',
            unit='只',
            purpose='缝制',
            amount='10',
        )
        t, r = actual_setup(c, p, 'F3-LATE', raw_quantity='1000')
        s = submit(
            c,
            'PROCESS_SEND',
            business_date='2026-08-04',
            task_id=t['id'],
            batch_id=r['id'],
            quantity='1000',
            counterparty=p['name'],
        )
        a = arrive(c, t, '980', 'F3-LATE-AR')
        point(c, t, s, a, '980', '1000', 'F3-LATE-POINT')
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
        command(c, 'DEDUCTION', task_id=t['id'], source_no='赔200', amount='200', day='2026-08-08')
        fees = view(c)
        login_as(c, 'keeper')
        late = submit(
            c,
            'PROCESS_LATE_RETURN',
            original_id=t['id'],
            quantity='10',
            source_no='F3-LATE-BACK',
            source_line='001',
            reason='原结案后实际补送10只',
            business_date='2026-08-09',
        )
        submit(
            c,
            'PROCESS_LATE_RETURN',
            409,
            original_id=t['id'],
            quantity='11',
            source_no='F3-LATE-OVER',
            source_line='001',
            reason='超额',
            business_date='2026-08-09',
        )
        submit(
            c,
            'PROCESS_LATE_RETURN',
            409,
            original_id=t['id'],
            quantity='10',
            source_no='F3-LATE-BACK',
            source_line='001',
            reason='重复',
            business_date='2026-08-09',
        )
        submit(
            c,
            'PROCESS_LATE_RETURN',
            409,
            original_id=t['id'],
            quantity='10',
            source_no='ｆ３-ＬＡＴＥ- ＢＡＣＫ',
            source_line='００１',
            counterparty='',
            reason='重复补回同一张纸单',
            business_date='2026-08-09',
        )
        stock, docs, _ = snapshot(c)
        assert (
            stock[late['id']]['quantity'] == '10'
            and docs[t['id']]['received_quantity'] == '990'
            and docs[t['id']]['settled_output_difference'] == '10'
            and docs[t['id']]['pending_output_quantity'] == '0'
        )
        assert docs[close['id']]['data']['settled_output_difference'] == '20'
        login_as(c, 'supervisor')
        after = view(c)
        assert [(x['id'], x['amount']) for x in fees['rows']] == [
            (x['id'], x['amount']) for x in after['rows']
        ]
        save('少回补回-原账及金额不动.json', {'stock': stock, 'docs': docs, 'fees': after})
