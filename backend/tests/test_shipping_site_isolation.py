"""Exercise the shipping router across sites with an authorized multi-site user."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import unquote

import pytest
from fastapi import HTTPException
from sqlalchemy import select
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
