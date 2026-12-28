"""Exercise the shipping router across sites with an authorized multi-site user."""
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import unquote

import pytest
from fastapi import HTTPException
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.models.shipping_mail import (
    ShippingCustomsDoc, ShippingDkDailyNumber, ShippingFactoryMapping, ShippingGeneratedDoc, ShippingLoadingSheet,
    ShippingMailBatch, ShippingMailItem, ShippingProductHistory, ShippingTask,
)
from app.services import shipping_factories
from app.services import shipping_mail_account_service as accounts
from app.services.auth import AuthGrantContext, AuthOverrideContext, get_current_user
from app.services.shipping_exports import save_shipping_download
from app.services.shipping_workbook_import import read_shipment_workbook
from app.services.shipping_mail.imap import _folder_argument
from app.services.shipping_mail import imap_worker
from app.services.shipping_mail_service import SHIPPING_FACTORIES
from test_shipping_links import URL, excel, link_client  # noqa: F401
from test_shipping_mail_api import BOOKING_BODY, booking_email, scan_pdf
from test_shipping_product_history import workbook_bytes
from test_shipping_schedule_file import huaxing_size_file, upload
from test_shipping_schedule_file import workbook_bytes as schedule_bytes
from test_shipping_shipments import _user

HX = {'factory_id': 'huaxing'}
HD = {'factory_id': 'huadeng'}
SHEETS = URL + '/loading-sheets'
DOCS = URL + '/generated-docs'


@pytest.fixture
def sites(link_client):
    client, engine = link_client
    permissions = frozenset({'shipping:read', 'shipping:import', 'shipping:confirm', 'shipping:write'})
    user = replace(_user('huaxing'), factory_scopes=SHIPPING_FACTORIES, permissions=permissions,
                   grants=tuple(AuthGrantContext('shipping', '船务', site, '*', permissions)
                                for site in SHIPPING_FACTORIES))
    client.app.dependency_overrides[get_current_user] = lambda: user
    return client, engine


def test_only_huaxing_can_search_or_export_its_import(sites):
    client, engine = sites
    task, = upload(client, excel()).json()['task_ids']
    draft = client.post(SHEETS + '/draft', json={**HX, 'task_id': task}).json()
    assert draft['taskId'] == task and draft['lines']
    assert draft.pop('sourceFactoryId') == 'huaxing'  # Also exercise old clients without a site tag.
    for site in SHIPPING_FACTORIES:
        params = {'factory_id': site}
        expected = 1 if params == HX else 0
        for truck in (True, False):
            candidates = client.post(URL + '/schedule/mail-candidates', json={
                **params, 'contract_no': 'ＣＴ－ 01', 'truck': truck,
            })
            assert candidates.status_code == 200
            assert candidates.json()['sourceFactoryId'] == site
            assert len(candidates.json()['rows']) == expected
        assert len(client.get(URL + '/schedule/rows', params=params).json()['rows']) == expected
        for keyword in ('CT-01', 'A001'):
            for route, key in (('/schedule-lines', 'lines'), ('/product-search', 'items')):
                result = client.get(SHEETS + route, params={**params, 'q': keyword})
                assert len(result.json()[key]) == expected
        if params == HX:
            continue
        source = {**params, 'task_id': task}
        assert client.post(SHEETS + '/draft', json=source).status_code == 404
        assert client.post(DOCS + '/generate', json={**source, 'modules': ['so', 'truck']}).json()['docs'] == []
        assert client.post(SHEETS + '/export', json={**params, **draft}).status_code == 409
    for route in ('/bulk-truck/export', '/truck/export', '/supplement/export', '/zuru/export'):
        rejected = client.post(SHEETS + route, json={**HD, **draft})
        assert rejected.status_code == 409, route
        assert 'CT-01' not in rejected.text and task not in rejected.text
    assert client.post(SHEETS + '/export', json={**HD, **draft, 'variant': 'hq'}).status_code == 409
    with Session(engine) as db:
        for model in (ShippingGeneratedDoc, ShippingLoadingSheet, ShippingDkDailyNumber):
            assert db.scalar(select(model)) is None
    assert client.post(SHEETS + '/export', json={**HX, **draft}).status_code == 200
    sheet, = client.get(SHEETS, params=HX).json()['sheets']
    assert client.get(SHEETS, params=HD).json()['sheets'] == []
    assert client.get(SHEETS + '/' + sheet['id'] + '/download', params=HD).status_code == 404
    download = SHEETS + '/' + sheet['id'] + '/download'
    raw = client.get(download, params=HX)
    browser = client.get(download, params={**HX, 'browser_download': True})
    assert raw.status_code == browser.status_code == 200
    original, renamed = (unquote(r.headers['content-disposition']).split("''")[-1] for r in (raw, browser))
    assert renamed == '华兴-' + original


def test_simba_inner_pack_import_edit_export_and_history_are_local(sites):
    client, _ = sites
    header = ['合同号', '备案货号', '客户', '洋行', '数量', '装箱数']
    line = ['CT-01', 'A001', '客户甲', '仙霸', 120, 12]
    task, = upload(client, schedule_bytes(header, [line])).json()['task_ids']
    for _ in range(2):
        raw = schedule_bytes(header + ['内装箱'], [line + [3]])
        assert upload(client, raw).json()['task_ids'] == [task]
    matched, = client.post(URL + '/schedule/mail-candidates', json={**HX, 'contract_no': 'CT-01'}).json()['rows']
    assert matched['inner_pack'] == 3 and matched['packing'] == 12
    draft = client.post(SHEETS + '/draft', json={**HX, 'task_id': task}).json()
    cargo, = draft['lines']
    assert cargo['tradingCompany'] == '仙霸' and cargo['innerPack'] == 3 and cargo['cartons'] == 10
    cargo['innerPack'] = 2.5
    assert client.post(SHEETS + '/export', json={**HX, **draft}).status_code == 422
    cargo['innerPack'] = 4
    draft['lines'].append({**cargo, 'tradingCompany': 'DK', 'id': 'second'})
    response = client.post(SHEETS + '/export', json={**HX, **draft})
    assert response.status_code == 200
    sheet, = client.get(SHEETS, params=HX).json()['sheets']
    endpoint = SHEETS + '/' + sheet['id']
    saved, other = client.get(endpoint, params=HX).json()['lines']
    assert saved['innerPack'] == 4 and 'innerPack' not in other
    for data in [response.content, client.get(endpoint + '/download', params=HX).content]:
        first, second = read_shipment_workbook(data, 'dk')['lines']
        assert first['innerPack'] == 4 and 'innerPack' not in second
        assert first['cartons'] == second['cartons'] == 10
    assert client.post(SHEETS + '/draft', json={**HX, 'task_id': task}).json()['lines'][0]['innerPack'] == 3
    assert client.get(endpoint + '/download', params=HD).status_code == 404
    assert client.post(SHEETS + '/export', json={**HD, **draft}).status_code == 409


def test_factory_mapping_edits_history_and_suggestions_are_private_to_origin(sites):
    client, engine = sites
    ShippingFactoryMapping.__table__.create(engine)
    url = URL + '/factory-mappings'
    before = {site: client.get(url, params={'factory_id': site}).json() for site in SHIPPING_FACTORIES}
    data = dict(chinese='华兴测试厂', english='HX Site Ltd', local=True, aliases=['HX Alias'],
                titles=['HX Trading'], customers=[{'customer': 'HX Customer'}], carriers=['HX Carrier'])
    create = dict(action='save', version=0, data=data)
    saved = client.post(url, json={**HX, **create})
    assert saved.status_code == 200, saved.text
    mapping = saved.json()
    history = url + '/' + mapping['id'] + '/history'
    assert client.get(history, params=HX).json()[0]['after']['carriers'] == ['HX Carrier']
    # A preconfigured name can also exist independently at another site.
    default = before['huaxing'][0]
    edit = dict(action='save', id=default['id'], version=0, data={
        'chinese': default['chinese'], 'english': default['english'], 'local': True, 'carriers': ['HX Default'],
    })
    assert client.post(url, json={**HX, **edit}).status_code == 200
    for site in SHIPPING_FACTORIES:
        params = {'factory_id': site}
        with Session(engine) as db:
            lines = [{'factory': 'HX Alias'}, {'factory': 'HX Trading'}, {'customer': 'HX Customer'}]
            mail, = shipping_factories.mail_suggestions(db, site, [{'items': lines}])
            assignments = shipping_factories.schedule_owners(db, site, lines)
        if params == HX:
            assert mail['factoryMatch'] == {'names': ['华兴测试厂'], 'carriers': ['HX Carrier']}
            assert all(row['actualFactoryId'] == mapping['id'] for row in assignments)
            continue
        assert 'factoryMatch' not in mail
        assert all('actualFactoryId' not in row for row in assignments)
        assert client.get(url, params=params).json() == before[site]
        assert client.get(history, params=params).status_code == 404
        for operation in ('disable', 'delete', 'save'):
            body = dict(**params, action=operation, id=mapping['id'], version=mapping['version'])
            if operation == 'save':
                body['data'] = data
            assert client.post(url, json=body).status_code == 404
        line = dict(actualFactoryId=mapping['id'], factoryVersion=mapping['version'], filingCode='A1', quantity=2)
        assert client.post(SHEETS + '/bulk-truck/export', json={**params, 'header': {}, 'lines': [line]}).status_code == 409
        assert not client.get(DOCS, params=params).json()['docs']
    # Deliberately entering the same name in another factory creates an independent mapping.
    local = client.post(url, json={**HD, **create, 'data': {**data, 'carriers': ['HD Carrier']}}).json()
    assert local['id'] != mapping['id']
    assert client.get(history, params=HX).json()[0]['after']['carriers'] == ['HX Carrier']
    with Session(engine) as db:
        mail, = shipping_factories.mail_suggestions(db, 'huadeng', [{'items': [{'customer': 'HX Customer'}]}])
        assert mail['factoryMatch']['carriers'] == ['HD Carrier']


