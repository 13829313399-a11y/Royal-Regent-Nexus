from uuid import uuid4
from decimal import Decimal
from io import BytesIO
from openpyxl import load_workbook
from semi_test_client import login_as
from semi_test_client import make_client
from test_warehouse_operations import workspace
from test_semi_rework_and_closures import submit
from test_semi_batch4 import period

BASE = '/api/warehouse-operations/semi'
F = {'factory_id': 'huakang-c'}


def view(c, status=200, **filters):
    r = c.get(BASE + '/fees', params={**F, **filters})
    assert r.status_code == status, r.text
    return r.json()


def checked_bill(c, target_id, day, *, only=True):
    # Intentional F2-R01 contract: full scope is explicitly declared, other
    # rows are unreported unless this synthetic supplier paper includes them.
    r = view(c)
    target = next(x for x in r['rows'] if x['id'] == target_id)
    active = [
        x
        for x in r['rows']
        if x['processor_id'] == target['processor_id']
        and not x['confirmed']
        and not x['reversed']
        and x['kind'] not in ('REVERSAL', 'DEDUCTION_REVERSAL')
        and x['business_date'] <= day
    ]
    rows = [
        dict(
            id=x['id'],
            supplier_amount=x['amount']
            if (x['id'] == target_id or not only) and x['amount'] is not None
            else None,
            disputed=x.get('disputed', False),
            reason=x.get('dispute_reason') or '',
        )
        for x in active
    ]
    body = {
        **F,
        'action': 'STATEMENT_CHECK',
        'request_id': str(uuid4()),
        'expected_revision': r['revision'],
        'business_date': day,
        'reason': '虚构完整供应商账单逐项核对',
        'processor_id': target['processor_id'],
        'date_from': min(x['business_date'] for x in active),
        'date_to': day,
        'source_no': 'SYN-BILL-' + uuid4().hex[:12],
        'supplier_total': str(
            sum((Decimal(x['supplier_amount']) for x in rows if x['supplier_amount'] is not None), Decimal(0))
        ),
        'statement_lines': rows,
    }
    response = c.post(BASE + '/fees', json=body)
    assert response.status_code == 200, response.text
    return response.json()['id']


def command(c, action, status=200, day='2026-08-05', **kw):
    if action == 'DEDUCTION' and status == 200:
        kw.setdefault('deduction_disposition', 'AGREED_UNCOLLECTED')
    if action == 'CONFIRM' and status == 200:
        # Preserve one targeted fee's original assertions, but now provide
        # the complete supplier bill scope and explicit matched evidence.
        original = kw.pop('target_id')
        kw.pop('task_id', None)
        kw['target_id'] = checked_bill(c, original, day)
        action = 'STATEMENT_CONFIRM'
    elif action == 'UNCONFIRM' and status == 200:
        original = kw.pop('target_id')
        line = next(x for x in view(c)['rows'] if x['id'] == original)
        kw.update(target_id=line['statement_confirm_id'], source_no='虚构未付未结凭证', unsettled_unpaid=True)
        action = 'STATEMENT_REVOKE'
    body = {
        **F,
        'action': action,
        'request_id': str(uuid4()),
        'expected_revision': view(c)['revision'],
        'business_date': day,
        'reason': '隔离凭证依据',
        **kw,
    }
    if action == 'UNCONFIRM':
        body['unsettled_unpaid'] = True
    r = c.post(BASE + '/fees', json=body)
    assert r.status_code == status, r.text
    return body, r.json()


