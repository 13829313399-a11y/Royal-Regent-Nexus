import json
from email.message import EmailMessage
from io import BytesIO
from urllib.parse import unquote

import pytest
from openpyxl import load_workbook

from test_identity_changes import client  # noqa: F401 - shared authenticated TestClient fixture

BOOKING_BODY = """\
Booking Amendment
ROSS 700149016
From: Yantian, Guangdong, China
To: Houston, Texas, US
Customer: BuShipping (Shenzhen)
SI Cut Off(截补料时间): 10 月 26, 2026 20:30
CY Cut Off: 10/28/2026 12:00
1*40HQ
"""


def booking_email(body: str = BOOKING_BODY, subject: str = 'BN Amendment') -> bytes:
    message = EmailMessage()
    message['Subject'] = subject
    message['From'] = 'booking@maersk.example'
    message['Date'] = 'Thu, 16 Oct 2026 09:05:18 +0800'
    message.set_content(body)
    return bytes(message)


def scan_pdf() -> bytes:
    canvas = pytest.importorskip('reportlab.pdfgen.canvas')
    import io

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer)
    pdf.rect(40, 40, 400, 400, fill=1)
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def upload(client, factory_id: str, filename: str, data: bytes):
    return client.post(
        '/api/shipping/mail/batches',
        data={'factory_id': factory_id},
        files=[('files', (filename, data, 'message/rfc822'))],
    )


def test_confirmed_sailing_reaches_both_shipping_sheets(client):  # noqa: F811
    params = {'factory_id': 'huaxing'}
    raw = booking_email(f'{BOOKING_BODY}\nVessel/Voyage: EVER EON/0841-004W')
    created = upload(client, 'huaxing', 'sailing.eml', raw).json()
    result = client.post(f"/api/shipping/mail/batches/{created['batch']['id']}/confirm", json={
        **params, 'item_ids': [created['items'][0]['id']], 'modules': ['so', 'truck'],
    })
    assert result.status_code == 200, result.text
    docs = client.get('/api/shipping/generated-docs', params=params).json()['docs']
    assert {doc['module'] for doc in docs} == {'so_dk', 'truck_bulk'}
    for doc in docs:
        url = f"/api/shipping/generated-docs/{doc['id']}"
        header = client.get(url, params={**params, 'mail_source': True}).json()['header']
        assert (header['vessel'], header['voyage']) == ('EVER EON', '0841-004W')
        raw = client.get(url + '/download', params=params).content
        ws = load_workbook(BytesIO(raw)).active
        assert ws['C4' if doc['module'] == 'truck_bulk' else 'C17'].value == 'EVER EON/0841-004W'


