import io
import re
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime
from zipfile import ZipFile

import pytest
import xlwt
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.shipping_mail import router
from app.db import get_db
from app.models.shipping_mail import ShippingTask
from app.services.auth import AuthContext, AuthGrantContext, get_current_user


@pytest.fixture
def client():
    engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
    ShippingTask.__table__.create(engine)
    permissions = frozenset({'shipping:read', 'shipping:write'})
    user = AuthContext(
        id='shipping-tester', username='tester', display_name='测试员', roles=('船务',), role_codes=('shipping',),
        permissions=permissions, factory_scopes=('huaxing',), department_scopes=('*',),
        grants=(AuthGrantContext('shipping', '船务', 'huaxing', '*', permissions),),
    )

    def session():
        with Session(engine) as db:
            yield db

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = session
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        with TestClient(app) as http:
            yield http, user
    finally:
        engine.dispose()


def workbook_bytes(header, rows):
    workbook = Workbook()
    workbook.active.title = '说明'
    sheet = workbook.create_sheet('接单表')
    sheet.append(['接单表｜SO 和产品编号'])
    sheet.append(['示例说明'])
    sheet.append(header)
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    workbook.close()
    return buffer.getvalue()


def upload(http, raw, factory='huaxing', filename='schedule.xlsx'):
    return http.post('/api/shipping/schedule-import/file', data={'factory_id': factory}, files={
        'file': (filename, raw),
    })


def schedule_rows(http):
    response = http.get('/api/shipping/schedule/rows', params={'factory_id': 'huaxing'})
    assert response.status_code == 200
    return response.json()['rows']


def test_import_accepts_dickie_columns_without_a_ship_date_and_preserves_inspection_date(client):
    http, _ = client
    header = ['Contract No.', 'SO#/Reference', 'P/O#:', '客名', '产品编号', '产品中文名称', '數量', '验货日期']
    raw = workbook_bytes(header, [
        ['00042/10', 'SO-X1', '000017/10', '测试客户', '00081', '配件', 120, date(2026, 12, 15)],
        header,
        ['', '', '', '', '', '合计', 120],
    ])
    result = upload(http, raw)
    assert result.status_code == 200
    row, = schedule_rows(http)
    assert result.json() == {
        'filename': 'schedule.xlsx', 'rows': 1, 'groups': 1, 'created': 1, 'updated': 0, 'undated_rows': 1,
        'task_ids': [row['task_id']],
    }
    assert (row['contract_no'], row['sales_order_no'], row['product_code'], row['customer_po']) == ('00042/10', 'SO-X1', '00081', '000017/10')
    assert row['product_name'] == '配件'
    assert (row['inspection_date'], row['requested_ship_date'], row['planned_ship_date']) == ('2026-12-15', '', '')
    retry = upload(http, raw).json()
    assert retry['updated'] == 1
    assert retry['task_ids'] == [row['task_id']]
    assert schedule_rows(http) == [row]


def test_same_item_keeps_split_rows_po_and_each_shipping_date_on_reimport(client):
    http, _ = client
    header = ['Contract No.', 'SO#/Reference', 'P/O#:', '客名', '产品编号', '数量', '装箱', '客要求走货期']
    first_date, second_date = date(2026, 12, 10), date(2026, 12, 22)
    raw = workbook_bytes(header, [
        ['', 'SO-X1', 'P-1', '测试客户', 'ITEM01', 80, 4, first_date],
        ['', 'SO-X1', 'P-1', '测试客户', 'ITEM01', 40, 10, first_date],
        ['', 'SO-X1', 'P-2', '测试客户', 'ITEM01', 16, 4, first_date],
        ['', 'SO-X1', 'P-1', '测试客户', 'ITEM01', 12, 6, second_date],
        ['CT-2', 'SO-X2', 'P-3', '测试客户', 'ITEM01', 0, 1, '待定'],
    ])
    result = upload(http, raw).json()
    before = schedule_rows(http)
    task_ids = result.pop('task_ids')
    assert set(task_ids) == {row['task_id'] for row in before}
    assert len(task_ids) == 3
    assert result == {
        'filename': 'schedule.xlsx', 'rows': 5, 'groups': 3, 'created': 3, 'updated': 0, 'undated_rows': 1,
    }
    assert {(r['planned_ship_date'], r['customer_po'], r['quantity'], r['packing']) for r in before} == {
        ('2026-12-10', 'P-1', 80, 4), ('2026-12-10', 'P-1', 40, 10), ('2026-12-10', 'P-2', 16, 4),
        ('2026-12-22', 'P-1', 12, 6), ('', 'P-3', 0, 1),
    }
    assert upload(http, raw).json()['created'] == 0
    assert schedule_rows(http) == before


