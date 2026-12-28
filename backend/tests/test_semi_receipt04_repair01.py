"""New F2 repair acceptance; all records fictional, new temporary DBs."""

from uuid import uuid4
from threading import Barrier
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
import os
from fastapi.testclient import TestClient
from semi_test_client import login_as, create_app
from semi_test_client import make_client
from test_semi_release_import import upload, workbook, WPS, URL, FACTORY, DATE
from test_semi_receipt04 import line, act, release, progress, save, F, BASE
from test_warehouse_operations import workspace, payload, post
from test_semi_rework_and_closures import submit, snapshot
from test_semi_r4_fees import command, view, partner, order, arrive, point


def export(c, path, params, name):
    r = c.get(path, params=params)
    assert r.status_code == 200, r.text
    if os.environ.get('F2_EVIDENCE'):
        Path(os.environ['F2_EVIDENCE'], name).write_bytes(r.content)


def test_mixed_import_and_explicit_change_concurrent(monkeypatch):
    with make_client(monkeypatch) as c, TestClient(create_app()) as other:
        login_as(c, 'keeper')
        login_as(other, 'supervisor')
        olds = [
            ['M-CHANGE', '0003', '原规格', '头', '001', 7],
            ['M-DUP', '0004', '重复', '身', '002', 5],
            ['M-CONFLICT', '0005', '正确规格', '衣', '003', 11],
        ]
        initial = workbook(WPS, olds)
        p = upload(c, 'preview', initial)
        upload(c, 'apply', initial, token=p['token'], request_id=str(uuid4()), confirmed='true')
        mixed = workbook(
            WPS,
            [
                ['M-NEW', '0012', '新规格', '头', '004', 8],
                olds[1],
                [*olds[0][:5], 9],
                ['M-CONFLICT', '0005', '错误规格', '衣', '003', 11],
                ['M-BAD', '0014', '缺数量', '头', '005', ''],
            ],
        )
        if os.environ.get('F2_EVIDENCE'):
            Path(os.environ['F2_EVIDENCE'], 'repair01-mixed-import.xlsx').write_bytes(mixed)
        p = upload(c, 'preview', mixed)
        q = upload(other, 'preview', mixed)
        assert [r['action'] for r in p['rows']] == ['NEW', 'SKIP', 'CHANGE', 'CONFLICT', 'ERROR']
        gate = Barrier(2)
        bodies = [
            dict(
                **FACTORY,
                source_no='FC-20260718',
                business_date=DATE,
                process_state='GX-02',
                unit='件',
                token=r['token'],
                request_id=str(uuid4()),
                confirmed='true',
                phase='NEW',
            )
            for r in (p, q)
        ]

        def send(pair):
            client, body = pair
            gate.wait(timeout=10)
            return client.post(URL + '/apply', files={'file': ('测试放产.xlsx', mixed)}, data=body)

        with ThreadPoolExecutor(max_workers=2) as workers:
            result = list(workers.map(send, zip((c, other), bodies)))
        assert sorted(r.status_code for r in result) == [200, 409], [r.text for r in result]
        win = next(i for i, r in enumerate(result) if r.status_code == 200)
        rr = (c, other)[win].post(URL + '/apply', files={'file': ('测试放产.xlsx', mixed)}, data=bodies[win])
        assert rr.json() == result[win].json()
        result = result[win].json()
        assert result['new_count'] == 1 and result['change_count'] == 0 and result['unprocessed_count'] == 3

        def plans():
            return {
                r['data']['production_no']: r['data']['quantity']
                for r in snapshot(c)[1].values()
                if r['kind'] == 'SEMI_RELEASE'
            }

        assert (
            plans() == {'M-CHANGE': '7', 'M-DUP': '5', 'M-CONFLICT': '11', 'M-NEW': '8'}
            and not snapshot(c)[0]
        )
        p = upload(c, 'preview', mixed)
        change = next(r for r in p['rows'] if r['action'] == 'CHANGE')
        cmd = dict(
            token=p['token'],
            request_id=str(uuid4()),
            confirmed='true',
            phase='CHANGE',
            selected_row=str(change['row_number']),
            evidence='V2 正式放产变更',
        )
        batch = upload(c, 'apply', mixed, **cmd)
        assert (
            batch['change_count'] == 1
            and batch['new_count'] == 0
            and upload(c, 'apply', mixed, **cmd) == batch
        )
        assert plans()['M-CHANGE'] == '9' and not snapshot(c)[0]
        save('repair01-import.json', {'first': result, 'change': batch, 'plans': plans()})


