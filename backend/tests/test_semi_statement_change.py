"""F04-13. Replacement of one confirmed, unpaid statement. All orders are fictional."""

from io import BytesIO

from fastapi import HTTPException
from openpyxl import load_workbook

from semi_test_client import make_client, login_as
from test_semi_receipt04 import F, FLOW, BASE, act, state
from test_semi_receipt04_repair01 import confirmed_external_bill
from test_semi_rework_and_closures import snapshot
from test_semi_r4_fees import view, command


def replacement_request(client):
    _, original, target, point, send, _, initial, confirmed = confirmed_external_bill(client)
    login_as(client, 'keeper')
    query = dict(original_id=point['id'], target_task_id=target['id'])
    request = dict(
        **query,
        reason='误挂委外，已与加工厂核对改单',
        evidence='加工厂更正账单及原发货凭证第 1 行',
        replace_statement_id=initial['id'],
        supplier_total='9650.00',
    )
    return original, target, point, send, initial, confirmed, query, request


def supervisor_decision(request):
    return dict(
        original_id=request['id'],
        approve=True,
        reason='复核原发出及已领数量',
        unsettled_unpaid=True,
        finance_basis='财务经办 8 月 11 日核实未结未付',
    )


def test_whole_statement_corrected_in_one_approval_with_no_double_payment(monkeypatch):
    with make_client(monkeypatch) as c:
        original, target, point, send, initial, confirmed, query, data = replacement_request(c)
        before = state(c)
        preview = c.get(FLOW + '/outside-check', params={**F, **query, 'business_date': '2026-08-10'})
        assert preview.status_code == 200, preview.text
        amounts = preview.json()['replacement']
        assert amounts['statement_id'] == initial['id'] and amounts['paper'] == 'BILL-9500'
        assert amounts['before'] == '9500.00' and amounts['after'] == '9650.00'
        assert amounts['unchanged'] == '8500.00' and amounts['count'] == 2
        assert amounts['version'] == 1
        assert preview.json()['impact']['issued'] == '300' and preview.json()['impact']['on_hand'] == '200'
        assert state(c) == before
        # Neither a borrowed statement nor a suggested amount differing by one cent is acceptable.
        for change in (
            {'replace_statement_id': ''},
            {'replace_statement_id': 'OTHER'},
            {'supplier_total': '9650.01'},
            {'supplier_total': ''},
        ):
            act(c, 'outside-attribution', 409, day='2026-08-10', **{**data, **change})
        assert state(c) == before
        case, request = act(c, 'outside-attribution', day='2026-08-10', **data)
        assert 'replacement' not in case['data']
        same = c.post(FLOW + '/outside-attribution', json=request)
        assert same.status_code == 200 and same.json()['id'] == case['id']
        assert 'replacement' not in same.json()['data']
        login_as(c, 'readonly')
        visible = next(r for r in state(c)['requests'] if r['id'] == case['id'])
        assert 'replacement' not in visible['data'] and 'new_amount' not in visible['data']
        decision = supervisor_decision(case)
        act(c, 'decision', 403, day='2026-08-11', **decision)
        login_as(c, 'supervisor')
        assert view(c)['confirmed_payable'] == '9500.00'
        assert not state(c)['requests'][-1].get('stale')
        for missing in ({'unsettled_unpaid': False}, {'finance_basis': '  '}):
            act(c, 'decision', 422, day='2026-08-11', **{**decision, **missing})
        assert view(c)['confirmed_payable'] == '9500.00'
        old_stock = snapshot(c)[0]
        accepted, approval = act(c, 'decision', day='2026-08-11', **decision)
        replay = c.post(FLOW + '/decision', json=approval)
        assert replay.status_code == 200 and replay.json()['id'] == accepted['id']
        stock, docs, _ = snapshot(c)
        assert {k: v['quantity'] for k, v in stock.items()} == {
            k: v['quantity'] for k, v in old_stock.items()
        }
        assert stock[point['id']]['quantity'] == '200'
        assert (
            docs[original['id']]['received_quantity'] == '0'
            and docs[target['id']]['received_quantity'] == '500'
        )
        assert docs[send['id']]['data']['task_id'] == target['id']
        result = view(c)
        assert result['confirmed_payable'] == result['known_signed_amount'] == '9650.00'
        assert result['remaining_unconfirmed'] == '0'
        assert len(result['statements']) == 2
        new, old = result['statements']
        assert old['status'] == 'REVOKED' and old['confirmed_amount'] == '9500.00'
        assert new['status'] == 'CONFIRMED' and new['confirmed_amount'] == '9650.00'
        assert new['statement_version'] == 2 and new['replaces_statement_id'] == old['id']
        assert old['replaced_by'] == new['id']
        assert sorted(r['amount'] for r in old['lines']) == ['1000.00', '8500.00']
        assert sorted(r['amount'] for r in new['lines']) == ['1150.00', '8500.00']
        assert len(result['rows']) == 2 and all(r['confirmed'] for r in result['rows'])
        assert {r['task_no'] for r in result['rows']} == {'RIGHT-EXT', 'OTHER-EXT'}
        assert not any(r['task_no'] == 'WRONG-EXT' for r in result['rows'])
        # There is no longer a valid old statement to revoke.
        command(
            c,
            'STATEMENT_REVOKE',
            409,
            day='2026-08-12',
            target_id=confirmed['id'],
            unsettled_unpaid=True,
            source_no='重复撤销原版',
        )
        export = c.get(BASE + '/fees/export', params={**F, 'version': result['revision']})
        assert export.status_code == 200, export.text
        wb = load_workbook(BytesIO(export.content), data_only=True)
        lines = list(wb['加工费用明细'].values)[1:]
        assert sorted((line[1], line[10]) for line in lines) == [('OTHER-EXT', 8500), ('RIGHT-EXT', 1150)]
        versions = list(wb['账单版本'].values)[1:]
        assert [(r[2], r[3], r[7], r[8]) for r in versions] == [
            (2, '已确认', 9650, 9650),
            (1, '已被新版替代', 9500, None),
        ]
        assert sum(r[8] or 0 for r in versions) == 9650
        wb.close()


