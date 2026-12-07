from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
import xlrd

from app.api.shipping_mail import router
from app.db import get_db
from app.models.customer_order_ledger import OrderLedgerLine
from app.models.shipping_mail import ShippingDkDailyNumber, ShippingGeneratedDoc, ShippingLoadingSheet, ShippingTask
from app.services import file_open, shipping_autogen, shipping_bulk_truck, shipping_exports, shipping_loading
from app.services.auth import AuthContext, AuthGrantContext, get_current_user


@pytest.fixture
def shipping_export_client(tmp_path, monkeypatch):
    monkeypatch.setattr(shipping_exports, 'EXPORT_ROOT', tmp_path)
    engine = create_engine('sqlite:///' + (tmp_path / 'exports.db').as_posix())
    for model in (ShippingDkDailyNumber, ShippingLoadingSheet, ShippingGeneratedDoc, ShippingTask, OrderLedgerLine):
        model.__table__.create(engine)

    def session():
        with Session(engine) as db:
            yield db

    permissions = frozenset({'shipping:read', 'shipping:import', 'shipping:write'})

    def user(*factories):
        return AuthContext(
            id='test-user', username='tester', display_name='测试员', roles=('船务',), role_codes=('shipping',),
            permissions=permissions, factory_scopes=factories, department_scopes=('*',),
            grants=tuple(AuthGrantContext('shipping', '船务', factory, '*', permissions) for factory in factories),
        )

    with Session(engine) as db:
        db.add(ShippingGeneratedDoc(
            id='mail-truck', factory_id='huaxing', task_id='mail-task', module='truck_bulk',
            filename='mail.xls', header_json='{"brandName":"邮件预填客户"}', lines_json='[]',
            created_at='2026-11-01T09:00:00', created_by='test-user',
        ))
        db.commit()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = session
    app.dependency_overrides[get_current_user] = lambda: user('huaxing', 'huadeng')
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            yield client, user
    finally:
        engine.dispose()


def test_saving_either_sheet_adds_huaxing_brands_to_the_shared_list(shipping_export_client, tmp_path, monkeypatch):
    desktop = tmp_path / 'Desktop'
    monkeypatch.setenv('SHIPPING_DESKTOP_DIR', str(desktop))
    client, user = shipping_export_client
    root = '/api/shipping/loading-sheets'
    params = {'factory_id': 'huaxing'}
    assert client.get(f'{root}/brands', params=params).json() == {'brands': []}

    so = client.post(f'{root}/export', json={
        **params, 'header': {'brandNote': '  星月客户  ', 'brandName': '旧表头品牌'},
    })
    assert so.status_code == 200
    assert client.get(f'{root}/brands', params=params).json() == {'brands': ['星月客户']}

    truck = client.post(f'{root}/bulk-truck/export', json={
        **params, 'header': {'brandName': 'Moonbeam Toys', 'brandNote': '旧车单品牌'},
    })
    assert truck.status_code == 200
    assert {path.read_bytes() for path in desktop.rglob('*.xls')} == {so.content, truck.content}
    assert set(client.get(f'{root}/brands', params=params).json()['brands']) == {'星月客户', 'Moonbeam Toys'}

    repeated = client.post(f'{root}/export', json={
        **params, 'header': {'brandNote': '  moonbeam   toys  '},
    })
    other_factory = client.post(f'{root}/export', json={
        'factory_id': 'huadeng', 'header': {'brandNote': '另一个厂区的客户'},
    })
    assert repeated.status_code == other_factory.status_code == 200
    brands = client.get(f'{root}/brands', params=params).json()['brands']
    assert sorted(brand.casefold() for brand in brands) == ['moonbeam toys', '星月客户']
    assert client.get(f'{root}/brands', params={'factory_id': 'huadeng'}).json() == {'brands': []}

    client.app.dependency_overrides[get_current_user] = lambda: user('huadeng')
    assert client.get(f'{root}/brands', params=params).status_code == 403


