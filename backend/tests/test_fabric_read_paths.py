from decimal import Decimal
import importlib

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from test_warehouse_operations import BASE, login_as, make_client, payload, post, workspace


def test_read_snapshot_allows_wal_commit_and_keeps_related_reads_together(tmp_path):
    from app.services.warehouse_operations import read_snapshot
    engine = create_engine('sqlite:///' + (tmp_path / 'snapshot.db').as_posix())
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql('PRAGMA journal_mode=WAL')
            for table in ('warehouse_qty', 'cutting_qty'):
                conn.exec_driver_sql(f'CREATE TABLE {table}(quantity INTEGER)')
                conn.exec_driver_sql(f'INSERT INTO {table} VALUES (0)')
        with Session(engine) as db, read_snapshot(db) as reader:
            conn = reader.connection()
            assert conn.exec_driver_sql('SELECT quantity FROM warehouse_qty').scalar_one() == 0
            with engine.begin() as writer:
                writer.exec_driver_sql('UPDATE warehouse_qty SET quantity = -1')
                writer.exec_driver_sql('UPDATE cutting_qty SET quantity = 1')
            assert conn.exec_driver_sql('SELECT quantity FROM cutting_qty').scalar_one() == 0
        with engine.connect() as fresh:
            assert fresh.exec_driver_sql('SELECT quantity FROM cutting_qty').scalar_one() == 1
    finally:
        engine.dispose()


def test_pending_summary_matches_full_projection_without_reading_stock(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        params = {'factory_id': 'huakang-c'}
        url = BASE + '/fabric/pending-requests'
        receipt = post(client, payload(client, 'RECEIPT'))
        requests = [post(client, payload(client, 'REQUEST', quantity='2.000000', production_no='P01',
                                         business_date=f'2026-07-{day}')) for day in (17, 18, 15, 18, 16)]
        def issue(index, qty):
            return post(client, payload(client, 'ISSUE', original_id=requests[index]['id'],
                                        batch_id=receipt['id'], quantity=qty))
        issue(2, '2')
        void = issue(1, '1.250')
        post(client, payload(client, 'CORRECTION', original_id=void['id']))
        issue(1, '0.000001')
        records = [r for r in workspace(client)['documents'] if r['kind'] == 'REQUEST']
        expected = sorted((r for r in records if Decimal(r['data']['quantity']) > Decimal(r['issued_quantity'])),
                          key=lambda r: (r['business_date'], r['sequence']), reverse=True)
        wh = importlib.import_module('app.services.warehouse_operations')
        def unexpected_inventory_read(*args):
            raise AssertionError('pending request summary read inventory')
        monkeypatch.setattr(wh, 'initial_stock', unexpected_inventory_read)
        reply = client.get(url, params=params)
        assert reply.status_code == 200 and reply.headers['cache-control'] == 'no-store'
        summary = reply.json()
        assert summary['total'] == len(expected) == 4
        assert [r['id'] for r in summary['items']] == [r['id'] for r in expected[:3]]
        assert summary['items'][1]['remaining'] == '1.999999'
        queue = client.get(url, params={**params, 'include_queue': True}).json()
        assert [r['id'] for r in queue['items']] == [r['id'] for r in expected]
        assert [r['id'] for r in queue['items'] if r['processing_status'] == 'PARTIAL'] == [requests[1]['id']]
        assert client.get(url, params={'factory_id': 'huakang-d'}).status_code == 422
        api = importlib.import_module('app.api.warehouse_operations')
        monkeypatch.setattr(api, 'can', lambda *args: False)
        assert client.get(url, params=params).status_code == 403
