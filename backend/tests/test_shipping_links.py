"""Real router with isolated SQLite and synthetic mail, schedule and dispatch data."""
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date
from threading import Barrier

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.api.shipping_mail import router
from app.core.config import settings
from app.db import get_db
from app.models.customer_order_ledger import OrderLedgerLine
from app.models.shipping_mail import (
    ShippingGeneratedDoc, ShippingMailAccount, ShippingMailBatch, ShippingMailItem, ShippingMailSyncRun,
    ShippingDkDailyNumber, ShippingLoadingSheet,
    ShippingShipmentConfirmation, ShippingShipmentExclusion, ShippingTask,
)
from app.services import shipping_mail_account_service as accounts
from app.services.auth import AuthGrantContext, AuthOverrideContext, get_current_user
from app.services.shipping_mail_service import _new_task
from test_shipping_mail_api import booking_email, upload
from test_shipping_schedule_file import upload as upload_schedule, workbook_bytes
from test_shipping_shipments import _dk, _exported_sheet, _user

P = {'factory_id': 'huaxing'}
URL = '/api/shipping'
SO = '700149016'


# Exercise the historical write paths explicitly. The shared client itself uses
# the application default so other tests can verify independent mail and schedules.
pytestmark = pytest.mark.usefixtures('legacy_linking')


@pytest.fixture
def legacy_linking(monkeypatch):
    monkeypatch.setattr(settings, 'shipping_mail_schedule_linking_enabled', True)


@pytest.fixture
def link_client(tmp_path):
    engine = create_engine('sqlite:///' + (tmp_path / 'link.db').as_posix())
    for model in (ShippingGeneratedDoc, ShippingMailBatch, ShippingMailItem, ShippingTask, ShippingShipmentConfirmation,
                  ShippingMailAccount, ShippingMailSyncRun, OrderLedgerLine, ShippingDkDailyNumber, ShippingLoadingSheet,
                  ShippingShipmentExclusion):
        model.__table__.create(engine)
    permissions = frozenset({'shipping:' + action for action in ('read', 'write', 'import', 'confirm')})
    user = replace(_user('huaxing'), permissions=permissions,
                   grants=(AuthGrantContext('shipping', '船务', 'huaxing', '*', permissions),))

    def session():
        with Session(engine, autoflush=False, expire_on_commit=False) as db:
            yield db

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = session
    app.dependency_overrides[get_current_user] = lambda: user
    with TestClient(app) as client:
        yield client, engine
    engine.dispose()


def post_mail(client, subject='预订', **overrides):
    batch = upload(client, 'huaxing', 'booking.eml', booking_email(subject=subject)).json()
    item = batch['items'][0]
    result = client.post(f"{URL}/mail/batches/{batch['batch']['id']}/confirm",
                         json={**P, 'item_ids': [item['id']], 'fields': overrides})
    assert result.status_code == 200, result.text
    return item['id'], result.json()['tasks'][0]['id']


def excel(so=SO, days=('2026-12-14',)):
    return workbook_bytes(['合同号', 'SO#/Reference', '货号', '数量', '客要求走货期', '客名', 'P/O#:'], [
        ['CT-01', so, 'A001', 123, date.fromisoformat(day), '测试客户', 'PO-42'] for day in days
    ])


def trace(client, kind, key, **params):
    response = client.get(f'{URL}/links/{kind}/{key}', params={**P, **params})
    assert response.status_code == 200, response.text
    return response.json()


def issue_selection(client):
    rows = client.get(URL + '/links/issues', params=P).json()['issues']
    return {row['id']: {'id': row['id'], 'revision': row['revision']} for row in rows}


def dismiss(client, *items, factory='huaxing'):
    return client.post(URL + '/links/issues/dismiss', json={'factory_id': factory, 'items': items})


