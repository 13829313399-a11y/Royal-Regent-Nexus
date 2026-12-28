import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier, Event

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.api.shipping_mail import router
from app.db import get_db
from app.models.shipping_mail import (
    ShippingGeneratedDoc, ShippingLoadingSheet, ShippingMailItem, ShippingShipmentConfirmation,
    ShippingShipmentExclusion, ShippingTask,
)
from app.services.auth import AuthContext, AuthGrantContext, AuthOverrideContext, get_current_user
from app.services.shipping_shipments import confirm_shipment, sheet_revision


def _user(factory, *, write=False):
    permissions = frozenset({'shipping:read', 'shipping:write'} if write else {'shipping:read'})
    return AuthContext(
        id='reader', username='reader', display_name='船务', roles=('船务',), role_codes=('shipping',),
        permissions=permissions, factory_scopes=(factory,), department_scopes=('*',),
        grants=(AuthGrantContext('shipping', '船务', factory, '*', permissions),),
    )


@pytest.fixture
def client(tmp_path):
    engine = create_engine('sqlite:///' + (tmp_path / 'shipments.db').as_posix())
    for model in (ShippingLoadingSheet, ShippingTask, ShippingGeneratedDoc, ShippingMailItem, ShippingShipmentConfirmation,
                  ShippingShipmentExclusion):
        model.__table__.create(engine)

    def session():
        with Session(engine) as db:
            yield db

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = session
    app.dependency_overrides[get_current_user] = lambda: _user('huaxing')
    try:
        with TestClient(app) as test_client:
            yield test_client, engine
    finally:
        engine.dispose()


def _task(key, factory='huaxing'):
    return ShippingTask(
        id=key, factory_id=factory, source_group_key='', source='mail', so_number='SO-1', customer='客',
        container_type='20GP', port='盐田', destination_country='美国', shipment_mode='container',
        status='review', planned_ship_date='2026-12-21', si_deadline='2026-12-19T10:00',
        cutoff_date='2026-12-20T15:00', items_json='[]', warnings_json='[]', created_at='', updated_at='',
    )


def _dk(key, task_id='', factory='huaxing'):
    return ShippingGeneratedDoc(
        id=key, task_id=task_id or key, factory_id=factory, module='so_dk', filename='internal.xls',
        header_json=json.dumps({'containerNo': 'secret', 'soNo': 'SO-1', 'sheetDate': '2026-11-08',
                                'containerType': '40HQ', 'destination': 'TAMPA', 'photoNote': '拍照'}),
        lines_json=json.dumps([
            {'contract': '001', 'filingCode': '0002', 'description': '产品', 'quantity': 2,
             'cartons': 1, 'cbm': 1, 'cbmOverride': 0},
            {'category': '塑胶'}, {},
            {'contract': '002', 'cartons': 4, 'cartonDimensions': {'cbmPerCarton': 0.125}},
        ]),
        created_at='2026-11-09T09:00:00', created_by='test',
    )


def _exported_sheet(key, task_id=''):
    doc = _dk(key, task_id)
    return ShippingLoadingSheet(
        id=key, task_id=task_id, factory_id='huaxing', number='internal', sheet_date='2026-11-09',
        header_json=doc.header_json, lines_json=doc.lines_json, totals_json='{"cbm": 0.5}',
        created_at=doc.created_at, created_by='test',
    )


URL = '/api/shipping/shipments'
PARAMS = {'factory_id': 'huaxing'}
DK = {**PARAMS, 'module': 'so_dk'}


def test_shipments_keep_each_saved_sheet_and_use_only_its_own_factory_task(client):
    api, engine = client
    with Session(engine) as db:
        db.add_all([_task('mail'), _task('mail-2'), _task('unexported'), _task('foreign', 'huadeng'),
                    _dk('A', 'mail'), _dk('B', 'mail-2'), _dk('C', 'foreign'),
                    _dk('D', 'other', 'huadeng'), _exported_sheet('A', 'mail')])
        db.commit()
    result = api.get(URL, params=PARAMS)
    assert result.status_code == 200
    assert 'internal' not in result.text and 'secret' not in result.text
    rows = result.json()['shipments']
    assert [row['id'] for row in rows] == ['C', 'B', 'A']
    assert rows[0]['shipDate'] == rows[0]['siDeadline'] == rows[0]['port'] == ''
    assert rows[0]['status'] == 'created'
    assert len(rows[1].pop('revision')) == 64
    assert rows[1] == {
        'id': 'B', 'module': 'so_dk', 'soNo': 'SO-1', 'containerType': '40HQ', 'shipDate': '2026-12-21',
        'siDeadline': '2026-12-19T10:00', 'cutoff': '2026-12-20T15:00', 'port': '盐田',
        'destination': 'TAMPA', 'plCount': 2, 'cbm': 0.5, 'special': '拍照',
        'status': 'review', 'contractNo': '001', 'createdAt': '2026-11-09T09:00:00',
    }
    assert rows[-1]['module'] == 'loading'
    assert api.get(URL + '/A/lines', params=DK).status_code == 404
    lines = api.get(URL + '/A/lines', params={**PARAMS, 'module': 'loading'}).json()['lines']
    assert len(lines) == 2
    assert lines[0]['filingCode'] == '0002' and lines[0]['cbm'] == 0
    assert lines[1]['cbm'] == 0.5
    assert api.get(URL + '/D/lines', params=DK).status_code == 404
    assert api.delete('/api/shipping/loading-sheets/A', params=PARAMS).status_code == 403
    assert len(api.get(URL, params=PARAMS).json()['shipments']) == 3