def test_mapping_export_cannot_reuse_another_sites_sizes_or_generated_documents(sites):
    client, _ = sites
    raw = huaxing_size_file()
    source = client.post(URL + '/code-mappings/import', data=HX, files={'file': ('尺码.xlsx', raw)})
    sku, = source.json()['rows']
    assert sku['sourceFactoryId'] == 'huaxing'
    assert upload(client, raw).json()['size_mappings'] == [sku]
    draft = dict(header={}, lines=[dict(filingCode='HX-CODE', quantity=10, cartons=1)])
    assert client.post(SHEETS + '/export', json={**HX, **draft}).status_code == 200
    assert client.post(SHEETS + '/bulk-truck/export', json={**HX, **draft}).status_code == 200
    doc, = client.get(DOCS, params=HX).json()['docs']
    sheet, = client.get(SHEETS, params=HX).json()['sheets']
    legacy = {'code': 'HX-CODE', 'sourceDocId': doc['id']}
    export = URL + '/code-mappings/export'
    ok = client.post(export, json={**HX, 'rows': [sku, legacy]})
    assert ok.status_code == 200 and b'HX-CODE' in ok.content and b'sourceFactoryId' not in ok.content
    for site in SHIPPING_FACTORIES:
        if site == 'huaxing':
            continue
        params = {'factory_id': site}
        for root, key, record in ((DOCS, 'docs', doc), (SHEETS, 'sheets', sheet)):
            url = root + '/' + record['id']
            assert client.get(root, params=params).json()[key] == []
            assert client.get(url, params=params).status_code == 404
            assert client.get(url + '/download', params=params).status_code == 404
            assert client.post(url + '/preview', params=params).status_code == 404
        for row in (sku, legacy):
            response = client.post(export, json={**params, 'rows': [{'code': 'LOCAL'}, row]})
            assert response.status_code == 409 and 'HX-CODE' not in response.text
        assert client.post(export, json={**params, 'sourceFactoryId': 'huaxing', 'rows': []}).status_code == 409


def test_daily_import_and_customs_reads_are_local_even_for_multi_site_users(sites):
    client, engine = sites
    ShippingProductHistory.__table__.create(engine)
    ShippingCustomsDoc.__table__.create(engine)
    history = URL + '/product-history'
    customs = URL + '/customs-docs'
    content = workbook_bytes([['货号', '货名', '玩具类别', '每箱毛重', '每箱净重'],
                              ['HX-001', '玩具', '塑胶', 5, 4]])
    result = client.post(history + '/import', data={**HX, 'customer': 'ZURU'}, files={'files': ('HX.xlsx', content)})
    assert result.json()['created'] == 1
    with Session(engine) as db:
        db.add(ShippingCustomsDoc(id='customs-hx', factory_id='huaxing', filename='每日.xlsx', content=content,
                                 created_at='2026-12-17T12:00:00'))
        db.commit()
    download = customs + '/customs-hx/download'
    for site in SHIPPING_FACTORIES:
        params = {'factory_id': site}
        if params == HX:
            continue
        assert client.get(history, params=params).json()['records'] == []
        assert client.get(customs, params=params).json() == {'docs': [], 'unread': 0}
        assert client.post(customs + '/read', json=params).json() == {'marked': 0}
        assert client.get(download, params={**params, 'browser_download': True}).status_code == 404
        assert client.delete(customs + '/customs-hx', params=params).status_code == 404
    assert client.get(history, params=HX).json()['records'][0]['product_code'] == 'HX-001'
    assert client.get(customs, params=HX).json()['unread'] == 1
    response = client.get(download, params={**HX, 'browser_download': True})
    assert response.content == content and unquote(response.headers['content-disposition']).endswith('华兴-每日.xlsx')
    assert client.get(customs, params=HX).json()['docs'][0]['filename'] == '每日.xlsx'


def test_blank_and_workbook_drafts_keep_origin_without_linked_task(sites):
    client, engine = sites
    for route in ('', '/w217', '/truck', '/bulk-truck', '/supplement', '/zuru'):
        for source in ('', 'workbook-17'):
            result = client.post(SHEETS + route + '/export', json={
                'factory_id': 'huakang-a' if route == '/w217' else 'huadeng',
                'sourceFactoryId': 'huaxing', 'taskId': source, 'header': {}, 'lines': [],
            })
            assert result.status_code == 409, (route, result.text)
    with Session(engine) as db:
        for model in (ShippingGeneratedDoc, ShippingLoadingSheet, ShippingDkDailyNumber):
            assert db.scalar(select(model)) is None


def test_same_filename_in_each_factory_folder_and_no_overwrites(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, 'home', lambda: tmp_path)
    saved = [Path(save_shipping_download(site, '同名.xlsx', site.encode())) for site in SHIPPING_FACTORIES]
    assert len(set(saved)) == len(SHIPPING_FACTORIES)
    assert saved[0] == tmp_path / 'Downloads' / '船务表格' / '华兴' / '同名.xlsx'
    another = Path(save_shipping_download('huaxing', '同名.xlsx', b'second'))
    assert another.name == '同名 (2).xlsx' and saved[0].read_bytes() == b'huaxing'
    with pytest.raises(HTTPException):
        save_shipping_download('../', 'x', b'data')


ACCOUNT = URL + '/mail/account'
MAIL_BATCHES = URL + '/mail/batches'
MAIL_SOS = URL + '/mail/so-candidates'
MAIL = {'host': 'imap.example.com', 'username': 'dispatch@example.com', 'password': 'test'}


@pytest.fixture
def mailbox(sites, monkeypatch):
    monkeypatch.setattr(accounts, 'encrypt_password', lambda value: 'test-only')
    monkeypatch.setattr(accounts, 'decrypt_password', lambda value: 'test-only')
    monkeypatch.setattr(accounts, 'test_connection', lambda *a, **kw: pytest.fail('unexpected IMAP connection'))
    monkeypatch.setattr(accounts, 'fetch_recent', lambda *a, **kw: pytest.fail('unexpected IMAP fetch'))
    return sites


def _upload_mail(client, site, *files, confirmation=''):
    return client.post(MAIL_BATCHES, data={**site, 'duplicate_confirmation': confirmation},
                       files=[('files', file) for file in files])