def test_failed_so_export_does_not_add_a_brand(shipping_export_client, monkeypatch):
    client, _ = shipping_export_client
    monkeypatch.setattr(shipping_loading, 'render_xls', Mock(side_effect=RuntimeError('test render failure')))

    response = client.post('/api/shipping/loading-sheets/export', json={
        'factory_id': 'huaxing', 'header': {'brandNote': '导出失败的客户'},
    })

    assert response.status_code == 500
    brands = client.get('/api/shipping/loading-sheets/brands', params={'factory_id': 'huaxing'})
    assert brands.json() == {'brands': []}
    assert client.get('/api/shipping/loading-sheets/next-number', params={'factory_id': 'huaxing'}).json() == {'number': 'W1'}


def test_daily_dk_numbers_are_issued_at_export(shipping_export_client, monkeypatch, tmp_path):
    client, user = shipping_export_client
    monkeypatch.setenv('SHIPPING_DESKTOP_DIR', str(tmp_path / 'Desktop'))
    now = datetime.fromisoformat('2026-12-31T23:59:59+08:00')
    monkeypatch.setattr(shipping_loading, 'business_now', lambda: now)
    root = '/api/shipping/loading-sheets'
    params = {'factory_id': 'huaxing'}
    body = {**params, 'header': {'number': 'W99', 'sheetDate': '2026-04-01'}}
    for _ in range(2):
        assert client.get(root + '/next-number', params=params).json() == {'number': 'W1'}

    def export(_):
        response = client.post(root + '/export', json=body)
        assert response.status_code == 200
        number = response.headers['x-cabinet-number']
        sheet = xlrd.open_workbook(file_contents=response.content).sheet_by_index(0)
        assert number in sheet.row_values(4)
        return number

    with ThreadPoolExecutor(max_workers=3) as pool:
        assert set(pool.map(export, range(3))) == {'W1', 'W2', 'W3'}
    history = client.get(root, params=params).json()['sheets']
    assert {row['number'] for row in history} == {'W1', 'W2', 'W3'}
    saved = next(row for row in history if row['number'] == 'W3')
    assert client.get(f"{root}/{saved['id']}/download", params=params).status_code == 200
    assert client.delete(f"{root}/{saved['id']}", params=params).status_code == 200
    assert export(None) == 'W4'
    assert client.get(root + '/next-number', params={'factory_id': 'huadeng'}).json() == {'number': 'W1'}

    now = datetime.fromisoformat('2027-01-01T00:00:00+08:00')
    assert export(None) == 'W1'
    assert client.get(root + '/next-number', params=params).json() == {'number': 'W2'}
    client.app.dependency_overrides[get_current_user] = lambda: user('huadeng')
    assert client.get(root + '/next-number', params=params).status_code == 403


def test_first_dk_export_continues_after_highest_legacy_dk_only(shipping_export_client):
    client, _ = shipping_export_client
    with contextmanager(client.app.dependency_overrides[get_db])() as db:
        for number, variant in [('W12', 'dk'), ('W2', 'dk'), ('W98', 'hq'), ('其他', 'dk')]:
            db.add(ShippingLoadingSheet(id=number, factory_id='huaxing', number=number,
                sheet_date=shipping_loading._today().isoformat(), header_json='{"_variant":"' + variant + '"}',
                lines_json='[]', totals_json='{}', created_by='test', created_at='2026-12-01'))
        db.commit()
    root = '/api/shipping/loading-sheets'
    params = {'factory_id': 'huaxing'}
    assert client.get(root + '/next-number', params=params).json() == {'number': 'W13'}
    assert client.delete(root + '/W12', params=params).status_code == 200
    assert client.get(root + '/next-number', params=params).json() == {'number': 'W13'}


