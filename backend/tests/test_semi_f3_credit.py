from semi_test_client import make_client
from semi_test_client import login_as
from test_semi_f3_processing import actual_setup
from test_semi_r4_fees import partner, command, view, arrive, point
from test_semi_rework_and_closures import submit
from test_semi_f3_month import save
from uuid import uuid4
from decimal import Decimal


def test_confirmed_old_and_future_credit_not_cash(monkeypatch):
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
        t, r = actual_setup(c, p, 'F3-CREDIT-OLD', raw_quantity='1000')
        s = submit(
            c,
            'PROCESS_SEND',
            business_date='2026-08-04',
            task_id=t['id'],
            batch_id=r['id'],
            quantity='1000',
            counterparty=p['name'],
        )
        a = arrive(c, t, '1000', 'CREDIT-OLD-AR')
        one = point(c, t, s, a, '1000', '1000', 'CREDIT-OLD-PT')
        command(c, 'CONFIRM', target_id=one['id'], day='2026-08-07')
        before = view(c)
        assert before['confirmed_payable'] == '10000.00'
        command(
            c,
            'DEDUCTION',
            409,
            task_id=t['id'],
            source_no='已收赔款',
            amount='500',
            day='2026-09-01',
            deduction_disposition='CASH_RECEIVED',
        )
        _, credit = command(
            c, 'DEDUCTION', task_id=t['id'], source_no='未收且约定抵500', amount='500', day='2026-09-01'
        )
        assert view(c)['confirmed_payable'] == '10000.00'
        n, nr = actual_setup(c, p, 'F3-CREDIT-NEXT')
        ns = submit(
            c,
            'PROCESS_SEND',
            business_date='2026-09-02',
            task_id=n['id'],
            batch_id=nr['id'],
            quantity='800',
            counterparty=p['name'],
        )
        na = arrive(c, n, '800', 'CREDIT-NEXT-AR', day='2026-09-03')
        new = point(c, n, ns, na, '800', '800', 'CREDIT-NEXT-PT', day='2026-09-04')
        command(
            c,
            'DEDUCTION',
            409,
            task_id=n['id'],
            source_no='未收且约定抵500',
            amount='500',
            day='2026-09-04',
            deduction_disposition='AGREED_UNCOLLECTED',
        )
        login_as(c, 'keeper')
        r = c.get(
            '/api/warehouse-operations/semi/fees/check',
            params={
                'factory_id': 'huakang-c',
                'processor_id': p['id'],
                'date_from': '2026-09-03',
                'date_to': '2026-09-04',
            },
        )
        assert r.status_code == 200, r.text
        rows = r.json()['rows']
        assert {x['id'] for x in rows} == {credit['id'], new['id']}
        assert Decimal(r.json()['known_signed_amount']) == 7500
        body = dict(
            factory_id='huakang-c',
            action='STATEMENT_CHECK',
            request_id=str(uuid4()),
            expected_revision=r.json()['revision'],
            business_date='2026-09-04',
            reason='虚构下一厂单实际核对',
            processor_id=p['id'],
            date_from='2026-09-03',
            date_to='2026-09-04',
            source_no='NEXT-CREDIT-BILL',
            supplier_total='7500',
            statement_lines=[
                dict(id=x['id'], supplier_amount=x['amount'], disputed=False, reason='') for x in rows
            ],
        )
        res = c.post('/api/warehouse-operations/semi/fees', json=body)
        assert res.status_code == 200, res.text
        login_as(c, 'supervisor')
        _, sign = command(c, 'STATEMENT_CONFIRM', target_id=res.json()['id'], day='2026-09-04')
        assert sign['data']['result']['confirmed_amount'] == '7500.00'
        assert view(c)['confirmed_payable'] == '17500.00'
        # Re-open the exact date range on both routes and in both exported workbooks.
        # The historical agreement was applied to this statement and only this one.
        from io import BytesIO
        from openpyxl import load_workbook

        base = '/api/warehouse-operations/semi/fees'
        query = dict(
            factory_id='huakang-c', processor_id=p['id'], date_from='2026-09-03', date_to='2026-09-04'
        )
        for role, path in (('supervisor', ''), ('keeper', '/check')):
            login_as(c, role)
            refreshed = c.get(base + path, params=query).json()
            assert Decimal(refreshed['confirmed_payable']) == 7500, (role, refreshed['confirmed_payable'])
            assert Decimal(refreshed['deduction_amount']) == -500
            assert Decimal(refreshed['known_signed_amount']) == 7500
            assert Decimal(refreshed['remaining_unconfirmed']) == 0
            assert len(refreshed['rows']) == 2
            applied = next(r for r in refreshed['rows'] if r['id'] == credit['id'])
            assert applied['confirmed'] and applied['applied_credit'] and not applied.get('carry_credit')
            download = c.get(base + path + '/export', params={**query, 'version': refreshed['revision']})
            assert download.status_code == 200
            wb = load_workbook(BytesIO(download.content), read_only=True)
            try:
                values = list(wb['加工费用明细'].values)[1:]
                assert sorted((r[3], r[10]) for r in values) == sorted(
                    [('未收且约定抵500', -500), ('CREDIT-NEXT-PT', 8000)]
                )
                assert dict((r[0], r[1]) for r in wb['核对依据'].values)['已确认应付'] == 7500
            finally:
                wb.close()
            after = c.get(
                base + path, params={**query, 'date_from': '2026-09-05', 'date_to': '2026-09-30'}
            ).json()
            assert not after['rows'] and Decimal(after['confirmed_payable']) == 0
        login_as(c, 'supervisor')
        save(
            '前签10000-后抵500-新签7500.json',
            {'old': before, 'check': res.json(), 'confirm': sign, 'final': view(c)},
        )