def test_synced_mail_summary_keeps_pending_and_forwarded_messages_but_only_direct_task_ids(mailbox, monkeypatch):
    client, engine = mailbox
    assert _upload_mail(client, HD, ('uploaded.eml', booking_email('manual upload'))).status_code == 200
    assert client.put(ACCOUNT, json={**HD, **MAIL}).status_code == 200
    monkeypatch.setattr(accounts, 'fetch_recent', lambda *a, **kw: [
        ('10', 'original.eml', booking_email(subject='Original')),
        ('11', 'forward.eml', booking_email(subject='Forward')),
        ('12', 'pending.eml', booking_email('Awaiting booking details', subject='Pending')),
    ])
    run = client.post(ACCOUNT + '/sync', json=HD).json()['run']
    assert (run['imported'], run['confirmed']) == (3, 2)
    original = client.get(MAIL_BATCHES, params=HD).json()
    assert original == client.get(MAIL_BATCHES, params={**HD, 'synced_summary': False}).json()
    assert set(original) == {'batches'} and {b['source'] for b in original['batches']} == {'upload', 'imap'}
    batch, = [b for b in original['batches'] if b['source'] == 'imap']
    with Session(engine) as db:
        task, = db.scalars(select(ShippingTask))
        task_id = task.id
        # A batch has one import timestamp. Use the timezone-aware receipt times to order it.
        times = {'Original': '09:05:00 +0800', 'Forward': '02:00:00 +0000', 'Pending': '12:00:00 +0800'}
        for item in db.scalars(select(ShippingMailItem).where(ShippingMailItem.batch_id == batch['id'])):
            item.received_at = 'Fri, 16 Oct 2026 ' + times[item.subject]
            if item.subject == 'Forward':
                assert task_id in item.task_ids_json and item.id != task.mail_item_id
        db.commit()

    client.app.dependency_overrides[get_current_user] = lambda: _user('huadeng')
    query = {**HD, 'synced_summary': True}
    result = client.get(MAIL_BATCHES, params=query).json()
    assert set(result) == {'synced_items'}
    rows = result['synced_items']
    assert [(r['subject'], r['status'], r['task_ids']) for r in rows] == [
        ('Pending', 'pending', []), ('Forward', 'confirmed', []), ('Original', 'confirmed', [task_id]),
    ]
    assert len({r['id'] for r in rows}) == 3
    for row in rows:
        assert set(row) == {'factory_id', 'id', 'batch_id', 'filename', 'subject', 'status', 'created_at', 'task_ids'}
        assert row['factory_id'] == 'huadeng' and row['batch_id'] == batch['id']
    assert client.get(MAIL_BATCHES, params={**HX, 'synced_summary': True}).status_code == 403
    deny = AuthOverrideContext('deny', 'shipping:read', 'deny', 'huadeng', '*')
    client.app.dependency_overrides[get_current_user] = lambda: replace(_user('huadeng'), overrides=(deny,))
    assert client.get(MAIL_BATCHES, params=query).status_code == 403


def test_synced_mail_summary_reads_all_batches_in_one_scoped_query(sites):
    from app.services.shipping_mail_service import _new_task

    client, engine = sites
    statuses = {50: 'confirmed', 49: 'failed', 48: 'needs_ocr', 47: 'needs_review'}
    with Session(engine) as db:
        for i in range(54):
            stamp = f'2026-12-01T10:{i:02d}:00'
            batch_site = 'huaxing' if i in (51, 53) else 'huadeng'
            item_site = 'huaxing' if i in (52, 53) else 'huadeng'
            db.add(ShippingMailBatch(
                id=f'b-{i}', factory_id=batch_site, source='imap', filename='', status='pending',
                total_count=1, parsed_count=1, failed_count=0, parser_version='', created_by='system:imap',
                created_at=stamp,
            ))
            db.add(ShippingMailItem(
                id=f'i-{i}', factory_id=item_site, batch_id=f'b-{i}', filename=f'{i}.eml', fingerprint=str(i),
                subject=f'Message {i}', sender='', received_at='', status=statuses.get(i, 'pending'),
                fields_json=json.dumps({'so_number': f'SO-{i}'}), items_json='[]', warnings_json='[]',
                trace_json='[]', task_ids_json='[]',
                created_at=stamp, updated_at=stamp,
            ))
        for key, site in [('first', 'huadeng'), ('second', 'huadeng'), ('foreign', 'huaxing')]:
            task = _new_task(factory_id=site, fields={}, items=[], source='mail', planned=None, mail_item_id='i-50')
            task.id = task.source_group_key = key
            db.add(task)
        db.commit()

    assert len(client.get(MAIL_BATCHES, params=HD).json()['batches']) == 50
    statements = []

    def record_sql(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine, 'before_cursor_execute', record_sql)
    try:
        rows = client.get(MAIL_BATCHES, params={**HD, 'synced_summary': True}).json()['synced_items']
        assert len(statements) == 1 and statements[0].lstrip().startswith('SELECT')
        assert '_json' not in statements[0]
        statements.clear()
        candidates = client.get(MAIL_SOS, params=HD).json()['rows']
    finally:
        event.remove(engine, 'before_cursor_execute', record_sql)
    assert len(statements) == 1 and statements[0].lstrip().startswith('SELECT')
    assert 'trace_json' not in statements[0] and 'shipping_tasks' not in statements[0]
    assert [row['so_number'] for row in candidates] == [f'SO-{i}' for i in reversed(range(51)) if i != 49]
    assert [row['id'] for row in rows] == [f'i-{i}' for i in reversed(range(51))]
    assert [row['status'] for row in rows[:4]] == ['confirmed', 'failed', 'needs_ocr', 'needs_review']
    assert sorted(rows[0]['task_ids']) == ['first', 'second']
    assert all(row['task_ids'] == [] for row in rows[1:])
    other = client.get(MAIL_BATCHES, params={**HX, 'synced_summary': True}).json()['synced_items']
    assert [row['id'] for row in other] == ['i-53']


def test_synced_mail_can_open_old_generated_docs_only_in_requested_factory_and_module(sites):
    client, engine = sites

    def document(task, module, stamp, site='huadeng'):
        return ShippingGeneratedDoc(
            id=f'{module}-{task}', factory_id=site, task_id=task, module=module, filename='mail.xlsx',
            header_json='{}', lines_json='[]', created_at=stamp, created_by='test',
        )

    with Session(engine) as db:
        for i in range(102):
            for module in ('so_dk', 'truck_bulk'):
                db.add(document(f'task-{i}', module, f'2026-12-01T10:{i // 60:02d}:{i % 60:02d}'))
        for module in ('so_zuru', 'truck_buzzbee'):
            db.add(document('task-0', module, '2026-11-28', site='huaxing'))
        for module in ('so_w217', 'supplement', 'truck_export'):
            db.add(document('task-0', module, '2026-11-28'))
        db.commit()

    for group, module in [('so', 'so_dk'), ('truck', 'truck_bulk')]:
        params = {**HD, 'module': group}
        recent = client.get(DOCS, params=params).json()['docs']
        assert [r['id'] for r in recent] == [f'{module}-task-{i}' for i in range(101, 1, -1)]
        for key in ('', 'task-101'):
            assert client.get(DOCS, params={**params, 'include_task_id': key}).json()['docs'] == recent
        selected = client.get(DOCS, params={**params, 'include_task_id': 'task-0'}).json()['docs']
        assert selected[:-1] == recent and selected[-1]['id'] == f'{module}-task-0'


@pytest.mark.parametrize('source', ['imap', 'upload'])
def test_synced_mail_corrected_booking_reaches_dk_header_and_preserves_container_so(mailbox, monkeypatch, source):
    client, _ = mailbox
    raw = booking_email('Booking No.: 281773830\n柜 S/O: SO009900\n')
    if source == 'imap':
        assert client.put(ACCOUNT, json={**HD, **MAIL}).status_code == 200
        monkeypatch.setattr(accounts, 'fetch_recent', lambda *a, **kw: [('10', 'booking.eml', raw)])
        run = client.post(ACCOUNT + '/sync', json=HD).json()['run']
        assert (run['imported'], run['confirmed']) == (1, 0)
    else:
        assert _upload_mail(client, HD, ('booking.eml', raw)).status_code == 200
    batch, = client.get(MAIL_BATCHES, params=HD).json()['batches']
    path = MAIL_BATCHES + '/' + batch['id']
    before, = client.get(path, params=HD).json()['items']
    assert before['fields']['so_number'] == before['fields']['booking_no'] == '281773830'
    assert before['fields']['container_so'] == 'SO009900'
    body = {**HD, 'item_ids': [before['id']], 'fields': {'so_number': '001234567'}}
    task, = client.post(path + '/confirm', json=body).json()['tasks']
    after, = client.get(path, params=HD).json()['items']
    assert task['so_number'] == after['fields']['so_number'] == '001234567'
    assert after['fields']['container_so'] == 'SO009900'
    expected = '001234567' if source == 'imap' else '281773830'
    assert after['fields']['booking_no'] == expected
    doc, = client.post(DOCS + '/generate', json={**HD, 'task_id': task['id'], 'modules': ['so']}).json()['docs']
    header = client.get(DOCS + '/' + doc['id'], params={**HD, 'mail_source': True}).json()['header']
    assert header['bookingNo'] == expected
    assert header['containerSo'] == header['soNo'] == 'SO009900'


