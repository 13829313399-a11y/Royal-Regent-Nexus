from types import SimpleNamespace


def test_one_overissued_request_cannot_offset_another_on_the_same_cutting_task():
    from app.services.cutting_materials import totals

    context = dict(dispatch_id='release', bom_id='bom', bom_version=1, task_id='task',
                   resource_id='cutting', resource_version=1, row=0, line_id='line',
                   plan_version=1, task_name='裁一组', cutting_material={'name': '白布'})
    original = dict(context=context, unit='码', closed=False, receipts=[], issues=[])
    group, = totals([{**original, 'quantity': '100', 'issued_quantity': '110'},
                     {**original, 'quantity': '80', 'issued_quantity': '30'}],
                    SimpleNamespace(get=lambda *_: None))
    assert group['requested_quantity'] == '180'
    assert group['issued_quantity'] == '140'
    assert group['outstanding_quantity'] == '50'


def test_whole_roll_threshold_approval_retry_and_semi_boundary(monkeypatch):
    from decimal import Decimal
    from uuid import uuid4

    from test_molding_sample_api import TEST_USER_SPECS, login_as
    from test_warehouse_operations import BASE, payload, post, workspace
    from warehouse_location_fixtures import make_client

    for position in ('keeper', 'supervisor'):
        monkeypatch.setitem(TEST_USER_SPECS, f'roll_{position}', (
            f'test-roll-{position}', f'合成布料{position}', f'position_warehouse_{position}', 'huakang-c', 'pmc-warehouse'))

    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        def receipt(amount, roll):
            return post(client, payload(client, 'RECEIPT', quantity=amount, roll_no=roll))

        rolls = {size: receipt(size, f'独立卷-{size}') for size in ('70', '40', '30', '60', '50')}
        a = post(client, payload(client, 'REQUEST', quantity='100'))
        b = post(client, payload(client, 'REQUEST', quantity='80'))
        for request, size in ((a, '70'), (b, '30')):
            post(client, payload(client, 'ISSUE', original_id=request['id'], batch_id=rolls[size]['id'], quantity=size))

        login_as(client, 'roll_keeper')
        url = BASE + '/fabric/roll-issues'

        def pick(request, size, **changes):
            return dict(factory_id='huakang-c', request_id=str(uuid4()), business_date='2026-07-18',
                        expected_revision=workspace(client)['revision'], reason='末卷按实物整支领走',
                        items=[dict(original_id=request['id'], batch_id=rolls[size]['id'], mode='WHOLE', quantity=size)]) | changes

        chosen = pick(a, '40')
        response = client.post(url, json=chosen)
        assert response.status_code == 200, response.text
        direct, = response.json()['documents']
        assert direct['data']['fabric_over_issue']['percentage'] == '10'
        assert direct['data']['fabric_over_issue']['extra_quantity'] == '10'
        assert client.post(url, json=chosen).json() == response.json()
        assert client.post(url, json=pick(a, '50')).status_code == 409

        chosen = pick(b, '60')
        denied = client.post(url, json=chosen)
        assert denied.status_code == 409 and '10%' in denied.text
        assert sum(Decimal(row['quantity']) for row in workspace(client)['stock']) == 110
        frozen_response = client.post(url, json=chosen | {'approval_action': 'SUBMIT'})
        assert frozen_response.status_code == 200, frozen_response.text
        approved_from = frozen_response.json()['approval']
        assert frozen_response.json()['documents'] == [] and approved_from['status'] == 'PENDING'
        assert approved_from['items'][0]['batch_id'] == rolls['60']['id']
        assert approved_from['excesses'][0]['percentage'] == '12.5'
        assert client.post(url, json=chosen | {'approval_action': 'SUBMIT'}).json() == frozen_response.json()
        assert client.post(url, json=chosen | {'approval_action': 'SUBMIT', 'reason': '改原因'}).status_code == 409
        assert client.post(url, json=pick(b, '50')).status_code == 409
        assert sum(Decimal(row['quantity']) for row in workspace(client)['stock']) == 110

        action = BASE + '/fabric/issue-approvals/' + approved_from['id']
        decision = dict(factory_id='huakang-c', decision='APPROVE')
        assert client.post(action, json=decision).status_code == 403
        login_as(client, 'roll_supervisor')
        passed = client.post(action, json=decision)
        assert passed.status_code == 200, passed.text
        result = passed.json()
        assert result['status'] == 'APPROVED' and len(result['documents']) == 1
        assert client.post(action, json=decision).json() == result
        assert sum(Decimal(row['quantity']) for row in workspace(client)['stock']) == 50
        snapshot = workspace(client)
        assert {row['id']: row['issued_quantity'] for row in snapshot['documents'] if row['kind'] == 'REQUEST'} == {
            a['id']: '110', b['id']: '90'}
        assert len(snapshot['over_issue_review']) == 2

        login_as(client, 'admin')
        post(client, payload(client, 'CORRECTION', original_id=result['documents'][0]))
        assert sum(Decimal(row['quantity']) for row in workspace(client)['stock']) == 110

        from test_fabric_issue_groups import URL as group_url, issue_body, preview, save_group
        group, _ = save_group(client, [a, b])
        login_as(client, 'roll_keeper')
        proposal = issue_body(preview(client, group), reason='配套末卷按原卷发出', approval_action='SUBMIT',
            items=[dict(original_id=b['id'], batch_id=rolls['60']['id'], mode='WHOLE', quantity='60')])
        submitted = client.post(group_url + '/issue', json=proposal)
        assert submitted.status_code == 200, submitted.text
        rejected_id = submitted.json()['approval']['id']
        assert submitted.json()['documents'] == []
        login_as(client, 'admin')
        moved = post(client, payload(client, 'TRANSFER', batch_id=rolls['60']['id'], quantity='60', location='A02'))
        login_as(client, 'roll_supervisor')
        returned = client.post(BASE + '/fabric/issue-approvals/' + rejected_id, json=decision)
        assert returned.status_code == 200, returned.text
        assert returned.json()['status'] == 'RETURNED' and returned.json()['documents'] == []
        assert sum(Decimal(row['quantity']) for row in workspace(client)['stock']) == 110
        login_as(client, 'roll_keeper')
        replay = client.post(group_url + '/issue', json=proposal).json()
        assert replay['approval']['status'] == 'RETURNED' and replay['documents'] == []
        reproposal = issue_body(preview(client, group), reason='重选调入 A02 的原卷', approval_action='SUBMIT',
            items=[dict(original_id=b['id'], batch_id=moved['id'], mode='WHOLE', quantity='60')])
        retry = client.post(group_url + '/issue', json=reproposal)
        assert retry.status_code == 200, retry.text
        login_as(client, 'roll_supervisor')
        approved = client.post(BASE + '/fabric/issue-approvals/' + retry.json()['approval']['id'], json=decision)
        assert approved.status_code == 200 and approved.json()['status'] == 'APPROVED', approved.text
        assert sum(Decimal(row['quantity']) for row in workspace(client)['stock']) == 50

        login_as(client, 'admin')

        semi = dict(process_state='车缝完成', unit='件')
        incoming = post(client, payload(client, 'RECEIPT', 'semi', quantity='120', **semi), 'semi')
        request = post(client, payload(client, 'REQUEST', 'semi', quantity='100', **semi), 'semi')
        post(client, payload(client, 'ISSUE', 'semi', original_id=request['id'], batch_id=incoming['id'],
                             quantity='70', **semi), 'semi')
        post(client, payload(client, 'ISSUE', 'semi', original_id=request['id'], batch_id=incoming['id'],
                             quantity='40', **semi), 'semi', 409)
        assert workspace(client, 'semi')['stock'][0]['quantity'] == '50'


