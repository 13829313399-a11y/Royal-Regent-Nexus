"""Shipping factory ownership stays in one site, with generated line snapshots."""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier
from unittest.mock import Mock

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.shipping_mail import (
    ShippingFactoryMapping, ShippingGeneratedDoc, ShippingLoadingSheet, ShippingMailItem, ShippingTask,
)
from app.services import shipping_loading, shipping_w217
from app.services.auth import get_current_user
from app.services.shipping_factories import suggest
from app.services.shipping_autogen import _mail_header, generate_for_task
from app.services.shipping_mail_service import lookup_contract_items
from test_shipping_mail_pipeline import build_email, packing_workbook
from app.services.shipping_mail.pipeline import parse_shipping_email
from test_shipping_links import legacy_linking, link_client, P, URL, SO, post_mail, upload_schedule, workbook_bytes  # noqa: F401
from test_shipping_mail_api import BOOKING_BODY, booking_email, upload
from test_shipping_shipments import _user


BASE = URL + '/factory-mappings'
A = dict(english='Example Factory Ltd.', chinese='甲厂', local=True, aliases=['Example Mfg Co., Ltd.'],
         titles=['Trading Asia Ltd.'], carriers=['Carrier A', 'Carrier B'],
         customers=[dict(customer='ACME', tradingHouse='DK', brand='ROSS', country='美国')])
B = dict(english='Example Factory 2', chinese='乙厂', local=False, carriers=['Carrier B'])


@pytest.fixture
def factory_client(link_client):
    client, engine = link_client
    ShippingFactoryMapping.__table__.create(engine)
    return client, engine


def save(client, data=None, old=None, action='save', code=200):
    payload = {**P, 'action': action, 'version': old['version'] if old else 0,
               'id': old['id'] if old else '', 'data': data}
    response = client.post(BASE, json=payload)
    assert response.status_code == code, response.text
    return response.json()


def selection(row):
    return dict(actualFactoryId=row['id'], factoryVersion=row['version'])


def assert_unassigned(draft):
    fields = {'actualFactoryId', 'factoryVersion', 'factoryReview', 'factorySnapshot', 'factoryCarrier'}
    for part in [draft['header'], *draft['lines']]:
        assert fields.isdisjoint(part)


def w_draft(client, task):
    return client.post(URL+'/loading-sheets/draft', json={**P, 'task_id': task, 'variant': 'w217'}).json()


def test_dk_export_ignores_old_client_assignments_and_preserves_only_original_snapshot(factory_client):
    client, engine = factory_client
    factory = save(client, B)
    stale = {**selection(factory), 'factoryReview': True, 'factorySnapshot': {'chinese': '非原厂'}}
    line = {**stale, 'contract': 'CT-1', 'filingCode': 'A001', 'id': 'l1', 'quantity': 50, 'cartons': 5}
    header = {**stale, 'originPort': '盐田', 'transportCompany': 'Carrier B', 'factoryCarrier': 'Carrier B',
              'tableName': 'Carrier B运输，出盐田', 'tradingCompany': 'DK', 'contractNo': 'CT-1'}
    body = {**P, 'header': header, 'lines': [line, {**line, 'id': 'l2', 'actualFactoryId': 'foreign'}]}
    path = URL + '/loading-sheets'
    assert client.post(path + '/export', json={**body, 'factory_id': 'huadeng'}).status_code == 403
    client.post(path + '/export', json=body).raise_for_status()
    sheet, = client.get(path, params=P).json()['sheets']
    endpoint = path + '/' + sheet['id']
    detail = client.get(endpoint, params=P).json()
    assert_unassigned(detail)
    assert detail['totals']['quantity'] == 100 and detail['totals']['cartons'] == 10
    assert not detail['header']['transportCompany'] and detail['header']['tableName'] == '出盐田'
    original = {'chinese': '历史工厂', 'version': 1, 'id': 'old'}
    with Session(engine) as db:
        assert not db.get(ShippingFactoryMapping, ('huaxing', factory['id'])).used_at
        stored = db.get(ShippingLoadingSheet, sheet['id'])
        lines = json.loads(stored.lines_json)
        lines[0].update(actualFactoryId='old', factoryVersion=1, factorySnapshot=original)
        stored.lines_json = json.dumps(lines)
        db.commit()
    assert client.get(endpoint + '/download', params=P).status_code == 200
    assert client.get(endpoint, params=P).json()['lines'][0]['factorySnapshot'] == original
    edited = {**body, 'sheetId': sheet['id'], 'header': {**header, 'transportCompany': '手填公司'},
              'lines': [body['lines'][1], {**line, 'quantity': 60}, {**line, 'id': 'l3'}]}
    assert client.post(path + '/export', json={**edited, 'variant': 'hq', 'lines': []}).status_code == 409
    client.post(path + '/export', json=edited).raise_for_status()
    saved = client.get(endpoint, params=P).json()
    assert saved['header']['transportCompany'] == '手填公司'
    assert [row.get('factorySnapshot') for row in saved['lines']] == [None, original, None]
    assert saved['lines'][1]['actualFactoryId'] == 'old'
    edited['lines'][1]['filingCode'] = 'B002'
    client.post(path + '/export', json=edited).raise_for_status()
    assert_unassigned(client.get(endpoint, params=P).json())