def test_mail_so_candidates_include_pending_uploads_and_forwarded_sync_without_confirming(mailbox, monkeypatch):
    client, _ = mailbox
    raw = booking_email('Booking No.: 281773830\n柜 S/O: SO009900\n', 'Manual')
    batch = _upload_mail(client, HD, ('manual.eml', raw)).json()
    item, = batch['items']
    assert client.put(ACCOUNT, json={**HD, **MAIL}).status_code == 200
    monkeypatch.setattr(accounts, 'fetch_recent', lambda *a, **kw: [
        ('10', 'original.eml', booking_email(subject='Original')),
        ('11', 'forward.eml', booking_email(subject='Forward')),
        ('12', 'unknown.eml', booking_email('Awaiting booking details', 'Unknown')),
    ])
    assert client.post(ACCOUNT + '/sync', json=HD).json()['run']['confirmed'] == 2
    result = client.get(MAIL_SOS, params=HD).json()
    assert result['sourceFactoryId'] == 'huadeng'
    assert sorted((r['source'], r['subject'], r['so_number'], r['status']) for r in result['rows']) == [
        ('imap', 'Forward', '700149016', 'confirmed'), ('imap', 'Original', '700149016', 'confirmed'),
        ('upload', 'Manual', '281773830', 'pending'),
    ]
    for row in result['rows']:
        assert set(row) == {'id', 'batch_id', 'source', 'filename', 'subject', 'status', 'created_at',
                            'received_at', 'contract_no', 'so_number'}
        assert all(isinstance(value, str) for value in row.values())
    assert client.get(MAIL_SOS, params=HX).json() == {'sourceFactoryId': 'huaxing', 'rows': []}
    path = MAIL_BATCHES + '/' + batch['batch']['id']
    assert client.get(path, params=HD).json()['items'] == [item]
    body = {**HD, 'item_ids': [item['id']], 'fields': {'so_number': '001234567', 'contract_no': '00042/10'}}
    assert client.post(path + '/confirm', json=body).status_code == 200
    client.app.dependency_overrides[get_current_user] = lambda: _user('huadeng')
    updated, = [r for r in client.get(MAIL_SOS, params=HD).json()['rows'] if r['id'] == item['id']]
    assert (updated['so_number'], updated['contract_no'], updated['status']) == ('001234567', '00042/10', 'confirmed')
    assert client.get(MAIL_SOS, params=HX).status_code == 403
    assert client.get(MAIL_SOS, params={'factory_id': 'huakang-c'}).status_code == 422
    deny = AuthOverrideContext('deny', 'shipping:read', 'deny', 'huadeng', '*')
    client.app.dependency_overrides[get_current_user] = lambda: replace(_user('huadeng'), overrides=(deny,))
    assert client.get(MAIL_SOS, params=HD).status_code == 403


def test_mail_so_candidates_keep_packing_pairs_and_skip_invalid_or_foreign_evidence(mailbox):
    client, engine = mailbox
    records = [
        ('needs_review', {}, [
            {'booking_no': 'B001', 'contract_no': '00042/10'},
            {'booking_no': 'B001', 'contract_no': '00042/10'},
            {'booking_no': 'B001', 'contract_no': '00042/11'},
            {'booking_no': 'B002', 'contract_no': '00043'},
            {'contract_no': 'no-booking'},
        ]),
        ('needs_ocr', {'booking_no': '000/SO'}, []),
        ('pending', {'container_so': 'SO-3'}, [{'contract_no': 'CT-01'}, {'contract_no': 'CT-02'}]),
        ('confirmed', {'so_number': 'FIXED1', 'booking_no': 'OLD1'}, [{'booking_no': 'OLD1', 'contract_no': 'CT-03'}]),
        ('confirmed', {'so_number': 'SO-4', 'contract_no': 'CT-04'}, [{'booking_no': 'copied', 'contract_no': 'CT-04/1'}]),
        ('needs_ocr', {}, []), ('needs_review', {'so_number': '待确认'}, []),
        ('failed', {'so_number': 'FAILED1'}, []),
        ('pending', {'po_no': 'PO1', 'sales_order_no': 'REF1', 'bill_no': 'BL1'}, []),
        ('pending', {'so_number': ['SO1']}, []), ('pending', {'so_number': True}, []),
        ('pending', {'so_number': 'TBD', 'booking_no': 'N/A', 'container_so': '未填 SO'}, []),
        ('pending', {'so_number': 'SO1,SO2'}, []),
        ('pending', {'ambiguous_booking': '1', 'so_number': 'SO1'}, []),
        ('pending', {'so_number': 'wrong batch'}, []), ('pending', {'so_number': 'wrong item'}, []),
    ]
    local = _upload_mail(client, HX, *[
        (f'{i}.eml', booking_email(subject=str(i))) for i in range(len(records))
    ]).json()
    foreign = _upload_mail(client, HD, ('other.eml', booking_email(subject='Foreign'))).json()
    unknown = _upload_mail(client, HX, ('legacy.eml', booking_email(subject='Unknown source'))).json()
    with Session(engine) as db:
        for i, (mail, (status, fields, lines)) in enumerate(zip(local['items'], records, strict=True)):
            saved = db.get(ShippingMailItem, mail['id'])
            saved.created_at = f'2026-01-{i + 1:02d}'
            saved.status, saved.fields_json, saved.items_json = status, json.dumps(fields), json.dumps(lines)
            if i == 4:
                saved.warnings_json = '["已按合同号 CT-04 从工厂排期带出 1 行货物明细"]'
        db.get(ShippingMailItem, local['items'][-2]['id']).batch_id = foreign['batch']['id']
        db.get(ShippingMailItem, local['items'][-1]['id']).factory_id = 'huadeng'
        db.get(ShippingMailItem, foreign['items'][0]['id']).fields_json = 'not JSON'
        db.get(ShippingMailBatch, unknown['batch']['id']).source = 'unknown'
        db.commit()
    rows = client.get(MAIL_SOS, params=HX).json()['rows']
    assert [(r['status'], r['so_number'], r['contract_no']) for r in rows] == [
        ('confirmed', 'SO-4', 'CT-04'), ('confirmed', 'FIXED1', 'CT-03'),
        ('pending', 'SO-3', 'CT-01'), ('pending', 'SO-3', 'CT-02'),
        ('needs_ocr', '000/SO', ''), ('needs_review', 'B001', '00042/10'),
        ('needs_review', 'B001', '00042/11'), ('needs_review', 'B002', '00043'),
    ]
    assert client.get(MAIL_SOS, params=HD).json()['rows'] == []


def test_mail_so_candidate_detail_preserves_actual_packing_splits_without_confirming(mailbox):
    client, engine = mailbox
    data = workbook_bytes([
        ['订舱号', '合同号', '客户PO', '货号', '品名', '数量', '箱数', '毛重', '净重', '体积', '洋行', '目的国', '品牌'],
        ['0001/SO', '00042/10', '0009', '0012', '玩具车', 120, 10, 22.5, 20, 1.5, '甲', '中国', '玩具'],
        ['0001/SO', '00042/11', '0010', '别的合同', '其他', 40, 1],
        ['0002/SO', '00042/10', '0011', '别的票', '其他', 50, 1],
        ['0001/SO', '０００４２／ １０', '0009', '0012', '玩具车', 0, 0, 0, 0, 0],
    ])
    uploaded = _upload_mail(client, HX, ('packing.xlsx', data)).json()
    item, = uploaded['items']
    assert item['status'] == 'pending'
    assert len(client.get(MAIL_SOS, params=HX).json()['rows']) == 3
    path = MAIL_SOS + '/' + item['id']
    selected = {'batch_id': uploaded['batch']['id'], 'so_number': '0001/SO', 'contract_no': '00042/10'}
    params = {**HX, **selected}
    assert client.get(path, params={**HD, **selected}).status_code == 404
    assert client.get(path, params={**params, 'batch_id': 'missing'}).status_code == 404
    client.app.dependency_overrides[get_current_user] = lambda: _user('huaxing')
    assert client.get(path, params=params).json() == {
        'sourceFactoryId': 'huaxing', 'id': item['id'], **selected,
        'fields': {'so_number': '0001/SO', 'contract_no': '00042/10'},
        'items': [
            {'booking_no': '0001/SO', 'contract_no': '00042/10', 'customer_po': '0009', 'product_code': '0012',
             'product_name': '玩具车', 'quantity': 120, 'cartons': 10, 'gross_weight': 22.5, 'net_weight': 20,
             'cbm': 1.5, 'trading_house': '甲', 'country': '中国', 'brand': '玩具'},
            {'booking_no': '0001/SO', 'contract_no': '00042/10', 'customer_po': '0009', 'product_code': '0012',
             'product_name': '玩具车', 'quantity': 0, 'cartons': 0, 'gross_weight': 0, 'net_weight': 0, 'cbm': 0},
        ],
    }
    for change in ({'contract_no': ''}, {'contract_no': '00042'}, {'so_number': '0002/SO', 'contract_no': '00042/11'}):
        assert client.get(path, params={**params, **change}).status_code == 409
    assert client.get(path, params={**HD, **selected}).status_code == 403
    deny = AuthOverrideContext('deny', 'shipping:read', 'deny', 'huaxing', '*')
    client.app.dependency_overrides[get_current_user] = lambda: replace(_user('huaxing'), overrides=(deny,))
    assert client.get(path, params=params).status_code == 403
    with Session(engine) as db:
        saved = db.get(ShippingMailItem, item['id'])
        assert saved.status == 'pending' and json.loads(saved.items_json) == item['items']
        assert db.get(ShippingMailBatch, selected['batch_id']).status == 'pending'
        for model in (ShippingTask, ShippingGeneratedDoc, ShippingLoadingSheet):
            assert db.scalar(select(model)) is None


