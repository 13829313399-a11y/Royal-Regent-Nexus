"""New fictional isolated contract checks, not employee screen operations."""

from uuid import uuid4
from semi_test_client import login_as
from semi_test_client import make_client
from test_semi_rework_and_closures import submit, snapshot
from test_semi_batch3 import content, template, upload
from test_semi_r4_fees import partner, command, arrive, point, view, checked_bill
from test_semi_f3_month import save
from test_warehouse_operations import workspace, payload


def test_repair01_opening_source_and_two_trips(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p = partner(c)
        raw = submit(
            c,
            'SEMI_RELEASE',
            business_date='2026-08-01',
            source_no='RR01-RAW-PLAN',
            item_code='RR01-A',
            item_name='甲料',
            unit='片',
            quantity='80',
            production_no='RR01-P',
            part='头',
            label_code='RR01-LABEL',
        )
        wrong = submit(
            c,
            'SEMI_RELEASE',
            business_date='2026-08-01',
            source_no='RR01-OUT-PLAN',
            item_code='RR01-O',
            item_name='加工产物',
            unit='只',
            quantity='25',
            production_no='RR01-P',
            part='头',
            label_code='RR01-LABEL',
        )
        tab = content(
            template(c),
            [
                [
                    '001',
                    'RR01-A',
                    '甲料',
                    '车缝完成',
                    '片',
                    '半成品一仓',
                    'A01',
                    'RR01-LOT',
                    '80',
                    '正常库存',
                    'RR01-P',
                    '头',
                    'RR01-LABEL',
                ]
            ],
        )
        form = {'cutoff_date': '2026-08-02', 'source_no': 'RR01-OPEN'}
        review = upload(c, 'preview', tab, **form)
        assert review['new_count'] == 1 and review['error_count'] == 0, review
        upload(c, 'import', tab, **form, request_id=str(uuid4()), confirmed='true', token=review['token'])
        _, docs, _ = snapshot(c)
        r = next(x for x in docs.values() if x['kind'] == 'OPENING' and x['data']['source_no'] == 'RR01-OPEN')
        command(
            c,
            'QUOTE',
            day='2026-08-02',
            processor_id=p['id'],
            item_code='RR01-O',
            process_state='待包装',
            unit='只',
            purpose='缝制',
            amount='2.4',
        )
        t = submit(
            c,
            'TASK',
            business_date='2026-08-03',
            source_no='RR01-TASK',
            source_line='1',
            source_version='V1',
            task_origin='EXTERNAL',
            semi_processor_id=p['id'],
            counterparty=p['name'],
            release_id=raw['id'],
            item_code='RR01-O',
            item_name='加工产物',
            process_state='待包装',
            unit='只',
            quantity='25',
            purpose='缝制',
            due_date='2026-08-25',
            planned_inputs=[dict(item_code='RR01-A', process_state='车缝完成', unit='片', quantity='40')],
        )
        login_as(c, 'keeper')
        before = snapshot(c)
        submit(
            c,
            'PROCESS_SEND',
            422,
            business_date='2026-08-04',
            task_id=t['id'],
            batch_id=r['id'],
            quantity='40',
            counterparty=p['name'],
        )
        submit(
            c,
            'RELEASE_LINK',
            422,
            business_date='2026-08-04',
            original_id=r['id'],
            release_id=wrong['id'],
            reason='错挂产物负例',
        )
        assert snapshot(c) == before
        body = payload(
            c,
            'RELEASE_LINK',
            'semi',
            business_date='2026-08-04',
            original_id=r['id'],
            release_id=raw['id'],
            reason='原清册同生产单、部位、布标',
        )
        login_as(c, 'readonly')
        assert c.post('/api/warehouse-operations/semi/documents', json=body).status_code == 403
        login_as(c, 'keeper')
        rr = c.post('/api/warehouse-operations/semi/documents', json=body)
        assert rr.status_code == 200, rr.text
        assert c.post('/api/warehouse-operations/semi/documents', json=body).json() == rr.json()
        stock, docs, pgr = snapshot(c)
        assert (
            stock[r['id']]['quantity'] == '80'
            and stock[r['id']]['opening_quantity'] == '80'
            and stock[r['id']]['inbound_quantity'] == '0'
            and stock[r['id']]['release_id'] == raw['id']
        )
        send = submit(
            c,
            'PROCESS_SEND',
            business_date='2026-08-04',
            task_id=t['id'],
            batch_id=r['id'],
            quantity='40',
            counterparty=p['name'],
            source_no='RR01-SEND',
        )
        a = arrive(c, t, '7', 'RR01-ARR1')
        one = point(c, t, send, a, '7', '40', 'RR01-POINT1')
        a2 = arrive(c, t, '18', 'RR01-ARR2', day='2026-08-07')
        point(c, t, send, a2, '18', '0', 'RR01-POINT2', day='2026-08-07')
        stock, docs, _ = snapshot(c)
        assert (
            stock[r['id']]['quantity'] == '40'
            and docs[send['id']]['consumed_quantity'] == '40'
            and docs[t['id']]['received_quantity'] == '25'
        )
        login_as(c, 'supervisor')
        fees = view(c)
        assert [(x['quantity'], x['amount']) for x in fees['rows']] == [('7', '16.80'), ('18', '43.20')]
        bill = checked_bill(c, one['id'], '2026-08-08', only=False)
        _, signed = command(c, 'STATEMENT_CONFIRM', target_id=bill, day='2026-08-08')
        assert view(c)['confirmed_payable'] == '60.00'
        save(
            'R301-期初补挂两车及费用原证.json',
            {
                'before': before,
                'linked': rr.json(),
                'stock': stock,
                'docs': docs,
                'signed': signed,
                'fees': view(c),
            },
        )


def test_repair01_atomic_group_error_identifies_exact_applicant_line(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')

        def body(kind, item, qty, line):
            return submit(
                c,
                kind,
                item_code=item,
                item_name='同名套件',
                production_no='RR01-KIT',
                quantity=qty,
                source_no='RR01-' + kind,
                source_line=line,
            )

        a = body('RECEIPT', 'K-A', '20', '01')
        b = body('RECEIPT', 'K-B', '20', '02')
        q1 = body('REQUEST', 'K-A', '6', '01')
        q2 = body('REQUEST', 'K-B', '3', '02')
        before = workspace(c, 'semi')
        items = [
            dict(original_id=q1['id'], batch_id=a['id'], quantity='4', counterparty='车间一'),
            dict(original_id=q2['id'], batch_id=b['id'], quantity='4', counterparty='车间一'),
        ]
        p = dict(
            factory_id='huakang-c',
            request_id=str(uuid4()),
            expected_revision=before['revision'],
            business_date='2026-07-18',
            counterparty='车间一',
            reason='虚构同名申请',
            items=items,
        )
        bad = c.post('/api/warehouse-operations/semi/issues/bulk', json=p)
        assert bad.status_code == 409, bad.text
        msg = bad.json()['detail']
        assert all(
            k in msg for k in ['整批未发', 'RR01-REQUEST / 02', 'K-B', '同名套件', '最多可发 3', '本次填 4']
        ), msg
        after = workspace(c, 'semi')
        assert before['stock'] == after['stock'] and before['revision'] == after['revision']
        items[1]['quantity'] = '2'
        p['request_id'] = str(uuid4())
        good = c.post('/api/warehouse-operations/semi/issues/bulk', json=p)
        assert good.status_code == 200, good.text
        assert c.post('/api/warehouse-operations/semi/issues/bulk', json=p).json() == good.json()
        stock, docs, _ = snapshot(c)
        assert (
            stock[a['id']]['quantity'],
            stock[b['id']]['quantity'],
            docs[q1['id']]['issued_quantity'],
            docs[q2['id']]['issued_quantity'],
        ) == ('16', '18', '4', '2')
        save(
            'R301-同名配套原子错误与重试.json',
            {'bad': bad.json(), 'before': before, 'after': after, 'good': good.json(), 'stock': stock},
        )