def test_mail_preview_import_confirm_and_factory_isolation(client):  # noqa: F811
    raw = booking_email(f'{BOOKING_BODY}\n出口国家：中国\nShipper: Example Toys Ltd.\n'
                        'Thank you for placing your booking with Maersk A/S, as Carrier\n')
    preview = client.post(
        '/api/shipping/mail/preview',
        data={'factory_id': 'huaxing'},
        files={'file': ('booking.eml', raw, 'message/rfc822')},
    )
    assert preview.status_code == 200, preview.text
    fields = preview.json()['fields']
    assert fields['so_number'] == '700149016'
    assert fields['si_deadline'] == '2026-10-26T20:30'
    assert fields['planned_ship_date'] == '2026-10-27'
    assert fields['destination_country'] == '中国'
    assert fields['shipper'] == 'Example Toys Ltd.'
    assert fields['transport_company'] == 'Maersk A/S'

    created = upload(client, 'huaxing', 'booking.eml', raw)
    assert created.status_code == 200, created.text
    body = created.json()
    batch_id = body['batch']['id']
    item_id = body['items'][0]['id']
    assert body['items'][0]['status'] == 'pending'

    detail = client.get(f'/api/shipping/mail/batches/{batch_id}', params={'factory_id': 'huaxing'})
    assert detail.status_code == 200
    assert detail.json()['items'][0]['fields']['so_number'] == '700149016'
    assert client.get(f'/api/shipping/mail/batches/{batch_id}',
                      params={'factory_id': 'huadeng'}).status_code == 404
    assert upload(client, 'huakang-c', 'booking.eml', booking_email()).status_code == 422

    confirmed = client.post(
        f'/api/shipping/mail/batches/{batch_id}/confirm',
        json={'factory_id': 'huaxing', 'item_ids': [item_id], 'modules': ['so', 'truck']},
    )
    assert confirmed.status_code == 200, confirmed.text
    task = confirmed.json()['tasks'][0]
    assert task['so_number'] == '700149016'
    assert task['planned_ship_date'] == '2026-10-27'
    assert task['status'] == 'review'
    assert task['destination_country'] == '中国'
    for module, field in [('so', 'destinationCountry'), ('truck', 'country')]:
        params = {'factory_id': 'huaxing', 'module': module}
        docs = client.get('/api/shipping/generated-docs', params=params).json()['docs']
        doc = next(doc for doc in docs if doc['task_id'] == task['id'])
        generated = client.get(f"/api/shipping/generated-docs/{doc['id']}", params=params)
        assert generated.status_code == 200, generated.text
        assert generated.json()['header'][field] == '中国'
        assert generated.json()['header']['shipper'] == '华兴玩具制品（河源）有限公司'
        source = client.get(f"/api/shipping/generated-docs/{doc['id']}", params={**params, 'mail_source': True})
        assert source.json()['header']['shipper'] == 'Example Toys Ltd.'
        company = 'transport' if module == 'truck' else 'transportCompany'
        assert generated.json()['header'][company] == 'Maersk A/S'
        assert generated.json()['header']['tableName'] == 'Maersk A/S运输，出盐田'
        assert '/' not in generated.json()['filename']
        attachment = client.get(f"/api/shipping/generated-docs/{doc['id']}/download", params=params)
        assert attachment.status_code == 200
        assert attachment.headers['content-type'] == 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        assert unquote(attachment.headers['content-disposition']).endswith('.xlsx')
        workbook = load_workbook(BytesIO(attachment.content))
        sheet, = workbook.worksheets
        assert sheet.title == 'Maersk A_S运输，出盐田'
        assert sheet['A1'].value == '华兴（河源）玩具制品有限公司'
        assert sheet['A3'].value == '发货商: 华兴玩具制品（河源）有限公司'
        assert sheet['I4' if module == 'truck' else 'H4'].value == '运输公司：Maersk A/S'
        assert sheet['C17' if module == 'truck' else 'C15'].value == '700149016'
        assert sheet['C19' if module == 'truck' else 'C14'].value == '盐田'
    schedule = client.get('/api/shipping/schedule/rows', params={'factory_id': 'huaxing'})
    assert schedule.status_code == 200, schedule.text
    assert [(row['task_id'], row['so_number']) for row in schedule.json()['rows']] == [(task['id'], '700149016')]

    again = client.post(
        f'/api/shipping/mail/batches/{batch_id}/confirm',
        json={'factory_id': 'huaxing', 'item_ids': [item_id]},
    )
    assert again.status_code == 409

    tasks = client.get('/api/shipping/tasks', params={'factory_id': 'huaxing'}).json()['tasks']
    assert [row['id'] for row in tasks] == [task['id']]


@pytest.mark.parametrize(('origin', 'override', 'expected', 'detail'), [
    ('出港口：南沙', '', '南沙', ''),
    ('Port of Loading: YANTIAN', '蛇口', '蛇口', ''),
    ('POD: YANTIAN', '', '', ''),
    ('POL: SHEKOU\n码头：MCT (海星港口)', '', '蛇口', 'MCT（海星港口），位于深圳蛇口'),
    ('POL: SHEKOU\n码头：MCT (海星港口)', '南沙', '南沙', ''),
    ('POL: YANTIAN\n码头：盐田国际集装箱码头', '', '盐田', '盐田国际集装箱码头'),
])
def test_loading_port_flows_from_mail_to_both_sheets(client, origin, override, expected, detail):  # noqa: F811
    params = {'factory_id': 'huaxing'}
    raw = booking_email(f'Booking No.: 281773830\nCarrier: Maersk A/S\n{origin}\nCY Cut Off: 12/22/2026 17:00')
    created = upload(client, 'huaxing', 'booking.eml', raw).json()
    before_override = 'MCT（海星港口），位于深圳蛇口' if 'MCT' in origin else detail
    assert created['items'][0].get('origin_port_detail', '') == before_override
    confirmed = client.post(f"/api/shipping/mail/batches/{created['batch']['id']}/confirm", json={
        **params, 'item_ids': [created['items'][0]['id']], 'modules': ['so', 'truck'],
        'fields': {'from_port': override} if override else {},
    })
    assert confirmed.status_code == 200, confirmed.text
    task = confirmed.json()['tasks'][0]
    assert task['port'] == expected
    docs = client.get('/api/shipping/generated-docs', params=params).json()['docs']
    assert {doc['module'] for doc in docs} == {'so_dk', 'truck_bulk'}
    for doc in docs:
        assert doc.get('origin_port_detail', '') == detail
        url = f"/api/shipping/generated-docs/{doc['id']}"
        assert client.get(url, params={'factory_id': 'huadeng', 'mail_source': True}).status_code == 404
        view = client.get(url, params={**params, 'mail_source': True}).json()
        header = view['header']
        assert header.get('originPortDetail', '') == detail
        assert not header.get('useDetailedAddress')
        assert header['originPort'] == expected
        title = 'Maersk A/S运输' + (f'，出{expected}' if expected else '')
        assert header['tableName'] == title
        raw = client.get(url + '/download', params=params).content
        sheet = load_workbook(BytesIO(raw)).active
        assert sheet.title == title.replace('/', '_')
        if doc['module'] == 'truck_bulk':
            assert header['mailSoNumbers'] == ['281773830']
            assert sheet['C17'].value == '281773830'
            assert (sheet['C19'].value or '') == expected
            assert '客上车' not in str(sheet['F3'].value)
        else:
            assert (sheet['C14'].value or '') == expected