def test_opening_same_named_dk_history_uses_the_selected_number(shipping_export_client, monkeypatch, tmp_path):
    client, _ = shipping_export_client
    monkeypatch.setenv('SHIPPING_DESKTOP_DIR', str(tmp_path / 'Desktop'))
    params = {'factory_id': 'huaxing'}
    root = '/api/shipping/loading-sheets'
    for _ in range(2):
        assert client.post(root + '/export', json={**params, 'header': {}}).status_code == 200
    history = client.get(root, params=params).json()['sheets']
    first = next(row for row in history if row['number'] == 'W1')
    opened = Mock(return_value='isolated copy')
    monkeypatch.setattr(file_open, 'open_bytes', opened)
    monkeypatch.setattr(file_open, 'open_path', Mock(side_effect=AssertionError('opened another cabinet')))
    assert client.post(f"{root}/{first['id']}/open", params=params).status_code == 200
    assert 'W1' in xlrd.open_workbook(file_contents=opened.call_args.args[1]).sheet_by_index(0).row_values(4)


def test_dk_mail_sources_wait_for_export_and_keep_legacy_numbers(shipping_export_client, monkeypatch, tmp_path):
    client, user = shipping_export_client
    monkeypatch.setenv('SHIPPING_DESKTOP_DIR', str(tmp_path / 'Desktop'))
    with contextmanager(client.app.dependency_overrides[get_db])() as db:
        db.add(ShippingTask(id='mail-dk', factory_id='huaxing', source_group_key='', source='mail',
            so_number='SO1', customer='', container_type='', port='', destination_country='', shipment_mode='',
            status='created', planned_ship_date='', si_deadline='', cutoff_date='', items_json='[]',
            warnings_json='[]', created_at='', updated_at=''))
        db.commit()
        args = db, user('huaxing'), 'huaxing', 'mail-dk', {'so_dk'}
        first, = shipping_autogen.generate_for_task(*args)
        source = db.get(ShippingGeneratedDoc, first['id'])
        assert json.loads(source.header_json)['number'] == ''
        folder = tmp_path / 'SO 出货表' / '邮件资料'
        pending, = folder.rglob('*.xls')
        assert '待制单' in xlrd.open_workbook(str(pending)).sheet_by_index(0).row_values(4)
        source.header_json = json.dumps({'number': 'W12'})
        db.commit()
        shipping_autogen.generate_for_task(*args, replace=True)
        assert json.loads(source.header_json)['number'] == 'W12'
        assert shipping_loading.next_number(db, 'huaxing') == 'W1'


def test_desktop_archives_by_generation_month_and_preserves_same_named_versions(tmp_path, monkeypatch):
    monkeypatch.setenv('SHIPPING_DESKTOP_DIR', str(tmp_path))
    december = datetime(2026, 12, 31, 23, 59)
    january = datetime(2027, 1, 1)
    name = '26年W217车.xlsx'
    def save(content):
        return shipping_exports.save_desktop_copy('so_w217', name, content, december)

    with ThreadPoolExecutor(max_workers=4) as pool:
        first, second, duplicate, other = pool.map(save, [b'first', b'second', b'first', b'other'])
    assert duplicate == first
    assert [path.read_bytes() for path in (first, second, other)] == [b'first', b'second', b'other']
    folder = tmp_path / '船务表格' / '2026年' / '12月' / 'W217 车单'
    assert set(folder.iterdir()) == {first, second, other}
    next_month = shipping_exports.save_desktop_copy('so_w217', name, b'first', january)
    assert next_month == tmp_path / '船务表格' / '2027年' / '01月' / 'W217 车单' / name
    assert next_month.read_bytes() == b'first'


