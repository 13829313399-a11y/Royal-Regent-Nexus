"""A stale warehouse template remains a downloadable, audited business export."""
from io import BytesIO
import json
from urllib.parse import unquote

import openpyxl

from test_molding_sample_api import make_client, login_as
from test_customer_order_goliath import european_po, template


def test_goliath_stale_warehouse_does_not_block_repeated_export(monkeypatch, tmp_path):
    import test_molding_sample_api
    monkeypatch.setattr(test_molding_sample_api, 'TEST_TMP_DIR', tmp_path)
    monkeypatch.setenv('QC_DEPARTMENT_MANAGED', 'false')
    monkeypatch.setenv('ONLINE_DOCUMENTS_ENABLED', 'false')
    source = template()
    fields = {'factory_id': 'huadeng', 'received_date': '2026-12-07'}
    files = [('po_files', ('synthetic.pdf', european_po(note_date='20-JAN-2026',
        notes=('CUSTOMER PO#: TEST-0001',)))), ('schedule_file', ('synthetic.xlsx', source))]
    with make_client(monkeypatch) as client:
        from app.services import customer_order_jobs
        monkeypatch.setattr(customer_order_jobs, 'LOCK_PATH', tmp_path / 'goliath-order-job.lock')
        login_as(client, 'admin')
        for retry in range(2):
            response = client.post('/api/customer-orders/goliath/preview-batch', data=fields, files=files)
            assert response.status_code == 200, response.text
            preview = response.json()
            assert preview['summary']['warning'] == 1
            assert preview['summary']['blocked'] == 0
            if retry:
                assert preview['warehouse_sync']['status'] == 'ERROR'
                assert '已有更新版本' in preview['warehouse_sync']['message']
            else:
                assert preview['warehouse_sync']['status'] == 'SUCCESS'
            response = client.post('/api/customer-orders/goliath/export-batch',
                data={**fields, 'confirmed': 'true', 'preview_fingerprint': preview['preview_fingerprint']},
                files=files)
            assert response.status_code == 200, response.text[:500]
            assert response.headers['x-export-audit-id']
            assert json.loads(unquote(response.headers['x-warehouse-sync']))['status'] == 'SUCCESS'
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