def test_previous_mail_drafts_use_named_terminal_without_modifying_saved_sheets(client):  # noqa: F811
    from app.db import SessionLocal
    from app.models.shipping_mail import ShippingGeneratedDoc

    params = {'factory_id': 'huaxing'}
    raw = booking_email('Booking No.: 281773830\nCarrier: Maersk A/S\nPOL: SHEKOU\n码头：MCT (海星港口)\nCY Cut Off: 12/22/2026 17:00')
    created = upload(client, 'huaxing', 'booking.eml', raw).json()
    confirmed = client.post(f"/api/shipping/mail/batches/{created['batch']['id']}/confirm", json={
        **params, 'item_ids': [created['items'][0]['id']], 'modules': ['so', 'truck'],
    })
    assert confirmed.status_code == 200, confirmed.text
    docs = client.get('/api/shipping/generated-docs', params=params).json()['docs']
    assert {doc['module'] for doc in docs} == {'so_dk', 'truck_bulk'}
    for doc in docs:
        url = f"/api/shipping/generated-docs/{doc['id']}"
        with SessionLocal() as db:
            row = db.get(ShippingGeneratedDoc, doc['id'])
            header = json.loads(row.header_json)
            header.pop('originPortDetail', None)
            header.update(originPort='蛇口', tableName='Maersk A/S运输，出蛇口')
            if doc['module'] == 'truck_bulk':
                header['warehouseAddress'] = '蛇口'
            row.header_json = json.dumps(header)
            db.commit()
        view = client.get(url, params={**params, 'mail_source': True}).json()
        assert view['header']['originPortDetail'] == 'MCT（海星港口），位于深圳蛇口'
        assert view['header']['originPort'] == '蛇口'
        assert view['header']['tableName'] == 'Maersk A/S运输，出蛇口'
        if doc['module'] == 'truck_bulk':
            assert view['header']['warehouseAddress'] == '蛇口'
        original = client.get(url, params=params).json()
        assert original['header']['originPort'] == '蛇口' and 'originPortDetail' not in original['header']
        with SessionLocal() as db:
            row = db.get(ShippingGeneratedDoc, doc['id'])
            header['originPortDetail'] = ''
            row.header_json = json.dumps(header)
            db.commit()
        recovered = client.get(url, params={**params, 'mail_source': True}).json()
        assert recovered['header']['originPortDetail'] == 'MCT（海星港口），位于深圳蛇口'
        assert client.get(url, params=params).json()['header']['originPortDetail'] == ''
        with SessionLocal() as db:
            row = db.get(ShippingGeneratedDoc, doc['id'])
            header.update(originPort='', carrierName='', tableName='自定标题')
            row.header_json = json.dumps(header)
            db.commit()
        saved = client.get(url, params={**params, 'mail_source': True}).json()
        assert saved['header']['originPort'] == '' and saved['header']['tableName'] == '自定标题'
        assert not saved['header'].get('originPortDetail')


