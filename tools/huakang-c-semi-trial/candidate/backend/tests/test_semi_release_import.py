"""Workbook upload and accounting boundaries for semi release imports."""
import importlib
from io import BytesIO
from uuid import uuid4

from openpyxl import Workbook, load_workbook
import xlwt

from test_molding_sample_api import login_as
from test_semi_rework_and_closures import snapshot, submit
from test_warehouse_operations import workspace
from warehouse_location_fixtures import make_client


URL = '/api/warehouse-operations/semi/release-imports'
FACTORY = {'factory_id': 'huakang-c'}
DATE = '2026-07-18'
WPS = ['生产单号', '产品编码', '款式名', '部位', '布标', '放产数', '入库数', '正单欠数', '结存']


def workbook(headers, rows, suffix='xlsx'):
    stream = BytesIO()
    if suffix == 'xls':
        book = xlwt.Workbook()
        sheet = book.add_sheet('放产明细')
        for index, row in enumerate([headers, *rows]):
            for column, value in enumerate(row):
                sheet.write(index, column, value)
    else:
        book = Workbook()
        book.active.title = '放产明细'
        book.active.append(headers)
        for row in rows:
            book.active.append(row)
    book.save(stream)
    return stream.getvalue()


def upload(client, action, content, filename='测试放产.xlsx', status=200, **form):
    defaults = dict(source_no='FC-20260718', business_date=DATE, process_state='GX-02', unit='件')
    res = client.post(f'{URL}/{action}', files={'file': (filename, content)},
                      data={**FACTORY, **defaults, **form})
    assert res.status_code == status, res.text
    return res.json()


def test_template_import_idempotency_and_reorder(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        res = client.get(f'{URL}/template', params=FACTORY)
        assert res.status_code == 200 and '.xlsx' in res.headers['content-disposition']
        book = load_workbook(BytesIO(res.content))
        sheet = book['放产明细']
        assert sheet['D2'].number_format == '@' and sheet['C2'].number_format == '@'
        cols = {cell.value: cell.column for cell in sheet[1]}
        for k, value in {'来源明细编号': '0001', '生产单号': '00015', '产品编码': '00012',
                         '名称规格': '检验样件', '部位': '头', '布标日期码': '001',
                         '计划数量': .000001, '来单部门': '华康 D'}.items():
            sheet.cell(2, cols[k]).value = value
        stream = BytesIO()
        book.save(stream)
        content = stream.getvalue()
        preview = upload(client, 'preview', content)
        assert preview['sheet'] == '放产明细' and preview['new_count'] == 1
        assert preview['rows'][0]['data']['quantity'] == '0.000001'
        command = dict(token=preview['token'], request_id=str(uuid4()), confirmed='true')
        saved = upload(client, 'apply', content, **command)
        assert upload(client, 'apply', content, **command) == saved
        assert saved['new_count'] == 1 and saved['rows'][0]['source_line'] == '0001'
        stock, rows, plans = snapshot(client)
        assert not stock and len(rows) == len(plans) == 1
        assert next(iter(rows.values()))['data']['item_code'] == '00012'
        assert client.get(URL, params=FACTORY).json()['batches'] == [saved]

        wps = [['0002', '0008', '测试车衣', '头', '002', '3.25', 18, 1, 2],
               ['0002', '0009', '测试车衣', '身', '002', 5, 9, 4, 10]]
        initial = workbook(WPS, wps)
        preview = upload(client, 'preview', initial)
        upload(client, 'apply', initial, token=preview['token'], request_id=str(uuid4()), confirmed='true')
        reversed_rows = workbook(WPS, list(reversed(wps)), 'xls')
        after = upload(client, 'preview', reversed_rows, filename='测试放产.xls')
        assert [row['action'] for row in after['rows']] == ['SKIP', 'SKIP']
        assert after['skip_count'] == 2
        assert not workspace(client, 'semi')['stock']


def test_workbook_errors_conflicts_permissions_and_stale_preview(monkeypatch):
    with make_client(monkeypatch) as client:
        login_as(client, 'admin')
        wps = [['0010', '0003', '计划样件', '耳', '001', 7, '=1+2', '=6-2', '=3+1']]
        valid = workbook(WPS, wps)
        preview = upload(client, 'preview', valid)
        assert preview['rows'][0]['references']['入库数'] == '原表公式'
        upload(client, 'apply', valid, token=preview['token'], request_id=str(uuid4()), confirmed='true')
        before = workspace(client, 'semi')['revision']
        conflict = workbook(WPS, [[*wps[0][:5], 9, 0, 0, 0], ['0011', '0004', '新样件', '耳', '', '', 3]])
        preview = upload(client, 'preview', conflict)
        assert [r['action'] for r in preview['rows']] == ['CONFLICT', 'ERROR']
        upload(client, 'apply', conflict, status=422, token=preview['token'], request_id=str(uuid4()), confirmed='true')
        assert workspace(client, 'semi')['revision'] == before
        other = workbook(WPS, [['0012', '0004', '新样件', '耳', '', 3]])
        preview = upload(client, 'preview', other)
        submit(client, 'REQUEST')
        upload(client, 'apply', other, status=409, token=preview['token'], request_id=str(uuid4()), confirmed='true')
        assert client.get(URL, params={'factory_id': 'huakang-d'}).status_code == 422
        api = importlib.import_module('app.api.warehouse_operations')
        with monkeypatch.context() as role:
            role.setattr(api, 'can', lambda actor, permission, factory, department: permission.endswith(':read'))
            assert client.get(URL, params=FACTORY).json()['can_operate'] is False
            upload(client, 'preview', other, status=403)
            upload(client, 'apply', other, status=403, token=preview['token'], request_id=str(uuid4()), confirmed='true')
        monkeypatch.setattr(api, 'can', lambda *args: False)
        assert client.get(URL, params=FACTORY).status_code == 403
        assert client.get(URL+'/template', params=FACTORY).status_code == 403

