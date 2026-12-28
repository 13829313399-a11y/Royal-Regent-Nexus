from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from test_shipping_mail_api import booking_email
from test_identity_changes import client  # noqa: F401 - shared authenticated TestClient fixture


def manual_operator():
    from app.services.auth import AuthContext, AuthGrantContext
    permissions = frozenset({'shipping:read', 'shipping:import'})
    return AuthContext(
        id='operator', username='tester', display_name='测试员', roles=('船务',), role_codes=('shipping',),
        permissions=permissions, factory_scopes=('huaxing',), department_scopes=('pmc-warehouse',),
        grants=(AuthGrantContext('shipping', '船务', 'huaxing', 'pmc-warehouse', permissions),),
    )


def test_mail_account_can_sync_manually_with_auto_sync_disabled(client, monkeypatch):  # noqa: F811
    from app.db import SessionLocal
    from app.models.shipping_mail import ShippingMailSyncRun
    from app.services import shipping_mail_account_service as accounts

    monkeypatch.setattr(accounts, 'encrypt_password', lambda password: f'enc:{password}')
    monkeypatch.setattr(accounts, 'decrypt_password', lambda value: value.removeprefix('enc:'))
    monkeypatch.setattr(accounts, 'test_connection', lambda *args, **kwargs: None)

    saved = client.put('/api/shipping/mail/account', json={
        'factory_id': 'huaxing', 'host': 'imap.example.com', 'port': 993,
        'username': 'shipping@example.com', 'password': 'secret', 'use_ssl': True,
        'folder': 'INBOX', 'enabled': False,
    })
    assert saved.status_code == 200, saved.text
    account = saved.json()['account']
    assert account['configured'] is True
    assert account['has_password'] is True
    assert account['enabled'] is False
    assert 'password' not in account

    fetched = client.get('/api/shipping/mail/account', params={'factory_id': 'huaxing'})
    assert fetched.status_code == 200
    assert fetched.json()['account']['username'] == 'shipping@example.com'

    tested = client.post('/api/shipping/mail/account/test', json={'factory_id': 'huaxing'})
    assert tested.status_code == 200, tested.text
    assert tested.json()['ok'] is True

    def fetch_recent(*args, **kwargs):
        with SessionLocal() as overlapping_db, pytest.raises(HTTPException) as overlapping:
            accounts.sync_account(overlapping_db, 'huaxing', user=manual_operator())
        assert overlapping.value.status_code == 409
        assert '正在同步' in overlapping.value.detail
        active = client.get('/api/shipping/mail/account/runs', params={'factory_id': 'huaxing'}).json()['runs']
        assert [run['status'] for run in active] == ['running']
        return [('10', 'mail-10.eml', booking_email())]

    monkeypatch.setattr(accounts, 'fetch_recent', fetch_recent)
    with SessionLocal() as db, pytest.raises(HTTPException) as disabled:
        accounts.sync_account(db, 'huaxing', trigger='weekly')
    assert disabled.value.status_code == 409

    request_id = '0123456789abcdef0123456789abcdef'
    payload = {'factory_id': 'huaxing', 'request_id': request_id}
    synced = client.post('/api/shipping/mail/account/sync', json=payload)
    assert synced.status_code == 200, synced.text
    run = synced.json()['run']
    assert run['id'] == f'mailrun-huaxing-{request_id}'
    assert run['status'] == 'ok'
    assert run['fetched'] == 1
    assert run['imported'] == 1
    assert run['confirmed'] == 1
    assert run['trigger'] == 'manual'
    assert client.get('/api/shipping/mail/account', params={'factory_id': 'huaxing'}).json()['account']['enabled'] is False

    repeated = client.post('/api/shipping/mail/account/sync', json=payload)
    assert repeated.status_code == 200
    assert repeated.json()['run'] == run

    tasks = client.get('/api/shipping/tasks', params={'factory_id': 'huaxing'})
    assert tasks.status_code == 200
    assert tasks.json()['tasks'][0]['so_number'] == '700149016'

    batches = client.get('/api/shipping/mail/batches', params={'factory_id': 'huaxing'}).json()['batches']
    assert any(batch['source'] == 'imap' for batch in batches)

    runs = client.get('/api/shipping/mail/account/runs', params={'factory_id': 'huaxing'})
    assert runs.status_code == 200
    assert runs.json()['runs'][0]['imported'] == 1
    assert len(runs.json()['runs']) == 1

    with SessionLocal() as db:
        db.add(ShippingMailSyncRun(id='interrupted', factory_id='huaxing', trigger='manual', status='running', started_at='2020-01-01T00:00:00'))
        db.commit()
    runs = client.get('/api/shipping/mail/account/runs', params={'factory_id': 'huaxing'}).json()['runs']
    interrupted = next(run for run in runs if run['id'] == 'interrupted')
    assert interrupted['status'] == 'error'
    assert '同步已中断' in interrupted['message']