def test_missing_so_keeps_document_and_lines_without_inventing_a_number(client):
    api, engine = client
    placeholders = [None, '', '  ', '—', '--', '/', '／', 'N/A', '未填SO号']
    with Session(engine) as db:
        for index, so in enumerate(placeholders):
            sheet = _dk(str(index))
            sheet.header_json = json.dumps({'soNo': so, 'contractNo': 'CT-1', 'poNo': 'PO-1'})
            db.add(sheet)
        db.commit()
    rows = _rows(api)
    assert len(rows) == len(placeholders) and all(not row['soNo'] for row in rows.values())
    assert api.get(URL + '/0/lines', params=DK).status_code == 200
    with Session(engine) as db:
        sheet = db.get(ShippingGeneratedDoc, '0')
        assert json.loads(sheet.header_json)['contractNo'] == 'CT-1'
        sheet.header_json = json.dumps({**json.loads(sheet.header_json), 'soNo': ' 00123-01 '})
        db.commit()
    rows = api.get(URL, params=PARAMS).json()['shipments']
    assert len(rows) == len(placeholders)
    assert [row['soNo'] for row in rows if row['soNo']] == ['00123-01']
    assert api.get(URL + '/0/lines', params=DK).status_code == 200


def test_only_explicit_same_factory_so_can_fill_missing_sheet_number(client):
    api, engine = client
    with Session(engine) as db:
        schedule, manual = _task('schedule'), _task('manual')
        schedule.source, schedule.so_number = 'schedule', 'CT-1'
        manual.source, manual.so_number = 'manual', '001-02'
        db.add_all([schedule, manual, _task('mail'), _task('foreign', 'huadeng')])
        for key in ('schedule', 'manual', 'mail', 'foreign', 'missing'):
            sheet = _dk(key, key)
            sheet.header_json = '{"soNo":"/"}' if key == 'mail' else '{}'
            db.add(sheet)
        db.commit()
    rows = api.get(URL, params=PARAMS).json()['shipments']
    assert {row['id']: row['soNo'] for row in rows} == {
        'manual': '001-02', 'mail': 'SO-1', 'foreign': '', 'schedule': '', 'missing': '',
    }
    assert api.get(URL + '/mail/lines', params=DK).status_code == 200
    for key in ('foreign', 'schedule', 'missing'):
        assert api.get(f'{URL}/{key}/lines', params=DK).status_code == 200


def test_shipments_do_not_limit_history_or_merge_documents_with_the_same_so(client):
    api, engine = client
    assert api.get(URL, params=PARAMS).json() == {'shipments': []}
    with Session(engine) as db:
        for i in range(55):
            sheet = _dk(str(i))
            sheet.lines_json = '[]' if i == 0 else '[{"cbmOverride":0}]'
            db.add(sheet)
        db.commit()
    rows = api.get(URL, params=PARAMS).json()['shipments']
    assert len(rows) == 55
    assert rows[-1]['cbm'] is None and rows[0]['cbm'] == 0


def test_shipments_require_huaxing_access_even_for_empty_lists_and_unknown_ids(client):
    api, _ = client
    api.app.dependency_overrides[get_current_user] = lambda: _user('huadeng')
    for url in (URL, URL + '/unknown/lines'):
        assert api.get(url, params=PARAMS).status_code == 403
        assert api.get(url, params={'factory_id': 'huadeng'}).status_code == 422


@pytest.mark.parametrize('field', ['header_json', 'lines_json', 'created_at'])
def test_overwritten_generated_doc_and_separate_export_history_keep_revision_checks(client, field):
    api, engine = client
    api.app.dependency_overrides[get_current_user] = lambda: _user('huaxing', write=True)
    with Session(engine) as db:
        original = _exported_sheet('A')
        db.add_all([original, _dk('A')])
        export_revision = sheet_revision(original)
        db.commit()
    before = next(row for row in api.get(URL, params=PARAMS).json()['shipments'] if row['module'] == 'so_dk')
    params = {**DK, 'revision': before['revision']}
    assert api.get(URL + '/A/lines', params=params).status_code == 200
    with Session(engine) as db:
        for model in (ShippingLoadingSheet, ShippingGeneratedDoc):
            sheet = db.get(model, 'A')
            setattr(sheet, field, {'header_json': '{"soNo":"other"}', 'lines_json': '[]',
                                   'created_at': '2026-11-09T10:00:01'}[field])
        latest_export = sheet_revision(db.get(ShippingLoadingSheet, 'A'))
        db.commit()
    assert api.get(URL + '/A/lines', params=params).status_code == 409
    delete_url = '/api/shipping/loading-sheets/A'
    assert api.delete(delete_url, params={**PARAMS, 'revision': export_revision}).status_code == 409
    latest = next(row for row in api.get(URL, params=PARAMS).json()['shipments'] if row['module'] == 'so_dk')
    assert latest['revision'] != before['revision']
    assert api.delete(delete_url, params={**PARAMS, 'revision': latest_export}).json() == {'deleted': True}
    assert api.get(URL, params=PARAMS).json()['shipments'] == [latest]


