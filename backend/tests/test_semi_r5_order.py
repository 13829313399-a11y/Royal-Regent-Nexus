"""R5 synthetic order: separate source units, physical movements and output-only shortfall."""

from decimal import Decimal
from uuid import uuid4
from test_semi_batch3 import content, template, upload
from semi_test_client import login_as
from semi_test_client import make_client
from test_semi_rework_and_closures import submit, snapshot
from test_semi_r4_fees import partner, command, arrive, point, view

CODE = 'W01-RAW'
DAY = '2026-08-09'


def sums(c, task, raw_code=CODE):
    stock, docs, _ = snapshot(c)
    ids = [
        r['id']
        for r in docs.values()
        if r['kind'] == 'PROCESS_SEND' and r['data']['task_id'] == task['id'] and not r.get('reversed')
    ]
    raw = sum(
        Decimal(r['quantity'])
        for r in stock.values()
        if r['item_code'] == raw_code
        and r['unit'] == '片'
        and r.get('release_id') == task['data']['release_id']
    )
    outside = sum(
        (
            Decimal(docs[k]['data']['quantity'])
            - Decimal(docs[k]['consumed_quantity'])
            - Decimal(docs[k].get('raw_returned_quantity', '0'))
        )
        for k in ids
    )
    pending = sum(Decimal(docs[k]['input_pending_quantity']) for k in ids)
    t = docs[task['id']]
    return (
        raw,
        outside,
        pending,
        Decimal(t['received_quantity']),
        Decimal(t['pending_output_quantity']),
        Decimal(t['settled_output_difference']),
    )


def setup(c, priced=False):
    p = partner(c)
    plan = submit(
        c,
        'SEMI_RELEASE',
        business_date='2026-08-01',
        item_code=CODE,
        item_name='虚构原料',
        unit='片',
        quantity='60',
        production_no='R5-W01-P',
        part='头',
        source_no='R5-W01-PLAN',
    )
    raw_content = content(
        template(c),
        [
            [
                '001',
                CODE,
                '虚构原料',
                '车缝完成',
                '片',
                '半成品一仓',
                'A01',
                'R5-W01-LOT',
                '60',
                '正常库存',
                'R5-W01-P',
                '头',
            ]
        ],
    )
    forms = {'cutoff_date': '2026-08-02', 'source_no': 'R5-W01-RAW'}
    review = upload(c, 'preview', raw_content, **forms)
    assert review['error_count'] == 0 and review['new_count'] == 1, review
    receipt = upload(
        c, 'import', raw_content, **forms, request_id=str(uuid4()), confirmed='true', token=review['token']
    )
    stock, docs, _ = snapshot(c)
    raw = next(r for r in docs.values() if r['kind'] == 'OPENING' and r['data']['source_no'] == 'R5-W01-RAW')
    assert stock[raw['id']]['opening_quantity'] == '60' and stock[raw['id']]['inbound_quantity'] == '0'
    assert receipt['new_count'] == 1
    submit(
        c,
        'RELEASE_LINK',
        business_date='2026-08-02',
        original_id=raw['id'],
        release_id=plan['id'],
        reason='期初原表同生产单及部位',
    )
    assert upload(c, 'preview', raw_content, **forms)['skip_count'] == 1
    if priced:
        command(
            c,
            'QUOTE',
            day='2026-08-02',
            processor_id=p['id'],
            item_code='W01-FIN',
            process_state='待包装',
            unit='只',
            purpose='缝制',
            amount='2.35',
        )
    t = submit(
        c,
        'TASK',
        business_date='2026-08-03',
        source_no='R5-W01',
        source_line='001',
        source_version='V1',
        task_origin='EXTERNAL',
        semi_processor_id=p['id'],
        counterparty=p['name'],
        release_id=plan['id'],
        item_code='W01-FIN',
        item_name='虚构产物',
        process_state='待包装',
        unit='只',
        quantity='25',
        purpose='缝制',
        due_date='2026-08-25',
        planned_inputs=[dict(item_code=CODE, process_state='车缝完成', unit='片', quantity='45')],
    )
    one = submit(
        c,
        'PROCESS_SEND',
        business_date='2026-08-04',
        task_id=t['id'],
        counterparty=p['name'],
        batch_id=raw['id'],
        quantity='30',
        source_no='R5-W01-S01',
        source_line='01',
    )
    two = submit(
        c,
        'PROCESS_SEND',
        business_date='2026-08-04',
        task_id=t['id'],
        counterparty=p['name'],
        batch_id=raw['id'],
        quantity='10',
        source_no='R5-W01-S02',
        source_line='02',
    )
    a = arrive(c, t, '7', 'R5-W01-A01')
    r = point(c, t, one, a, '7', '12', 'R5-W01-R01')
    submit(
        c, 'RETURN', original_id=one['id'], quantity='3', business_date='2026-08-07', source_no='R5-W01-RT01'
    )
    return p, t, raw, one, two, r