def test_rework_identity_partial_unlinked_and_split(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        a = release(c, 'REWORK-A', part='头')
        b = release(c, 'REWORK-B', part='衣')

        def send(rel, n):
            raw = submit(
                c,
                'RECEIPT',
                business_date='2026-08-02',
                release_id=rel['id'],
                item_code='F2-P',
                item_name='虚构产品',
                process_state='车缝完成',
                unit='只',
                quantity='200',
                source_no='RAW-' + n,
            )
            return submit(
                c,
                'REWORK_SEND',
                business_date='2026-08-03',
                batch_id=raw['id'],
                quantity='200',
                counterparty='前道甲',
                source_no='SEND-' + n,
            )

        x = send(a, 'A')
        y = send(b, 'B')
        login_as(c, 'keeper')

        def row(no, part, q, **kw):
            return {
                **line(),
                'production_no': no,
                'part': part,
                'receipt_class': 'REWORK',
                'reported_quantity': q,
                'actual_quantity': q,
                'difference_reason': '',
                **kw,
            }

        # Explicit mismatching target must reject entire group.
        act(
            c,
            'delivery',
            422,
            paper='WRONG-TARGET',
            sender='前道甲',
            rows=[row('REWORK-B', '衣', '120', original_id=x['id'])],
        )
        out, _ = act(
            c,
            'delivery',
            paper='NO-MATCH',
            sender='前道甲',
            rows=[row('OTHER', '头', '200', still_defective=True)],
        )
        bad = out['data']['document_ids'][0]
        st, docs, _ = snapshot(c)
        assert (
            docs[x['id']].get('received_quantity', '0') == '0'
            and docs[y['id']].get('received_quantity', '0') == '0'
            and st[bad]['batch_bucket'] == 'DEFECT_PENDING'
        )
        act(c, 'rework-link', 409, original_id=bad, send_id=x['id'], reason='错订单')
        out, _ = act(c, 'delivery', paper='PARTIAL-A', sender='前道甲', rows=[row('REWORK-A', '头', '120')])
        assert snapshot(c)[1][x['id']]['received_quantity'] == '120'
        out, _ = act(
            c,
            'delivery',
            paper='SPLIT-REWORK',
            sender='前道甲',
            rows=[
                row('REWORK-A', '头', '80', original_id=x['id']),
                row('REWORK-B', '衣', '200', line='2', original_id=y['id']),
            ],
        )
        st, docs, pr = snapshot(c)
        assert docs[x['id']]['received_quantity'] == '200' and docs[y['id']]['received_quantity'] == '200'
        act(
            c,
            'delivery',
            409,
            paper='SPLIT-REWORK',
            sender='前道甲',
            rows=[row('REWORK-B', '衣', '2', line='99')],
        )
        submit(
            c,
            'RECEIPT',
            409,
            business_date='2026-08-09',
            item_code='F2-P',
            item_name='虚构产品',
            unit='只',
            process_state='车缝完成',
            quantity='2',
            source_no='SPLIT-REWORK',
            source_line='88',
            counterparty='前道甲',
        )
        # Nonproduction origin retained; cannot make a fictitious production link.
        n, _ = act(
            c,
            'delivery',
            paper='PURCHASE-PENDING',
            sender='采购甲',
            rows=[
                {
                    **line(),
                    'origin': 'PURCHASE',
                    'reported_quantity': '10',
                    'actual_quantity': '10',
                    'difference_reason': '',
                }
            ],
        )
        act(
            c,
            'attribution',
            409,
            original_id=n['data']['document_ids'][0],
            allocations=[{'release_id': a['id'], 'quantity': '10'}],
            evidence='无接入原接口',
            reason='禁止假挂',
        )
        login_as(c, 'supervisor')
        z = release(c, 'REWORK-C', part='头')
        one = send(z, 'C')
        login_as(c, 'keeper')
        # Only one send remains, conflicting order or specification still cannot auto-match.
        wrong, _ = act(
            c, 'delivery', paper='ONE-WRONG-ORDER', sender='前道甲', rows=[row('OTHER', '头', '200')]
        )
        assert snapshot(c)[1][wrong['data']['document_ids'][0]]['data']['receipt_class'] == 'REWORK_UNLINKED'
        wrong_spec, _ = act(
            c,
            'delivery',
            paper='ONE-WRONG-SPEC',
            sender='前道甲',
            rows=[row('REWORK-C', '头', '200', item_name='不同规格')],
        )
        assert (
            snapshot(c)[1][wrong_spec['data']['document_ids'][0]]['data']['receipt_class']
            == 'REWORK_UNLINKED'
        )
        pending, _ = act(
            c, 'delivery', paper='UNKNOWN-ORIGIN-PENDING', sender='前道甲', rows=[row('', '', '80')]
        )
        unlinked = pending['data']['document_ids'][0]
        before = snapshot(c)[0]
        assert snapshot(c)[1][unlinked]['data']['receipt_class'] == 'REWORK_UNLINKED'
        act(c, 'rework-link', original_id=unlinked, send_id=one['id'], reason='核对原始送修凭证确认')
        after, docs, _ = snapshot(c)
        assert (
            docs[one['id']]['received_quantity'] == '80'
            and docs[unlinked]['data']['receipt_class'] == 'REWORK_LINKED'
        )
        assert [(k, v['quantity']) for k, v in before.items()] == [
            (k, v['quantity']) for k, v in after.items()
        ]
        # Real receipts only: these 80 were returned from SEND-C, never fresh output for REWORK-A.
        login_as(c, 'supervisor')
        ledger = c.get(
            '/api/warehouse-operations/semi/closing/reconciliation', params={**F, 'month': '2026-08'}
        )
        assert ledger.status_code == 200, ledger.text
        actual = next(r for r in ledger.json()['reworks'] if r['voucher'].startswith('SEND-C'))
        assert (actual['sent'], actual['returned_normal'], actual['pending']) == ('200', '80', '120')
        assert [
            d['amount'] for d in actual['source_details'] if 'UNKNOWN-ORIGIN-PENDING' in d['voucher']
        ] == ['80']
        submit(
            c,
            'CORRECTION',
            409,
            original_id=one['id'],
            business_date='2026-08-10',
            reason='已有回仓，不可单独撤销送修',
        )
        submit(
            c,
            'CORRECTION',
            409,
            original_id=unlinked,
            business_date='2026-08-10',
            reason='回仓已有原送修关联',
        )
        response, _ = act(
            c,
            'attribution',
            409,
            original_id=unlinked,
            allocations=[{'release_id': a['id'], 'quantity': '80'}],
            evidence='同产品另一单',
            reason='不得把已匹配送修的回仓改挂到另一放产',
        )
        assert '原送修' in response['detail']
        restored, records, _ = snapshot(c)
        assert records[unlinked]['data']['release_id'] == z['id']
        assert records[one['id']]['received_quantity'] == '80'
        assert restored[unlinked]['quantity'] == '80'
        assert progress(c, a)['received'] == progress(c, z)['received'] == '200'
        from test_semi_batch4 import export as export_report, period

        def proof(report):
            book = export_report(c, 'reconciliation', version=report['version'])
            row = next(r for r in book['返修交接对账'].values if str(r[2]).startswith('SEND-C'))
            assert (row[8], row[9], row[10], row[12]) == (200, 80, 0, 120)

        proof(ledger.json())
        period(c, 'lock', confirmed=True, note='原单补关联只计一次')
        signed = c.get(
            '/api/warehouse-operations/semi/closing/reconciliation', params={**F, 'month': '2026-08'}
        ).json()
        assert signed['archive_status'] == 'ARCHIVED'
        proof(signed)
        save('repair01-rework.json', workspace(c, 'semi'))


def test_split_child_reassignment(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        a = release(c, 'SPLIT-1')
        b = release(c, 'SPLIT-2')
        d = release(c, 'SPLIT-3')
        login_as(c, 'keeper')
        out, _ = act(c, 'delivery', paper='SPLIT-PAPER', sender='前道甲', rows=[line()])
        root = out['data']['document_ids'][0]
        act(
            c,
            'attribution',
            original_id=root,
            allocations=[
                {'release_id': a['id'], 'quantity': '300'},
                {'release_id': b['id'], 'quantity': '520'},
            ],
            reason='实际两单',
            evidence='纸单两明细',
        )
        st, docs, pr = snapshot(c)
        child = next(
            r for r in docs.values() if r['kind'] == 'F2_SPLIT' and r['data']['release_id'] == a['id']
        )
        req, _ = act(
            c,
            'attribution',
            original_id=child['id'],
            allocations=[{'release_id': d['id'], 'quantity': '300'}],
            reason='子批错挂',
            evidence='原纸单与正确单',
        )
        assert req['data']['status'] == 'PENDING' and progress(c, a)['received'] == '300'
        login_as(c, 'supervisor')
        act(c, 'decision', original_id=req['id'], approve=True, reason='核对原分拆')
        assert (
            progress(c, d)['received'] == '300'
            and progress(c, a)['received'] == '0'
            and progress(c, b)['received'] == '520'
        )
        assert sum(Decimal(r['quantity']) for r in snapshot(c)[0].values()) == 820


def bill(c, day, party, rows, number, **kw):
    total = sum(
        (Decimal(x['supplier_amount']) for x in rows if x.get('supplier_amount') not in (None, '')),
        Decimal(0),
    )
    return command(
        c,
        'STATEMENT_CHECK',
        day=day,
        processor_id=party['id'],
        date_from='2026-08-01',
        date_to=day,
        source_no=number,
        supplier_total=str(total),
        statement_lines=rows,
        **kw,
    )[1]


def confirm_bill(c, b, day, status=200):
    return command(c, 'STATEMENT_CONFIRM', status=status, day=day, target_id=b['id'])[1]


def confirmed_external_bill(c, *, hold_other=False):
    login_as(c, 'supervisor')
    p = partner(c)
    command(
        c,
        'QUOTE',
        day='2026-08-01',
        processor_id=p['id'],
        item_code='FIX-O',
        process_state='待包装',
        unit='只',
        purpose='缝制',
        amount='2',
    )
    rel = release(c, 'FIX-REL', '800')
    raw = submit(
        c,
        'RECEIPT',
        business_date='2026-08-02',
        release_id=rel['id'],
        item_code='F2-P',
        item_name='虚构产品',
        process_state='车缝完成',
        unit='只',
        quantity='800',
    )

    def task(no, day):
        return submit(
            c,
            'TASK',
            business_date=day,
            source_no=no,
            source_line='1',
            source_version='V1',
            task_origin='EXTERNAL',
            semi_processor_id=p['id'],
            counterparty=p['name'],
            release_id=rel['id'],
            item_code='FIX-O',
            item_name='虚构同物',
            process_state='待包装',
            unit='只',
            quantity='500',
            purpose='缝制',
            due_date='2026-08-25',
            planned_inputs=[dict(item_code='F2-P', process_state='车缝完成', unit='只', quantity='500')],
        )

    old = task('WRONG-EXT', '2026-08-03')
    command(
        c,
        'QUOTE',
        day='2026-08-04',
        processor_id=p['id'],
        item_code='FIX-O',
        process_state='待包装',
        unit='只',
        purpose='缝制',
        amount='2.30',
    )
    new = task('RIGHT-EXT', '2026-08-04')
    sent = submit(
        c,
        'PROCESS_SEND',
        business_date='2026-08-05',
        task_id=old['id'],
        batch_id=raw['id'],
        quantity='500',
        counterparty=p['name'],
        source_no='ORIG-SEND',
    )
    a = arrive(c, old, '500', 'ORIG-ARR', day='2026-08-06')
    pt = point(c, old, sent, a, '500', '500', 'ORIG-POINT', day='2026-08-07')
    submit(
        c,
        'ISSUE',
        business_date='2026-08-08',
        batch_id=pt['id'],
        quantity='300',
        counterparty='车间乙',
        source_no='ORIG-USE',
    )
    command(
        c,
        'QUOTE',
        day='2026-08-01',
        processor_id=p['id'],
        item_code='OTHER-8500',
        process_state='待包装',
        unit='只',
        purpose='缝制',
        amount='340',
    )
    t, f = order(c, p, 'OTHER-EXT', code='OTHER-8500')
    ar = arrive(c, t, '25', 'OTHER-ARR')
    extra = point(c, t, f, ar, '25', '40', 'OTHER-POINT')
    command(c, 'CONFIRM', 409, target_id=pt['id'], day='2026-08-09')
    rows = [dict(id=pt['id'], supplier_amount='1000'), dict(id=extra['id'], supplier_amount='8500')]
    if hold_other:
        rows[1].update(disputed=True, reason='厂方另核')
    initial = bill(c, '2026-08-09', p, rows, 'BILL-9500')
    cf = confirm_bill(c, initial, '2026-08-09')
    assert view(c)['confirmed_payable'] == ('1000.00' if hold_other else '9500.00')
    return p, old, new, pt, sent, rows, initial, cf


def test_statement_correct_external_500_9650(monkeypatch):
    with make_client(monkeypatch) as c:
        p, old, new, pt, sent, rows, initial, cf = confirmed_external_bill(c)
        act(
            c,
            'outside-attribution',
            409,
            day='2026-08-10',
            original_id=pt['id'],
            target_task_id=new['id'],
            evidence='原交接注明目标单',
            reason='归属错',
        )
        command(c, 'UNCONFIRM', 409, day='2026-08-10', target_id=pt['id'])
        command(c, 'STATEMENT_REVOKE', 422, day='2026-08-10', target_id=cf['id'], unsettled_unpaid=True)
        command(
            c,
            'STATEMENT_REVOKE',
            day='2026-08-10',
            target_id=cf['id'],
            unsettled_unpaid=True,
            source_no='虚构财务未结未付核对',
        )
        assert view(c)['confirmed_payable'] == '0'
        before = snapshot(c)[0]
        login_as(c, 'keeper')
        req, _ = act(
            c,
            'outside-attribution',
            day='2026-08-11',
            original_id=pt['id'],
            target_task_id=new['id'],
            evidence='原交付和原料凭证',
            reason='实际委外目标',
        )
        assert 'new_amount' not in req['data']
        login_as(c, 'supervisor')
        assert view(c)['known_signed_amount'] == '9500.00'
        act(c, 'decision', day='2026-08-11', original_id=req['id'], approve=False, reason='资料补充')
        assert view(c)['known_signed_amount'] == '9500.00'
        login_as(c, 'keeper')
        req, _ = act(
            c,
            'outside-attribution',
            day='2026-08-11',
            original_id=pt['id'],
            target_task_id=new['id'],
            evidence='补齐实际委外和原料交接',
            reason='同生产同实物',
        )
        login_as(c, 'supervisor')
        act(c, 'decision', day='2026-08-12', original_id=req['id'], approve=True, reason='独立核对完整链')
        stock, docs, _ = snapshot(c)
        assert [(k, v['quantity']) for k, v in stock.items()] == [
            (k, v['quantity']) for k, v in before.items()
        ]
        assert (
            stock[pt['id']]['quantity'] == '200'
            and docs[old['id']]['received_quantity'] == '0'
            and docs[new['id']]['received_quantity'] == '500'
        )
        assert (
            docs[sent['id']]['data']['task_id'] == new['id']
            and docs[pt['id']]['data']['task_id'] == new['id']
        )
        actual = view(c)
        assert actual['known_signed_amount'] == '9650.00' and actual['confirmed_payable'] == '0'
        rows[0]['supplier_amount'] = '1150'
        revised = bill(c, '2026-08-13', p, rows, 'BILL-9650')
        confirm_bill(c, revised, '2026-08-13')
        final = view(c)
        assert final['confirmed_payable'] == '9650.00'
        assert next(x for x in final['statements'] if x['id'] == initial['id'])['status'] == 'REVOKED'
        save('repair01-whole-bill.json', final)
        export(c, BASE + '/fees/export', {**F, 'version': final['revision']}, 'repair01-whole-bill.xlsx')


def test_statement_dispute_total_rework_and_stock_value(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p = partner(c)
        command(
            c,
            'QUOTE',
            day='2026-08-01',
            processor_id=p['id'],
            item_code='FIX-OUT',
            process_state='待包装',
            unit='只',
            purpose='缝制',
            amount='2',
        )
        rel = release(c, 'FIX-VALUE', '1000')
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
        )
        t = submit(
            c,
            'TASK',
            business_date='2026-08-03',
            source_no='FIX-VALUE-OUT',
            source_line='1',
            source_version='V1',
            task_origin='EXTERNAL',
            semi_processor_id=p['id'],
            counterparty=p['name'],
            release_id=rel['id'],
            item_code='FIX-OUT',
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
            counterparty=p['name'],
        )
        a = arrive(c, t, '1010', 'FIX-ARR')
        x = point(c, t, f, a, '640', '640', 'FIX-640')
        req = payload(
            c,
            'PROCESS_RETURN',
            'semi',
            business_date='2026-08-07',
            task_id=t['id'],
            arrival_id=a['id'],
            original_id=f['id'],
            quantity='370',
            consumed_quantity='',
            source_no='FIX-370',
            counterparty=p['name'],
            processing_allocations=[dict(send_id=f['id'], consumed_quantity='360', output_quantity='370')],
        )
        y = post(c, req, 'semi')
        assert post(c, req, 'semi') == y
        r = view(c)
        assert r['known_signed_amount'] == '2000.00' and [a['billable_quantity'] for a in r['rows']] == [
            '640',
            '360',
        ]
        v = c.get(BASE + '/stock-value', params=F).json()
        assert v['known_value'] == '2020.00'
        export(
            c, BASE + '/stock-value/export', {**F, 'version': v['revision']}, 'repair01-stock-value2020.xlsx'
        )
        submit(c, 'CORRECTION', original_id=y['id'], business_date='2026-08-08')
        assert view(c)['known_signed_amount'] == '1280.00'
        assert [(r['kind'], r['billable_quantity']) for r in view(c)['rows']] == [
            ('NORMAL', '640'),
            ('NORMAL', '360'),
            ('REVERSAL', '-360'),
        ]
        y = point(c, t, f, a, '370', '360', 'FIX-370-AGAIN', day='2026-08-09')
        assert (
            view(c)['known_signed_amount'] == '2000.00'
            and c.get(BASE + '/stock-value', params=F).json()['known_value'] == '2020.00'
        )
        rs = submit(
            c,
            'REWORK_SEND',
            business_date='2026-08-10',
            batch_id=x['id'],
            quantity='3',
            counterparty=p['name'],
            source_no='REPAIR-3',
        )
        rr = submit(
            c,
            'REWORK_RETURN',
            business_date='2026-08-11',
            original_id=rs['id'],
            quantity='3',
            counterparty=p['name'],
            source_no='REPAIR-BACK',
        )
        assert view(c)['pending_count'] == 1
        assert c.get(BASE + '/stock-value', params=F).json()['known_value'] == '2020.00'
        command(c, 'PRICE', day='2026-08-12', target_id=rr['id'], amount='15')
        assert next(r for r in view(c)['rows'] if r['id'] == rr['id'])['amount'] == '15.00'
        # Partial complete bill: correct 1280, explicit discrepancy 720 versus 719; paid repair pending from supplier.
        rows = [
            dict(id=x['id'], supplier_amount='1280'),
            dict(id=y['id'], supplier_amount='719', disputed=True, reason='待核供应商差额'),
            dict(id=rr['id'], supplier_amount=None),
        ]
        b = bill(c, '2026-08-12', p, rows, 'FIX-BILL')
        confirm_bill(c, b, '2026-08-12')
        r = view(c)
        assert (
            r['confirmed_payable'] == '1280.00'
            and r['disputed_amount'] == '720.00'
            and r['undisputed_unconfirmed'] == '15.00'
        )
        login_as(c, 'keeper')
        assert c.get(BASE + '/stock-value', params=F).status_code == 403
        assert c.get(BASE + '/fees/check', params=F).status_code == 200
        save('repair01-statement-partial.json', r)


def test_statement_incomplete_difference_and_role_guard(monkeypatch):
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
            amount='2',
        )
        t, f = order(c, p, 'BILL-DIFF-A')
        a = arrive(c, t, '25', 'DIFF-A')
        x = point(c, t, f, a, '25', '40', 'DIFF-POINT-A')
        t2, f2 = order(c, p, 'BILL-DIFF-B')
        b = arrive(c, t2, '25', 'DIFF-B')
        y = point(c, t2, f2, b, '25', '40', 'DIFF-POINT-B')
        fields = dict(
            processor_id=p['id'],
            date_from='2026-08-01',
            date_to='2026-08-09',
            source_no='DIFF-PAPER',
            supplier_total='50',
        )
        command(
            c,
            'STATEMENT_CHECK',
            409,
            day='2026-08-09',
            statement_lines=[dict(id=x['id'], supplier_amount='50')],
            **fields,
        )
        command(
            c,
            'STATEMENT_CHECK',
            422,
            day='2026-08-09',
            statement_lines=[dict(id=x['id'], supplier_amount='49'), dict(id=y['id'], supplier_amount='50')],
            **fields,
        )
        billdata = bill(
            c,
            '2026-08-09',
            p,
            [dict(id=x['id'], supplier_amount='49'), dict(id=y['id'], supplier_amount=None)],
            'DIFF-PAPER',
        )
        confirm_bill(c, billdata, '2026-08-09', 409)
        assert view(c)['confirmed_payable'] == '0'
        good = bill(
            c,
            '2026-08-09',
            p,
            [dict(id=x['id'], supplier_amount='50'), dict(id=y['id'], supplier_amount='50')],
            'DIFF-RECHECK',
        )
        login_as(c, 'keeper')
        body = {
            **F,
            'request_id': str(uuid4()),
            'expected_revision': c.get(BASE + '/fees/check', params=F).json()['revision'],
            'business_date': '2026-08-09',
            'action': 'STATEMENT_CONFIRM',
            'target_id': good['id'],
            'reason': '无权限',
        }
        assert c.post(BASE + '/fees', json=body).status_code == 403
        login_as(c, 'other')
        assert c.post(BASE + '/fees', json=body).status_code == 403
        login_as(c, 'supervisor')
        cf = confirm_bill(c, good, '2026-08-09')
        assert view(c)['confirmed_payable'] == '100.00'
        command(
            c, 'STATEMENT_REVOKE', 422, day='2026-08-10', target_id=cf['id'], source_no='凭证但没有财务状态'
        )
        assert view(c)['confirmed_payable'] == '100.00'


def test_statement_dates_lock_and_stale_scope(monkeypatch):
    from test_semi_batch4 import period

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
            amount='2',
        )
        t, f = order(c, p, 'TIME-SCOPE')
        a = arrive(c, t, '25', 'TIME-ARR')
        x = point(c, t, f, a, '7', '12', 'TIME-POINT1')
        s = bill(c, '2026-08-08', p, [dict(id=x['id'], supplier_amount='14')], 'OLD-CHECK')
        confirm_bill(c, s, '2026-08-07', 409)
        y = point(c, t, f, a, '18', '28', 'TIME-POINT2', day='2026-08-07')
        confirm_bill(c, s, '2026-08-08', 409)
        s2 = bill(
            c,
            '2026-08-08',
            p,
            [dict(id=x['id'], supplier_amount='14'), dict(id=y['id'], supplier_amount='36')],
            'FINAL-CHECK',
        )
        cf = confirm_bill(c, s2, '2026-08-09')
        command(
            c,
            'STATEMENT_REVOKE',
            409,
            day='2026-08-08',
            target_id=cf['id'],
            source_no='虚构未结未付证明',
            unsettled_unpaid=True,
        )
        assert view(c)['confirmed_payable'] == '50.00'
        period(c, 'lock', confirmed=True, note='模拟月份正式签认')
        locked = view(c, month='2026-08')
        assert locked['archive_status'] == 'ARCHIVED' and locked['confirmed_payable'] == '50.00'
        command(
            c,
            'STATEMENT_REVOKE',
            409,
            day='2026-09-01',
            target_id=cf['id'],
            source_no='虚构未结未付证明',
            unsettled_unpaid=True,
        )
        assert view(c, month='2026-08') == locked