def test_mail_so_candidate_detail_reads_carton_columns_from_excel_attachments(mailbox):
    client, _ = mailbox
    message = EmailMessage()
    message['Subject'] = 'Packing details'
    message['From'] = 'dispatch@example.com'
    message.set_content('Booking No.: 700149016\n合同号：CT-001\n')
    attachments = [
        [
            ['订舱号', '合同号', '客户PO', '出货申报货号', '工厂备案货号', 'Brand Name', '客名/洋行', '目的国',
             '产品中文名称', '产品英文名称', '内装箱(只)', 'Qty / CTN', '数量', '箱数',
             '外箱长（cm）', '外箱宽（厘米）', 'Carton Height (CM)', 'Gross Weight / CTN (kg)', '单箱净重(kg/箱)',
             '单箱体积(ft³)', 'CBM / CTN', '总毛重（kg）', 'Total Net Weight (KGS)', 'Total CBM'],
            ['700149016', 'CT-001', '0007', '0002', '001', '品牌甲', '仙霸', '德国', '玩具车', 'Car', 4, 12, 24, 2,
             40, 30, 20, 2.5, 2, 0.84816, 0.024, 5, 4, 0.048],
            ['700149016', 'CT-001', '', '', '002', '', '', '', '', '', '', '', 4, 1],
        ],
        [
            ['备案号', '数量', '外箱尺寸 CM', '', '', '外箱装箱数量(PCS)', '每箱毛重(KG)', '每箱体积(m³)'],
            ['', '', 'L', 'W', 'H'],
            ['003', 8, 25, 40, 20, 8, 0, 0.02],
        ],
        [
            ['备案货号', '数量', '外箱长(inch)', '彩盒宽(cm)', '外箱高', 'Gross Weight / CTN (lb)', '每箱净重',
             'Net Weight (lb)', '单箱体积', 'Total Volume (ft³)', '每板装箱数', '每箱个数', '装箱数'],
            ['004', 6, 9, 9, 9, 9, 9, 9, 9, 9, 9, 3, 6],
        ],
        [['申报货号', '数量', '装箱数', '单箱净重(kg)'], ['无备案货号', 100, 20, 2]],
    ]
    for index, rows in enumerate(attachments):
        message.add_attachment(workbook_bytes(rows), maintype='application',
                               subtype='vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                               filename=f'packing-{index}.xlsx')
    uploaded = _upload_mail(client, HX, ('packing.eml', bytes(message))).json()
    mail, = uploaded['items']
    assert mail['status'] == 'pending'
    params = {**HX, 'batch_id': uploaded['batch']['id'], 'so_number': '700149016', 'contract_no': 'CT-001'}
    result = client.get(MAIL_SOS + '/' + mail['id'], params=params)
    assert result.status_code == 200, result.text
    booking = {'booking_no': '700149016', 'contract_no': 'CT-001'}
    assert result.json()['items'] == [
        {**booking, 'customer_po': '0007', 'product_code': '001', 'declare_code': '0002',
         'brand': '品牌甲', 'trading_house': '仙霸', 'country': '德国',
         'product_name': '玩具车', 'product_name_zh': '玩具车', 'product_name_en': 'Car',
         'inner_pack': 4, 'coefficient': 12, 'quantity': 24, 'cartons': 2,
         'carton_length': 40, 'carton_width': 30, 'carton_height': 20,
         'gross_per_carton': 2.5, 'net_per_carton': 2, 'carton_volume': 0.84816, 'cbm_per_carton': 0.024,
         'gross_weight': 5, 'net_weight': 4, 'cbm': 0.048},
        {**booking, 'product_code': '002', 'quantity': 4, 'cartons': 1},
        {**booking, 'product_code': '003', 'quantity': 8, 'coefficient': 8, 'gross_per_carton': 0,
         'carton_length': 25, 'carton_width': 40, 'carton_height': 20, 'cbm_per_carton': 0.02},
        {**booking, 'product_code': '004', 'quantity': 6},
    ]


def test_mail_so_candidate_detail_excludes_only_code_based_schedule_fills(mailbox):
    from app.services.shipping_mail_service import _new_task

    client, engine = mailbox
    with Session(engine) as db:
        schedule = _new_task(factory_id='huaxing', fields={}, source='schedule', planned=None, items=[{
            'contract_no': 'OTHER', 'customer_po': 'OTHER-PO', 'product_code': '001', 'product_name': '历史品名',
            'country': '美国', 'brand': '旧品牌', 'standard': '旧标准',
        }])
        schedule.status = 'cancelled'
        db.add(schedule)
        db.commit()
    message = EmailMessage()
    message['Subject'] = 'Packing details'
    message.set_content('Booking No.: 700149016\n合同号：CT-001\n品牌：SIMBA\n目的国：德国\n')
    message.add_attachment(workbook_bytes([
        ['合同号', '货号', '数量', '品名', '目的国', '品牌'],
        ['CT-002', '001', 10, '', '', '别票品牌'],
        ['CT-001', '001', 20, '', '法国', ''],
        ['CT-001', '001', 30, '', '', '原品牌'],
        ['CT-001', '001', 40, '原品名', '德国', 'SIMBA'],
    ]), maintype='application', subtype='vnd.openxmlformats-officedocument.spreadsheetml.sheet', filename='pack.xlsx')
    upload = _upload_mail(client, HX, ('packing.eml', bytes(message))).json()
    mail, = upload['items']
    assert mail['items'][1]['product_name'] == '历史品名'
    assert mail['items'][1]['brand'] == '旧品牌' and mail['items'][2]['country'] == '美国'
    params = {**HX, 'batch_id': upload['batch']['id'], 'so_number': '700149016', 'contract_no': 'CT-001'}
    path = MAIL_SOS + '/' + mail['id']
    result = client.get(path, params=params).json()
    assert result['fields']['brand'] == 'SIMBA' and result['fields']['destination_country'] == '德国'
    common = {'booking_no': '700149016', 'contract_no': 'CT-001', 'product_code': '001'}
    assert result['items'] == [
        {**common, 'quantity': 20, 'country': '法国'},
        {**common, 'quantity': 30, 'brand': '原品牌'},
        {**common, 'quantity': 40, 'product_name': '原品名', 'country': '德国', 'brand': 'SIMBA'},
    ]
    with Session(engine) as db:
        saved = db.get(ShippingMailItem, mail['id'])
        assert json.loads(saved.items_json) == mail['items']
        # Early packing parsers did not collect brand/country. For later versions
        # an unmarked brand/country may be genuine and must not be guessed away.
        saved.trace_json = '[]'
        saved.items_json = json.dumps([
            {'product_code': '001', 'source_file': 'old.xlsx', 'product_name': '补值', 'standard': '旧标准',
             'brand': '某品牌', 'country': '法国'},
            {'product_code': '001', 'source_file': 'old.xlsx', 'product_name': '原品名'},
        ])
        db.get(ShippingMailBatch, params['batch_id']).parser_version = '2026-12-23.p22'
        db.commit()
        assert client.get(path, params=params).json()['items'] == [
            {**common, 'brand': '某品牌', 'country': '法国'}, {**common, 'product_name': '原品名'},
        ]
        db.get(ShippingMailBatch, params['batch_id']).parser_version = '2026-11-23.p9'
        db.commit()
        assert client.get(path, params=params).json()['items'] == [common, {**common, 'product_name': '原品名'}]
        saved.fields_json = json.dumps({**mail['fields'], 'booking_format': 'Delivery Order'})
        saved.items_json = json.dumps([
            {'product_code': '001', 'remark': '', 'quantity': 8, 'product_name': '补值', 'brand': '旧品牌'},
            {'product_code': '001', 'remark': '', 'factory': '供应商', 'product_name': '供应商'},
        ])
        db.commit()
        assert client.get(path, params=params).json()['items'] == [
            {**common, 'quantity': 8}, {**common, 'product_name': '供应商'},
        ]


def test_mail_so_candidate_detail_scopes_header_and_rejects_changed_candidates(mailbox):
    client, engine = mailbox
    upload = _upload_mail(client, HD, ('original.eml', booking_email())).json()
    item, = upload['items']
    path = MAIL_SOS + '/' + item['id']
    params = {**HD, 'batch_id': upload['batch']['id'], 'so_number': '700149016'}
    assert client.get(path, params=params).json()['items'] == []
    fields = {'so_number': 'NEW', 'booking_no': 'OLD', 'contract_no': 'A', 'po_no': '001',
              'destination_country': '中国', 'body': '正文', 'attachments': ['附件']}
    cargo = {'product_code': '01', 'declare_code': '02', 'product_name_zh': '玩具', 'product_name_en': 'Toy',
             'inner_pack': 0, 'carton_length': 30, 'carton_width': 20, 'carton_height': 10,
             'carton_volume': 0.21204, 'gross_per_carton': 3, 'net_per_carton': 2}
    with Session(engine) as db:
        saved = db.get(ShippingMailItem, item['id'])
        saved.status = 'confirmed'
        saved.fields_json = json.dumps(fields)
        saved.items_json = json.dumps([
            {**cargo, 'booking_no': 'OLD', 'packing': 12, 'contract_no': 'A', 'source_file': '附件',
             'customer_po': {'text': '正文'}, 'brand': ['其他']},
            {'booking_no': 'OLD', 'contract_no': 'B', 'product_code': '03'},
            {'booking_no': 'OLD', 'product_code': '无法确定合同'},
        ])
        db.commit()
    assert client.get(path, params=params).status_code == 409
    params.update(so_number='NEW', contract_no='A')
    first = client.get(path, params=params).json()
    assert first['fields'] == {'so_number': 'NEW', 'contract_no': 'A', 'po_no': '001', 'destination_country': '中国'}
    assert first['items'] == [{**cargo, 'booking_no': 'NEW', 'contract_no': 'A', 'coefficient': 12}]
    second = client.get(path, params={**params, 'contract_no': 'B'}).json()
    assert second['fields'] == {'so_number': 'NEW', 'contract_no': 'B'}
    assert second['items'] == [{'booking_no': 'NEW', 'contract_no': 'B', 'product_code': '03'}]
    with Session(engine) as db:
        saved = db.get(ShippingMailItem, item['id'])
        saved.items_json = json.dumps([{'product_code': '04'}, {'product_code': '05', 'booking_no': 'X,Y'},
                                       {'product_code': '06', 'contract_no': 'A,B'}])
        db.commit()
        assert client.get(path, params=params).json()['items'] == [
            {'booking_no': 'NEW', 'contract_no': 'A', 'product_code': '04'},
        ]
        for source in ('工厂排期', '厂区总排期'):
            saved.warnings_json = json.dumps([f'已按合同号 A 从{source}带出 1 行货物明细'])
            db.commit()
            assert client.get(path, params=params).json()['items'] == []
        db.get(ShippingMailBatch, params['batch_id']).factory_id = 'huaxing'
        db.commit()
        assert client.get(path, params=params).status_code == 404


def test_carriers_are_collected_from_upload_and_sync_for_authorized_site_only(mailbox, monkeypatch):
    client, _ = mailbox
    url = URL + '/mail/carriers'
    raw = booking_email(BOOKING_BODY + 'Carrier: Maersk A/S\n')
    assert _upload_mail(client, HX, ('booking.eml', raw)).status_code == 200
    assert client.get(url, params=HX).json() == {**HX, 'carriers': ['Maersk A/S']}
    for factory in SHIPPING_FACTORIES:
        if factory != 'huaxing':
            assert client.get(url, params={'factory_id': factory}).json()['carriers'] == []

    assert client.put(ACCOUNT, json={**HD, **MAIL, 'enabled': True}).status_code == 200
    fresh = booking_email(BOOKING_BODY + 'Carrier: CMA CGM\n')
    monkeypatch.setattr(accounts, 'fetch_recent', lambda *a, **kw: [
        ('42', 'already-in-hx.eml', raw), ('43', 'new.eml', fresh)])
    assert client.post(ACCOUNT + '/sync', json=HD).json()['run']['confirmed'] == 1
    assert client.get(url, params=HD).json() == {**HD, 'carriers': ['CMA CGM']}
    assert client.get(url, params=HX).json()['carriers'] == ['Maersk A/S']
    client.app.dependency_overrides[get_current_user] = lambda: _user('huadeng')
    assert client.get(url, params=HD).status_code == 200
    assert client.get(url, params=HX).status_code == 403
    assert client.get(url, params={'factory_id': 'huakang-c'}).status_code == 422
    deny = AuthOverrideContext('deny', 'shipping:read', 'deny', 'huadeng', '*')
    client.app.dependency_overrides[get_current_user] = lambda: replace(_user('huadeng'), overrides=(deny,))
    assert client.get(url, params=HD).status_code == 403


def test_carrier_in_mail_body_survives_a_scanned_attachment_and_same_batch_deduplication(mailbox, monkeypatch):
    from app.services.shipping_mail.documents import DocumentText
    client, _ = mailbox
    monkeypatch.setattr('app.services.shipping_mail.pipeline.read_pdf_ocr_text', lambda _: DocumentText('', 1, False))
    latest = EmailMessage()
    latest['Subject'] = 'Carrier instruction'
    latest['Date'] = 'Fri, 16 Oct 2026 02:30:00 +0000'
    latest.set_content(BOOKING_BODY + 'Carrier: HMM\n')
    latest.add_attachment(scan_pdf(), maintype='application', subtype='pdf', filename='scanned.pdf')
    earlier = booking_email(BOOKING_BODY + 'Carrier: hmm\n')  # 09:05 +0800 is 01:05 UTC.
    batch = _upload_mail(client, HX, ('scanned.eml', bytes(latest)), ('earlier.eml', earlier)).json()
    assert {item['fields']['transport_company']: item['status'] for item in batch['items']} == {
        'HMM': 'needs_ocr', 'hmm': 'pending',
    }
    assert client.get(URL + '/mail/carriers', params=HX).json()['carriers'] == ['HMM']


def test_carrier_options_skip_untrusted_legacy_fields_and_mismatched_batches(mailbox):
    client, engine = mailbox
    fields = [
        '{"transport_company":" CMA  CGM "}', '{"transportCompany":"ＣＭＡ cgm"}', '{"transport_company":"HMM"}',
        '{"transport_company":"N/A"}', '{"transport_company":"未识别"}', '{"transport_company":"123"}',
        '{"transport_company":["not text"]}', '{"transport_company":"A;B"}', '[]', 'bad json',
        '{"carrierName":"Dispatch","vessel_name":"ONE HONOLULU","factoryCarrier":"Mapping"}',
        '{"transport_company":"Failed"}', '{"transport_company":"Wrong site"}',
    ]
    own = _upload_mail(client, HX, *[
        (f'item-{i}.eml', booking_email(subject=f'local-{i}')) for i in range(len(fields))
    ]).json()
    foreign = _upload_mail(client, HD, ('other.eml', booking_email(subject='other'))).json()
    with Session(engine) as db:
        for i, (item, raw) in enumerate(zip(own['items'], fields, strict=True)):
            record = db.get(ShippingMailItem, item['id'])
            record.created_at = f'2026-01-{i + 1:02d}'
            record.fields_json = raw
        db.get(ShippingMailItem, own['items'][-2]['id']).status = 'failed'
        db.get(ShippingMailItem, own['items'][-1]['id']).batch_id = foreign['batch']['id']
        db.commit()
    url = URL + '/mail/carriers'
    assert client.get(url, params=HX).json()['carriers'] == ['HMM', 'ＣＭＡ cgm']
    assert client.get(url, params=HD).json()['carriers'] == []


def test_manual_cross_site_copy_requires_review_of_this_factory_and_this_whole_batch(mailbox):
    client, _ = mailbox
    raw = booking_email(subject='HX shipment')
    first = _upload_mail(client, HX, ('private-name.eml', raw)).json()
    original = first['items'][0]
    path = MAIL_BATCHES + '/' + first['batch']['id']
    new = ('local.eml', booking_email(subject='real amendment'))
    copied = ('copy.eml', raw)
    for site in SHIPPING_FACTORIES:
        params = {'factory_id': site}
        if params == HX:
            continue
        review = _upload_mail(client, params, new, copied)
        assert review.status_code == 409
        detail = review.json()['detail']
        assert detail['code'] == 'shipping_duplicate_confirmation' and detail['indices'] == [1]
        assert all(s not in review.text for s in ('private-name', 'HX shipment', 'huaxing', original['id']))
        assert client.get(MAIL_BATCHES, params=params).json()['batches'] == []
        assert client.get(path, params=params).status_code == 404
        assert client.post(path + '/confirm', json={**params, 'item_ids': [original['id']]}).status_code == 404
        assert client.delete(path, params=params).status_code == 404
    token = _upload_mail(client, HD, new, copied).json()['detail']['confirmation']
    assert _upload_mail(client, {'factory_id': 'huakang-a'}, new, copied, confirmation=token).status_code == 409
    assert _upload_mail(client, HD, copied, new, confirmation=token).status_code == 409
    assert _upload_mail(client, HD, ('local.eml', booking_email(subject='changed')), copied,
                        confirmation=token).status_code == 409
    accepted = _upload_mail(client, HD, new, copied, confirmation=token)
    assert accepted.status_code == 200, accepted.text
    items = accepted.json()['items']
    assert len(items) == 2 and all(item['factory_id'] == 'huadeng' for item in items)
    assert items[1]['id'] != original['id'] and items[1]['task_ids'] == []
    retry = _upload_mail(client, HD, copied).json()
    assert retry['duplicates'] == 1 and retry['existing_items'][0]['id'] == items[1]['id']
    assert client.get(path, params=HX).json()['items'][0] == original


@pytest.mark.parametrize('failure', ['needs_ocr', 'failed', 'exception'])
def test_unsuccessful_document_keeps_cross_site_check_and_local_retry(mailbox, monkeypatch, failure):
    from app.services import shipping_mail_service
    from app.services.shipping_mail.documents import DocumentText
    client, _ = mailbox
    raw = scan_pdf()
    monkeypatch.setattr('app.services.shipping_mail.pipeline.read_pdf_ocr_text', lambda _: DocumentText('', 1, False))
    if failure != 'needs_ocr':
        def failed(*args, **kwargs):
            if failure == 'exception':
                raise ValueError('invalid document')
            return {'status': 'failed', 'fields': {}, 'items': [], 'warnings': []}
        monkeypatch.setattr(shipping_mail_service, 'parse_shipping_document', failed)
    first = _upload_mail(client, HX, ('scan.pdf', raw)).json()['items'][0]
    assert first['status'] == ('failed' if failure == 'exception' else failure)
    renamed = ('renamed.pdf', raw)
    review = _upload_mail(client, HD, renamed)
    assert review.status_code == 409 and review.json()['detail']['indices'] == [0]
    assert client.get(MAIL_BATCHES, params=HD).json()['batches'] == []
    monkeypatch.setattr(shipping_mail_service, 'parse_shipping_document',
                        lambda *a, **kw: {'status': 'ok', 'fields': {}, 'items': [], 'warnings': []})
    retried = _upload_mail(client, HX, renamed).json()['items'][0]
    assert retried['id'] != first['id'] and retried['status'] == 'pending'
    assert _upload_mail(client, HX, renamed).json()['existing_items'][0]['id'] == retried['id']


def test_scheduled_and_immediate_sync_skip_foreign_contents_without_subjects_or_tasks(mailbox, monkeypatch):
    client, engine = mailbox
    raw = booking_email(subject='HX private booking')
    original = _upload_mail(client, HX, ('hx.eml', raw)).json()
    for site in SHIPPING_FACTORIES:
        if site == 'huaxing':
            continue
        payload = {**MAIL, 'factory_id': site, 'username': site + '@example.com', 'enabled': True}
        assert client.put(ACCOUNT, json=payload).status_code == 200
    monkeypatch.setattr(imap_worker.settings, 'shipping_mail_imap_enabled', True)
    monkeypatch.setattr(imap_worker, 'SessionLocal', lambda: Session(engine))
    monkeypatch.setattr(imap_worker, 'configured_factories', lambda: list(SHIPPING_FACTORIES))
    monkeypatch.setattr(imap_worker, 'auto_sync_window', lambda _: True)
    monkeypatch.setattr(imap_worker, 'due_for_sync', lambda account, _: account.enabled)
    monkeypatch.setattr(accounts, 'fetch_recent', lambda *a, **kw: [('42', 'SECRET-HX.eml', raw)])
    assert set(imap_worker.run_due_syncs(datetime(2026, 12, 17, 14))) == set(SHIPPING_FACTORIES) - {'huaxing'}
    for site in SHIPPING_FACTORIES:
        if site == 'huaxing':
            continue
        params = {'factory_id': site}
        run, = client.get(ACCOUNT + '/runs', params=params).json()['runs']
        assert run['trigger'] == 'weekly' and run['status'] == 'ok'
        assert (run['fetched'], run['imported'], run['confirmed']) == (1, 0, 0)
        assert '已跳过' in run['message'] and 'SECRET-HX' not in run['message']
        assert client.get(MAIL_BATCHES, params=params).json()['batches'] == []
        assert client.get(URL + '/tasks', params=params).json()['tasks'] == []
        assert client.get(DOCS, params=params).json()['docs'] == []
        with Session(engine) as db:
            assert accounts.get_account(db, site).last_uid == '42'
    # Same SO with changed mail content must still import, even alongside a duplicate.
    fresh = booking_email(subject='local revision')
    monkeypatch.setattr(accounts, 'fetch_recent', lambda *a, **kw: [
        ('43', 'SECRET-HX.eml', raw), ('44', 'local.eml', fresh)])
    run = client.post(ACCOUNT + '/sync', json=HD).json()['run']
    assert (run['status'], run['fetched'], run['imported'], run['confirmed']) == ('ok', 2, 1, 1)
    batches = client.get(MAIL_BATCHES, params=HD).json()['batches']
    assert len(batches) == 1 and batches[0]['filename'] == 'local.eml'
    assert batches[0]['subject'] == 'local revision'
    assert client.get(ACCOUNT + '/runs', params=HX).json()['runs'] == []
    assert client.get(MAIL_BATCHES + '/' + original['batch']['id'], params=HX).json()['items'][0]['status'] == 'pending'
    assert _upload_mail(client, HX, ('pulled.eml', fresh)).status_code == 409


def test_two_sites_cannot_silently_import_one_original_concurrently(mailbox):
    client, _ = mailbox
    raw = booking_email()
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda p: _upload_mail(client, p, ('same.eml', raw)), (HX, HD)))
    assert sorted(response.status_code for response in results) == [200, 409]
    assert sum(len(client.get(MAIL_BATCHES, params=p).json()['batches']) for p in (HX, HD)) == 1