def test_generated_dk_does_not_mark_factory_used_or_accept_a_new_assignment(factory_client):
    client, engine = factory_client
    factory = save(client, B)
    task, = upload_schedule(client, workbook_bytes(
        ['合同号', 'SO#/Reference', '货号', '数量', '所属工厂'], [['CT-1', SO, 'A001', 10, '乙厂']],
    )).json()['task_ids']
    path = URL + '/generated-docs'
    body = {**P, 'task_id': task, 'modules': ['so']}
    doc, = client.post(path + '/generate', json=body).json()['docs']
    endpoint = path + '/' + doc['id']
    detail = client.get(endpoint, params=P).json()
    assert_unassigned(detail)
    assert detail['lines'][0]['quantity'] == 10
    payload = {**P, 'header': {**detail['header'], **selection(factory), 'transportCompany': 'Maersk A/S'},
               'lines': [{**detail['lines'][0], **selection(factory)}]}
    updated = client.patch(endpoint, json=payload).json()
    assert_unassigned(updated)
    assert updated['header']['transportCompany'] == 'Maersk A/S'
    with Session(engine) as db:
        assert not db.get(ShippingFactoryMapping, ('huaxing', factory['id'])).used_at
        assert db.get(ShippingTask, task).factory_id == 'huaxing'
        # A historical DK document may predate the change. Rebuilding creates fresh row IDs.
        original = {'id': 'legacy', 'chinese': '原厂名', 'version': 1}
        saved = db.get(ShippingGeneratedDoc, doc['id'])
        lines = json.loads(saved.lines_json)
        lines[0].update(actualFactoryId='legacy', factoryVersion=1, factorySnapshot=original)
        saved.lines_json = json.dumps(lines)
        db.commit()
        user = client.app.dependency_overrides[get_current_user]()
        generate_for_task(db, user, 'huaxing', task, {'so_dk'}, replace=True)
        rebuilt, = json.loads(saved.lines_json)
        assert rebuilt['factorySnapshot'] == original
        assert rebuilt['id'] != lines[0]['id']


@pytest.mark.parametrize(('before', 'after', 'retained'), [(10, 10.0, True), (0, None, False), (None, 0, False)])
def test_dk_regeneration_compares_quantities_without_treating_missing_as_zero(before, after, retained):
    line = {'contract': 'CT', 'filingCode': 'A', 'cartonMark': '001', 'quantity': before}
    old = ShippingGeneratedDoc(lines_json=json.dumps([{**line, 'actualFactoryId': 'A'}]))
    updated = {**line, 'quantity': after}
    _, rows = shipping_loading.dk_factory_history({}, [updated], old, regenerate=True)
    assert ('actualFactoryId' in rows[0]) is retained
    _, duplicates = shipping_loading.dk_factory_history({}, [updated, updated], old, regenerate=True)
    assert_unassigned({'header': {}, 'lines': duplicates})


