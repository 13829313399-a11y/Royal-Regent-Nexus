"""Mail confirmation and factory schedules are independent by default."""
import json
from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.customer_order_ledger import OrderLedgerLine
from app.models.shipping_mail import ShippingGeneratedDoc, ShippingMailItem, ShippingTask
from app.services import shipping_mail_account_service as accounts
from test_shipping_links import P, SO, URL, excel, link_client, post_mail, trace  # noqa: F401
from test_shipping_mail_api import booking_email
from test_shipping_schedule_file import upload as upload_schedule
from test_shipping_shipments import _dk


@pytest.mark.parametrize('mail_first', [True, False])
@pytest.mark.parametrize('by_so', [True, False])
def test_no_link_for_matching_so_or_cargo_in_either_order(link_client, mail_first, by_so):
    client, engine = link_client
    assert not settings.shipping_mail_schedule_linking_enabled
    sheet = excel(so=SO if by_so else '')
    if not mail_first:
        schedule, = upload_schedule(client, sheet).json()['task_ids']
    mid, task = post_mail(client, contract_no='CT-01', product_code='A001', po_no='PO-42')
    if mail_first:
        schedule, = upload_schedule(client, sheet).json()['task_ids']
    assert task != schedule
    assert not upload_schedule(client, sheet).json().get('matched')
    assert client.get(URL + '/links/issues', params=P).json() == {'issues': []}
    mail = trace(client, 'mail', mid)
    assert mail['state'] == 'independent' and not mail['schedules'] and not mail['retryId']
    assert not trace(client, 'schedule', schedule)['mails']
    for extra in ({}, {'item_id': mid}, {'item_id': mid, 'schedule_id': schedule, 'revision': 'old'}):
        assert client.post(URL + '/links/rematch', json={**P, **extra}).status_code == 409
    with Session(engine) as db:
        assert db.get(ShippingTask, schedule).mail_item_id is None
        assert not db.get(ShippingTask, schedule).container_type
        assert db.get(ShippingTask, task).source == 'mail'
        assert db.get(ShippingTask, task).mail_item_id == mid
        assert json.loads(db.get(ShippingMailItem, mid).task_ids_json) == [task]
    assert client.post(URL + '/loading-sheets/draft', json={**P, 'task_id': task}).status_code == 200


def test_imap_does_not_take_factory_schedule_and_mail_duplicates_still_share_mail_task(link_client, monkeypatch):
    client, engine = link_client
    schedule, = upload_schedule(client, excel()).json()['task_ids']
    monkeypatch.setattr(accounts, 'encrypt_password', lambda value: 'x')
    monkeypatch.setattr(accounts, 'decrypt_password', lambda value: 'x')
    monkeypatch.setattr(accounts, 'fetch_recent', lambda *a, **k: [('1', 'auto.eml', booking_email())])
    client.put(URL + '/mail/account', json={**P, 'username': 'test@example.com', 'password': 'x',
                                           'host': 'imap.example.com'}).raise_for_status()
    sync = client.post(URL + '/mail/account/sync', json=P).json()['run']
    assert sync['confirmed'] == 1 and '关联' not in sync['message']
    second, task = post_mail(client, '同票转发')
    assert task != schedule
    with Session(engine) as db:
        assert db.get(ShippingTask, schedule).mail_item_id is None
        only, = db.scalars(select(ShippingTask).where(ShippingTask.source == 'mail'))
        assert only.id == task and only.mail_item_id != second
    assert not trace(client, 'mail', second)['schedules']


@pytest.mark.parametrize('key', ['shipment_id', 'other_reference_2', 'delivery_reference', 'delivery_customer'])
def test_separate_references_prevent_reusing_a_different_mail_task(key):
    from app.services.shipping_links import _can_share_fields

    def notice(value):
        return ShippingMailItem(fields_json=json.dumps({'so_number': SO, key: value}),
                                items_json='[]', warnings_json='[]')

    assert _can_share_fields(notice('10001'), notice('10001'))
    assert not _can_share_fields(notice('10001'), notice('10002'))


def test_ledger_import_does_not_backfill_mail(link_client):
    client, engine = link_client
    mid, _ = post_mail(client)
    with Session(engine) as db:
        db.add(OrderLedgerLine(id='line', factory_id='huaxing', customer_code='A', customer_name='客户',
                               identity_key='key', reference_no=SO, product_no='001', quantity=10,
                               shipped_quantity=0, status='active', version=1, revision=1,
                               data={'requested_ship_date': date.today().isoformat(), 'contract_no': 'CT-1'},
                               created_at='2026-01-01', updated_at='2026-01-01'))
        db.commit()
    result = client.post(URL + '/schedule-import', params=P).json()
    assert result['created'] == 1 and result['matched'] == 0
    assert not trace(client, 'mail', mid)['schedules']
    with Session(engine) as db:
        factory_task, = db.scalars(select(ShippingTask).where(ShippingTask.source == 'schedule'))
        assert factory_task.mail_item_id is None


@pytest.mark.parametrize('mail_first', [True, False])
def test_existing_link_and_shipped_document_survive_new_same_so_mail(link_client, monkeypatch, mail_first):
    client, engine = link_client
    # Produce both historical storage shapes with the original workflow.
    with monkeypatch.context() as legacy:
        legacy.setattr(settings, 'shipping_mail_schedule_linking_enabled', True)
        if not mail_first:
            schedule, = upload_schedule(client, excel()).json()['task_ids']
        mid, origin = post_mail(client)
        if mail_first:
            schedule, = upload_schedule(client, excel()).json()['task_ids']
        with Session(engine) as db:
            doc = _dk('saved', origin)
            doc.header_json = json.dumps({'soNo': SO})
            db.add(doc)
            db.commit()
        shipment, = client.get(URL + '/shipments', params=P).json()['shipments']
        version = {'module': 'so_dk', 'revision': shipment['revision']}
        client.post(URL + '/shipments/saved/confirm', json={**P, **version}).raise_for_status()
        original = trace(client, 'shipment', 'saved', **version)
        assert original['state'] == 'matched'
    incoming, task = post_mail(client, '新邮件，同一 SO')
    assert task not in (origin, schedule)
    assert trace(client, 'mail', incoming)['state'] == 'independent'
    assert trace(client, 'shipment', 'saved', **version) == original
    assert trace(client, 'mail', mid)['schedules'][0]['id'] == schedule
    assert client.get(URL + '/shipments', params=P).json()['shipments'][0]['status'] == 'shipped'
    with Session(engine) as db:
        assert db.get(ShippingTask, schedule).mail_item_id == mid
        assert db.get(ShippingGeneratedDoc, 'saved').task_id == origin
        assert json.loads(db.get(ShippingMailItem, incoming).task_ids_json) == [task]