def test_reupload_recovers_missing_carrier_only_for_authorized_original_mail_without_rewriting_exports(client, monkeypatch):  # noqa: F811
    from app.db import SessionLocal
    from app.models.shipping_mail import ShippingGeneratedDoc, ShippingMailItem, ShippingTask
    from app.services import shipping_loading, shipping_mail_service
    from app.services.shipping_mail import pipeline
    from app.services.shipping_mail.documents import DocumentText

    raw = b'original booking for carrier recovery'
    text = f'{BOOKING_BODY}\nThank you for placing your booking with Maersk A/S, as Carrier'
    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda _: DocumentText(text, 1, False))
    params = {'factory_id': 'huaxing'}
    uploaded = upload(client, 'huaxing', 'carrier-recovery.pdf', raw).json()
    item, = uploaded['items']
    batch = uploaded['batch']['id']
    confirmed = client.post(f'/api/shipping/mail/batches/{batch}/confirm', json={
        **params, 'item_ids': [item['id']], 'modules': ['so', 'truck'],
    }).json()
    task_id = confirmed['tasks'][0]['id']
    docs = client.get('/api/shipping/generated-docs', params=params).json()['docs']
    legacy = {'so_dk': ('transportCompany', '成隆达'), 'truck_bulk': ('transport', '建联派')}
    assert {doc['module'] for doc in docs} == set(legacy)
    # The old parser missed the company and the templates supplied unrelated defaults.
    with SessionLocal() as db:
        old_mail = db.get(ShippingMailItem, item['id'])
        original = json.loads(old_mail.fields_json)
        original.pop('transport_company')
        original['parser_version'] = '2026-11-23.p9'
        old_mail.fields_json = json.dumps(original)
        for doc in docs:
            row = db.get(ShippingGeneratedDoc, doc['id'])
            key, default = legacy[row.module]
            header = json.loads(row.header_json)
            header.update({key: default, 'tableName': f'{default}运输，出盐田'})
            row.header_json = json.dumps(header)
            if row.module == 'so_dk':
                row.filename = shipping_loading.sheet_filename(header)
        db.commit()

    def retry():
        result = upload(client, 'huaxing', 'identical-copy.pdf', raw).json()
        assert result['batch'] is None and result['duplicates'] == 1 and not result['items']
        existing, = result['existing_items']
        assert existing['id'] == item['id'] and existing['task_ids'] == [task_id]
        return existing

    warning = upload(client, 'huadeng', 'other.pdf', raw)
    assert warning.status_code == 409
    assert warning.json()['detail']['indices'] == [0]
    confirmed_copy = client.post('/api/shipping/mail/batches', data={
        'factory_id': 'huadeng', 'duplicate_confirmation': warning.json()['detail']['confirmation'],
    }, files={'files': ('other.pdf', raw)})
    assert confirmed_copy.status_code == 200
    assert confirmed_copy.json()['items'][0]['id'] != item['id']
    decide = shipping_mail_service.authorization_decision
    for restricted in ('shipping:write', 'shipping:confirm'):
        with monkeypatch.context() as patch:
            patch.setattr(shipping_mail_service, 'authorization_decision',
                          lambda user, permission, factory: (False,) if permission == restricted else decide(user, permission, factory))
            assert retry()['fields'] == original

    repaired = retry()
    assert repaired['fields'] == {**original, 'transport_company': 'Maersk A/S'}
    assert repaired['rule_trace'][-1]['rule_id'] == 'SHIP-TRANSPORT-RECOVER'
    assert retry() == repaired
    with SessionLocal() as db:
        db.get(ShippingTask, task_id).so_number = 'OTHER-SO'
        db.commit()
        for doc in docs:
            key, default = legacy[doc['module']]
            url = f"/api/shipping/generated-docs/{doc['id']}"
            assert client.get(url, params={**params, 'mail_source': True}).json()['header'][key] == default
        db.get(ShippingTask, task_id).so_number = original['so_number']
        db.commit()
    for doc in docs:
        key, default = legacy[doc['module']]
        url = f"/api/shipping/generated-docs/{doc['id']}"
        assert client.get(url, params={**params, 'factory_id': 'huadeng', 'mail_source': True}).status_code == 404
        source = client.get(url, params={**params, 'mail_source': True}).json()
        assert source['header'][key] == 'Maersk A/S'
        assert source['header']['tableName'] == 'Maersk A/S运输，出盐田'
        saved = client.get(url, params=params).json()
        assert saved['header'][key] == default
        assert saved['header']['tableName'] == f'{default}运输，出盐田'
        if doc['module'] == 'so_dk':
            assert 'Maersk A_S' in source['filename'] and default in saved['filename']
        assert client.patch(url, json={**params, 'header': saved['header'], 'lines': saved['lines']}).status_code == 200
        assert client.get(url, params={**params, 'mail_source': True}).json()['header'][key] == default
    assert len(client.get('/api/shipping/tasks', params=params).json()['tasks']) == 1