def test_whole_statement_approval_rolls_back_all_steps_and_respects_later_changes(monkeypatch):
    from app.services import semi_fees

    with make_client(monkeypatch) as c:
        original, target, point, send, initial, confirmed, query, data = replacement_request(c)
        case, _ = act(c, 'outside-attribution', day='2026-08-10', **data)
        decision = supervisor_decision(case)
        login_as(c, 'supervisor')
        old = state(c)
        append = semi_fees.append

        def fail_new_confirmation(db, actor, kind, *args, **kwargs):
            if kind == 'SEMI_FEE_STATEMENT_CONFIRM':
                raise HTTPException(409, '测试重核失败')
            return append(db, actor, kind, *args, **kwargs)

        with monkeypatch.context() as failure:
            failure.setattr(semi_fees, 'append', fail_new_confirmation)
            error, _ = act(c, 'decision', 409, day='2026-08-11', **decision)
            assert '测试重核失败' in str(error)
        assert state(c) == old
        assert view(c)['confirmed_payable'] == '9500.00'
        assert len(view(c)['statements']) == 1
        assert snapshot(c)[1][send['id']]['data']['task_id'] == original['id']
        # Independent revocation after application must not implicitly permit a different operation.
        command(
            c,
            'STATEMENT_REVOKE',
            day='2026-08-11',
            target_id=confirmed['id'],
            unsettled_unpaid=True,
            source_no='财务独立核实未付款未结账',
        )
        assert state(c)['requests'][-1]['stale']
        act(c, 'decision', 409, day='2026-08-12', **decision)
        act(c, 'decision', day='2026-08-12', original_id=case['id'], approve=False, reason='原账单已变化')
        assert view(c)['confirmed_payable'] == '0'
        assert snapshot(c)[1][send['id']]['data']['task_id'] == original['id']


def test_whole_statement_change_preserves_a_different_held_line(monkeypatch):
    with make_client(monkeypatch) as c:
        _, _, target, point, _, _, initial, _ = confirmed_external_bill(c, hold_other=True)
        login_as(c, 'keeper')
        query = dict(original_id=point['id'], target_task_id=target['id'])
        preview = c.get(FLOW + '/outside-check', params={**F, **query, 'business_date': '2026-08-10'})
        assert preview.status_code == 200, preview.text
        bill = preview.json()['replacement']
        # Supplier paper 9500, agreed portion 1000. The 8500 stays disputed.
        assert bill['before'] == '1000.00' and bill['after'] == '1150.00'
        assert bill['held'] == 1 and bill['supplier_total'] == '9650.00'
        request, _ = act(
            c,
            'outside-attribution',
            day='2026-08-10',
            **query,
            reason='同一明细挂错',
            evidence='厂方已核实新金额',
            replace_statement_id=initial['id'],
            supplier_total='9650',
        )
        login_as(c, 'supervisor')
        act(c, 'decision', day='2026-08-11', **supervisor_decision(request))
        final = view(c)
        assert final['known_signed_amount'] == '9650.00'
        assert final['confirmed_payable'] == '1150.00'
        assert final['disputed_amount'] == '8500.00'
        held = next(r for r in final['rows'] if r['task_no'] == 'OTHER-EXT')
        assert held['disputed'] and held['dispute_reason'] == '厂方另核' and not held['confirmed']
        assert final['statements'][0]['supplier_total'] == '9650.00'