def _generated(key, module, header, lines, *, task_id=None, factory='huaxing'):
    return ShippingGeneratedDoc(
        id=key, factory_id=factory, task_id=task_id or key, module=module, filename='sample.xlsx',
        header_json=json.dumps(header), lines_json=json.dumps(lines), created_at='2026-12-01T11:30:25',
        created_by='test',
    )


def _rows(api):
    result = api.get(URL, params=PARAMS)
    assert result.status_code == 200
    return {item['id']: item for item in result.json()['shipments']}


MATCH_URL = URL + '/matching-lines'
MATCH = {**PARAMS, 'customer': 'Example Ltd', 'contract': 'A-001', 'filingCode': '001-A', 'description': '样品 1'}


def test_matching_lines_use_visible_register_and_only_the_exact_product(client):
    api, engine = client
    cargo = dict(tradingCompany=' Example Ltd ', contract='A-001', filingCode='001-A', description='样品 1',
                 coefficient=12, quantity=24, grossWeight=23, netWeight=20, country='美国', brand='private',
                 cartonDimensions=dict(cartonLength=40, cartonWidth=30, cartonHeight=25, cbmPerCarton=9))
    truck = dict(tradingHouse='Example Ltd', contract='A-001', filingCode='001-A', name='样品 1',
                 quantity=12, cartons=1, cbmOverride=0, so='S-1', po='private')
    with Session(engine) as db:
        cabinet = _exported_sheet('cabinet', 'same')
        cabinet.lines_json = json.dumps([cargo, {**cargo, 'quantity': 36}])
        db.add_all([cabinet, _generated('hidden', 'so_dk', {}, [cargo], task_id='same'),
                    _generated('other', 'truck_export', {}, [truck], factory='huadeng'),
                    _generated('truck', 'truck_export', {'customerPickup': True, 'country': '加拿大'}, [
                        {**truck, 'filingCode': '', 'declareCode': '001-A'}, truck,
                        {**truck, 'name': '样品 10'}, {**truck, 'contract': 'A-01'},
                        {**truck, 'tradingHouse': 'Example'}, {**truck, 'filingCode': '001-A-1'},
                        {**truck, 'filingCode': '001-a'}, {**truck, 'contract': 'a-001'},
                        {**truck, 'filingCode': '1-A'}, {**truck, 'name': '样品 ①'},
                    ])])
        db.commit()
    result = api.post(MATCH_URL, json=MATCH)
    assert result.status_code == 200
    matches = result.json()['matches']
    assert [(m['id'], m['lineNumber']) for m in matches] == [('truck', 2), ('cabinet', 1), ('cabinet', 2)]
    assert matches[0]['customerPickup'] and matches[0]['values']['cbm'] == 0 and matches[0]['values']['manualCbm']
    assert matches[0]['values']['country'] == '加拿大'
    assert matches[1]['values'] == dict(quantity=24, coefficient=12, cartons=2, grossWeight=23, netWeight=20,
                                        cbm=0.06, manualCbm=False, country='美国',
                                        cartonDimensions=dict(cartonLength=40, cartonWidth=30, cartonHeight=25))
    assert 'private' not in result.text
    assert api.post(MATCH_URL, json={**MATCH, 'contract': ' '}).status_code == 422
    source = {key: matches[0][key] for key in ('id', 'module', 'revision')}
    assert api.post(MATCH_URL, json={**MATCH, 'source': source}).json()['matches'] == matches[:1]
    with Session(engine) as db:
        assert not db.query(ShippingShipmentConfirmation).count()
        db.get(ShippingGeneratedDoc, 'truck').header_json = '{}'
        db.commit()
    assert api.post(MATCH_URL, json={**MATCH, 'source': source}).status_code == 409
    api.app.dependency_overrides[get_current_user] = lambda: _user('huaxing', write=True)
    cabinet_source = {key: matches[1][key] for key in ('id', 'module', 'revision')}
    assert api.post(URL + '/remove', json={**PARAMS, 'items': [cabinet_source]}).status_code == 200
    assert api.post(MATCH_URL, json={**MATCH, 'source': cabinet_source}).status_code == 404
    assert [m['id'] for m in api.post(MATCH_URL, json=MATCH).json()['matches']] == ['truck']


def test_shipment_matches_require_register_read_permission_at_preview_and_confirmation(client):
    api, _ = client
    api.app.dependency_overrides[get_current_user] = lambda: _user('huadeng')
    for extra in ({}, {'source': {'id': 'any', 'module': 'loading', 'revision': '0' * 64}}):
        assert api.post(MATCH_URL, json={**MATCH, **extra}).status_code == 403
        assert api.post(MATCH_URL, json={**MATCH, **extra, 'factory_id': 'huadeng'}).status_code == 422