def test_r5_output_only_close_preserves_physical_and_input_followup(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p, t, raw, one, two, r = setup(c)
        assert sums(c, t) == (23, 25, 25, 7, 18, 0)
        before = snapshot(c)
        submit(c, 'RETURN', 409, original_id=two['id'], quantity='11', business_date='2026-08-08')
        assert snapshot(c) == before
        closed = submit(
            c,
            'TASK_CLOSE',
            original_id=t['id'],
            confirmed=True,
            business_date=DAY,
            source_no='R5-W01-OUT-CLOSE',
            reason='仅接受少回产出，不豁免投入追收',
            processing_close_scope='OUTPUT_ONLY',
        )
        assert sums(c, t) == (23, 25, 25, 7, 0, 18)
        assert closed['data']['settled_input_differences'] == []
        ledger = c.get(
            '/api/warehouse-operations/semi/closing/reconciliation',
            params={'factory_id': 'huakang-c', 'month': '2026-08'},
        )
        assert ledger.status_code == 200, ledger.text
        r5 = next(x for x in ledger.json()['tasks'] if x['voucher'] == 'R5-W01 / 001')
        assert r5['inputs'][0]['pending'] == '25' and r5['inputs'][0]['settled_difference'] == '0'
        assert r5['settled_output_difference'] == '18'
        state = snapshot(c)
        submit(
            c,
            'PROCESS_SEND',
            409,
            business_date=DAY,
            task_id=t['id'],
            counterparty=p['name'],
            batch_id=raw['id'],
            quantity='5',
        )
        assert snapshot(c) == state
        submit(
            c,
            'CORRECTION',
            original_id=closed['id'],
            business_date='2026-08-10',
            source_no='R5-W01-REOPEN',
            reason='撤回原少回结单',
        )
        assert sums(c, t) == (23, 25, 25, 7, 18, 0)
        three = submit(
            c,
            'PROCESS_SEND',
            business_date='2026-08-11',
            task_id=t['id'],
            counterparty=p['name'],
            batch_id=raw['id'],
            quantity='5',
            source_no='R5-W01-S03',
        )
        assert sums(c, t) == (18, 30, 30, 7, 18, 0)
        for send, qty in [(one, '15'), (two, '10'), (three, '5')]:
            submit(
                c,
                'RETURN',
                original_id=send['id'],
                quantity=qty,
                business_date='2026-08-12',
                source_no='R5-W01-FINAL-' + send['data']['source_no'],
            )
        assert sums(c, t) == (48, 0, 0, 7, 18, 0)


def visible_business_values(text):
    # 10:24:12.351000 and 10:24:16.450000 contain the exact strings used by
    # the non-disclosure test. Only remove complete ISO time values, never
    # partial matches such as amounts embedded in a note.
    import re

    return re.sub(
        r'"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{1,6}(?:Z|[+-]\d{2}:\d{2})?"',
        '""',
        text,
    )


def test_time_fraction_is_not_a_price_but_numeric_and_inline_amounts_are_detected():
    time_fields = '{"a":"2026-08-12T10:24:12.351000+08:00","b":"2026-08-12T10:24:16.450000Z"}'
    values = visible_business_values(time_fields)
    assert '2.35' not in values and '16.45' not in values
    for payload in ('{"price":2.35}', '{"note":"报价 2.35"}', '{"amount":"2.35"}'):
        assert '2.35' in visible_business_values(payload)
    assert '16.45' in visible_business_values('{"lines":[{"amount":"16.45"}]}')


def test_r5_split_fee_free_repair_no_leak_and_wrong_order(monkeypatch):
    from io import BytesIO
    from openpyxl import load_workbook

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p, t, raw, one, two, first = setup(c, priced=True)
        first_detail = view(c, task_id=t['id'])
        assert [(r['quantity'], r['amount'], r['quality_status']) for r in first_detail['rows']] == [
            ('7', '16.45', 'PENDING_INSPECTION')
        ]
        command(
            c,
            'QUOTE',
            day='2026-08-08',
            processor_id=p['id'],
            item_code='W01-FIN',
            process_state='待包装',
            unit='只',
            purpose='缝制',
            amount='9',
        )
        a = arrive(c, t, '3', 'R5-W01-A02', day='2026-08-08')
        # Other release with same product/state/unit and source warehouse.
        plan2 = submit(
            c,
            'SEMI_RELEASE',
            business_date='2026-08-01',
            item_code=CODE,
            item_name='虚构原料',
            unit='片',
            quantity='5',
            production_no='R5-W02-P',
            part='头',
            source_no='R5-W02-PLAN',
        )
        other = submit(
            c,
            'RECEIPT',
            business_date='2026-08-02',
            release_id=plan2['id'],
            item_code=CODE,
            item_name='虚构原料',
            unit='片',
            quantity='5',
            source_no='R5-W02-RAW',
        )
        before = snapshot(c)
        assert (
            '放产明细不一致'
            in submit(
                c,
                'PROCESS_SEND',
                422,
                business_date=DAY,
                task_id=t['id'],
                counterparty=p['name'],
                batch_id=other['id'],
                quantity='1',
            )['detail']
        )
        assert snapshot(c) == before
        point(c, t, two, a, '3', '4', 'R5-W01-R02', day=DAY)
        assert sums(c, t, raw_code=CODE) == (23, 21, 21, 10, 15, 0)
        r = submit(
            c,
            'REWORK_SEND',
            batch_id=first['id'],
            source_no='R5-W01-REPAIR-OUT',
            business_date='2026-08-10',
            quantity='2',
            counterparty=p['name'],
        )
        rr = submit(
            c,
            'REWORK_RETURN',
            original_id=r['id'],
            source_no='R5-W01-REPAIR-IN',
            business_date='2026-08-11',
            quantity='2',
            counterparty=p['name'],
        )
        command(c, 'FREE_REWORK', target_id=rr['id'], amount='0', free=True, day='2026-08-11')
        report = view(c, task_id=t['id'])
        assert [(r['quantity'], r['rate'], r['amount']) for r in report['rows']] == [
            ('7', '2.35', '16.45'),
            ('3', '2.35', '7.05'),
            ('2', '0', '0.00'),
        ]
        assert report['processing_amount'] == '23.50' and Decimal('30') - Decimal(
            report['processing_amount']
        ) == Decimal('6.50')
        command(c, 'CONFIRM', target_id=first['id'], day='2026-08-12')
        assert view(c, task_id=t['id'])['confirmed_payable'] == '16.45'
        command(c, 'UNCONFIRM', target_id=first['id'], day='2026-08-13')
        assert Decimal(view(c, task_id=t['id'])['confirmed_payable']) == 0
        _, claim = command(
            c, 'DEDUCTION', task_id=t['id'], amount='2.50', source_no='R5-W01-CLAIM', day='2026-08-13'
        )
        assert view(c, task_id=t['id'])['known_signed_amount'] == '21.00'
        command(c, 'VOID_DEDUCTION', target_id=claim['id'], day='2026-08-14')
        fees = view(c, task_id=t['id'])
        assert fees['known_signed_amount'] == '23.50'
        params = {'factory_id': 'huakang-c', 'task_id': t['id'], 'version': fees['revision']}
        endpoint = '/api/warehouse-operations/semi/fees'
        workbook = c.get(endpoint + '/export', params=params)
        assert workbook.status_code == 200, workbook.text
        sheet = load_workbook(BytesIO(workbook.content)).active
        assert [sheet[f'K{i}'].value for i in range(2, 7)] == [16.45, 7.05, 0, -2.5, 2.5]
        for role in ('keeper', 'readonly', 'other'):
            login_as(c, role)
            assert c.get(endpoint, params={'factory_id': 'huakang-c', 'task_id': t['id']}).status_code == 403
            assert c.get(endpoint + '/export', params=params).status_code == 403
            raw_report = c.get('/api/warehouse-operations/semi', params={'factory_id': 'huakang-c'})
            if role == 'other':
                assert raw_report.status_code == 403
            else:
                assert raw_report.status_code == 200
                assert 'quote_id' not in raw_report.text
                visible = visible_business_values(raw_report.text)
                assert '16.45' not in visible
                assert '2.35' not in visible


def test_r5_output_closure_does_not_block_actual_raw_return(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p, t, raw, one, two, r = setup(c)
        submit(
            c,
            'TASK_CLOSE',
            original_id=t['id'],
            confirmed=True,
            business_date=DAY,
            reason='仅结产出差',
            processing_close_scope='OUTPUT_ONLY',
        )
        submit(
            c,
            'RETURN',
            original_id=two['id'],
            quantity='2',
            business_date='2026-08-10',
            source_no='R5-W01-RT02',
        )
        assert sums(c, t) == (25, 23, 23, 7, 0, 18)


def test_r5_reference_lookup_and_no_guess_opening_ownership(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        setup(c)
        # A second opening line retains its independently stated production ownership.
        b = content(
            template(c),
            [
                [
                    '002',
                    CODE,
                    '虚构原料',
                    '车缝完成',
                    '片',
                    '半成品一仓',
                    'A02',
                    'UNBOUND-LOT',
                    '3',
                    '正常库存',
                    'OTHER-P',
                    '身',
                ]
            ],
        )
        forms = {'cutoff_date': '2026-08-02', 'source_no': 'R5-OTHER-OPEN'}
        review = upload(c, 'preview', b, **forms)
        upload(c, 'import', b, **forms, request_id=str(uuid4()), confirmed='true', token=review['token'])
        _, docs, _ = snapshot(c)
        unmatched = next(v for v in docs.values() if v['data'].get('source_no') == 'R5-OTHER-OPEN')
        release = next(v for v in docs.values() if v['kind'] == 'SEMI_RELEASE')
        before = snapshot(c)
        rejected = submit(
            c,
            'RELEASE_LINK',
            409,
            original_id=unmatched['id'],
            release_id=release['id'],
            business_date='2026-08-04',
            reason='非同单负对照',
        )
        assert (
            '不同生产单归属' in rejected['detail']['message']
            and rejected['detail']['related'][0]['id'] == unmatched['id']
            and before == snapshot(c)
        )
        params = {
            'factory_id': 'huakang-c',
            'sequence': unmatched['sequence'],
            'kind': 'OPENING',
            'day': '2026-08-02',
        }
        endpoint = '/api/warehouse-operations/semi/document-reference'
        assert c.get(endpoint, params=params).json() == {'id': unmatched['id']}
        assert c.get(endpoint, params={**params, 'day': '2026-08-03'}).status_code == 404
        login_as(c, 'other')
        assert c.get(endpoint, params=params).status_code == 403


def test_r5_explicit_scope_and_current_guard(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p, t, _, one, two, _ = setup(c)
        before = snapshot(c)
        reason = '纯虚构：核对产出与投入'
        assert (
            '明确选择'
            in submit(
                c, 'TASK_CLOSE', 422, original_id=t['id'], confirmed=True, business_date=DAY, reason=reason
            )['detail']
        )
        assert snapshot(c) == before
        login_as(c, 'keeper')
        submit(
            c,
            'TASK_CLOSE',
            403,
            original_id=t['id'],
            confirmed=True,
            business_date=DAY,
            reason=reason,
            processing_close_scope='ALL',
        )
        login_as(c, 'supervisor')
        assert snapshot(c) == before
        submit(
            c,
            'TASK_CLOSE',
            original_id=t['id'],
            confirmed=True,
            business_date=DAY,
            reason=reason,
            processing_close_scope='OUTPUT_ONLY',
        )
        for amount, part, expected in [('5', one, '20'), ('10', one, '10'), ('10', two, '0')]:
            submit(
                c,
                'RETURN',
                original_id=part['id'],
                quantity=amount,
                business_date='2026-08-10',
                source_no='R5-RT-' + str(uuid4()),
                reason='实际退原料',
            )
            r = c.get(
                '/api/warehouse-operations/semi/closing/reconciliation',
                params={
                    'factory_id': 'huakang-c',
                    'month': '2026-08',
                    'status': 'OPEN' if expected != '0' else 'CLOSED',
                },
            )
            assert r.status_code == 200
            task = next(q for q in r.json()['tasks'] if q['voucher'] == 'R5-W01 / 001')
            assert task['inputs'][0]['pending'] == expected and task['settled_output_difference'] == '18'


def test_r5_scoped_fee_rejects_cross_task_mutation_and_returns_only_selected_events(monkeypatch):
    from test_semi_r4_fees import order

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p, a, _, one, _, ra = setup(c, priced=True)
        b, f = order(c, p, 'R5-DISTINCT-B')
        ar = arrive(c, b, '7', 'R5-B-OTHER-DATE')
        rb = point(c, b, f, ar, '7', '12', 'R5-OTHER-POINT')
        command(c, 'PRICE', target_id=rb['id'], amount='3', day='2026-08-08')
        command(c, 'DEDUCTION', task_id=b['id'], amount='2', source_no='R5-OTHER-CLAIM', day='2026-08-09')
        command(c, 'CONFIRM', target_id=ra['id'], task_id=a['id'], day='2026-08-10')
        before = view(c)
        command(c, 'CONFIRM', 422, target_id=rb['id'], task_id=a['id'], day='2026-08-10')
        assert view(c) == before
        picked = view(c, task_id=a['id'])
        assert [x['id'] for x in picked['tasks']] == [a['id']]
        assert picked['tasks'][0]['source_line'] == '001'
        assert all(
            e['evidence'].get('target_id') in (None, ra['id'])
            and e['evidence'].get('source_no') != 'R5-OTHER-CLAIM'
            for e in picked['events']
        )
        assert any(e['evidence'].get('target_id') == ra['id'] for e in picked['events'])


def test_r5_f1_raw_return_can_reopen_inputs_but_not_output_or_locked_documents(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        _, task, _, one, two, _ = setup(c)
        close = submit(
            c,
            'TASK_CLOSE',
            original_id=task['id'],
            confirmed=True,
            business_date=DAY,
            reason='虚构：只结产出',
            processing_close_scope='OUTPUT_ONLY',
        )
        submit(
            c,
            'RETURN',
            original_id=one['id'],
            quantity='15',
            business_date='2026-08-10',
            source_no='R5-F1-15',
        )
        last = submit(
            c,
            'RETURN',
            original_id=two['id'],
            quantity='10',
            business_date='2026-08-11',
            source_no='R5-F1-10',
        )
        assert sums(c, task) == (48, 0, 0, 7, 0, 18)
        assert snapshot(c)[1][task['id']]['input_followup_pending'] is False
        post_params = {
            'original_id': last['id'],
            'business_date': '2026-08-12',
            'reason': '虚构：最后一笔录错',
        }
        login_as(c, 'keeper')
        original = snapshot(c)
        submit(c, 'CORRECTION', 403, **post_params)
        assert snapshot(c) == original
        login_as(c, 'supervisor')
        submit(c, 'CORRECTION', **post_params)
        assert sums(c, task) == (38, 10, 10, 7, 0, 18)
        assert snapshot(c)[1][task['id']]['input_followup_pending'] is True
        assert not snapshot(c)[1][close['id']].get('reversed')
        restored = submit(
            c,
            'RETURN',
            original_id=two['id'],
            quantity='10',
            business_date='2026-08-13',
            source_no='R5-F1-10-REPLAY',
        )
        assert sums(c, task) == (48, 0, 0, 7, 0, 18)
        submit(
            c,
            'TRANSFER',
            batch_id=restored['id'],
            quantity='1',
            business_date='2026-08-14',
            location='A02',
            location_id='semi-A02',
            source_no='R5-F1-DEPEND',
        )
        original = snapshot(c)
        submit(
            c,
            'CORRECTION',
            409,
            original_id=restored['id'],
            business_date='2026-08-15',
            reason='虚构：下游已领转',
        )
        assert snapshot(c) == original