def test_one_roll_two_segments_cut_transfer_and_original_reversal(monkeypatch):
    from decimal import Decimal
    from uuid import uuid4

    from test_fabric_procurement import book, row, stored
    from test_fabric_procurement_tracking import save
    from test_fabric_receiving import receive, request
    from test_molding_sample_api import login_as
    from test_warehouse_operations import BASE, payload, post, workspace
    from warehouse_location_fixtures import make_client

    def physical(result, identifier):
        return next(item for item in result['stock'] if item['id'] == identifier)

    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        save(client, book([row(采购明细ID='ROLL-CAP', 订单数量=42, 交货明细='', 入库数量=0)]))
        line, = stored(client)['items']
        result = receive(client, line, request(line, delivery_quantity='62', unit_price='8', currency='CNY',
            price_unit='码', difference_reason='供应商多送 20 码', batches=[
                dict(quantity='12', location='A01', dye_lot='ROLL-CAP', roll_no='R-12'),
                dict(quantity='50', location='A01', dye_lot='ROLL-CAP', roll_no='R-50'),
            ]))
        assert result.status_code == 200, result.text
        receipt = result.json()
        assert receipt['amount'] == '336.00' and len(receipt['batches']) == 2
        from app.services.fabric_dashboard import receipt_totals
        from app.services.warehouse_operations import projection
        from app.db import SessionLocal
        with SessionLocal() as db:
            _, entries = projection(db, 'fabric')
            assert receipt_totals(db, entries, receipt['receipt_date'])['priced'] == [{'currency': 'CNY', 'amount': '336.00'}]
        big = next(row['id'] for row in receipt['batches'] if row['roll_no'] == 'R-50')
        assert physical(workspace(client), big)['valuation_segments'] == dict(priced_quantity='30', free_quantity='20')

        day = receipt['receipt_date']
        command = dict(factory_id='huakang-c', request_id=str(uuid4()), business_date=day,
                       expected_revision=workspace(client)['revision'], counterparty='印尼专员测试', destination='INDONESIA',
                       source_no='M3-PAPER-OUT',
                       items=[dict(batch_id=big, quantity='40', mode='CUT')])
        result = client.post(BASE + '/fabric/roll-issues', json=command)
        assert result.status_code == 200, result.text
        operation, = result.json()['documents']
        evidence = operation['data']
        assert evidence['issue_destination'] == 'INDONESIA'
        assert evidence['source_no'] == 'M3-PAPER-OUT'
        assert evidence['moved_segments'] == dict(priced_quantity='30', free_quantity='10')
        assert evidence['roll_flow']['remainder_batch_id'] == big
        assert physical(workspace(client), big)['valuation_segments'] == dict(priced_quantity='0', free_quantity='10')
        correction = post(client, payload(client, 'CORRECTION', original_id=operation['id'], business_date=day))
        assert correction['data']['restored_segments'] == evidence['moved_segments']
        assert physical(workspace(client), big)['quantity'] == '50'

        # The stock ledger now opens the normal quantity form for physical rolls too.
        quantity_issue = post(client, payload(client, 'ISSUE', batch_id=big, quantity='40', business_date=day))
        assert quantity_issue['data']['lot'] == 'ROLL-CAP' and quantity_issue['data']['roll_no'] == 'R-50'
        assert quantity_issue['data']['moved_segments'] == evidence['moved_segments']
        assert quantity_issue['data']['roll_flow']['remainder_batch_id'] == big
        assert quantity_issue['data']['roll_flow']['remaining_quantity'] == '10'
        assert physical(workspace(client), big)['valuation_segments'] == dict(priced_quantity='0', free_quantity='10')
        post(client, payload(client, 'CORRECTION', original_id=quantity_issue['id'], business_date=day))
        assert physical(workspace(client), big)['valuation_segments'] == dict(priced_quantity='30', free_quantity='20')

        transfer = post(client, payload(client, 'TRANSFER', batch_id=big, quantity='35', location='A02', business_date=day))
        snapshot = workspace(client)
        assert physical(snapshot, big)['valuation_segments'] == dict(priced_quantity='0', free_quantity='15')
        assert physical(snapshot, transfer['id'])['valuation_segments'] == dict(priced_quantity='30', free_quantity='5')
        assert sum(Decimal(row['quantity']) for row in snapshot['stock']) == 62


