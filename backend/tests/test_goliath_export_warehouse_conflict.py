"""A stale warehouse template remains a downloadable, audited business export."""
from hashlib import sha256
from io import BytesIO
import json
from urllib.parse import unquote

import openpyxl

from test_customer_order_carton_schedule import warehouse_counts
from test_customer_order_goliath import european_po, template
from test_molding_sample_api import make_client, login_as


def test_goliath_stale_warehouse_does_not_block_repeated_export(monkeypatch, tmp_path):
    import test_molding_sample_api
    monkeypatch.setattr(test_molding_sample_api, 'TEST_TMP_DIR', tmp_path)
    monkeypatch.setenv('QC_DEPARTMENT_MANAGED', 'false')
    monkeypatch.setenv('ONLINE_DOCUMENTS_ENABLED', 'false')
    source = template()
    fields = {'factory_id': 'huadeng', 'received_date': '2026-12-07'}
    files = [('po_files', ('synthetic.pdf', european_po(note_date='20-JAN-2026',
        notes=('CUSTOMER PO#: TEST-0001',)))), ('schedule_file', ('synthetic.xlsx', source))]
    audit_hashes = {}
    with make_client(monkeypatch) as client:
        from app.services import customer_order_carton_schedule, customer_order_jobs

        monkeypatch.setattr(customer_order_jobs, 'LOCK_PATH', tmp_path / 'goliath-order-job.lock')
        login_as(client, 'admin')
        # The second export finishes late despite having started before the first.
        publication_order = (
            ('2026-12-07T13:00:00.000000+00:00', 'SUCCESS'),
            ('2026-12-07T12:00:00.000000+00:00', 'SKIPPED'),
        )
        for started_at, expected_sync in publication_order:
            before_preview = warehouse_counts()
            response = client.post('/api/customer-orders/goliath/preview-batch', data=fields, files=files)
            assert response.status_code == 200, response.text
            preview = response.json()
            assert preview['summary']['warning'] == 1
            assert preview['summary']['blocked'] == 0
            assert 'warehouse_sync' not in preview
            assert warehouse_counts() == before_preview

            monkeypatch.setattr(customer_order_carton_schedule, 'order_request_started_at', lambda: started_at)
            response = client.post('/api/customer-orders/goliath/export-batch',
                data={**fields, 'confirmed': 'true', 'preview_fingerprint': preview['preview_fingerprint']},
                files=files)
            assert response.status_code == 200, response.text[:500]
            audit_id = response.headers['x-export-audit-id']
            assert audit_id and audit_id not in audit_hashes
            audit_hashes[audit_id] = sha256(response.content).hexdigest()
            assert response.headers['x-content-sha256'] == audit_hashes[audit_id]

            warehouse = json.loads(unquote(response.headers['x-warehouse-sync']))
            assert warehouse['status'] == expected_sync, warehouse
            if expected_sync == 'SUCCESS':
                assert warehouse['batch_id'] and warehouse['duplicate'] is False
                batches, writes = warehouse_counts()
                assert batches == before_preview[0] + 1
                assert writes.get('IMPORT_BATCH_CREATED', 0) == before_preview[1].get('IMPORT_BATCH_CREATED', 0) + 1
            else:
                assert '已有更新' in warehouse['message']
                assert 'retry_token' not in warehouse
                assert warehouse_counts() == before_preview

            book = openpyxl.load_workbook(BytesIO(response.content))
            sheet = book['ITEM表']
            rows = [r for r in range(4, sheet.max_row + 1) if sheet.cell(r, 4).value == 'T_10130-PEU25_00642']
            assert len(rows) == 1
            assert sheet.cell(rows[0], 6).value == 'TEST-0001'
            assert sheet.cell(rows[0], 11).value == 30000

        from app.db import SessionLocal
        from app.models.customer_order import CustomerOrderExportAudit
        from sqlalchemy import select
        with SessionLocal() as db:
            audits = db.scalars(select(CustomerOrderExportAudit)).all()
            assert len(audits) == 2
            assert all(a.customer_code == 'goliath' and a.factory_id == 'huadeng' for a in audits)
            assert {a.id: a.output_sha256 for a in audits} == audit_hashes