def test_mapping_crud_conflicts_history_and_isolation(factory_client):
    client, _ = factory_client
    defaults = client.get(BASE, params=P).json()
    assert len(defaults) == 2 and 'Hanson' in defaults[0]['titles'][0]
    first = save(client, A)
    save(client, {**B, 'titles': ['  example MFG CO LTD ']}, code=409)
    save(client, {**B, 'carriers': ['Test', 'TEST']}, code=422)
    save(client, {**B, 'customers': [{'country': '美国'}]}, code=422)
    new = save(client, {**A, 'chinese': '甲厂新名'}, first)
    save(client, A, first, code=409)
    assert save(client, {**A, 'chinese': '甲厂新名'}, new)['version'] == 2
    disabled = save(client, None, new, 'disable')
    active = save(client, None, disabled, 'enable')
    assert active['active'] and not disabled['active']
    path = BASE + '/' + first['id'] + '/history'
    events = client.get(path, params=P).json()
    assert [e['action'] for e in events] == ['enable', 'disable', 'save', 'create']
    assert events[2]['actor'] == '船务' and events[2]['actorId'] == 'reader' and events[2]['at']
    assert events[2]['before']['chinese'] == '甲厂' and events[2]['after']['chinese'] == '甲厂新名'
    assert events[2]['before']['customers'] == A['customers']
    save(client, None, active, 'delete')
    assert client.get(BASE, params=P).json() == defaults
    assert client.get(path, params=P).json()[0]['action'] == 'delete'
    assert client.get(path, params={'factory_id': 'huadeng'}).status_code == 403
    assert client.get(BASE, params={'factory_id': 'huakang-c'}).status_code == 422
    client.app.dependency_overrides[get_current_user] = lambda: _user('huaxing')
    save(client, A, code=403)
    client.app.dependency_overrides[get_current_user] = lambda: _user('huadeng', write=True)
    assert client.get(path, params={'factory_id': 'huadeng'}).status_code == 404
    assert all(row['id'] != first['id'] for row in client.get(BASE, params={'factory_id': 'huadeng'}).json())


def test_same_alias_concurrent_save_is_serialized(factory_client):
    client, _ = factory_client
    barrier = Barrier(2)

    def create(data):
        barrier.wait()
        return client.post(BASE, json={**P, 'action': 'save', 'version': 0, 'data': data}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(create, [A, {**B, 'aliases': ['TRADING ASIA LTD']}]))
    assert sorted(results) == [200, 409]


def test_matching_exact_alias_and_customer_groups_without_country_guess(factory_client):
    client, _ = factory_client
    first = save(client, A)
    second = save(client, B)
    data = [first, second]
    for name in [A['english'], 'Example Mfg Co LTD', 'Trading Asia Ltd.', '甲厂']:
        assert suggest(data, {'factory_name': name}, []) == ([first], A['carriers'])
    fields = dict(customer='ACME', trading_house='DK', brand='ROSS', destination_country='美国')
    assert suggest(data, fields, [dict()])[0] == [first]
    assert suggest(data, {**fields, 'brand': 'OTHER'}, [dict()]) == ([None], [])
    assert suggest(data, fields, [{'factory': '未知工厂'}]) == ([None], [])
    assert suggest(data, {'country': '美国'}, []) == ([None], [])
    assert suggest([first, {**second, 'customers': first['customers']}], fields, []) == ([None], [])
    assert suggest(data, {}, [{'factory': '甲厂'}, {'factory': '乙厂'}]) == (data, ['Carrier B'])