def test_cosco_reupload_repairs_the_same_record_and_supplies_both_headers(client, monkeypatch):  # noqa: F811
    from app.db import SessionLocal
    from app.models.shipping_mail import ShippingMailItem
    from app.services.shipping_mail import pipeline
    from app.services.shipping_mail.documents import DocumentText

    text = """Booking Confirmation
订舱确认书
FROM: COSCO SHIPPING Lines South-China Co., Ltd.
所有SOC箱现行码头政策是要求case by case向
订舱号: COSU9508290536
装港(挂靠码头): 盐田国际集装箱码头YANTIAN ETA: 20 Jul 2026 20:00(CST)
卸港: Felixstowe
SI Cut Off: 07/17/2026 10:00
CY Cut Off: 07/18/2026 12:00
1*40HQ"""
    monkeypatch.setattr(pipeline, 'read_pdf_text', lambda _: DocumentText(text, 1, False))
    params = {'factory_id': 'huaxing'}

    def reupload():
        return upload(client, 'huaxing', 'cosco.pdf', b'cosco booking for recovery').json()

    batch = reupload()
    item, = batch['items']
    old = '政策是要求case by case向'
    with SessionLocal() as db:
        row = db.get(ShippingMailItem, item['id'])
        fields = json.loads(row.fields_json)
        fields.pop('transport_company')
        fields.pop('booking_issuer')
        fields.pop('terminal_source')
        fields.update(terminal=old, table_name=f'{old}SO排期表', parser_version='2026-12-15.p11')
        row.fields_json = json.dumps(fields)
        db.commit()

    repaired = reupload()
    assert repaired['batch'] is None and repaired['duplicates'] == 1 and not repaired['items']
    existing, = repaired['existing_items']
    assert existing['id'] == item['id'] and existing['status'] == 'pending'
    assert existing['fields']['terminal'] == '盐田国际集装箱码头'
    assert existing['fields']['table_name'] == '盐田国际集装箱码头SO排期表'
    assert existing['fields']['booking_issuer'] == 'COSCO SHIPPING Lines South-China Co., Ltd.'
    assert existing['fields']['transport_company'] == 'COSCO SHIPPING Lines'
    assert existing['rule_trace'][-1]['result']['previous_terminal'] == old
    assert reupload() == repaired
    confirmed = client.post(f"/api/shipping/mail/batches/{batch['batch']['id']}/confirm", json={
        **params, 'item_ids': [existing['id']], 'modules': ['so', 'truck'],
    })
    assert confirmed.status_code == 200, confirmed.text
    docs = client.get('/api/shipping/generated-docs', params=params).json()['docs']
    assert {doc['module'] for doc in docs} == {'so_dk', 'truck_bulk'}
    for doc in docs:
        header = client.get(f"/api/shipping/generated-docs/{doc['id']}", params=params).json()['header']
        assert header['transport' if doc['module'] == 'truck_bulk' else 'transportCompany'] == 'COSCO SHIPPING Lines'
        assert header['tableName'] == 'COSCO SHIPPING Lines运输，出盐田'


def test_cosco_recovery_preserves_manually_assigned_values():
    from app.models.shipping_mail import ShippingMailItem
    from app.services.shipping_mail_service import _recover_transport

    fresh = {'so_number': 'COSU1234567890', 'transport_company': 'COSCO SHIPPING Lines',
             'booking_issuer': 'COSCO SHIPPING Lines South-China Co., Ltd.', 'port': '盐田',
             'terminal': '盐田国际集装箱码头', 'terminal_source': 'label', 'table_name': '盐田国际集装箱码头SO排期表'}
    parsed = ShippingMailItem(status='pending', filename='copy.eml', fields_json=json.dumps(fresh))
    for terminal in ('指定码头', '政策是要求case by case向'):
        original = {'so_number': fresh['so_number'], 'terminal': terminal,
                    'transport_company': '指定公司', 'table_name': '手填标题'}
        previous = ShippingMailItem(status='confirmed', filename='old.eml', fields_json=json.dumps(original), trace_json='[]')
        _recover_transport(previous, parsed, 'tester')
        result = json.loads(previous.fields_json)
        assert result['transport_company'] == '指定公司' and result['table_name'] == '手填标题'
        assert result['terminal'] == ('指定码头' if terminal == '指定码头' else fresh['terminal'])


def test_transport_recovery_keeps_manual_values_and_requires_the_same_booking_and_file_type():
    from app.models.shipping_mail import ShippingMailItem
    from app.services.shipping_mail_service import _recover_transport

    parsed = ShippingMailItem(status='pending', filename='copy.eml', fields_json=json.dumps({
        'so_number': '12345678', 'transport_company': 'Maersk A/S',
    }))
    previous = ShippingMailItem(status='pending', filename='booking.EML', trace_json='[]')
    for fields in [
        {'so_number': '12345678', 'transport_company': '客户指定车队'},
        {'so_number': '12345678', 'transportCompany': '客户指定车队'},
        {'so_number': '87654321'},
    ]:
        previous.fields_json = json.dumps(fields)
        _recover_transport(previous, parsed, 'tester')
        assert json.loads(previous.fields_json) == fields
    previous.fields_json = json.dumps({'so_number': '12345678'})
    parsed.filename = 'copy.pdf'
    _recover_transport(previous, parsed, 'tester')
    assert 'transport_company' not in json.loads(previous.fields_json)
    parsed.filename = 'copy.eml'
    _recover_transport(previous, parsed, 'tester')
    assert json.loads(previous.fields_json)['transport_company'] == 'Maersk A/S'