def test_reordered_or_partial_split_lines_keep_their_own_notes(client):
    http, _ = client
    header = ['合同号', 'SO号', '客户PO', '产品编号', '数量', '走货期', '备注']
    base = ['CT-1', 'SO-1', 'P-1', 'A-1']
    initial = workbook_bytes(header, [[*base, 10, '2026-12-22', '说明 A'], [*base, 20, '2026-12-22', '说明 B']])
    assert upload(http, initial).status_code == 200
    reversed_rows = workbook_bytes(header, [[*base, 20, '2026-12-22'], [*base, 10, '2026-12-22']])
    assert upload(http, reversed_rows).status_code == 200
    partial = workbook_bytes(header, [[*base, 20, '2026-12-22']])
    assert upload(http, partial).status_code == 200
    assert [(row['quantity'], row['remark']) for row in schedule_rows(http)] == [(10, '说明 A'), (20, '说明 B')]


def test_blank_remark_does_not_take_the_match_for_an_explicitly_identified_split(client):
    http, _ = client
    header = ['合同号', 'SO号', '客户PO', '产品编号', '数量', '备注']
    base = ['CT-1', 'SO-1', 'P-1', 'A-1', 10]
    assert upload(http, workbook_bytes(header, [[*base, '说明 A'], [*base, '说明 B']])).status_code == 200
    assert upload(http, workbook_bytes(header, [base, [*base, '说明 A']])).status_code == 200
    assert [row['remark'] for row in schedule_rows(http)] == ['说明 A', '说明 B']


def test_preserves_separate_requested_and_planned_dates_and_inspection_notes(client):
    http, _ = client
    notes = '2026/12/15\n复验 2026/12/18'
    raw = workbook_bytes(['合同号', '产品编号', '客要求走货期', '计划出货日', '验货日期'], [
        ['CT-1', 'A-1', '2026/12/10', '2026/12/20', notes],
    ])
    assert upload(http, raw).status_code == 200
    row, = schedule_rows(http)
    assert (row['requested_ship_date'], row['planned_ship_date'], row['inspection_date']) == ('2026-12-10', '2026-12-20', notes)


def test_partial_split_rows_find_a_one_to_one_match(client):
    http, _ = client
    header = ['合同号', 'SO号', '客户PO', '产品编号', '数量', '箱数']
    base = ['CT-1', 'SO-1', 'P-1', 'A-1']
    original = workbook_bytes(header, [[*base, 10, 2], [*base, 10, 3], [*base, 20, 2]])
    partial = workbook_bytes(header, [[*base, 10], [*base, None, 2], [*base, None, 2]])
    assert upload(http, original).status_code == 200
    assert upload(http, partial).status_code == 200
    assert [(row['quantity'], row['cartons']) for row in schedule_rows(http)] == [(10, 2), (10, 3), (20, 2)]


def test_reuses_old_requested_date_group_when_reimporting_the_same_order_with_a_planned_date(client):
    http, _ = client
    header = ['合同号', '产品编号', '客要求走货期', '数量']
    source = ['CT-1', 'A-1', '2026-12-10', 15]
    assert upload(http, workbook_bytes(header, [source])).status_code == 200
    previous, = schedule_rows(http)
    corrected = workbook_bytes([*header, '计划出货日'], [[*source, '2026-12-20']])
    for _ in range(2):
        response = upload(http, corrected)
        assert response.status_code == 200
        assert response.json()['created'] == 0
        row, = schedule_rows(http)
        assert (row['task_id'], row['requested_ship_date'], row['planned_ship_date']) == (
            previous['task_id'], '2026-12-10', '2026-12-20',
        )


@pytest.mark.parametrize(('original_rows', 'status'), [(2, 'review'), (1, 'completed')])
def test_keeps_unmatched_or_completed_legacy_groups_on_their_original_date(client, original_rows, status):
    http, _ = client
    header = ['合同号', '产品编号', '客要求走货期', '数量']
    source = ['CT-1', 'A-1', '2026-12-10', 15]
    assert upload(http, workbook_bytes(header, [source] * original_rows)).status_code == 200
    old_id = schedule_rows(http)[0]['task_id']
    with contextmanager(http.app.dependency_overrides[get_db])() as db:
        db.get(ShippingTask, old_id).status = status
        db.commit()

    corrected = workbook_bytes([*header, '计划出货日'], [[*source, '2026-12-20']])
    assert upload(http, corrected).status_code == 200
    history = [row for row in schedule_rows(http) if row['task_id'] == old_id]
    assert len(history) == original_rows
    assert {row['planned_ship_date'] for row in history} == {'2026-12-10'}
    assert {row['status'] for row in history} == {status}


