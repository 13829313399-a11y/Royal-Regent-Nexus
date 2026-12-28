import importlib
from uuid import uuid4

from semi_test_client import login_as
from test_warehouse_operations import BASE, payload, post, quality, workspace
from semi_test_client import make_client


def test_semi_backdate_checks_between_days_and_transfer_start(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')

        def submit(kind, status=200, **values):
            return post(
                client,
                payload(client, kind, 'semi', **{'process_state': '车缝完成', **values}),
                'semi',
                status,
            )

        received = submit('RECEIPT', quantity='10')
        out = submit('ISSUE', batch_id=received['id'], quantity='4', business_date='2026-07-20')
        submit('CORRECTION', original_id=out['id'], business_date='2026-07-21')
        rejected = submit('ISSUE', 409, batch_id=received['id'], quantity='7', business_date='2026-07-19')
        assert '批次结余不足' in rejected['detail']
        submit('ISSUE', batch_id=received['id'], quantity='6', business_date='2026-07-19')
        moved = submit(
            'TRANSFER', batch_id=received['id'], quantity='3', business_date='2026-07-22', location='A02'
        )
        rejected = submit('ISSUE', 409, batch_id=moved['id'], quantity='1', business_date='2026-07-21')
        assert '起账日' in rejected['detail']
        submit('ISSUE', batch_id=moved['id'], quantity='1', business_date='2026-07-22')


def test_semi_backdate_checks_quotas_quality_and_task_plan(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')

        def submit(kind, status=200, **values):
            return post(
                client,
                payload(client, kind, 'semi', **{'process_state': '车缝完成', **values}),
                'semi',
                status,
            )

        received = submit('RECEIPT', quantity='25')
        request = submit('REQUEST', quantity='5')
        issue = submit(
            'ISSUE',
            batch_id=received['id'],
            original_id=request['id'],
            quantity='5',
            business_date='2026-07-20',
        )
        submit('CORRECTION', original_id=issue['id'], business_date='2026-07-21')
        assert (
            '领料申请剩余额度'
            in submit(
                'ISSUE',
                409,
                batch_id=received['id'],
                original_id=request['id'],
                quantity='1',
                business_date='2026-07-19',
            )['detail']
        )
        task = submit('TASK', quantity='4', process_state='充棉完成')
        sent = submit('PROCESS_SEND', batch_id=received['id'], task_id=task['id'], quantity='9')
        submit(
            'PROCESS_RETURN',
            original_id=sent['id'],
            quantity='3',
            consumed_quantity='5',
            business_date='2026-07-21',
        )
        submit(
            'PROCESS_RETURN',
            original_id=sent['id'],
            quantity='2',
            consumed_quantity='1',
            business_date='2026-07-20',
        )
        assert (
            next(row for row in workspace(client, 'semi')['documents'] if row['id'] == task['id'])[
                'received_quantity'
            ]
            == '5'
        )
        assert (
            '累计核销量超过原发出量'
            in submit(
                'PROCESS_RETURN',
                409,
                original_id=sent['id'],
                quantity='1',
                consumed_quantity='5',
                business_date='2026-07-20',
            )['detail']
        )
        packed = submit('PACK_SEND', batch_id=received['id'], quantity='5', counterparty='包装一组')
        from semi_packaging_fixture import source_submit

        submit('PACK_RECEIVE', 403, original_id=packed['id'], quantity='1', responsible_person='仓管禁止代签')
        source_submit(
            client,
            'PACK_RECEIVE',
            original_id=packed['id'],
            quantity='3',
            responsible_person='接收人',
            business_date='2026-07-21',
        )
        submit('RETURN', 409, original_id=packed['id'], quantity='3', business_date='2026-07-20')
        submit('RETURN', original_id=packed['id'], quantity='2', business_date='2026-07-20')
        restricted = submit('RECEIPT', quantity='5')
        quality(client, restricted['id'], 'semi', 'HOLD')
        quality(client, restricted['id'], 'semi', 'QUALIFIED', business_date='2026-07-21')
        assert (
            '质量限制'
            in submit('ISSUE', 409, batch_id=restricted['id'], quantity='1', business_date='2026-07-20')[
                'detail'
            ]
        )
        submit('ISSUE', batch_id=restricted['id'], quantity='1', business_date='2026-07-21')


def test_semi_lock_and_bulk_revision_are_independent_of_fabric_and_metadata(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        service = importlib.import_module('app.services.warehouse_operations')
        old_lock = service.procurement.lock_factory
        calls = []
        monkeypatch.setattr(
            service.procurement, 'lock_factory', lambda db: (calls.append('fabric'), old_lock(db))[1]
        )
        post(client, payload(client, 'RECEIPT'))
        one = post(client, payload(client, 'RECEIPT', 'semi', process_state='车缝完成'), 'semi')
        two = post(client, payload(client, 'RECEIPT', 'semi', process_state='车缝完成'), 'semi')
        abandoned = payload(client, 'ISSUE', 'semi', batch_id=one['id'], quantity='1')
        assert client.post(BASE + '/semi/documents/recover', json=abandoned).json()['state'] == 'abandoned'
        assert (
            client.post(
                BASE + '/semi/locations/bulk',
                json={
                    'factory_id': 'huakang-c',
                    'request_id': str(uuid4()),
                    'warehouse': '实验仓',
                    'bins': 'B01-B02',
                },
            ).status_code
            == 200
        )
        assert workspace(client, 'semi')['revision'] == two['sequence']
        bulk = {
            'factory_id': 'huakang-c',
            'request_id': str(uuid4()),
            'expected_revision': two['sequence'],
            'business_date': '2026-07-18',
            'counterparty': '车间',
            'items': [{'batch_id': doc['id'], 'quantity': '1'} for doc in (one, two)],
        }
        response = client.post(BASE + '/semi/issues/bulk', json=bulk)
        assert response.status_code == 200, response.text
        rows = response.json()['documents']
        assert [row['sequence'] for row in rows] == [two['sequence'] + 3, two['sequence'] + 4]
        assert [row['data']['expected_revision'] for row in rows] == [two['sequence'], rows[0]['sequence']]
        assert client.post(BASE + '/semi/issues/bulk', json=bulk).json() == response.json()
        assert calls == ['fabric']