def test_email_carrier_first_then_unique_mapping_across_drafts(factory_client):
    client, _ = factory_client
    second = save(client, B)
    message = booking_email(BOOKING_BODY + '\nFactory: Example Factory 2\n')
    parsed = parse_shipping_email(message)
    assert parsed['fields']['factory_name'] == 'Example Factory 2'
    batch = upload(client, 'huaxing', 'mail.eml', message).json()
    assert batch['items'][0]['factoryMatch'] == {'names': ['乙厂'], 'carriers': ['Carrier B']}
    response = client.post(URL+'/mail/batches/'+batch['batch']['id']+'/confirm',
                           json={**P, 'item_ids': [batch['items'][0]['id']], 'fields': {'transport_company': 'Explicit'}})
    task = response.json()['tasks'][0]['id']
    assert client.post(URL+'/loading-sheets/draft', json={**P, 'task_id': task}).json()['header']['transportCompany'] == 'Explicit'
    _, task = post_mail(client, '无指定公司', so_number='BN-2', factory_name=second['english'])
    dk = client.post(URL+'/loading-sheets/draft', json={**P, 'task_id': task}).json()
    assert_unassigned(dk)
    assert not dk['header']['transportCompany']
    assert w_draft(client, task)['header']['transportCompany'] == 'Carrier B'
    for kind, key in [('/bulk-truck', 'transport'), ('/truck', 'transport'), ('/zuru', 'transportCompany')]:
        draft = client.post(URL+'/loading-sheets'+kind+'/draft', json={**P, 'task_id': task}).json()
        assert draft['header'][key] == 'Carrier B'
    save(client, A)
    _, task = post_mail(client, '多公司', so_number='BN-3', factory_name='Trading Asia Ltd.')
    assert not client.post(URL+'/loading-sheets/draft', json={**P, 'task_id': task}).json()['header']['transportCompany']
    assert not w_draft(client, task)['header']['transportCompany']


@pytest.mark.usefixtures('legacy_linking')
def test_excel_same_sku_split_owners_and_immutable_pl(factory_client):
    client, engine = factory_client
    first = save(client, A)
    second = save(client, B)
    data = workbook_bytes(['合同号', 'SO#/Reference', '货号', '数量', '客要求走货期', '客名', '所属工厂'], [
        ['CT-1', SO, '0003', 10, date(2026, 12, 14), '客户', 'Trading Asia Ltd.'],
        ['CT-1', SO, '0003', 25, date(2026, 12, 14), '客户', '乙厂'],
    ])
    task, = upload_schedule(client, data).json()['task_ids']
    _, original = post_mail(client, transport_company='Mail Carrier')
    assert task == original
    response = client.get(URL+'/loading-sheets/schedule-lines', params={**P, 'q': '0003'}).json()
    assert {r['actualFactoryId'] for r in response['lines']} == {first['id'], second['id']}
    docs = client.post(URL+'/generated-docs/generate', json={**P, 'task_id': task, 'modules': ['so', 'truck', 'supplement']}).json()['docs']
    assert len(docs) == 3
    with Session(engine) as db:
        for doc in db.scalars(select(ShippingGeneratedDoc)):
            lines = json.loads(doc.lines_json)
            if doc.module == 'so_dk':
                assert_unassigned({'header': json.loads(doc.header_json), 'lines': lines})
                assert json.loads(doc.header_json)['transportCompany'] == 'Mail Carrier'
                assert [r['quantity'] for r in lines] == [10, 25]
                continue
            assert [r['factorySnapshot']['chinese'] for r in lines] == ['甲厂', '乙厂']
            assert lines[0]['factorySnapshot']['customers'] == A['customers']
            if doc.module == 'truck_bulk':
                key = doc.id
        assert db.get(ShippingTask, task).factory_id == 'huaxing'
    sheet = next(row for row in client.get(URL+'/shipments', params=P).json()['shipments'] if row['id'] == key)
    version = {**P, 'module': sheet['module'], 'revision': sheet['revision']}
    assert client.post(URL+'/shipments/'+key+'/confirm', json=version).status_code == 200
    save(client, None, first, 'delete', code=409)
    edited = save(client, {**A, 'chinese': '更名甲厂', 'carriers': []}, first)
    save(client, None, edited, 'disable')
    response = client.get(URL+'/shipments/'+key+'/lines', params=version)
    assert [row['factorySnapshot']['chinese'] for row in response.json()['lines']] == ['甲厂', '乙厂']
    assert next(row for row in client.get(URL+'/shipments', params=P).json()['shipments'] if row['id'] == key)['status'] == 'shipped'
    assert_unassigned(client.post(URL+'/loading-sheets/draft', json={**P, 'task_id': task}).json())
    fresh = w_draft(client, task)
    assert not fresh['lines'][0].get('actualFactoryId')
    assert fresh['lines'][1]['actualFactoryId'] == second['id']