def test_same_booking_only_shares_matching_terminal_details():
    from app.services.shipping_links import _can_share_fields

    def item(**fields):
        return ShippingMailItem(fields_json=json.dumps(dict(so_number=SO, port='蛇口', terminal='妈湾集装箱码头', **fields)),
                                items_json='[]', warnings_json='[]')

    original = item(empty_pickup='甲堆场')
    assert _can_share_fields(original, item(empty_pickup='甲堆场'))
    assert not _can_share_fields(original, item(empty_pickup='乙堆场'))
    assert not _can_share_fields(original, item())
    assert not _can_share_fields(item(), item(terminal_address='临海大道'))


def test_dismiss_only_snapshot_keeps_mail_trace_and_late_automatic_matching(link_client):
    client, engine = link_client
    mid, origin = post_mail(client)
    with Session(engine) as db:
        original = db.get(ShippingMailItem, mid)
        history = json.loads(original.trace_json)
        batch = original.batch_id
        doc = _dk('saved', origin)
        doc.header_json = json.dumps({'soNo': SO})
        db.add(doc)
        db.commit()
    before = trace(client, 'mail', mid)
    chosen = issue_selection(client)[mid]
    other, _ = post_mail(client, '新邮件', so_number='OTHER')
    assert dismiss(client, chosen).json() == {'deleted': 1}
    assert set(issue_selection(client)) == {other}
    assert dismiss(client, chosen).status_code == 409
    assert trace(client, 'mail', mid) == before
    with Session(engine) as db:
        stored = db.get(ShippingMailItem, mid)
        assert stored.status == 'confirmed' and stored.batch_id == batch
        assert json.loads(stored.task_ids_json) == [origin]
        saved = json.loads(stored.trace_json)
        assert saved[:-1] == history
        assert saved[-1]['result']['actor'] == 'reader' and saved[-1]['result']['at']
        assert db.get(ShippingTask, origin).mail_item_id == mid
        assert db.get(ShippingGeneratedDoc, 'saved').task_id == origin
    assert upload_schedule(client, excel()).json()['matched'] == 1
    assert trace(client, 'mail', mid)['state'] == 'matched'
    assert set(issue_selection(client)) == {other}


def test_dismiss_same_so_separately_and_changed_problem_returns(link_client):
    client, engine = link_client
    first, _ = post_mail(client)
    second, task = post_mail(client, '改订', voyage_no='NEW')
    initial = issue_selection(client)
    assert set(initial) == {first, second}
    assert dismiss(client, initial[first]).json() == {'deleted': 1}
    assert set(issue_selection(client)) == {second}
    with Session(engine) as db:
        db.delete(db.get(ShippingTask, task))
        db.commit()
    current = issue_selection(client)
    assert set(current) == {first, second}
    assert trace(client, 'mail', second)['state'] == 'missing'
    assert dismiss(client, current[first], initial[second]).status_code == 409
    assert issue_selection(client) == current
    assert dismiss(client, *current.values()).json() == {'deleted': 2}
    assert not issue_selection(client)


def test_dismiss_requires_factory_write_and_current_explicit_selection(link_client):
    client, engine = link_client
    mid, _ = post_mail(client)
    row = issue_selection(client)[mid]
    assert dismiss(client).status_code == 422
    assert dismiss(client, row, row).status_code == 422
    assert dismiss(client, row, factory='huadeng').status_code == 403
    assert dismiss(client, row, {**row, 'id': 'unknown'}).status_code == 409
    assert mid in issue_selection(client)
    writer = _user('huaxing', write=True)
    deny = AuthOverrideContext('deny', 'shipping:write', 'deny', 'huaxing', '*')
    for actor in (_user('huaxing'), _user('huadeng', write=True), replace(writer, overrides=(deny,))):
        client.app.dependency_overrides[get_current_user] = lambda: actor
        assert dismiss(client, row).status_code == 403
    client.app.dependency_overrides[get_current_user] = lambda: _user('huadeng', write=True)
    assert dismiss(client, row, factory='huadeng').status_code == 409
    client.app.dependency_overrides[get_current_user] = lambda: writer
    assert issue_selection(client) == {mid: row}