def test_so_exports_archive_into_monthly_and_daily_folders_with_filing_code(tmp_path, monkeypatch):
    monkeypatch.setattr(shipping_exports, 'EXPORT_ROOT', tmp_path)

    so_name = shipping_loading.sheet_code_filename(
        {'number': 'W1'},
        [{'filingCode': 'ROSS-279188253'}],
    )
    truck_name = shipping_autogen.filing_code_filename({}, [{'filingCode': 'GDSM-HKGM002686'}], '.xls')
    supp_name = shipping_autogen.filing_code_filename({}, [{'itemNo': 'BZ2001'}, {'itemNo': 'BZ2002'}], '.xlsx')
    assert so_name == 'ROSS-279188253.xls'
    assert truck_name == 'GDSM-HKGM002686.xls'
    assert supp_name == 'BZ2001_BZ2002.xlsx'

    p1 = shipping_exports.save_import_file('so_dk', so_name, b'day1', now=datetime(2026, 11, 1, 8, 30, 5))
    p2 = shipping_exports.save_import_file('so_zuru', 'ZURU01.xlsx', b'day24', now=datetime(2026, 11, 24, 9, 15, 0))
    p3 = shipping_exports.save_import_file('so_dk', 'DEC01.xls', b'dec', now=datetime(2026, 12, 3, 10, 0, 0))
    p_truck_day1 = shipping_exports.save_import_file('truck_bulk', 'TRUCK_A.xls', b't1', now=datetime(2026, 11, 1, 9, 0, 0))
    p_truck_day24 = shipping_exports.save_import_file('truck_export', truck_name, b't2', now=datetime(2026, 11, 24, 9, 15, 0))
    p_supp_day1 = shipping_exports.save_import_file('supplement', 'SUPP_A.xlsx', b'supp1', now=datetime(2026, 11, 1, 8, 0, 0))
    p_supp_day24 = shipping_exports.save_import_file('supplement', supp_name, b'supp2', now=datetime(2026, 11, 24, 9, 15, 0))
    p_customs = shipping_exports.save_import_file('customs', 'CUSTOMS.pdf', b'cust', now=datetime(2026, 11, 24, 9, 15, 0))

    assert p1 == str(tmp_path / 'SO 出货表' / '2026年11月' / 'ROSS-279188253.xls')
    assert p2 == str(tmp_path / 'SO 出货表' / '2026年11月' / 'ZURU01.xlsx')
    assert p3 == str(tmp_path / 'SO 出货表' / '2026年12月' / 'DEC01.xls')
    assert p_truck_day1 == str(tmp_path / '车的排出货表' / '2026年11月' / 'TRUCK_A.xls')
    assert p_truck_day24 == str(tmp_path / '车的排出货表' / '2026年11月' / 'GDSM-HKGM002686.xls')
    assert p_supp_day1 == str(tmp_path / '补料单' / '2026年11月' / 'SUPP_A.xlsx')
    assert p_supp_day24 == str(tmp_path / '补料单' / '2026年11月' / 'BZ2001_BZ2002.xlsx')
    assert p_customs == str(tmp_path / '通关一体化资料' / 'CUSTOMS.pdf')

    so_nov_files = sorted(f.name for f in (tmp_path / 'SO 出货表' / '2026年11月').iterdir())
    assert so_nov_files == ['ROSS-279188253.xls', 'ZURU01.xlsx']
    truck_nov_files = sorted(f.name for f in (tmp_path / '车的排出货表' / '2026年11月').iterdir())
    assert truck_nov_files == ['GDSM-HKGM002686.xls', 'TRUCK_A.xls']
    supp_nov_files = sorted(f.name for f in (tmp_path / '补料单' / '2026年11月').iterdir())
    assert supp_nov_files == ['BZ2001_BZ2002.xlsx', 'SUPP_A.xlsx']