@pytest.mark.parametrize('raw', ['{"receipt":"盐田"}', json.dumps({'receipt': '盐田'}), '{  }'])
def test_supplement_rename_preserves_legacy_header_bytes_and_confirmed_revision(client, raw):
    api, engine = client
    with Session(engine) as db:
        doc = _generated('advice', 'supplement', {}, [{'booking': 'SO-1', 'itemNo': 'A01'}])
        doc.header_json = raw
        db.add(doc)
        db.commit()
    path = '/api/shipping/generated-docs/advice/header'
    name = {'filenameOverride': '客户文件.xlsx'}
    assert api.patch(path, params=PARAMS, json=name).status_code == 403
    api.app.dependency_overrides[get_current_user] = lambda: _user('huaxing', write=True)
    body = {**PARAMS, 'module': 'supplement', 'revision': _rows(api)['advice']['revision']}
    assert api.post(URL + '/advice/confirm', json=body).status_code == 200
    before = _rows(api)['advice']
    assert before['status'] == 'shipped'
    for stem in ('客户文件', '新名称'):
        response = api.patch(path, params=PARAMS, json={'filenameOverride': stem})
        assert response.json()['filename'] == stem + '.xlsx'
        assert _rows(api)['advice'] == before
        with Session(engine) as db:
            assert db.get(ShippingGeneratedDoc, 'advice').header_json == raw


def test_confirm_only_one_current_document_even_when_so_and_task_are_shared(client):
    api, engine = client
    with Session(engine) as db:
        task = _task('shared')
        task.source = 'schedule'
        task.so_number = 'contract'
        dk = _dk('dk', task.id)
        db.add_all([task, dk, _generated('truck', 'truck_bulk', {'bookingNo': 'SO-1'}, [], task_id=task.id),
                    _generated('more', 'supplement', {}, [{'booking': 'SO-1'}], task_id=task.id),
                    _dk('other'), _exported_sheet('separate')])
        original = (dk.header_json, dk.lines_json, dk.created_at)
        db.commit()
    before = _rows(api)
    writer = replace(_user('huaxing', write=True), id='operator', display_name='确认人甲')
    api.app.dependency_overrides[get_current_user] = lambda: writer
    body = {**DK, 'revision': before['dk']['revision']}
    result = api.post(URL + '/dk/confirm', json=body)
    assert result.status_code == 200
    receipt = result.json()
    assert receipt['status'] == 'shipped' and receipt['confirmedBy'] == '确认人甲'
    assert receipt['confirmedAt'].endswith('+08:00')
    api.app.dependency_overrides[get_current_user] = lambda: replace(writer, id='second', display_name='确认人乙')
    assert api.post(URL + '/dk/confirm', json=body).json() == receipt
    api.app.dependency_overrides[get_current_user] = lambda: _user('huaxing')
    assert _rows(api) == {**before, 'dk': {**before['dk'], **receipt}}
    assert api.get(URL + '/dk/lines', params=body).status_code == 200
    with Session(engine) as db:
        saved = db.query(ShippingShipmentConfirmation).one()
        assert (saved.doc_id, saved.so_number, saved.confirmed_by) == ('dk', 'SO-1', 'operator')
        original_task = db.get(ShippingTask, 'shared')
        assert (original_task.status, original_task.updated_at, original_task.items_json) == ('review', '', '[]')
        sheet = db.get(ShippingGeneratedDoc, 'dk')
        assert (sheet.header_json, sheet.lines_json, sheet.created_at) == original


@pytest.mark.parametrize('module', ['so_dk', 'so_w217', 'so_zuru', 'truck_bulk', 'truck_buzzbee', 'supplement'])
def test_confirm_standalone_document_and_require_fresh_review_after_edit(client, module):
    api, engine = client
    api.app.dependency_overrides[get_current_user] = lambda: _user('huaxing', write=True)
    with Session(engine) as db:
        db.add(_generated('doc', module, {'soNo': 'X', 'status': 'shipped', 'confirmedBy': '伪造'}, [{'cartons': 2}]))
        db.commit()
    row = _rows(api)['doc']
    assert row['status'] == 'created' and 'confirmedBy' not in row
    body = {**PARAMS, 'module': module, 'revision': row['revision']}
    assert api.post(URL + '/doc/confirm', json=body).json()['status'] == 'shipped'
    with Session(engine) as db:
        db.get(ShippingGeneratedDoc, 'doc').lines_json = '[{"cartons": 3}]'
        db.commit()
    assert api.post(URL + '/doc/confirm', json=body).status_code == 409
    updated = _rows(api)['doc']
    assert updated['status'] == 'created' and 'confirmedAt' not in updated
    assert api.post(URL + '/doc/confirm', json={**body, 'revision': updated['revision']}).status_code == 200
    with Session(engine) as db:
        assert db.query(ShippingShipmentConfirmation).count() == 2
        db.delete(db.get(ShippingGeneratedDoc, 'doc'))
        db.commit()
    assert not _rows(api)
    assert api.post(URL + '/doc/confirm', json=body).status_code == 404