@pytest.mark.parametrize(('trigger', 'enabled', 'credential', 'detail'), [
    ('weekly', False, 'configured', '该厂区邮箱已停用'),
    ('weekly', True, '', '请先保存并连接该厂区邮箱'),
    ('manual', False, '', '请先保存并连接该厂区邮箱'),
    ('manual', True, '', '请先保存并连接该厂区邮箱'),
])
def test_sync_rejects_before_creating_run(monkeypatch, trigger, enabled, credential, detail):
    from app.services import shipping_mail_account_service as accounts

    account = SimpleNamespace(enabled=enabled, password_enc=credential)
    monkeypatch.setattr(accounts, 'get_account', lambda db, factory_id: account)
    with pytest.raises(HTTPException) as error:
        accounts.sync_account(None, 'huaxing', trigger=trigger, user=manual_operator() if trigger == 'manual' else None)
    assert (error.value.status_code, error.value.detail) == (409, detail)


def test_manual_sync_rejects_a_missing_operator_before_reading_the_mailbox():
    from app.services import shipping_mail_account_service as accounts
    with pytest.raises(HTTPException) as error:
        accounts.sync_account(None, 'huaxing')
    assert error.value.status_code == 403


def test_mail_account_rejects_unsupported_factory_and_missing_password(client):  # noqa: F811
    bad_factory = client.put('/api/shipping/mail/account', json={
        'factory_id': 'huakang-c', 'host': 'imap.example.com', 'username': 'a@example.com',
        'password': 'secret',
    })
    assert bad_factory.status_code == 422

    missing = client.put('/api/shipping/mail/account', json={
        'factory_id': 'huadeng', 'host': 'imap.example.com', 'username': 'a@example.com', 'password': '',
    })
    assert missing.status_code == 422


def test_bill_candidates_use_only_synced_mail_from_requested_factory(client):
    import io
    import json
    from email.message import EmailMessage

    from openpyxl import Workbook

    from app.db import SessionLocal
    from app.models.shipping_mail import ShippingMailItem
    from app.services.shipping_mail_service import create_batch_internal

    def packing_list(cartons, cbm):
        workbook = Workbook()
        workbook.active.append(['货号', '数量', '箱数', 'CBM'])
        workbook.active.append(['ITEM-01', 500, cartons, cbm])
        data = io.BytesIO()
        workbook.save(data)
        return data.getvalue()

    attachment_only = EmailMessage()
    attachment_only['Subject'] = 'Shipment documents'
    attachment_only.set_content('See attached.')
    attachment_only.add_attachment(packing_list(25, 2.5), maintype='application', subtype='octet-stream',
                                   filename='Draft_BL.xlsx')
    attachment_only.add_attachment(packing_list(80, 8), maintype='application', subtype='octet-stream',
                                   filename='Packing.xlsx')
    raw = bytes(attachment_only)
    with SessionLocal() as db:
        result = create_batch_internal(db, 'huaxing', [
            ('1.eml', booking_email(subject='提單草稿 NX42')),
            ('2.eml', raw),
            ('3.eml', booking_email(subject='Booking Confirmation NX42')),
        ], created_by='system:imap', source='imap')
        prior = db.get(ShippingMailItem, result['items'][1]['id'])
        prior.trace_json = '[]'
        prior.fields_json = json.dumps({'contract_no': 12345})
        db.commit()
        repeated = create_batch_internal(db, 'huaxing', [('2.eml', raw)], created_by='system:imap', source='imap')
        assert repeated == {'batch': None, 'items': [], 'duplicates': 1}
        create_batch_internal(db, 'huaxing', [
            ('4.eml', booking_email(subject='Draft B/L upload')),
        ], created_by='tester')
        create_batch_internal(db, 'huadeng', [
            ('5.eml', booking_email(subject='Bill of Lading other factory')),
        ], created_by='system:imap', source='imap')

    endpoint = '/api/shipping/mail/bill-candidates'
    response = client.get(endpoint, params={'factory_id': 'huaxing'})
    assert response.status_code == 200, response.text
    rows = {row['subject']: row for row in response.json()['rows']}
    assert set(rows) == {'提單草稿 NX42', 'Shipment documents'}
    assert rows['Shipment documents']['attachment'] == 'Draft_BL.xlsx'
    assert rows['Shipment documents']['contract_no'] == '12345'
    assert rows['Shipment documents']['cartons'] == 25
    assert rows['Shipment documents']['cbm'] == 2.5
    assert rows['提單草稿 NX42']['cartons'] is None
    assert rows['提單草稿 NX42']['cbm'] is None
    assert [row['subject'] for row in client.get(endpoint, params={'factory_id': 'huadeng'}).json()['rows']] == [
        'Bill of Lading other factory',
    ]
    assert client.get(endpoint, params={'factory_id': 'huakang-c'}).status_code == 422
    client.cookies.clear()
    assert client.get(endpoint, params={'factory_id': 'huaxing'}).status_code == 401