def test_whole_statement_change_cannot_clear_a_dispute_or_change_a_signed_month(monkeypatch):
    from test_semi_batch4 import period

    with make_client(monkeypatch) as c:
        _, _, point, _, initial, confirmed, query, data = replacement_request(c)
        login_as(c, 'supervisor')
        command(
            c,
            'STATEMENT_REVOKE',
            day='2026-08-10',
            target_id=confirmed['id'],
            unsettled_unpaid=True,
            source_no='未付未结核对',
        )
        command(c, 'DISPUTE', day='2026-08-10', target_id=point['id'])
        issue = c.get(FLOW + '/outside-check', params={**F, **query, 'business_date': '2026-08-11'})
        assert issue.status_code == 409 and '暂挂' in issue.text
        act(c, 'outside-attribution', 409, day='2026-08-11', **query, reason='换归属', evidence='纸单')
        assert view(c)['disputed_amount'] == '1000.00'
        command(c, 'RESOLVE_DISPUTE', day='2026-08-12', target_id=point['id'])
        period(c, 'lock', confirmed=True, note='数量复核')
        issue = c.get(FLOW + '/outside-check', params={**F, **query, 'business_date': '2026-09-02'})
        assert issue.status_code == 409 and '锁账' in issue.text
        act(c, 'outside-attribution', 409, day='2026-09-02', **data)
        assert view(c)['known_signed_amount'] == '9500.00'


def test_replacement_preserves_another_lines_open_or_settled_excess(monkeypatch):
    from test_semi_receipt04_repair01 import bill, confirm_bill

    for resolved in (False, True):
        with make_client(monkeypatch) as c:
            party, _, target, point, _, rows, _, original = confirmed_external_bill(c)
            command(
                c,
                'STATEMENT_REVOKE',
                day='2026-08-10',
                target_id=original['id'],
                source_no='核实未付未结',
                unsettled_unpaid=True,
            )
            rows[1].update(
                supplier_amount='8520.00',
                agreed_amount='8500.00',
                disputed=True,
                reason='另一订单多报 20 元，双方同意原额 8500',
            )
            checked = bill(c, '2026-08-11', party, rows, 'EXCESS-9520')
            confirm_bill(c, checked, '2026-08-12')
            if resolved:
                command(
                    c,
                    'RESOLVE_DISPUTE',
                    day='2026-08-13',
                    target_id=rows[1]['id'],
                    reason='厂方已撤回多报差额',
                )
            before = snapshot(c)[0]
            login_as(c, 'keeper')
            query = dict(original_id=point['id'], target_task_id=target['id'])
            preview = c.get(FLOW + '/outside-check', params={**F, **query, 'business_date': '2026-08-14'})
            assert preview.status_code == 200, preview.text
            detail = preview.json()['replacement']
            assert (detail['before'], detail['after'], detail['supplier_total']) == (
                '9500.00',
                '9650.00',
                '9670.00',
            )
            assert detail['resolved_excess' if resolved else 'held_excess'] == '20.00'
            request, _ = act(
                c,
                'outside-attribution',
                day='2026-08-14',
                **query,
                reason='更正委外归属',
                evidence='厂方更正原单，保留另一行核对依据',
                replace_statement_id=checked['id'],
                supplier_total='9670',
            )
            login_as(c, 'supervisor')
            act(c, 'decision', day='2026-08-15', **supervisor_decision(request))
            final = view(c)
            assert final['confirmed_payable'] == final['known_signed_amount'] == '9650.00'
            assert final['disputed_amount'] == ('0' if resolved else '20.00')
            assert sum(int(r['quantity']) for r in snapshot(c)[0].values()) == sum(
                int(r['quantity']) for r in before.values()
            )
            old = next(b for b in final['statements'] if b['id'] == checked['id'])
            assert old['status'] == 'REVOKED' and old['supplier_total'] == '9520.00'
            latest = next(b for b in final['statements'] if b['status'] == 'CONFIRMED')
            assert latest['supplier_total'] == '9670.00' and latest['confirmed_amount'] == '9650.00'
            other = next(r for r in latest['lines'] if r['id'] == rows[1]['id'])
            assert other['supplier_amount'] == '8520.00' and other['disputed'] is not resolved
            assert other['status'] == ('EXCESS_RESOLVED' if resolved else 'EXCESS_DISPUTED')
            assert other['resolved_excess' if resolved else 'held_excess'] == '20.00'
            untouched = next(r for r in final['rows'] if r['id'] == rows[1]['id'])
            assert untouched['confirmed'] and untouched['disputed'] is not resolved
            if not resolved:
                command(
                    c, 'RESOLVE_DISPUTE', day='2026-08-16', target_id=rows[1]['id'], reason='核对后只结原额'
                )
                assert view(c)['confirmed_payable'] == '9650.00' and view(c)['disputed_amount'] == '0'
