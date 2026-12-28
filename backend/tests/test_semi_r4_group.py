from uuid import uuid4
from semi_test_client import login_as
from semi_test_client import make_client
from test_semi_rework_and_closures import submit
from test_warehouse_operations import workspace

BASE = '/api/warehouse-operations/semi'


def test_r4_atomic_same_order_group(monkeypatch):
    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        r1 = submit(c, 'RECEIPT', item_code='00017', production_no='SC-01', quantity='10')
        r2 = submit(c, 'RECEIPT', item_code='00018', production_no='SC-01', quantity='8')
        a = submit(c, 'REQUEST', item_code='00017', production_no='SC-01', quantity='6')
        b = submit(c, 'REQUEST', item_code='00018', production_no='SC-01', quantity='3')
        other = submit(c, 'REQUEST', item_code='00018', production_no='SC-02', quantity='3')
        before = workspace(c, 'semi')

        def body(q2, rid=b['id']):
            return {
                'factory_id': 'huakang-c',
                'request_id': str(uuid4()),
                'expected_revision': before['revision'],
                'business_date': '2026-07-18',
                'counterparty': '车间一',
                'reason': '模拟配套',
                'items': [
                    {'original_id': a['id'], 'batch_id': r1['id'], 'quantity': '4', 'counterparty': '车间一'},
                    {'original_id': rid, 'batch_id': r2['id'], 'quantity': q2, 'counterparty': '车间一'},
                ],
            }

        assert c.post(BASE + '/issues/bulk', json=body('4')).status_code == 409
        after = workspace(c, 'semi')
        assert before['stock'] == after['stock'] and before['revision'] == after['revision']
        assert c.post(BASE + '/issues/bulk', json=body('3', other['id'])).status_code == 422
        p = body('2')
        response = c.post(BASE + '/issues/bulk', json=p)
        assert response.status_code == 200, response.text
        assert c.post(BASE + '/issues/bulk', json=p).json() == response.json()
        after = workspace(c, 'semi')
        stock = {r['id']: r['quantity'] for r in after['stock']}
        docs = {r['id']: r for r in after['documents']}
        assert (
            stock[r1['id']],
            stock[r2['id']],
            docs[a['id']]['issued_quantity'],
            docs[b['id']]['issued_quantity'],
        ) == ('6', '6', '4', '2')
        login_as(c, 'readonly')
        assert c.post(BASE + '/issues/bulk', json={**p, 'request_id': str(uuid4())}).status_code == 403


def test_r4_movements_download_uses_filters_and_native_numeric_cells(monkeypatch):
    from openpyxl import load_workbook
    from io import BytesIO

    with make_client(monkeypatch) as c:
        login_as(c, 'keeper')
        r = submit(
            c, 'RECEIPT', item_code='00017', production_no='SC-EXPORT', source_no='M-001', quantity='10'
        )
        i = submit(c, 'ISSUE', batch_id=r['id'], source_no='M-002', quantity='4')
        submit(c, 'RETURN', original_id=i['id'], source_no='M-003', quantity='2')
        submit(c, 'TRANSFER', batch_id=r['id'], source_no='M-004', location='A02', quantity='3')
        rev = workspace(c, 'semi')['revision']
        p = {'factory_id': 'huakang-c', 'version': rev, 'search': '00017'}
        response = c.get(BASE + '/documents/export', params=p)
        assert response.status_code == 200, response.text
        ws = load_workbook(BytesIO(response.content)).active
        rows = list(ws.iter_rows(min_row=2, values_only=True))
        assert all(r[5] == '00017' for r in rows)
        assert sum(row[10] for row in rows) == 8
        assert next(row for row in rows if row[2] == '调仓')[10] == 0
        assert c.get(BASE + '/documents/export', params={**p, 'version': rev - 1}).status_code == 409
        login_as(c, 'other')
        assert c.get(BASE + '/documents/export', params=p).status_code == 403
