from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import copy
from dataclasses import replace
from datetime import datetime
from io import BytesIO
import json
import os
import subprocess
from unittest.mock import Mock
from urllib.parse import unquote

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
import xlrd
from openpyxl import load_workbook

from app.api.shipping_mail import router
from app.db import get_db
from app.models.customer_order_ledger import OrderLedgerLine
from app.models.shipping_mail import (
    ShippingDkDailyNumber, ShippingGeneratedDoc, ShippingLoadingSheet, ShippingMailItem, ShippingShipmentConfirmation,
    ShippingShipmentExclusion, ShippingTask,
)
from app.services import (
    file_open, shipping_autogen, shipping_bulk_truck, shipping_casdon, shipping_clipboard, shipping_exports,
    shipping_goliath, shipping_loading,
)
from app.services.auth import AuthContext, AuthGrantContext, get_current_user


@pytest.fixture
def shipping_export_client(tmp_path, monkeypatch):
    monkeypatch.setattr(shipping_exports, 'EXPORT_ROOT', tmp_path / '导入文件', raising=False)
    monkeypatch.setenv('SHIPPING_DESKTOP_DIR', str(tmp_path / 'Desktop'))
    engine = create_engine('sqlite:///' + (tmp_path / 'exports.db').as_posix())
    for model in (ShippingDkDailyNumber, ShippingLoadingSheet, ShippingGeneratedDoc, ShippingTask, ShippingMailItem,
                  ShippingShipmentConfirmation, ShippingShipmentExclusion, OrderLedgerLine):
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

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = session
    app.dependency_overrides[get_current_user] = lambda: user('huaxing', 'huadeng')
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            yield client, user
    finally:
        engine.dispose()


@pytest.fixture
def mail_truck(shipping_export_client):
    client, _ = shipping_export_client
    with contextmanager(client.app.dependency_overrides[get_db])() as db:
        db.add(ShippingGeneratedDoc(
            id='mail-truck', factory_id='huaxing', task_id='mail-task', module='truck_bulk',
            filename='mail.xls', header_json='{"brandName":"邮件预填客户"}', lines_json='[]',
            created_at='2026-11-01T09:00:00', created_by='test-user',
        ))
        db.commit()


@pytest.mark.parametrize('kind', ['loading', 'truck'])
def test_copy_shipping_workbooks(shipping_export_client, mail_truck, tmp_path, monkeypatch, kind):
    client, user = shipping_export_client
    monkeypatch.setattr(shipping_clipboard.tempfile, 'gettempdir', lambda: str(tmp_path))
    publish = Mock()
    monkeypatch.setattr(shipping_clipboard, '_set_files', publish)
    params = {'factory_id': 'huaxing'}
    root = '/api/shipping/loading-sheets'
    export = root + ('/export' if kind == 'loading' else '/bulk-truck/export')
    filenames = []
    for number in ['115', '116']:
        result = client.post(export, params={'generate_only': True}, json={
            **params, 'cabinetNumberOverride': 'D' + number,
            'header': {'vehicle': 'D' + number, 'warehouseAddress': '盐田', 'tradingCompany': '示例', 'originPort': '盐田'},
            'lines': [{'contract': '00' + number, 'tradingHouse': '示例', 'filingCode': number, 'quantity': 24}],
        })
        assert result.status_code == 200
        assert 'content-disposition' not in result.headers
        receipt = result.json()
        assert receipt.get('number') == ('D' + number if kind == 'loading' else None)
        filenames.append(receipt['filename'])

    def history():
        if kind == 'loading':
            return client.get(root, params=params).json()['sheets']
        return client.get('/api/shipping/generated-docs', params={**params, 'module': 'truck_export'}).json()['docs']

    records = history()
    ids = [item['id'] for item in records]
    assert len(ids) == 2
    assert sorted(filenames) == sorted(item['filename'] for item in records)
    history_root = root if kind == 'loading' else '/api/shipping/generated-docs'
    downloaded = client.get(f'{history_root}/{ids[0]}/download', params=params)
    assert downloaded.status_code == 200
    assert downloaded.headers['content-disposition'].startswith('attachment;')
    assert load_workbook(BytesIO(downloaded.content)).active['C7'].value in ('00115', '00116')
    publish.assert_not_called()
    url = '/api/shipping/exports/copy'
    origin = {'origin': 'http://127.0.0.1:5173'}
    with TestClient(client.app, base_url='http://localhost', client=('127.0.0.1', 4567), headers=origin) as local:
        body = {**params, 'kind': kind, 'ids': ids + [ids[0]]}
        assert client.post(url, json=body, headers=origin).status_code == 400
        assert local.post(url, json=body, headers={'origin': 'https://remote.example'}).status_code == 400
        assert local.post(url, json=body, headers={'x-forwarded-for': '192.0.2.1'}).status_code == 400
        assert local.post(url, json={**body, 'ids': []}).status_code == 422
        assert local.post(url, json={**body, 'factory_id': 'huadeng'}).status_code == 404
        assert local.post(url, json={**body, 'ids': [ids[0], 'mail-truck']}).status_code == 404
        publish.assert_not_called()
        assert not list((tmp_path / 'rr-shipping-clipboard').glob('batch-*'))

        assert local.post(url, json=body).json() == {'copied': 2}
        publish.assert_called_once()
        paths = publish.call_args.args[0]
        assert [path.name for path in paths] == [item['filename'] for item in records]
        for path in paths:
            sheet = load_workbook(path).active
            assert sheet['C7'].value == '00' + str(sheet['E7'].value)
        assert local.post(url, json={**body, 'ids': [ids[1]]}).json() == {'copied': 1}
        assert publish.call_args.args[0][0].name == records[1]['filename']
        assert all(path.exists() for path in paths)
        assert history() == records
        client.app.dependency_overrides[get_current_user] = lambda: user('huadeng')
        assert local.post(url, json=body).status_code == 403
        assert publish.call_count == 2


def test_shipping_clipboard_disambiguates_names_and_cleans_failed_batches(tmp_path, monkeypatch):
    monkeypatch.setattr(shipping_clipboard.tempfile, 'gettempdir', lambda: str(tmp_path))
    publish = Mock()
    monkeypatch.setattr(shipping_clipboard, '_set_files', publish)
    docs = [('同名.xls', b'first'), ('同名.xls', b'second'), ('../CON.xlsx', b'third')]
    assert shipping_clipboard.copy_workbooks(docs) == 3
    first, second, third = publish.call_args.args[0]
    assert (first.name, second.name) == ('同名.xls', '同名 (2).xls')
    assert first.parent == second.parent == third.parent
    assert first.read_bytes() == b'first' and second.read_bytes() == b'second'
    publish.side_effect = RuntimeError('clipboard unavailable')
    with pytest.raises(RuntimeError):
        shipping_clipboard.copy_workbooks(docs)
    assert not publish.call_args.args[0][0].parent.exists()
    assert first.exists()
    os.utime(first.parent, (1, 1))
    publish.side_effect = None
    shipping_clipboard.copy_workbooks(docs[:1])
    assert not first.parent.exists()
    assert publish.call_args.args[0][0].read_bytes() == b'first'


@pytest.mark.skipif(os.name != 'nt', reason='Windows file drop protocol')
def test_shipping_clipboard_uses_one_persistent_file_drop_and_reports_errors(tmp_path, monkeypatch):
    from fastapi import HTTPException

    paths = [tmp_path / "客户 'A' & B.xlsx", tmp_path / '盐D155柜.xls']
    run = Mock()
    monkeypatch.setattr(subprocess, 'run', run)
    shipping_clipboard._set_files(paths)
    run.assert_called_once()
    command = run.call_args.args[0]
    assert '-STA' in command and 'SetFileDropList' in command[-1] and 'GetFileDropList' in command[-1]
    assert all(path.name not in command[-1] for path in paths)
    assert json.loads(run.call_args.kwargs['input']) == [str(path) for path in paths]
    run.side_effect = subprocess.TimeoutExpired(command, 15)
    with pytest.raises(HTTPException) as error:
        shipping_clipboard._set_files(paths)
    assert error.value.status_code == 503


@pytest.mark.parametrize('kind, key, label_cell, value_cell', [
    ('loading', 'consolidation', 'H14', 'J14'),
    ('truck', 'sharedTruck', 'G17', 'H17'),
])
def test_history_retains_cancelled_consolidation_without_printing_it(
    shipping_export_client, kind, key, label_cell, value_cell,
):
    client, _ = shipping_export_client
    params = {'factory_id': 'huaxing'}
    root = '/api/shipping/loading-sheets'
    export = root + ('/export' if kind == 'loading' else '/bulk-truck/export')
    body = {
        **params, 'header': {key: '同柜 A', 'includeConsolidation': False, 'customerPickup': True},
        'lines': [{'contract': 'C001', 'quantity': 12}],
    }
    created = client.post(export, json=body)
    assert created.status_code == 200
    if kind == 'loading':
        record, = client.get(root, params=params).json()['sheets']
    else:
        root = '/api/shipping/generated-docs'
        record, = client.get(root, params={**params, 'module': 'truck_export'}).json()['docs']
    endpoint = f"{root}/{record['id']}"
    saved = client.get(endpoint, params=params).json()['header']
    assert saved[key] == '同柜 A' and saved['includeConsolidation'] is False
    for workbook in (created, client.get(endpoint + '/download', params=params)):
        sheet = load_workbook(BytesIO(workbook.content)).active
        assert sheet[label_cell].value is None and sheet[value_cell].value is None
    preview = client.post(endpoint + '/preview', params=params)
    assert preview.status_code == 200
    assert '拼柜：' not in preview.text and '同柜 A' not in preview.text
    confirmed = client.post(export, json={**body, 'header': {**saved, 'includeConsolidation': True}})
    assert confirmed.status_code == 200
    sheet = load_workbook(BytesIO(confirmed.content)).active
    assert sheet[label_cell].value == '拼柜：' and sheet[value_cell].value == '同柜 A'


def test_mail_transport_wins_over_task_and_no_company_is_guessed_when_task_is_ambiguous():
    task = ShippingTask(items_json=json.dumps([{'transport_company': '本地车队'}, {'transportCompany': '本地车队'}]))
    assert shipping_loading.task_transport(task, {}) == '本地车队'
    assert shipping_loading.task_transport(task, {'transport_company': 'Maersk A/S'}) == 'Maersk A/S'
    task.items_json = json.dumps([{'transport_company': '甲'}, {'transport_company': '乙'}])
    assert shipping_loading.task_transport(task, {}) == ''
    task.items_json = '[]'
    assert shipping_loading.task_transport(task, {}) == ''
    content = shipping_loading.render_xls({'header': {'originPort': '盐田'}, 'lines': []})
    assert xlrd.open_workbook(file_contents=content).sheet_by_index(0).cell_value(3, 4) == '出盐田'


@pytest.mark.parametrize('site', ['huaxing', 'huadeng', 'huakang-a', 'huakang-b', 'huakang-d'])
def test_saving_either_sheet_adds_brands_only_to_its_factory(shipping_export_client, tmp_path, monkeypatch, site):
    desktop = tmp_path / 'Desktop'
    monkeypatch.setenv('SHIPPING_DESKTOP_DIR', str(desktop))
    client, user = shipping_export_client
    root = '/api/shipping/loading-sheets'
    other = 'huaxing' if site != 'huaxing' else 'huadeng'
    client.app.dependency_overrides[get_current_user] = lambda: user(site, other)
    params = {'factory_id': site}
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
        'factory_id': other, 'header': {'brandNote': '另一个厂区的客户'},
    })
    assert repeated.status_code == other_factory.status_code == 200
    brands = client.get(f'{root}/brands', params=params).json()['brands']
    assert sorted(brand.casefold() for brand in brands) == ['moonbeam toys', '星月客户']
    assert client.get(f'{root}/brands', params={'factory_id': other}).json() == {'brands': ['另一个厂区的客户']}

    client.app.dependency_overrides[get_current_user] = lambda: user(other)
    assert client.get(f'{root}/brands', params=params).status_code == 403
    assert client.get(f'{root}/brands', params={'factory_id': 'huakang-c'}).status_code == 422