def test_huakang_a_schedule_skips_booking_placeholders_and_po_only_packing_lines(client):  # noqa: F811
    from openpyxl import Workbook

    factory = 'huakang-a'
    params = {'factory_id': factory}
    booking = upload(client, factory, 'booking.eml', booking_email()).json()
    confirmed = client.post(
        f"/api/shipping/mail/batches/{booking['batch']['id']}/confirm",
        json={**params, 'item_ids': [booking['items'][0]['id']], 'modules': ['so']},
    )
    assert confirmed.status_code == 200, confirmed.text
    task_id = confirmed.json()['tasks'][0]['id']
    docs = client.get('/api/shipping/generated-docs', params={**params, 'module': 'so'}).json()['docs']
    doc = next(doc for doc in docs if doc['task_id'] == task_id)
    assert client.get('/api/shipping/schedule/rows', params=params).json() == {'rows': [], 'tasks': 0}

    book = Workbook()
    book.active.append(['订舱号', '货号', '数量', '合同号', '客户PO'])
    book.active.append(['B1', 'SKIP', 3, '', 'PO-1'])
    book.active.append(['B1', 'KEEP', 4, '00042/10', 'PO-2'])
    buffer = BytesIO()
    book.save(buffer)
    batch = upload(client, factory, 'packing.xlsx', buffer.getvalue()).json()
    item, = batch['items']
    assert item['packing_schedule_rows'] == 1 and len(item['items']) == 2
    url = f"/api/shipping/mail/batches/{batch['batch']['id']}/packing-schedule"
    for _ in range(2):
        imported = client.post(url, json={**params, 'item_id': item['id']})
        assert imported.status_code == 200, imported.text
        assert [line['product_code'] for line in imported.json()['tasks'][0]['items']] == ['KEEP']
    schedule = client.get('/api/shipping/schedule/rows', params=params).json()
    assert schedule['tasks'] == 1 and [r['contract_no'] for r in schedule['rows']] == ['00042/10']
    assert client.get(f"/api/shipping/generated-docs/{doc['id']}", params=params).status_code == 200


def test_bulk_truck_export_and_history_use_xlsx_when_template_is_unavailable(client, monkeypatch, tmp_path):  # noqa: F811
    from app.services import shipping_bulk_truck

    monkeypatch.setattr(shipping_bulk_truck, 'BULK_TEMPLATE', tmp_path / 'missing.xls')
    params = {'factory_id': 'huaxing'}
    exported = client.post('/api/shipping/loading-sheets/bulk-truck/export', json={
        **params, 'header': {'tableName': '散货车单'}, 'lines': [{'filingCode': 'ABC01'}],
    })
    docs = client.get('/api/shipping/generated-docs', params={**params, 'module': 'truck_export'}).json()['docs']
    assert len(docs) == 1
    history = client.get(f"/api/shipping/generated-docs/{docs[0]['id']}/download", params=params)
    for response in (exported, history):
        assert response.status_code == 200
        assert response.headers['content-type'] == 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        assert unquote(response.headers['content-disposition']).endswith('.xlsx')
        workbook = load_workbook(BytesIO(response.content))
        assert workbook.active['E7'].value == 'ABC01'
        assert workbook.active['C17'].value is None
        workbook.close()


