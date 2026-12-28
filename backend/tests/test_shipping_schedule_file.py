import io
import json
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
from app.models.shipping_mail import ShippingGeneratedDoc, ShippingLoadingSheet, ShippingMailItem, ShippingTask
from app.services.auth import AuthContext, AuthGrantContext, get_current_user
from app.services.shipping_schedule_file import ScheduleSheet, _merge_items


def test_inner_pack_correction_does_not_duplicate_split_cargo_or_erase_absent_values():
    saved = [dict(contract_no='C1', product_code='A', quantity=qty, inner_pack=pack)
             for qty, pack in ((100, 4), (200, 6))]
    incoming = [dict(saved[1], inner_pack=8), dict(saved[0])]
    incoming[1].pop('inner_pack')
    merged = _merge_items(saved, incoming, file_customer='')
    assert [(row['quantity'], row['inner_pack']) for row in merged] == [(100, 4), (200, 8)]


@pytest.mark.parametrize('first', [{}, {'inner_pack': 6}])
def test_reordered_equivalent_splits_reserve_matching_inner_pack_before_blank_or_edit(first):
    common = dict(contract_no='C1', product_code='A', quantity=100)
    saved = [dict(common, inner_pack=pack) for pack in (4, 8)]
    merged = _merge_items(saved, [dict(common, **first), dict(common, inner_pack=4)])
    assert [row['inner_pack'] for row in merged] == [4, first.get('inner_pack', 8)]


@pytest.mark.parametrize('file_customer', [None, '', '仙霸'])
def test_partial_inner_pack_edit_does_not_guess_between_equal_splits(file_customer):
    common = dict(contract_no='C1', product_code='A', quantity=100)
    saved = [dict(common, inner_pack=pack) for pack in (4, 8)]
    merged = _merge_items(saved, [dict(common, inner_pack=6)], file_customer=file_customer)
    assert [row['inner_pack'] for row in merged] == [4, 8]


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


def schedule_rows(http, factory='huaxing'):
    response = http.get('/api/shipping/schedule/rows', params={'factory_id': factory})
    assert response.status_code == 200
    return response.json()['rows']


@pytest.fixture
def mapped_http(client):
    http, _ = client
    with contextmanager(http.app.dependency_overrides[get_db])() as db:
        for model in (ShippingGeneratedDoc, ShippingLoadingSheet, ShippingMailItem):
            model.__table__.create(db.get_bind())
    return http


IMPORT = '/api/shipping/schedule-import/'


def mapped_post(http, action, raw, *, factory='huaxing', filename='example.xlsx', **data):
    return http.post(IMPORT + action, data={'factory_id': factory, **data}, files={'file': (filename, raw)})


def import_history(http):
    result = http.get(IMPORT + 'history', params={'factory_id': 'huaxing'})
    assert result.status_code == 200
    return result.json()


def delete_rows(http, batch, *tokens, factory='huaxing'):
    return http.post(IMPORT + 'delete-rows', json={'batch_id': batch, 'tokens': tokens, 'factory_id': factory})


@pytest.mark.parametrize('xls', [True, False])
def test_mapped_sheet_preview_validation_and_reordered_columns(mapped_http, xls):
    http = mapped_http
    book = xlwt.Workbook() if xls else Workbook()
    if not xls:
        book.remove(book.active)
    for title in ('排期一', '排期二', '已验货', '隐藏'):
        sheet = book.add_sheet(title) if xls else book.create_sheet(title)
        for i, row in enumerate([['排单'], ['供应商物料', '合同号', '实发', '实发', '客PO', '走货期', '出货日期'],
                                 [title, '00001', 10, 20, '0023', date(2026, 12, 8), date(2026, 12, 9)]]):
            for j, value in enumerate(row):
                if xls:
                    sheet.write(i, j, value)
                else:
                    sheet.cell(i + 1, j + 1, value)
        if title == '隐藏':
            if xls:
                sheet.visibility = 1
            else:
                sheet.sheet_state = 'hidden'
    raw = io.BytesIO()
    book.save(raw)

    def send(action, **kwargs):
        return mapped_post(http, action, raw.getvalue(), filename='test.xls' if xls else 'test.xlsx', **kwargs)

    preview = send('preview', sheet='排期二', header_row=2).json()
    assert [s['name'] for s in preview['sheets']] == ['排期一', '排期二', '已验货']
    assert preview['sheets'][-1]['reason']
    assert preview['columns'][0]['sample'] == '排期二'
    assert preview['suggestions']['requested_ship_date'] == 6
    assert preview['suggestions']['date'] == 7
    assert send('mapped').status_code == 422
    cols = {field: {'index': n, 'label': preview['columns'][n - 1]['label']}
            for field, n in dict(code=1, contract=2, quantity=4, po=5, requested_ship_date=6, date=7).items()}
    rule = dict(sheet='排期二', header_row=2, columns=cols)
    for title in ('隐藏', '已验货', '不存在'):
        assert send('mapped', mapping=json.dumps(dict(rule, sheet=title))).status_code == 422
    assert send('mapped', mapping=json.dumps(dict(rule, header_row=1))).status_code == 409
    assert send('mapped', mapping=json.dumps(dict(rule, columns=dict(cols, unknown=cols['po'])))).status_code == 422
    assert schedule_rows(http) == []
    result = send('mapped', mapping=json.dumps(rule))
    assert result.status_code == 200 and result.json()['changed_rows'] == 1
    [batch] = import_history(http)
    [row] = batch['rows']
    assert (row['sheet'], row['row'], row['code'], row['contract'], row['po'], row['quantity']) == (
        '排期二', 3, '排期二', '00001', '0023', 20)
    assert row['date'] == '2026-12-08'
    assert send('mapped', mapping=json.dumps(rule)).json()['changed_rows'] == 0
    assert len(import_history(http)) == 1


def test_mapped_sparse_weekly_sheet_keeps_excel_coordinates_and_skips_style_only_tail(mapped_http, monkeypatch):
    book = Workbook()
    sheet = book.active
    sheet.title = 'Iteam表'
    sheet.append(['每周排期'])
    sheet.append([])
    sheet.append([None] * 5 + ['WM PO号', '360合同号', '客名', '產品編號', '产品名称', 'PO数量'])
    sheet.append([None] * 5 + ['P1', 'C1', '测试', 'A', '产品一', 0])
    # A real order after a very large gap must survive, including its merged contract.
    sheet['G1000000'] = 12
    sheet['G1000000'].number_format = '00000'
    sheet.merge_cells('G1000000:G1000002')
    sheet['I1000000'] = 'B'
    sheet['I1000002'] = 'C'
    sheet['I1000003'] = '缺少合同'
    sheet['XFD1048576'].number_format = '0.00'
    data = io.BytesIO()
    book.save(data)
    raw = data.getvalue()
    preview = mapped_post(mapped_http, 'preview', raw).json()
    assert (preview['sheet'], preview['header_row']) == ('Iteam表', 3)
    assert {k: preview['suggestions'][k] for k in ('contract', 'code', 'po')} == dict(contract=7, code=9, po=6)
    labels = {c['index']: c['label'] for c in preview['columns']}
    rule = dict(sheet=preview['sheet'], header_row=3, columns={
        field: dict(index=i, label=labels[i]) for field, i in preview['suggestions'].items()
    })

    # Fail fast if padding is ever expanded again, without relying on wall-clock timing.
    original = ScheduleSheet.add_row

    def bounded_add(sheet, *args, **kwargs):
        assert len(sheet.rows) < 7
        original(sheet, *args, **kwargs)

    monkeypatch.setattr(ScheduleSheet, 'add_row', bounded_add)
    for changed in (3, 0):
        result = mapped_post(mapped_http, 'mapped', raw, mapping=json.dumps(rule))
        assert result.status_code == 200
        assert result.json()['changed_rows'] == changed
        assert result.json()['skipped_locations'] == [{'sheet': 'Iteam表', 'row': 1000003}]
        [batch] = import_history(mapped_http)
        assert [(r['row'], r['contract'], r['code']) for r in batch['rows']] == [
            (4, 'C1', 'A'), (1000000, '00012', 'B'), (1000002, '00012', 'C'),
        ]
        assert batch['rows'][0]['quantity'] == 0
        assert batch['rows'][0]['po'] == 'P1'


def test_weekly_preview_requires_unambiguous_headings_and_preserves_existing_choices(mapped_http):
    def suggest(header):
        raw = workbook_bytes(header, [])
        return mapped_post(mapped_http, 'preview', raw, sheet='接单表', header_row=3).json()['suggestions']

    header = ['產品編號', 'WM\n PO号', '360合同号']
    assert suggest(header) == dict(code=1, po=2, contract=3)
    assert 'contract' not in suggest(header[1:])
    assert 'contract' not in suggest(header + ['WM PO号'])
    assert suggest(header + ['货号']) == dict(code=4)
    assert suggest(header + ['合同号', '货号']) == dict(contract=4, code=5)