def test_dated_return_and_replacement_cannot_reuse_a_segment_before_it_is_restored():
    from decimal import Decimal

    import pytest
    from fastapi import HTTPException
    from app.services.fabric_daily_limits import DailyLimits
    from app.services.fabric_rolls import credit_segments, returned_segments, segments

    for kind in ('RETURN', 'SUPPLIER_REPLACEMENT'):
        daily = DailyLimits('2026-07-03', '2026-07-05')
        original = {'id': 'OUT', 'kind': 'ISSUE' if kind == 'RETURN' else 'SUPPLIER_RETURN',
                    'batch_snapshot': {'id': 'ROOT', 'received_on': '2026-07-01'},
                    'data': {'quantity': '40', 'moved_segments': segments(30, 10)}}
        first = dict(id='RET', kind=kind, business_date='2026-07-02', data={'quantity': '20', 'original_id': 'OUT'})
        first['data']['moved_segments'] = returned_segments(original, Decimal(20))
        quantity_key = 'returned_quantity' if kind == 'RETURN' else 'replaced_quantity'
        original[quantity_key] = '20'
        entries = {'OUT': original, 'RET': first}
        stock = {'RET': {'id': 'RET', 'received_on': '2026-07-02', 'quantity': '20'}}
        void = dict(id='VOID', kind='CORRECTION', data={'original_id': 'RET'}, business_date='2026-07-05')
        before = daily.before(void, stock, entries)
        credit_segments(original, first['data']['moved_segments'], -1)
        original[quantity_key] = '0'
        stock['RET']['quantity'] = '0'
        daily.after(void['business_date'], before, stock, entries)

        second = dict(id='RET2', kind=kind, business_date='2026-07-03', data={'quantity': '20', 'original_id': 'OUT'})
        stock['RET2'] = {'id': 'RET2', 'received_on': '2026-07-03', 'quantity': '20'}
        original[quantity_key] = '20'
        second['data']['moved_segments'] = returned_segments(original, Decimal(20))
        with pytest.raises(HTTPException, match='原单计价段可退补量') as error:
            daily.validate(second, stock, entries)
        assert error.value.status_code == 409