def test_confirmation_rechecks_factory_rights_source_so_and_cancelled_status(client):
    api, engine = client
    with Session(engine) as db:
        db.add_all([_dk('ok', 'linked'), _task('linked'), _dk('foreign', factory='huadeng'),
                    _exported_sheet('history'), _generated('copy', 'truck_export', {'soNo': 'SO-1'}, []),
                    _generated('blank', 'so_dk', {}, [])])
        db.commit()
    body = {**DK, 'revision': _rows(api)['ok']['revision']}
    path = URL + '/ok/confirm'
    writer = _user('huaxing', write=True)
    denied = AuthOverrideContext('deny', 'shipping:write', 'deny', 'huaxing', '*')
    for actor in (_user('huaxing'), _user('huadeng', write=True), replace(writer, overrides=(denied,)),
                  replace(writer, grants=(replace(writer.grants[0], valid_until='2020-01-01'),))):
        api.app.dependency_overrides[get_current_user] = lambda: actor
        assert api.post(path, json=body).status_code == 403
    api.app.dependency_overrides[get_current_user] = lambda: _user('huadeng', write=True)
    assert api.post(path, json={**body, 'factory_id': 'huadeng'}).status_code == 422
    api.app.dependency_overrides[get_current_user] = lambda: writer
    assert api.post(path, json=DK).status_code == 422
    assert api.post(path, json={**body, 'confirmed_by': 'admin'}).status_code == 422
    assert api.post(path, json={**body, 'module': 'truck_bulk'}).status_code == 404
    assert api.post(URL + '/foreign/confirm', json=body).status_code == 404
    for key, module in [('copy', 'truck_export'), ('history', 'loading'), ('blank', 'so_dk')]:
        assert api.post(f'{URL}/{key}/confirm', json={**body, 'module': module}).status_code == 409
    with Session(engine) as db:
        db.get(ShippingTask, 'linked').status = 'cancelled'
        db.commit()
    assert api.post(path, json=body).status_code == 409
    with Session(engine) as db:
        assert db.query(ShippingShipmentConfirmation).count() == 0


def test_changing_the_so_from_a_linked_task_invalidates_the_confirmation_dialog(client):
    api, engine = client
    api.app.dependency_overrides[get_current_user] = lambda: _user('huaxing', write=True)
    with Session(engine) as db:
        db.add_all([_generated('doc', 'so_dk', {}, [], task_id='linked'), _task('linked')])
        db.commit()
    old = _rows(api)['doc']
    with Session(engine) as db:
        db.get(ShippingTask, 'linked').so_number = 'SO-2'
        db.commit()
    assert api.post(URL + '/doc/confirm', json={**DK, 'revision': old['revision']}).status_code == 409
    assert _rows(api)['doc']['soNo'] == 'SO-2'


def test_concurrent_confirmations_reuse_the_first_receipt(client):
    api, engine = client
    with Session(engine) as db:
        db.add(_dk('doc'))
        db.commit()
    revision = _rows(api)['doc']['revision']
    barrier = Barrier(2)

    def submit(name):
        actor = replace(_user('huaxing', write=True), id=name, display_name=name)
        with Session(engine) as db:
            barrier.wait(timeout=10)
            return confirm_shipment(db, actor, 'huaxing', 'doc', 'so_dk', revision)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(submit, ('甲', '乙'))
    assert first == second
    with Session(engine) as db:
        assert db.query(ShippingShipmentConfirmation).one().confirmed_by == first['confirmedBy']


def test_confirmation_waits_for_in_flight_cancellation_and_rechecks_status(client):
    api, engine = client
    api.app.dependency_overrides[get_current_user] = lambda: _user('huaxing', write=True)
    with Session(engine) as db:
        db.add_all([_dk('doc', 'task'), _task('task')])
        db.commit()
    body = {**DK, 'revision': _rows(api)['doc']['revision']}
    acquiring = Event()

    @event.listens_for(engine, 'before_cursor_execute')
    def observe_writer(conn, cursor, statement, parameters, context, executemany):
        if statement == 'BEGIN IMMEDIATE':
            acquiring.set()

    with ThreadPoolExecutor(max_workers=1) as pool, Session(engine) as db:
        db.get(ShippingTask, 'task').status = 'cancelled'
        db.flush()
        request = pool.submit(api.post, URL + '/doc/confirm', json=body)
        assert acquiring.wait(timeout=5)
        db.commit()
        assert request.result(timeout=10).status_code == 409
        assert db.query(ShippingShipmentConfirmation).count() == 0


def _removal(*rows):
    return {**PARAMS, 'items': [{k: r[k] for k in ('id', 'module', 'revision')} for r in rows]}


def test_formal_zuru_and_separate_loading_sheets_replace_only_the_automatic_cabinet(client):
    api, engine = client
    with Session(engine) as db:
        db.add_all([_task('same'), _dk('auto', 'same'), _generated('zuru', 'so_zuru', {}, [], task_id='same')])
        db.commit()
    assert set(_rows(api)) == {'zuru'}
    with Session(engine) as db:
        db.add(_exported_sheet('another', 'same'))
        db.commit()
    assert set(_rows(api)) == {'another', 'zuru'}