def test_po_item_preview_uses_source_headings_and_imports_the_selected_values(mapped_http):
    header = ['接单日期', '第三方客户名称', '走货国家', 'PO号', '客户\n PO 号', 'SKU', 'ITEM#', '中文名',
              'PO数量\n(pcs)', '内箱装箱数量(pcs)', '外箱装箱数量(pcs)', '总箱数']
    values = [None, '客户甲', '美国', '000321', '000543', 'SKU-01', '15749-S001', '公仔', 120, 6, 12, 10]
    raw = workbook_bytes(header, [values])
    preview = mapped_post(mapped_http, 'preview', raw).json()
    assert (preview['sheet'], preview['header_row']) == ('接单表', 3)
    assert [c['label'] for c in preview['columns']] == header
    expected = dict(contract=4, code=7, name=8, customer=2, po=5, quantity=9, coefficient=11)
    assert {key: preview['suggestions'][key] for key in expected} == expected
    cols = {key: dict(index=i, label=header[i - 1]) for key, i in preview['suggestions'].items()}
    rule = dict(sheet='接单表', header_row=3, columns=cols)
    assert not schedule_rows(mapped_http)
    assert mapped_post(mapped_http, 'mapped', raw, mapping=json.dumps(rule)).status_code == 200
    row, = schedule_rows(mapped_http)
    assert (row['contract_no'], row['product_code'], row['product_name']) == ('000321', '15749-S001', '公仔')
    assert (row['customer'], row['customer_po'], row['quantity'], row['packing']) == ('客户甲', '000543', 120, 12)
    assert mapped_post(mapped_http, 'mapped', raw, mapping=json.dumps(rule)).json()['changed_rows'] == 0


def test_po_item_suggestions_follow_reordered_columns_and_leave_other_layouts_alone(mapped_http):
    def suggest(header):
        raw = workbook_bytes(header, [])
        return mapped_post(mapped_http, 'preview', raw, sheet='接单表', header_row=3).json()['suggestions']

    reordered = ['SKU', '中文名', 'Item＃', 'PO 号', '第三方客户名称', '客户 PO号', '外箱装箱数量（pcs）', 'PO数量(pcs)']
    assert suggest(reordered) == dict(contract=4, code=3, name=2, customer=5, po=6, coefficient=7, quantity=8)
    assert suggest(reordered + ['360合同号']) == suggest(reordered)
    assert 'contract' not in suggest(reordered + ['PO号'])
    assert 'contract' not in suggest(['SKU', 'PO号', '中文名'])
    assert 'contract' not in suggest(['SKU', 'PO号', 'ITEM#'])
    assert 'contract' not in suggest(['SKU', 'PO号', 'ITEM', '中文名'])
    assert 'quantity' not in suggest(reordered + ['PO数量（PCS）'])
    assert suggest(reordered + ['合同号'])['contract'] == 9
    old = suggest(['正单合同号', 'SKU', '产品货号', '产品名称', 'PO数量', 'CRD'])
    assert (old['contract'], old['code'], old['name']) == (1, 3, 4)


@pytest.mark.parametrize('xls', [True, False])
def test_multi_sheet_mapped_import_validates_the_whole_selection_and_tracks_one_batch(mapped_http, xls):
    http = mapped_http
    book = xlwt.Workbook() if xls else Workbook()
    if not xls:
        book.remove(book.active)
    first = [['合同号', '货号', '数量'], ['001', 'ABC', 3]]
    for title, rows in {
        '一组': first, '二组': [['说明'], ['货号', '单位', '合同号', '数量'], ['ABC', '件', '001', 5]],
        '未勾选': [first[0], ['002', 'DEF', 4]], '没有明细': [first[0]], '已完成': first, '隐藏': first,
    }.items():
        sheet = book.add_sheet(title) if xls else book.create_sheet(title)
        for i, row in enumerate(rows):
            for j, value in enumerate(row):
                if xls:
                    sheet.write(i, j, value)
                else:
                    sheet.cell(i + 1, j + 1, value)
        if title == '隐藏':
            if xls:
                sheet.visibility = 1
            else:
                sheet.sheet_state = 'hidden'
    raw = io.BytesIO()
    book.save(raw)

    def send(action, **kwargs):
        return mapped_post(http, action, raw.getvalue(), filename='set.xls' if xls else 'set.xlsx', **kwargs)

    assert send('preview', header_rows=json.dumps({'二组': 201})).status_code == 422
    preview = send('preview', header_rows=json.dumps({'二组': 2})).json()
    pages = {p['sheet']: p for p in [preview, *preview['others']]}
    assert set(pages) == {'一组', '二组', '未勾选', '没有明细'}
    assert pages['二组']['columns'][3]['sample'] == '5'
    a = dict(sheet='一组', header_row=1, columns={
        'contract': dict(index=1, label='合同号'), 'code': dict(index=2, label='货号'), 'quantity': dict(index=3, label='数量')})
    b = dict(sheet='二组', header_row=2, columns={
        'contract': dict(index=3, label='合同号'), 'code': dict(index=1, label='货号'), 'quantity': dict(index=4, label='数量')})
    for bad in ([], [a, a], [a, dict(b, columns={'code': b['columns']['code']})],
                *([a, dict(a, sheet=name)] for name in ['隐藏', '已完成', '没有明细', '不存在'])):
        assert send('mapped', mapping=json.dumps(bad)).status_code == 422
    stale = send('mapped', mapping=json.dumps([a, dict(b, header_row=1)]))
    assert stale.status_code == 409 and '二组' in stale.json()['detail']
    assert schedule_rows(http) == [] and import_history(http) == []
    result = send('mapped', mapping=json.dumps([b, a])).json()
    assert result['sheet_count'] == result['changed_rows'] == 2 and result['groups'] == 1
    [batch] = import_history(http)
    assert batch['id'] == result['batch_id']
    assert {(r['sheet'], r['row'], r['quantity']) for r in batch['rows']} == {('一组', 2, 3), ('二组', 3, 5)}
    assert send('mapped', mapping=json.dumps([a, b])).json()['changed_rows'] == 0
    assert len(import_history(http)) == 1 and len(schedule_rows(http)) == 2


def test_multi_sheet_same_split_replay_does_not_move_brand_or_batch(mapped_http):
    book = Workbook()
    book.remove(book.active)
    rules = []
    for title in ['A', 'B', 'D']:
        sheet = book.create_sheet(title)
        sheet.append(['合同号', '货号', '数量', '品牌'])
        sheet.append(['C', 'P', 10, title])
        cols = dict(contract=dict(index=1, label='合同号'), code=dict(index=2, label='货号'),
                    quantity=dict(index=3, label='数量'))
        if title != 'A':
            cols['brand'] = dict(index=4, label='品牌')
        rules.append(dict(sheet=title, header_row=1, columns=cols))
    data = io.BytesIO()
    book.save(data)
    for changed in (3, 0):
        result = mapped_post(mapped_http, 'mapped', data.getvalue(), mapping=json.dumps(rules)).json()
        assert result['changed_rows'] == changed
        [batch] = import_history(mapped_http)
        assert len(batch['rows']) == 3
        with contextmanager(mapped_http.app.dependency_overrides[get_db])() as db:
            items = json.loads(db.get(ShippingTask, result['task_ids'][0]).items_json)
            assert [(i['_schedule_file']['sheet'], i['brand']) for i in items] == [('A', ''), ('B', 'B'), ('D', 'D')]


def test_import_history_batch_ownership_partial_delete_and_legacy(mapped_http):
    http = mapped_http
    def send(qty, filename):
        raw = workbook_bytes(['合同号', '货号', '数量'], [['C', 'A', qty], ['C', 'B', 2], ['C', 'D', 3]])
        return upload(http, raw, filename=filename).json()['task_ids'][0]
    original = send(1, 'v1.xlsx')
    [old] = import_history(http)
    assert send(6, 'v2.xlsx') == original
    batches = {b['filename']: b for b in import_history(http)}
    first, second = batches['v1.xlsx'], batches['v2.xlsx']
    assert [r['code'] for r in first['rows']] == ['B', 'D']
    [row] = second['rows']
    assert (row['code'], row['quantity']) == ('A', 6)
    b, d = [r['token'] for r in first['rows']]
    assert delete_rows(http, first['id'], b, row['token']).status_code == 409
    assert delete_rows(http, first['id'], old['rows'][1]['token']).status_code == 409
    assert delete_rows(http, first['id'], b, b).status_code == 422
    assert len(schedule_rows(http)) == 3
    assert delete_rows(http, first['id'], b).json() == {'deleted': 1}
    assert delete_rows(http, first['id'], d).status_code == 409
    assert {r['product_code'] for r in schedule_rows(http)} == {'A', 'D'}
    with contextmanager(http.app.dependency_overrides[get_db])() as db:
        task = db.get(ShippingTask, original)
        items = json.loads(task.items_json)
        items[0].pop('_schedule_file')
        task.items_json = json.dumps(items)
        db.commit()
    assert len(import_history(http)) == 2
    for step in range(2):
        batch = import_history(http)[-1]
        if step == 0:
            assert batch['id'].startswith('legacy-')
        assert delete_rows(http, batch['id'], *[r['token'] for r in batch['rows']]).json() == {'deleted': 1}
    assert schedule_rows(http) == []
    assert send(1, 'v3.xlsx') != original