def test_w217_rejects_stale_or_foreign_factory_and_strips_spoofed_snapshot(factory_client, monkeypatch):
    client, engine = factory_client
    monkeypatch.setattr(shipping_w217, 'render_workbook', lambda *args, **kwargs: b'test')
    first = save(client, A)
    second = save(client, B)
    old = first
    first = save(client, {**A, 'chinese': '正确厂名'}, first)
    for row, code in [(old, 409), ({'id': 'huadeng:d1', 'version': 0}, 409), (first, 200)]:
        result = client.post(URL+'/loading-sheets/w217/export', json={**P, 'header': {'truckHead': 'W 217 车', 'soNo': SO},
            'lines': [{'contract': 'CT-1', 'filingCode': 'A', **selection(second)},
                      {'contract': 'CT-1', 'filingCode': 'B', **selection(row), 'factorySnapshot': {'chinese': '伪造厂名'}}]})
        assert result.status_code == code
        if code == 409:
            assert not next(r for r in client.get(BASE, params=P).json() if r['id'] == second['id'])['used']
    with Session(engine) as db:
        w, = db.scalars(select(ShippingGeneratedDoc))
        assert [r['factorySnapshot']['chinese'] for r in json.loads(w.lines_json)] == ['乙厂', '正确厂名']
    assert all(r['used'] for r in client.get(BASE, params=P).json() if r['version'])


def test_customer_groups_from_mail_packing_and_plain_schedule(factory_client):
    client, engine = factory_client
    first = save(client, A)
    second = save(client, {**B, 'customers': [{**A['customers'][0], 'brand': 'ACME2'}]})
    body = BOOKING_BODY.replace('BuShipping (Shenzhen)', 'ACME') + '\n洋行：DK\n品牌：ROSS\n出口国家：美国\n'
    group = ['ACME', 'DK', 'ROSS', '美国']
    for raw in (booking_email(body), build_email(BOOKING_BODY, [('packing.xlsx', packing_workbook([
        ['合同号', '货号', '客户PO', '客户', '洋行', '品牌', '目的国', '数量'],
        ['CT1', 'A001', 'PO1', *group, 20],
    ]))])):
        parsed = parse_shipping_email(raw)
        assert suggest([first, second], parsed['fields'], parsed['items'])[0] == [first]
    for names in ['厂名：未知工厂', '厂名：甲厂\n厂名：乙厂']:
        parsed = parse_shipping_email(booking_email(body + names))
        assert suggest([first, second], parsed['fields'], []) == ([None], [])
    data = workbook_bytes(['合同号', 'SO#/Reference', '货号', '数量', '客户', '洋行', '品牌', '目的国'], [
        ['CT-1', SO, 'A001', 10, *group],
        ['CT-1', SO, 'A001', 25, 'ACME', 'DK', 'ACME2', '美国'],
    ])
    task, = upload_schedule(client, data).json()['task_ids']
    for method, key in [('schedule-lines', 'lines'), ('product-search', 'items')]:
        result = client.get(URL+'/loading-sheets/'+method, params={**P, 'q': 'A001'}).json()
        assert [r['actualFactoryId'] for r in result[key]] == [first['id'], second['id']]
    with Session(engine) as db:
        items, source = lookup_contract_items(db, 'huaxing', 'CT-1')
        assert source == 'factory_schedule' and len(items) == 2
    assert_unassigned(client.post(URL+'/loading-sheets/draft', json={**P, 'task_id': task}).json())
    draft = w_draft(client, task)
    assert [r['actualFactoryId'] for r in draft['lines']] == [first['id'], second['id']]
    assert draft['header']['transportCompany'] == 'Carrier B'


def test_partial_import_corrects_only_target_owner_by_alias(factory_client):
    client, engine = factory_client
    save(client, A)
    save(client, B)
    for name, qty in [('甲厂', 10), ('乙厂', 25), ('Trading Asia Ltd.', 12), ('Example Factory 2', 26)]:
        data = workbook_bytes(['合同号', 'SO#/Reference', '货号', '数量', '客要求走货期', '厂名'], [
            ['CT-1', SO, 'A001', qty, date(2026, 12, 14), name],
        ])
        upload_schedule(client, data).raise_for_status()
    with Session(engine) as db:
        task, = db.scalars(select(ShippingTask))
        assert [(item['factory'], item['quantity']) for item in json.loads(task.items_json)] == [
            ('Trading Asia Ltd.', 12), ('Example Factory 2', 26)]