def test_dismissing_linked_conflict_keeps_safety_checks_and_notice_tracks_business_changes(link_client):
    client, engine = link_client
    mid, task = post_mail(client, contract_no='CT-01', product_code='A001')
    schedule, = upload_schedule(client, excel()).json()['task_ids']
    with Session(engine) as db:
        db.get(ShippingTask, schedule).items_json = '[{"contract_no":"WRONG"}]'
        db.commit()
    before = trace(client, 'mail', mid)
    assert before['state'] == 'conflict' and before['schedules'][0]['linked']
    row = issue_selection(client)[mid]
    assert dismiss(client, row).json() == {'deleted': 1}
    assert trace(client, 'mail', mid) == before
    assert client.post(URL + '/loading-sheets/draft', json={**P, 'task_id': task}).status_code == 409
    with Session(engine) as db:
        db.get(ShippingTask, schedule).updated_at = '2026-12-31'
        db.commit()
    assert not issue_selection(client)
    with Session(engine) as db:
        db.get(ShippingTask, schedule).items_json = '[{"contract_no":"OTHER"}]'
        db.commit()
    assert issue_selection(client)[mid] != row


def test_new_document_changes_candidate_availability_and_invalidates_dismissal(link_client):
    client, engine = link_client
    first, second = upload_schedule(client, excel(days=('2026-12-10', '2026-12-22'))).json()['task_ids']
    mid, _ = post_mail(client)
    row = issue_selection(client)[mid]
    with Session(engine) as db:
        db.add(_dk('reserved-1', first))
        db.commit()
    assert dismiss(client, row).status_code == 409
    changed = issue_selection(client)[mid]
    assert changed != row
    assert dismiss(client, changed).json() == {'deleted': 1}
    assert not issue_selection(client)
    with Session(engine) as db:
        db.add(_dk('reserved-2', second))
        db.commit()
    assert mid in issue_selection(client)
    assert not any(r['available'] for r in trace(client, 'mail', mid)['schedules'])


def test_concurrent_dismiss_only_saves_one_audit_entry(link_client):
    client, engine = link_client
    mid, _ = post_mail(client)
    row = issue_selection(client)[mid]
    barrier = Barrier(2)

    def submit():
        barrier.wait(5)
        return dismiss(client, row).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: submit(), range(2))) == [200, 409]
    with Session(engine) as db:
        entries = json.loads(db.get(ShippingMailItem, mid).trace_json)
        assert sum(e.get('rule_id') == 'SHIP-LINK-DISMISS' for e in entries) == 1


def test_mail_first_automatic_late_binding_keeps_dispatch_identity_and_receipt(link_client):
    client, engine = link_client
    mid, origin = post_mail(client)
    assert trace(client, 'mail', mid)['state'] == 'waiting'
    assert client.get(URL+'/links/issues', params=P).json()['issues'][0]['id'] == mid
    with Session(engine) as db:
        doc = _dk('saved', origin)
        doc.header_json = json.dumps({'soNo': SO})
        db.add(doc)
        db.commit()
    shipment, = client.get(URL+'/shipments', params=P).json()['shipments']
    version = {'module': 'so_dk', 'revision': shipment['revision']}
    assert client.post(URL+'/shipments/saved/confirm', json={**P, **version}).status_code == 200
    result = upload_schedule(client, excel()).json()
    assert result['matched'] == 1
    schedule, = result['task_ids']
    assert upload_schedule(client, excel()).json().get('matched', 0) == 0
    assert client.post(URL+'/links/rematch', json=P).json()['matched'] == 0
    assert client.get(URL+'/links/issues', params=P).json()['issues'] == []
    rows = client.get(URL+'/schedule/rows', params=P).json()
    assert rows['tasks'] == 1 and [r['task_id'] for r in rows['rows']] == [schedule]
    for kind, key, kwargs in [('mail', mid, {}), ('schedule', schedule, {}), ('shipment', 'saved', version)]:
        data = trace(client, kind, key, **kwargs)
        assert data['state'] == 'matched'
        assert [m['id'] for m in data['mails']] == [mid]
        assert data['schedules'][0]['id'] == schedule and data['schedules'][0]['linked']
        assert data['schedules'][0]['lines'][0]['code'] == 'A001'
        assert data['shipments'][0]['id'] == 'saved'
    saved, = client.get(URL+'/shipments', params=P).json()['shipments']
    assert saved['status'] == 'shipped' and saved['revision'] == shipment['revision']
    assert client.get(URL+'/links/shipment/saved', params={**P, **version, 'revision': '0'*64}).status_code == 409
    with Session(engine) as db:
        assert db.get(ShippingGeneratedDoc, 'saved').task_id == origin
        assert db.get(ShippingTask, schedule).status == db.get(ShippingTask, origin).status == 'review'
        assert json.loads(db.get(ShippingMailItem, mid).task_ids_json) == [origin, schedule]
    draft = client.post(URL+'/loading-sheets/draft', json={**P, 'task_id': origin})
    assert draft.status_code == 200, draft.text
    assert draft.json()['lines'][0]['quantity'] == 123