def test_import_history_permissions_and_protection_rechecked_at_delete(mapped_http):
    http = mapped_http
    raw = workbook_bytes(['合同号', '货号'], [[str(i), 'ABC'] for i in range(4)])
    result = upload(http, raw).json()
    [batch] = import_history(http)
    tokens = [r['token'] for r in batch['rows']]
    user = http.app.dependency_overrides[get_current_user]()
    read = frozenset({'shipping:read'})
    http.app.dependency_overrides[get_current_user] = lambda: replace(
        user, permissions=read, grants=(replace(user.grants[0], permissions=read),))
    for factory in ('huaxing', 'huakang-b'):
        assert mapped_post(http, 'preview', raw, factory=factory).status_code == 403
        assert mapped_post(http, 'mapped', raw, factory=factory, mapping='{}').status_code == 403
        assert http.get(IMPORT + 'history', params={'factory_id': factory}).status_code == 403
        assert delete_rows(http, batch['id'], *tokens, factory=factory).status_code == 403
    http.app.dependency_overrides[get_current_user] = lambda: user
    assert delete_rows(http, batch['id'], *tokens, factory='huakang-b').status_code == 403
    ids = result['task_ids']
    with contextmanager(http.app.dependency_overrides[get_db])() as db:
        db.get(ShippingTask, ids[0]).mail_item_id = 'm'
        db.get(ShippingTask, ids[1]).status = 'cancelled'
        db.add(ShippingGeneratedDoc(id='test', task_id=ids[2], module='truck_export', factory_id='huaxing',
                                    filename='sheet.xlsx', header_json='{}', lines_json='[]', created_at='2026-12-01'))
        db.commit()
    assert delete_rows(http, batch['id'], tokens[2], tokens[3]).status_code == 409
    rows = import_history(http)[0]['rows']
    assert [r['protected'] for r in rows] == ['已关联邮件', '已流转或已取消', '已有单据', '']
    for row in rows[:3]:
        assert delete_rows(http, batch['id'], row['token']).status_code == 409
    rule = dict(sheet='接单表', header_row=3, columns={'contract': dict(index=1, label='合同号'), 'code': dict(index=2, label='货号')})
    assert mapped_post(http, 'mapped', raw, mapping=json.dumps(rule)).json()['protected_rows'] == 3
    assert len(import_history(http)[0]['rows']) == 4


def test_mapped_corrected_identifier_belongs_to_new_file_only(mapped_http):
    http = mapped_http
    upload(http, workbook_bytes(['合同号', '备案号'], [['C', 12]]))
    [before] = import_history(http)
    book = Workbook()
    book.active.append(['合同号', '备案号'])
    book.active.append(['C', 12])
    book.active['B2'].number_format = '0000'
    data = io.BytesIO()
    book.save(data)
    rule = dict(sheet=book.active.title, header_row=1, columns={'contract': dict(index=1, label='合同号'), 'code': dict(index=2, label='备案号')})
    for count in (1, 0):
        result = mapped_post(http, 'mapped', data.getvalue(), mapping=json.dumps(rule)).json()
        assert result['changed_rows'] == count
    [after] = import_history(http)
    assert after['id'] != before['id']
    assert [r['code'] for r in after['rows']] == ['0012']
    assert delete_rows(http, before['id'], after['rows'][0]['token']).status_code == 409


def test_mapped_repeated_custom_header_is_not_an_order(mapped_http):
    labels = ['供应商合同编码', '供应商物料', '实发']
    raw = workbook_bytes(labels, [['C1', 'P1', 100], labels, ['C2', 'P2', 200]])
    rule = dict(sheet='接单表', header_row=3, columns={
        key: dict(index=i+1, label=labels[i]) for i, key in enumerate(('contract', 'code', 'quantity'))
    })
    response = mapped_post(mapped_http, 'mapped', raw, mapping=json.dumps(rule))
    assert response.json()['rows'] == 2
    assert [r['code'] for r in import_history(mapped_http)[0]['rows']] == ['P1', 'P2']


def test_import_history_retained_mail_task_protects_referenced_file(mapped_http):
    http = mapped_http
    [task_id] = upload(http, workbook_bytes(['合同号', '备案号'], [['C', 'A']])).json()['task_ids']
    [before] = import_history(http)
    with contextmanager(http.app.dependency_overrides[get_db])() as db:
        source = db.get(ShippingTask, task_id)
        attrs = {col.name: getattr(source, col.name) for col in ShippingTask.__table__.columns}
        attrs.update(id='mail-copy', source='mail', source_group_key=task_id, items_json='[]')
        db.add(ShippingTask(**attrs))
        db.commit()
    assert delete_rows(http, before['id'], before['rows'][0]['token']).status_code == 409
    assert import_history(http)[0]['rows'][0]['protected'] == '已关联邮件'


def huaxing_size_file(*, legacy=False, orders=True, hidden=False, blank=False):
    book = xlwt.Workbook() if legacy else Workbook()
    if not legacy:
        book.remove(book.active)

    def add_sheet(title, rows):
        sheet = book.add_sheet(title) if legacy else book.create_sheet(title)
        for i, row in enumerate(rows):
            for j, value in enumerate(row):
                if legacy:
                    sheet.write(i, j, value)
                else:
                    sheet.cell(i + 1, j + 1, value)
        return sheet

    size = add_sheet('尺码', [
        ['本周更新'],
        [None, None, '彩盒 SIZE (CM)', None, None, '外箱尺寸（厘米）'],
        ['装箱数', '货号', 'L', 'W', 'H', '长', '宽', '高', '毛重 (KG)', '净重 (KG)', '产品名称'],
        [6, '00123', 1, 2, 3, None if blank else 35, 26, 15, 5.4, 4.1, '样品'],
        [9, '00126', 4, 5, 6, None, None, None, 0, 0, '空白'],
        [8, '00124', 4, 5, 6, 0, 0, 0, 0, 0, '无尺寸'],
    ])
    if hidden:
        if legacy:
            size.visibility = 1
        else:
            size.sheet_state = 'hidden'
    if orders:
        add_sheet('接单表', [['货号', '合同号', '数量'], ['SKU-1', 'CT-1', 100]])
    else:
        add_sheet('接单表', [['客户', '数量'], ['客户甲', 100]])
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


@pytest.mark.parametrize('suffix', ['xlsx', 'xlsm', 'xls'])
@pytest.mark.parametrize('orders', [True, False])
def test_huaxing_schedule_and_mapping_endpoints_share_sizes_without_creating_phantom_orders(client, suffix, orders):
    http, _ = client
    raw = huaxing_size_file(legacy=suffix == 'xls', orders=orders)
    filename = '2027-客户甲排期2027-1-2.' + suffix
    mappings = http.post('/api/shipping/code-mappings/import', data={'factory_id': 'huaxing'},
                         files={'file': (filename, raw)})
    assert mappings.status_code == 200
    row, = mappings.json()['rows']
    assert (row['code'], row['name'], row['customer'], row['cartons'], row['perCarton']) == (
        '00123', '样品', '客户甲', '6', '-',
    )
    assert (row['cartonLength'], row['cartonWidth'], row['cartonHeight'], row['gross'], row['net']) == (
        '35', '26', '15', '5.4', '4.1',
    )
    assert not schedule_rows(http)
    for attempt in range(2):
        response = upload(http, raw, filename=filename)
        assert response.status_code == 200, response.text
        data = response.json()
        assert data['size_mappings'] == [row]
        assert data['groups'] == data['rows'] == len(data['task_ids']) == int(orders)
        assert data['created'] == int(orders and not attempt)
        assert [r['product_code'] for r in schedule_rows(http)] == (['SKU-1'] if orders else [])


@pytest.mark.parametrize('other_tab', [
    '取消订单', '已完成', '历史订单', '接单表已完成', '接单表（取消）', '取消接单表', '作废接单表', '汇总',
])
def test_huaxing_size_first_does_not_promote_another_tab_to_orders(client, other_tab):
    http, _ = client
    book = Workbook()
    size = book.active
    size.title = '尺码'
    size.append(['货号', '装箱数', '外箱SIZE(CM)', None, None, '客户名称'])
    size.append([None, None, 'L', 'W', 'H'])
    for cells in ('A1:A2', 'B1:B2', 'C1:E1', 'F1:F2'):
        size.merge_cells(cells)
    size.append(['00123', 6, 35, 26, 15, '客户甲'])
    other = book.create_sheet(other_tab)
    other.append(['合同号', '货号', '数量'])
    other.append(['CT-OLD', 'OLD', 40])
    buf = io.BytesIO()
    book.save(buf)
    filename = '2026-12-15华兴生产排期.xlsx'
    raw = buf.getvalue()
    mappings = http.post('/api/shipping/code-mappings/import', data={'factory_id': 'huaxing'},
                         files={'file': (filename, raw)})
    assert mappings.status_code == 200
    row, = mappings.json()['rows']
    assert (row['code'], row['customer'], row['cartons']) == ('00123', '客户甲', '6')
    result = upload(http, raw, filename=filename)
    assert result.status_code == 200
    assert result.json()['size_mappings'] == [row]
    assert not result.json()['task_ids'] and result.json()['groups'] == 0
    assert schedule_rows(http) == []


def test_schedule_size_import_is_factory_scoped_and_does_not_require_matching_customer(client):
    http, _ = client
    raw = huaxing_size_file()
    assert upload(http, raw, 'huakang-a').status_code == 403
    row, = upload(http, raw, filename='交货资料.xlsx').json()['size_mappings']
    assert (row['code'], row['customer']) == ('00123', '-')
    assert 'size_mappings' not in upload(http, huaxing_size_file(hidden=True)).json()
    assert upload(http, huaxing_size_file(blank=True)).json()['size_mappings'] == []
    assert 'size_mappings' not in upload(http, workbook_bytes(['货号', '合同号'], [['A', 'B']])).json()


def test_other_factory_schedule_never_returns_huaxing_sizes(huakang_a_http):
    response = upload(huakang_a_http, huaxing_size_file(), 'huakang-a')
    assert response.status_code == 200 and 'size_mappings' not in response.json()
    assert upload(huakang_a_http, huaxing_size_file(), 'huaxing').status_code == 403


