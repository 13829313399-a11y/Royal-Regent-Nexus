"""Damage evidence is independent of inventory, supplier credits and finance receipts."""

from decimal import Decimal
from io import BytesIO
from uuid import uuid4

from openpyxl import load_workbook

from semi_test_client import login_as, make_client
from test_semi_r4_fees import BASE, F, arrive, command, order, partner, point, view
from test_semi_rework_and_closures import snapshot


def test_same_paper_cannot_be_deducted_twice_or_against_unknown_damage(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p = partner(c)
        task, sent = order(c, p, 'WW-1901')
        ar = arrive(c, task, '10', 'DC-1901')
        point(c, task, sent, ar, '10', '40', 'DS-1901')
        terms = {
            'processor_id': p['id'],
            'task_id': task['id'],
            'day': '2026-08-09',
            'amount': '500.00',
            'deduction_disposition': 'AGREED_UNCOLLECTED',
        }
        command(c, 'DEDUCTION', source_no='PC-1901', **terms)
        before = view(c)
        trial = dict(
            **F,
            action='DEDUCTION',
            business_date=terms['day'],
            source_no='ＰＣ- 1901',
            reason='同张原赔偿单',
            **{k: v for k, v in terms.items() if k != 'day'},
        )
        duplicate = c.post(
            BASE + '/fees', json=dict(**trial, expected_revision=before['revision'], request_id=str(uuid4()))
        )
        after = view(c)
        unknown = c.post(
            BASE + '/fees',
            json={
                **trial,
                'expected_revision': after['revision'],
                'source_no': 'PC-1902',
                'target_id': 'unknown',
                'request_id': str(uuid4()),
            },
        )
        final = view(c)
        evidence = dict(
            original=before['deduction_amount'],
            after_duplicate=after['deduction_amount'],
            after_missing=final['deduction_amount'],
            duplicate=duplicate.status_code,
            missing=unknown.status_code,
        )
        assert (duplicate.status_code, unknown.status_code) == (409, 422), evidence
        assert view(c) == before and Decimal(before['deduction_amount']) == -500


def keeper_event(c, action, status=200, **fields):
    current = c.get(BASE + '/fees/check', params=F)
    assert current.status_code == 200
    body = {
        **F,
        'request_id': str(uuid4()),
        'action': action,
        'business_date': '2026-08-09',
        'reason': '加工在厂破损，双方确认破损清单，赔偿另谈',
        'expected_revision': current.json()['revision'],
        **fields,
    }
    response = c.post(BASE + '/fees', json=body)
    assert response.status_code == status, response.text
    if status == 200:
        assert c.post(BASE + '/fees', json=body).json() == response.json()
    return response.json()


def test_damages_are_not_payments_credits_or_receipts_until_correctly_reviewed(monkeypatch):
    from test_semi_rework_and_closures import submit
    from test_warehouse_operations import workspace

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p = partner(c)
        command(
            c,
            'QUOTE',
            processor_id=p['id'],
            item_code='00099',
            unit='只',
            amount='400',
            purpose='缝制',
            process_state='待包装',
            day='2026-08-01',
        )
        task, sent = order(c, p, 'WW-1902')
        ar = arrive(c, task, '25', 'DC-1902')
        received = point(c, task, sent, ar, '25', '40', 'DS-1902')
        repair = submit(
            c,
            'REWORK_SEND',
            batch_id=received['id'],
            source_no='SX-1902',
            business_date='2026-08-07',
            quantity='2',
            counterparty=p['name'],
        )
        back = submit(
            c,
            'REWORK_RETURN',
            original_id=repair['id'],
            source_no='FX-1902',
            business_date='2026-08-08',
            quantity='2',
            counterparty=p['name'],
        )
        command(c, 'PRICE', target_id=back['id'], amount='200', day='2026-08-08')
        common = dict(task_id=task['id'], processor_id=p['id'])
        before = view(c)
        assert Decimal(before['processing_amount']) == 10200  # 25 × 400 + 200 total
        stock, docs, _ = snapshot(c)
        login_as(c, 'keeper')
        keeper_event(c, 'DAMAGE_REPORT', 422, **common, source_no='PS-0', amount='500')
        keeper_event(c, 'DAMAGE_REPORT', 422, **common, source_no='PS-0', repair_id=received['id'])
        first = keeper_event(c, 'DAMAGE_REPORT', **common, source_no='PS-1', repair_id=back['id'])
        keeper_event(c, 'DAMAGE_REPORT', 409, **common, source_no='ps-1')
        second = keeper_event(c, 'DAMAGE_REPORT', **common, source_no='PS-2')
        third = keeper_event(c, 'DAMAGE_REPORT', **common, source_no='PS-3')
        live = c.get(BASE + '/fees/check', params={**F, 'task_id': task['id']}).json()
        assert live['rows'] == before['rows']
        assert {i['status'] for i in live['incidents']} == {'PENDING'}
        assert live['incidents'][0]['repair_no'] == 'FX-1902'
        assert workspace(c, 'semi', include_order_progress=True)['semi_summary']['pending_damage'] == 3
        assert 'PS-1' not in str(workspace(c, 'semi')['documents'])
        cash = dict(
            target_id=first['id'], source_no='XY-01', amount='500.00', damage_outcome='DIRECT_PAYMENT'
        )
        keeper_event(c, 'DAMAGE_REVIEW', 403, **common, **cash)
        deduction = dict(
            target_id=third['id'],
            source_no='XY-03',
            amount='500.00',
            deduction_disposition='AGREED_UNCOLLECTED',
        )
        keeper_event(c, 'DEDUCTION', 403, **common, **deduction)
        login_as(c, 'supervisor')
        for key, value in [('task_id', 'unknown'), ('processor_id', 'wrong')]:
            command(c, 'DAMAGE_REVIEW', 422, day='2026-08-10', **{**common, key: value}, **cash)
        command(c, 'DAMAGE_REVIEW', 422, day='2026-08-08', **common, **cash)
        command(c, 'DAMAGE_REVIEW', day='2026-08-10', **common, **cash)
        command(c, 'DAMAGE_REVIEW', 409, day='2026-08-10', **common, **cash)
        command(c, 'DEDUCTION', 409, day='2026-08-10', **common, **{**deduction, 'target_id': first['id']})
        command(
            c,
            'DEDUCTION',
            409,
            day='2026-08-10',
            **common,
            amount='500',
            source_no='XY-04',
            deduction_disposition='AGREED_UNCOLLECTED',
        )
        goods = dict(
            target_id=second['id'],
            source_no='XY-02',
            damage_outcome='REPLACEMENT',
            reason='实物赔料 6 片，实收另开单',
        )
        command(c, 'DAMAGE_REVIEW', 422, day='2026-08-10', amount='2', **common, **goods)
        command(c, 'DAMAGE_REVIEW', day='2026-08-10', **common, **goods)
        assert view(c)['rows'] == before['rows']
        assert Decimal(view(c)['known_signed_amount']) == 10200
        command(c, 'DEDUCTION', 409, day='2026-08-11', **common, **{**deduction, 'source_no': 'XY-01'})
        command(
            c,
            'DEDUCTION',
            409,
            day='2026-08-11',
            **common,
            **{**deduction, 'deduction_disposition': 'CASH_RECEIVED'},
        )
        _, credit = command(c, 'DEDUCTION', day='2026-08-11', **common, **deduction)
        now = view(c)
        assert Decimal(now['known_signed_amount']) == 9700
        assert Decimal(now['confirmed_payable']) == 0
        assert workspace(c, 'semi', include_order_progress=True)['semi_summary']['pending_damage'] == 0
        command(c, 'DEDUCTION', 409, day='2026-08-11', **common, **{**deduction, 'source_no': 'XY-05'})
        command(c, 'VOID_DEDUCTION', day='2026-08-12', target_id=credit['id'])
        assert workspace(c, 'semi', include_order_progress=True)['semi_summary']['pending_damage'] == 1
        assert Decimal(view(c)['known_signed_amount']) == 10200
        assert view(c)['incidents'][0]['source_no'] == 'PS-3'
        command(c, 'DAMAGE_REVIEW', 422, day='2026-08-11', **common, **{**goods, 'target_id': third['id']})
        command(
            c,
            'DAMAGE_REVIEW',
            day='2026-08-12',
            **common,
            target_id=third['id'],
            source_no='XY-06',
            damage_outcome='WAIVED',
            reason='重新核实后不索赔',
        )
        final = view(c)
        assert {r['status'] for r in final['incidents']} == {'WAIVED', 'REPLACEMENT', 'DIRECT_PAYMENT'}
        assert snapshot(c)[:2] == (stock, docs)
        raw = c.get(BASE + '/fees/export', params={**F, 'version': final['revision']})
        book = load_workbook(BytesIO(raw.content))
        outcomes = list(book['损坏与赔偿'].values)[1:]
        assert [(r[3], r[7], r[10]) for r in outcomes] == [
            ('PS-1', '直接赔款交财务', 500),
            ('PS-2', '实物赔料另收', None),
            ('PS-3', '协商后不索赔', None),
        ]
        assert Decimal(dict((r[0], r[1]) for r in book['核对依据'].values)['已计价净额']) == 10200
        login_as(c, 'readonly')
        assert c.get(BASE + '/fees/check', params=F).status_code == 403
        assert not workspace(c, 'semi', include_order_progress=True)['semi_summary'].get('pending_damage')
        login_as(c, 'other')
        assert c.get(BASE + '/fees/check', params=F).status_code == 403


def test_signed_original_has_the_open_damage_agreement_goes_to_the_next_bill_only(monkeypatch):
    from test_semi_batch4 import period, read
    from test_semi_r4_fees import checked_bill

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p = partner(c)
        command(
            c,
            'QUOTE',
            processor_id=p['id'],
            item_code='00099',
            unit='只',
            amount='400',
            purpose='缝制',
            process_state='待包装',
            day='2026-08-01',
        )
        task, sent = order(c, p, 'WW-1903')
        ar = arrive(c, task, '25', 'DC-1903')
        received = point(c, task, sent, ar, '25', '40', 'DS-1903')
        command(c, 'CONFIRM', target_id=received['id'], day='2026-08-08')
        assert Decimal(view(c)['confirmed_payable']) == 10000
        later, shipment = order(c, p, 'WW-1904')
        login_as(c, 'keeper')
        case = keeper_event(
            c,
            'DAMAGE_REPORT',
            task_id=task['id'],
            processor_id=p['id'],
            source_no='PS-1903',
            reason='=损坏协商原单',
        )
        login_as(c, 'supervisor')
        report = read(c, 'records')
        assert 'PS-1903' in str(report)
        v1 = period(c, 'lock', confirmed=True, note='8月数量确认，赔偿未谈妥')['archive_version']
        original = view(c, month='2026-08', archive_version=v1)
        assert original['incidents'][0]['status'] == 'PENDING'
        params = {**F, 'month': '2026-08', 'archive_version': v1, 'version': original['revision']}
        raw = c.get(BASE + '/fees/export', params=params)
        assert raw.status_code == 200
        book = load_workbook(BytesIO(raw.content))
        assert book['损坏与赔偿']['F2'].data_type == 's'
        credit = dict(
            task_id=task['id'],
            processor_id=p['id'],
            target_id=case['id'],
            source_no='XY-1903',
            amount='500',
            deduction_disposition='AGREED_UNCOLLECTED',
        )
        command(c, 'DEDUCTION', 409, day='2026-08-31', **credit)
        command(c, 'DEDUCTION', day='2026-09-01', **credit)
        assert Decimal(view(c)['confirmed_payable']) == 10000
        assert view(c, month='2026-08', archive_version=v1) == original
        assert c.get(BASE + '/fees/export', params=params).content == raw.content
        arrival = arrive(c, later, '20', 'DC-1904', day='2026-09-03')
        item = point(c, later, shipment, arrival, '20', '40', 'DS-1904', day='2026-09-04')
        check = checked_bill(c, item['id'], '2026-09-05', only=False)
        _, confirmed = command(c, 'STATEMENT_CONFIRM', target_id=check, day='2026-09-06')
        assert Decimal(confirmed['data']['result']['confirmed_amount']) == 7500  # 20 × 400 − 500
        assert Decimal(view(c)['confirmed_payable']) == 17500
        assert c.get(BASE + '/fees/export', params=params).content == raw.content


def test_reporter_cannot_decide_and_wrong_paper_can_be_corrected(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p = partner(c)
        task, _ = order(c, p, 'WW-1905')
        _, record = command(
            c,
            'DAMAGE_REPORT',
            task_id=task['id'],
            processor_id=p['id'],
            source_no='PS-1905',
            day='2026-08-05',
        )
        cancel = dict(
            target_id=record['id'],
            source_no='PS-1905',
            task_id=task['id'],
            processor_id=p['id'],
            damage_outcome='CANCELLED',
            reason='登记有误，保留旧记录',
        )
        command(c, 'DAMAGE_REVIEW', 403, day='2026-08-06', **cancel)
        login_as(c, 'admin')
        command(c, 'DAMAGE_REVIEW', day='2026-08-06', **cancel)
        command(
            c,
            'DAMAGE_REPORT',
            task_id=task['id'],
            processor_id=p['id'],
            source_no='PS-1905',
            day='2026-08-07',
            reason='更正后确认是实物损坏 1 只',
        )
        report = view(c)
        assert [r['status'] for r in report['incidents']] == ['PENDING', 'CANCELLED']
        assert report['rows'] == []


def test_signed_quantity_month_keeps_its_agreement_and_next_processor_bill_uses_it_once(monkeypatch):
    """Aug signed payable 10,000. Aug 31 credit not paid. Next Sep 8,000 - 500 = 7,500."""
    from test_semi_batch4 import period, read

    with make_client(monkeypatch) as c:
        login_as(c, 'supervisor')
        p = partner(c)
        command(
            c,
            'QUOTE',
            processor_id=p['id'],
            item_code='00099',
            unit='只',
            amount='400',
            purpose='缝制',
            process_state='待包装',
            day='2026-08-01',
        )
        task, sent = order(c, p, 'WW-A8')
        ar = arrive(c, task, '25', 'DC-A8')
        received = point(c, task, sent, ar, '25', '40', 'DS-A8')
        command(c, 'CONFIRM', target_id=received['id'], day='2026-08-08')
        later, shipment = order(c, p, 'WW-A9')
        _, credit = command(
            c,
            'DEDUCTION',
            task_id=task['id'],
            processor_id=p['id'],
            source_no='XY-A8',
            amount='500',
            day='2026-08-31',
        )
        aug = dict(
            month='2026-08',
            archive_version=period(c, 'lock', confirmed=True, note='数量先签认')['archive_version'],
        )
        original = view(c, **aug)
        assert Decimal(original['confirmed_payable']) == 10000
        original_query = {**F, **aug, 'version': original['revision']}
        signed = c.get(BASE + '/fees/export', params=original_query)
        assert signed.status_code == 200
        arrival = arrive(c, later, '20', 'DC-A9', day='2026-09-03')
        item = point(c, later, shipment, arrival, '20', '40', 'DS-A9', day='2026-09-04')
        scope = dict(processor_id=p['id'], date_from='2026-09-01', date_to='2026-09-06')
        login_as(c, 'keeper')

        def bill():
            response = c.get(BASE + '/fees/check', params={**F, **scope})
            assert response.status_code == 200
            return response.json()

        pending = bill()
        assert Decimal(pending['known_signed_amount']) == 7500
        ids = {r['id'] for r in pending['rows']}
        assert ids == {item['id'], credit['id']}

        def check(source, start='2026-09-01', status=200):
            rows = bill()
            body = {
                **F,
                **scope,
                'date_from': start,
                'supplier_total': '7500',
                'source_no': source,
                'request_id': str(uuid4()),
                'expected_revision': rows['revision'],
                'business_date': '2026-09-07',
                'action': 'STATEMENT_CHECK',
                'reason': '本期核对上期协商抵扣，原已确认应付不变',
                'statement_lines': [
                    dict(id=r['id'], supplier_amount=r['amount'], disputed=False, reason='')
                    for r in rows['rows']
                ],
            }
            result = c.post(BASE + '/fees', json=body)
            assert result.status_code == status, result.text
            return result.json()

        check('账单不能从已锁月回填', '2026-08-31', 409)
        checked = check('SUP-SEP-01')
        login_as(c, 'supervisor')
        _, sign = command(c, 'STATEMENT_CONFIRM', target_id=checked['id'], day='2026-09-08')
        assert Decimal(sign['data']['result']['confirmed_amount']) == 7500
        after = view(c, **scope)
        assert Decimal(after['confirmed_payable']) == 7500
        assert (
            Decimal(
                view(c, processor_id=p['id'], date_from='2026-08-01', date_to='2026-08-31')[
                    'confirmed_payable'
                ]
            )
            == 10000
        )
        assert Decimal(view(c)['confirmed_payable']) == 17500
        assert view(c, **aug) == original
        assert c.get(BASE + '/fees/export', params=original_query).content == signed.content
        command(c, 'VOID_DEDUCTION', 409, target_id=credit['id'], day='2026-09-08')
        assert not view(c, processor_id=p['id'], date_from='2026-09-09', date_to='2026-09-30')['rows']
        september = read(c, 'records', month='2026-09')
        version = period(
            c,
            'lock',
            month='2026-09',
            confirmed=True,
            expected_version=september['verification_version'],
            note='九月核对',
        )['archive_version']
        frozen = view(c, month='2026-09', archive_version=version)
        assert {r['id'] for r in frozen['rows']} == ids
        assert Decimal(frozen['confirmed_payable']) == 7500
        signed_query = {**F, 'month': '2026-09', 'archive_version': version, 'version': frozen['revision']}
        export = c.get(BASE + '/fees/export', params=signed_query)
        assert export.status_code == 200
        workbook = load_workbook(BytesIO(export.content), read_only=True)
        try:
            assert dict((row[0], row[1]) for row in workbook['核对依据'].values)['已确认应付'] == 7500
            assert sorted(row[10] for row in list(workbook['加工费用明细'].values)[1:]) == [-500, 8000]
        finally:
            workbook.close()
        command(
            c,
            'STATEMENT_REVOKE',
            409,
            target_id=sign['id'],
            source_no='旧账不得撤销',
            unsettled_unpaid=True,
            day='2026-10-02',
        )
        assert c.get(BASE + '/fees/export', params=original_query).content == signed.content