def partner(c):
    r = c.post(
        BASE + '/master',
        json={
            **F,
            'request_id': str(uuid4()),
            'kind': 'PARTNER',
            'code': 'EXT-R4',
            'name': '虚构加工厂',
            'partner_type': 'EXTERNAL_PROCESSOR',
            'expected_revision': 0,
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


def order(c, p, number, code='00099'):
    plan = submit(
        c,
        'SEMI_RELEASE',
        business_date='2026-08-01',
        item_code='00017',
        item_name='虚构原料',
        unit='片',
        quantity='50',
        production_no=number,
        part='头',
        source_no='PLAN-' + number,
    )
    raw = submit(
        c,
        'RECEIPT',
        business_date='2026-08-02',
        release_id=plan['id'],
        item_code='00017',
        item_name='虚构原料',
        unit='片',
        quantity='50',
        source_no='RAW-' + number,
    )
    t = submit(
        c,
        'TASK',
        business_date='2026-08-03',
        source_no=number,
        source_line='001',
        source_version='V1',
        task_origin='EXTERNAL',
        semi_processor_id=p['id'],
        counterparty=p['name'],
        release_id=plan['id'],
        item_code=code,
        item_name='虚构产物',
        process_state='待包装',
        unit='只',
        quantity='25',
        purpose='缝制',
        due_date='2026-08-20',
        planned_inputs=[dict(item_code='00017', process_state='车缝完成', unit='片', quantity='40')],
    )
    f = submit(
        c,
        'PROCESS_SEND',
        business_date='2026-08-04',
        task_id=t['id'],
        batch_id=raw['id'],
        quantity='40',
        source_no='SEND-' + number,
        counterparty=p['name'],
    )
    return t, f


def arrive(c, t, q, paper, day='2026-08-05'):
    return submit(
        c,
        'PROCESS_ARRIVAL',
        business_date=day,
        task_id=t['id'],
        quantity=q,
        source_no=paper,
        counterparty=t['data']['counterparty'],
    )


def point(c, t, f, a, q, consumed, paper, day='2026-08-06'):
    return submit(
        c,
        'PROCESS_RETURN',
        business_date=day,
        task_id=t['id'],
        arrival_id=a['id'],
        original_id=f['id'],
        quantity=q,
        consumed_quantity='',
        source_no=paper,
        counterparty=t['data']['counterparty'],
        processing_allocations=[dict(send_id=f['id'], consumed_quantity=consumed, output_quantity=q)],
    )


def test_r4_quote_frozen_partial_receipt_and_permissions(monkeypatch):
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
            amount='2.5',
        )
        t, f = order(c, p, 'R4-FEE-01')
        # A new quote effective after the task must not reprice the original.
        command(
            c,
            'QUOTE',
            day='2026-08-04',
            processor_id=p['id'],
            item_code='00099',
            process_state='待包装',
            unit='只',
            purpose='缝制',
            amount='9',
        )
        a = arrive(c, t, '25', 'ARR-FEE-01')
        assert view(c)['rows'] == []
        first = point(c, t, f, a, '7', '12', 'POINT-FEE-01')
        point(c, t, f, a, '18', '28', 'POINT-FEE-02', day='2026-08-07')
        rows = view(c)['rows']
        assert [(r['quantity'], r['rate'], r['amount']) for r in rows] == [
            ('7', '2.5', '17.50'),
            ('18', '2.5', '45.00'),
        ]
        assert view(c)['known_signed_amount'] == '62.50'
        before = workspace(c, 'semi')
        body, confirmed = command(c, 'CONFIRM', target_id=first['id'], day='2026-08-07')
        assert c.post(BASE + '/fees', json=body).json() == confirmed
        assert view(c)['confirmed_payable'] == '17.50'
        assert workspace(c, 'semi')['stock'] == before['stock']
        submit(c, 'CORRECTION', 409, business_date='2026-08-08', original_id=first['id'])
        r = c.get(BASE + '/fees/export', params={**F, 'version': view(c)['revision']})
        assert r.status_code == 200
        ws = load_workbook(BytesIO(r.content)).active
        assert ws['G2'].value == '00099' and ws['K2'].value == 17.5 and ws['I2'].value == 7
        login_as(c, 'keeper')
        view(c, 403)
        assert c.post(BASE + '/fees', json={**body, 'request_id': str(uuid4())}).status_code == 403
        assert c.get(BASE + '/fees/export', params={**F, 'version': 0}).status_code == 403
        login_as(c, 'other')
        view(c, 403)
        login_as(c, 'supervisor')
        command(c, 'UNCONFIRM', target_id=first['id'], day='2026-08-08')
        assert view(c)['confirmed_payable'] == '0'


def test_r4_missing_price_explicit_free_compensation_and_locked_guard(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p = partner(c)
        t, f = order(c, p, 'R4-FEE-02')
        a = arrive(c, t, '7', 'ARR-FEE-02')
        r = point(c, t, f, a, '7', '12', 'POINT-FEE-03')
        assert view(c)['rows'][0]['amount'] is None and view(c)['pending_count'] == 1
        command(c, 'CONFIRM', 409, target_id=r['id'], day='2026-08-07')
        command(c, 'PRICE', 422, target_id=r['id'], amount='0', day='2026-08-07')
        body, price = command(c, 'PRICE', target_id=r['id'], amount='0', free=True, day='2026-08-07')
        assert c.post(BASE + '/fees', json=body).json() == price
        assert view(c)['rows'][0]['amount'] == '0.00' and view(c)['pending_count'] == 0
        command(c, 'PRICE', 409, target_id=r['id'], amount='2', day='2026-08-07')
        command(c, 'CONFIRM', target_id=r['id'], day='2026-08-07')
        _, deduct = command(
            c, 'DEDUCTION', task_id=t['id'], source_no='CLAIM-01', amount='7', day='2026-08-07'
        )
        assert view(c)['known_signed_amount'] == '-7.00'
        command(c, 'VOID_DEDUCTION', target_id=deduct['id'], day='2026-08-08')
        assert view(c)['known_signed_amount'] == '0.00'
        from test_semi_f3_month import save

        raw = c.get(BASE + '/fees/export', params={**F, 'version': view(c)['revision']})
        assert raw.status_code == 200
        labels = [
            (r[10].value, r[21].value)
            for r in load_workbook(BytesIO(raw.content)).active.iter_rows(min_row=2)
        ]
        assert (-7, '独立赔偿扣款') in labels and (7, '赔偿作废反向') in labels
        save('R01-抵扣与反向原表.xlsx', raw.content)
        # Actual quantity changes are independent of fee commands; lock protects prior fee evidence.
        period(c, 'lock', confirmed=True, note='核对模拟数量')
        command(c, 'UNCONFIRM', 409, target_id=r['id'], day='2026-09-01')
        assert view(c)['rows'][0]['confirmed']


def test_fee_signed_original_survives_new_period_and_relock(monkeypatch):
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
            amount='2.5',
        )
        t, f = order(c, p, 'R4-FEE-V1')
        a = arrive(c, t, '25', 'ARR-FEE-V1')
        pt = point(c, t, f, a, '7', '12', 'POINT-V1')
        command(c, 'CONFIRM', target_id=pt['id'], day='2026-08-07')
        v1 = period(c, 'lock', confirmed=True, note='锁8月原件')['archive_version']
        report = view(c, month='2026-08', archive_version=v1)
        assert report['archive_status'] == 'ARCHIVED' and report['known_signed_amount'] == '17.50'
        params = {**F, 'month': '2026-08', 'archive_version': v1, 'version': report['revision']}
        before = c.get(BASE + '/fees/export', params=params)
        assert before.status_code == 200
        point(c, t, f, a, '18', '28', 'POINT-V2', day='2026-09-01')
        assert view(c, month='2026-08')['known_signed_amount'] == '17.50'
        assert c.get(BASE + '/fees/export', params=params).content == before.content
        period(c, 'unlock', reason='独立演练重签')
        _, d = command(c, 'DEDUCTION', task_id=t['id'], source_no='CLAIM-LOCK', amount='2', day='2026-08-09')
        v2 = period(c, 'lock', confirmed=True, note='第二版')['archive_version']
        assert v1 != v2 and view(c, month='2026-08', archive_version=v2)['known_signed_amount'] == '15.50'
        assert c.get(BASE + '/fees/export', params=params).content == before.content
        assert not view(c, month='2026-08', archive_version=v1)['archive_current']
        login_as(c, 'keeper')
        assert c.get(BASE + '/fees/export', params=params).status_code == 403


def test_r4_free_rework_and_fee_date_order(monkeypatch):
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
            amount='2.5',
        )
        t, f = order(c, p, 'R4-REPAIR')
        a = arrive(c, t, '7', 'ARR-REPAIR')
        point_receipt = point(c, t, f, a, '7', '12', 'POINT-REPAIR')
        # Original fee is for actual point-in, not QC-qualified output.
        assert view(c)['rows'][0]['quality_status'] == 'PENDING_INSPECTION'
        assert view(c)['rows'][0]['pricing_basis'] == '按实际点收（待检不等于合格）'
        sent = submit(
            c,
            'REWORK_SEND',
            batch_id=point_receipt['id'],
            source_no='RW-SEND',
            business_date='2026-08-07',
            quantity='2',
            counterparty=p['name'],
        )
        returned = submit(
            c,
            'REWORK_RETURN',
            original_id=sent['id'],
            source_no='RW-RETURN',
            business_date='2026-08-08',
            quantity='2',
            counterparty=p['name'],
        )
        rows = view(c)['rows']
        assert rows[1]['kind'] == 'REWORK' and rows[1]['amount'] is None
        before = workspace(c, 'semi')['stock']
        command(c, 'FREE_REWORK', 422, target_id=returned['id'], amount='0', day='2026-08-08')
        body, res = command(
            c, 'FREE_REWORK', target_id=returned['id'], amount='0', free=True, day='2026-08-10'
        )
        assert c.post(BASE + '/fees', json=body).json() == res
        assert view(c)['known_signed_amount'] == '17.50' and view(c)['pending_count'] == 0
        assert workspace(c, 'semi')['stock'] == before
        command(c, 'CONFIRM', 409, target_id=returned['id'], day='2026-08-09')
        command(c, 'CONFIRM', target_id=returned['id'], day='2026-08-11')
        command(c, 'UNCONFIRM', 409, target_id=returned['id'], day='2026-08-10')
        command(c, 'UNCONFIRM', target_id=returned['id'], day='2026-08-12')
        submit(c, 'CORRECTION', original_id=returned['id'], source_no='RW-CORR', business_date='2026-08-13')
        data = view(c)
        assert data['known_signed_amount'] == '17.50' and data['pending_count'] == 0
        assert any(r['kind'] == 'REVERSAL' and r['amount'] == '0.00' for r in data['rows'])