def test_two_mailboxes_fetching_same_original_concurrently_create_one_so(mailbox, monkeypatch):
    from threading import Barrier
    client, _ = mailbox
    for site in (HX, HD):
        assert client.put(ACCOUNT, json={**MAIL, **site, 'username': site['factory_id'] + '@example.com'}).status_code == 200
    raw = booking_email()
    barrier = Barrier(2, timeout=10)

    def fetch(*args, **kwargs):
        barrier.wait()
        return [('63', 'same.eml', raw)]

    monkeypatch.setattr(accounts, 'fetch_recent', fetch)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda p: client.post(ACCOUNT + '/sync', json=p).json()['run'], (HX, HD)))
    assert all(run['status'] == 'ok' and run['fetched'] == 1 for run in results)
    assert sorted((run['imported'], run['confirmed']) for run in results) == [(0, 0), (1, 1)]
    assert sum(len(client.get(URL + '/tasks', params=p).json()['tasks']) for p in (HX, HD)) == 1


def test_other_sites_bad_legacy_item_cannot_supply_subject_or_hold_a_batch_open(mailbox):
    client, engine = mailbox
    own = _upload_mail(client, HX, ('hx.eml', booking_email(subject='local'))).json()
    wrong = _upload_mail(client, HD, ('hd.eml', booking_email(subject='foreign'))).json()
    with Session(engine) as db:
        item = db.get(ShippingMailItem, wrong['items'][0]['id'])
        item.batch_id = own['batch']['id']
        item.created_at = '2000-01-01'
        db.commit()
    assert client.get(MAIL_BATCHES, params=HX).json()['batches'][0]['subject'] == 'local'
    path = MAIL_BATCHES + '/' + own['batch']['id']
    assert client.post(path + '/confirm', json={**HX, 'item_ids': [own['items'][0]['id']]}).status_code == 200
    with Session(engine) as db:
        assert db.get(ShippingMailBatch, own['batch']['id']).status == 'confirmed'


