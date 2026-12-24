from io import BytesIO

import openpyxl
import pytest
from fastapi import HTTPException

from app.api import customer_order_ledger as api
from app.services import customer_order_history as history
from test_customer_order_ledger import client, db, engine, get_current_user, ingest, preview, user


BASE = '/api/customer-order-ledger/export-heyuan'


@pytest.mark.parametrize('factory', ['huakang-a', 'huakang-c', 'huakang-d', 'huaxing', 'huadeng'])
def test_export_filters_and_preserves_partial_status(factory, db, client):
    client.test_app.dependency_overrides[get_current_user] = lambda: user(['read', 'export'], factory=factory)
    payload = preview(factory)
    payload['rows'][0].update(note='=1+1', product_name_en='test')
    row = ingest(db, payload)
    row.shipped_quantity = 200
    ingest(db, preview(factory, reference='unrelated'))
    caps = client.get('/api/customer-order-ledger/capabilities', params={'factory_id': factory})
    assert caps.json()['ledger_export']
    response = client.post(BASE, params=dict(factory_id=factory, customer_code='buzzbee', view='shipped', q='000123'))
    assert response.status_code == 200, response.text[:150]
    book = openpyxl.load_workbook(BytesIO(response.content))
    assert book.sheetnames[:3] == ['接单表', '正单评审表', 'ITEM表']
    for name in book.sheetnames[:3]:
        assert book[name]['A4'].value == '未走货订单'
        cells = list(book[name].rows)[4]
        assert [c.value for c in cells][-3:] == [200, 9800, 1]
        assert any(c.data_type == 's' and c.value == '=1+1' for c in cells)
    assert book['接单表']['N5'].value == 5.5
    assert book['ITEM表']['E5'].value == '000123'
    assert book['ITEM表']['H5'].value == '000045'
    assert book['ITEM表']['K5'].value == 10000
    with pytest.raises(HTTPException, match='单个客户'):
        history.parse_workbook(response.content, factory=factory, customer='maxx')
    assert client.post(BASE, params=dict(factory_id=factory, q='no-such-order')).status_code == 422
    if factory == 'huaxing':
        rows, _ = history.parse_workbook(response.content, factory=factory, customer='buzzbee')
        assert len(rows) == 1 and rows[0]['section'] == 'unshipped'
        assert rows[0]['data']['unit_price_hkd'] == '5.5'


def test_export_requires_both_grants_and_rechecks_after_generation(client, db, monkeypatch):
    ingest(db)
    params = dict(factory_id='huaxing')
    for permissions in (['read'], ['export']):
        client.test_app.dependency_overrides[get_current_user] = lambda: user(permissions)
        assert client.post(BASE, params=params).status_code == 403
    client.test_app.dependency_overrides[get_current_user] = lambda: user(['read', 'export'])
    assert client.post(BASE, params={'factory_id': 'huadeng'}).status_code == 403
    monkeypatch.setattr(api, 'refresh_history_user', lambda request, db: user(['read']))
    assert client.post(BASE, params=params).status_code == 403
    client.test_app.dependency_overrides[get_current_user] = lambda: user(['read', 'export'], factory='huakang-b')
    assert client.post(BASE, params={'factory_id': 'huakang-b'}).status_code == 403


@pytest.mark.parametrize('po,customer_po,expected', [('C01', '00009', '00009'), ('C01', '', 'C01'), ('A01', 'A02', 'A01')])
def test_casdon_order_po_survives_ledger_export(db, po, customer_po, expected):
    from app.services.customer_ledger_export import export_factory_heyuan, snapshot
    p = preview('huadeng', reference='C01')
    p.update(customer_code='casdon', customer_name='Casdon')
    p['rows'][0].update(contract_no='C01', po_no=po, end_customer_po=customer_po)
    ingest(db, p)
    content = export_factory_heyuan('huadeng', snapshot(db, 'huadeng', '', 'all', ''))
    book = openpyxl.load_workbook(BytesIO(content), read_only=True)
    assert book['ITEM表']['F5'].value == expected
    assert book['接单表']['E5'].value == book['正单评审表']['E5'].value == expected
    assert book['ITEM表']['D5'].value == 'C01'