def test_schedule_first_shared_imap_manual_and_duplicate_attachments(link_client, monkeypatch):
    client, engine = link_client
    schedule, = upload_schedule(client, excel()).json()['task_ids']
    monkeypatch.setattr(accounts, 'encrypt_password', lambda value: 'x')
    monkeypatch.setattr(accounts, 'decrypt_password', lambda value: 'x')
    monkeypatch.setattr(accounts, 'fetch_recent', lambda *a, **k: [('1', 'auto.eml', booking_email())])
    assert client.put(URL+'/mail/account', json={**P, 'username': 'test@example.com', 'password': 'x',
                                                 'host': 'imap.example.com'}).status_code == 200
    response = client.post(URL+'/mail/account/sync', json=P).json()
    assert response['run']['status'] == 'ok', response
    assert response['run']['confirmed'] == 1
    assert client.post(URL+'/mail/account/sync', json=P).json()['run']['confirmed'] == 0
    second, task_id = post_mail(client, '同票转发')
    assert task_id == schedule
    assert trace(client, 'mail', second)['state'] == 'matched'
    assert len(trace(client, 'schedule', schedule)['mails']) == 2
    with Session(engine) as db:
        only, = db.scalars(select(ShippingTask)).all()
        assert only.id == schedule and only.mail_item_id != second
        assert json.loads(only.items_json)[0]['quantity'] == 123
        assert db.scalar(select(ShippingMailBatch).where(ShippingMailBatch.source == 'imap')).status == 'confirmed'


def test_repeated_mail_with_inferred_cargo_after_schedule_keeps_original_link(link_client):
    client, engine = link_client
    mid, origin = post_mail(client, contract_no='CT-01')
    schedule, = upload_schedule(client, excel()).json()['task_ids']
    batch = upload(client, 'huaxing', 'copy.eml', booking_email(subject='再次转发')).json()
    other = batch['items'][0]['id']
    with Session(engine) as db:
        mail = db.get(ShippingMailItem, other)
        mail.fields_json = db.get(ShippingMailItem, mid).fields_json
        mail.items_json = db.get(ShippingTask, schedule).items_json
        mail.warnings_json = json.dumps(['已按合同号 CT-01 从工厂排期带出 1 行货物明细'])
        db.commit()
    reply = client.post(URL+'/mail/batches/'+batch['batch']['id']+'/confirm', json={**P, 'item_ids': [other]})
    assert reply.json()['tasks'][0]['id'] == origin
    assert {m['id'] for m in trace(client, 'schedule', schedule)['mails']} == {mid, other}
    assert client.get(URL+'/links/issues', params=P).json()['issues'] == []