def test_cfs_image_record_keeps_original_rows_and_ocr_on_reopen_and_retry(client, monkeypatch):  # noqa: F811
    from app.services.shipping_mail.documents import ImageText
    from app.services.shipping_mail import pipeline

    rows = [
        ['CFS SO NO', 'Po#', 'CLIENT', 'Item #', '箱', '卡板', '毛重', 'CBM', '廠名', 'CLOSING'],
        ['SBK0000123456', '00057', 'WMC', '00420', '10', '', '12.35', '0.6', 'NA', '12/11-12'],
        ['SBK0000123457', '00059', 'WMU', '00019', '6', '', '3.8', '0.25', 'WH', '12/14-16'],
        ['SBK0000123456', '00060', 'WMC', '00421', '3', '1', '5', '0.35', 'NA', '12/11-12'],
    ]
    ocr_text = 'CFS SO NO PO# CLIENT ITEM # CARTONS GROSS WEIGHT CBM CLOSING'
    monkeypatch.setattr(pipeline, 'read_image_ocr_text', lambda _raw: ImageText(ocr_text, rows))
    raw = b'synthetic CFS image bytes'
    saved = client.post('/api/shipping/mail/batches', data={'factory_id': 'huaxing'}, files=[
        ('files', ('CFS.png', raw, 'image/png')),
        ('files', ('CFS-copy.png', raw, 'image/png')),
    ])
    assert saved.status_code == 200, saved.text
    batch = saved.json()['batch']
    item, = saved.json()['items']
    assert saved.json()['duplicates'] == 1
    assert item['status'] == 'needs_review'
    assert item['packing_schedule_rows'] == 3
    assert [row['booking_no'] for row in item['items']] == ['SBK0000123456', 'SBK0000123457', 'SBK0000123456']
    assert item['attachments'][0]['layout'] == 'cfs_packing_list'
    assert item['attachments'][0]['text'] == ocr_text

    detail = f"/api/shipping/mail/batches/{batch['id']}"
    assert client.get(detail, params={'factory_id': 'huaxing'}).json()['items'] == [item]
    assert client.get(detail, params={'factory_id': 'huadeng'}).status_code == 404
    duplicate = upload(client, 'huaxing', 'CFS-copy.png', raw)
    assert duplicate.status_code == 200
    assert duplicate.json() == {'batch': None, 'items': [], 'existing_items': [item], 'duplicates': 1}
    assert client.get('/api/shipping/mail/batches', params={'factory_id': 'huaxing'}).json()['batches'][0]['id'] == batch['id']
    assert client.get('/api/shipping/tasks', params={'factory_id': 'huaxing'}).json()['tasks'] == []

    payload = {'factory_id': 'huaxing', 'item_id': item['id']}
    url = f'{detail}/packing-schedule'
    assert client.post(url, json={**payload, 'factory_id': 'huadeng'}).status_code == 404
    imported = client.post(url, json=payload)
    assert imported.status_code == 200, imported.text
    first, second = imported.json()['tasks']
    assert first['items'] == [item['items'][0], item['items'][2]]
    assert second['items'] == [item['items'][1]]
    assert first['planned_ship_date'] == second['planned_ship_date'] == ''
    assert imported.json()['batch']['status'] == 'confirmed'
    assert client.post(url, json=payload).json()['tasks'] == [first, second]
    reopened, = client.get(detail, params={'factory_id': 'huaxing'}).json()['items']
    assert reopened['status'] == 'confirmed'
    assert reopened['task_ids'] == [first['id'], second['id']]

    params = {'factory_id': 'huaxing'}
    schedule = client.get('/api/shipping/schedule/rows', params=params)
    assert schedule.status_code == 200, schedule.text
    assert schedule.json()['tasks'] == 2
    assert {(row['so_number'], row['contract_no'], row['product_code']) for row in schedule.json()['rows']} == {
        ('SBK0000123456', '00057', '00420'), ('SBK0000123457', '00059', '00019'), ('SBK0000123456', '00060', '00421'),
    }
    matched, = client.get('/api/shipping/schedule/rows', params={
        **params, 'contract_no': '00059', 'product_code': '00019',
    }).json()['rows']
    assert (matched['customer_po'], matched['cartons'], matched['gross_weight'], matched['cbm']) == ('00059', 6, 3.8, 0.25)
    assert (matched['customer'], matched['remark'], matched['shipping_note']) == ('WMU', 'WH', '12/14-16')
    assert client.get('/api/shipping/schedule/rows', params={'factory_id': 'huadeng'}).json()['rows'] == []

    from openpyxl import Workbook

    workbook = Workbook()
    workbook.active.append(rows[0])
    workbook.active.append(rows[1])
    buffer = BytesIO()
    workbook.save(buffer)
    attachment = buffer.getvalue()
    message = EmailMessage()
    message['Subject'] = 'Booking Amendment'
    message.set_content(BOOKING_BODY.replace('700149016', '700149017'))
    message.add_attachment(attachment, maintype='application', subtype='vnd.openxmlformats-officedocument.spreadsheetml.sheet', filename='packing.xlsx')
    ordinary = upload(client, 'huaxing', 'ordinary.eml', bytes(message)).json()
    ordinary_item, = ordinary['items']
    assert ordinary_item['items'][0]['product_code'] == '00420'
    assert ordinary_item['packing_schedule_rows'] == 0
    ordinary_url = f"/api/shipping/mail/batches/{ordinary['batch']['id']}"
    assert client.post(f'{ordinary_url}/packing-schedule', json={**payload, 'item_id': ordinary_item['id']}).status_code == 422
    ordinary_confirmation = client.post(f'{ordinary_url}/confirm', json={**params, 'item_ids': [ordinary_item['id']]})
    assert ordinary_confirmation.status_code == 200, ordinary_confirmation.text
    ordinary_task, = ordinary_confirmation.json()['tasks']
    assert ordinary_task['so_number'] == '700149017'
    assert ordinary_task['id'] not in (first['id'], second['id'])
    assert client.post(url, json=payload).json()['tasks'] == [first, second]

    packing = upload(client, 'huaxing', 'packing.xlsx', attachment).json()
    packing_item, = packing['items']
    assert packing_item['packing_schedule_rows'] == 1
    packing_url = f"/api/shipping/mail/batches/{packing['batch']['id']}/packing-schedule"
    packing_confirmation = client.post(packing_url, json={**payload, 'item_id': packing_item['id']})
    assert packing_confirmation.status_code == 200, packing_confirmation.text
    assert packing_confirmation.json()['tasks'][0]['so_number'] == 'SBK0000123456'

    monkeypatch.setattr(pipeline, 'read_image_ocr_text', lambda _raw: ImageText(ocr_text, []))
    incomplete = upload(client, 'huaxing', 'Incomplete-CFS.png', b'incomplete CFS image bytes')
    assert incomplete.status_code == 200
    incomplete_item, = incomplete.json()['items']
    assert incomplete_item['status'] == 'needs_review'
    assert incomplete_item['items'] == []
    incomplete_url = f"/api/shipping/mail/batches/{incomplete.json()['batch']['id']}/packing-schedule"
    assert client.post(incomplete_url, json={**payload, 'item_id': incomplete_item['id']}).status_code == 422
    retried = upload(client, 'huaxing', 'Incomplete-CFS-copy.png', b'incomplete CFS image bytes')
    assert retried.status_code == 200
    assert retried.json()['existing_items'] == [incomplete_item]


