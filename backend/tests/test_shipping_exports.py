from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime
import json
from unittest.mock import Mock
from urllib.parse import unquote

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
    monkeypatch.setattr(shipping_exports, 'EXPORT_ROOT', tmp_path / '导入文件', raising=False)
    monkeypatch.setenv('SHIPPING_DESKTOP_DIR', str(tmp_path / 'Desktop'))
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
    assert so.content and truck.content
    assert not desktop.exists()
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


def test_factory_mapping_import_and_auto_recognition_routes_are_retired(shipping_export_client):
    client, _ = shipping_export_client
    paths = client.app.openapi()['paths']
    path = '/api/shipping/loading-sheets/recognized-names'
    assert path not in paths
    assert f'{path}/import-workbook' not in paths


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


@pytest.mark.parametrize(('header', 'filename'), [
    ({'sheetDate': '2026-12-07', 'originPort': '盐田', 'vehicle': 'W218'}, '2026年盐田散货W218车.xls'),
    ({'sheetDate': '2027-01-02', 'originPort': '蛇口', 'cargoType': '柜货', 'vehicle': 'W219车'}, '2027年蛇口柜货W219车.xls'),
])
def test_truck_export_name_matches_history_download_and_preview(shipping_export_client, header, filename):
    client, _ = shipping_export_client
    params = {'factory_id': 'huaxing'}
    exported = client.post('/api/shipping/loading-sheets/bulk-truck/export', json={
        **params, 'header': {**header, 'tableName': '手填表头'}, 'lines': [{'filingCode': '42661'}],
    })
    assert exported.status_code == 200
    assert unquote(exported.headers['content-disposition'].split("''", 1)[1]) == filename

    root = '/api/shipping/generated-docs'
    record, = client.get(root, params={**params, 'module': 'truck_export'}).json()['docs']
    assert record['filename'] == filename
    endpoint = f"{root}/{record['id']}"
    detail = client.get(endpoint, params=params).json()
    assert detail['filename'] == filename
    assert detail['header']['tableName'] == '手填表头'
    assert detail['header']['cargoType'] == header.get('cargoType', '散货')
    downloaded = client.get(endpoint + '/download', params=params)
    assert downloaded.status_code == 200
    assert unquote(downloaded.headers['content-disposition'].split("''", 1)[1]) == filename
    preview = client.post(endpoint + '/preview', params=params).json()
    assert preview['filename'] == filename
    assert preview['sheets']


def test_truck_file_can_be_renamed_and_restored_to_automatic_naming(shipping_export_client):
    client, user = shipping_export_client
    params = {'factory_id': 'huaxing'}
    root = '/api/shipping/generated-docs'
    exported = client.post('/api/shipping/loading-sheets/bulk-truck/export', json={
        **params, 'header': {
            'sheetDate': '2026-12-07', 'originPort': '盐田', 'vehicle': 'W218',
            'tableName': '发货表头', 'filenameOverride': '客户发货单.XLSX',
        }, 'lines': [{'filingCode': '42661'}],
    })
    assert exported.status_code == 200
    assert unquote(exported.headers['content-disposition'].split("''", 1)[1]) == '客户发货单.xls'
    record, = client.get(root, params={**params, 'module': 'truck_export'}).json()['docs']
    assert record['filename'] == '客户发货单.xls'
    endpoint = f"{root}/{record['id']}"

    renamed = client.patch(endpoint + '/header', params=params, json={'filenameOverride': '客户专用车表', 'cargoType': '柜货'})
    assert renamed.status_code == 200
    assert renamed.json()['filename'] == '客户专用车表.xls'
    detail = client.get(endpoint, params=params).json()
    assert detail['header']['cargoType'] == '柜货'
    assert detail['header']['tableName'] == '发货表头'
    assert detail['lines'][0]['filingCode'] == '42661'
    assert client.post(endpoint + '/preview', params=params).json()['filename'] == '客户专用车表.xls'
    downloaded = client.get(endpoint + '/download', params=params)
    assert unquote(downloaded.headers['content-disposition'].split("''", 1)[1]) == '客户专用车表.xls'

    assert client.patch(endpoint + '/header', params=params, json={'filenameOverride': '../覆盖文件'}).status_code == 422
    assert client.patch(endpoint + '/header', params=params, json={'cargoType': '其他'}).status_code == 422
    assert client.get(endpoint, params=params).json()['filename'] == '客户专用车表.xls'
    reset = client.patch(endpoint + '/header', params=params, json={'filenameOverride': ''})
    assert reset.json()['filename'] == '2026年盐田柜货W218车.xls'
    client.app.dependency_overrides[get_current_user] = lambda: user('huadeng')
    assert client.patch(endpoint + '/header', params=params, json={'filenameOverride': '跨厂修改'}).status_code == 403


