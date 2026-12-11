from datetime import datetime
from email.message import EmailMessage
from io import BytesIO

from openpyxl import Workbook
import xlwt

from test_identity_changes import client  # noqa: F401 - shared authenticated TestClient fixture


def build_email() -> bytes:
    message = EmailMessage()
    message['Subject'] = 'Re:DK盐田W62柜 (1)出货资料/通关一体化资料'
    message['From'] = 'shipping@example.com'
    message.set_content('请查收柜装箱单。')
    message.add_attachment(b'PK\x03\x04fake-xls', maintype='application',
                           subtype='vnd.ms-excel', filename='华兴DKW62柜装箱单.xls')
    return bytes(message)


def test_upload_stores_customs_documents_and_unread_count(client):  # noqa: F811
    created = client.post(
        '/api/shipping/mail/batches',
        data={'factory_id': 'huaxing'},
        files=[('files', ('customs.eml', build_email(), 'message/rfc822'))],
    )
    assert created.status_code == 200, created.text

    docs = client.get('/api/shipping/customs-docs', params={'factory_id': 'huaxing'})
    assert docs.status_code == 200, docs.text
    body = docs.json()
    assert body['unread'] == 1
    assert body['docs'][0]['filename'] == '华兴DKW62柜装箱单.xls'
    assert '通关一体化资料' in body['docs'][0]['subject']

    download = client.get(f"/api/shipping/customs-docs/{body['docs'][0]['id']}/download",
                          params={'factory_id': 'huaxing'})
    assert download.status_code == 200
    assert download.content.startswith(b'PK')

    marked = client.post('/api/shipping/customs-docs/read', json={'factory_id': 'huaxing'})
    assert marked.status_code == 200
    assert marked.json()['marked'] == 1
    assert client.get('/api/shipping/customs-docs', params={'factory_id': 'huaxing'}).json()['unread'] == 0


def test_customs_preview_uses_browser_content_and_factory_scope(client, monkeypatch):  # noqa: F811
    def forbidden_launch(*args, **kwargs):
        raise AssertionError('The preview must never start an operating system application')

    monkeypatch.setattr('app.services.file_open.open_bytes', forbidden_launch)
    pdf = b'%PDF-1.7\n%%EOF'
    workbook = Workbook()
    workbook.active.title = '装箱清单'
    workbook.active.append(['出货单号', 'ABC007', 12, datetime(2026, 12, 8)])
    workbook.active['C1'].number_format = '00000'
    for index in range(10):
        workbook.create_sheet(f'隐藏 {index}', index).sheet_state = 'hidden'
    workbook.active = workbook['装箱清单']
    buffer = BytesIO()
    workbook.save(buffer)
    workbook.close()
    legacy = xlwt.Workbook()
    legacy_sheet = legacy.add_sheet('旧版装箱单')
    legacy_sheet.write(0, 0, 12, xlwt.easyxf(num_format_str='00000'))
    legacy_sheet.write(0, 1, datetime(2026, 12, 8), xlwt.easyxf(num_format_str='yyyy-mm-dd'))
    legacy_buffer = BytesIO()
    legacy.save(legacy_buffer)

    message = EmailMessage()
    message['Subject'] = 'DK盐田W63柜 通关一体化资料'
    message['From'] = 'shipping@example.com'
    message.set_content('请查收装箱单。')
    for filename, content in (
        ('装箱单.xlsx', buffer.getvalue()), ('装箱单.xls', legacy_buffer.getvalue()),
        ('装箱单.pdf', pdf), ('错误.xlsx', b'broken'), ('错误.pdf', b'broken'),
    ):
        message.add_attachment(content, maintype='application', subtype='octet-stream', filename=filename)

    factory = {'factory_id': 'huaxing'}
    uploaded = client.post('/api/shipping/mail/batches', data=factory,
                           files=[('files', ('preview.eml', bytes(message), 'message/rfc822'))])
    assert uploaded.status_code == 200, uploaded.text
    files = {doc['filename']: doc['id'] for doc in client.get('/api/shipping/customs-docs', params=factory).json()['docs']}

    def route(filename, action='preview'):
        return f'/api/shipping/customs-docs/{files[filename]}/{action}'

    spreadsheet = client.post(route('装箱单.xlsx'), params=factory)
    assert spreadsheet.status_code == 200, spreadsheet.text
    sheets = spreadsheet.json()['sheets']
    assert [sheet['name'] for sheet in sheets] == ['装箱清单']
    assert sheets[0]['rows'][0][:4] == ['出货单号', 'ABC007', '00012', '2026-12-08']
    legacy_preview = client.post(route('装箱单.xls'), params=factory)
    assert legacy_preview.status_code == 200, legacy_preview.text
    assert legacy_preview.json()['sheets'][0]['rows'][0] == ['00012', '2026-12-08']
    assert client.post(route('装箱单.xlsx'), params={'factory_id': 'huadeng'}).status_code == 404
    assert client.post(route('错误.xlsx'), params=factory).status_code == 422
    assert client.get(route('错误.pdf'), params=factory).status_code == 422

    preview = client.get(route('装箱单.pdf'), params=factory)
    assert preview.status_code == 200
    assert preview.content == pdf
    assert preview.headers['content-type'] == 'application/pdf'
    assert preview.headers['content-disposition'].startswith('inline')
    assert preview.headers['x-content-type-options'] == 'nosniff'
    download = client.get(route('装箱单.pdf', 'download'), params=factory)
    assert download.content == pdf
    assert download.headers['content-disposition'].startswith('attachment')