@pytest.mark.usefixtures('legacy_linking')
@pytest.mark.parametrize('mail_first', [True, False])
def test_mail_line_owners_survive_schedule_order_and_conflicts(factory_client, mail_first):
    client, engine = factory_client
    first = save(client, A)
    second = save(client, B)
    data = workbook_bytes(['合同号', 'SO#/Reference', '货号', '数量', '客要求走货期', '客户PO'], [
        ['CT-1', SO, 'A001', n, date(2026, 12, 14), 'P1'] for n in [25, 10]
    ])
    if not mail_first:
        upload_schedule(client, data).raise_for_status()
    booking = build_email(BOOKING_BODY, [('packing.xlsx', packing_workbook([
        ['合同号', '货号', '客户PO', '工厂', '数量'], ['CT-1', 'A001', 'P1', '甲厂', 10],
        ['CT-1', 'A001', 'P1', '乙厂', 25],
    ]))])
    batch = upload(client, 'huaxing', 'booking.eml', booking).json()
    result = client.post(URL+'/mail/batches/'+batch['batch']['id']+'/confirm',
                         json={**P, 'item_ids': [batch['items'][0]['id']]})
    task = result.json()['tasks'][0]['id']
    if mail_first:
        upload_schedule(client, data).raise_for_status()

    def draft():
        assert_unassigned(client.post(URL+'/loading-sheets/draft', json={**P, 'task_id': task}).json())
        return w_draft(client, task)
    doc = draft()
    assert [r['actualFactoryId'] for r in doc['lines']] == [second['id'], first['id']]
    assert doc['header']['transportCompany'] == 'Carrier B'
    for path, key in [('loading-sheets/schedule-lines', 'lines'), ('loading-sheets/product-search', 'items'),
                      ('schedule/rows', 'rows')]:
        params = {'contract_no': 'CT-1', 'product_code': 'A001'} if key == 'rows' else {'q': 'A001'}
        result = client.get(URL+'/'+path, params={**P, **params}).json()
        assert [r['actualFactoryId'] for r in result[key]] == [second['id'], first['id']]
    with Session(engine) as db:
        items, _ = lookup_contract_items(db, 'huaxing', 'CT-1')
        assert [r['factory'] for r in items] == [B['english'], A['english']]
        assert not lookup_contract_items(db, 'huaxing', 'CT-1', booking='OTHER-SO')[0]
        db.scalar(select(ShippingTask).where(ShippingTask.source == 'schedule')).so_number = 'CT-1'
        db.flush()
        assert not lookup_contract_items(db, 'huaxing', 'CT-1', booking='OTHER-SO')[0]
        assert len(lookup_contract_items(db, 'huaxing', 'CT-1', booking=SO)[0]) == 2
    with Session(engine) as db:
        schedule = db.scalar(select(ShippingTask).where(ShippingTask.source == 'schedule'))
        items = json.loads(schedule.items_json)
        items[0]['factory'] = '甲厂'
        schedule.items_json = json.dumps(items)
        db.commit()
    conflict = draft()
    assert not conflict['lines'][0].get('actualFactoryId') and conflict['lines'][0]['factoryReview']
    assert not conflict['header']['transportCompany']
    with Session(engine) as db:
        schedule = db.scalar(select(ShippingTask).where(ShippingTask.source == 'schedule'))
        items = json.loads(schedule.items_json)
        items[0].pop('factory')
        schedule.items_json = json.dumps(items)
        mail = db.get(ShippingMailItem, schedule.mail_item_id)
        mail.items_json = json.dumps(json.loads(mail.items_json)[:1])
        db.commit()
    partial = draft()
    assert partial['lines'][0]['factoryReview'] and partial['lines'][1]['actualFactoryId'] == first['id']
    assert not partial['header']['transportCompany']