def test_ambiguous_requires_explicit_choice_no_overwrite_and_factory_authorization(link_client):
    client, engine = link_client
    schedules = upload_schedule(client, excel(days=('2026-12-10', '2026-12-22'))).json()['task_ids']
    mid, origin = post_mail(client)
    assert origin not in schedules
    data = trace(client, 'mail', mid)
    assert data['state'] == 'ambiguous' and len(data['schedules']) == 2
    assert client.post(URL+'/links/rematch', json=P).json() == {'matched': 0}
    with Session(engine) as db:
        foreign = _new_task(factory_id='huadeng', fields={'so_number': SO}, source='schedule', items=[], planned=None)
        db.add(foreign)
        db.commit()
        fid = foreign.id
    revision = next(row['revision'] for row in data['schedules'] if row['id'] == schedules[1])
    request = {**P, 'item_id': mid, 'schedule_id': schedules[1], 'revision': revision}
    assert client.post(URL+'/links/rematch', json={**request, 'revision': 'expired'}).status_code == 409
    assert client.post(URL+'/links/rematch', json={**request, 'schedule_id': fid}).status_code == 409
    assert client.get(URL+'/links/schedule/'+fid, params=P).status_code == 404
    assert client.get(URL+'/links/mail/'+mid, params={'factory_id': 'huadeng'}).status_code == 403
    assert client.post(URL+'/links/rematch', json=request).json()['matched'] == 1
    assert client.post(URL+'/links/rematch', json={**request, 'schedule_id': schedules[0]}).status_code == 409
    assert trace(client, 'mail', mid)['schedules'][0]['id'] == schedules[1]
    client.app.dependency_overrides[get_current_user] = lambda: _user('huaxing')
    assert client.post(URL+'/links/rematch', json=P).status_code == 403
    assert client.get(URL+'/links/issues', params={'factory_id': 'huadeng'}).status_code == 403


def test_ledger_after_mail_and_new_so_conflict_does_not_repoint_original(link_client):
    client, engine = link_client
    mid, _ = post_mail(client)
    with Session(engine) as db:
        db.add(OrderLedgerLine(id='L', factory_id='huaxing', customer_code='A', customer_name='客户',
                               identity_key='key', reference_no=SO, product_no='001', quantity=10,
                               shipped_quantity=0, status='active', version=1, revision=1,
                               data={'requested_ship_date': date.today().isoformat(), 'contract_no': 'CT-1'},
                               created_at='2026-01-01', updated_at='2026-01-01'))
        db.commit()
    assert client.post(URL+'/schedule-import', params=P).json()['matched'] == 1
    other, _ = post_mail(client, '改订', voyage_no='DIFFERENT')
    assert trace(client, 'mail', other)['state'] == 'conflict'
    assert trace(client, 'mail', mid)['state'] == 'matched'


def test_competing_bookings_same_batch_leave_schedule_unclaimed(link_client):
    client, engine = link_client
    schedule, = upload_schedule(client, excel(so='')).json()['task_ids']
    batch = client.post(URL+'/mail/batches', data=P, files=[
        ('files', ('one.eml', booking_email(subject='one'), 'message/rfc822')),
        ('files', ('two.eml', booking_email(subject='two'), 'message/rfc822')),
    ]).json()
    ids = [item['id'] for item in batch['items']]
    with Session(engine) as db:
        for i, key in enumerate(ids):
            item = db.get(ShippingMailItem, key)
            item.fields_json = json.dumps({'so_number': f'B-{i}', 'contract_no': 'CT-01',
                                           'po_no': 'PO-42', 'ship_date': '2026-12-14'})
        db.commit()
    result = client.post(URL+'/mail/batches/'+batch['batch']['id']+'/confirm', json={**P, 'item_ids': ids})
    assert result.status_code == 200, result.text
    assert {trace(client, 'mail', mid)['state'] for mid in ids} == {'conflict'}
    with Session(engine) as db:
        assert db.get(ShippingTask, schedule).mail_item_id is None