def test_register_exclusions_keep_receipts_sources_and_unrelated_shipments(client):
    api, engine = client
    with Session(engine) as db:
        truck = _generated('truck', 'truck_export', {'mailSoNumbers': ['SO-1', 'so-1', 'SO-2']},
                           [{'filingCode': '001', 'cartons': 2, 'cartonVolume': 35.34}], task_id='shared')
        db.add_all([_task('shared'), _dk('draft', 'shared'), _exported_sheet('first', 'shared'),
                    _exported_sheet('second', 'shared'), truck,
                    _generated('auto', 'truck_bulk', {}, [], task_id='shared'),
                    _generated('advice', 'supplement', {}, [], task_id='shared'),
                    _generated('without-so', 'so_zuru', {}, [])])
        db.commit()
    api.app.dependency_overrides[get_current_user] = lambda: _user('huaxing', write=True)
    rows = _rows(api)
    assert set(rows) == {'first', 'second', 'truck', 'advice', 'without-so'}
    assert rows['truck']['soNo'] == 'SO-1 / SO-2' and rows['truck']['cbm'] == 2
    version = {**PARAMS, 'module': 'loading', 'revision': rows['first']['revision']}
    assert api.post(URL + '/first/confirm', json=version).status_code == 200
    body = _removal(rows['first'], rows['truck'], rows['without-so'])
    assert api.post(URL + '/remove', json=body).json() == {'removed': 3}
    assert set(_rows(api)) == {'second', 'advice'}
    assert api.post(URL + '/remove', json=body).status_code == 409
    assert api.get(URL + '/first/lines', params=version).status_code == 404
    assert api.post(URL + '/first/confirm', json=version).status_code == 404
    with Session(engine) as db:
        assert db.query(ShippingShipmentConfirmation).one().doc_id == 'first'
        assert db.query(ShippingLoadingSheet).count() == 2
        assert db.query(ShippingGeneratedDoc).count() == 5
        assert db.query(ShippingShipmentExclusion).count() == 3
        db.get(ShippingGeneratedDoc, 'truck').header_json = '{"soNo":"CORRECTED"}'
        db.add(_exported_sheet('third', 'shared'))
        db.commit()
    assert set(_rows(api)) == {'second', 'third', 'advice'}


def test_removal_checks_permissions_factory_identity_versions_and_atomicity(client):
    api, engine = client
    with Session(engine) as db:
        db.add_all([_dk('first'), _exported_sheet('first'), _dk('next'), _dk('foreign', factory='huadeng')])
        db.commit()
    rows = api.get(URL, params=PARAMS).json()['shipments']
    chosen = next(row for row in rows if row['module'] == 'loading')
    other = next(row for row in rows if row['id'] == 'next')
    path = URL + '/remove'
    body = _removal(chosen, other)
    writer = _user('huaxing', write=True)
    denied = AuthOverrideContext('deny', 'shipping:write', 'deny', 'huaxing', '*')
    for actor in (_user('huaxing'), _user('huadeng', write=True), replace(writer, overrides=(denied,)),
                  replace(writer, grants=(replace(writer.grants[0], valid_until='2020-01-01'),))):
        api.app.dependency_overrides[get_current_user] = lambda: actor
        assert api.post(path, json=body).status_code == 403
    api.app.dependency_overrides[get_current_user] = lambda: writer
    assert api.post(path, json=_removal()).status_code == 422
    assert api.post(path, json=_removal(chosen, chosen)).status_code == 422
    assert api.post(path, json={**body, 'all': True}).status_code == 422
    for change in ({'module': 'loading'}, {'revision': '0' * 64}, {'id': 'foreign'}):
        assert api.post(path, json=_removal(chosen, {**other, **change})).status_code == 409
    with Session(engine) as db:
        db.get(ShippingGeneratedDoc, 'next').lines_json = '[]'
        db.commit()
    assert api.post(path, json=body).status_code == 409
    assert len(api.get(URL, params=PARAMS).json()['shipments']) == 3
    assert api.post(path, json=_removal(chosen)).json() == {'removed': 1}
    assert _rows(api)['first']['module'] == 'so_dk'


def test_register_exclusion_schema_is_required_before_reading_or_writing(client):
    api, engine = client
    ShippingShipmentExclusion.__table__.drop(engine)
    result = api.get(URL, params=PARAMS)
    assert result.status_code == 503 and '20261224_shipment_exclusions' in result.text


def test_unmigrated_store_reports_missing_schema_without_creating_or_writing_on_read(client):
    api, engine = client
    ShippingShipmentConfirmation.__table__.drop(engine)
    api.app.dependency_overrides[get_current_user] = lambda: _user('huaxing', write=True)
    assert api.get(URL, params=PARAMS).status_code == 503
    result = api.post(URL + '/doc/confirm', json={**DK, 'revision': '0' * 64})
    assert result.status_code == 503 and '20261215_shipment_confirm' in result.text
    api.app.dependency_overrides[get_current_user] = lambda: _user('huadeng')
    assert api.get(URL, params=PARAMS).status_code == 403