def test_mailbox_exclusive_even_when_manual_and_concurrent(mailbox):
    client, engine = mailbox
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda p: client.put(ACCOUNT, json={**p, **MAIL}), (HX, HD)))
    assert sorted(response.status_code for response in results) == [200, 409]
    winner, other = (HX, HD) if results[0].status_code == 200 else (HD, HX)
    conflict = client.put(ACCOUNT, json={**other, **MAIL, 'host': 'alias.example.com', 'port': 143,
                                         'username': ' DISPATCH@example.com ', 'folder': ' inbox '})
    assert conflict.status_code == 409 and winner['factory_id'] not in conflict.text
    assert client.put(ACCOUNT, json={**other, **MAIL, 'folder': '本厂 邮件'}).status_code == 200
    assert _folder_argument('本厂 邮件').isascii() and _folder_argument('本厂 邮件').startswith('"&')
    with Session(engine) as db:
        # Simulate an old installation where two sites already share an inbox.
        for params in (HX, HD):
            account = accounts.get_account(db, params['factory_id'])
            account.folder = 'INBOX'
            account.enabled = True
        db.commit()
        for params in (HX, HD):
            assert client.post(ACCOUNT + '/test', json=params).status_code == 409
            assert client.post(ACCOUNT + '/sync', json=params).status_code == 409
            with pytest.raises(HTTPException) as blocked:
                accounts.sync_account(db, params['factory_id'], trigger='weekly')
            assert blocked.value.status_code == 409
    assert client.get(ACCOUNT + '/runs', params=HX).json()['runs'] == []