def test_legacy_truck_filename_uses_saved_fields_when_available():
    saved_at = '2025-12-31T16:02:00Z'
    assert shipping_autogen._resolved_doc_filename(
        'truck_export', '42661.xls', {'originPort': '盐田', 'vehicle': 'W218'}, [], created_at=saved_at,
    ) == '2026年盐田散货W218车.xls'
    assert shipping_autogen._resolved_doc_filename(
        'truck_export', '42661.xls', {'vehicle': 'W218'}, [], created_at=saved_at,
    ) == '42661.xls'


def test_dk_cabinet_filename_matches_export_history_and_preview(shipping_export_client, monkeypatch):
    client, user = shipping_export_client
    now = datetime.fromisoformat('2026-12-08T16:00:00+08:00')
    monkeypatch.setattr(shipping_loading, 'business_now', lambda: now)
    with contextmanager(client.app.dependency_overrides[get_db])() as db:
        db.add(ShippingDkDailyNumber(factory_id='huaxing', business_day='2026-12-08', last_number=10))
        db.commit()
    params = {'factory_id': 'huaxing'}
    root = '/api/shipping/loading-sheets'
    header = {'tradingCompany': 'DK', 'originPort': '盐田', 'number': 'W99'}
    lines = [{'tradingCompany': 'ZURU', 'filingCode': '42661'}]
    exported = client.post(root + '/export', json={**params, 'header': header, 'lines': lines})
    assert exported.status_code == 200
    assert exported.headers['x-cabinet-number'] == 'W11'
    filename = 'DK盐田W11柜.xls'
    assert unquote(exported.headers['content-disposition'].split("''", 1)[1]) == filename
    record, = client.get(root, params=params).json()['sheets']
    assert (record['filename'], record['filingCodes']) == (filename, ['42661'])
    endpoint = f"{root}/{record['id']}"
    assert client.get(endpoint, params=params).json()['filename'] == filename
    download = client.get(endpoint + '/download', params=params)
    assert unquote(download.headers['content-disposition'].split("''", 1)[1]) == filename
    assert client.post(endpoint + '/preview', params=params).json()['filename'] == filename

    updated = client.post(root + '/export', json={
        **params, 'sheetId': record['id'], 'header': {**header, 'originPort': '蛇口', 'tradingCompany': '彩星'}, 'lines': lines,
    })
    assert updated.headers['x-cabinet-number'] == 'W11'
    assert unquote(updated.headers['content-disposition'].split("''", 1)[1]) == '彩星蛇口W11柜.xls'
    assert client.get(root + '/next-number', params=params).json()['number'] == 'W12'

    rename_url = endpoint + '/filename'
    assert client.patch(rename_url, params={'factory_id': 'huadeng'}, json={'filename': '客户柜单'}).status_code == 404
    reader = user('huaxing')
    read_permissions = frozenset({'shipping:read'})
    client.app.dependency_overrides[get_current_user] = lambda: replace(reader, permissions=read_permissions, grants=(
        AuthGrantContext('shipping', '船务', 'huaxing', '*', read_permissions),
    ))
    assert client.patch(rename_url, params=params, json={'filename': '客户柜单'}).status_code == 403
    client.app.dependency_overrides[get_current_user] = lambda: user('huaxing', 'huadeng')
    for invalid in (' ', '客户/柜单', 'CON', '.xls', '柜' * 81):
        assert client.patch(rename_url, params=params, json={'filename': invalid}).status_code == 422
    assert client.get(endpoint, params=params).json()['filename'] == '彩星蛇口W11柜.xls'

    filename = '客户柜单.xls'
    renamed = client.patch(rename_url, params=params, json={'filename': ' 客户柜单.xlsx '})
    assert renamed.json() == {'filename': filename}
    assert client.get(root, params=params).json()['sheets'][0]['filename'] == filename
    assert client.get(endpoint, params=params).json()['filename'] == filename
    assert client.post(endpoint + '/preview', params=params).json()['filename'] == filename
    original = client.get(endpoint + '/download', params=params)
    assert unquote(original.headers['content-disposition'].split("''", 1)[1]) == filename
    assert original.content == updated.content
    reexported = client.post(root + '/export', json={
        **params, 'sheetId': record['id'], 'header': {**header, 'filenameOverride': '过期文件名'}, 'lines': lines,
    })
    assert reexported.headers['x-cabinet-number'] == 'W11'
    assert unquote(reexported.headers['content-disposition'].split("''", 1)[1]) == filename
    assert client.patch(endpoint + '/header', params=params, json={'plate': 'TEST'}).json()['filename'] == filename