@pytest.mark.parametrize('archive_is_current', [True, False])
def test_open_truck_export_uses_saved_heading_when_archive_is_stale(tmp_path, monkeypatch, archive_is_current):
    monkeypatch.setattr(shipping_exports, 'EXPORT_ROOT', tmp_path)
    filename = 'TRUCK_TEST.xls'
    title = '我的公司运输，出东莞冠宏仓'
    header = {
        'tableName': title, 'transport': '建联派', 'originPort': '东莞冠宏仓',
        'warehouseNo': '8', 'truckType': '3T',
    }
    content = shipping_bulk_truck.render_bulk_xlsx({'header': header})
    archived_content = content if archive_is_current else shipping_bulk_truck.render_bulk_xlsx({
        'header': {**header, 'tableName': ''},
    })
    path = shipping_exports.save_import_file('truck_export', filename, archived_content)
    monkeypatch.setattr(shipping_autogen, 'download_with_path', Mock(return_value=(filename, content, '')))
    open_path = Mock(return_value=path)
    open_copy = Mock(return_value='regenerated.xls')
    monkeypatch.setattr(file_open, 'open_path', open_path)
    monkeypatch.setattr(file_open, 'open_bytes', open_copy)
    db = Mock()
    db.scalar.return_value = SimpleNamespace(module='truck_export')

    result = shipping_autogen.open_doc(db, None, 'huaxing', 'truck-test')

    assert result['sheets'][0]['cells'][3][4]['v'] == f'{title}  入港8号仓 1只3吨车如下：各'
    if archive_is_current:
        open_path.assert_called_once_with(path)
        open_copy.assert_not_called()
    else:
        open_copy.assert_called_once_with(filename, content)
        open_path.assert_not_called()
    with open(path, 'rb') as original:
        assert original.read() == archived_content


def test_so_mail_exposes_its_own_factory_planned_ship_date(monkeypatch):
    monkeypatch.setattr(shipping_autogen, 'task_fields', lambda *_: {})
    db = Mock()
    db.get.return_value = ShippingTask(factory_id='huaxing', planned_ship_date='2026-07-15')
    doc = ShippingGeneratedDoc(factory_id='huaxing', task_id='task-hk', module='so_dk')
    payload = {'header': {'cutoff': '2026-07-16T17:00', 'sheetDate': '2026-12-02'}}
    enrich = shipping_autogen._enrich_payload
    assert enrich(db, doc, payload)['header']['plannedShipDate'] == '2026-07-15'
    assert enrich(db, doc, {'header': {'plannedShipDate': '2026-07-14'}})['header']['plannedShipDate'] == '2026-07-14'
    doc.factory_id = 'huadeng'
    assert 'plannedShipDate' not in enrich(db, doc, payload)['header']