def test_readonly_cannot_store_factory_usage_and_mail_carrier_beats_recommendation(factory_client):
    client, engine = factory_client
    second = save(client, B)
    save(client, {**A, 'titles': ['乙厂']}, code=409)
    client.app.dependency_overrides[get_current_user] = lambda: _user('huaxing')
    for module in ['truck', 'bulk-truck', 'supplement', 'zuru']:
        resp = client.post(URL+'/loading-sheets/'+module+'/export', json={**P, 'header': {}, 'lines': [selection(second)]})
        assert resp.status_code == 403
    assert not next(row for row in client.get(BASE, params=P).json() if row['id'] == second['id'])['used']
    mail = ShippingMailItem(id='m', factory_id='huaxing', status='confirmed')
    task = ShippingTask(factory_id='huaxing', mail_item_id=mail.id, so_number=SO)
    header = {'transportCompany': 'Carrier B', 'factoryCarrier': 'Carrier B', 'originPort': '盐田'}
    _mail_header(Mock(get=lambda *_: mail), 'so_dk', header, task, {'so_number': SO, 'transport_company': 'Maersk A/S'})
    assert header['transportCompany'] == 'Maersk A/S' and 'factoryCarrier' not in header


def test_existing_split_schedule_adds_names_without_doubling_then_preserves_retired_alias(factory_client):
    client, engine = factory_client
    first = save(client, A)
    save(client, B)
    for names in [('', ''), ('甲厂', '乙厂'), ('Trading Asia Ltd.', '乙厂')]:
        data = workbook_bytes(['合同号', 'SO#/Reference', '货号', '数量', '厂名'], [
            ['CT-1', SO, 'A001', n, name] for n, name in zip([10, 25], names)
        ])
        upload_schedule(client, data).raise_for_status()
        if names[0] == '甲厂':
            save(client, None, first, 'disable')
    with Session(engine) as db:
        task, = db.scalars(select(ShippingTask))
        assert [(item.get('factory'), item['quantity']) for item in json.loads(task.items_json)] == [
            ('甲厂', 10), ('乙厂', 25)]


def test_added_customer_data_completes_existing_splits_without_changing_totals(factory_client):
    client, engine = factory_client
    save(client, A)
    save(client, {**B, 'customers': [{**A['customers'][0], 'tradingHouse': 'HOUSE B'}]})
    for complete in [False, True]:
        data = workbook_bytes(['合同号', 'SO#/Reference', '货号', '数量', '客户', '洋行', '品牌', '目的国'], [
            ['CT-1', SO, 'A001', n, 'ACME', *([house, 'ROSS', '美国'] if complete else ['', '', ''])]
            for n, house in [(10, 'DK'), (25, 'HOUSE B')]
        ])
        upload_schedule(client, data).raise_for_status()
    with Session(engine) as db:
        task, = db.scalars(select(ShippingTask))
        assert [(item['trading_house'], item['quantity']) for item in json.loads(task.items_json)] == [
            ('DK', 10), ('HOUSE B', 25)]


def test_mail_brand_cannot_override_named_header_on_link(factory_client):
    client, _ = factory_client
    save(client, {**A, 'customers': [{'brand': 'ROSS'}]})
    second = save(client, B)
    data = workbook_bytes(['合同号', 'SO#/Reference', '货号', '数量'], [['CT-1', SO, 'A001', 10]])
    upload_schedule(client, data).raise_for_status()
    booking = build_email(BOOKING_BODY+'\n工厂：乙厂\n', [('packing.xlsx', packing_workbook([
        ['合同号', '货号', '品牌', '数量'], ['CT-1', 'A001', 'ROSS', 10],
    ]))])
    batch = upload(client, 'huaxing', 'booking.eml', booking).json()
    result = client.post(URL+'/mail/batches/'+batch['batch']['id']+'/confirm',
                         json={**P, 'item_ids': [batch['items'][0]['id']]})
    task = result.json()['tasks'][0]['id']
    assert_unassigned(client.post(URL+'/loading-sheets/draft', json={**P, 'task_id': task}).json())
    draft = w_draft(client, task)
    assert draft['header']['transportCompany'] == 'Carrier B'
    assert draft['lines'][0]['actualFactoryId'] == second['id']
