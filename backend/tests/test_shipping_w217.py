import json
from dataclasses import replace
from io import BytesIO
from urllib.parse import unquote

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.shipping_mail import router
from app.db import get_db
from app.models.customer_order_ledger import OrderLedgerLine
from app.models.shipping_mail import ShippingGeneratedDoc, ShippingLoadingSheet, ShippingTask
from app.services.auth import AuthContext, AuthGrantContext, get_current_user
from app.services import file_open, shipping_w217


def _source_workbook(cartons=47.4, *, swap_brand_and_so=False):
    book = load_workbook(shipping_w217.TEMPLATE)
    first_sheet = book.active
    sheet = book.copy_worksheet(first_sheet)
    sheet.title = shipping_w217.SHEET_NAME
    sheet['L3'] = '车头注明   W 217 车'
    sheet['E4'] = '示例运输3T车出货如下'
    sheet['C6'] = 172
    sheet['C6'].number_format = '000000'
    sheet['G6'] = cartons
    sheet['R6'] = '00571'
    sheet['T6'] = '送厂拼柜'
    sheet['T7'] = '另附柜号'
    if swap_brand_and_so:
        sheet['P5'].value, sheet['Q5'].value = sheet['Q5'].value, sheet['P5'].value
        sheet['P6'].value, sheet['Q6'].value = sheet['Q6'].value, sheet['P6'].value
    content = BytesIO()
    book.save(content)
    book.close()
    return content.getvalue()


def test_w217_import_uses_worksheet_name_and_preserves_identifiers_and_remarks():
    draft = shipping_w217.parse_workbook(_source_workbook())

    assert draft.header.truckHead == 'W 217 车'
    assert draft.header.sheetDate.isoformat() == '2026-10-31'
    assert draft.header.title == '示例运输3T车出货如下'
    assert (draft.header.brand, draft.header.transportCompany) == ('', '')
    assert draft.lines[0].contract == '000172'
    assert draft.lines[0].po == '00571'
    assert (draft.lines[0].cartons, draft.lines[0].piecesPerCarton) == (47, 16)
    assert draft.lines[0].cartonVolume == 1.126
    assert draft.lines[1].remark == '另附柜号'

    with pytest.raises(HTTPException, match='没有'):
        shipping_w217.parse_workbook(shipping_w217.TEMPLATE.read_bytes())
    with pytest.raises(HTTPException, match='G6'):
        shipping_w217.parse_workbook(_source_workbook('=24+24'))
    with pytest.raises(HTTPException, match='表头'):
        shipping_w217.parse_workbook(_source_workbook(swap_brand_and_so=True))


def test_w217_workbook_keeps_calculations_and_accepts_all_detail_rows():
    draft = shipping_w217.parse_workbook(_source_workbook())
    draft.lines[5].brand = '=literal brand'
    draft.lines[5].cartonVolume = 0.125
    exported = shipping_w217.render_workbook(draft)
    book = load_workbook(BytesIO(exported))
    assert book.sheetnames == [shipping_w217.SHEET_NAME]
    sheet = book.active
    assert sheet['C6'].value == '000172'
    assert sheet['R6'].value == '00571'
    assert sheet['F6'].value == '=IF(G6="","",ROUND(G6*16,0))'
    assert sheet['I6'].value == '=IF(OR(G6="",M6=""),"",ROUND(ROUND(G6*M6,12),0))'
    assert sheet['J6'].value == '=IF(OR(G6="",N6=""),"",ROUND(ROUND(G6*N6,12),0))'
    assert sheet['K6'].value == '=IF(OR(G6="",O6=""),"",G6*(O6/35.34))'
    assert sheet['K12'].value == '=SUM(K6:K11)'
    assert sheet['T7'].value == '另附柜号'
    assert sheet['O11'].value == 0.125
    assert sheet['P11'].value == '=literal brand'
    assert sheet['P11'].data_type == 's'
    book.close()

    reimported = shipping_w217.parse_workbook(exported)
    assert reimported.lines[0].piecesPerCarton == 16
    assert reimported.lines[5].brand == '=literal brand'