def test_encrypted_huaxing_schedule_extracts_sizes_after_password_retry_only(client):
    from msoffcrypto import OfficeFile

    http, _ = client
    encrypted = io.BytesIO()
    OfficeFile(io.BytesIO(huaxing_size_file())).encrypt('size-test', encrypted)
    assert upload(http, encrypted.getvalue()).status_code == 422
    assert not schedule_rows(http)
    retry = http.post('/api/shipping/schedule-import/file', data={'factory_id': 'huaxing', 'password': 'size-test'},
                      files={'file': ('排期.xlsx', encrypted.getvalue())})
    assert retry.status_code == 200 and retry.json()['created'] == 1
    assert [r['code'] for r in retry.json()['size_mappings']] == ['00123']


def test_encrypted_upload_retries_without_writing_or_crossing_factories(client):
    from msoffcrypto import OfficeFile

    http, _ = client
    raw = workbook_bytes(['合同号', '产品编号', '数量'], [['D-5', 'SKU-1', 12]])
    encrypted = io.BytesIO()
    OfficeFile(io.BytesIO(raw)).encrypt('fixture-only', encrypted)
    request = {'file': ('schedule.xlsx', encrypted.getvalue())}
    url = '/api/shipping/schedule-import/file'
    assert http.post(url, data={'factory_id': 'huakang-a', 'password': 'fixture-only'}, files=request).status_code == 403
    for password, code in [('', 'PASSWORD_REQUIRED'), ('wrong', 'INVALID_PASSWORD')]:
        result = http.post(url, data={'factory_id': 'huaxing', 'password': password}, files=request)
        assert result.status_code == 422
        assert result.json()['detail']['code'] == code
        assert not schedule_rows(http)
    accepted = http.post(url, data={'factory_id': 'huaxing', 'password': 'fixture-only'}, files=request)
    assert accepted.status_code == 200
    assert accepted.json()['rows'] == 1
    assert [row['product_code'] for row in schedule_rows(http)] == ['SKU-1']


def test_zuru_rbc_import_reads_named_active_sheets_and_preserves_business_fields(client):
    http, _ = client
    workbook = Workbook()
    workbook.active.title = '汇总'
    for title in ('92120', '92120已完成', '92121', '92145排期', '取消订单'):
        sheet = workbook.create_sheet(title)
        sheet.append(['生产排期'])
        sheet.append(['来单\n日期', '客户名称', '走货\n国家', '正单合同号', '第三方客户\n PO NO#', 'SKU',
                      '产品货号', '产品名称', 'PO数量', '内箱\n装箱数', '外箱\n装箱数', '总箱数', 'CRD', '验货日期', '走货日期'])
        if title != '92145排期':
            sheet.append([date(2026, 11, 15), '示例客户', '美国', f'RBC-{title}', 'PO-001', '不作为备案号',
                          'ITEM-' + title, '玩具', 120, 3, 12, 10, date(2026, 12, 20), date(2026, 12, 18), date(2026, 12, 22)])
    raw = io.BytesIO()
    workbook.save(raw)
    result = upload(http, raw.getvalue())
    assert result.status_code == 200
    assert result.json()['rows'] == 2
    rows = schedule_rows(http)
    assert {row['product_code'] for row in rows} == {'ITEM-92120', 'ITEM-92121'}
    assert {(row['contract_no'], row['product_code'], row['customer_po'], row['quantity']) for row in rows} == {
        (f'RBC-{title}', f'ITEM-{title}', 'PO-001', 120) for title in ('92120', '92121')
    }
    assert all(row['cartons'] == 10 and row['packing'] == 12 and row['requested_ship_date'] == '2026-12-20'
               and row['planned_ship_date'] == '2026-12-22' for row in rows)
    for title in ('汇总', '92120', '92121', '92145排期'):
        del workbook[title]
    history_only = io.BytesIO()
    workbook.save(history_only)
    assert upload(http, history_only.getvalue()).status_code == 422
    assert schedule_rows(http) == rows


@pytest.fixture
def huakang_a_http(client):
    http, user = client
    http.app.dependency_overrides[get_current_user] = lambda: replace(
        user, factory_scopes=('huakang-a',),
        grants=(AuthGrantContext('shipping', '船务', 'huakang-a', '*', user.permissions),),
    )
    return http


def test_huakang_a_file_requires_contract_even_with_so_and_po(huakang_a_http):
    http, factory = huakang_a_http, 'huakang-a'
    header = ['合同号', 'SO', '产品编号', '数量', '客户PO']
    invalid = [[value, 'SO1', 'SKIP', 3, '001'] for value in ('', '/', '／', ' - ', '—', '未填合同号')]
    valid = ['00042/10', 'SO1', 'KEEP', 0, '/']
    result = upload(http, workbook_bytes(header, [*invalid, valid]), factory)
    assert result.status_code == 200, result.text
    assert result.json()['skipped_locations'] == [{'sheet': '接单表', 'row': n} for n in range(4, 10)]
    row, = schedule_rows(http, factory)
    assert (row['contract_no'], row['product_code'], row['quantity']) == ('00042/10', 'KEEP', 0)
    rejected = upload(http, workbook_bytes(header, invalid), factory)
    assert rejected.status_code == 422 and '合同号和货号' in rejected.text
    assert schedule_rows(http, factory) == [row]


def test_so_only_schedule_still_imports_for_huaxing(client):
    http, _ = client
    result = upload(http, workbook_bytes(['SO', '产品编号', '数量'], [['SO1', 'SKU', 3]]))
    assert result.status_code == 200
    row, = schedule_rows(http)
    assert (row['contract_no'], row['so_number']) == ('', 'SO1')


def rbc_workbook(titles, *, legacy=False, hidden=()):
    book = xlwt.Workbook() if legacy else Workbook()
    if not legacy:
        book.remove(book.active)
    for title in titles:
        rows = [
            ['正单合同号', '第三方客户\n PO NO#', 'SKU', '产品货号', 'PO数量', '外箱装箱数', '总箱数', 'CRD', '客户名称'],
            ['CT-' + title, '0001A', 'SKU', 'ITEM-' + title, 72, 24, 3, '2026-12-14', '商店-' + title],
        ]
        if legacy:
            sheet = book.add_sheet(title)
            sheet.visibility = int(title in hidden)
            for i, row in enumerate(rows):
                for j, value in enumerate(row):
                    sheet.write(i, j, value)
        else:
            sheet = book.create_sheet(title)
            if title in hidden:
                sheet.sheet_state = 'hidden'
            for row in rows:
                sheet.append(row)
    data = io.BytesIO()
    book.save(data)
    return data.getvalue()


@pytest.mark.parametrize('filename', [
    '2026年 ZURU RBC92120-92121-92145-92167生产排期01-02.xlsx', '2026年zuru #7790排期.xlsm', 'ZURU.xls',
])
def test_huakang_a_rbc_reads_only_six_exact_visible_sheets(huakang_a_http, filename):
    http = huakang_a_http
    active = ('92120', '92121', '92167', '92157', '92158', '92159')
    excluded = ('货价表', '92120已完成', '92145已验货', '取消订单', '包装MA扣数表', '生产 MA扣数表',
                '92145排期', '92120排期', '92121备份', '99999', '接单表')
    raw = rbc_workbook((*excluded, *reversed(active)), legacy=filename.endswith('.xls'))
    assert upload(http, raw, factory='huaxing', filename=filename).status_code == 403
    result = upload(http, raw, factory='huakang-a', filename=filename)
    assert result.status_code == 200
    assert result.json()['rows'] == result.json()['created'] == 6
    rows = schedule_rows(http, 'huakang-a')
    assert {(r['customer'], r['trading_house']) for r in rows} == {('ZURU', '商店-' + title) for title in active}
    assert {(r['contract_no'], r['product_code'], r['customer_po'], r['quantity'], r['cartons'], r['packing'])
            for r in rows} == {('CT-' + title, 'ITEM-' + title, '0001A', 72, 3, 24) for title in active}

    subset = rbc_workbook(('92120已完成', '92159', '92120'), legacy=filename.endswith('.xls'), hidden=('92120',))
    retry = upload(http, subset, factory='huakang-a', filename=filename).json()
    assert (retry['rows'], retry['updated'], retry['created']) == (1, 1, 0)
    assert retry['task_ids'] == [next(r['task_id'] for r in rows if r['product_code'] == 'ITEM-92159')]
    assert schedule_rows(http, 'huakang-a') == rows


MINI_BALL_FILENAME = '2026年ZURU #77902-77903 迷你球生产排期01-02.xlsx'


def mini_ball_book():
    book = Workbook()
    book.active.title = '接单表'
    book.active.append(['合同号', '产品编号', '数量'])
    book.active.append(['OTHER', 'IGNORE', 99])
    for title in ('77902已完成', '77903 已完成', '半成品MA', '车缝MA ', '包装MA', '取消单',
                  '77902排期', '77903备份', '92120', '77903', '77902'):
        sheet = book.create_sheet(title)
        sheet.append(['生产排期'])
        sheet.append(['更新日期'])
        sheet.append(['香港接单日期', '第三方客户名称', '走货国家', 'ZURU PO NO#', '第三方客户\nPO NO#',
                      'SKU', 'ITEM#' if title == '77903' else 'ITEM#（货号）', '货品名称', 'PO数量(只)',
                      '内箱装箱数量(只)', '外箱装箱数量（只）', '总箱数', 'CRD', '计划验货期', '客户', '报关货号', '备注'])
        sheet.append(['2026-09-29', 'Retailer', '墨西哥', '9000000001-1', '0000000123', 'SKU-10',
                      title.strip() + '-S001', '迷你球', 624, 24, 48, 13, '2026-12-03', '待复期', '品牌', '其它', '备注1'])
    return book