def test_r4_fee_correction_and_stale_month_review(monkeypatch):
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
            amount='2.5',
        )
        t, f = order(c, p, 'R4-FEE-CORR')
        a = arrive(c, t, '7', 'ARR-CORR')
        r = point(c, t, f, a, '7', '12', 'POINT-CORR')
        read = c.get(BASE + '/closing/records', params={**F, 'month': '2026-08'}).json()[
            'verification_version'
        ]
        command(c, 'CONFIRM', target_id=r['id'], day='2026-08-07')
        stale = c.post(
            BASE + '/closing/lock',
            json={
                **F,
                'request_id': str(uuid4()),
                'month': '2026-08',
                'confirmed': True,
                'note': '原核对已过期',
                'expected_version': read,
            },
        )
        assert stale.status_code == 409
        reject = submit(
            c, 'CORRECTION', 409, original_id=r['id'], source_no='CORR-REJECT', business_date='2026-08-08'
        )
        assert '已确认加工应付' in reject['detail']
        command(c, 'UNCONFIRM', target_id=r['id'], day='2026-08-08')
        submit(c, 'CORRECTION', original_id=r['id'], source_no='CORR-OK', business_date='2026-08-09')
        rows = view(c)['rows']
        assert [r['amount'] for r in rows] == ['17.50', '-17.50']
        assert view(c)['known_signed_amount'] == '0.00'
        raw = c.get(BASE + '/fees/export', params={**F, 'version': view(c)['revision']})
        assert raw.status_code == 200
        from test_semi_f3_month import save

        book = load_workbook(BytesIO(raw.content)).active
        assert book['V2'].value == '原单位计价' and book['V3'].value == '原单位计价冲销反向'
        save('R01-正常单价与冲销原表.xlsx', raw.content)
        assert book['F2'].value == '实际点收加工费' and book['F3'].value == '原点收/返修冲销'
        assert book['L2'].value == '原单已冲销 / 作废' and book['L3'].value == '已冲销反向'
        t2, f2 = order(c, p, 'R4-NOPRICE-CORR', code='00098')
        a2 = arrive(c, t2, '7', 'ARR-NOPRICE')
        r2 = point(c, t2, f2, a2, '7', '12', 'POINT-NOPRICE')
        submit(c, 'CORRECTION', original_id=r2['id'], source_no='CORR-NOPRICE', business_date='2026-08-08')
        assert view(c)['pending_count'] == 0
        assert all(r['amount'] is None for r in view(c)['rows'] if r['task_id'] == t2['id'])
        command(c, 'CONFIRM', 422, target_id=r2['id'], day='2026-08-09')


