from io import BytesIO
from uuid import uuid4
from decimal import Decimal
from pathlib import Path
import base64, json, os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from semi_test_client import login_as, create_app
from semi_test_client import make_client
from test_semi_r4_fees import partner, command, arrive, point, view, BASE, F, order
from test_semi_rework_and_closures import submit, snapshot
from app.services.semi_supplier_bill import HEADERS


def make_sheet(number, total, rows):
    w = Workbook()
    s = w.active
    s.title = '虚构厂方原报'
    s.append(['账单号', number])
    s.append(['厂方总计', total])
    s.append(HEADERS)
    for row in rows:
        s.append(row)
    f = BytesIO()
    w.save(f)
    return f.getvalue()


def evidence(name, data):
    if os.environ.get('F2_EVIDENCE'):
        Path(os.environ['F2_EVIDENCE'], name).write_bytes(
            data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False, indent=2).encode()
        )


def exact(c, p, code='EXCEL-OUTPUT', day='2026-08-06'):
    command(
        c,
        'QUOTE',
        day='2026-08-01',
        processor_id=p['id'],
        item_code=code,
        process_state='待包装',
        unit='只',
        purpose='缝制',
        amount='2',
    )
    rel = submit(
        c,
        'SEMI_RELEASE',
        business_date='2026-08-01',
        source_no='EX-REL',
        production_no='EX-REL',
        item_code='EX-RAW',
        item_name='虚构原料',
        process_state='车缝完成',
        unit='只',
        quantity='1000',
        part='头',
    )
    raw = submit(
        c,
        'RECEIPT',
        business_date='2026-08-02',
        release_id=rel['id'],
        item_code='EX-RAW',
        item_name='虚构原料',
        process_state='车缝完成',
        unit='只',
        quantity='1000',
    )
    t = submit(
        c,
        'TASK',
        business_date='2026-08-03',
        source_no='000123',
        source_line='001',
        source_version='V1',
        task_origin='EXTERNAL',
        semi_processor_id=p['id'],
        counterparty=p['name'],
        release_id=rel['id'],
        item_code=code,
        item_name='虚构产物',
        process_state='待包装',
        unit='只',
        quantity='1000',
        purpose='缝制',
        due_date='2026-08-20',
        planned_inputs=[dict(item_code='EX-RAW', process_state='车缝完成', unit='只', quantity='1000')],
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
    a = arrive(c, t, '1010', 'EX-ARR')

    def pt(q, cons, no, day):
        return submit(
            c,
            'PROCESS_RETURN',
            business_date=day,
            task_id=t['id'],
            arrival_id=a['id'],
            original_id=f['id'],
            quantity=q,
            consumed_quantity='',
            source_no=no,
            source_line='001',
            counterparty=p['name'],
            processing_allocations=[dict(send_id=f['id'], consumed_quantity=cons, output_quantity=q)],
        )

    return pt('640', '640', '000640', day), pt('370', '360', '000370', '2026-08-07')


def original(r, p, amt):
    return ['huakang-c', p['code'], r['task_no'], r['source_no'], r['source_line'], r['business_date'], amt]


def upload(c, p, data, revision, status=200, **kw):
    form = dict(**F, processor_id=p['id'], date_from='2026-08-01', date_to='2026-08-08', revision=revision)
    form.update(kw)
    r = c.post(BASE + '/fees/supplier-preview', data=form, files={'file': ('supplier.xlsx', data)})
    assert r.status_code == status, r.text
    return r.json()


def body(p, report, preview, data):
    mapped = {r['id']: r['supplier_amount'] for r in preview['rows'] if r.get('id')}
    return dict(
        **F,
        request_id=str(uuid4()),
        expected_revision=report['revision'],
        action='STATEMENT_CHECK',
        business_date='2026-08-08',
        processor_id=p['id'],
        date_from='2026-08-01',
        date_to='2026-08-08',
        source_no=preview['source_no'],
        supplier_total=preview['supplier_total'],
        reason='虚构厂方原表核对',
        statement_lines=[
            dict(
                id=r['id'],
                supplier_amount=mapped.get(r['id']),
                disputed=r['disputed'],
                reason=r['dispute_reason'],
            )
            for r in report['rows']
            if not r['reversed']
            and not r['confirmed']
            and r['processor_id'] == p['id']
            and r['business_date'] <= '2026-08-08'
        ],
        supplier_import=dict(
            filename=preview['filename'],
            token=preview['token'],
            content_base64=base64.b64encode(data).decode(),
        ),
    )


def check_view(c):
    return c.get(BASE + '/fees/check', params=F).json()


def test_excel_1010_2020_2000_and_retry(monkeypatch):
    with make_client(monkeypatch) as c, TestClient(create_app()) as other:
        login_as(c, 'supervisor')
        p = partner(c)
        x, y = exact(c, p)
        orig = view(c)
        v = c.get(BASE + '/stock-value', params=F).json()
        assert [
            (r['quantity'], r['billable_quantity'], r['amount'], r['inventory_value']) for r in orig['rows']
        ] == [('640', '640', '1280.00', '1280.00'), ('370', '360', '720.00', '740.00')]
        assert v['known_value'] == '2020.00'
        data = make_sheet(
            '000090', 2000, [original(orig['rows'][0], p, 1280), original(orig['rows'][1], p, 720)]
        )
        evidence('原厂方2000.xlsx', data)
        rev = orig['revision']
        stock = snapshot(c)[0]
        login_as(c, 'keeper')
        login_as(other, 'supervisor')
        a = upload(c, p, data, rev)
        b = upload(other, p, data, rev)
        assert (
            a['can_save']
            and a['source_no'] == '000090'
            and [r['status'] for r in a['rows']] == ['MATCHED', 'MATCHED']
        )
        assert a['rows'][0]['source_no'] == '000640' and a['rows'][0]['source_line'] == '001'
        assert check_view(c)['revision'] == rev and snapshot(c)[0] == stock
        # Cancellation/reopen preview purely read-only, equal token same actor.
        assert upload(c, p, data, rev) == a
        evidence('正常预览.json', a)
        cmd = body(p, orig, a, data)
        other_cmd = body(p, orig, b, data)
        assert other.post(BASE + '/fees', json=cmd).status_code == 409  # different actor
        tamper = {
            **cmd,
            'request_id': str(uuid4()),
            'statement_lines': [
                dict(id=x['id'], supplier_amount='1279'),
                dict(id=y['id'], supplier_amount='721'),
            ],
        }
        assert c.post(BASE + '/fees', json=tamper).status_code == 422
        gate = Barrier(2)

        def send(args):
            cli, payload = args
            gate.wait(timeout=10)
            return cli.post(BASE + '/fees', json=payload)

        with ThreadPoolExecutor(max_workers=2) as pool:
            rs = list(pool.map(send, [(c, cmd), (other, other_cmd)]))
        assert sorted(r.status_code for r in rs) == [200, 409], [r.text for r in rs]
        idx = next(i for i, r in enumerate(rs) if r.status_code == 200)
        cli, payload = [(c, cmd), (other, other_cmd)][idx]
        saved = rs[idx].json()
        assert cli.post(BASE + '/fees', json=payload).json() == saved
        assert check_view(c)['confirmed_payable'] == '0'
        assert (
            c.post(
                BASE + '/fees',
                json={
                    **F,
                    'request_id': str(uuid4()),
                    'expected_revision': check_view(c)['revision'],
                    'action': 'STATEMENT_CONFIRM',
                    'business_date': '2026-08-08',
                    'target_id': saved['id'],
                    'reason': '无权',
                },
            ).status_code
            == 403
        )
        command(other, 'STATEMENT_CONFIRM', day='2026-08-08', target_id=saved['id'])
        final = view(other)
        assert final['confirmed_payable'] == '2000.00' and final['known_signed_amount'] == '2000.00'
        assert snapshot(other)[0] == stock
        assert final['statements'][0]['supplier_import']['sha256'] == a['sha256']
        assert 'content_base64' not in str(final) and 'content_base64' not in str(saved)
        original_file = c.get(BASE + '/fees/supplier-original', params={**F, 'statement_id': saved['id']})
        assert original_file.status_code == 200 and original_file.content == data
        evidence('重开原厂方文件.xlsx', original_file.content)
        template = c.get(BASE + '/fees/supplier-template', params=F)
        assert (
            template.status_code == 200
            and tuple(z.value for z in load_workbook(BytesIO(template.content)).active[3]) == HEADERS
        )
        evidence('空白模板.xlsx', template.content)
        login_as(c, 'other')
        assert (
            c.get(BASE + '/fees/supplier-original', params={**F, 'statement_id': saved['id']}).status_code
            == 403
        )
        login_as(c, 'keeper')
        for url, name in [
            ('/fees/export', '实际费用2000.xlsx'),
            ('/stock-value/export', '实际库存2020.xlsx'),
        ]:
            r = other.get(BASE + url, params={**F, 'version': final['revision']})
            assert r.status_code == 200, r.text
            evidence(name, r.content)
            if url.startswith('/fees'):
                ws = load_workbook(BytesIO(r.content))['厂方原报依据']
                assert (
                    ws['I2'].value == '000123'
                    and ws['J2'].value == '000640'
                    and ws['K2'].value == '001'
                    and ws['M2'].value == '1280'
                )
        evidence('确认后原账.json', final)
        assert 'supplier_import' not in str(view(other, task_id=orig['rows'][0]['task_id']))
        assert upload(c, p, data, final['revision'])['unresolved_count'] == 2


def test_excel_exceptions_scope_and_stale(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p = partner(c)
        t, f = order(c, p, 'UNPRICED')
        a = arrive(c, t, '25', 'UNP-ARR')
        point(c, t, f, a, '25', '40', 'UNP-POINT')
        _, _ = exact(c, p)
        r = view(c)
        u, x, y = r['rows']
        command(c, 'DISPUTE', day='2026-08-08', target_id=y['id'])
        r = view(c)
        valid = [original(u, p, 50), original(x, p, 1279), original(y, p, 720)]
        data = make_sheet(
            'EX-BAD',
            3898,
            [
                *valid,
                original(x, p, 1279),
                ['other', p['code'], *valid[0][2:]],
                ['huakang-c', 'OTHER', *valid[0][2:]],
                ['huakang-c', p['code'], 'MISSING', 'MISSING', '001', '2026-09-01', 50],
            ],
        )
        # mixed file shows every invalid original row, including amount still represented.
        rev = r['revision']
        login_as(c, 'keeper')
        bad = upload(c, p, data, rev)
        evidence('异常原表.xlsx', data)
        evidence('异常预览.json', bad)
        assert [z['status'] for z in bad['rows']] == [
            'UNPRICED',
            'DUPLICATE',
            'DISPUTED',
            'DUPLICATE',
            'WRONG_FACTORY',
            'WRONG_PROCESSOR',
            'OUT_OF_PERIOD',
        ]
        assert not bad['can_save'] and not bad['total_ok'] and bad['unresolved_count'] == 5
        assert check_view(c)['revision'] == rev
        fixed = make_sheet('EX-FIX', 2049, valid)
        good = upload(c, p, fixed, rev)
        assert good['can_save'] and [z['status'] for z in good['rows']] == [
            'UNPRICED',
            'DIFFERENCE',
            'DISPUTED',
        ]
        missing = upload(c, p, make_sheet('PART', 1279, [valid[1]]), rev)
        assert len(missing['missing']) == 2 and missing['can_save']
        body_old = body(p, r, good, fixed)

        bad_token = {
            **body_old,
            'request_id': str(uuid4()),
            'supplier_import': {**body_old['supplier_import'], 'token': '0' * 64},
        }
        assert c.post(BASE + '/fees', json=bad_token).status_code == 409
        login_as(c, 'other')
        upload(c, p, fixed, rev, 403)
        login_as(c, 'supervisor')
        command(c, 'RESOLVE_DISPUTE', day='2026-08-08', target_id=y['id'])
        login_as(c, 'keeper')
        assert c.post(BASE + '/fees', json=body_old).status_code == 409
        upload(c, p, fixed, rev, 409)
        fresh = upload(c, p, fixed, check_view(c)['revision'])
        assert fresh['rows'][2]['status'] == 'MATCHED'
        assert (
            upload(c, p, fixed, check_view(c)['revision'], date_to='2026-08-06')['rows'][2]['status']
            == 'OUT_OF_PERIOD'
        )
        assert check_view(c)['confirmed_payable'] == '0'

        # Same amount and unknown paper never match, even in the right period.
        wrong = list(valid[1])
        wrong[3] = 'UNKNOWN-PAPER'
        near = upload(c, p, make_sheet('WRONG', 1279, [wrong]), check_view(c)['revision'])
        assert near['rows'][0]['status'] == 'UNKNOWN' and not near['can_save']
        # Source cells stored numerically with explicit leading-zero formats are preserved.
        book = load_workbook(BytesIO(make_sheet('000007', 1279, [valid[1]])))
        sh = book.active
        sh['B1'] = 7
        sh['B1'].number_format = '000000'
        for cell, value, fmt in [('C4', 123, '000000'), ('D4', 640, '000000'), ('E4', 1, '000')]:
            sh[cell] = value
            sh[cell].number_format = fmt
        f = BytesIO()
        book.save(f)
        fmt = upload(c, p, f.getvalue(), check_view(c)['revision'])
        assert (
            fmt['source_no'] == '000007'
            and fmt['rows'][0]['source_no'] == '000640'
            and fmt['rows'][0]['source_line'] == '001'
            and fmt['rows'][0]['status'] == 'DIFFERENCE'
        )
        sh['B2'] = '=SUM(G4:G4)'
        f = BytesIO()
        book.save(f)
        upload(c, p, f.getvalue(), check_view(c)['revision'], 422)
        # Explicit dispute on difference, unresolved no-price retained, only matched row confirmed.
        current = check_view(c)
        cmd = body(p, current, fresh, fixed)
        for l in cmd['statement_lines']:
            if l['id'] == x['id']:
                l.update(disputed=True, reason='厂方1279应核1280，暂挂')
        saved = c.post(BASE + '/fees', json=cmd)
        assert saved.status_code == 200, saved.text
        login_as(c, 'supervisor')
        command(c, 'STATEMENT_CONFIRM', day='2026-08-08', target_id=saved.json()['id'])
        final = view(c)
        assert (
            final['confirmed_payable'] == '720.00'
            and final['pending_count'] == 1
            and final['disputed_amount'] == '1280.00'
        )
        assert next(z for z in final['rows'] if z['id'] == u['id'])['supplier_amount'] == '50.00'
        evidence('异常复核后部分确认.json', final)


def test_supplier_sheet_picks_up_only_the_uncollected_credit_outside_cutoff(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p = partner(c)
        command(
            c,
            'QUOTE',
            processor_id=p['id'],
            item_code='00099',
            unit='只',
            amount='4',
            purpose='缝制',
            process_state='待包装',
            day='2026-08-01',
        )
        t, sent = order(c, p, 'WW-263')
        first = arrive(c, t, '5', 'DC-263-A')
        point(c, t, sent, first, '5', '10', 'DS-263-A')
        command(
            c,
            'DEDUCTION',
            processor_id=p['id'],
            task_id=t['id'],
            day='2026-08-07',
            source_no='PC-263',
            amount='5.00',
            deduction_disposition='AGREED_UNCOLLECTED',
        )
        rest = arrive(c, t, '20', 'DC-263-B', day='2026-08-08')
        point(c, t, sent, rest, '20', '30', 'DS-263-B', day='2026-08-08')
        day = '2026-08-08'
        login_as(c, 'keeper')
        whole = check_view(c)
        previous = next(r for r in whole['rows'] if r['source_no'] == 'DS-263-A')
        q = {**F, 'processor_id': p['id'], 'date_from': day, 'date_to': day}
        current = c.get(BASE + '/fees/check', params=q).json()
        by_paper = {r['source_no']: r for r in current['rows']}
        assert set(by_paper) == {'DS-263-B', 'PC-263'}
        assert by_paper['PC-263']['carry_credit'] is True
        assert Decimal(current['known_signed_amount']) == Decimal('75')
        valid = [original(by_paper['DS-263-B'], p, 80), original(by_paper['PC-263'], p, -5)]
        wrong = make_sheet('R6-X', 95, [original(previous, p, 20), *valid])
        bad = upload(c, p, wrong, current['revision'], date_from=day)
        assert not bad['can_save'] and bad['rows'][0]['status'] == 'OUT_OF_PERIOD'
        # Staff use the printed factory name. Repeating it in the legacy format is still a duplicate.
        displayed = ['华康 C', *valid[0][1:]]
        repeated = make_sheet('R6-X', 155, [displayed, *valid])
        duplicate = upload(c, p, repeated, current['revision'], date_from=day)
        assert [r['status'] for r in duplicate['rows']][:2] == ['DUPLICATE', 'DUPLICATE']
        assert not duplicate['can_save']
        outside = make_sheet('R6-X', 75, [['华康 D', *valid[0][1:]], valid[1]])
        assert (
            upload(c, p, outside, current['revision'], date_from=day)['rows'][0]['status'] == 'WRONG_FACTORY'
        )
        data = make_sheet('R6-X', 75, [displayed, valid[1]])
        preview = upload(c, p, data, current['revision'], date_from=day)
        assert [r['status'] for r in preview['rows']] == ['MATCHED', 'MATCHED']
        assert preview['can_save'] and not preview['missing']
        cmd = {**body(p, current, preview, data), 'date_from': day}
        saved = c.post(BASE + '/fees', json=cmd)
        assert saved.status_code == 200, saved.text
        login_as(c, 'supervisor')
        command(c, 'STATEMENT_CONFIRM', target_id=saved.json()['id'], day=day)
        checked = view(c)
        assert Decimal(checked['confirmed_payable']) == Decimal('75')
        assert Decimal(checked['remaining_unconfirmed']) == Decimal('20')
        assert Decimal(checked['known_signed_amount']) == Decimal('95')
        assert not any(
            r.get('carry_credit') for r in view(c, processor_id=p['id'], date_from=day, date_to=day)['rows']
        )
        assert not upload(c, p, data, checked['revision'], date_from=day)['can_save']