@pytest.mark.parametrize('divisor', [35.34, 35.4])
def test_w217_displays_calculated_lines_and_totals_without_recalculation(divisor):
    draft = shipping_w217.W217Draft(lines=[
        shipping_w217.W217Line(filingCode='A001', piecesPerCarton=6, cartons=667, boards=2.5,
                                grossPerCarton=6.25, netPerCarton=3.95, cartonVolume=0.600833, blankAfter=True),
        shipping_w217.W217Line(filingCode='A002', quantity=600, cartons=100, boards=3,
                                grossPerCarton=6.25, netPerCarton=3.95, cartonVolume=2.2971),
        shipping_w217.W217Line(filingCode='A003', piecesPerCarton=0, cartons=5,
                                grossPerCarton=0, netPerCarton=0, cartonVolume=0),
        shipping_w217.W217Line(filingCode='A004', piecesPerCarton=6),
    ])
    exported = shipping_w217.render_workbook(draft, divisor=divisor)
    first_cbm = 667 * 0.600833 / divisor
    second_cbm = 100 * 2.2971 / divisor
    book = load_workbook(BytesIO(exported), data_only=True)
    try:
        sheet = book.active
        expected = {
            6: [4002, 667, 2.5, 4169, 2635, pytest.approx(first_cbm)],
            7: [None] * 6,
            8: [600, 100, 3, 625, 395, pytest.approx(second_cbm)],
            9: [0, 5, None, 0, 0, 0],
            10: [None] * 6,
            12: [4602, 772, 5.5, 4794, 3030, pytest.approx(first_cbm + second_cbm)],
        }
        for row, values in expected.items():
            assert [cell.value for cell in sheet[row][5:11]] == values
    finally:
        book.close()

    preview, = file_open.workbook_preview('W217.xlsx', exported)
    cells = [[cell['v'] for cell in row] for row in preview['cells']]
    assert cells[5][5:10] == ['4002', '667', '2.5', '4169', '2635']
    assert cells[8][8:10] == ['0', '0']
    assert cells[9][5:11] == [''] * 6
    assert cells[11][5:10] == ['4602', '772', '5.5', '4794', '3030']
    if divisor == 35.34:
        assert cells[5][10] == f'{first_cbm:.2f}'
        assert cells[11][10] == f'{first_cbm + second_cbm:.2f}'


def test_w217_manual_cbm_survives_workbook_export_and_import():
    draft = shipping_w217.W217Draft(lines=[
        shipping_w217.W217Line(filingCode='A001', cartons=10, cartonVolume=3.534, cbmOverride=1.125),
        shipping_w217.W217Line(
            filingCode='A002', cartons=10, cartonVolume=3.534,
            cartonDimensions={'cartonLength': 50, 'cartonWidth': 40, 'cartonHeight': 30},
        ),
        shipping_w217.W217Line(filingCode='A003', cartons=5, cartonDimensions={'cbmPerCarton': 0.08}),
    ])
    content = shipping_w217.render_workbook(draft)
    book = load_workbook(BytesIO(content), data_only=True)
    try:
        assert [book.active[cell].value for cell in ('K6', 'K7', 'K8', 'K12')] == pytest.approx([1.125, 0.6, 0.4, 2.125])
    finally:
        book.close()
    restored = shipping_w217.parse_workbook(content, restore_export=True)
    assert [line.cbmOverride for line in restored.lines] == [1.125, None, None]