@pytest.mark.parametrize('restore_original', [False, True])
def test_reconfigured_mailbox_rejects_late_messages(mailbox, monkeypatch, restore_original):
    client, engine = mailbox
    assert client.put(ACCOUNT, json={**HX, **MAIL}).status_code == 200

    def fetch(*args, **kwargs):
        for folder in (['New', 'INBOX'] if restore_original else ['New']):
            result = client.put(ACCOUNT, json={**HX, **MAIL, 'password': '', 'folder': folder})
            assert result.status_code == 200
        return [('88', 'stale.eml', b'Subject: Old')]

    monkeypatch.setattr(accounts, 'fetch_recent', fetch)
    run = client.post(ACCOUNT + '/sync', json=HX).json()['run']
    assert run['status'] == 'error' and '配置已变更' in run['message']
    with Session(engine) as db:
        account = accounts.get_account(db, 'huaxing')
        assert (account.folder, account.last_uid, account.last_status) == ('INBOX' if restore_original else 'New', '', 'idle')
    assert client.get(URL + '/mail/batches', params=HX).json()['batches'] == []


def test_raw_history_details_block_cross_site_reuse_and_overwrite(sites):
    client, engine = sites
    draft = {'header': {'contractNo': 'HX-ONLY'}, 'lines': [{'filingCode': 'HX1', 'quantity': 10, 'cartons': 1}]}
    assert client.post(SHEETS + '/export', json={**HX, **draft}).status_code == 200
    assert client.post(SHEETS + '/bulk-truck/export', json={**HX, **draft}).status_code == 200
    sheet, = client.get(SHEETS, params=HX).json()['sheets']
    truck, = client.get(DOCS, params=HX).json()['docs']
    for root, record in ((SHEETS, sheet), (DOCS, truck)):
        detail = client.get(root + '/' + record['id'], params=HX).json()
        assert detail['sourceFactoryId'] == 'huaxing'
        for legacy in (False, True):
            if legacy:
                detail.pop('sourceFactoryId')
            for route in ('/export', '/bulk-truck/export', '/supplement/export'):
                assert client.post(SHEETS + route, json={**HD, **detail}).status_code == 409
    with Session(engine) as db:
        for model in (ShippingGeneratedDoc, ShippingLoadingSheet, ShippingDkDailyNumber):
            assert db.scalar(select(model).where(model.factory_id == 'huadeng')) is None
    assert client.post(SHEETS + '/bulk-truck/export', json={**HD, 'header': {}}).status_code == 200
    local, = client.get(DOCS, params=HD).json()['docs']
    url = DOCS + '/' + local['id']
    original = client.get(url, params=HD).json()
    assert client.patch(url, json={**HD, **draft, 'sourceFactoryId': 'huaxing'}).status_code == 409
    assert client.patch(url, json={**HD, **detail}).status_code == 409
    assert client.get(url, params=HD).json() == original


def test_same_contract_in_two_local_schedules_keeps_distinct_task_ids(sites):
    client, _ = sites
    first, = upload(client, excel()).json()['task_ids']
    second, = upload(client, excel(so='HD-LOCAL'), factory='huadeng').json()['task_ids']
    assert first != second
    for params, task in ((HX, first), (HD, second)):
        row, = client.get(URL + '/schedule/rows', params=params).json()['rows']
        assert row['task_id'] == task and row['contract_no'] == 'CT-01'
        draft = client.post(SHEETS + '/draft', json={**params, 'task_id': task}).json()
        assert client.post(SHEETS + '/export', json={**params, **draft}).status_code == 200
        sheet, = client.get(SHEETS, params=params).json()['sheets']
        assert sheet['task_id'] == task and sheet['number'] == 'W1'


def test_standalone_exports_and_supplement_sources_cannot_be_shared(sites):
    client, _ = sites
    draft = {'header': {}, 'lines': [{'filingCode': 'B1', 'quantity': 10, 'cartons': 1}]}
    ids = set()
    for site in SHIPPING_FACTORIES:
        params = {'factory_id': site}
        assert client.post(SHEETS + '/bulk-truck/export', json={**params, **draft}).status_code == 200
        record, = client.get(DOCS, params=params).json()['docs']
        assert record['task_id'] and record['task_id'] not in ids
        ids.add(record['task_id'])
        if params == HX:
            truck = record
    for source in (truck['id'], truck['task_id']):
        response = client.post(SHEETS + '/supplement/export', json={**HD, **draft, 'taskId': source})
        assert response.status_code == 409
    assert client.post(SHEETS + '/supplement/export', json={**HX, **draft, 'taskId': truck['id']}).status_code == 200
    assert len(client.get(DOCS, params=HD).json()['docs']) == 1


def test_old_opaque_keys_and_stale_local_copies_do_not_bypass_source_check(sites):
    client, engine = sites
    task, = upload(client, excel()).json()['task_ids']
    with Session(engine) as db:
        db.add(ShippingGeneratedDoc(id='gen-stale', task_id=task, factory_id='huadeng', module='supplement',
                                    header_json='{}', lines_json='[]', filename='stale.xlsx', created_by='test', created_at=''))
        db.commit()
    for key in (task, 'legacy:gen-stale', 'task-no-longer-available'):
        assert client.post(SHEETS + '/export', json={**HD, 'taskId': key, 'header': {}}).status_code == 409
    # The historical global key must not cause a partial write or a 500 on the owning side.
    assert client.post(SHEETS + '/supplement/export', json={**HX, 'taskId': task, 'header': {}}).status_code == 409
    assert client.post(DOCS + '/generate', json={**HX, 'task_id': task, 'modules': ['so', 'supplement']}).status_code == 409
    with Session(engine) as db:
        stale, = db.scalars(select(ShippingGeneratedDoc))
        assert (stale.factory_id, stale.filename) == ('huadeng', 'stale.xlsx')
        db.get(ShippingTask, task).id = 'old-key'
        db.commit()
    assert client.post(SHEETS + '/export', json={**HD, 'taskId': 'old-key', 'header': {}}).status_code == 409
    assert client.post(SHEETS + '/export', json={**HX, 'taskId': 'old-key', 'header': {}}).status_code == 200


def test_zuru_edit_keys_do_not_become_task_references_on_conversion(sites):
    client, engine = sites
    task, = upload(client, excel(), factory='huadeng').json()['task_ids']
    with Session(engine) as db:
        for key, source in [('old', ''), ('new', 'export-1'), ('linked', task)]:
            db.add(ShippingGeneratedDoc(id=key, task_id=source, factory_id='huadeng', module='so_zuru',
                                        header_json='{}', lines_json='[]', filename='so.xlsx', created_by='test', created_at=''))
        db.commit()
    for key, editable, transfer in [('old', 'legacy:old', ''), ('new', 'export-1', ''), ('linked', task, task)]:
        url = DOCS + '/' + key
        assert client.get(url, params=HD).json()['task_id'] == editable
        assert client.get(url, params={**HD, 'mail_source': True}).json()['task_id'] == transfer
        assert client.get(url, params=HX).status_code == 404


def test_foreign_task_on_an_old_copy_can_be_reviewed_but_not_reused(sites):
    client, engine = sites
    task, = upload(client, excel()).json()['task_ids']
    with Session(engine) as db:
        for module in ('so_zuru', 'truck_export'):
            db.add(ShippingGeneratedDoc(id='gen-' + module, task_id=task, factory_id='huadeng', module=module,
                                        header_json='{"truckType":"3吨"}', lines_json='[]', filename='old.xlsx',
                                        created_by='test', created_at=''))
        db.commit()
    assert client.get(DOCS + '/gen-so_zuru', params=HD).status_code == 200
    assert client.get(DOCS + '/gen-so_zuru', params={**HD, 'mail_source': True}).status_code == 409
    sources = SHEETS + '/supplement/truck-sources'
    truck, = client.get(sources, params=HD).json()['records']
    assert client.get(sources + '/' + truck['id'], params=HD).status_code == 409
    assert client.post(SHEETS + '/supplement/export', json={
        **HD, 'taskId': 'gen-truck_export', 'header': {},
    }).status_code == 409
    assert len(client.get(DOCS, params=HD).json()['docs']) == 2