def test_legacy_dk_filename_uses_saved_number_and_line_company():
    header = {'originPort': '盐田', 'number': 'W99'}
    lines = [{'tradingCompany': 'DK', 'filingCode': '42661'}]
    assert shipping_loading._sheet_filename(header, lines, cabinet_number='11') == 'DK盐田W11柜.xls'
    assert shipping_loading._sheet_filename({'number': 'W11'}, lines) == '42661.xls'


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
        filename, pending = shipping_autogen.download(db, user('huaxing'), 'huaxing', first['id'])
        assert filename.endswith('.xls')
        assert '待制单' in xlrd.open_workbook(file_contents=pending).sheet_by_index(0).row_values(4)
        assert not (tmp_path / '导入文件').exists()
        assert not (tmp_path / 'Desktop').exists()
        source.header_json = json.dumps({'number': 'W12'})
        db.commit()
        shipping_autogen.generate_for_task(*args, replace=True)
        assert json.loads(source.header_json)['number'] == 'W12'
        assert shipping_loading.next_number(db, 'huaxing') == 'W1'


@pytest.mark.parametrize('module', ['bulk-truck', 'truck', 'supplement', 'zuru'])
def test_export_returns_download_without_local_copies(module, shipping_export_client, tmp_path):
    client, _ = shipping_export_client
    response = client.post(f'/api/shipping/loading-sheets/{module}/export', json={
        'factory_id': 'huaxing', 'header': {'tableName': '测试出货单'}, 'lines': [],
    })
    assert response.status_code == 200, response.text
    assert response.headers['content-disposition'].startswith('attachment;')
    assert 'x-saved-path' not in response.headers
    assert response.content
    assert not (tmp_path / '导入文件').exists()
    assert not (tmp_path / 'Desktop').exists()


def test_dk_history_updates_and_deletes_only_the_system_record(shipping_export_client, monkeypatch, tmp_path):
    client, _ = shipping_export_client
    root = '/api/shipping/loading-sheets'
    params = {'factory_id': 'huaxing'}
    exported = client.post(root + '/export', json={**params, 'header': {}})
    assert exported.status_code == 200
    assert not (tmp_path / '导入文件').exists()
    assert not (tmp_path / 'Desktop').exists()
    sheet, = client.get(root, params=params).json()['sheets']
    endpoint = f"{root}/{sheet['id']}"
    prior = tmp_path / '导入文件' / 'SO 出货表' / sheet['filename']
    prior.parent.mkdir(parents=True)
    prior.write_bytes(b'original copy')
    opened = Mock(return_value='temporary copy.xls')
    monkeypatch.setattr(file_open, 'open_bytes', opened)

    updated = client.patch(endpoint + '/header', params=params, json={'plate': 'TEST-999'})
    assert updated.status_code == 200
    assert 'path' not in updated.json()
    assert client.get(endpoint, params=params).json()['header']['plate'] == 'TEST-999'
    downloaded = client.get(endpoint + '/download', params=params)
    assert downloaded.status_code == 200
    assert 'x-saved-path' not in downloaded.headers
    assert client.post(endpoint + '/open', params=params).json()['path'] == 'temporary copy.xls'
    assert opened.call_args.args[1] == downloaded.content

    assert client.delete(endpoint, params=params).status_code == 200
    assert prior.read_bytes() == b'original copy'
    assert list(prior.parent.rglob('*.xls')) == [prior]