def test_register_routes_same_id_to_its_actual_module_and_checks_revision(client):
    api, engine = client
    with Session(engine) as db:
        db.add_all([
            _exported_sheet('same'),
            _generated('same', 'truck_bulk', {'sheetDate': '2026-12-03', 'bookingNo': '0009'}, [
                {'so': '0009', 'contract': 't', 'quantity': 10, 'cartons': 2, 'cartonVolume': 35.34},
                {'so': '0010', 'name': '积木', 'cbmOverride': 0},
                {'brand': '自动带入', 'so': '0010', 'country': '英国'},
            ]),
            _generated('unknown', 'private', {'soNo': 'INVALID'}, []),
            _generated('foreign', 'truck_bulk', {'bookingNo': 'secret'}, [], factory='huadeng'),
            _generated('exported', 'truck_export', {'bookingNo': '0009'}, [{'so': '0010', 'cartons': 1}]),
        ])
        db.commit()
    rows = api.get(URL, params=PARAMS).json()['shipments']
    assert {(r['id'], r['module']) for r in rows} == {
        ('same', 'truck_bulk'), ('same', 'loading'), ('exported', 'truck_export'),
    }
    truck = next(row for row in rows if row['module'] == 'truck_bulk')
    assert (truck['soNo'], truck['shipDate'], truck['plCount'], truck['cbm']) == ('0009 / 0010', '2026-12-03', 2, 2)
    url = URL + '/same/lines'
    params = {**PARAMS, 'module': 'truck_bulk', 'revision': truck['revision']}
    assert [line['cbm'] for line in api.get(url, params=params).json()['lines']] == [2, 0]
    assert api.get(url, params=PARAMS).status_code == 404
    assert api.get(url, params={**params, 'module': 'loading'}).status_code == 409
    assert api.get(URL + '/exported/lines', params={**PARAMS, 'module': 'truck_export'}).status_code == 200
    assert api.get(url, params={**params, 'module': 'supplement'}).status_code == 404
    assert api.get(URL + '/foreign/lines', params=params).status_code == 404
    assert api.get(URL + '/unknown/lines', params={**PARAMS, 'module': 'private'}).status_code == 404
    with Session(engine) as db:
        db.get(ShippingGeneratedDoc, 'same').lines_json = '[]'
        db.commit()
    assert api.get(url, params=params).status_code == 409
    assert len(api.get(URL, params=PARAMS).json()['shipments']) == 3
    api.app.dependency_overrides[get_current_user] = lambda: _user('huadeng')
    assert api.get(url, params=params).status_code == 403


@pytest.mark.parametrize('divisor', [35.34, 35.4])
def test_w217_register_uses_saved_units_and_manual_zero_with_header_or_line_so(client, divisor):
    api, engine = client
    header = {'sheetDate': '2026-12-09', 'preparedDate': '2026-12-08'}
    if divisor == 35.34:
        header.update(cbmDivisor=35.34, soNo='W-1')
    with Session(engine) as db:
        db.add(_generated('W', 'so_w217', header, [
            {'filingCode': '001', 'cartons': 2, 'piecesPerCarton': 5, 'quantity': 7, 'cartonVolume': divisor,
             'so': 'W-1' if divisor == 35.4 else ''},
            {'cartons': 1, 'cartonVolume': 68, 'cartonDimensions': {'cbmPerCarton': 0.125}},
            {'cartons': 3, 'cartonVolume': 20, 'cbmOverride': 0}, {'blankAfter': True},
        ]))
        db.commit()
    row, = api.get(URL, params=PARAMS).json()['shipments']
    assert (row['soNo'], row['shipDate'], row['plCount'], row['cbm']) == ('W-1', '2026-12-09', 3, 2.125)
    lines = api.get(URL + '/W/lines', params={**PARAMS, 'module': 'so_w217'}).json()['lines']
    assert lines[0]['quantity'] == 10 and [line['cbm'] for line in lines] == [2, 0.125, 0]


def test_generated_order_types_map_their_actual_saved_fields_and_skip_blank_lines(client):
    api, engine = client
    with Session(engine) as db:
        db.add_all([
            _task('mail'),
            _generated('D', 'so_dk', {}, [{'coefficient': 6, 'quantity': 12, 'cartonVolume': 35.34}], task_id='mail'),
            _generated('Z', 'so_zuru', {'soNo': 'SO-1'}, [{'cartons': 1, 'cbm': 1.23}]),
            _generated('B', 'truck_buzzbee', {}, [{'pieces': 4, 'name': '小车', 'cbm': 3}], task_id='mail'),
            _generated('T', 'truck_bulk', {'bookingNo': '—'}, [{'so': 'SO-1', 'contract': '001'}]),
            _generated('S', 'supplement', {'etd': '2026-12-04', 'portOfLoading': '盐田', 'receipt': '香港'}, [
                {'booking': ' SO-1 ', 'salesConf': 'SC-1', 'itemNo': '00123', 'qty': 30, 'ctns': 6,
                 'size': '20GP', 'description': '商品', 'cbm': 2.75}, {'booking': 'so-1'}, {'blankAfter': True},
            ]),
        ])
        db.commit()
    rows = {row['id']: row for row in api.get(URL, params=PARAMS).json()['shipments']}
    assert {key: row['cbm'] for key, row in rows.items()} == {'D': 2, 'Z': 1.23, 'B': 3, 'T': None, 'S': 2.75}
    assert all(r['soNo'] == 'SO-1' and r['plCount'] == 1 for r in rows.values())
    s = rows['S']
    assert (s['destination'], s['port'], s['containerType'], s['shipDate']) == ('香港', '盐田', '20GP', '2026-12-04')
    assert api.get(URL + '/S/lines', params={**PARAMS, 'module': 'supplement'}).json()['lines'] == [
        {'contract': 'SC-1', 'filingCode': '00123', 'description': '商品', 'quantity': 30, 'cartons': 6, 'cbm': 2.75},
    ]
    assert api.get(URL + '/B/lines', params={**PARAMS, 'module': 'truck_buzzbee'}).json()['lines'][0]['cartons'] == 4


