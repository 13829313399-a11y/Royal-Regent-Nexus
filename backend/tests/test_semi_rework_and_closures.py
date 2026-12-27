from semi_test_client import login_as
from test_warehouse_operations import payload, post, workspace
from semi_test_client import make_client


def submit(client, kind, status=200, **values):
    defaults = {'process_state': '车缝完成', 'unit': '件'}
    return post(client, payload(client, kind, 'semi', **{**defaults, **values}), 'semi', status)


def snapshot(client):
    data = workspace(client, 'semi', include_order_progress=True)
    return (
        {row['id']: row for row in data['stock']},
        {row['id']: row for row in data['documents']},
        {row['release_id']: row for row in data['order_progress']},
    )


def release(client, **values):
    return submit(client, 'SEMI_RELEASE', **{'production_no': 'P-01', 'part': '头', **values})


def test_signed_cross_month_defect_repair_and_reopen(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        plan = release(client, quantity='100')
        receipt = submit(client, 'RECEIPT', release_id=plan['id'], quantity='100')
        pack = submit(client, 'PACK_SEND', batch_id=receipt['id'], quantity='100', business_date='2026-07-29')
        from semi_packaging_fixture import source_submit

        signed = source_submit(
            client,
            'PACK_RECEIVE',
            original_id=pack['id'],
            quantity='100',
            responsible_person='包装一组',
            business_date='2026-07-31',
        )
        assert (
            '已签收可退'
            in submit(
                client,
                'DEFECT_RETURN',
                409,
                original_id=pack['id'],
                quantity='10',
                business_date='2026-07-30',
            )['detail']
        )
        defect = submit(
            client, 'DEFECT_RETURN', original_id=pack['id'], quantity='10', business_date='2026-08-01'
        )
        stock, rows, _ = snapshot(client)
        assert rows[pack['id']]['received_quantity'] == rows[signed['id']]['data']['quantity'] == '100'
        assert stock[defect['id']]['batch_bucket'] == 'DEFECT_PENDING'
        assert stock[defect['id']]['available_quantity'] == '0'
        for kind in ('ISSUE', 'PACK_SEND', 'PROCESS_SEND'):
            assert (
                '只能调仓或送修'
                in submit(client, kind, 409, batch_id=defect['id'], quantity='1', business_date='2026-08-01')[
                    'detail'
                ]
            )
        submit(client, 'CORRECTION', 403, original_id=signed['id'], business_date='2026-08-01')
        source_submit(client, 'CORRECTION', 409, original_id=signed['id'], business_date='2026-08-01')
        moved = submit(
            client,
            'TRANSFER',
            location='A02',
            batch_id=defect['id'],
            quantity='10',
            business_date='2026-08-02',
        )
        assert snapshot(client)[0][moved['id']]['batch_bucket'] == 'DEFECT_PENDING'
        sent = submit(client, 'REWORK_SEND', batch_id=moved['id'], quantity='10', business_date='2026-08-03')
        received = submit(
            client, 'REWORK_RETURN', original_id=sent['id'], quantity='8', business_date='2026-08-04'
        )
        stock, rows, progress = snapshot(client)
        assert stock[received['id']]['available_quantity'] == '8'
        assert stock[received['id']]['batch_bucket'] == 'NORMAL'
        assert stock[received['id']]['quality_status'] == 'PENDING_INSPECTION'
        result = progress[plan['id']]
        assert result['processing'] == [] and result['packaging'][0]['received'] == '100'
        assert result['stock'][0]['quantity'] == '8'
        keys = (
            'defect_returned',
            'defect_stock',
            'rework_sent',
            'rework_returned',
            'rework_closed',
            'rework_pending',
        )
        assert [result['rework'][0][key] for key in keys] == ['10', '0', '10', '8', '0', '2']
        closed = submit(
            client,
            'REWORK_CLOSE',
            original_id=sent['id'],
            quantity='',
            reason='余下两件无法修回',
            business_date='2026-08-05',
        )
        assert closed['data']['quantity'] == '2'
        assert snapshot(client)[2][plan['id']]['rework'][0]['rework_pending'] == '0'
        submit(client, 'CORRECTION', 409, original_id=sent['id'], business_date='2026-08-06')
        submit(client, 'CORRECTION', original_id=closed['id'], business_date='2026-08-06')
        assert snapshot(client)[2][plan['id']]['rework'][0]['rework_pending'] == '2'
        bad_again = submit(
            client,
            'REWORK_RETURN',
            original_id=sent['id'],
            quantity='2',
            batch_bucket='DEFECT_PENDING',
            business_date='2026-08-07',
        )
        assert snapshot(client)[0][bad_again['id']]['available_quantity'] == '0'
        new_round = submit(
            client, 'REWORK_SEND', batch_id=bad_again['id'], quantity='2', business_date='2026-08-08'
        )
        submit(client, 'CORRECTION', 409, original_id=bad_again['id'], business_date='2026-08-08')
        for target in (new_round, bad_again, received, sent, moved, defect):
            submit(client, 'CORRECTION', original_id=target['id'], business_date='2026-08-09')
        source_submit(client, 'CORRECTION', original_id=signed['id'], business_date='2026-08-09')
        stock, rows, progress = snapshot(client)
        assert progress[plan['id']]['rework'] == []
        assert rows[pack['id']]['received_quantity'] == '0'
        assert stock[received['id']]['quantity'] == stock[moved['id']]['quantity'] == '0'


def test_rework_shared_receipt_limit_and_dated_source_ancestry(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        received = submit(client, 'RECEIPT', quantity='10')
        moved = submit(
            client,
            'TRANSFER',
            location='A02',
            batch_id=received['id'],
            quantity='6',
            business_date='2026-07-21',
        )
        assert (
            '早于'
            in submit(
                client, 'REWORK_SEND', 422, batch_id=moved['id'], quantity='1', business_date='2026-07-20'
            )['detail']
        )
        decline = submit(
            client, 'REWORK_SEND', 409, batch_id=received['id'], quantity='5', business_date='2026-07-21'
        )
        assert '批次结余' in decline['detail']
        sent = submit(client, 'REWORK_SEND', batch_id=moved['id'], quantity='6', business_date='2026-07-22')
        left = submit(
            client, 'REWORK_SEND', batch_id=received['id'], quantity='4', business_date='2026-07-20'
        )
        stock, rows, _ = snapshot(client)
        assert rows[received['id']]['receipt_reworked_quantity'] == '10'
        from app.services.semi_handoffs import rework_available

        assert rework_available({**stock[moved['id']], 'quantity': '25'}, rows) == 0
        submit(client, 'CORRECTION', original_id=sent['id'], business_date='2026-07-24')
        decline = submit(
            client, 'REWORK_SEND', 409, batch_id=moved['id'], quantity='1', business_date='2026-07-23'
        )
        assert '批次结余' in decline['detail'] or '原点收可退量' in decline['detail']
        submit(client, 'REWORK_SEND', batch_id=moved['id'], quantity='6', business_date='2026-07-24')
        assert snapshot(client)[1][left['id']]['data']['rework_root_id'] == received['id']


def test_external_defect_and_receipt_can_link_without_stock_movement(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        plan = release(client)
        wrong_unit = release(client, unit='套')
        receipt = submit(client, 'RECEIPT', quantity='3')
        moved = submit(client, 'TRANSFER', location='A02', batch_id=receipt['id'], quantity='1')
        external = submit(
            client,
            'DEFECT_RETURN',
            quantity='5',
            source_no='MA07',
            counterparty='华康 B',
            business_note='客供',
            process_state='充棉完成',
        )
        sent = submit(client, 'REWORK_SEND', batch_id=external['id'], quantity='2')
        before_stock, _rows, _progress = snapshot(client)
        submit(
            client, 'RELEASE_LINK', 422, original_id=external['id'], release_id=wrong_unit['id'], quantity=''
        )
        from test_semi_receipt04 import act

        submit(client, 'RELEASE_LINK', 409, original_id=receipt['id'], release_id=plan['id'], quantity='')
        request, _ = act(
            client,
            'attribution',
            day='2026-07-18',
            original_id=receipt['id'],
            allocations=[dict(release_id=plan['id'], quantity='3')],
            evidence='原交接凭证',
            reason='核对原单及调仓',
        )
        assert request['data']['status'] == 'PENDING'
        login_as(client, 'supervisor')
        act(
            client,
            'decision',
            day='2026-07-18',
            original_id=request['id'],
            approve=True,
            reason='调仓属于同批',
        )
        login_as(client, 'admin')
        submit(client, 'RELEASE_LINK', original_id=external['id'], release_id=plan['id'], quantity='')
        submit(client, 'RELEASE_LINK', 409, original_id=external['id'], release_id=plan['id'])
        stock, rows, progress = snapshot(client)
        assert {i: row['quantity'] for i, row in before_stock.items()} == {
            i: row['quantity'] for i, row in stock.items()
        }
        assert stock[moved['id']]['release_id'] == rows[sent['id']]['data']['release_id'] == plan['id']
        assert progress[plan['id']]['received'] == '3'
        assert progress[plan['id']]['rework'][0]['defect_returned'] == '5'


def test_raw_return_overplan_and_closures_restore_existing_progress(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        plan = release(client, quantity='10')
        receipt = submit(client, 'RECEIPT', release_id=plan['id'])
        task = submit(client, 'TASK', release_id=plan['id'], quantity='4', unit='套')
        sent = submit(client, 'PROCESS_SEND', batch_id=receipt['id'], task_id=task['id'], quantity='10')
        back = submit(client, 'RETURN', original_id=sent['id'], quantity='2')
        output = submit(client, 'PROCESS_RETURN', original_id=sent['id'], quantity='5', consumed_quantity='7')
        assert output['data']['unit'] == '套' and back['data']['unit'] == '件'
        submit(client, 'PROCESS_RETURN', 409, original_id=sent['id'], quantity='1', consumed_quantity='2')
        result = snapshot(client)[2][plan['id']]
        assert result['tasks'][0]['extra_received'] == '1'
        assert result['processing'][0]['quantity'] == '1'
        closure = submit(
            client,
            'TASK_CLOSE',
            confirmed=True,
            original_id=task['id'],
            reason='任务完成',
            quantity='',
            business_date='2026-07-20',
        )
        assert snapshot(client)[2][plan['id']]['processing'] == []
        submit(client, 'CORRECTION', 409, original_id=output['id'])
        submit(client, 'CORRECTION', original_id=closure['id'], business_date='2026-07-22')
        assert (
            '业务日加工任务已结案'
            in submit(
                client, 'RETURN', 409, original_id=sent['id'], quantity='1', business_date='2026-07-21'
            )['detail']
        )
        pack = submit(client, 'PACK_SEND', batch_id=output['id'], quantity='4')
        from semi_packaging_fixture import source_submit, legacy_pack_event

        signed = source_submit(
            client, 'PACK_RECEIVE', original_id=pack['id'], quantity='1', responsible_person='包装一组'
        )
        submit(client, 'PACK_CLOSE', 403, original_id=pack['id'], reason='实际短少', quantity='')
        packed = legacy_pack_event(
            client, 'PACK_CLOSE', original_id=pack['id'], reason='历史短少', quantity=''
        )
        assert snapshot(client)[2][plan['id']]['packaging'][0]['pending'] == '0'
        submit(client, 'CORRECTION', 403, original_id=packed['id'])
        legacy_pack_event(client, 'CORRECTION', original_id=packed['id'])
        assert snapshot(client)[2][plan['id']]['packaging'][0]['pending'] == '3'
        submit(client, 'CORRECTION', 409, original_id=output['id'])
        source_submit(client, 'CORRECTION', original_id=signed['id'], business_date='2026-07-22')
        for target in (pack, output, back, sent, task):
            submit(client, 'CORRECTION', original_id=target['id'], business_date='2026-07-22')
        independent = submit(client, 'TASK')
        submit(client, 'CORRECTION', original_id=independent['id'])
        stock, rows, _ = snapshot(client)
        assert rows[independent['id']]['reversed'] and stock[receipt['id']]['quantity'] == '10'