def upload_mini_ball(http, book, filename=MINI_BALL_FILENAME, factory='huakang-a'):
    data = io.BytesIO()
    book.save(data)
    return upload(http, data.getvalue(), factory, filename)


def test_mapped_known_templates_prefer_registration_number_over_sku(huakang_a_http):
    data = io.BytesIO()
    mini_ball_book().save(data)
    for filename, raw, title, position in [
        (MINI_BALL_FILENAME, data.getvalue(), '77902', 7),
        ('ZURU RBC.xlsx', rbc_workbook(['92120', '92120已完成']), '92120', 4),
    ]:
        preview = mapped_post(huakang_a_http, 'preview', raw, factory='huakang-a', filename=filename, sheet=title)
        assert preview.json()['suggestions']['code'] == position
        assert preview.json()['sheet'] == title


@pytest.mark.parametrize('start', [3, 16, 200])
def test_multi_sheet_mini_ball_missing_header_and_wrong_sku_block_entire_selection(huakang_a_http, mapped_http, start):
    book = mini_ball_book()
    if start > 3:
        for sheet in book.worksheets:
            sheet.insert_rows(1, start - 3)

    def send(action, **kwargs):
        data = io.BytesIO()
        book.save(data)
        return mapped_post(huakang_a_http, action, data.getvalue(), factory='huakang-a', filename='book.xlsx', **kwargs)

    rules = [dict(sheet=title, header_row=start, columns={
        'contract': dict(index=4, label='ZURU PO NO#'), 'code': dict(index=7, label=book[title].cell(start, 7).value),
    }) for title in ('77902', '77903')]
    book['77903'].cell(start, 12).value = ''
    preview = send('preview', header_rows=json.dumps({'77902': start, '77903': start})).json()
    assert preview['sheet'] == '77902'
    [bad] = preview['others']
    assert '总箱数' in bad['issue'] and 'code' not in bad['suggestions']
    assert send('mapped', mapping=json.dumps(rules)).status_code == 422
    book['77903'].cell(start, 12).value = '总箱数'
    rules[1]['columns']['code'] = dict(index=6, label='SKU')
    assert send('mapped', mapping=json.dumps(rules)).status_code == 422
    assert not schedule_rows(huakang_a_http, 'huakang-a')
    rules[1]['columns']['code'] = dict(index=7, label='ITEM#')
    assert send('mapped', mapping=json.dumps(rules)).json()['changed_rows'] == 2


def test_huakang_a_mini_ball_reads_both_item_headings_and_keeps_split_orders(huakang_a_http):
    http = huakang_a_http
    book = mini_ball_book()
    sheet = book['77902']
    sheet.append(['2026-09-29', 'Retailer', '墨西哥', '9000000001-1', '0000000123', 'SKU-20',
                  '77902-S001', '迷你球', 48, 24, 48, 1, '2026-12-03', '2026-12-01'])
    sheet.append(['', 'Retailer', '', 'CT/10', '', 'SKU-30', 'ITEM/2', '迷你球', 24, 0, 24, 1, '2027-01-01'])
    sheet.append(['', 'Retailer', '', '/', 'PO', 'SKU-40', 'ITEM', '无合同号', 24])
    sheet.append(['', 'Retailer', '', 'CT', 'PO', 'SKU-50', '', '无货号', 24])
    sheet.append([cell.value for cell in sheet[3]])
    result = upload_mini_ball(http, book).json()
    assert (result['created'], result['rows'], result['skipped_rows']) == (2, 4, 2)
    assert result['skipped_locations'] == [{'sheet': '77902', 'row': n} for n in (7, 8)]
    rows = schedule_rows(http, 'huakang-a')
    assert {(r['customer'], r['trading_house']) for r in rows} == {('ZURU', 'Retailer')}
    assert {(r['contract_no'], r['product_code'], r['customer_po'], r['quantity']) for r in rows} == {
        ('9000000001-1', '77902-S001', '0000000123', 624),
        ('9000000001-1', '77902-S001', '0000000123', 48),
        ('9000000001-1', '77903-S001', '0000000123', 624),
        ('CT/10', 'ITEM/2', '', 24),
    }
    row, = (r for r in rows if r['product_code'] == '77903-S001')
    assert (row['product_name'], row['cartons'], row['packing'], row['remark']) == ('迷你球', 13, 48, '备注1')
    assert (row['order_date'], row['requested_ship_date'], row['inspection_date'], row['country']) == (
        '2026-09-29', '2026-12-03', '待复期', '墨西哥')
    again = upload_mini_ball(http, book).json()
    assert (again['created'], again['updated']) == (0, 2)
    assert schedule_rows(http, 'huakang-a') == rows


def test_mini_ball_selection_requires_visible_exact_tabs_and_correct_headers(huakang_a_http):
    book = mini_ball_book()
    book['77902'].sheet_state = 'hidden'
    book['77903'].title = '77903 '
    assert upload_mini_ball(huakang_a_http, book, '排期.xlsx').json()['rows'] == 1
    before = schedule_rows(huakang_a_http, 'huakang-a')
    assert [row['product_code'] for row in before] == ['77903-S001']
    book['77903 '].sheet_state = 'hidden'
    for filename in (MINI_BALL_FILENAME, '排期.xlsx'):
        assert upload_mini_ball(huakang_a_http, book, filename).status_code == 422
    book['77903 '].sheet_state = 'visible'
    book['77902'].sheet_state = 'visible'
    book['77902']['G3'] = '系统货号'
    assert upload_mini_ball(huakang_a_http, book).status_code == 422
    assert schedule_rows(huakang_a_http, 'huakang-a') == before


def test_mini_ball_selection_does_not_change_other_factories(client):
    http, _ = client
    book = mini_ball_book()
    assert upload_mini_ball(http, book).status_code == 403
    assert upload_mini_ball(http, book, factory='huaxing').status_code == 200
    row, = schedule_rows(http)
    assert row['contract_no'] == 'OTHER'


DICKIE_FILENAME = '河源华康A迪奇客排货表2026-1-2.xlsx'


def dickie_workbook(*, title='迪奇排期', hidden=False, legacy=False, invalid=False):
    book = xlwt.Workbook() if legacy else Workbook()
    if not legacy:
        book.remove(book.active)

    def add(label, content, hide=False):
        if legacy:
            sheet = book.add_sheet(label)
            sheet.visibility = int(hide)
            for i, values in enumerate(content):
                for j, value in enumerate(values):
                    sheet.write(i, j, value)
        else:
            sheet = book.create_sheet(label)
            sheet.sheet_state = 'hidden' if hide else 'visible'
            for values in content:
                sheet.append(values)

    other = [['合同号', '货号', '数量'], ['OTHER', 'OTHER-SKU', 9000]]
    for label in ('迪奇', '迪奇已验货', '备料明细', 'MO数量', '取消单', '接单表'):
        add(label, other)
    if title:
        add(title, other if invalid else [
            ['迪奇客排期表'], ['更新日期'],
            ['客名', '正单合同号', '产品货号', '产品名称', '订单数量', '验货日期', '走货期', '验货\n结果',
             '客户名称', '第三方客户\n PO NO#', '外箱\n装箱数', '总箱数', '备注', '来单\n日期', '走货\n国家'],
            ['迪奇', 'MO-0', '20 330 1111', '玩具车', 0, 'MO', 'MO', '', '', '1000', '5', 0],
            ['迪奇', '', 'NO-CONTRACT', '无合同号', 0, 'MO', 'MO', '', '', '3333', '6', 0],
            ['迪奇', 'SC1/600', '20 330 7003', '英雄救护车', 195, '2025-06-05', '2025-06-06', '',
             '零售客户', '001/10 195pc\n002/10 108pc', '5', 39, '原表备注', '2025-03-01', '美国'],
            ['以下为验货合格订单'],
            ['迪奇', 'SC2/100', 'SKU2', '消防车', 100, '2024-05-09', '2024.5.10', 'Pass', '', '02/10', '5', 20, '分批'],
            ['迪奇', 'SC2/100', 'SKU2', '消防车', 150, '2024-05-09', '2024.5.10', '', '', '03/10', '5', 30],
        ], hidden)
    data = io.BytesIO()
    book.save(data)
    return data.getvalue()


@pytest.mark.parametrize('legacy', [False, True])
def test_dickie_only_reads_the_selected_tab_including_its_own_sections(huakang_a_http, legacy):
    http = huakang_a_http
    filename = DICKIE_FILENAME if not legacy else '排期.xls'
    raw = dickie_workbook(title=' 迪奇排期 ', legacy=legacy)
    result = upload(http, raw, 'huakang-a', filename).json()
    assert (result['rows'], result['created'], result['undated_rows']) == (4, 3, 1)
    assert result['skipped_locations'] == [{'sheet': ' 迪奇排期 ', 'row': 5}]
    rows = schedule_rows(http, 'huakang-a')
    assert {r['contract_no'] for r in rows} == {'MO-0', 'SC1/600', 'SC2/100'}
    assert {r['customer'] for r in rows} == {'迪奇'}
    active, = (r for r in rows if r['contract_no'] == 'SC1/600')
    assert (active['product_code'], active['product_name'], active['quantity'], active['cartons'], active['packing']) == (
        '20 330 7003', '英雄救护车', 195, 39, 5,
    )
    assert (active['customer_po'], active['trading_house']) == ('001/10 195pc\n002/10 108pc', '零售客户')
    assert (active['order_date'], active['requested_ship_date'], active['country']) == ('2025-03-01', '2025-06-06', '美国')
    mo, = (r for r in rows if r['contract_no'] == 'MO-0')
    assert (mo['quantity'], mo['cartons'], mo['remark'], mo['requested_ship_date']) == (0, 0, 'MO', '')
    assert {(r['remark'], r['quantity']) for r in rows if r['contract_no'] == 'SC2/100'} == {
        ('验货合格区 · 分批', 100), ('验货合格区', 150),
    }
    lookup = http.get('/api/shipping/schedule/rows', params={
        'factory_id': 'huakang-a', 'contract_no': 'SC2/100', 'product_code': 'SKU2',
    }).json()['rows']
    assert {row['remark'] for row in lookup} == {'分批', ''}
    assert upload(http, raw, 'huakang-a', filename).json()['created'] == 0
    assert schedule_rows(http, 'huakang-a') == rows