def test_repair_link_cannot_use_capacity_released_after_the_physical_return(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        rel = release(c, 'FIX-LIMIT')
        raw = submit(
            c,
            'RECEIPT',
            business_date='2026-08-02',
            release_id=rel['id'],
            item_code='F2-P',
            item_name='虚构产品',
            process_state='车缝完成',
            unit='只',
            quantity='10',
            source_no='RAW-LIMIT',
        )
        sent = submit(
            c,
            'REWORK_SEND',
            business_date='2026-08-03',
            batch_id=raw['id'],
            quantity='10',
            counterparty='前道甲',
            source_no='SEND-LIMIT',
        )
        first = submit(
            c,
            'REWORK_RETURN',
            business_date='2026-08-04',
            original_id=sent['id'],
            quantity='8',
            source_no='RETURN-8',
        )
        unlinked = {
            **line(),
            'production_no': '',
            'part': '',
            'reported_quantity': '3',
            'actual_quantity': '3',
            'difference_reason': '',
            'receipt_class': 'REWORK',
        }
        pending, _ = act(c, 'delivery', day='2026-08-05', paper='RETURN-3', sender='前道甲', rows=[unlinked])
        unmatched = pending['data']['document_ids'][0]
        submit(c, 'CORRECTION', original_id=first['id'], business_date='2026-08-06', reason='原凭证错误')
        # Today 10 appear available, but on the 5th only 2 could have been returned.
        error, _ = act(
            c,
            'rework-link',
            409,
            day='2026-08-07',
            original_id=unmatched,
            send_id=sent['id'],
            reason='复核原送修',
        )
        assert '在修待回量不足' in error['detail']
        stock, records, _ = snapshot(c)
        assert records[unmatched]['data']['receipt_class'] == 'REWORK_UNLINKED'
        assert stock[unmatched]['quantity'] == '3'
        assert records[sent['id']].get('received_quantity', '0') == '0'