def test_brand_history_ignores_hq_and_unsupported_w217(shipping_export_client):
    client, _ = shipping_export_client
    with contextmanager(client.app.dependency_overrides[get_db])() as db:
        for site in ('huaxing', 'huadeng'):
            common = dict(factory_id=site, created_at='2026-11-01T09:00:00', created_by='test-user', lines_json='[]')
            db.add(ShippingLoadingSheet(
                **common, id=f'hq-{site}', number='HQ1', sheet_date='2026-11-01', totals_json='{}',
                header_json='{"_variant":"hq","brandNote":"HQ品牌"}',
            ))
            db.add(ShippingGeneratedDoc(
                **common, id=f'w217-{site}', task_id=f'task-{site}', module=shipping_autogen.W217_MODULE,
                filename='w217.xls', header_json='{"brand":"W217品牌"}',
            ))
        db.commit()
    url = '/api/shipping/loading-sheets/brands'
    assert client.get(url, params={'factory_id': 'huadeng'}).json() == {'brands': []}
    assert client.get(url, params={'factory_id': 'huaxing'}).json() == {'brands': ['W217品牌']}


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
    ({'sheetDate': '2026-12-07', 'originPort': '盐田', 'vehicle': 'W218'}, '2026年盐田散货W218车.xlsx'),
    ({'sheetDate': '2027-01-02', 'originPort': '蛇口', 'cargoType': '柜货', 'vehicle': 'W219车'}, '2027年蛇口柜货W219车.xlsx'),
    ({'warehouseAddress': '盐田', 'vehicle': 'D180'}, 'Goliath 盐D180车 出货表.xlsx'),
    ({'warehouseAddress': ' 东莞冠宏仓 ', 'originPort': '盐田', 'vehicle': '007', 'tradingHouse': '其他'},
     'Goliath 东D007车 出货表.xlsx'),
    ({'warehouseAddress': '', 'originPort': '盐田', 'vehicle': 'D181车'}, 'Goliath D181车 出货表.xlsx'),
])
def test_truck_export_name_matches_history_download_and_preview(shipping_export_client, header, filename):
    client, _ = shipping_export_client
    params = {'factory_id': 'huaxing'}
    exported = client.post('/api/shipping/loading-sheets/bulk-truck/export', json={
        **params, 'header': {**header, 'tableName': '手填表头'},
        'lines': [{'tradingHouse': 'Goliath', 'filingCode': '42661', 'so': 'SO-A', 'remark': '先装'},
                  {'tradingHouse': '其他', 'so': 'SO-B', 'remark': '后装'}],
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
    assert detail['header']['_truckLayout'] == 'goliath-d180-v3'
    assert [line['remark'] for line in detail['lines']] == ['先装', '后装']
    assert detail['header']['cargoType'] == header.get('cargoType', '散货')
    downloaded = client.get(endpoint + '/download', params=params)
    assert downloaded.status_code == 200
    assert unquote(downloaded.headers['content-disposition'].split("''", 1)[1]) == filename
    browser = client.get(endpoint + '/download', params={**params, 'browser_download': True})
    expected_copy = filename if filename.startswith('Goliath') else '华兴-' + filename
    assert unquote(browser.headers['content-disposition'].split("''", 1)[1]) == expected_copy
    preview = client.post(endpoint + '/preview', params=params).json()
    assert preview['filename'] == filename
    assert preview['sheets']
    assert preview['sheets'][0]['cells'][0][0]['v'] == '华兴（河源）玩具制品有限公司'
    assert preview['sheets'][0]['cells'][6][4]['v'] == '42661'
    assert preview['sheets'][0]['cells'][6][22]['v'] == '先装'
    assert preview['sheets'][0]['cells'][7][22]['v'] == '后装'
    assert preview['sheets'][0]['cells'][6][23]['v'] == 'SO-A'
    for content in (exported.content, downloaded.content):
        ws = load_workbook(BytesIO(content)).active
        assert ws['A1'].value == '华兴（河源）玩具制品有限公司' and ws['A2'].value == '成品出货单'
        assert ws['E7'].value == '42661' and ws['X5'].value == 'SO'
        assert [ws[key].value for key in ('W5', 'W7', 'W8')] == ['备注', '先装', '后装']
        assert ws['C17'].value == '看右侧' and ws.print_area.endswith('$W$22')
        assert ws['T22'].value is not None
    assert client.get(endpoint + '/download', params={'factory_id': 'huadeng'}).status_code == 404
    assert client.patch(endpoint + '/header', params=params, json={'remark': '先装'}).status_code == 200
    updated = client.get(endpoint, params=params).json()
    assert updated['header']['exceptionNote'] == '先装'
    assert [line['remark'] for line in updated['lines']] == ['先装', '后装']


@pytest.mark.parametrize('houses', [('彩星', '仙霸'), ('仙霸', '彩星')])
def test_truck_auto_inner_pack_follows_each_schedule_house(shipping_export_client, houses):
    client, user = shipping_export_client
    items = [dict(product_code=f'A{i}', trading_house=house, quantity=12, cartons=2, inner_pack=3)
             for i, house in enumerate(houses)]
    with contextmanager(client.app.dependency_overrides[get_db])() as db:
        db.add(ShippingTask(
            id='mixed', factory_id='huaxing', mail_item_id='', source_group_key='', source='mail',
            so_number='TEST-1', customer=houses[0], container_type='', port='盐田', destination_country='美国',
            shipment_mode='truck', status='review', planned_ship_date='2027-01-12', si_deadline='', cutoff_date='',
            items_json=json.dumps(items), warnings_json='[]', created_at='', updated_at='',
        ))
        db.commit()
        draft = shipping_bulk_truck.draft_bulk(db, user('huaxing'), 'huaxing', 'mixed')
        assert draft['header']['vehicle'] == ''
        auto, = shipping_autogen.generate_for_task(db, user('huaxing'), 'huaxing', 'mixed', {'truck_bulk'})
    endpoint = f"/api/shipping/generated-docs/{auto['id']}"
    params = {'factory_id': 'huaxing'}
    saved = client.get(endpoint, params=params).json()
    ws = load_workbook(BytesIO(client.get(endpoint + '/download', params=params).content)).active
    assert ws['I5'].value == '内装箱'
    for i, house in enumerate(houses):
        expected = 3 if house == '仙霸' else None
        for line in (draft['lines'][i], saved['lines'][i]):
            assert line['tradingHouse'] == house and line.get('innerPack') == expected
        assert ws[f'B{7+i}'].value == house and ws[f'I{7+i}'].value == expected


def test_truck_auto_preserves_item_so_numbers_and_gaps(shipping_export_client):
    client, user = shipping_export_client
    items = [{'product_code': 'A1', 'so_number': '001/A'}, {'product_code': 'A2'}, {'product_code': 'A3', 'so': '002'}]
    with contextmanager(client.app.dependency_overrides[get_db])() as db:
        db.add(ShippingTask(
            id='split-so', factory_id='huaxing', mail_item_id='', source_group_key='', source='mail',
            so_number='TASK-ONLY', customer='Goliath', container_type='', port='盐田', destination_country='英国',
            shipment_mode='truck', status='review', planned_ship_date='2027-01-12', si_deadline='', cutoff_date='',
            items_json=json.dumps(items), warnings_json='[]', created_at='', updated_at='',
        ))
        db.commit()
        draft = shipping_bulk_truck.draft_bulk(db, user('huaxing'), 'huaxing', 'split-so')
        assert [line['so'] for line in draft['lines']] == ['001/A', '', '002']
        auto, = shipping_autogen.generate_for_task(db, user('huaxing'), 'huaxing', 'split-so', {'truck_bulk'})
    url = f"/api/shipping/generated-docs/{auto['id']}/download"
    ws = load_workbook(BytesIO(client.get(url, params={'factory_id': 'huaxing'}).content)).active
    assert [ws[cell].value for cell in ('C17', 'X7', 'X8', 'X9')] == ['看右侧', '001/A', None, '002']
    assert ws.print_area.endswith('$W$22')


def test_truck_footer_follows_confirmed_factory_mail_and_keeps_line_references(shipping_export_client):
    client, user = shipping_export_client
    params = {'factory_id': 'huaxing'}
    root = '/api/shipping'
    with contextmanager(client.app.dependency_overrides[get_db])() as db:
        for i, (site, status) in enumerate([('huaxing', 'confirmed'), ('huaxing', 'pending'), ('huadeng', 'confirmed')]):
            db.add(ShippingMailItem(
                id=f'mail-{i}', factory_id=site, batch_id='', filename='booking.pdf', fingerprint=str(i), subject='',
                sender='', received_at='', status=status,
                fields_json=json.dumps({'so_number': f'00{i}/SO', 'booking_no': 'OTHER'}),
                items_json='[]', warnings_json='[]', trace_json='[]', task_ids_json='[]', created_at='', updated_at='',
            ))
            db.add(ShippingTask(
                id=f'linked-{i}', factory_id='huaxing', mail_item_id=f'mail-{i}', source_group_key='', source='schedule',
                so_number=f'C{i}', customer='彩星', container_type='', port='盐田', destination_country='英国',
                shipment_mode='truck', status='review', planned_ship_date='2026-12-23', si_deadline='', cutoff_date='',
                items_json=json.dumps([{'product_code': 'TEST01', 'contract_no': f'C{i}', 'quantity': 24,
                                        'mail_so': 'unverified'}]), warnings_json='[]', created_at='', updated_at='',
            ))
        db.commit()
        auto, = shipping_autogen.generate_for_task(db, user('huaxing'), 'huaxing', 'linked-0', {'truck_bulk'})
    url = f"{root}/generated-docs/{auto['id']}"
    for query in (params, {**params, 'mail_source': True}):
        assert client.get(url, params=query).json()['header']['mailSoNumbers'] == ['000/SO']
    automatic = load_workbook(BytesIO(client.get(url + '/download', params=params).content)).active
    assert automatic['C17'].value == '000/SO' and automatic['C19'].value == '盐田'
    hits = client.get(root + '/loading-sheets/product-search', params={**params, 'q': 'TEST01'}).json()['items']
    assert {line['contract_no']: line.get('mail_so') for line in hits} == {'C0': '000/SO', 'C1': None, 'C2': None}
    for i in range(3):
        rows = client.get(root + '/schedule/rows', params={**params, 'contract_no': f'C{i}', 'product_code': 'TEST01'}).json()['rows']
        assert rows[0].get('mail_so') == ('000/SO' if not i else None)
    endpoint = root + '/loading-sheets/bulk-truck'
    draft = client.post(endpoint + '/draft', json={**params, 'task_id': 'linked-0'}).json()
    assert draft['header']['mailSoNumbers'] == ['000/SO']
    draft['lines'][0]['so'] = 'SC700151139-2700'
    draft['lines'].append({'so': 'SC700151139-4700', 'filingCode': 'TEST02', 'mailSo': 'DO26-3221'})
    draft['header']['warehouseAddress'] = '盐田'
    result = client.post(endpoint + '/export', json={**params, **draft})
    assert result.status_code == 200, result.text
    history = root + '/generated-docs'
    saved, = client.get(history, params={**params, 'module': 'truck_export'}).json()['docs']
    detail = f"{history}/{saved['id']}"
    preview, = client.post(detail + '/preview', params=params).json()['sheets']
    assert preview['cells'][16][2]['v'] == '看右侧' and preview['cells'][18][2]['v'] == '盐田'
    for raw in (result.content, client.get(detail + '/download', params=params).content):
        sheet = load_workbook(BytesIO(raw)).active
        assert sheet['C17'].value == '看右侧' and sheet['C19'].value == '盐田'
        assert sheet['X7'].value == 'SC700151139-2700' and sheet['X8'].value == 'SC700151139-4700'


def test_mail_truck_with_d_number_uses_site_initial_and_customer(shipping_export_client):
    client, user = shipping_export_client
    with contextmanager(client.app.dependency_overrides[get_db])() as db:
        db.add(ShippingTask(
            id='d-truck', factory_id='huaxing', mail_item_id='', source_group_key='', source='mail',
            so_number='TEST-2', customer='Goliath', container_type='', port='蛇口', destination_country='美国',
            shipment_mode='truck', status='review', planned_ship_date='2027-01-12', si_deadline='', cutoff_date='',
            items_json=json.dumps([{'product_code': 'A01', 'vehicle': 'D009车',
                                    'product_name': '玩具车', 'product_name_en': 'Toy car'}]),
            warnings_json='[]', created_at='', updated_at='',
        ))
        db.commit()
        doc, = shipping_autogen.generate_for_task(db, user('huaxing'), 'huaxing', 'd-truck', {'truck_bulk'})
    assert doc['filename'] == 'Goliath 蛇D009车 出货表.xlsx'
    endpoint = f"/api/shipping/generated-docs/{doc['id']}"
    detail = client.get(endpoint, params={'factory_id': 'huaxing'}).json()
    assert detail['filename'] == doc['filename']
    assert detail['header']['vehicle'] == 'D009'
    assert detail['header']['warehouseAddress'] == '蛇口'
    assert detail['header']['mailSoNumbers'] == []
    assert detail['lines'][0]['name'] == '玩具车'
    assert detail['lines'][0]['productNames'] == {'zh': '玩具车', 'en': 'Toy car'}


@pytest.mark.parametrize('pickup', [False, True])
def test_truck_product_name_display_in_history_preview_and_excel(shipping_export_client, pickup):
    client, _ = shipping_export_client
    params = {'factory_id': 'huaxing'}
    names = {'zh': '万圣节装饰品（HS 9505.90）', 'en': 'Halloween decoration', 'custom': '万圣节装饰品 Halloween'}
    displayed = [('zh', names['zh']), ('en', names['en']), ('both', names['zh'] + ' / ' + names['en']),
                 ('custom', names['custom'])]
    lines = [{'filingCode': f'A{i}', 'name': name, 'productNames': {**names, 'display': mode}}
             for i, (mode, name) in enumerate(displayed)]
    body = {**params, 'sourceFactoryId': 'huaxing', 'lines': lines,
            'header': {'vehicle': 'D180', 'customerPickup': pickup, 'warehouseAddress': '盐田', 'tradingHouse': 'Goliath'}}
    exported = client.post('/api/shipping/loading-sheets/bulk-truck/export', json=body)
    assert exported.status_code == 200
    root = '/api/shipping/generated-docs'
    saved, = client.get(root, params={**params, 'module': 'truck_export'}).json()['docs']
    detail = f"{root}/{saved['id']}"
    stored = client.get(detail, params=params).json()['lines']
    assert [line['productNames'] for line in stored] == [line['productNames'] for line in lines]
    expected = [line['name'] for line in lines]
    assert [line['name'] for line in stored] == expected
    preview, = client.post(detail + '/preview', params=params).json()['sheets']
    assert [preview['cells'][6+i][6]['v'] for i in range(len(lines))] == expected
    for raw in (exported.content, client.get(detail + '/download', params=params).content):
        ws = load_workbook(BytesIO(raw)).active
        assert [ws[f'G{7+i}'].value for i in range(len(lines))] == expected


def test_shipper_defaults_apply_to_new_huaxing_sheets_only(shipping_export_client):
    client, _ = shipping_export_client
    root = '/api/shipping/loading-sheets'
    lines = [{'contract': 'A', 'quantity': 12}]
    cabinet = client.post(root + '/export', json={'factory_id': 'huaxing', 'header': {}, 'lines': lines})
    assert cabinet.status_code == 200
    assert load_workbook(BytesIO(cabinet.content)).active['A3'].value == '发货商: 华兴玩具制品（河源）有限公司'
    truck = client.post(root + '/bulk-truck/export', json={
        'factory_id': 'huadeng', 'header': {'shipper': '其他发货商', 'factory_id': 'huaxing'}, 'lines': lines,
    })
    assert truck.status_code == 200
    assert load_workbook(BytesIO(truck.content)).active['A3'].value == '发货商: 其他发货商'


@pytest.mark.parametrize('site', ['huakang-a', 'huakang-b', 'huakang-d', 'huadeng'])
def test_non_huaxing_shippers_follow_only_local_mail_and_selected_value(shipping_export_client, site):
    client, user = shipping_export_client
    client.app.dependency_overrides[get_current_user] = lambda: user(site)
    root = '/api/shipping/loading-sheets'
    with contextmanager(client.app.dependency_overrides[get_db])() as db:
        for task_id, factory, company in [('none', site, ''), ('linked', site, '邮件公司'),
                                         ('same', site, shipping_loading.SHIPPER), ('foreign', 'huaxing', '其他厂邮件')]:
            db.add(ShippingMailItem(
                id=task_id, factory_id=factory, batch_id='', filename='booking.pdf', fingerprint=task_id,
                subject='', sender='', received_at='', status='confirmed', items_json='[]',
                fields_json=json.dumps({'so_number': task_id, 'shipper': company}),
                warnings_json='[]', trace_json='[]', task_ids_json='[]', created_at='', updated_at='',
            ))
            db.add(ShippingTask(
                id=task_id, factory_id=site, source_group_key=task_id, source='mail', mail_item_id=task_id,
                so_number=task_id, customer='ABC', container_type='20GP', port='盐田', destination_country='英国',
                shipment_mode='container', status='review', planned_ship_date='2026-12-20', si_deadline='',
                cutoff_date='', items_json='[{"product_code":"ITEM","quantity":12}]', warnings_json='[]',
                created_at='', updated_at='',
            ))
        for module, default in [('so_dk', shipping_loading.SHIPPER), ('truck_bulk', shipping_goliath.TITLES[site]),
                                ('truck_buzzbee', shipping_loading.SHIPPER)]:
            db.add(ShippingGeneratedDoc(
                id=module, factory_id=site, task_id='none', module=module, filename='旧单.xlsx',
                header_json=json.dumps({'shipper': default, 'soNo': 'none'}), lines_json='[]',
                created_at='2026-11-01T09:00:00', created_by='test-user',
            ))
        db.add(ShippingGeneratedDoc(
            id='old-buzzbee', factory_id=site, task_id='linked', module='truck_buzzbee', filename='客上车.xls',
            header_json=json.dumps({'shipper': shipping_loading.SHIPPER}), lines_json='[]',
            created_at='2026-11-01T09:00:00', created_by='test-user',
        ))
        db.commit()
    buzzbee = '/api/shipping/generated-docs/old-buzzbee'
    source = client.get(buzzbee, params={'factory_id': site, 'mail_source': True}).json()
    assert source['header']['shipper'] == '邮件公司' and source['shipperFromMail'] is True
    assert client.get(buzzbee, params={'factory_id': site}).json()['header']['shipper'] == shipping_loading.SHIPPER
    for suffix, module in [('', 'so_dk'), ('/bulk-truck', 'truck_bulk'), ('/truck', 'truck_buzzbee')]:
        url = root + suffix
        for task, expected in [('none', ''), ('linked', '邮件公司'), ('same', shipping_loading.SHIPPER), ('foreign', '')]:
            res = client.post(url + '/draft', json={'factory_id': site, 'task_id': task})
            assert res.status_code == 200, res.text
            assert res.json()['header']['shipper'] == expected
            assert res.json()['shipperFromMail'] is bool(expected)
        detail = '/api/shipping/generated-docs/' + module
        assert client.get(detail, params={'factory_id': site, 'mail_source': True}).json()['header']['shipper'] == ''
        old = shipping_goliath.TITLES[site] if module == 'truck_bulk' else shipping_loading.SHIPPER
        assert client.get(detail, params={'factory_id': site}).json()['header']['shipper'] == old
        assert client.get(detail, params={'factory_id': 'huaxing'}).status_code == 403
        for pickup, company in [(False, ''), (True, '自选发货商')]:
            result = client.post(url + '/export', json={
                'factory_id': site, 'header': {'shipper': company, 'customerPickup': pickup},
                'lines': [{'contract': 'A', 'quantity': 12}],
            })
            assert result.status_code == 200, result.text
            if module == 'truck_buzzbee':
                history = '/api/shipping/generated-docs'
                saved = client.get(history, params={'factory_id': site, 'module': 'truck_export'}).json()['docs'][0]
                download = client.get(f"{history}/{saved['id']}/download", params={'factory_id': site})
                assert download.status_code == 200
                for response in (result, download):
                    sheet = xlrd.open_workbook(file_contents=response.content).sheet_by_index(0)
                    assert sheet.cell_value(0, 0) == '发货商：' + company
            else:
                assert load_workbook(BytesIO(result.content)).active['A3'].value.strip() == ('发货商: ' + company).strip()


@pytest.mark.parametrize('truck', [False, True], ids=['cabinet', 'truck'])
@pytest.mark.parametrize('second_so', ['001/A', '002/B'], ids=['single-so', 'multiple-so'])
def test_pickup_so_position_in_preview_export_and_download(shipping_export_client, truck, second_so):
    client, _ = shipping_export_client
    params = {'factory_id': 'huaxing'}
    root = '/api/shipping/loading-sheets'
    header = {'customerPickup': True, 'originPort': '盐田'}
    if truck:
        header.update(vehicle='D180', tradingHouse='Goliath', mailSoNumbers=['MAIL'])
    else:
        header.update(number='D155', tradingCompany='Casdon', soNo='MAIL')
    note = 'remark' if truck else 'cabinetRemark'
    lines = [{'filingCode': 'A', 'quantity': 12, 'so': '001/A', note: '先装'},
             {'filingCode': 'B', 'quantity': 24, 'so': second_so, note: '后装'}]
    url = root + ('/bulk-truck/export' if truck else '/export')
    exported = client.post(url, json={**params, 'header': header, 'lines': lines})
    assert exported.status_code == 200, exported.text
    if truck:
        root = '/api/shipping/generated-docs'
        record, = client.get(root, params={**params, 'module': 'truck_export'}).json()['docs']
    else:
        record, = client.get(root, params=params).json()['sheets']
    assert '客上车' in record['filename']
    detail = f"{root}/{record['id']}"
    multiple = second_so != '001/A'
    footer_row = 17 if truck else 15
    footer = '看右侧' if multiple else '001/A'
    preview, = client.post(detail + '/preview', params=params).json()['sheets']
    assert preview['cells'][2][5]['v'] == '客上车出货如下：'
    assert preview['cells'][footer_row - 1][2]['v'] == footer
    assert preview['totalColumns'] == (24 if multiple else 23)
    assert preview['cells'][6][-1]['v'] == ('001/A' if multiple else '先装')
    for response in (exported, client.get(detail + '/download', params=params)):
        ws = load_workbook(BytesIO(response.content)).active
        assert ws[f'C{footer_row}'].value == footer
        assert [ws[cell].value for cell in ('V5', 'W5', 'W7', 'W8')] == ['品牌', '备注', '先装', '后装']
        assert ws.print_area.endswith('$W$22' if truck else '$W$20')
        assert ws.column_dimensions['X'].hidden == (not multiple)
        if multiple:
            assert [ws[cell].value for cell in ('X5', 'X7', 'X8')] == ['SO', '001/A', '002/B']
            assert not ws['X7'].border.right


@pytest.mark.parametrize('truck', [False, True], ids=['cabinet', 'truck'])
@pytest.mark.parametrize('pickup', [False, True])
def test_printed_remarks_center_visible_text_including_merged_rows(truck, pickup):
    header = dict(includeExtraRemark=True, customerPickup=pickup)
    key = 'remark' if truck else 'cabinetRemark'
    padded = ' ' * 19 + '5 555'
    lines = [
        {key: '55555', 'extraRemark': padded, 'sharedCells': {'extraRemark': 'pair'}, 'so': '001'},
        {key: ' 5 55  ', 'extraRemark': padded, 'sharedCells': {'extraRemark': 'pair'}, 'so': '002'},
        {key: ' 先 装  \n  再查 ', 'extraRemark': '\u3000=001  A  \n\t复核 \u3000', 'so': '003'},
    ]
    if truck:
        raw = shipping_goliath.render(shipping_goliath.stamp(header), lines, 'huaxing')
    else:
        raw = shipping_casdon.render(header, lines, factory_id='huaxing')
    sheet = load_workbook(BytesIO(raw)).active
    assert 'X7:X8' in sheet.merged_cells and 'W7:W8' not in sheet.merged_cells
    assert [sheet[addr].value for addr in ('W7', 'W8', 'X7', 'W9', 'X9')] == [
        '55555', '5 55', '5 555', '先 装\n再查', '=001  A\n复核']
    assert sheet['X9'].data_type == 's' and lines[0]['extraRemark'] == padded
    assert sheet['Y7'].value == '001' and sheet['Y7'].alignment.horizontal == 'left'
    preview, = file_open.workbook_preview('出货表.xlsx', raw)
    for address in ('W5', 'X5', 'W7', 'W8', 'X7', 'W9', 'X9'):
        cell = sheet[address]
        assert cell.font.bold and cell.font.sz == 11 and cell.font.color.rgb == 'FFFF0000'
        assert cell.alignment.horizontal == cell.alignment.vertical == 'center'
        assert cell.alignment.wrap_text
        shown = preview['cells'][cell.row - 1][cell.column - 1]
        assert shown['v'] == cell.value and shown['bold'] and shown['color'] == '#ff0000'
        assert (shown['align'], shown['valign']) == ('center', 'middle')
    assert preview['cells'][6][23]['rs'] == 2


@pytest.mark.parametrize('kind', ['dk', 'truck'])
@pytest.mark.parametrize('pickup,house,side_so', [
    (False, '测试', False), (True, '测试', True), (False, '仙霸', True), (True, '仙霸', False),
])
def test_optional_second_remark_in_export_history_preview_and_import(shipping_export_client, kind, pickup, house, side_so):
    client, _ = shipping_export_client
    truck = kind == 'truck'
    factory = {'factory_id': 'huaxing'}
    root = '/api/shipping/loading-sheets'
    endpoint = root + ('/bulk-truck/export' if truck else '/export')
    header = dict(includeExtraRemark=True, customerPickup=pickup, originPort='盐田', vessel='船/名', voyage='001',
                  destination='测试目的地', mailSoNumbers=['MAIL'], soNo='MAIL', vehicle='D180', loadingNote='拍照')
    note = 'remark' if truck else 'cabinetRemark'
    company = 'tradingHouse' if truck else 'tradingCompany'
    if truck:
        header['exceptionNote'] = '异常'
    lines = [
        {company: house, note: original, 'extraRemark': '=单独存放', 'sharedCells': {'extraRemark': 'group'},
         'so': so, 'filingCode': code, 'quantity': 12, 'coefficient': 6, 'cartons': 2, 'innerPack': 3,
         'shippingNote': '船期', 'blankAfter': code == 'A', 'category': '塑胶', 'cbmOverride': 1.25}
        for original, so, code in [('先装', '001/A', 'A'), ('后装', '002' if side_so else '001/A', 'B')]
    ]
    exported = client.post(endpoint, json={**factory, 'header': header, 'lines': lines})
    assert exported.status_code == 200, exported.text
    if truck:
        history = '/api/shipping/generated-docs'
        record, = client.get(history, params={**factory, 'module': 'truck_export'}).json()['docs']
    else:
        history = root
        record, = client.get(history, params=factory).json()['sheets']
    detail = f"{history}/{record['id']}"
    saved = client.get(detail, params=factory).json()
    assert saved['header']['includeExtraRemark'] is True
    assert [line['extraRemark'] for line in saved['lines']] == ['=单独存放'] * 2
    first, second, side = 'XYZ' if house == '仙霸' else 'WXY'
    preview, = client.post(detail + '/preview', params=factory).json()['sheets']
    assert preview['totalColumns'] == 24 + (house == '仙霸') + side_so
    preview_note = preview['cells'][6][-2 if side_so else -1]
    assert preview_note['v'] == '=单独存放' and preview_note['rs'] == 3
    assert (preview_note['align'], preview_note['valign']) == ('center', 'middle')
    downloaded = client.get(detail + '/download', params=factory)
    for result in (exported, downloaded):
        sheet = load_workbook(BytesIO(result.content)).active
        assert [sheet[col+'5'].value for col in (first, second)] == ['备注', '备注2']
        assert sheet[first+'7'].value == ('先装 / 异常' if truck else '先装')
        assert sheet[first+'9'].value == '后装'
        assert sheet[second+'7'].data_type == 's' and sheet[second+'7'].value == '=单独存放'
        for row in ('5', '7'):
            original, added = sheet[first+row], sheet[second+row]
            assert original.font == copy(added.font) and original.alignment == copy(added.alignment)
        assert f'{second}7:{second}9' in sheet.merged_cells
        assert sheet.print_area.endswith(f'${second}${22 if truck else 20}')
        assert sheet.column_dimensions[side].hidden == (not side_so)
        if side_so:
            assert [sheet[side+r].value for r in ('5', '7', '9')] == ['SO', '001/A', '002']
    imported = client.post(root + '/import-workbook', data={**factory, 'kind': kind},
                           files={'file': ('shipment.xlsx', downloaded.content)})
    assert imported.status_code == 200, imported.text
    draft = imported.json()['draft']
    assert draft['header']['includeExtraRemark'] and bool(draft['header'].get('customerPickup')) == pickup
    assert draft['header']['vessel'] == '船/名'
    assert draft['header']['mailSoNumbers' if truck else 'destination'] == (['MAIL'] if truck else '测试目的地')
    a, b = draft['lines']
    assert (a[note], b[note]) == ('先装', '后装')
    assert a['extraRemark'] == b['extraRemark'] == '=单独存放'
    assert a['sharedCells']['extraRemark'] == b['sharedCells']['extraRemark']
    assert [a['so'], b['so']] == [line['so'] for line in lines]
    assert a['blankAfter'] and a['cbmOverride'] == 1.25
    assert a['shippingNote' if truck else 'category'] == ('船期' if truck else '塑胶')
    if house == '仙霸':
        assert a['innerPack'] == 3


@pytest.mark.parametrize('truck', [False, True], ids=['cabinet', 'truck'])
def test_cancelled_extra_remark_does_not_leak_into_sheet_or_history(shipping_export_client, truck):
    client, _ = shipping_export_client
    factory = {'factory_id': 'huaxing'}
    root = '/api/shipping/loading-sheets'
    url = root + ('/bulk-truck/export' if truck else '/export')
    note = 'remark' if truck else 'cabinetRemark'
    lines = [
        {note: '原备注', 'extraRemark': '取消的内容', 'sharedCells': {'remark': 'r', 'extraRemark': 'e'},
         'quantity': 1, 'so': so} for so in ('001', '002')
    ]
    header = {'includeExtraRemark': False}
    denied = client.post(url, json={**factory, 'sourceFactoryId': 'huadeng', 'header': header, 'lines': lines})
    assert denied.status_code == 409
    exported = client.post(url, json={**factory, 'header': header, 'lines': lines})
    assert exported.status_code == 200
    sheet = load_workbook(BytesIO(exported.content)).active
    assert [sheet[cell].value for cell in ('W5', 'X5', 'W7', 'X7', 'X8')] == ['备注', 'SO', '原备注', '001', '002']
    assert 'W7:W8' in sheet.merged_cells
    assert all(cell.value != '取消的内容' for row in sheet for cell in row)
    if truck:
        root = '/api/shipping/generated-docs'
        record, = client.get(root, params={**factory, 'module': 'truck_export'}).json()['docs']
    else:
        record, = client.get(root, params=factory).json()['sheets']
    saved = client.get(f"{root}/{record['id']}", params=factory).json()
    assert all('extraRemark' not in row and row['sharedCells'] == {'remark': 'r'} for row in saved['lines'])


def test_pickup_truck_history_preview_and_download(shipping_export_client):
    client, _ = shipping_export_client
    params = {'factory_id': 'huaxing'}
    url = '/api/shipping/loading-sheets/bulk-truck/export'
    body = {**params, 'sourceFactoryId': 'huaxing',
            'header': {'vehicle': 'D180', 'originPort': '盐田', 'truckType': '10T', 'customerPickup': True,
                       'tradingHouse': 'Goliath', 'warehouseAddress': '盐田23号仓', 'shipper': '邮件发货商'},
            'lines': [{'filingCode': 'A', 'remark': '先装'}, {'filingCode': 'B', 'remark': '后装'}]}
    assert client.post(url, json={**body, 'sourceFactoryId': 'huadeng'}).status_code == 409
    exported = client.post(url, json=body)
    assert exported.status_code == 200
    root = '/api/shipping/generated-docs'
    saved, = client.get(root, params={**params, 'module': 'truck_export'}).json()['docs']
    assert saved['filename'] == 'Goliath 盐D180车 客上车 出货表.xlsx'
    detail = f"{root}/{saved['id']}"
    browser = client.get(detail + '/download', params={**params, 'browser_download': True})
    for response in (exported, browser):
        assert unquote(response.headers['content-disposition'].split("''", 1)[1]) == saved['filename']
    for custom, expected in [('手动改名', '手动改名.xlsx'), ('', saved['filename'])]:
        result = client.patch(detail + '/header', params=params, json={'filenameOverride': custom})
        assert result.json()['filename'] == expected
    stored = client.get(detail, params=params).json()
    assert stored['header']['customerPickup'] is True
    assert stored['header']['shipper'] == '华兴玩具制品（河源）有限公司'
    assert [line['remark'] for line in stored['lines']] == ['先装', '后装']
    preview_doc = client.post(detail + '/preview', params=params).json()
    assert preview_doc['filename'] == stored['filename'] == saved['filename']
    preview, = preview_doc['sheets']
    assert preview['cells'][2][5]['v'] == '客上车出货如下：' and preview['totalColumns'] == 23
    assert preview['cells'][2][0]['v'] == '发货商: 华兴玩具制品（河源）有限公司'
    assert preview['cells'][6][22]['v'] == '先装' and preview['cells'][7][22]['v'] == '后装'
    for raw in (exported.content, client.get(detail + '/download', params=params).content):
        ws = load_workbook(BytesIO(raw)).active
        assert ws['A1'].value == '华兴（河源）玩具制品有限公司'
        assert ws['A3'].value == '发货商: 华兴玩具制品（河源）有限公司'
        assert ws['J3'].value == '车头注明： 盐D180车' and ws['P3'].value == '10T'
        assert ws['R3'].value is None and ws['S3'].value is None
        assert [ws[coord].value for coord in ('W5', 'W7', 'W8')] == ['备注', '先装', '后装']
        assert ws.column_dimensions['X'].hidden and ws['C17'].value is None


def test_truck_inner_pack_validates_and_persists_only_simba(shipping_export_client):
    client, _ = shipping_export_client
    params = {'factory_id': 'huaxing'}
    url = '/api/shipping/loading-sheets/bulk-truck/export'
    lines = [dict(tradingHouse='彩星', innerPack=9), dict(tradingHouse='仙霸', innerPack=1.5)]
    body = {**params, 'header': {'vehicle': 'D103'}, 'lines': lines}
    rejected = client.post(url, json=body)
    assert rejected.status_code == 422 and '第 2 行内装箱' in rejected.text
    lines[1]['innerPack'] = '4'
    exported = client.post(url, json=body)
    assert exported.status_code == 200
    root = '/api/shipping/generated-docs'
    saved, = client.get(root, params={**params, 'module': 'truck_export'}).json()['docs']
    endpoint = f"{root}/{saved['id']}"
    first, second = client.get(endpoint, params=params).json()['lines']
    assert 'innerPack' not in first and second['innerPack'] == 4
    for content in (exported.content, client.get(endpoint + '/download', params=params).content):
        sheet = load_workbook(BytesIO(content)).active
        assert sheet['I5'].value == '内装箱' and sheet['I7'].value is None and sheet['I8'].value == 4


def test_truck_merged_detail_export_history_and_workbook_import(shipping_export_client):
    client, _ = shipping_export_client
    params = {'factory_id': 'huaxing'}
    shared = {'country': 'C', 'so': 'S', 'remark': 'R'}
    lines = [dict(filingCode=code, country='德国', so='0001', remark='拍照', sharedCells=shared)
             for code in ('01', '02')]
    exported = client.post('/api/shipping/loading-sheets/bulk-truck/export', json={
        **params, 'header': {'vehicle': 'D102', 'sheetDate': '2027-01-02'}, 'lines': lines,
    })
    assert exported.status_code == 200
    root = '/api/shipping/generated-docs'
    record, = client.get(root, params={**params, 'module': 'truck_export'}).json()['docs']
    endpoint = f"{root}/{record['id']}"
    detail = client.get(endpoint, params=params).json()
    assert [row['sharedCells'] for row in detail['lines']] == [shared, shared]
    downloaded = client.get(endpoint + '/download', params=params)
    for content in (exported.content, downloaded.content):
        sheet = load_workbook(BytesIO(content)).active
        assert all(area in sheet.merged_cells for area in ('O7:O8', 'W7:W8', 'X7:X8'))
    imported = client.post('/api/shipping/loading-sheets/import-workbook',
                           data={**params, 'kind': 'truck'}, files={'file': ('truck.xlsx', downloaded.content)})
    assert imported.status_code == 200
    first, last = imported.json()['draft']['lines']
    assert first['sharedCells'] == last['sharedCells'] and set(first['sharedCells']) == set(shared)
    assert (last['country'], last['so'], last['remark']) == ('德国', '0001', '拍照')


def test_truck_history_edits_preserve_legacy_layout_and_independent_notes(shipping_export_client, mail_truck):
    client, _ = shipping_export_client
    params = {'factory_id': 'huaxing'}
    endpoint = '/api/shipping/generated-docs/mail-truck'
    original = {'_truckLayout': 'goliath-d180-v1', 'remark': '原整车', 'exceptionNote': '旧异常',
                'preparedDate': '2026-12-21', 'vehicle': 'D100', 'shipper': '原发货商'}
    with contextmanager(client.app.dependency_overrides[get_db])() as db:
        db.get(ShippingGeneratedDoc, 'mail-truck').header_json = json.dumps(original)
        db.commit()
    lines = [{'so': 'A', 'remark': '旧异常\n原单  备注'}, {'so': 'B', 'remark': '换货检查'}]
    edited = client.patch(endpoint, json={**params, 'header': {**original, 'plate': 'TEST'}, 'lines': lines})
    assert edited.status_code == 200
    assert client.patch(endpoint + '/header', params=params, json={'remark': '换货'}).status_code == 200
    detail = client.get(endpoint, params=params).json()
    assert detail['header']['_truckLayout'] == 'goliath-d180-v1'
    assert detail['header']['exceptionNote'] == '换货'
    assert [line['remark'] for line in detail['lines']] == [line['remark'] for line in lines]
    ws = load_workbook(BytesIO(client.get(endpoint + '/download', params=params).content)).active
    assert ws['S3'].value == '原整车 / 换货' and ws['AA7'].value == lines[0]['remark']
    assert ws['A3'].value == '发货商: 原发货商'


def test_generated_mail_sheets_register_without_download_and_track_deletion(shipping_export_client):
    client, _ = shipping_export_client
    factory = {'factory_id': 'huaxing'}
    with contextmanager(client.app.dependency_overrides[get_db])() as db:
        db.add(ShippingTask(
            id='mail-2', factory_id='huaxing', source_group_key='', source='mail', so_number='TEST-2',
            customer='ABC', container_type='20GP', port='盐田', destination_country='英国', shipment_mode='container',
            status='review', planned_ship_date='2026-12-20', si_deadline='', cutoff_date='',
            items_json='[{"product_code":"ITEM","cartons":2,"quantity":12,"cbm":1.5}]',
            warnings_json='[]', created_at='', updated_at='',
        ))
        db.commit()
    register = '/api/shipping/shipments'
    assert client.get(register, params=factory).json()['shipments'] == []
    generated = '/api/shipping/generated-docs'
    body = {**factory, 'task_id': 'mail-2', 'modules': ['so', 'truck', 'supplement']}
    created = client.post(generated + '/generate', json=body).json()['docs']
    assert len(created) == 3
    assert next(r for r in created if r['module'] == 'supplement')['filename'] == 'ABC-UNITED KINGDOM-TEST-2.xlsx'
    assert client.post(generated + '/generate', json=body).json()['docs'] == []
    rows = client.get(register, params=factory).json()['shipments']
    assert sorted(r['module'] for r in rows) == ['so_dk', 'supplement', 'truck_bulk']
    assert all(r['soNo'] == 'TEST-2' and r['plCount'] == 1 for r in rows)
    # Prefer both formal copies, retaining the supplement and the original histories.
    sheets = '/api/shipping/loading-sheets'
    export = {**factory, 'taskId': 'mail-2', 'lines': [{'filingCode': 'ITEM', 'cartons': 2, 'quantity': 12}]}
    assert client.post(sheets + '/export', json={**export, 'header': {'soNo': 'TEST-2'}}).status_code == 200
    assert client.post(sheets + '/bulk-truck/export', json={
        **export, 'header': {'bookingNo': 'TEST-2', 'vehicle': 'W218', 'originPort': '盐田'},
    }).status_code == 200
    cabinet, = client.get(sheets, params=factory).json()['sheets']
    truck, = client.get(generated, params={**factory, 'module': 'truck_export'}).json()['docs']
    for root, record in ((sheets, cabinet), (generated, truck)):
        assert client.get(f"{root}/{record['id']}/download", params=factory).status_code == 200
    visible = client.get(register, params=factory).json()['shipments']
    assert sorted(r['module'] for r in visible) == ['loading', 'supplement', 'truck_export']
    assert {r['id'] for r in visible if r['module'] != 'supplement'} == {cabinet['id'], truck['id']}
    target = generated + '/' + next(r['id'] for r in rows if r['module'] == 'supplement')
    assert client.delete(target, params=factory).json()['deleted']
    assert client.get(register, params=factory).json()['shipments'] == [r for r in visible if r['module'] != 'supplement']


def test_legacy_empty_task_correction_reuses_its_own_source_and_business_time(shipping_export_client, monkeypatch):
    client, _ = shipping_export_client
    now = datetime.fromisoformat('2026-12-15T20:02:11.012345+08:00')
    monkeypatch.setattr(shipping_autogen, 'business_now', lambda: now)
    with contextmanager(client.app.dependency_overrides[get_db])() as db:
        db.add(ShippingGeneratedDoc(
            id='old-truck', factory_id='huaxing', task_id='', module='truck_export', filename='old.xls',
            header_json='{"bookingNo":"OLD"}', lines_json='[{"filingCode":"001"}]',
            created_at='2026-11-01T10:00:00', created_by='test-user',
        ))
        db.commit()
    factory = {'factory_id': 'huaxing'}
    detail = client.get('/api/shipping/generated-docs/old-truck', params=factory).json()
    body = {**factory, 'taskId': detail['task_id'], 'header': {'bookingNo': 'CORRECTED'}, 'lines': detail['lines']}
    endpoint = '/api/shipping/loading-sheets/bulk-truck/export'
    assert client.post(endpoint, json={**body, 'factory_id': 'huadeng'}).status_code != 200
    assert client.post(endpoint, json=body).status_code == 200
    row = client.get('/api/shipping/generated-docs/old-truck', params=factory).json()
    assert (row['id'], row['header']['bookingNo'], row['created_at']) == ('old-truck', 'CORRECTED', '2026-12-15T20:02:11.012345')
    registered, = client.get('/api/shipping/shipments', params=factory).json()['shipments']
    assert (registered['id'], registered['soNo']) == ('old-truck', 'CORRECTED')


def test_huaxing_independent_exports_survive_history_download_and_register_refresh(shipping_export_client):
    client, _ = shipping_export_client
    factory = {'factory_id': 'huaxing'}
    base = '/api/shipping'
    for number in ('SO-1', 'SO-2', ''):
        response = client.post(base + '/loading-sheets/bulk-truck/export', json={
            **factory, 'taskId': '', 'header': {'bookingNo': number, 'vehicle': 'W218', 'originPort': '盐田'},
            'lines': [{'filingCode': '42661', 'cartons': 4, 'cartonVolume': 35.34}],
        })
        assert response.status_code == 200
    truck_history = client.get(base + '/generated-docs', params={**factory, 'module': 'truck_export'}).json()['docs']
    assert len(truck_history) == 3
    assert len(client.get(base + '/shipments', params=factory).json()['shipments']) == 3
    response = client.post(base + '/loading-sheets/w217/export', json={
        **factory, 'header': {'soNo': 'SO-1'}, 'lines': [{'filingCode': '42661', 'cartons': 2, 'cartonVolume': 35.34}],
    })
    assert response.status_code == 200
    response = client.post(base + '/loading-sheets/supplement/export', json={
        **factory, 'header': {}, 'lines': [{'itemNo': '42661', 'ctns': 2, 'booking': 'SO-2', 'cbm': 2}],
    })
    assert response.status_code == 200
    register = base + '/shipments'
    rows = client.get(register, params=factory).json()['shipments']
    assert sorted((r['soNo'], r['module']) for r in rows) == [
        ('', 'truck_export'), ('SO-1', 'so_w217'), ('SO-1', 'truck_export'),
        ('SO-2', 'supplement'), ('SO-2', 'truck_export'),
    ]
    for row in rows:
        root = '/loading-sheets/w217/exports/' if row['module'] == 'so_w217' else '/generated-docs/'
        url = base + root + row['id']
        assert client.post(url + '/preview', params=factory).json()['sheets']
        for _ in range(2):
            assert client.get(url + '/download', params=factory).status_code == 200
        assert client.get(url + '/download', params={'factory_id': 'huadeng'}).status_code == 404
    assert client.get(register, params=factory).json()['shipments'] == rows


def test_supplement_booking_and_legacy_customer_are_scoped_to_original_task(shipping_export_client):
    client, _ = shipping_export_client
    params = {'factory_id': 'huaxing'}
    history = '/api/shipping/generated-docs'
    session = contextmanager(client.app.dependency_overrides[get_db])
    with session() as db:
        db.add(ShippingMailItem(
            id='mail', factory_id='huaxing', batch_id='', filename='booking.pdf', fingerprint='', subject='',
            sender='', received_at='', status='confirmed', fields_json=json.dumps({
                'booking_no': 'SZPM39654400', 'so_number': 'SO-1', 'brand': 'PLAYMATES', 'transport_company': 'HMM',
            }), items_json='[]', warnings_json='[]', trace_json='[]', task_ids_json='[]', created_at='', updated_at='',
        ))
        db.add(ShippingTask(
            id='task', factory_id='huaxing', mail_item_id='mail', source_group_key='', source='mail',
            so_number='SO-1', customer='彩星玩具', container_type='40HQ', port='盐田', destination_country='美国',
            shipment_mode='container', status='review', planned_ship_date='', si_deadline='', cutoff_date='',
            items_json='[{"product_code":"A01","cartons":2,"quantity":12}]', warnings_json='[]', created_at='', updated_at='',
        ))
        db.commit()
    generated, = client.post(history + '/generate', json={**params, 'task_id': 'task', 'modules': ['supplement']}).json()['docs']
    expected = 'PLAYMATES-USA-SZPM39654400.xlsx'
    assert generated['filename'] == expected
    endpoint = f"{history}/{generated['id']}"
    assert client.get(endpoint, params=params).json()['lines'][0]['booking'] == 'SO-1'
    shipment, = client.get('/api/shipping/shipments', params=params).json()['shipments']
    assert shipment['soNo'] == 'SO-1'

    # Old DK sheets saved only the market. Some old mail fields are not JSON objects.
    raw = '补料单_SZPM39654400.xlsx'
    header = '{"customerMarket":"USA","portOfDischarge":"美国"}'
    lines = '[{"booking":"SZPM39654400","itemNo":"A01"}]'
    with session() as db:
        db.get(ShippingMailItem, 'mail').fields_json = '[]'
        doc = db.get(ShippingGeneratedDoc, generated['id'])
        doc.filename, doc.header_json, doc.lines_json = raw, header, lines
        db.commit()
        for index in (None, shipping_loading.build_filing_code_index(db, 'huadeng')):
            assert shipping_autogen._resolved_doc_filename(
                'supplement', raw, json.loads(header), json.loads(lines),
                db=db, factory_id='huadeng', task_id='task', index=index,
            ) == 'A01.xlsx'
    doc, = client.get(history, params={**params, 'module': 'supplement'}).json()['docs']
    assert doc['filename'] == expected
    assert client.get(endpoint, params=params).json()['filename'] == expected
    assert client.post(endpoint + '/preview', params=params).json()['filename'] == expected
    assert expected in unquote(client.get(endpoint + '/download', params=params).headers['content-disposition'])
    with session() as db:
        doc = db.get(ShippingGeneratedDoc, generated['id'])
        assert (doc.filename, doc.header_json, doc.lines_json) == (raw, header, lines)


def test_supplement_automatic_name_across_history_download_preview_rename_and_reset(shipping_export_client):
    client, _ = shipping_export_client
    params = {'factory_id': 'huaxing'}
    export = '/api/shipping/loading-sheets/supplement/export'
    history = '/api/shipping/generated-docs'
    header = {'customerMarket': '美国', 'brandName': '彩星玩具', 'portOfDischarge': '美国', 'transportCompany': 'HMM'}
    draft = {**params, 'taskId': 'advice-1', 'header': header,
             'lines': [{'itemNo': '40624', 'booking': 'SZPM39654400'}, {'itemNo': '00420', 'booking': 'SZPM39654400'}]}

    def attachment(response):
        assert response.status_code == 200
        return unquote(response.headers['content-disposition'].split("''", 1)[1])

    expected = 'PLAYMATES-USA-SZPM39654400.xlsx'
    assert attachment(client.post(export, json=draft)) == expected
    doc, = client.get(history, params={**params, 'module': 'supplement'}).json()['docs']
    endpoint = f"{history}/{doc['id']}"
    assert doc['filename'] == expected and not doc['filename_override']
    assert client.get(endpoint, params=params).json()['filename'] == expected
    assert client.post(endpoint + '/preview', params=params).json()['filename'] == expected
    assert attachment(client.get(endpoint + '/download', params=params)) == expected
    assert client.patch(endpoint + '/header', params=params, json={'filenameOverride': '给客户'}).status_code == 200
    header['portOfDischarge'] = '德国'
    assert attachment(client.post(export, json=draft)) == '给客户.xlsx'
    header['filenameOverride'] = ''
    assert attachment(client.post(export, json=draft)) == 'PLAYMATES-GERMANY-SZPM39654400.xlsx'
    changed = client.patch(endpoint, json={**params, 'header': {**header, 'to': '客户'}, 'lines': [{'booking': ''}]})
    assert changed.json()['filename'] == '客户补料单.xlsx'


def test_supplement_rename_keeps_confirmation_and_survives_download_and_export(shipping_export_client):
    client, user = shipping_export_client
    params = {'factory_id': 'huaxing'}
    export = '/api/shipping/loading-sheets/supplement/export'
    history = '/api/shipping/generated-docs'
    shipments = '/api/shipping/shipments'
    draft = {**params, 'taskId': 'supp-source', 'header': {'receipt': '盐田', 'receiptManual': True},
             'lines': [{'itemNo': 'A01', 'booking': 'SO-1', 'ctns': 3}]}

    def attachment(response):
        assert response.status_code == 200
        return unquote(response.headers['content-disposition'].split("''", 1)[1])

    def saved():
        doc, = client.get(history, params={**params, 'module': 'supplement'}).json()['docs']
        return doc

    assert attachment(client.post(export, json=draft)) == 'A01.xlsx'
    original = saved()
    endpoint = f"{history}/{original['id']}"
    rename = endpoint + '/header'
    row, = client.get(shipments, params=params).json()['shipments']
    result = client.post(f"{shipments}/{row['id']}/confirm", json={
        **params, 'module': 'supplement', 'revision': row['revision'],
    })
    assert result.status_code == 200
    confirmed = client.get(shipments, params=params).json()
    assert confirmed['shipments'][0]['status'] == 'shipped'
    filename = '客户补料 12.17.xlsx'
    changed = client.patch(rename, params=params, json={'filenameOverride': ' 客户补料 12.17.XLSX .xlsx '})
    assert changed.json() == {'updated': True, 'filename': filename}
    assert saved() == {**original, 'filename': filename, 'filename_override': '客户补料 12.17'}
    assert client.get(shipments, params=params).json() == confirmed
    detail = client.get(endpoint, params=params).json()
    assert detail['header']['receipt'] == '盐田' and detail['lines'] == draft['lines']
    assert detail['filename'] == filename
    assert client.post(endpoint + '/preview', params=params).json()['filename'] == filename
    assert attachment(client.get(endpoint + '/download', params=params)) == filename
    for invalid in ('', '../覆盖', 'CON', '文件:名', '很长' * 50):
        assert client.patch(rename, params=params, json={'filenameOverride': invalid}).status_code == 422
    assert saved()['filename'] == filename
    assert client.patch(rename, params={'factory_id': 'huadeng'}, json={'filenameOverride': '异厂'}).status_code == 404

    # Re-importing the same sheet and rebuilding from the original source both keep its name.
    assert attachment(client.post(export, json={**draft, 'header': detail['header']})) == filename
    assert attachment(client.post(export, json=draft)) == filename
    assert saved()['id'] == original['id']
    assert saved()['filename'] == filename
    assert client.get(shipments, params=params).json()['shipments'][0]['status'] != 'shipped'
    reset = {**draft, 'header': {**draft['header'], 'filenameOverride': ''}}
    assert attachment(client.post(export, json=reset)) == saved()['filename'] == 'A01.xlsx'
    client.app.dependency_overrides[get_current_user] = lambda: user('huadeng')
    assert client.patch(rename, params=params, json={'filenameOverride': '拒绝'}).status_code == 403


def test_supplement_new_filename_is_validated_before_replacing_history(shipping_export_client):
    client, _ = shipping_export_client
    url = '/api/shipping/loading-sheets/supplement/export'
    params = {'factory_id': 'huaxing'}
    draft = {**params, 'taskId': 'abc', 'lines': [{'itemNo': 'A-1'}]}
    response = client.post(url, json={**draft, 'header': {'filenameOverride': '自填文件名.xls'}})
    assert unquote(response.headers['content-disposition'].split("''", 1)[1]) == '自填文件名.xlsx'
    invalid = client.post(url, json={**draft, 'header': {'filenameOverride': 'bad/name'}})
    assert invalid.status_code == 422
    doc, = client.get('/api/shipping/generated-docs', params={**params, 'module': 'supplement'}).json()['docs']
    assert doc['filename'] == '自填文件名.xlsx'


def test_supplement_item_codes_cannot_set_a_permanent_name(shipping_export_client):
    client, _ = shipping_export_client
    url = '/api/shipping/loading-sheets/supplement/export'
    params = {'factory_id': 'huaxing'}
    for code in ('manual:A1', ':manual:A1', 'B2'):
        result = client.post(url, json={**params, 'taskId': 'same', 'header': {}, 'lines': [{'itemNo': code}]})
        name = code.replace(':', '_') + '.xlsx'
        assert unquote(result.headers['content-disposition'].split("''", 1)[1]) == name
        doc, = client.get('/api/shipping/generated-docs', params={**params, 'module': 'supplement'}).json()['docs']
        assert doc['filename'] == name and not doc['filename_override']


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
    assert unquote(exported.headers['content-disposition'].split("''", 1)[1]) == '客户发货单.xlsx'
    record, = client.get(root, params={**params, 'module': 'truck_export'}).json()['docs']
    assert record['filename'] == '客户发货单.xlsx'
    endpoint = f"{root}/{record['id']}"

    renamed = client.patch(endpoint + '/header', params=params, json={'filenameOverride': '客户专用车表', 'cargoType': '柜货'})
    assert renamed.status_code == 200
    assert renamed.json()['filename'] == '客户专用车表.xlsx'
    detail = client.get(endpoint, params=params).json()
    assert detail['header']['cargoType'] == '柜货'
    assert detail['header']['tableName'] == '发货表头'
    assert detail['lines'][0]['filingCode'] == '42661'
    assert client.post(endpoint + '/preview', params=params).json()['filename'] == '客户专用车表.xlsx'
    downloaded = client.get(endpoint + '/download', params=params)
    assert unquote(downloaded.headers['content-disposition'].split("''", 1)[1]) == '客户专用车表.xlsx'

    assert client.patch(endpoint + '/header', params=params, json={'filenameOverride': '../覆盖文件'}).status_code == 422
    assert client.patch(endpoint + '/header', params=params, json={'cargoType': '其他'}).status_code == 422
    assert client.get(endpoint, params=params).json()['filename'] == '客户专用车表.xlsx'
    reset = client.patch(endpoint + '/header', params=params, json={'filenameOverride': ''})
    assert reset.json()['filename'] == '2026年盐田柜货W218车.xlsx'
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


def test_cabinet_keeps_manual_customer_flags_in_history_and_prints_each_customer(shipping_export_client):
    client, _ = shipping_export_client
    root = '/api/shipping/loading-sheets'
    params = {'factory_id': 'huaxing'}
    customers = [('彩星', False), ('迪士尼', True), ('彩星', True), ('', True)]
    exported = client.post(root + '/export', json={
        **params, 'header': {'tradingCompany': '彩星'},
        'lines': [
            {'filingCode': str(i), 'tradingCompany': name, 'tradingCompanyEdited': edited, 'customer': 'WMU'}
            for i, (name, edited) in enumerate(customers, 1)
        ],
    })
    assert exported.status_code == 200
    ws = load_workbook(BytesIO(exported.content)).active
    assert [ws[f'B{row}'].value for row in range(7, 11)] == ['彩星', '迪士尼', '彩星', None]
    record, = client.get(root, params=params).json()['sheets']
    lines = client.get(f"{root}/{record['id']}", params=params).json()['lines']
    assert [(line['tradingCompany'], line['tradingCompanyEdited']) for line in lines] == customers


@pytest.mark.parametrize('pickup', [False, True])
def test_cabinet_custom_product_name_in_history_preview_and_excel(shipping_export_client, pickup):
    client, _ = shipping_export_client
    root = '/api/shipping/loading-sheets'
    params = {'factory_id': 'huaxing'}
    names = {'zh': '万圣节装饰品 (HS 9505.90)', 'en': 'Halloween decoration',
             'custom': '万圣节装饰品 / Halloween', 'display': 'custom'}
    exported = client.post(root + '/export', json={
        **params, 'cabinetNumberOverride': 'D155',
        'header': {'customerPickup': pickup, 'tradingCompany': 'Casdon', 'originPort': '盐田'},
        'lines': [{'filingCode': 'A', 'description': names['custom'], 'productNames': names},
                  {'filingCode': 'B', 'description': '积木'}],
    })
    assert exported.status_code == 200
    record, = client.get(root, params=params).json()['sheets']
    endpoint = f"{root}/{record['id']}"
    saved = client.get(endpoint, params=params).json()['lines']
    assert saved[0]['productNames'] == names
    expected = [names['custom'], '积木']
    assert [line['description'] for line in saved] == expected
    sheet, = client.post(endpoint + '/preview', params=params).json()['sheets']
    assert [sheet['cells'][row][6]['v'] for row in (6, 7)] == expected
    for raw in (exported.content, client.get(endpoint + '/download', params=params).content):
        ws = load_workbook(BytesIO(raw)).active
        assert [ws['G7'].value, ws['G8'].value] == expected


def test_cabinet_shared_cells_export_download_preview_and_import(shipping_export_client):
    client, _ = shipping_export_client
    root = '/api/shipping/loading-sheets'
    params = {'factory_id': 'huaxing'}
    body = {
        'header': {'shipper': '示例发货商', 'remark': '旧版汇总', 'factory_id': 'huadeng'},
        'lines': [
            {'contract': '001', 'country': '丹麦', 'filingCode': code, 'tradingCompany': '仙霸',
             'cabinetRemark': '送华兴', 'quantity': 10, 'blankAfter': code == '01',
             'sharedCells': {'contract': 'a', 'country': 'b', 'remark': 'c'}}
            for code in ('01', '02')
        ],
    }
    exported = client.post(root + '/export', json={**body, **params})
    assert exported.status_code == 200
    record, = client.get(root, params=params).json()['sheets']
    endpoint = f"{root}/{record['id']}"
    downloaded = client.get(endpoint + '/download', params=params)
    for response in (exported, downloaded):
        ws = load_workbook(BytesIO(response.content)).active
        assert ws['A1'].value == '华兴（河源）玩具制品有限公司'
        assert ws['A3'].value == '发货商: 示例发货商'
        assert [ws[cell].value for cell in ('W5', 'X5', 'X7')] == ['品牌', '备注', '送华兴']
        assert all(area in ws.merged_cells for area in ('C7:C9', 'P7:P9', 'X7:X9'))
    sheet, = client.post(endpoint + '/preview', params=params).json()['sheets']
    assert sheet['totalColumns'] == 24
    assert [sheet['cells'][6][index]['rs'] for index in (2, 15, 23)] == [3, 3, 3]
    truck = sheet['cells'][2][6]
    assert (truck['fontFamily'], truck['fontSize'], truck['bold'], truck['align']) == ('微软雅黑', 14, True, 'center')
    assert truck['color'].lower() == '#ff0000' and 'bg' not in truck
    assert sheet['cells'][6][2]['fontSize'] == 11
    assert sheet['cells'][6][23]['color'].lower() == '#ff0000'
    imported = client.post(root + '/import-workbook', data={**params, 'kind': 'dk'},
                           files={'file': ('test.xlsx', downloaded.content)})
    assert imported.status_code == 200
    first, second = imported.json()['draft']['lines']
    assert first['blankAfter'] and first['sharedCells'] == second['sharedCells']
    assert [second[k] for k in ('contract', 'country', 'cabinetRemark')] == ['001', '丹麦', '送华兴']
    assert client.get(endpoint + '/download', params={'factory_id': 'huadeng'}).status_code == 404
    other = client.post(root + '/export', json={**body, 'factory_id': 'huadeng'})
    assert load_workbook(BytesIO(other.content)).active['A1'].value == '示例发货商'


@pytest.mark.parametrize('pickup', [False, True])
@pytest.mark.parametrize('house', ['Casdon', '仙霸'])
def test_all_red_text_is_bold_in_cabinet_and_truck_exports_and_previews(pickup, house):
    header = dict(customerPickup=pickup, boxRange='18517-192557', number='D155', vehicle='D180')
    cabinet = shipping_casdon.render(header, [dict(tradingCompany=house, quantity=6, cabinetRemark='先装')])
    truck = shipping_goliath.render(shipping_goliath.stamp(header), [
        dict(tradingHouse=house, quantity=6, boards='2', remark=f'第{i}批') for i in range(1, 12)
    ], 'huaxing')
    for data, expected in [(cabinet, ('A4', 'C4')), (truck, ('L7', 'L17') if house == '仙霸' else ('K7', 'K17'))]:
        ws = load_workbook(BytesIO(data)).active
        red = {c.coordinate: c for row in ws for c in row if c.font.color and c.font.color.rgb == 'FFFF0000'}
        assert set(expected) <= red.keys()
        assert not [key for key, cell in red.items() if not cell.font.bold]
        preview, = file_open.workbook_preview('出货表.xlsx', data)
        for key in expected:
            cell = red[key]
            shown = preview['cells'][cell.row-1][cell.column-1]
            assert shown['color'] == '#ff0000' and shown['bold'] and shown['fontSize'] == 11


def test_dk_pickup_export_preview_import_and_switch_back(shipping_export_client):
    client, _ = shipping_export_client
    root = '/api/shipping/loading-sheets'
    params = {'factory_id': 'huaxing'}
    header = dict(shipper='示例发货商', tradingCompany='Casdon', originPort='盐田', customerPickup=True, containerType='40HQ')
    lines = [dict(contract='001', quantity=10, filingCode=str(i), cabinetRemark=note) for i, note in enumerate(['先装', '后装'], 1)]
    body = {**params, 'cabinetNumberOverride': 'D155', 'header': header, 'lines': lines}
    exported = client.post(root + '/export', json=body)
    assert exported.status_code == 200
    record, = client.get(root, params=params).json()['sheets']
    endpoint = f"{root}/{record['id']}"
    assert record['filename'] == 'Casdon 盐D155柜 客上车 出货表.xlsx'
    assert client.get(endpoint, params=params).json()['header']['customerPickup'] is True
    assert client.get(endpoint + '/download', params={'factory_id': 'huadeng'}).status_code == 404
    browser = client.get(endpoint + '/download', params={**params, 'browser_download': True})
    for response in (exported, client.get(endpoint + '/download', params=params), browser):
        assert unquote(response.headers['content-disposition'].split("''", 1)[1]) == record['filename']
        ws = load_workbook(BytesIO(response.content)).active
        assert ws['A1'].value == '华兴（河源）玩具制品有限公司'
        assert ws['I3'].value == '车头注明： 盐D155柜' and ws['S3'].value is None
        assert ws['C14'].value == '盐田' and ws['E24'].value == 'Yantian'
        assert [ws[key].value for key in ('V5', 'W5', 'W7', 'W8')] == ['品牌', '备注', '先装', '后装']
    preview = client.post(endpoint + '/preview', params=params).json()
    assert preview['filename'] == record['filename']
    sheet, = preview['sheets']
    assert sheet['totalColumns'] == 23 and sheet['cells'][2][5]['color'].lower() == '#ff0000'
    assert sheet['cells'][23][4]['v'] == 'Yantian'
    assert [sheet['cells'][r][c]['v'] for r, c in [(4, 21), (4, 22), (6, 22), (7, 22)]] == ['品牌', '备注', '先装', '后装']
    imported = client.post(root + '/import-workbook', data={**params, 'kind': 'dk'},
                           files={'file': ('test.xlsx', exported.content)}).json()['draft']
    assert imported['header']['customerPickup'] is True
    normal = client.post(root + '/export', json={**body, 'sheetId': record['id'],
                         'header': {**imported['header'], 'customerPickup': False}, 'lines': imported['lines']})
    assert unquote(normal.headers['content-disposition'].split("''", 1)[1]) == 'Casdon 盐D155柜 出货表.xlsx'
    assert client.get(endpoint, params=params).json()['filename'] == 'Casdon 盐D155柜 出货表.xlsx'
    ws = load_workbook(BytesIO(normal.content)).active
    assert [ws[key].value for key in ['G3', 'W5', 'W7', 'W8']] == ['车头注明：D155柜', '备注', '先装', '后装']
    other = client.post(root + '/export', json={**body, 'factory_id': 'huadeng'})
    assert load_workbook(BytesIO(other.content)).active['A1'].value == '华登（河源）玩具制品有限公司'


def test_dk_cabinet_filename_matches_export_history_and_preview(shipping_export_client, monkeypatch):
    client, user = shipping_export_client
    now = datetime.fromisoformat('2026-12-08T16:00:00+08:00')
    monkeypatch.setattr(shipping_loading, 'business_now', lambda: now)
    with contextmanager(client.app.dependency_overrides[get_db])() as db:
        db.add(ShippingDkDailyNumber(factory_id='huaxing', business_day='2026-12-08', last_number=10))
        db.commit()
    params = {'factory_id': 'huaxing'}
    root = '/api/shipping/loading-sheets'
    header = {'tradingCompany': 'DK', 'originPort': '盐田', 'terminal': '盐田国际码头', 'number': 'W99'}
    lines = [{'tradingCompany': 'ZURU', 'filingCode': '42661'}]
    exported = client.post(root + '/export', json={**params, 'header': header, 'lines': lines})
    assert exported.status_code == 200
    assert exported.headers['x-cabinet-number'] == 'W11'
    filename = 'DK 盐W11柜 出货表.xlsx'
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
    assert unquote(updated.headers['content-disposition'].split("''", 1)[1]) == '彩星 蛇W11柜 出货表.xlsx'
    for response in (updated, client.get(endpoint + '/download', params=params)):
        ws = load_workbook(BytesIO(response.content)).active
        assert ws['C14'].value == '蛇口' and ws.max_row == 20
    sheet, = client.post(endpoint + '/preview', params=params).json()['sheets']
    assert sheet['cells'][13][2]['v'] == '蛇口' and len(sheet['cells']) == 20
    saved = client.get(endpoint, params=params).json()['header']
    assert saved['terminal'] == '盐田国际码头' and saved['originPort'] == '蛇口'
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
    assert client.get(endpoint, params=params).json()['filename'] == '彩星 蛇W11柜 出货表.xlsx'

    filename = '客户柜单.xlsx'
    renamed = client.patch(rename_url, params=params, json={'filename': ' 客户柜单.xlsx '})
    assert renamed.json() == {'filename': filename}
    assert client.get(root, params=params).json()['sheets'][0]['filename'] == filename
    assert client.get(endpoint, params=params).json()['filename'] == filename
    assert client.post(endpoint + '/preview', params=params).json()['filename'] == filename
    original = client.get(endpoint + '/download', params=params)
    assert unquote(original.headers['content-disposition'].split("''", 1)[1]) == filename
    # XLSX ZIP timestamps can differ when the same sheet is rendered twice.
    assert list(load_workbook(BytesIO(original.content)).active.values) == list(
        load_workbook(BytesIO(updated.content)).active.values
    )
    reexported = client.post(root + '/export', json={
        **params, 'sheetId': record['id'], 'header': {**header, 'filenameOverride': '过期文件名'}, 'lines': lines,
    })
    assert reexported.headers['x-cabinet-number'] == 'W11'
    assert unquote(reexported.headers['content-disposition'].split("''", 1)[1]) == filename
    assert client.patch(endpoint + '/header', params=params, json={'plate': 'TEST'}).json()['filename'] == filename


def test_legacy_dk_filename_uses_saved_number_and_line_company():
    header = {'originPort': '盐田', 'number': 'W99'}
    lines = [{'tradingCompany': 'DK', 'filingCode': '42661'}]
    assert shipping_loading._sheet_filename(header, lines, cabinet_number='11') == 'DK 盐W11柜 出货表.xls'
    assert shipping_loading._sheet_filename({'number': 'W11'}, lines) == '42661.xls'


@pytest.mark.parametrize('company, port, number, filename', [
    ('Casdon', '盐田', 'D155', 'Casdon 盐D155柜 出货表.xlsx'),
    (' 仙霸 ', ' 蛇口 ', 'D555560', '仙霸 蛇D555560柜 出货表.xlsx'),
    ('A/S Toys', '南沙', 'd12柜', 'A_S Toys 南沙D12柜 出货表.xlsx'),
    ('Casdon', '', 'D6', 'Casdon D6柜 出货表.xlsx'),
])
def test_casdon_filename_uses_house_short_port_and_saved_cabinet_number(company, port, number, filename):
    header = {'tradingCompany': company, 'originPort': port, 'number': 'W99', 'tableName': '旧表格名称',
              'containerNo': '集装箱号', 'terminal': '旧码头'}
    shipping_casdon.stamp_creation(header, '2026-12-22')
    assert shipping_loading._sheet_filename(header, [], cabinet_number=number) == filename


def test_pickup_names_use_location_initial_and_respect_manual_names():
    cabinet = dict(originPort=' 南沙港 ', customerPickup=True)
    shipping_casdon.stamp_creation(cabinet, '2026-12-22')
    lines = [{'tradingCompany': 'A/S Toys'}]
    assert shipping_loading._sheet_filename(cabinet, lines, cabinet_number='D6') == 'A_S Toys 南D6柜 客上车 出货表.xlsx'
    cabinet['filenameOverride'] = '客户专用'
    assert shipping_loading._sheet_filename(cabinet, lines, cabinet_number='D6') == '客户专用.xlsx'

    truck = shipping_goliath.stamp(dict(originPort='盐田', warehouseAddress='东莞一号仓', vehicle='D007车', customerPickup=True))
    rows = [{}, {'tradingHouse': 'Goliath'}]
    def name():
        return shipping_autogen._resolved_doc_filename('truck_export', 'source.xlsx', truck, rows)
    assert name() == 'Goliath 东D007车 客上车 出货表.xlsx'
    truck['customerPickup'] = False
    assert name() == 'Goliath 东D007车 出货表.xlsx'
    truck.update(customerPickup=True, warehouseAddress='')
    assert name() == 'Goliath D007车 客上车 出货表.xlsx'
    truck['vehicle'] = ''
    assert name() == 'Goliath 客上车 出货表.xlsx'


def test_cabinet_creation_date_ignores_old_mail_and_draft_and_survives_download(shipping_export_client, monkeypatch):
    client, user = shipping_export_client
    now = datetime.fromisoformat('2026-12-31T23:59:57+08:00')
    monkeypatch.setattr(shipping_loading, 'business_now', lambda: now)
    monkeypatch.setattr(shipping_autogen, 'business_now', lambda: now)
    params = {'factory_id': 'huaxing'}
    root = '/api/shipping/loading-sheets'
    session = contextmanager(client.app.dependency_overrides[get_db])
    with session() as db:
        db.add(ShippingMailItem(
            id='old-mail', factory_id='huaxing', batch_id='', filename='booking.pdf', fingerprint='', subject='',
            sender='', received_at='2026-12-01T12:34:56', status='confirmed', fields_json='{}',
            items_json='[]', warnings_json='[]', trace_json='[]', task_ids_json='[]', created_at='', updated_at='',
        ))
        db.add(ShippingTask(
            id='task-mail', factory_id='huaxing', mail_item_id='old-mail', source_group_key='', source='mail',
            so_number='SO-1', customer='仙霸', container_type='40HQ', port='盐田', destination_country='美国',
            shipment_mode='container', status='review', planned_ship_date='2027-01-12', si_deadline='', cutoff_date='',
            items_json='[{"product_code":"A01","cartons":2,"quantity":12}]', warnings_json='[]', created_at='', updated_at='',
        ))
        db.commit()
        auto, = shipping_autogen.generate_for_task(db, user('huaxing'), 'huaxing', 'task-mail', {'so_dk'})
    draft = client.post(root + '/draft', json={**params, 'task_id': 'task-mail'}).json()
    assert draft['header']['sheetDate'] == '2026-12-31'
    draft['header'].update(sheetDate='2026-10-01', sheetTime='01:02')
    now = datetime.fromisoformat('2027-01-01T00:00:42+08:00')
    payload = {**params, **draft, 'cabinetNumberOverride': 'D115'}

    def check(response, expected):
        assert response.status_code == 200
        ws = load_workbook(BytesIO(response.content)).active
        assert ws['A1'].value == '华兴（河源）玩具制品有限公司' and ws['X5'].value == '备注'
        assert ws['U20'].value == datetime.fromisoformat(expected)
        assert ws['U20'].number_format == 'yyyy/m/d'
        assert ws['T4'].value == datetime(2027, 1, 12)

    check(client.post(root + '/export', json=payload), '2027-01-01')
    saved, = client.get(root, params=params).json()['sheets']
    assert saved['createdAt'].startswith('2027-01-01T00:00:42')
    now = datetime.fromisoformat('2027-01-02T11:35:21+08:00')
    check(client.get(f"/api/shipping/generated-docs/{auto['id']}/download", params=params), '2026-12-31')
    check(client.get(f"{root}/{saved['id']}/download", params=params), '2027-01-01')
    check(client.post(root + '/export', json={**payload, 'sheetId': saved['id']}), '2027-01-02')


def test_truck_preparation_day_follows_generation_and_is_frozen_on_download(shipping_export_client, monkeypatch):
    client, user = shipping_export_client
    now = datetime.fromisoformat('2026-12-31T23:59:57+08:00')
    monkeypatch.setattr(shipping_autogen, 'business_now', lambda: now)
    params = {'factory_id': 'huaxing'}
    session = contextmanager(client.app.dependency_overrides[get_db])
    with session() as db:
        db.add(ShippingTask(
            id='dated-truck', factory_id='huaxing', mail_item_id='', source_group_key='', source='mail',
            so_number='TEST-1', customer='仙霸', container_type='', port='盐田', destination_country='美国',
            shipment_mode='truck', status='review', planned_ship_date='2027-01-12', si_deadline='', cutoff_date='',
            items_json='[{"product_code":"A01","cartons":2,"quantity":12,"inner_pack":3}]', warnings_json='[]', created_at='', updated_at='',
        ))
        db.commit()
        auto, = shipping_autogen.generate_for_task(db, user('huaxing'), 'huaxing', 'dated-truck', {'truck_bulk'})

    def check(response, expected, *, simba=False):
        assert response.status_code == 200
        ws = load_workbook(BytesIO(response.content)).active
        if simba:
            assert ws['I5'].value == '内装箱' and ws['I7'].value == 3
        assert ws['T4' if simba else 'S4'].value == datetime(2027, 1, 12)
        prepared = ws['U22' if simba else 'T22']
        assert prepared.value == datetime.fromisoformat(expected)
        assert prepared.number_format == 'yyyy"年"m"月"d"日";@'

    root = '/api/shipping/generated-docs'
    endpoint = '/api/shipping/loading-sheets/bulk-truck/export'
    payload = {**params, 'taskId': 'dated-truck', 'lines': [{'filingCode': 'A01'}],
               'header': {'sheetDate': '2027-01-12', 'preparedDate': '2026-08-01T17:32:08'}}
    now = datetime.fromisoformat('2027-01-01T00:00:42.123456+08:00')
    check(client.post(endpoint, json=payload), '2027-01-01')
    saved, = client.get(root, params={**params, 'module': 'truck_export'}).json()['docs']
    detail = f"{root}/{saved['id']}"
    row = client.get(detail, params=params).json()
    assert row['created_at'] == '2027-01-01T00:00:42.123456'
    assert row['header']['preparedDate'] == '2027-01-01'
    now = datetime.fromisoformat('2027-01-02T13:07:33+08:00')
    check(client.get(f"{root}/{auto['id']}/download", params=params), '2026-12-31', simba=True)
    check(client.get(detail + '/download', params=params), '2027-01-01')
    sheet, = client.post(detail + '/preview', params=params).json()['sheets']
    assert sheet['cells'][21][19]['v'] == '2027-01-01'
    check(client.post(endpoint, json=payload), '2027-01-02')
    with session() as db:
        shipping_autogen.generate_for_task(db, user('huaxing'), 'huaxing', 'dated-truck', {'truck_bulk'}, replace=True)
    check(client.get(f"{root}/{auto['id']}/download", params=params), '2027-01-02', simba=True)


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
        sheet = load_workbook(BytesIO(response.content)).active
        assert sheet['G3'].value == '车头注明：' + number
        assert sheet['T20'].value == datetime.combine(now.date(), datetime.min.time())
        assert sheet['T20'].number_format == 'yyyy/m/d'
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


def test_manual_dk_number_persists_and_keeps_the_factory_counter(shipping_export_client, monkeypatch, tmp_path):
    client, _ = shipping_export_client
    monkeypatch.setenv('SHIPPING_DESKTOP_DIR', str(tmp_path / 'Desktop'))
    root = '/api/shipping/loading-sheets'
    params = {'factory_id': 'huaxing'}
    body = {**params, 'header': {}, 'cabinetNumberOverride': ' w18 '}
    response = client.post(root + '/export', json=body)
    assert response.status_code == 200
    assert response.headers['x-cabinet-number'] == 'W18'
    assert load_workbook(BytesIO(response.content)).active['G3'].value == '车头注明：W18'
    assert client.post(root + '/export', json=body).status_code == 409
    assert client.post(root + '/export', json={**body, 'cabinetNumberOverride': 'W0'}).status_code == 422
    assert client.get(root + '/next-number', params=params).json() == {'number': 'W19'}
    sheet_id = client.get(root, params=params).json()['sheets'][0]['id']
    edited = client.post(root + '/export', json={**body, 'sheetId': sheet_id, 'cabinetNumberOverride': '7'})
    assert edited.status_code == 200
    assert edited.headers['x-cabinet-number'] == 'W7'
    assert client.get(root, params=params).json()['sheets'][0]['number'] == 'W7'
    assert client.get(root + '/next-number', params=params).json() == {'number': 'W19'}


def test_manual_d_cabinet_number_export_history_and_daily_scope(shipping_export_client):
    client, _ = shipping_export_client
    root = '/api/shipping/loading-sheets'
    params = {'factory_id': 'huaxing'}
    body = {
        **params, 'cabinetNumberOverride': 'D115',
        'header': {'number': 'W2', 'truckHead': 'W2', 'tradingCompany': '彩星', 'originPort': '盐田'},
        'lines': [{'contract': '0007', 'filingCode': '001', 'quantity': 12, 'cartonMark': 'PO01'}],
    }
    response = client.post(root + '/export', json=body)
    assert response.status_code == 200
    assert response.headers['x-cabinet-number'] == 'D115'
    assert unquote(response.headers['content-disposition']).endswith('彩星 盐D115柜 出货表.xlsx')
    sheet = load_workbook(BytesIO(response.content)).active
    assert sheet['G3'].value == '车头注明：D115柜'
    assert (sheet['D7'].value, sheet['E7'].value) == ('PO01', '001')
    record, = client.get(root, params=params).json()['sheets']
    assert record['number'] == 'D115' and record['filename'] == '彩星 盐D115柜 出货表.xlsx'
    endpoint = f"{root}/{record['id']}"
    assert client.post(endpoint + '/preview', params=params).json()['filename'] == record['filename']
    browser = client.get(endpoint + '/download', params={**params, 'browser_download': True})
    assert unquote(browser.headers['content-disposition'].split("''", 1)[1]) == '华兴-' + record['filename']
    assert client.post(root + '/export', json={**body, 'cabinetNumberOverride': 'd115'}).status_code == 409
    assert client.post(root + '/export', json={**body, 'factory_id': 'huadeng'}).status_code == 200
    assert client.get(root + '/next-number', params=params).json() == {'number': 'W1'}
    assert client.post(root + '/export', json={**body, 'cabinetNumberOverride': 'W115'}).status_code == 200
    assert client.post(root + '/export', json={**body, 'sheetId': record['id']}).status_code == 200
    for invalid in ('D', 'D0', 'D-1', 'D3.5', 'D1234567890'):
        assert client.post(root + '/export', json={**body, 'cabinetNumberOverride': invalid}).status_code == 422
    edited = client.post(root + '/export', json={
        **body, 'sheetId': record['id'], 'cabinetNumberOverride': 'D116', 'header': {},
    })
    assert unquote(edited.headers['content-disposition']).endswith('D116柜 出货表.xlsx')
    assert load_workbook(BytesIO(edited.content)).active['G3'].value == '车头注明：D116柜'


def test_d_number_recheck_on_a_later_day_without_override(shipping_export_client, monkeypatch):
    client, _ = shipping_export_client
    now = datetime.fromisoformat('2026-12-31T23:59:59+08:00')
    monkeypatch.setattr(shipping_loading, 'business_now', lambda: now)
    root = '/api/shipping/loading-sheets'
    params = {'factory_id': 'huaxing'}
    body = {**params, 'header': {'truckHead': 'W1'}, 'cabinetNumberOverride': 'D115'}
    assert client.post(root + '/export', json=body).status_code == 200
    original, = client.get(root, params=params).json()['sheets']
    edit = {**params, 'header': {'truckHead': 'W1'}, 'sheetId': original['id']}
    saved = client.post(root + '/export', json=edit)
    assert load_workbook(BytesIO(saved.content)).active['G3'].value == '车头注明：D115柜'
    now = datetime.fromisoformat('2027-01-01T00:00:00+08:00')
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = pool.map(lambda _: client.post(root + '/export', json=body).status_code, range(2))
        assert sorted(results) == [200, 409]
    assert client.post(root + '/export', json=edit).status_code == 409
    assert {row['sheetDate'] for row in client.get(root, params=params).json()['sheets']} == {'2026-12-31', '2027-01-01'}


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
    assert load_workbook(BytesIO(opened.call_args.args[1])).active['G3'].value == '车头注明：W1'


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
        assert filename.endswith('.xlsx')
        assert load_workbook(BytesIO(pending)).active['G3'].value == '车头注明：待制单'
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
    opened_sheet = load_workbook(BytesIO(opened.call_args.args[1])).active
    assert opened_sheet['F4'].value == '车牌:TEST-999'
    assert list(opened_sheet.values) == list(load_workbook(BytesIO(downloaded.content)).active.values)

    assert client.delete(endpoint, params=params).status_code == 200
    assert prior.read_bytes() == b'original copy'
    assert list(prior.parent.rglob('*.xls*')) == [prior]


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