@pytest.mark.parametrize('options', [{'title': None}, {'hidden': True}, {'title': '迪奇排期备份'}, {'invalid': True}])
def test_dickie_rejects_missing_hidden_or_wrong_sheets_without_fallback(huakang_a_http, options):
    result = upload(huakang_a_http, dickie_workbook(**options), 'huakang-a', DICKIE_FILENAME)
    assert result.status_code == 422 and '迪奇排期' in result.json()['detail']
    assert schedule_rows(huakang_a_http, 'huakang-a') == []


def test_dickie_is_scoped_to_huakang_a(client):
    http, _ = client
    raw = dickie_workbook()
    assert upload(http, raw, 'huakang-a', DICKIE_FILENAME).status_code == 403
    assert upload(http, raw, 'huaxing', DICKIE_FILENAME).status_code == 200
    row, = schedule_rows(http)
    assert row['contract_no'] == 'OTHER'


HS_TAB = '2026年HS客排期表 '
HS_FILENAME = '2026年 HS客 排期表最新01-02.xlsx'
HS_HEADER = ['客户', '入单\n日期', '正单合同号', '产品货号', '产品名称', 'PO数量', '验货日期', '走货期',
             '第三方客户\n PO NO#', '外箱\n装箱数', '总箱数', '出货货号', '走货日期', 'CBM']


def hs_workbook(*, title=HS_TAB, hidden=False, legacy=False, header=HS_HEADER, name='BFF Single Pack CDU Wave 3\n BFF狗仔(36个装)新包装'):
    book = xlwt.Workbook() if legacy else Workbook()
    if not legacy:
        book.remove(book.active)

    def sheet(label, rows, hide=False):
        if legacy:
            tab = book.add_sheet(label)
            tab.visibility = int(hide)
            for index, values in enumerate(rows):
                for column, value in enumerate(values):
                    tab.write(index, column, value)
        else:
            tab = book.create_sheet(label)
            if hide:
                tab.sheet_state = 'hidden'
            for values in rows:
                tab.append(values)

    sheet('接单表', [['合同号', '货号', '数量'], ['OTHER', 'OLD', 900]])
    sheet('2025年HS客排期表 ', [HS_HEADER, ['历史', '', 'PAST', 'OLD', '产品', 1, '', '', '', 1, 1]])
    sheet('92120', [['正单合同号', '产品货号', 'PO数量', 'CRD'], ['RBC', 'OTHER', 1, '2026-12-01']])
    if title:
        sheet(title, [
            ['HeadStart排期表'], [], [], [], [], header, ['99001-0036', '产品分组'],
            ['表内客户', '2026-08-07', '9000001AB', '99001-0036', name, 36036,
             '2026-12-14', '2026-12-17', '00007/10', 36, 1001, '不要读取', '2026-12-18', 12.3],
            ['表内客户', '', '/', '/', 'Demo 赠品样品', 12000, '', '2027-04-13', '', 400, 30],
            ['表内客户', '', '/', '/', 'Demo 赠品样品', 16000, '', '2027-04-27', '', 400, 40],
            ['表内客户', '', 'CT2', '0123', 'Only English', 5],
            ['表内客户', '', 'CT3', '0124', '中文（22413 Buzz x 3）', 6],
            ['', '', '合计', '忽略', '总计', 123],
        ], hidden)
    data = io.BytesIO()
    book.save(data)
    return data.getvalue()


@pytest.mark.parametrize('filename', [HS_FILENAME, '2026年 HS客 排期表.xlsx', '排期.xls', 'HS排期.xlsm'])
def test_huakang_a_hs_only_reads_named_sheet_and_keeps_original_shipment_name(huakang_a_http, filename):
    http = huakang_a_http
    raw = hs_workbook(legacy=filename.endswith('.xls'))
    result = upload(http, raw, 'huakang-a', filename).json()
    assert (result['rows'], result['created'], result['undated_rows']) == (3, 3, 2)
    assert result['skipped_rows'] == 2 and 'unrecognized_sheets' not in result
    assert result['skipped_locations'] == [{'sheet': HS_TAB, 'row': n} for n in (9, 10)]
    rows = schedule_rows(http, 'huakang-a')
    assert {r['contract_no'] for r in rows} == {'9000001AB', 'CT2', 'CT3'}
    assert {r['customer'] for r in rows} == ({'表内客户'} if filename == '排期.xls' else {'HeadStart'})
    main, = (row for row in rows if row['contract_no'] == '9000001AB')
    assert (main['product_code'], main['quantity'], main['cartons'], main['packing']) == ('99001-0036', 36036, 1001, 36)
    assert (main['customer_po'], main['cbm'], main['order_date']) == ('00007/10', 12.3, '2026-08-07')
    assert (main['requested_ship_date'], main['planned_ship_date']) == ('2026-12-17', '2026-12-18')
    assert (main['product_name'], main['product_name_en']) == ('BFF狗仔(36个装)新包装', 'BFF Single Pack CDU Wave 3')
    assert all(r['product_code'] != '/' for r in rows)
    assert {(r['product_name'], r['cartons']) for r in rows if r['contract_no'].startswith('CT')} == {
        ('Only English', None), ('中文（22413 Buzz x 3）', None),
    }
    matched, = http.get('/api/shipping/schedule/rows', params={
        'factory_id': 'huakang-a', 'contract_no': '9000001AB', 'product_code': '99001-0036',
    }).json()['rows']
    assert matched['product_name'] == 'BFF Single Pack CDU Wave 3\n BFF狗仔(36个装)新包装'
    assert matched['schedule_product_names'] == {'zh': main['product_name'], 'en': main['product_name_en']}
    assert matched['customer'] == '表内客户' and 'product_name_en' not in matched
    again = upload(http, raw, 'huakang-a', filename).json()
    assert (again['created'], again['updated'], again['skipped_rows']) == (0, 3, 2)
    assert schedule_rows(http, 'huakang-a') == rows


def test_hs_requires_both_identifiers_but_preserves_slashes_in_numbers_and_po(huakang_a_http):
    book = Workbook()
    sheet = book.active
    sheet.title = HS_TAB
    sheet.append(HS_HEADER)
    for contract, code in [(' / ', 'OK'), ('OK', ' ／ '), ('', 'OK'), ('OK', '')]:
        sheet.append(['Headstart', '', contract, code, '无编号', 10, '', '', 'PO1'])
    data = io.BytesIO()
    book.save(data)
    rejected = upload(huakang_a_http, data.getvalue(), 'huakang-a', HS_FILENAME)
    assert rejected.status_code == 422
    assert schedule_rows(huakang_a_http, 'huakang-a') == []

    sheet.append(['Headstart', '', 'CT/10', 'SKU/2', '赠品狗仔', 100, '', '', '/'])
    data = io.BytesIO()
    book.save(data)
    result = upload(huakang_a_http, data.getvalue(), 'huakang-a', HS_FILENAME).json()
    assert (result['created'], result['rows'], result['skipped_rows']) == (1, 1, 4)
    row, = schedule_rows(huakang_a_http, 'huakang-a')
    assert (row['contract_no'], row['product_code'], row['customer_po']) == ('CT/10', 'SKU/2', '/')


@pytest.mark.parametrize('args', [
    {'hidden': True}, {'title': None}, {'title': '2026年HS客排期表 已完成'},
    {'title': '2026年HS客排期表 (2)'}, {'header': ['合同号', '货号', '数量']},
    {'legacy': True, 'hidden': True},
])
def test_huakang_a_hs_never_falls_back_to_other_tabs(huakang_a_http, args):
    filename = '2026年HS客排期表.xls' if args.get('legacy') else HS_FILENAME
    result = upload(huakang_a_http, hs_workbook(**args), 'huakang-a', filename)
    assert result.status_code == 422 and '2026年HS客排期表' in result.json()['detail']
    assert schedule_rows(huakang_a_http, 'huakang-a') == []


@pytest.mark.parametrize(('raw', 'zh', 'en'), [
    ('Disney Giftables S1 Wave 4 四代迪士尼公仔（爱洛x2；艾莎）', '四代迪士尼公仔（爱洛x2；艾莎）', 'Disney Giftables S1 Wave 4'),
    ('WOW Pets Gorilla 宠物大猩猩', '宠物大猩猩', 'WOW Pets Gorilla'),
    ('BFF Handbag Surprise NEW-BFF惊喜手提包', 'BFF惊喜手提包', 'BFF Handbag Surprise NEW'),
    ('Doll W3   4寸三款公仔', '4寸三款公仔', 'Doll W3'),
    ('Bear w/Hoodie（13 寸爱心熊）', '13 寸爱心熊', 'Bear w/Hoodie'),
    ('Guitar 2025 跳舞吉它', '跳舞吉它', 'Guitar 2025'),
    ('小车\nToy Car', '小车', 'Toy Car'),
])
def test_hs_preserves_product_variants_and_size_numbers(raw, zh, en):
    from app.services.shipping_schedule_file import _hs_product_names
    assert _hs_product_names(raw) == {'zh': zh, 'en': en}