def test_labelled_split_positions_and_returned_remnants_cannot_authorize_overissue(monkeypatch):
    from uuid import uuid4

    from test_molding_sample_api import login_as
    from test_warehouse_operations import BASE, payload, post, workspace
    from warehouse_location_fixtures import make_client

    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        receipt = dict(quantity='5', lot='M3-SPLIT-LABEL', roll_no='R1', source_no='M3-ONE-DELIVERY')
        first = post(client, payload(client, 'RECEIPT', **receipt))
        post(client, payload(client, 'RECEIPT', **receipt, source_line='2', location='A02'))
        issue = post(client, payload(client, 'ISSUE', batch_id=first['id'], quantity='5'))
        returned = post(client, payload(client, 'RETURN', original_id=issue['id'], quantity='4'))
        request = post(client, payload(client, 'REQUEST', quantity='3'))
        snapshot = workspace(client)
        remaining, = [row for row in snapshot['stock'] if row['location_id'] == 'fabric-A02']
        for batch in (remaining, next(row for row in snapshot['stock'] if row['id'] == returned['id'])):
            assert not batch.get('physical_roll')
            result = client.post(BASE + '/fabric/roll-issues', json=dict(
                factory_id='huakang-c', request_id=str(uuid4()), business_date='2026-07-18',
                expected_revision=snapshot['revision'], reason='整卷判据回归',
                items=[dict(batch_id=batch['id'], original_id=request['id'], quantity=batch['quantity'], mode='WHOLE')]))
            assert result.status_code == 409 and '整卷造成' in result.text