def test_generated_documents_never_promote_contract_po_or_foreign_mail_to_so(client):
    api, engine = client
    with Session(engine) as db:
        task = _task('schedule')
        task.source, task.so_number, task.mail_item_id = 'schedule', 'CON-123', 'msg'
        db.add_all([
            task, _task('other', 'huadeng'),
            ShippingMailItem(id='msg', batch_id='batch', factory_id='huadeng', filename='sample.eml',
                             fingerprint='', subject='', sender='', received_at='', status='confirmed',
                             fields_json='{"so_number":"real"}', items_json='[]', warnings_json='[]', trace_json='[]',
                             task_ids_json='[]', created_at='', updated_at=''),
            _generated('copy', 'so_dk', {'soNo': 'CON-123'}, [], task_id='schedule'),
            _generated('truck', 'truck_bulk', {}, [{'so': 'CON-123'}], task_id='schedule'),
            _generated('advice', 'supplement', {'ref': 'REF'}, [{'booking': 'CON-123'}], task_id='schedule'),
            _generated('hidden', 'so_dk', {'soNo': 'N/A', 'contractNo': 'C'}, [], task_id='other'),
            _generated('blank', 'so_w217', {'soNo': ' / '}, [{'so': '—', 'contract': 'CT', 'po': 'PO'}]),
            _generated('po', 'truck_bulk', {'bookingNo': '未填 SO 号'}, [{'po': 'PO', 'contract': 'CT'}]),
        ])
        db.commit()
    rows = _rows(api)
    assert len(rows) == 6 and all(not row['soNo'] for row in rows.values())
    assert api.get(URL + '/advice/lines', params={**PARAMS, 'module': 'supplement'}).status_code == 200
    with Session(engine) as db:
        db.get(ShippingMailItem, 'msg').factory_id = 'huaxing'
        db.commit()
    assert [r['soNo'] for r in api.get(URL, params=PARAMS).json()['shipments'] if r['soNo']] == ['real'] * 3


def test_mixed_sources_cannot_use_contract_or_po_as_so(client):
    api, engine = client
    with Session(engine) as db:
        db.add_all([
            _generated('W', 'so_w217', {}, [{'contract': 'C-1', 'so': ' c-1 '}]),
            _generated('PO', 'so_w217', {'soNo': 'PO-1'}, [{'po': 'PO-1'}]),
            _generated('S', 'supplement', {}, [{'salesConf': 'C-2', 'booking': 'C-2'}]),
            _generated('T', 'truck_bulk', {'bookingNo': 'SO-2'}, [
                {'so': 'C-3', 'contract': 'C-3'}, {'so': 'PO-3', 'po': 'PO-3'}, {'so': 'SO-3'},
            ]),
            _task('mail'),
            _generated('trusted', 'so_dk', {'soNo': 'SO-1', 'contractNo': 'SO-1'}, [], task_id='mail'),
        ])
        db.commit()
    rows = api.get(URL, params=PARAMS).json()['shipments']
    assert {r['id']: r['soNo'] for r in rows} == {'T': 'SO-2 / SO-3', 'trusted': 'SO-1', 'W': '', 'PO': '', 'S': ''}
    assert api.get(URL + '/W/lines', params={**PARAMS, 'module': 'so_w217'}).status_code == 200


def test_previews_and_generated_history_cannot_enrich_from_a_foreign_mail(client):
    from app.services import shipping_autogen, shipping_mail_service

    _, engine = client
    with Session(engine) as db:
        task = _task('mail')
        task.mail_item_id = 'foreign'
        doc = _generated('doc', 'so_dk', {'soNo': 'SO-1'}, [{'filingCode': 'HX'}], task_id=task.id)
        db.add_all([
            task, _task('related'), doc,
            ShippingMailItem(id='foreign', batch_id='batch', factory_id='huadeng', filename='secret.eml',
                             fingerprint='', subject='secret', sender='', received_at='', status='confirmed',
                             fields_json='{"contract_no":"secret","consignee":"secret"}', items_json='[]',
                             warnings_json='[]', trace_json='[]', task_ids_json='[]', created_at='', updated_at=''),
        ])
        db.commit()
        assert shipping_mail_service.task_fields(db, task) == {}
        assert shipping_mail_service.task_fields(db, db.get(ShippingTask, 'related')) == {}
        data = shipping_autogen.get_doc(db, _user('huaxing'), 'huaxing', doc.id)
        assert 'secret' not in json.dumps(data)
        assert not data['email_name']