@pytest.mark.parametrize('mail_first', [True, False])
def test_conflicting_reimport_blocks_draft_and_cancellation_blocks_receipt(link_client, mail_first):
    client, engine = link_client
    if not mail_first:
        schedule, = upload_schedule(client, excel()).json()['task_ids']
    mid, task = post_mail(client, contract_no='CT-01', product_code='A001')
    if mail_first:
        schedule, = upload_schedule(client, excel()).json()['task_ids']
    with Session(engine) as db:
        doc = _dk('doc', task)
        doc.header_json = json.dumps({'soNo': SO})
        db.add(doc)
        db.get(ShippingTask, schedule).items_json = '[{"contract_no":"OTHER","product_code":"X"}]'
        db.commit()
    assert trace(client, 'mail', mid)['state'] == 'conflict'
    assert client.post(URL+'/loading-sheets/draft', json={**P, 'task_id': task}).status_code == 409
    assert client.post(URL+'/tasks/'+schedule+'/status', json={**P, 'status': 'cancelled'}).status_code == 200
    row, = client.get(URL+'/shipments', params=P).json()['shipments']
    assert row['status'] == 'cancelled'
    assert client.post(URL+'/shipments/doc/confirm',
                       json={**P, 'module': 'so_dk', 'revision': row['revision']}).status_code == 409


def test_stale_mail_forward_pointer_cannot_claim_a_reassigned_task(link_client):
    client, engine = link_client
    old, previous = post_mail(client, '旧订舱号')
    current, active = post_mail(client, '新订舱号', so_number='NEW-BN')
    with Session(engine) as db:
        db.delete(db.get(ShippingTask, previous))
        old_mail = db.get(ShippingMailItem, old)
        batch = old_mail.batch_id
        old_mail.task_ids_json = json.dumps([active])
        db.add(_dk('new-doc', active))
        db.commit()
    former = trace(client, 'mail', old)
    assert former['state'] == 'missing' and not former['shipments']
    assert [m['id'] for m in trace(client, 'mail', current)['mails']] == [current]
    assert not client.get(URL+'/mail/batches/'+batch, params=P).json()['items'][0]['task_ids']
    assert old in {issue['id'] for issue in client.get(URL+'/links/issues', params=P).json()['issues']}
    assert client.post(URL+'/links/rematch', json=P).json()['matched'] == 0


def test_pair_matching_no_cross_row_guess_no_reference_as_so_or_partial_match(link_client):
    client, engine = link_client
    with Session(engine) as db:
        row = _new_task(factory_id='huaxing', fields={'so_number': 'CT-1'}, source='schedule', planned=None,
                        items=[{'contract_no': 'CT-1', 'product_code': 'X1', 'customer_po': 'P'},
                               {'contract_no': 'CT-2', 'product_code': 'X2', 'customer_po': 'Q'}])
        db.add(row)
        db.commit()
        schedule = row.id
    mid, task = post_mail(client, '错行', contract_no='CT-1', product_code='X2')
    assert task != schedule and trace(client, 'mail', mid)['state'] == 'waiting'
    mid, task = post_mail(client, '准确', so_number='SO-2', contract_no='ct-1', product_code='X1', po_no='P')
    assert task == schedule
    assert trace(client, 'schedule', schedule)['mails'][0]['id'] == mid


def test_register_trace_distinguishes_identical_ids_and_follows_list_exclusions(link_client):
    client, engine = link_client
    with Session(engine) as db:
        db.add_all([_dk('reused'), _exported_sheet('reused')])
        db.commit()
    rows = client.get(URL+'/shipments', params=P).json()['shipments']
    assert len(rows) == 2
    version = next(row for row in rows if row['module'] == 'loading')
    args = dict(revision=version['revision'], module='loading')
    result = trace(client, 'shipment', 'reused', **args)
    assert [r['module'] for r in result['shipments']] == ['loading']
    assert client.post(URL+'/shipments/remove', json={**P, 'items': [{'id': 'reused', **args}]}).status_code == 200
    assert client.get(URL+'/links/shipment/reused', params={**P, **args}).status_code == 404


def test_independent_document_only_lists_same_so_as_reference(link_client):
    client, engine = link_client
    post_mail(client)
    with Session(engine) as db:
        doc = _dk('standalone')
        doc.header_json = json.dumps({'soNo': SO})
        db.add(doc)
        db.commit()
    shipment, = client.get(URL+'/shipments', params=P).json()['shipments']
    result = trace(client, 'shipment', 'standalone', revision=shipment['revision'], module='so_dk')
    assert not result['mails'] and not result['schedules']
    assert result['references'][0]['mails'][0]['so'] == SO