def test_r4_positive_price_supplement_retry_and_amount(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p = partner(c)
        t, f = order(c, p, 'R4-POSITIVE-PRICE')
        a = arrive(c, t, '7', 'ARR-SUPP')
        r = point(c, t, f, a, '7', '12', 'POINT-SUPP')
        stock = workspace(c, 'semi')['stock']
        assert view(c)['pending_count'] == 1 and view(c)['rows'][0]['amount'] is None
        body, supp = command(c, 'PRICE', target_id=r['id'], amount='3', free=False, day='2026-08-07')
        assert c.post(BASE + '/fees', json=body).json() == supp
        assert view(c)['rows'][0]['amount'] == '21.00'
        assert view(c)['pending_count'] == 0 and len(view(c)['rows']) == 1
        assert workspace(c, 'semi')['stock'] == stock
        command(c, 'PRICE', 409, target_id=r['id'], amount='4', day='2026-08-08')


def test_r4_real_overlapping_same_fee_confirmation_is_once(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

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
            amount='2.5',
        )
        t, f = order(c, p, 'R4-FEE-OVERLAP')
        a = arrive(c, t, '7', 'ARR-OVERLAP')
        r = point(c, t, f, a, '7', '12', 'POINT-OVERLAP')
        bill = checked_bill(c, r['id'], '2026-08-07')
        body = {
            **F,
            'action': 'STATEMENT_CONFIRM',
            'request_id': str(uuid4()),
            'expected_revision': view(c)['revision'],
            'business_date': '2026-08-07',
            'target_id': bill,
            'reason': '虚构并发确认',
        }
        barrier = Barrier(2)

        def write():
            barrier.wait(timeout=5)
            return c.post(BASE + '/fees', json=body)

        with ThreadPoolExecutor(max_workers=2) as pool:
            fs = [pool.submit(write) for _ in range(2)]
            results = [f.result(timeout=15) for f in fs]
        assert [r.status_code for r in results] == [200, 200]
        assert results[0].json()['id'] == results[1].json()['id']
        report = view(c)
        assert report['confirmed_payable'] == '17.50'
        assert len([e for e in report['events'] if e['kind'] == 'SEMI_FEE_STATEMENT_CONFIRM']) == 1


def test_fee_type_labels_do_not_confuse_opening_rework_or_credit():
    from app.services.semi_fees import pricing_type_label

    cases = [
        ('OPENING_FEE', True, None, '1200', '期初原报总额'),
        ('OPENING_FEE', True, None, None, '期初待财务核实'),
        ('NORMAL', False, '2', '12', '原单位计价'),
        ('REWORK', True, '123', '123', '本次返修总额'),
        ('REWORK', False, None, None, '返修费用待核'),
        ('DEDUCTION', False, None, '-7', '独立赔偿扣款'),
        ('DEDUCTION_REVERSAL', False, None, '7', '赔偿作废反向'),
        ('REVERSAL', True, '123', '-123', '返修总额冲销反向'),
        ('REVERSAL', False, '2', '-12', '原单位计价冲销反向'),
    ]
    for kind, total, rate, amount, expected in cases:
        assert (
            pricing_type_label(dict(kind=kind, fee_total_basis=total, rate=rate, amount=amount)) == expected
        )

    assert (
        pricing_type_label(dict(kind='REWORK', free=True, fee_total_basis=False, rate='0', amount='0'))
        == '明确免费返修'
    )
    assert (
        pricing_type_label(dict(kind='REVERSAL', free=True, fee_total_basis=False, rate='0', amount='0'))
        == '原免费费用冲销反向'
    )