def test_w217_expands_detail_area_and_preserves_shifted_footer_and_formulas():
    draft = shipping_w217.parse_workbook(_source_workbook())
    draft.lines.pop(0)
    draft.lines.extend([
        shipping_w217.W217Line(contract='ADD006', declareCode='0011009', country='中国', cartons=2, piecesPerCarton=4),
        shipping_w217.W217Line(contract='ADD007', declareCode='0011019', country='中国', cartons=50, grossPerCarton=2.01, cartonVolume=0.25),
        shipping_w217.W217Line(contract='ADD008', cartons=12, brand='新品牌', remark='新增备注'),
    ])

    exported = shipping_w217.render_workbook(draft)
    with BytesIO(exported) as data:
        book = load_workbook(data)
        try:
            sheet = book.active
            assert sheet['C6'].value is None
            assert sheet['T6'].value == '另附柜号'
            assert sheet['F11'].value == '=IF(G11="","",ROUND(G11*4,0))'
            assert sheet['I12'].value == '=IF(OR(G12="",M12=""),"",ROUND(ROUND(G12*M12,12),0))'
            assert sheet['P13'].value == '新品牌'
            assert sheet['T13'].value == '新增备注'
            assert sheet['G14'].value == '=SUM(G6:G13)'
            assert sheet['K14'].value == '=SUM(K6:K13)'
            assert sheet['N16'].value == draft.header.preparer
            assert sheet['K17'].value.date() == draft.header.preparedDate
            assert {'L16:M16', 'N16:P16', 'G17:J17', 'K17:P17'} <= {str(merged) for merged in sheet.merged_cells.ranges}
            assert all(cell.alignment.horizontal == cell.alignment.vertical == 'center'
                       for row in sheet.iter_rows(min_row=5, max_row=14, max_col=20) for cell in row if cell.value is not None)
        finally:
            book.close()

    assert shipping_w217.parse_workbook(exported) == draft
    preview, = file_open.workbook_preview('W217.xlsx', exported)
    highlighted = [cell for row in preview['cells'] for cell in row if cell.get('v') in ('0011009', '0011019', '中国')]
    assert {'0011009', '0011019', '中国'} <= {cell['v'] for cell in highlighted}
    assert all((cell['align'], cell['valign']) == ('center', 'middle') for cell in highlighted)
    book = load_workbook(BytesIO(exported), data_only=True)
    try:
        sheet = book.active
        assert [sheet[cell].value for cell in ('F11', 'I12', 'G14')] == [8, 101, 64]
        assert sheet['K14'].value == pytest.approx(50 * 0.25 / 35.34)
    finally:
        book.close()