def test_two_rematches_serialize_and_preserve_manual_values(link_client):
    client, engine = link_client
    mid, _ = post_mail(client, transport_company='Test')
    with Session(engine) as db:
        row = _new_task(factory_id='huaxing', fields={'so_number': SO, 'port': '南沙'}, source='schedule',
                        planned=date(2026, 11, 11), items=[])
        row.source_group_key = 'manual-key'
        db.add(row)
        db.commit()
    barrier = Barrier(2)

    def match():
        barrier.wait(5)
        return client.post(URL+'/links/rematch', json={**P, 'item_id': mid}).json()['matched']
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: match(), range(2))) == [0, 1]
    result = trace(client, 'mail', mid)
    assert result['schedules'][0]['port'] == '南沙' and result['schedules'][0]['plannedDate'] == '2026-11-11'


def test_w217_export_and_supplement_resolve_the_verified_mail_not_other_so(link_client, monkeypatch):
    from app.services import shipping_w217
    client, engine = link_client
    monkeypatch.setattr(shipping_w217, 'render_workbook', lambda *args, **kwargs: b'test')
    mid, origin = post_mail(client)
    upload_schedule(client, excel())
    export = URL+'/loading-sheets/w217/export'
    body = {**P, 'sourceTaskId': origin, 'header': {'truckHead': 'W 217 车', 'soNo': SO},
            'lines': [{'contract': 'CT-01', 'filingCode': 'A001', 'so': SO}]}
    assert client.post(export, json={**body, 'sourceTaskId': 'missing'}).status_code == 409
    assert client.post(export, json=body).status_code == 200
    with Session(engine) as db:
        w, = db.scalars(select(ShippingGeneratedDoc))
        assert json.loads(w.header_json)['sourceTaskId'] == origin
        supplement = _dk('supp', w.id)
        supplement.module = 'supplement'
        supplement.header_json = '{}'
        supplement.lines_json = json.dumps([{'booking': SO, 'salesConf': 'CT-01', 'itemNo': 'A001'}])
        db.add(supplement)
        db.commit()
    assert len(trace(client, 'mail', mid)['shipments']) == 2
    for sheet in client.get(URL+'/shipments', params=P).json()['shipments']:
        data = trace(client, 'shipment', sheet['id'], revision=sheet['revision'], module=sheet['module'])
        assert data['state'] == 'matched' and data['mails'][0]['id'] == mid
    assert client.post(export, json={**body, 'header': {'soNo': 'OTHER'}, 'lines': []}).status_code == 200
    assert len(trace(client, 'mail', mid)['shipments']) == 2


def test_deleting_paired_mail_does_not_resurrect_a_duplicate_schedule(link_client):
    client, engine = link_client
    mid, origin = post_mail(client)
    upload_schedule(client, excel())
    data = trace(client, 'mail', mid)
    batch = data['mails'][0]['batchId']
    assert client.delete(f'{URL}/mail/batches/{batch}', params=P).status_code == 200
    rows = client.get(URL+'/schedule/rows', params=P).json()
    assert rows['tasks'] == 1 and rows['rows'][0]['task_id'] != origin
    assert client.get(f'{URL}/links/mail/{mid}', params=P).status_code == 404


def test_reimport_only_matches_touched_schedules_and_keeps_cargo_numbers_intact(link_client):
    client, engine = link_client
    mid, _ = post_mail(client)
    with Session(engine) as db:
        schedule = _new_task(factory_id='huaxing', fields={'so_number': SO}, source='schedule', planned=None, items=[])
        db.add(schedule)
        db.commit()
    assert 'matched' not in upload_schedule(client, excel(so='OTHER')).json()
    assert trace(client, 'mail', mid)['state'] == 'ready'
    assert client.post(URL+'/links/rematch', json=P).json()['matched'] == 1
    assert trace(client, 'mail', mid)['state'] == 'matched'
