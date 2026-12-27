"""Semi notice-based controls, disposition and snapshot pagination."""

import importlib

from semi_test_client import login_as
from test_semi_rework_and_closures import release, snapshot, submit
from test_warehouse_operations import payload
from semi_test_client import make_client


URL = '/api/warehouse-operations/semi/documents'
FACTORY = {'factory_id': 'huakang-c'}


def test_notice_hold_release_transfer_historical_and_correction(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        receipt = submit(client, 'RECEIPT', quantity='10')
        task = submit(client, 'TASK', quantity='10')
        hold = submit(
            client,
            'STOCK_HOLD',
            batch_id=receipt['id'],
            quantity='',
            reason='接质检通知暂缓发料',
            responsible_person='质检确认人',
            business_date='2026-07-20',
        )
        assert hold['data']['responsible_person'] == '质检确认人'
        assert snapshot(client)[0][receipt['id']]['available_quantity'] == '0'
        for kind in ('ISSUE', 'PACK_SEND', 'PROCESS_SEND'):
            error = submit(
                client,
                kind,
                409,
                batch_id=receipt['id'],
                task_id=task['id'],
                quantity='1',
                business_date='2026-07-21',
            )
            assert '暂停' in error['detail']
        moved = submit(
            client,
            'TRANSFER',
            batch_id=receipt['id'],
            location='A02',
            quantity='2',
            business_date='2026-07-21',
        )
        assert snapshot(client)[0][moved['id']]['quality_status'] == 'HOLD'
        submit(client, 'REWORK_SEND', batch_id=receipt['id'], quantity='1', business_date='2026-07-21')
        submit(client, 'CORRECTION', 409, original_id=hold['id'], business_date='2026-07-21')
        unhold = submit(
            client,
            'STOCK_RELEASE',
            batch_id=receipt['id'],
            quantity='',
            reason='按复查通知恢复',
            business_date='2026-07-23',
        )
        assert snapshot(client)[0][receipt['id']]['available_quantity'] == '7'
        error = submit(client, 'ISSUE', 409, batch_id=receipt['id'], quantity='1', business_date='2026-07-22')
        assert '所选业务日' in error['detail']
        submit(client, 'CORRECTION', original_id=unhold['id'], business_date='2026-07-24')
        assert snapshot(client)[0][receipt['id']]['available_quantity'] == '0'
        api = importlib.import_module('app.api.warehouse_operations')
        with monkeypatch.context() as role:
            role.setattr(
                api, 'can', lambda actor, permission, *args: permission.endswith((':read', ':operate'))
            )
            submit(
                client, 'STOCK_RELEASE', 403, batch_id=receipt['id'], quantity='', business_date='2026-07-24'
            )


def test_defect_disposition_and_paged_filter_with_snapshot(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        plan = release(client, quantity='10')
        defect = submit(client, 'DEFECT_RETURN', release_id=plan['id'], quantity='10')
        convert = submit(
            client,
            'DEFECT_TO_NORMAL',
            batch_id=defect['id'],
            quantity='4',
            location='A02',
            business_date='2026-07-20',
        )
        scrap = submit(
            client,
            'DEFECT_SCRAP',
            batch_id=defect['id'],
            quantity='3',
            business_date='2026-07-21',
            responsible_person='报废确认人',
        )
        stock, _, progress = snapshot(client)
        assert stock[convert['id']]['available_quantity'] == '4'
        assert stock[convert['id']]['location_id'] == 'semi-A02'
        assert stock[defect['id']]['quantity'] == '3' and stock[defect['id']]['available_quantity'] == '0'
        assert progress[plan['id']]['rework'][0]['defect_scrapped'] == '3'
        assert progress[plan['id']]['rework'][0]['defect_to_normal'] == '4'
        submit(client, 'DEFECT_SCRAP', 409, batch_id=defect['id'], quantity='4', business_date='2026-07-19')
        submit(client, 'CORRECTION', original_id=scrap['id'], business_date='2026-07-22')
        submit(client, 'CORRECTION', original_id=convert['id'], business_date='2026-07-22')
        stock, docs, progress = snapshot(client)
        assert stock[defect['id']]['quantity'] == '10' and stock[convert['id']]['quantity'] == '0'
        assert progress[plan['id']]['rework'][0]['defect_scrapped'] == '0'
        actor = docs[scrap['id']]['actor_name']

        def page(**filters):
            result = client.get(URL, params={**FACTORY, **filters})
            assert result.status_code == 200, result.text
            return result.json()

        first = page(view='activity', page_size=1)
        second = page(view='activity', page_size=1, page=2)
        meta = page(view='activity', kind='MASTER_LOCATION', page_size=100)
        assert meta['total'] == 11 and all(
            r['read_only'] and r['data']['source_meta']['reference'] for r in meta['rows']
        )
        assert all(
            r['data']['source_meta']['master_targets']
            and all(set(t) == {'id', 'code'} for t in r['data']['source_meta']['master_targets'])
            for r in meta['rows']
        )
        activity_total = len(docs) + meta['total']
        assert (
            first['total'] == second['total'] == activity_total
            and first['rows'][0]['id'] != second['rows'][0]['id']
        )
        key_events = [
            r
            for r in docs.values()
            if r['kind'] in {'DEFECT_SCRAP', 'CORRECTION', 'STOCK_HOLD', 'STOCK_RELEASE'}
        ]
        focused = page(view='activity', focus=True, page_size=1)
        assert focused['total'] == first['focus_total'] == len(key_events) > 1
        last = page(view='activity', focus=True, page_size=1, page=focused['total'])
        assert last['rows'][0]['id'] != focused['rows'][0]['id'] and last['rows'][0]['id'] in {
            r['id'] for r in key_events
        }
        assert page(view='activity', focus=True, kind='MASTER_LOCATION')['total'] == 0
        assert (
            page(view='activity', focus=True, kind='DEFECT_SCRAP', actor=actor)['rows'][0]['id']
            == scrap['id']
        )
        result = page(
            view='movements',
            kind='DEFECT_SCRAP',
            state='REVERSED',
            actor=actor,
            search='报废确认人',
            date_from='2026-07-21',
            date_to='2026-07-21',
        )
        assert result['total'] == 1 and result['rows'][0]['id'] == scrap['id']
        assert page(view='movements', kind='DEFECT_SCRAP', state='ACTIVE')['total'] == 0
        assert client.get(URL, params={**FACTORY, 'page_size': 101}).status_code == 422

        db_module = importlib.import_module('app.db')
        queries = importlib.import_module('app.services.semi_queries')
        api = importlib.import_module('app.api.warehouse_operations')
        service = importlib.import_module('app.services.warehouse_operations')
        auth = importlib.import_module('app.models.auth')
        schema = importlib.import_module('app.schemas.warehouse_operations')
        from sqlalchemy import select

        with db_module.engine.connect() as conn:
            assert conn.exec_driver_sql('PRAGMA journal_mode=WAL').scalar().lower() == 'wal'
        command = payload(client, 'REQUEST', 'semi', unit='件', process_state='车缝完成')
        original = queries.page

        def add_during_read(reader, *args, **kwargs):
            revision = service.ledger_sequence(reader, 'semi')
            with db_module.SessionLocal() as writer:
                user = writer.scalar(select(auth.AuthUser).where(auth.AuthUser.username == 'admin'))
                added = service.post(writer, user, 'semi', schema.WarehouseDocumentRequest(**command))
                assert added['sequence'] > revision
            return original(reader, *args, **kwargs)

        with monkeypatch.context() as scope:
            scope.setattr(queries, 'page', add_during_read)
            assert page()['total'] == activity_total
        assert page()['total'] == activity_total + 1
        monkeypatch.setattr(api, 'can', lambda *args: False)
        assert client.get(URL, params=FACTORY).status_code == 403