def test_generated_doc_resolves_filing_code_from_order_ledger_when_lines_blank(tmp_path, monkeypatch):
    monkeypatch.setattr(shipping_exports, 'EXPORT_ROOT', tmp_path)
    engine = create_engine('sqlite:///:memory:')
    ShippingTask.__table__.create(engine)
    OrderLedgerLine.__table__.create(engine)
    ShippingGeneratedDoc.__table__.create(engine)

    with Session(engine) as db:
        db.add(ShippingTask(
            id='task-hk', factory_id='huaxing', mail_item_id='mail-hk', source_group_key='g1',
            source='mail', so_number='HKGM00268600', customer='', container_type='40HQ',
            port='盐田', destination_country='美国', shipment_mode='bulk', status='waiting',
            planned_ship_date='2026-07-15', si_deadline='', cutoff_date='2026-07-16T17:00',
            items_json='[]', warnings_json='[]', created_at='2026-11-24T09:00:00', updated_at='2026-11-24T09:00:00',
        ))
        db.add(OrderLedgerLine(
            id='ord-hk', factory_id='huaxing', customer_code='CENTURY', customer_name='CENTURY (CDS)',
            identity_key='k1', reference_no='HKGM00268600', product_no='GDSM-HKGM002686',
            quantity=None, shipped_quantity=0, status='active', version=1, revision=1,
            data={'contract_no': 'US2625089', 'po_no': 'PO-HKGM00268600'},
            created_at='2026-11-24T09:00:00', updated_at='2026-11-24T09:00:00',
        ))
        db.add(OrderLedgerLine(
            id='ord-bz1', factory_id='huaxing', customer_code='BZ', customer_name='BZ',
            identity_key='k2', reference_no='WKFSO202611', product_no='BZ2001',
            quantity=None, shipped_quantity=0, status='active', version=1, revision=1,
            data={'contract_no': 'CT-WKF-001', 'po_no': 'PO-BZ1'},
            created_at='2026-11-24T09:00:00', updated_at='2026-11-24T09:00:00',
        ))
        db.add(OrderLedgerLine(
            id='ord-bz2', factory_id='huaxing', customer_code='BZ', customer_name='BZ',
            identity_key='k3', reference_no='WKFSO202611', product_no='BZ2002',
            quantity=None, shipped_quantity=0, status='active', version=1, revision=1,
            data={'contract_no': 'CT-WKF-001', 'po_no': 'PO-BZ2'},
            created_at='2026-11-24T09:00:00', updated_at='2026-11-24T09:00:00',
        ))
        db.commit()

        truck_doc = ShippingGeneratedDoc(
            id='doc-truck', factory_id='huaxing', task_id='task-hk', module='truck_bulk',
            filename='车的排出货表_盐田散货_HKGM00268600.xlsx',
            header_json='{"tableName":"建联派运输，出盐田"}',
            lines_json='[{"so":"HKGM00268600","filingCode":""}]',
            created_at='2026-11-24T09:00:00', created_by='u1',
        )
        so_doc = ShippingGeneratedDoc(
            id='doc-so', factory_id='huaxing', task_id='task-hk', module='so_dk',
            filename='成隆达运输出盐田_HKGM00268600.xls',
            header_json='{"soNo":"HKGM00268600"}',
            lines_json='[]',
            created_at='2026-11-24T09:00:00', created_by='u1',
        )
        supp_doc = ShippingGeneratedDoc(
            id='doc-supp', factory_id='huaxing', task_id='task-bz', module='supplement',
            filename='补料单_WKFSO202611.xlsx',
            header_json='{"ref":"CT-WKF-001"}',
            lines_json='[{"salesConf":"CT-WKF-001","itemNo":""}]',
            created_at='2026-11-24T09:00:00', created_by='u1',
        )
        db.add_all([truck_doc, so_doc, supp_doc])
        db.commit()

        truck_name = shipping_autogen._resolved_doc_filename(
            truck_doc.module, truck_doc.filename, {'tableName': '建联派运输，出盐田'},
            [{'so': 'HKGM00268600', 'filingCode': ''}], db=db, factory_id='huaxing', task_id=truck_doc.task_id,
        )
        so_name = shipping_autogen._resolved_doc_filename(
            so_doc.module, so_doc.filename, {'soNo': 'HKGM00268600'}, [],
            db=db, factory_id='huaxing', task_id=so_doc.task_id,
        )
        supp_name = shipping_autogen._resolved_doc_filename(
            supp_doc.module, supp_doc.filename, {'ref': 'CT-WKF-001'},
            [{'salesConf': 'CT-WKF-001', 'itemNo': ''}], db=db, factory_id='huaxing', task_id=supp_doc.task_id,
        )

        assert truck_name == 'GDSM-HKGM002686.xlsx'
        assert so_name == 'GDSM-HKGM002686.xls'
        assert supp_name == 'BZ2001_BZ2002.xlsx'

        now = datetime(2026, 11, 24, 9, 50, 0)
        assert shipping_exports.save_import_file('truck_bulk', truck_name, b'x', now=now) == str(
            tmp_path / '车的排出货表' / '2026年11月' / 'GDSM-HKGM002686.xlsx'
        )
        assert shipping_exports.save_import_file('so_dk', so_name, b'x', now=now) == str(
            tmp_path / 'SO 出货表' / '2026年11月' / 'GDSM-HKGM002686.xls'
        )
        assert shipping_exports.save_import_file('supplement', supp_name, b'x', now=now) == str(
            tmp_path / '补料单' / '2026年11月' / 'BZ2001_BZ2002.xlsx'
        )