def test_open_truck_export_uses_record_heading_and_leaves_legacy_copy(tmp_path, monkeypatch):
    monkeypatch.setattr(shipping_exports, 'EXPORT_ROOT', tmp_path, raising=False)
    filename = 'TRUCK_TEST.xls'
    title = '我的公司运输，出东莞冠宏仓'
    header = {
        'tableName': title, 'transport': '建联派', 'originPort': '东莞冠宏仓',
        'warehouseNo': '8', 'truckType': '3T',
    }
    content = shipping_bulk_truck.render_bulk_xlsx({'header': header})
    prior = tmp_path / '车的排出货表' / '2026年12月' / filename
    prior.parent.mkdir(parents=True)
    prior.write_bytes(b'original copy')
    monkeypatch.setattr(shipping_autogen, 'download', Mock(return_value=(filename, content)))
    open_path = Mock()
    open_copy = Mock(return_value='regenerated.xls')
    monkeypatch.setattr(file_open, 'open_path', open_path)
    monkeypatch.setattr(file_open, 'open_bytes', open_copy)

    result = shipping_autogen.open_doc(Mock(), None, 'huaxing', 'truck-test')

    assert result['sheets'][0]['cells'][3][4]['v'] == f'{title}  入港8号仓 1只3吨车如下：各'
    open_copy.assert_called_once_with(filename, content)
    open_path.assert_not_called()
    assert prior.read_bytes() == b'original copy'


def test_exports_keep_filing_code_filenames():
    assert shipping_loading.sheet_code_filename({'number': 'W1'}, [{'filingCode': 'ROSS-279188253'}]) == 'ROSS-279188253.xls'
    assert shipping_autogen.filing_code_filename({}, [{'filingCode': 'GDSM-HKGM002686'}], '.xls') == 'GDSM-HKGM002686.xls'
    assert shipping_autogen.filing_code_filename({}, [{'itemNo': 'BZ2001'}, {'itemNo': 'BZ2002'}], '.xlsx') == 'BZ2001_BZ2002.xlsx'


def test_so_mail_exposes_its_own_factory_planned_ship_date(monkeypatch):
    monkeypatch.setattr(shipping_autogen, 'task_fields', lambda *_: {'destination_country': '中国'})
    db = Mock()
    db.get.return_value = ShippingTask(factory_id='huaxing', planned_ship_date='2026-07-15')
    doc = ShippingGeneratedDoc(factory_id='huaxing', task_id='task-hk', module='so_dk')
    payload = {'header': {'cutoff': '2026-07-16T17:00', 'sheetDate': '2026-12-02'}}
    enrich = shipping_autogen._enrich_payload
    header = enrich(db, doc, payload)['header']
    assert header['plannedShipDate'] == '2026-07-15'
    assert header['destinationCountry'] == '中国'
    saved_header = enrich(db, doc, {'header': {'plannedShipDate': '2026-07-14', 'destinationCountry': '法国'}})['header']
    assert saved_header['plannedShipDate'] == '2026-07-14'
    assert saved_header['destinationCountry'] == '法国'
    doc.factory_id = 'huadeng'
    assert 'plannedShipDate' not in enrich(db, doc, payload)['header']
    assert 'destinationCountry' not in enrich(db, doc, payload)['header']


def test_generated_doc_resolves_filing_code_from_order_ledger_when_lines_blank(tmp_path):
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