def test_scanned_and_incomplete_mail_need_manual_entry(client, monkeypatch):  # noqa: F811
    from app.services.shipping_mail.documents import DocumentText
    monkeypatch.setattr('app.services.shipping_mail.pipeline.read_pdf_ocr_text', lambda _: DocumentText('', 1, False))
    scanned = upload(client, 'huaxing', 'scan.pdf', scan_pdf())
    assert scanned.status_code == 200, scanned.text
    scanned_body = scanned.json()
    item = scanned_body['items'][0]
    assert item['status'] == 'needs_ocr'
    assert any('扫描件' in warning for warning in item['warnings'])
    blocked = client.post(
        f"/api/shipping/mail/batches/{scanned_body['batch']['id']}/confirm",
        json={'factory_id': 'huaxing', 'item_ids': [item['id']]},
    )
    assert blocked.status_code == 409

    plain = upload(client, 'huaxing', 'plain.eml', booking_email('请查收附件，谢谢。', subject='请查收'))
    plain_body = plain.json()
    missing_so = client.post(
        f"/api/shipping/mail/batches/{plain_body['batch']['id']}/confirm",
        json={'factory_id': 'huaxing', 'item_ids': [plain_body['items'][0]['id']]},
    )
    assert missing_so.status_code == 422
    assert 'SO/BN' in missing_so.text


def test_manual_entry_validation_and_task_state(client):  # noqa: F811
    payload = {
        'factory_id': 'huaxing',
        'fields': {'so_number': '4501234567', 'cutoff_date': '2026-11-20T17:00', 'shipment_mode': 'warehouse'},
        'items': [{'key': '1', 'cbm': 40, 'product_code': 'A-1'}],
        'warehouse_trips': [{'warehouse': '裕泰仓', 'cargo_keys': ['1'], 'vehicle_type': '1*3T'}],
    }
    over_cap = client.post('/api/shipping/tasks', json=payload)
    assert over_cap.status_code == 422
    assert '35 CBM' in over_cap.text

    payload['items'] = [{'key': '1', 'cbm': 20, 'product_code': 'A-1'}]
    created = client.post('/api/shipping/tasks', json=payload)
    assert created.status_code == 200, created.text
    task = created.json()['task']
    assert task['planned_ship_date'] == '2026-11-19'

    no_date = client.post('/api/shipping/tasks', json={
        'factory_id': 'huaxing', 'fields': {'so_number': '4509999999'}, 'items': [],
    })
    assert no_date.status_code == 422
    assert '出货日' in no_date.text

    assert client.post(f"/api/shipping/tasks/{task['id']}/status",
                       json={'factory_id': 'huaxing', 'status': 'shipment'}).status_code == 200
    assert client.post(f"/api/shipping/tasks/{task['id']}/status",
                       json={'factory_id': 'huaxing', 'status': 'waiting'}).status_code == 409
    assert client.post(f"/api/shipping/tasks/{task['id']}/status",
                       json={'factory_id': 'huaxing', 'status': 'completed'}).status_code == 200