def test_hs_replacing_the_product_name_clears_obsolete_english(huakang_a_http):
    http = huakang_a_http
    assert upload(http, hs_workbook(), 'huakang-a', HS_FILENAME).status_code == 200
    assert upload(http, hs_workbook(name='中文名'), 'huakang-a', HS_FILENAME).json()['created'] == 0
    row, = (r for r in schedule_rows(http, 'huakang-a') if r['contract_no'] == '9000001AB')
    assert row['product_name'] == '中文名' and 'product_name_en' not in row


def test_hs_name_variants_follow_corrections_from_a_regular_order_sheet(huakang_a_http):
    http = huakang_a_http
    assert upload(http, hs_workbook(), 'huakang-a', HS_FILENAME).status_code == 200
    for replacement in ('', '更正后品名'):
        raw = workbook_bytes(
            ['合同号', '产品编号', '产品名称', '客户', '客户PO', '计划出货日'],
            [['9000001AB', '99001-0036', replacement, '表内客户', '00007/10', '2026-12-18']],
        )
        assert upload(http, raw, 'huakang-a', '更正.xlsx').json()['updated'] == 1
        row, = (r for r in schedule_rows(http, 'huakang-a') if r['contract_no'] == '9000001AB')
        if replacement:
            assert row['product_name'] == replacement and 'product_name_en' not in row
        else:
            assert (row['product_name'], row['product_name_en']) == ('BFF狗仔(36个装)新包装', 'BFF Single Pack CDU Wave 3')


def test_hs_sheet_selection_is_scoped_to_huakang_a(client):
    http, _ = client
    assert upload(http, hs_workbook(), 'huakang-a', HS_FILENAME).status_code == 403
    assert upload(http, hs_workbook(), 'huaxing', HS_FILENAME).status_code == 200
    row, = schedule_rows(http)
    assert row['contract_no'] == 'OTHER' and 'product_name_en' not in row


@pytest.mark.parametrize(('filename', 'customer'), [
    ('2026年 HS客 接单表.xlsx', 'HeadStart'),
    ('河源华康A Green Toys 生产排期.xlsx', 'Green Toys'),
    ('360统一排期20260102.xlsx', '360'),
    ('２０２７年 ＺＵＲＵ 生产排期.xlsx', 'ZURU'),
    ('2027年 ACME 生产排期.xlsx', 'ACME'),
    ('新单 MOCK客 排期表.xlsx', 'MOCK'),
    ('Green Toys客 排期  Green-Toys.xlsx', 'Green Toys'),
    ('2026年 RBC92120生产排期.xlsx', '表内客户'),
    ('2026年 ZURU 和 360 排期.xlsx', '表内客户'),
    ('2027年 ACME客 MOCK客 排期表.xlsx', '表内客户'),
    ('2027年 ZURU MOCK客 排期表.xlsx', '表内客户'),
    ('XZurux-12360-#360.xlsx', '表内客户'),
    ('ZURU/普通排期.xlsx', '表内客户'),
    ('生产排期-HS CODE.xlsx', '表内客户'),
    ('2026年 HS编码 排期.xlsx', '表内客户'),
    ('生产排期 货号360.xlsx', '表内客户'),
    ('2026年 360度 生产排期.xlsx', '表内客户'),
    ('2026年 ZURU 生产排期 360件.xlsx', 'ZURU'),
])
def test_huakang_a_regular_schedule_uses_only_a_unique_filename_customer(huakang_a_http, filename, customer):
    raw = workbook_bytes(['合同号', '备案号', '客户名称'], [['CT', 'SKU', '表内客户']])
    assert upload(huakang_a_http, raw, 'huakang-a', filename).status_code == 200
    row, = schedule_rows(huakang_a_http, 'huakang-a')
    assert (row['customer'], row['trading_house']) == (customer, '表内客户')


def test_filename_customer_does_not_apply_to_other_factories(client):
    http, _ = client
    raw = workbook_bytes(['合同号', '备案号', '客户名称'], [['CT', 'SKU', '表内客户']])
    assert upload(http, raw, filename='2026年 ZURU 生产排期.xlsx').status_code == 200
    row, = schedule_rows(http)
    assert row['customer'] == '表内客户'


def test_huakang_a_excludes_contractless_rows_from_counts_and_lookups_without_losing_mail(huakang_a_http):
    from app.services.shipping_loading import schedule_lines
    from app.services.shipping_mail_service import (
        _match_schedule_task, _merge_task_items, _new_task, schedule_purchase_orders,
    )

    http, factory = huakang_a_http, 'huakang-a'
    user = http.app.dependency_overrides[get_current_user]()
    session = contextmanager(http.app.dependency_overrides[get_db])
    fields = dict(factory_id=factory, fields={'so_number': 'SO1'}, planned=None)
    missing = {'product_code': 'MISSING', 'contract_no': '/', 'customer_po': 'X'}
    valid = {'product_code': 'OK', 'contract_no': '0007/10', 'customer_po': 'Y'}
    with session() as db:
        mail = _new_task(**fields, source='mail', mail_item_id='existing-mail', items=[])
        mixed = _new_task(**fields, source='schedule', items=[missing, valid])
        db.add_all([mail, mixed, _new_task(**fields, source='schedule', items=[missing])])
        db.commit()
        mail_id = mail.id
        without_contract = {**valid, 'contract_no': '', 'quantity': 7}
        assert _match_schedule_task(db, factory, [without_contract]) is None
        original = mixed.items_json
        _merge_task_items(mixed, [without_contract])
        assert mixed.items_json == original
        assert schedule_purchase_orders(db, user, factory, [('/', 'MISSING'), ('0007/10', 'OK')]) == [None, 'Y']
        assert schedule_lines(db, user, factory, 'MISSING')['lines'] == []
        assert len(schedule_lines(db, user, factory, 'SO1')['lines']) == 1
    result = http.get('/api/shipping/schedule/rows', params={'factory_id': factory}).json()
    assert result['tasks'] == 1 and [r['contract_no'] for r in result['rows']] == ['0007/10']
    assert http.get('/api/shipping/schedule-import/status', params={'factory_id': factory}).json() == {'tasks': 1}
    with session() as db:
        assert db.get(ShippingTask, mail_id).mail_item_id == 'existing-mail'


def test_huakang_a_mail_history_is_not_an_active_schedule_on_reimport(huakang_a_http):
    from app.services.shipping_mail_service import _new_task, schedule_purchase_orders

    http = huakang_a_http
    factory = 'huakang-a'
    user = http.app.dependency_overrides[get_current_user]()
    session = contextmanager(http.app.dependency_overrides[get_db])
    with session() as db:
        history = _new_task(
            factory_id=factory, source='mail_history', mail_item_id='previous-mail', planned=None,
            fields={'so_number': 'SO-1'},
            items=[{'contract_no': 'CT', 'product_code': 'SKU', 'customer_po': 'OLD'}],
        )
        db.add(history)
        db.commit()
        task_id = history.id
        assert schedule_purchase_orders(db, user, factory, [('CT', 'SKU')]) == [None]
    assert schedule_rows(http, factory) == []
    book = workbook_bytes(['合同号', '产品编号', '数量'], [['CT', 'SKU', 10]])
    assert upload(http, book, factory).json()['created'] == 1
    row, = schedule_rows(http, factory)
    assert row['task_id'] != task_id and row['quantity'] == 10
    with session() as db:
        assert db.get(ShippingTask, task_id).mail_item_id == 'previous-mail'


def test_schedule_contract_lookup_keeps_exact_local_splits_and_po(client):
    http, _ = client
    raw = workbook_bytes(['合同号', '产品编号', 'P/O#:', '数量'], [
        ['00AB/1', 'SKU-1', 'P-1', 20], ['00AB/1', 'SKU-2', 'P-2', 40],
        ['00AB/1', 'SKU-2', 'P-3', 50], ['00AB/10', 'OTHER', 'P-4', 10],
    ])
    assert upload(http, raw).status_code == 200
    url = '/api/shipping/schedule/rows'
    query = {'factory_id': 'huaxing', 'contract_no': ' 00ab/1 '}
    hits = http.get(url, params=query).json()['rows']
    assert sorted((r['product_code'], r['customer_po'], r['quantity']) for r in hits) == [
        ('SKU-1', 'P-1', 20), ('SKU-2', 'P-2', 40), ('SKU-2', 'P-3', 50),
    ]
    assert http.get(url, params={**query, 'contract_no': 'AB/1'}).json()['rows'] == []
    assert http.get(url, params={**query, 'contract_no': ' '}).status_code == 422
    assert http.get(url, params={**query, 'factory_id': 'huadeng'}).status_code == 403
    assert http.get(url, params={**query, 'product_code': 'SKU-1'}).json()['rows'] == [
        r for r in hits if r['product_code'] == 'SKU-1'
    ]


def test_schedule_pair_lookup_keeps_distinct_retailers_and_blank_trading_house(huakang_a_http):
    http = huakang_a_http
    stores = ['', '商店甲', '商店乙']
    raw = workbook_bytes(['合同号', '产品编号', '客户名称', '数量'], [['CT', 'SKU', store, 10] for store in stores])
    assert upload(http, raw, 'huakang-a', 'ZURU 排期.xlsx').json()['created'] == 3
    assert [r['customer'] for r in schedule_rows(http, 'huakang-a')] == ['ZURU'] * 3
    lookup = http.get('/api/shipping/schedule/rows', params={
        'factory_id': 'huakang-a', 'contract_no': 'CT', 'product_code': 'SKU',
    })
    assert lookup.status_code == 200
    assert {(r['customer'], r['trading_house']) for r in lookup.json()['rows']} == {(s, s) for s in stores}