def test_legacy_xls_uses_1904_epoch_for_dates_and_skips_error_identifiers(client):
    http, _ = client
    book = xlwt.Workbook()
    book.set_dates_1904(True)
    sheet = book.add_sheet('接单表')
    for index, heading in enumerate(['合同号', '产品编号', 'Requested Ship Date', '验货日期']):
        sheet.write(0, index, heading)
    sheet.write(1, 0, 'CT-1')
    sheet.write(1, 1, '00012')
    sheet.write(1, 2, (date(2026, 12, 20) - date(1904, 1, 1)).days)
    sheet.write(1, 3, datetime(2026, 12, 17), xlwt.easyxf(num_format_str='YYYY-MM-DD'))
    sheet.write(2, 0, 'CT-2')
    sheet.row(2).set_cell_error(1, '#REF!')
    sheet.write(3, 0, 'CT-3')
    sheet.write(3, 1, '00013')
    sheet.write(3, 2, .75, xlwt.easyxf(num_format_str='HH:MM'))
    raw = io.BytesIO()
    book.save(raw)

    response = upload(http, raw.getvalue(), filename='schedule.xls')
    assert response.status_code == 200
    assert (response.json()['rows'], response.json()['undated_rows']) == (2, 1)
    row, undated = schedule_rows(http)
    assert (row['planned_ship_date'], row['requested_ship_date'], row['inspection_date']) == (
        '2026-12-20', '2026-12-20', '2026-12-17',
    )
    assert (undated['contract_no'], undated['planned_ship_date']) == ('CT-3', '')


def test_upload_does_not_write_without_permission_or_across_factories(client):
    http, user = client
    raw = workbook_bytes(['合同号', '产品编号'], [['CT-1', '00008']])
    assert upload(http, raw, factory='huadeng').status_code == 403
    read = frozenset({'shipping:read'})
    http.app.dependency_overrides[get_current_user] = lambda: replace(user, permissions=read, grants=(
        AuthGrantContext('shipping', '船务', 'huaxing', '*', read),
    ))
    assert upload(http, raw).status_code == 403
    assert schedule_rows(http) == []


def test_xlsx_restores_merged_rows_and_too_small_dimensions_reports_unreadable_rows(client):
    http, _ = client
    source = Workbook()
    sheet = source.active
    sheet.title = '接单表'
    sheet.append(['合同号', 'SO号', '备案号', '客户', '数量', '客户要求走货期', '箱唛 / PO'])
    sheet.append([12, 'SO-1', 81, '测试客户', 10, date(2026, 12, 8), 5])
    sheet['A2'].number_format = '00000'
    sheet['C2'].number_format = '00000'
    sheet['G2'].number_format = '00000'
    sheet.append([None, None, 'B-2', None, 20])
    sheet.append([None, None, None, None, 30])
    sheet.append([None, None, 'NO-REF', '测试客户', 70])
    sheet.append([None, None, None, None, 80, None, 'PO-ONLY'])
    for column in 'ABDFG':
        sheet.merge_cells(f'{column}2:{column}3')
    sheet['C4'] = '=TEXT(1,"00000")'  # This fixture intentionally has no Excel calculation cache.
    sheet['A4'] = 'CT-3'
    other = source.create_sheet('12月接单表')
    other.append(['合同号', '产品编号', '数量'])
    other.append(['CT-4', 'NEW-ITEM', 40])
    source.create_sheet('接单表待核对').append(['没有排期表头'])
    backup = source.create_sheet('接单表备份')
    backup.sheet_state = 'hidden'
    backup.append(['合同号', '产品编号'])
    backup.append(['DO-NOT-IMPORT', 'OLD'])
    data = io.BytesIO()
    source.save(data)
    source.close()

    raw = io.BytesIO()
    with ZipFile(data) as old, ZipFile(raw, 'w') as revised:
        for item in old.infolist():
            content = old.read(item)
            if item.filename == 'xl/worksheets/sheet1.xml':
                content = re.sub(rb'<dimension ref="[^"]+"', b'<dimension ref="A1:C2"', content, count=1)
            revised.writestr(item, content)

    for _ in range(2):
        response = upload(http, raw.getvalue())
        assert response.status_code == 200
        result = response.json()
        assert (result['rows'], result['groups'], result['skipped_rows']) == (3, 2, 3)
        assert result['skipped_locations'] == [
            {'sheet': '接单表', 'row': 4}, {'sheet': '接单表', 'row': 5}, {'sheet': '接单表', 'row': 6},
        ]
        assert result['unrecognized_sheets'] == ['接单表待核对']
        schedules = schedule_rows(http)
        assert {(row['contract_no'], row['product_code'], row['quantity']) for row in schedules} == {
            ('00012', '00081', 10), ('00012', 'B-2', 20), ('CT-4', 'NEW-ITEM', 40),
        }
        merged = [row for row in schedules if row['contract_no'] == '00012']
        assert len({row['task_id'] for row in merged}) == 1
        assert {(row['customer_po'], row['customer'], row['requested_ship_date']) for row in merged} == {
            ('00005', '测试客户', '2026-12-08'),
        }

    lookup = http.get('/api/shipping/schedule/rows', params={
        'factory_id': 'huaxing', 'contract_no': '00012', 'product_code': '00081',
    })
    assert lookup.status_code == 200
    assert len(lookup.json()['rows']) == 1