def test_reconnecting_clears_previous_mailbox_error_without_recording_a_sync(client, monkeypatch):  # noqa: F811
    from app.services import shipping_mail_account_service as accounts

    monkeypatch.setattr(accounts, 'encrypt_password', lambda password: f'enc:{password}')
    monkeypatch.setattr(accounts, 'decrypt_password', lambda value: value.removeprefix('enc:'))

    def reject_login(*args):
        raise accounts.ImapError('邮箱登录失败')

    mailbox = {
        'factory_id': 'huaxing', 'host': 'imap.example.com',
        'username': 'shipping@example.com', 'password': 'secret',
    }
    factory = {'factory_id': 'huaxing'}
    monkeypatch.setattr(accounts, 'test_connection', reject_login)
    assert client.put('/api/shipping/mail/account', json=mailbox).status_code == 200
    assert client.post('/api/shipping/mail/account/test', json=factory).status_code == 400
    failed = client.get('/api/shipping/mail/account', params=factory).json()['account']
    assert failed['last_status'] == 'error'
    assert failed['last_error'] == '邮箱登录失败'
    sync_without_code = client.post('/api/shipping/mail/account/sync', json=factory)
    assert sync_without_code.status_code == 409
    assert sync_without_code.json()['detail'] == '请先保存并连接该厂区邮箱'

    monkeypatch.setattr(accounts, 'test_connection', lambda *args: None)
    assert client.put('/api/shipping/mail/account', json=mailbox).status_code == 200
    assert client.post('/api/shipping/mail/account/test', json=factory).status_code == 200
    connected = client.get('/api/shipping/mail/account', params=factory).json()['account']
    assert connected['last_status'] == 'connected'
    assert connected['last_error'] == ''
    assert connected['last_sync_at'] == ''
    assert connected['has_password'] is True


def test_hourly_sync_gate_runs_once_per_hour_and_stops_after_midnight(monkeypatch):
    from app.core.config import settings
    from app.services.shipping_mail_account_service import due_for_sync

    now = datetime.now()
    monkeypatch.setattr(settings, 'shipping_mail_imap_weekdays', '0,1,2,3,4,5,6')
    monkeypatch.setattr(settings, 'shipping_mail_imap_hour', 0)
    monkeypatch.setattr(settings, 'shipping_mail_imap_end_hour', 23)
    assert due_for_sync(SimpleNamespace(enabled=True, last_sync_at=''), now) is True
    same_hour = datetime(now.year, now.month, now.day, now.hour, 0, 0).isoformat(timespec='seconds')
    assert due_for_sync(SimpleNamespace(enabled=True, last_sync_at=same_hour), now) is False
    if now.hour > 0:
        previous_hour = datetime(now.year, now.month, now.day, now.hour - 1, 30, 0).isoformat(timespec='seconds')
        assert due_for_sync(SimpleNamespace(enabled=True, last_sync_at=previous_hour), now) is True
    assert due_for_sync(SimpleNamespace(enabled=False, last_sync_at=''), now) is False

    midnight = datetime(2026, 11, 13, 0, 30)
    monkeypatch.setattr(settings, 'shipping_mail_imap_hour', 8)
    monkeypatch.setattr(settings, 'shipping_mail_imap_end_hour', 23)
    assert due_for_sync(SimpleNamespace(enabled=True, last_sync_at=''), midnight) is False


def test_netease_sends_id_before_login(monkeypatch):
    from app.services.shipping_mail import imap

    monkeypatch.setitem(imap.imaplib.Commands, 'ID', ('AUTH',))
    commands = []

    class MailClient:
        state = 'NONAUTH'

        def _simple_command(self, command, _arguments):
            if self.state not in imap.imaplib.Commands[command]:
                raise imap.imaplib.IMAP4.error('Command is invalid in the current state')
            commands.append(command)

        def _untagged_response(self, *_args):
            pass

        def login(self, _username, _password):
            commands.append('LOGIN')
            self.state = 'AUTH'

    imap._login(MailClient(), 'imap.163.com', 'test@163.com', 'test-code')
    assert commands == ['ID', 'LOGIN', 'ID']


def test_default_auto_collection_covers_all_five_factories():
    from app.services.shipping_mail_account_service import configured_factories

    assert configured_factories() == ['huaxing', 'huadeng', 'huakang-a', 'huakang-b', 'huakang-d']