def test_w217_save_and_reopen_use_a_separate_authorized_record(monkeypatch, tmp_path):
    monkeypatch.setenv('SHIPPING_DESKTOP_DIR', str(tmp_path))
    engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
    for model in (ShippingGeneratedDoc, ShippingLoadingSheet, ShippingTask, OrderLedgerLine):
        model.__table__.create(engine)
    with Session(engine) as db:
        db.add(ShippingGeneratedDoc(
            id='cabinet', factory_id='huaxing', task_id='', module='so_dk', filename='cabinet.xls',
            header_json='{}', lines_json='[]', created_at='2026-10-31T12:00:00', created_by='test-user',
        ))
        db.add(ShippingGeneratedDoc(
            id='other-factory', factory_id='huadeng', task_id='other-factory', module=shipping_w217.MODULE,
            filename='26年W217车.xlsx', header_json='{"brand":"其他厂区客户"}', lines_json='[]',
            created_at='2026-10-31T12:00:00', created_by='test-user',
        ))
        db.commit()
    app = FastAPI()
    app.include_router(router)

    def session():
        with Session(engine) as db:
            yield db

    permissions = frozenset({'shipping:read', 'shipping:import', 'shipping:write'})
    factories = ('huaxing', 'huadeng', 'huakang-a', 'huakang-b', 'huakang-d')
    user = AuthContext(
        id='test-user', username='tester', display_name='船务', roles=('船务',), role_codes=('shipping',),
        permissions=permissions, factory_scopes=factories, department_scopes=('*',),
        grants=tuple(AuthGrantContext('shipping', '船务', factory, '*', permissions) for factory in factories),
    )
    app.dependency_overrides[get_db] = session
    app.dependency_overrides[get_current_user] = lambda: user
    root = '/api/shipping/loading-sheets/w217'
    params = {'factory_id': 'huaxing'}
    try:
        with TestClient(app) as client:
            assert client.get(f'{root}/draft', params={'factory_id': 'huadeng'}).status_code == 404
            assert client.get(f'{root}/draft', params=params).json()['lines'] == []
            response = client.post(f'{root}/import', data=params, files={'file': ('sample-W218.xlsx', _source_workbook())})
            assert response.status_code == 200
            draft = response.json()
            assert draft['header']['truckHead'] == 'W 217 车'
            assert client.get(f'{root}/draft', params=params).json()['lines'] == []
            draft['header'].update(brand='测试客户', transportCompany='测试运输', tradeTerm='EXW', preparer='谢小美')
            draft['header'].update(truckHead='W 3330 车', preparedDate='2027-01-02', sheetDate='2026-12-31')
            filename = '27年W3330车.xlsx'
            draft['lines'] = draft['lines'][1:] + [
                {**draft['lines'][0], 'contract': 'ADD006'},
                {**draft['lines'][0], 'contract': 'ADD007'},
            ]
            exported = client.post(f'{root}/export', json={**draft, **params})
            assert exported.status_code == 200
            assert exported.content.startswith(b'PK')
            assert unquote(exported.headers['content-disposition']).endswith(filename)
            assert not (tmp_path / '船务表格').exists()
            sources = '/api/shipping/loading-sheets/supplement/truck-sources'
            for factory_id in ('huakang-a', 'huakang-b', 'huakang-d'):
                factory_params = {'factory_id': factory_id}
                initial = client.get(f'{root}/draft', params=factory_params)
                assert initial.status_code == 200 and initial.json()['lines'] == []
                brand = f'{factory_id} 测试客户'
                assert client.post(f'{root}/export', json={**draft, **factory_params}).status_code == 409
                local = client.post(f'{root}/import', data=factory_params, files={'file': ('local.xlsx', _source_workbook())})
                assert local.status_code == 200 and local.json()['sourceFactoryId'] == factory_id
                saved = client.post(f'{root}/export', json={**local.json(), **factory_params,
                                                            'header': {**local.json()['header'], 'brand': brand}})
                assert saved.status_code == 200
                records = client.get(f'{root}/exports', params=factory_params).json()['records']
                assert len(records) == 1
                record_id = records[0]['id']
                restored = client.get(f'{root}/exports/{record_id}/draft', params=factory_params)
                assert restored.status_code == 200 and restored.json()['header']['brand'] == brand
                assert client.get(f'{root}/exports/{record_id}/draft', params=params).status_code == 404
                assert {record['id'] for record in client.get(sources, params=factory_params).json()['records']} == {record_id}
                assert record_id not in {record['id'] for record in client.get(sources, params=params).json()['records']}
            app.dependency_overrides[get_current_user] = lambda: replace(user, factory_scopes=('huaxing',), grants=user.grants[:1])
            for factory_id in ('huakang-a', 'huakang-b', 'huakang-d'):
                assert client.get(f'{root}/draft', params={'factory_id': factory_id}).status_code == 403
                assert client.post(f'{root}/export', json={**draft, 'factory_id': factory_id}).status_code == 403
            app.dependency_overrides[get_current_user] = lambda: user
            assert client.get(f'{root}/draft', params=params).json() == draft
            assert client.get('/api/shipping/loading-sheets/brands', params=params).json() == {'brands': ['测试客户']}
            book = load_workbook(BytesIO(exported.content))
            assert book.active['L1'].value == '品牌：测试客户'
            assert book.active['M2'].value == '运输公司：测试运输'
            assert book.active['P4'].value == '成交方式：EXW'
            book.close()
            with Session(engine) as db:
                saved = db.scalars(select(ShippingGeneratedDoc).where(
                    ShippingGeneratedDoc.factory_id == 'huaxing', ShippingGeneratedDoc.module == shipping_w217.MODULE,
                )).one()
                w217_id = saved.id
            generic = '/api/shipping/generated-docs'
            assert [doc['id'] for doc in client.get(generic, params=params).json()['docs']] == ['cabinet']
            assert client.get(f'{generic}/{w217_id}', params=params).status_code == 404
            assert client.get(f'{generic}/{w217_id}/download', params=params).status_code == 404
            assert client.patch(f'{generic}/{w217_id}/header', params=params, json={'contractNo': 'other'}).status_code == 404
            assert client.delete(f'{generic}/{w217_id}', params=params).status_code == 404
            assert client.get(f'{root}/draft', params=params).json() == draft

            history = f'{root}/exports'
            assert client.get(history, params={'factory_id': 'huadeng'}).status_code == 404
            assert client.get(f'{history}/other-factory/draft', params=params).status_code == 404
            assert client.get(f'{history}/{w217_id}/draft', params=params).json() == {**draft, 'cbmDivisor': 35.34}
            assert client.get(f'{history}/other-factory/download', params=params).status_code == 404
            assert client.get(f'{history}/cabinet/download', params=params).status_code == 404
            missing_head = {**draft, 'header': {**draft['header'], 'truckHead': '  车 '}}
            assert client.post(f'{root}/export', json={**missing_head, **params}).status_code == 422
            first = client.get(history, params=params).json()['records']
            assert len(first) == 1
            assert first[0]['id'] == w217_id
            assert first[0]['trackViews'] is True
            assert first[0]['truckHead'] == draft['header']['truckHead']
            assert first[0]['filename'] == filename
            assert first[0]['contractNos'] == ['ADD006', 'ADD007']
            assert len(first[0]['filingCodes']) == 1
            assert first[0]['soNos']

            with Session(engine) as db:
                legacy = db.get(ShippingGeneratedDoc, w217_id)
                legacy.filename = '26年W217车.xlsx'
                header = json.loads(legacy.header_json)
                del header['cbmDivisor']
                del header['trackViews']
                legacy.header_json = json.dumps(header)
                db.commit()

            assert client.get(f'{history}/{w217_id}/draft', params=params).json() == {**draft, 'cbmDivisor': 35.4}

            newer = {**draft, 'header': {
                **draft['header'], 'title': '第二次导出', 'titleEdited': True, 'truckHead': ' w 007 ',
                'soNo': '000281', 'vesselVoyage': '测试船 005E', 'blNo': '00004915',
            }}
            new_export = client.post(f'{root}/export', json={**newer, **params})
            assert new_export.status_code == 200
            book = load_workbook(BytesIO(new_export.content))
            try:
                sheet = book.active
                assert [sheet[f'J{row}'].value for row in (4, 5, 6)] == ['柜S/O：', '船名航次：', '提单号：']
                assert [(sheet[f'L{row}'].value, sheet[f'L{row}'].data_type) for row in (4, 5, 6)] == [
                    ('000281', 's'), ('测试船 005E', 's'), ('00004915', 's'),
                ]
                assert sheet['P7'].value == '成交方式：EXW'
                assert sheet['G16'].value == '=SUM(G9:G15)'
                assert sheet['N18'].value == '谢小美'
            finally:
                book.close()
            assert shipping_w217.parse_workbook(new_export.content, restore_export=True).header.model_dump(mode='json') == {
                **newer['header'], 'truckHead': 'w 007', 'titleEdited': None,
            }
            records = client.get(history, params=params).json()['records']
            assert [record['title'] for record in records] == ['第二次导出', draft['header']['title']]
            assert [record['trackViews'] for record in records] == [True, False]
            assert [record['filename'] for record in records] == ['27年W007车.xlsx', filename]
            new_id = records[0]['id']
            assert client.get(f'{history}/{new_id}/draft', params=params).json() == {**newer, 'cbmDivisor': 35.34}
            download = client.get(f'{history}/{w217_id}/download', params=params)
            assert download.status_code == 200
            assert unquote(download.headers['content-disposition']).endswith(filename)
            assert load_workbook(BytesIO(download.content)).active['K6'].value.endswith('O6/35.4))')
            assert download.headers['content-type'] == shipping_w217.MEDIA_TYPE
            # Factory scope is carried by the API and record, not by the customer's Excel template.
            workbook_data = {key: value for key, value in draft.items() if key != 'sourceFactoryId'}
            assert shipping_w217.parse_workbook(download.content).model_dump(mode='json') == workbook_data

            def open_file(filename, content, *, require_launch):
                assert require_launch is True
                assert filename == '27年W007车.xlsx'
                assert shipping_w217.parse_workbook(content).header.title == '第二次导出'
                return 'opened-copy.xlsx'

            monkeypatch.setattr(shipping_w217.file_open, 'open_bytes', open_file)
            opened = client.post(f'{history}/{new_id}/open', params=params)
            assert opened.json() == {'filename': '27年W007车.xlsx', 'path': 'opened-copy.xlsx'}

            def launch_failed(*args, **kwargs):
                raise OSError('no application associated')

            monkeypatch.setattr(shipping_w217.file_open, 'open_bytes', launch_failed)
            assert client.post(f'{history}/{new_id}/open', params=params).status_code == 503
            preview = client.post(f'{history}/{new_id}/preview', params=params)
            assert preview.status_code == 200
            assert preview.json()['filename'] == '27年W007车.xlsx'
            assert any('第二次导出' in row for sheet in preview.json()['sheets'] for row in sheet['rows'])
            assert any(row[5] == '752' for sheet in preview.json()['sheets'] for row in sheet['rows'] if len(row) > 5)
            assert client.post(f'{history}/{new_id}/preview', params={'factory_id': 'huadeng'}).status_code == 404

            read_permissions = frozenset({'shipping:read'})
            reader = replace(user, permissions=read_permissions, grants=(
                AuthGrantContext('shipping', '船务', 'huaxing', '*', read_permissions),
            ))
            app.dependency_overrides[get_current_user] = lambda: reader
            assert client.get(history, params=params).status_code == 200
            assert client.post(f'{history}/{new_id}/preview', params=params).status_code == 200
            assert client.patch(f'{history}/{new_id}/exception', params=params, json={'reason': '超重'}).status_code == 403
            assert client.patch(f'{history}/{new_id}/filename', params=params, json={'filename': '客户车单'}).status_code == 403
            assert client.post(f'{history}/bulk-delete', params=params, json={'ids': [new_id]}).status_code == 403
            app.dependency_overrides[get_current_user] = lambda: user

            rename_url = f'{history}/{w217_id}/filename'
            assert client.patch(f'{history}/cabinet/filename', params=params, json={'filename': '客户车单'}).status_code == 404
            assert client.patch(rename_url, params={'factory_id': 'huadeng'}, json={'filename': '客户车单'}).status_code == 404
            assert client.patch(rename_url, params=params, json={'filename': '客户:车单'}).status_code == 422
            renamed = client.patch(rename_url, params=params, json={'filename': '26年W217车.xls'})
            assert renamed.json() == {'filename': '26年W217车.xlsx'}
            assert [record['filename'] for record in client.get(history, params=params).json()['records']] == [
                '27年W007车.xlsx', '26年W217车.xlsx',
            ]
            renamed_download = client.get(f'{history}/{w217_id}/download', params=params)
            assert unquote(renamed_download.headers['content-disposition']).endswith('26年W217车.xlsx')
            assert shipping_w217.parse_workbook(renamed_download.content).model_dump(mode='json') == workbook_data
            assert client.post(f'{history}/{w217_id}/preview', params=params).json()['filename'] == '26年W217车.xlsx'
            client.patch(f'{history}/{w217_id}/exception', params=params, json={'reason': '超重'})
            assert client.get(history, params=params).json()['records'][1]['filename'] == '26年W217车.xlsx'

            marked = client.patch(f'{history}/{new_id}/exception', params=params, json={'reason': ' 超重 '})
            assert marked.json() == {'exceptionReason': '超重'}
            assert client.get(history, params=params).json()['records'][0]['exceptionReason'] == '超重'
            assert client.get(f'{root}/draft', params=params).json() == newer

            mixed = client.post(f'{history}/bulk-delete', params=params, json={'ids': [new_id, 'cabinet', 'other-factory']})
            assert mixed.status_code == 404
            assert [doc['id'] for doc in client.get(history, params=params).json()['records']] == [new_id, w217_id]
            deleted = client.post(f'{history}/bulk-delete', params=params, json={'ids': [new_id]})
            assert deleted.json() == {'deleted': 1}
            assert client.get(f'{history}/{new_id}/download', params=params).status_code == 404
            assert client.get(f'{root}/draft', params=params).json() == draft
            assert [doc['id'] for doc in client.get(generic, params=params).json()['docs']] == ['cabinet']
    finally:
        engine.dispose()
