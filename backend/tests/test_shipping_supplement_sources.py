import json
from dataclasses import replace
from io import BytesIO

from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.shipping_mail import router
from app.db import get_db
from app.models.shipping_mail import ShippingGeneratedDoc, ShippingTask
from app.services import shipping_w217
from app.services.auth import AuthContext, AuthGrantContext, get_current_user


def test_select_exact_saved_truck_and_export_shipment_advice():
    engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
    for model in (ShippingGeneratedDoc, ShippingTask):
        model.__table__.create(engine)
    permissions = frozenset({'shipping:read', 'shipping:import'})
    user = AuthContext(
        id='user', username='tester', display_name='船务', roles=('船务',), role_codes=('shipping',),
        permissions=permissions, factory_scopes=('huaxing',), department_scopes=('*',),
        grants=(AuthGrantContext('shipping', '船务', 'huaxing', '*', permissions),),
    )

    def session():
        with Session(engine) as db:
            yield db

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = session
    app.dependency_overrides[get_current_user] = lambda: user
    params = {'factory_id': 'huaxing'}
    root = '/api/shipping/loading-sheets'
    sources = f'{root}/supplement/truck-sources'
    header = {'sheetDate': '2026-10-31', 'brand': 'Brand', 'truckHead': 'W217', 'soNo': 'fallback'}
    first = dict(contract='0004', filingCode='A01', cartons=5, quantity=999, piecesPerCarton=3,
                 so='007', country='美国', po='008', boards=1, grossPerCarton=1.5, cartonVolume=3.534)
    second = {**first, 'contract': '0005', 'so': '009', 'cartons': 2, 'po': ''}
    third = dict(declareCode='B', quantity=0, cartons=0, grossPerCarton=0, cartonVolume=0)
    with TestClient(app) as client:
        def save_w(lines):
            saved = client.post(f'{root}/w217/export', json={**params, 'header': header, 'lines': lines})
            assert saved.status_code == 200
            return client.get(sources, params=params).json()['records'][0]['id']

        chosen = save_w([first, second, {'remark': '另附柜号', 'blankAfter': True}, third])
        latest = save_w([{**first, 'contract': 'other'}])
        with Session(engine) as db:
            for factory, source, cargos in (
                ('huaxing', 'schedule', [('0005', 'A01', '00019'), ('0005', 'a01', '00019'),
                                         ('0005', 'A010', 'other'), ('5', 'A01', 'other'),
                                         ('0006', 'A01', 'one'), ('0006', 'A01', 'two')]),
                ('huadeng', 'schedule', [('0005', 'A01', 'foreign'), ('0007', 'A01', 'foreign')]),
                ('huaxing', 'manual', [('0007', 'A01', 'manual')]),
            ):
                db.add(ShippingTask(id=f'{factory}-{source}', factory_id=factory, source=source,
                        source_group_key=f'{factory}-{source}', so_number='', customer='', container_type='',
                        port='', destination_country='', shipment_mode='', status='created', planned_ship_date='',
                        si_deadline='', cutoff_date='', warnings_json='[]', created_at='2026-10-31', updated_at='2026-10-31',
                        items_json=json.dumps([dict(contract_no=contract, product_code=code, customer_po=po)
                                               for contract, code, po in cargos])))
            for id_, module, factory, hdr in (
                ('bulk', 'truck_export', 'huaxing', {'truckType': '3T', 'originPort': '盐田', 'consignee': 'Consignee'}),
                ('buzzbee', 'truck_export', 'huaxing', {'toName': 'other'}),
                ('unexported-mail', 'truck_bulk', 'huaxing', {'truckType': '3T'}),
                ('foreign', shipping_w217.MODULE, 'huadeng', header),
            ):
                db.add(ShippingGeneratedDoc(id=id_, task_id=id_, factory_id=factory, module=module,
                       filename=id_ + '.xls', header_json=json.dumps(hdr),
                       lines_json=json.dumps([{**first, 'grossWeight': 8, 'cbm': 4, 'cbmPerCarton': 0.8}]),
                       created_at='2026-10-31', created_by='user'))
            db.commit()
        records = client.get(sources, params=params).json()['records']
        bulk_id = next(r['id'] for r in records if r['kind'] == 'bulk')
        assert {r['id'] for r in records} == {chosen, latest, bulk_id}
        source = next(r for r in records if r['id'] == chosen)
        assert source['contractNos'] == ['0004', '0005'] and source['filingCodes'] == ['A01', 'B']
        for missing in ('buzzbee', 'unexported-mail', 'foreign', 'missing'):
            assert client.get(f'{sources}/{missing}', params=params).status_code == 404
        assert client.get(sources, params={'factory_id': 'huadeng'}).status_code == 403
        bulk = client.get(f'{sources}/{bulk_id}', params=params).json()
        assert bulk['header']['portOfLoading'] == '盐田'
        assert bulk['header']['to'] == 'Consignee'
        assert (bulk['lines'][0]['qty'], bulk['lines'][0]['cbm']) == (999, 4)
        with Session(engine) as db:
            db.get(ShippingGeneratedDoc, 'bulk').lines_json = '[{"quantity":70}]'
            db.commit()
        assert client.get(f'{sources}/{bulk_id}', params=params).status_code == 409
        revised = next(r for r in client.get(sources, params=params).json()['records'] if r['kind'] == 'bulk')
        assert client.get(f"{sources}/{revised['id']}", params=params).json()['lines'][0]['qty'] == 70
        draft = client.get(f'{sources}/{chosen}', params=params).json()
        assert draft['header']['invoice'] == '0004 / 0005'
        assert draft['header']['etd'] == draft['header']['vessel'] == ''
        assert draft['lines'][0]['po'] == '008' and draft['lines'][2]['qty'] == 0
        assert draft['lines'][1]['po'] == ''
        assert draft['purchaseOrderPairs'] == [['0004', 'A01'], ['0005', 'A01'], ['', '']]
        request = {'pairs': [[' 0005 ', 'a01'], ['0006', 'A01'], ['0007', 'A01'], ['0005', ''], ['005', 'A01']]}
        pos_url = f'{root}/supplement/purchase-orders'
        assert client.post(pos_url, json={'factory_id': 'huadeng', **request}).status_code == 403
        matches = client.post(pos_url, json={**params, **request})
        assert matches.status_code == 200
        assert matches.json() == {'purchase_orders': ['00019', None, None, None, None]}
        draft['lines'][1]['po'] = matches.json()['purchase_orders'][0]
        assert draft['lines'][1]['blankAfter'] and draft['totals']['pallet'] == 2
        assert draft['totals']['gw'] == 11 and draft['totals']['cbm'] == 0.7
        assert draft['totals']['vgm'] is None
        draft['header']['containerTares'] = {'': 3700}
        assert draft['header']['receipt'] == ''
        assert client.post(f'{root}/supplement/export', json={**params, **draft}).status_code == 403
        writer = permissions | {'shipping:write'}
        app.dependency_overrides[get_current_user] = lambda: replace(
            user, permissions=writer, grants=(replace(user.grants[0], permissions=writer),),
        )
        exported = client.post(f'{root}/supplement/export', json={**params, **draft})
        assert exported.status_code == 200
        assert draft['header']['bookingNo'] == 'fallback'
        assert exported.headers['content-disposition'].endswith('Brand-USA-007_009.xlsx')
        book = load_workbook(BytesIO(exported.content))
        sheet = book.active
        assert [sheet[f'{c}24'].value for c in ('I', 'J', 'K', 'M', 'N', 'Q')] == ['0004', '008', 5, 15, '007', 8]
        assert (sheet['J25'].value, sheet['N25'].value, sheet['T25'].value) == ('00019', '009', None)
        assert sheet['T24'].data_type == 'f' and sheet['T30'].value is None
        assert all(c.value is None for c in sheet[26])
        assert (sheet['G27'].value, sheet['M27'].value) == ('B', 0)
        assert (sheet['F36'].value, sheet['F37'].value) == ('0004', '0005')
        book.close()
        cached = load_workbook(BytesIO(exported.content), data_only=True)
        assert (cached.active['S24'].value, cached.active['T24'].value, cached.active['S30'].value) == (3700, 3711, 3700)
        cached.close()
        with Session(engine) as db:
            saved = db.query(ShippingGeneratedDoc).filter_by(module='supplement').one()
            assert json.loads(saved.header_json)['containerTares'] == {'': 3700}
    engine.dispose()