def test_xls_retains_formatted_identifiers_on_merged_rows(client):
    http, _ = client
    book = xlwt.Workbook()
    sheet = book.add_sheet('接单表')
    for column, label in enumerate(['合同号', '产品编号', '数量']):
        sheet.write(0, column, label)
    mask = xlwt.easyxf(num_format_str='00000')
    sheet.write_merge(1, 2, 0, 0, 12, mask)
    sheet.write(1, 1, 31, mask)
    sheet.write(1, 2, 10)
    sheet.write(2, 1, 51, mask)
    sheet.write(2, 2, 20)
    raw = io.BytesIO()
    book.save(raw)
    result = upload(http, raw.getvalue(), filename='schedule.xls')
    assert result.status_code == 200
    assert (result.json()['rows'], result.json()['groups']) == (2, 1)
    assert [(row['contract_no'], row['product_code']) for row in schedule_rows(http)] == [
        ('00012', '00031'), ('00012', '00051'),
    ]


@pytest.mark.parametrize('so', ['', 'SO-1'])
@pytest.mark.parametrize('split_count', [1, 2])
def test_reupload_repairs_old_number_format_without_duplicating_saved_rows(client, so, split_count):
    http, _ = client
    header = ['合同号', 'SO号', '产品编号', '箱唛 / PO', '数量', '走货期']
    # The previously deployed parser stored numeric identifiers without their display format.
    old = workbook_bytes(header, [[12, so, 81, 5, 10, '2026-12-08']] * split_count)
    assert upload(http, old).status_code == 200
    old_id = schedule_rows(http)[0]['task_id']
    book = Workbook()
    sheet = book.active
    sheet.append(header)
    for row in range(2, 2 + split_count):
        sheet.append([12, so, 81, 5, 10, '2026-12-08'])
        for column in ('A', 'C', 'D'):
            sheet[f'{column}{row}'].number_format = '00000'
    out = io.BytesIO()
    book.save(out)
    book.close()
    for _ in range(2):
        response = upload(http, out.getvalue())
        assert response.status_code == 200
        assert response.json()['created'] == 0
        schedules = schedule_rows(http)
        assert len(schedules) == split_count
        assert {(row['task_id'], row['contract_no'], row['product_code'], row['customer_po'], row['sales_order_no'])
                for row in schedules} == {(old_id, '00012', '00081', '00005', so or '00012')}


def test_notes_inside_merged_identifiers_are_not_imported_as_goods(client):
    http, _ = client
    book = Workbook()
    sheet = book.active
    sheet.append(['合同号', '备案号', '数量', '备注'])
    sheet.append(['CT-1', 'ITEM-1', 5, None])
    sheet.append([None, None, None, '本箱备注'])
    sheet.append([None, None, 4, None])
    sheet.merge_cells('A2:A4')
    sheet.merge_cells('B2:B4')
    out = io.BytesIO()
    book.save(out)
    book.close()
    assert upload(http, out.getvalue()).status_code == 200
    assert [row['quantity'] for row in schedule_rows(http)] == [5, 4]


@pytest.mark.parametrize('so', ['', 'SO-1'])
def test_reupload_recovers_a_merged_split_when_correcting_old_identifier_and_date(client, so):
    http, _ = client
    header = ['合同号', '产品编号', '数量', '客要求走货期', 'SO号']
    assert upload(http, workbook_bytes(header, [[12, 81, 5, '2026-12-08', so]])).status_code == 200
    old_id = schedule_rows(http)[0]['task_id']
    book = Workbook()
    sheet = book.active
    sheet.append([*header, '计划出货日'])
    sheet.append([12, 81, 5, '2026-12-08', so, '2026-12-20'])
    sheet.append([None, 'NEXT', 4])
    sheet['A2'].number_format = '00000'
    sheet['B2'].number_format = '00000'
    for col in 'ADEF':
        sheet.merge_cells(f'{col}2:{col}3')
    out = io.BytesIO()
    book.save(out)
    book.close()
    for _ in range(2):
        result = upload(http, out.getvalue())
        assert result.status_code == 200
        assert result.json()['created'] == 0
        assert [(row['task_id'], row['contract_no'], row['product_code'], row['planned_ship_date'])
                for row in schedule_rows(http)] == [
            (old_id, '00012', '00081', '2026-12-20'), (old_id, '00012', 'NEXT', '2026-12-20'),
        ]