def test_filename_customer_keeps_retailer_groups_and_only_updates_matching_splits(huakang_a_http):
    http = huakang_a_http
    header = ['合同号', '产品编号', '客户名称', '数量']
    lines = [['CT', 'SKU', '商店甲', 10], ['CT', 'SKU', '商店甲', 20], ['CT', 'SKU', '商店乙', 10]]
    raw = workbook_bytes(header, lines)
    old = upload(http, raw, 'huakang-a').json()
    assert old['created'] == 2
    for filename in ['ZURU 生产排期.xlsx', '2026年 ZURU 生产排期01-02.xlsx']:
        retry = upload(http, raw, 'huakang-a', filename).json()
        assert retry['created'] == 0 and retry['task_ids'] == old['task_ids']
        assert [r['customer'] for r in schedule_rows(http, 'huakang-a')] == ['ZURU'] * 3

    ambiguous = workbook_bytes(header, [lines[0][:-1]])
    for filename in ['Green Toys 排期.xlsx', '普通排期.xlsx']:
        assert upload(http, ambiguous, 'huakang-a', filename).json()['created'] == 0
        assert [r['customer'] for r in schedule_rows(http, 'huakang-a')] == ['ZURU'] * 3

    for filename, expected in [('Green Toys 排期.xlsx', 'Green Toys'), ('普通排期.xlsx', '商店甲')]:
        partial = upload(http, workbook_bytes(header, [lines[1]]), 'huakang-a', filename).json()
        assert partial['created'] == 0
        rows = schedule_rows(http, 'huakang-a')
        assert sorted((r['trading_house'], r['quantity'], r['customer']) for r in rows) == sorted([
            ('商店甲', 10, 'ZURU'), ('商店甲', 20, expected), ('商店乙', 10, 'ZURU'),
        ])


def test_partial_file_only_updates_splits_covered_by_every_compatible_assignment(huakang_a_http):
    http = huakang_a_http
    header = ['合同号', '备案号', '数量', '箱数']
    original = workbook_bytes(header, [['CT', 'SKU', q, c] for q, c in [(10, 1), (10, 2), (20, 2), (30, 3)]])
    assert upload(http, original, 'huakang-a', 'ZURU 排期.xlsx').json()['created'] == 1
    # The first two rows could refer to any two of the first three splits.
    partial = workbook_bytes(header, [['CT', 'SKU', 10, None], ['CT', 'SKU', None, 2], ['CT', 'SKU', 30, 3]])
    assert upload(http, partial, 'huakang-a', '360统一排期.xlsx').json()['created'] == 0
    assert [r['customer'] for r in schedule_rows(http, 'huakang-a')] == ['ZURU', 'ZURU', 'ZURU', '360']


def test_filename_customer_keeps_legacy_corrections_and_protects_completed_tasks(huakang_a_http):
    http = huakang_a_http
    header = ['合同号', '备案号', '客户', '客要求走货期']
    source = [12, 34, '商店甲', '2026-12-10']
    initial = upload(http, workbook_bytes(header, [source]), 'huakang-a', 'ZURU 排期.xlsx').json()
    book = Workbook()
    book.active.append([*header, '计划出货日'])
    book.active.append([*source, '2026-12-20'])
    book.active['A2'].number_format = book.active['B2'].number_format = '00000'
    data = io.BytesIO()
    book.save(data)
    corrected = upload(http, data.getvalue(), 'huakang-a', 'ZURU 排期.xlsx').json()
    assert corrected['task_ids'] == initial['task_ids']
    row, = schedule_rows(http, 'huakang-a')
    assert (row['customer'], row['contract_no'], row['product_code'], row['planned_ship_date']) == (
        'ZURU', '00012', '00034', '2026-12-20',
    )
    with contextmanager(http.app.dependency_overrides[get_db])() as db:
        db.get(ShippingTask, row['task_id']).status = 'completed'
        db.commit()
    assert upload(http, data.getvalue(), 'huakang-a', '360统一排期.xlsx').json()['created'] == 0
    completed, = schedule_rows(http, 'huakang-a')
    assert completed['customer'] == 'ZURU'


@pytest.mark.parametrize('title', ['92120已完成', '取消订单', '货价表', '包装ma扣数表', '生产 MA 扣数表', '92145已验货'])
def test_huakang_a_never_falls_back_to_an_auxiliary_sheet_with_generic_headers(huakang_a_http, title):
    book = Workbook()
    book.active.title = title
    book.active.append(['合同号', '产品编号', '数量'])
    book.active.append(['CT-1', 'ITEM-1', 50])
    data = io.BytesIO()
    book.save(data)
    assert upload(huakang_a_http, data.getvalue(), factory='huakang-a').status_code == 422
    assert not schedule_rows(huakang_a_http, 'huakang-a')


def test_huakang_a_rejects_only_unlisted_or_hidden_rbc_without_changing_regular_orders(huakang_a_http):
    http = huakang_a_http
    regular = workbook_bytes(['合同号', '产品编号', '数量'], [['CT-1', 'ITEM-1', 50]])
    assert upload(http, regular, factory='huakang-a').json()['created'] == 1
    before = schedule_rows(http, 'huakang-a')
    for title in ('92145排期', '99999', '接单表', '副本'):
        raw = rbc_workbook((title, '92120'), hidden=('92120',))
        result = upload(http, raw, factory='huakang-a')
        assert result.status_code == 422
        assert '92120' in result.json()['detail']
    assert schedule_rows(http, 'huakang-a') == before


@pytest.mark.parametrize('title', ['汇总', '接单表'])
def test_huakang_a_does_not_import_generic_summary_from_archive_only_rbc(huakang_a_http, title):
    book = Workbook()
    book.active.title = title
    book.active.append(['合同号', '产品编号'])
    book.active.append(['CT-1', 'ITEM-1'])
    history = book.create_sheet('92120已完成')
    history.append(['正单合同号', '产品货号', 'PO数量', 'CRD'])
    history.append(['OLD', 'ITEM-1', 10, '2026-12-14'])
    data = io.BytesIO()
    book.save(data)
    assert upload(huakang_a_http, data.getvalue(), factory='huakang-a').status_code == 422
    assert not schedule_rows(huakang_a_http, 'huakang-a')


@pytest.mark.parametrize('use_order_tab', [True, False])
def test_huakang_a_regular_order_template_can_share_a_tab_name_with_rbc(huakang_a_http, use_order_tab):
    book = Workbook()
    book.active.title = '92120'
    orders = book.create_sheet('接单表') if use_order_tab else book.active
    orders.append(['合同号', '产品编号', '数量'])
    orders.append(['CT-1', 'ITEM-1', 50])
    data = io.BytesIO()
    book.save(data)
    assert upload(huakang_a_http, data.getvalue(), factory='huakang-a').json()['created'] == 1
    row, = schedule_rows(huakang_a_http, 'huakang-a')
    assert (row['contract_no'], row['product_code'], row['quantity']) == ('CT-1', 'ITEM-1', 50)


def test_huakang_a_rechecks_unlisted_rbc_headers_beyond_preview_columns(huakang_a_http):
    book = Workbook()
    sheet = book.active
    sheet.title = '92145排期'
    sheet.append(['正单合同号', '产品货号', 'PO数量'])
    sheet.append(['CT-1', 'ITEM-1', 50])
    sheet.cell(1, 97, 'CRD')
    sheet.cell(2, 97, '2026-12-14')
    data = io.BytesIO()
    book.save(data)
    assert upload(huakang_a_http, data.getvalue(), factory='huakang-a').status_code == 422
    assert not schedule_rows(huakang_a_http, 'huakang-a')


@pytest.mark.parametrize('start', [1, 16, 200])
def test_multi_sheet_import_rechecks_wide_rbc_restrictions_before_writing(huakang_a_http, start):
    book = Workbook()
    book.active.title = '普通表'
    special = book.create_sheet('92145排期')
    rules = []
    for sheet in (book.active, special):
        sheet.append(['正单合同号', '产品货号', 'PO数量'])
        sheet.append(['CT-1', sheet.title, 50])
        rules.append(dict(sheet=sheet.title, header_row=1, columns={
            'contract': dict(index=1, label='正单合同号'), 'code': dict(index=2, label='产品货号')}))
    special.cell(1, 97, 'CRD')
    if start > 1:
        special.insert_rows(1, start - 1)
        rules[1]['header_row'] = start
    data = io.BytesIO()
    book.save(data)
    raw = data.getvalue()
    preview = mapped_post(huakang_a_http, 'preview', raw, factory='huakang-a', sheet=special.title, header_row=start)
    assert preview.status_code == 422
    response = mapped_post(huakang_a_http, 'mapped', raw, factory='huakang-a', mapping=json.dumps(rules))
    assert response.status_code == 422
    assert not schedule_rows(huakang_a_http, 'huakang-a')


def test_other_factories_keep_existing_zuru_number_and_schedule_suffix_rules(client):
    http, _ = client
    raw = rbc_workbook(('92145排期', '99999', '92120', '92120已完成'))
    assert upload(http, raw).json()['rows'] == 3
    assert {row['product_code'] for row in schedule_rows(http)} == {'ITEM-92145排期', 'ITEM-99999', 'ITEM-92120'}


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
