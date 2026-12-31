"""Ledger-only schedule imports. Test workbooks contain no customer documents."""
from io import BytesIO
import json

from fastapi import HTTPException
import openpyxl
import pytest
from sqlalchemy import func, select

from test_customer_order_ledger import engine, db, client, user, get_current_user, ingest, preview, Line, Source
from app.services import customer_order_history as history


HEADER = ['Contract No.', 'SO#/Reference', 'P/O#:', '产品编号', '數量', '客要求走货期']
DETAIL = ['000017', 'SO01', 'P001', '001-X', 125, '2026-12-21']
MAXX = [['P.O.NO.', 'S.C.NO.', 'ITEM NO.', '每款总数量', '单价(USD)', 'Shipment'],
        ['PO-2', '/', 'K-1', 20, 1.245, '2026/12/15']]
BASE = '/api/customer-order-ledger/history/'


def excel(*sheets):
    book = openpyxl.Workbook()
    book.remove(book.active)
    for name, records in sheets:
        sheet = book.create_sheet(name)
        for row in records:
            sheet.append(row)
        if name.endswith('隐藏页'):
            sheet.sheet_state = 'hidden'
    result = BytesIO()
    book.save(result)
    return result.getvalue()


def read(db, raw, factory='huaxing', customer='maxx'):
    return history.preview(db, raw, 'upload.xlsx', factory, customer, customer)


def test_native_qf_reserve_is_not_an_order_even_with_positive_balance(db):
    header = ['预备单号（OQF NO）', 'O/C NO', 'PO.NO', '產品編號', '數量']
    raw = excel(('面具ITEM表', [header, ['QF1234-01', '', '', 'W123-01', 120],
                             ['QF1234-01', 'ZE123', 'ZPO456', 'W123-01', 50],
                             ['QF1234-02', '/', '-', 'W123-02', 120],
                             ['QF1235', '', '', 'W124', 0]]))
    a, b, placeholder, c = read(db, raw, customer='seasons')['rows']
    assert placeholder['blocked'] and placeholder['section'] == 'stock'
    assert a['section'] == c['section'] == 'stock' and a['blocked'] and c['blocked']
    assert a['data']['order_type'] == 'QF预备单' and a['quantity'] == '120'
    assert b['reference_no'] == 'ZE123' and b['data']['production_no'] == 'QF1234-01'
    assert not b['blocked'] and b['section'] == 'unknown'


def test_simba_material_note_never_turns_into_an_open_order(db):
    header = ['合同号', '客户PO', '货号', '数量', 'PO走货期', '特别备注']
    notes = ['MO单', '新产品MO单', '样板MO单，用新档案', 'MO单，Drop', '沿用MO单彩盒', '']
    raw = excel(('2026年排货表', [header] + [[str(i+1), None, 'ABC', i, None, n] for i, n in enumerate(notes)]))
    rows = read(db, raw, 'huadeng', 'simba')['rows']
    assert all(r['blocked'] and r['section'] == 'stock' for r in rows[:4])
    assert rows[2]['data']['note'] == notes[2]
    assert not any(r['blocked'] for r in rows[4:])
    from app.services.customer_order_history_export import export_history_heyuan
    result = export_history_heyuan(raw, 's.xlsx', 'huadeng', 'simba', {'simba': 'Simba'})
    reloaded = read(db, result, 'huadeng', 'simba')['rows']
    assert {r['reference_no'] for r in reloaded if not r['blocked']} == {'5', '6'}


def test_d_seasons_colour_legend_only_excludes_empty_legend(db):
    header = ['放产单号', '合同', '客单号', '小货号', '订单数量']
    label = ['黄色=新接放产订单', '红色=未放产订单']
    raw = excel(('面具', [header, label, label + ['A1', 'W123', 300]]))
    row, = read(db, raw, 'huakang-d', 'seasons')['rows']
    assert row['row'] == 3 and row['quantity'] == '300'


def test_simba_material_in_a_second_note_still_protects_the_order(db):
    header = ['合同号', '客户PO', '货号', '数量', 'PO走货期', '特别备注', '特别备注']
    raw = excel(('2026年排货表', [header, ['123', '', 'ABC', 10, '', '', 'MO单：待核销']]))
    row, = read(db, raw, 'huadeng', 'simba')['rows']
    assert row['blocked'] and row['section'] == 'stock'


def test_simba_year_cancel_and_consumed_material_sections(db):
    raw = excel(('ITEM表', [HEADER, DETAIL, ['2026年取消单'], ['C', 'R', 'P', 'A', 2],
                           ['23年2月6日后已扣完的MO单'], ['D', 'M', 'Q', 'B', 0]]))
    regular, cancelled, material = read(db, raw, 'huadeng', 'simba')['rows']
    assert regular['section'] == 'unshipped' and cancelled['section'] == 'cancelled'
    assert material['blocked'] and material['section'] == 'stock'


def test_spent_maxx_balance_and_missing_pack_formula_stay_blocked(db):
    from zipfile import ZipFile
    from app.services.customer_order_unified import ITEM_HEADERS

    def cached(raw, value):
        out = BytesIO()
        with ZipFile(BytesIO(raw)) as source, ZipFile(out, 'w') as target:
            for name in source.namelist():
                xml = source.read(name)
                if name == 'xl/worksheets/sheet1.xml':
                    if value.startswith(b'#'):
                        xml = xml.replace(b'r="M4"', b'r="M4" t="e"')
                    xml = xml.replace(b'</f><v></v>', b'</f><v>' + value + b'</v>')
                target.writestr(name, xml)
        return out.getvalue()

    raw = excel(('排期', [['放产单号', '客PO号', '大货号', '订单数量'], ['A', 'P', 'B', '=23-23']]))
    row, = read(db, cached(raw, b'0'), 'huakang-c', 'maxx')['rows']
    assert row['blocked'] and '全额扣至零' in str(row['issues'])
    for link in ['=K4/L4', '=K4/L5']:
        raw = excel(('ITEM表', [[], [], ITEM_HEADERS, [None, '正式PO', '', 'C', 'S', 'P', 'Buyer', 'A',
                                                      '', '', 24, None, link]]))
        row, = read(db, cached(raw, b'#DIV/0!'), customer='yinhui')['rows']
        assert row['blocked']
        assert ('装箱数为空' in str(row['issues'])) == (link == '=K4/L4')


def _maxx_split():
    return excel(('KFC公仔接单表', [MAXX[0]] + [
        ['PO-HK-123456', '/', '123456-001-' + str(i), 10, 0.45, '2026/12/15'] for i in (1, 2)]))


def _maxx_total(factory='huaxing'):
    payload = preview(factory=factory, reference='PO-HK-123456', qty='20')
    payload.update(customer_code='maxx', customer_name='MAXX')
    payload['rows'][0].update(product_no='123456-001', po_no='PO-HK-123456')
    return payload


def _confirm_split(db, parsed, raw):
    from test_customer_order_history import api, HistorySelection, date
    return api.transaction(db, lambda: history.confirm(
        db, parsed=parsed, content=raw, fingerprint=parsed['fingerprint'],
        selections=[HistorySelection(id=r['id'], status='active', opening_shipped_quantity='0')
                    for r in parsed['rows']], cutoff_date=date(2025, 1, 1), reason='核对分款', actor='业务'))


def test_maxx_same_po_total_and_split_cannot_double_post_in_either_order(db):
    raw = _maxx_split()
    batch = read(db, raw)
    assert not any(r['blocked'] for r in batch['rows'])
    assert _confirm_split(db, batch, raw)['created_count'] == 2
    assert _confirm_split(db, batch, raw)['existing_count'] == 2
    with pytest.raises(HTTPException, match='总货号和分款'):
        ingest(db, _maxx_total())
    assert db.scalar(select(func.count()).select_from(Line)) == 2
    assert ingest(db, _maxx_total('huakang-c')).factory_id == 'huakang-c'


def test_maxx_stale_preview_and_mixed_workbook_do_not_bypass_check(db):
    raw = _maxx_split()
    pending = read(db, raw)
    ingest(db, _maxx_total())
    assert all(r['blocked'] for r in read(db, raw)['rows'])
    with pytest.raises(HTTPException, match='总货号和分款'):
        _confirm_split(db, pending, raw)
    assert db.scalar(select(func.count()).select_from(Line)) == 1
    raw = excel(('KFC公仔接单表', [MAXX[0]] + [
        [po, '/', sku, 10, 1, None] for po, sku in [
            ('PO-HK-123457', '111111-002'), ('PO-HK-123457', '111111-002-1'),
            ('PO-HK-123458', '111111-002-1'), ('PO-HK-123457', '111111-003')]]))
    assert [r['blocked'] for r in read(db, raw)['rows']] == [True, True, False, False]


def test_unified_detail_precedes_native_hidden_and_duplicate_summary(db):
    order = [HEADER + ['单价USD'], DETAIL + [1.2345]]
    raw = excel(('KFC公仔接单表 ', MAXX), ('接单表', order), ('正单评审表', order),
                ('ITEM表-1', [[], [], [], HEADER, DETAIL]), ('ITEM表-隐藏页', order), ('ITEM表-模板', order))
    p = read(db, raw)
    assert p['layout'] == 'heyuan'
    row, = p['rows']
    assert (row['sheet'], row['row'], row['product_no']) == ('ITEM表-1', 5, '001-X')
    assert row['data']['unit_price_usd'] == '1.2345'
    assert '接单表第 2 行' in row['data']['lineage']['unit_price_usd']
    assert not row['blocked']
    assert row['section'] == 'unknown'


@pytest.mark.parametrize('column,value', [(0, 'C2'), (2, 'P2'), (4, 21), (5, '2026-12-22'), (6, 1.25)])
def test_unified_cross_sheet_conflict_never_overwrites_detail(db, column, value):
    summary = DETAIL + [1.23]
    summary[column] = value
    raw = excel(('接单表', [HEADER + ['单价USD'], summary]), ('ITEM表', [HEADER + ['单价USD'], DETAIL + [1.23]]))
    row, = read(db, raw)['rows']
    assert row['blocked']
    assert row['data']['unit_price_usd'] == '1.23'


def test_native_requires_matching_customer_and_headers_even_if_filename_suggests_otherwise(db):
    raw = excel(('KFC公仔接单表', MAXX))
    p = read(db, raw)
    assert p['layout'] == 'native'
    row, = p['rows']
    assert (row['reference_no'], row['quantity'], row['data']['unit_price_usd']) == ('PO-2', '20', '1.245')
    with pytest.raises(HTTPException, match='未找到匹配'):
        read(db, raw, 'huakang-c')
    with pytest.raises(HTTPException, match='未找到匹配'):
        read(db, raw, customer='edu')
    with pytest.raises(HTTPException, match='未找到匹配'):
        read(db, excel(('接单表', [HEADER, DETAIL])))
    with pytest.raises(HTTPException, match='重复'):
        read(db, excel(('ITEM表', [HEADER + ['数量'], DETAIL + [5]])))


def test_casdon_legacy_end_po_and_new_f_column_preserve_contract(db):
    rows = [HEADER + ['客PO'],
            ['0001', '0001', '0001', 'A', 2, '', '00009'],
            ['0002', '0002', '00010', 'B', 3, '', ''],
            ['0003', '0003', '00011', 'C', 4, '', '00012']]
    p = read(db, excel(('ITEM表', rows)), 'huadeng', 'casdon')
    old, new, conflict = p['rows']
    assert old['data']['po_no'] == '00009' and old['data']['contract_no'] == '0001'
    assert new['data']['po_no'] == '00010'
    assert conflict['blocked']


def test_zuru_dual_block_is_split_without_guessing_another_product(db):
    block = ['货号', '名称', 'PO数量(只)', '内箱装箱数量(只)', '外箱装箱数量(只)', '总箱数']
    header = ['接单期', '第三方客户名称', '国家', 'PO号', '小PO号', 'SKU'] + block * 2 + ['客PO期'] + [''] * 7
    header.extend(['(公仔)单价USD', '(公仔)金额USD', '(浴巾)单价USD', '(浴巾)金额USD'])
    row = ['2026/8/22', 'C', '', 'C22', 'P002', '11962', 'D', '公仔', 12, '', 3, 4, 'T', '浴巾', 8, '', 4, 2]
    row += ['2026/9/17'] + [''] * 7 + [0.25, 3, 0.5, 4]
    result = read(db, excel(('明细', [header, row])), customer='zuru')['rows']
    assert [(r['reference_no'], r['product_no'], r['quantity'], r['data']['unit_price_usd']) for r in result] == [
        ('C22', 'D', '12', '0.25'), ('C22', 'T', '8', '0.5')]
    assert result[0]['id'] != result[1]['id']


def test_xfd_style_only_and_leading_zero_format_and_status(db):
    book = openpyxl.load_workbook(BytesIO(excel(('ITEM表', [HEADER, DETAIL, ['已走货订单'],
                  ['C1', 'S1', 'P1', 'X', 25], ['取消单'], ['C2', 'S2', 'P2', 'Y', 75]]))))
    book.active['A2'] = 17
    book.active['A2'].number_format = '000000'
    book.active['XFD1048576'].number_format = '0.00'
    result = BytesIO()
    book.save(result)
    rows = read(db, result.getvalue())['rows']
    assert [r['section'] for r in rows] == ['unshipped', 'shipped', 'cancelled']
    assert rows[0]['data']['contract_no'] == '000017'


def test_legacy_so_conflict_is_blocked_but_separate_contracts_are_distinct(db):
    original = preview('huadeng', qty='125', reference='SO')
    original['customer_code'] = 'jakks'
    original['rows'][0].update(contract_no='C1', po_no='P1', product_no='D')
    before = ingest(db, original)
    rows = [HEADER, ['C1', 'SO-10', 'P1', 'D', 125], ['C2', 'SO2', 'P1', 'D', 25]]
    p = read(db, excel(('ITEM表', rows)), 'huadeng', 'jakks')
    assert p['rows'][0]['blocked'] and not p['rows'][1]['blocked']
    assert db.get(Line, before.id).version == 1
    assert db.scalar(select(func.count()).select_from(Line)) == 1


def test_native_preserves_customer_po_and_blocks_invalid_shipment(db):
    raw = excel(('接单表', [['采购订单NO.', '客PO NO.', 'ITEM NO.', '华兴产品数量', 'Shipment'],
                        ['SC1', '0009', 'D1', 12, '第一水 2026/7/6 第二水 2026/7/13']]))
    row, = read(db, raw, customer='shushupapa')['rows']
    assert row['reference_no'] == 'SC1' and row['data']['po_no'] == '0009'
    assert row['blocked'] and row['requested_ship_date'] == ''
    assert '第二水' in row['data']['history_fields'][-1]['value']


def test_preview_only_is_enforced_even_if_confirm_is_posted_directly(client, db):
    client.test_app.dependency_overrides[get_current_user] = lambda: user(
        ['read', 'write', 'shipment_confirm'], factory='huakang-b')
    form = {'factory_id': 'huakang-b', 'customer_code': 'huakang-b-master'}
    files = {'schedule_file': ('multi.xlsx', excel(('ITEM表', [HEADER, DETAIL])))}
    p = client.post(BASE + 'preview', files=files, data=form).json()
    assert p['preview_only']
    form.update(confirmed='true', cutoff_date='2025-12-31', reason='历史逐条核对', fingerprint=p['fingerprint'],
                selections=json.dumps([dict(id=p['rows'][0]['id'], status='active', opening_shipped_quantity='0')]))
    assert client.post(BASE + 'confirm', data=form, files=files).status_code == 400
    assert db.scalar(select(func.count()).select_from(Source)) == 0


def test_native_read_only_preview_then_confirm_and_retry(client, db):
    files = {'schedule_file': ('maxx.xlsx', excel(('KFC公仔接单表', MAXX)))}
    form = {'factory_id': 'huaxing', 'customer_code': 'maxx'}
    client.test_app.dependency_overrides[get_current_user] = lambda: user(['read'])
    p = client.post(BASE + 'preview', files=files, data=form).json()
    assert p['layout'] == 'native' and p['summary']['total'] == 1
    form.update(confirmed='true', cutoff_date='2025-12-31', reason='历史逐条核对', fingerprint=p['fingerprint'],
                selections=json.dumps([dict(id=p['rows'][0]['id'], status='active', opening_shipped_quantity='3')]))
    assert client.post(BASE + 'confirm', data=form, files=files).status_code == 403
    assert db.scalar(select(func.count()).select_from(Source)) == 0
    client.test_app.dependency_overrides[get_current_user] = lambda: user(['read', 'write', 'shipment_confirm'])
    assert client.post(BASE + 'confirm', data=form, files=files).json()['created_count'] == 1
    assert client.post(BASE + 'confirm', data=form, files=files).json()['existing_count'] == 1
    assert db.scalar(select(func.count()).select_from(Line)) == 1


def test_unified_wins_even_when_legacy_sheet_has_duplicate_key_columns(db):
    original = [MAXX[0] + ['ITEM NO.'], MAXX[1] + ['K2']]
    raw = excel(('接单表', original), ('ITEM表', [HEADER, DETAIL]))
    row, = read(db, raw)['rows']
    assert row['sheet'] == 'ITEM表' and not row['blocked']


def test_markers_in_first_three_columns_and_conflicting_status_labels(db):
    rows = [HEADER + ['订单状态', '走货状态'], ['在排订单'], DETAIL + ['未走货', '已走货'],
            [None, '取消单'], ['C1', 'S1', 'P1', 'X', 12], [None, None, '已走货订单'],
            ['C2', 'S2', 'P2', 'Y', 8], ['已验货（走货另行确认）'], ['C3', 'S3', 'P3', 'Z', 9]]
    first, second, third, fourth = read(db, excel(('ITEM表', rows)))['rows']
    assert first['blocked'] and any('状态不一致' in issue for issue in first['issues'])
    assert [r['section'] for r in (second, third, fourth)] == ['cancelled', 'shipped', 'unknown']


def test_edu_xls_green_reservation_cannot_be_saved(db):
    xlwt = pytest.importorskip('xlwt')
    book = xlwt.Workbook()
    s = book.add_sheet('Iteam表')
    green = xlwt.easyxf('pattern: pattern solid, fore_colour bright_green;')
    for i, label in enumerate(['华兴PO', '客人PO', '产品编号', '数量']):
        s.write(0, i, label)
        s.write(1, i, ['SO-1', '0008', 'X1', 50][i], green)
    raw = BytesIO()
    book.save(raw)
    row, = read(db, raw.getvalue(), customer='edu')['rows']
    assert row['section'] == 'stock' and row['blocked']


@pytest.mark.parametrize('with_trace', [False, True])
def test_huakang_b_cannot_be_submitted_for_another_factory(db, with_trace):
    extra = [] if with_trace else ['子货号', '包装版本（原表）', '验货状态', '走货状态', '取消单余数', '来源工作表', '原表行号']
    sheets = [('ITEM表', [[], [], HEADER + extra, ['在排订单'], DETAIL])]
    if with_trace:
        sheets.append(('原始_华康B已验货', [['附表']]))
    with pytest.raises(HTTPException, match='华康 B'):
        read(db, excel(*sheets), customer='buzzbee')


def test_bad_date_duplicate_prices_and_uncalculated_identifiers_do_not_disappear(db):
    rows = [HEADER + ['单价USD', '单价美金'], DETAIL + [2.15, 2.16],
            ['C1', 'S1', 'P1', 'Y1', 10, '00000'], ['=B9', '=B9', '=B9', '=B9', 10]]
    result = read(db, excel(('ITEM表', rows)))['rows']
    assert len(result) == 3 and all(row['blocked'] for row in result)
    assert '公式缺少' in str(result[-1]['issues'])


def test_same_contract_incomplete_po_cannot_bypass_batch_dedup(db):
    data = [HEADER, DETAIL, ['000017', 'SO02', '', '001-X', 125, '2026-12-21']]
    assert all(row['blocked'] for row in read(db, excel(('ITEM表', data)))['rows'])


def test_native_zuru_distinct_order_lines_survive_reupload(db):
    header = ['PO号', '货号', '接单期', 'PO数量', 'SKU']
    data = [header, ['P1', 'A', '2026-01-03', 3, '1'], ['P1', 'A', '2026-01-03', 4, '2']]
    raw = excel(('生产排期', data))
    rows = read(db, raw, customer='zuru')['rows']
    assert [r['reference_no'] for r in rows] == ['P1-1', 'P1-2']
    assert not any(r['blocked'] for r in rows)
    original = preview(reference='P1-1', qty='3')
    original['customer_code'] = 'zuru'
    original['rows'][0].update(contract_no='P1', product_no='A', po_no='')
    ingest(db, original)
    first, second = read(db, raw, customer='zuru')['rows']
    assert first['existing'] and not second['existing'] and not second['blocked']


def test_permission_revocation_during_confirmation_is_enforced(client, db, monkeypatch):
    from app.api import customer_order_ledger as api
    files = {'schedule_file': ('maxx.xlsx', excel(('KFC公仔接单表', MAXX)))}
    form = {'factory_id': 'huaxing', 'customer_code': 'maxx'}
    p = client.post(BASE + 'preview', files=files, data=form).json()
    form.update(confirmed='true', cutoff_date='2025-12-31', reason='历史逐条核对', fingerprint=p['fingerprint'],
                selections=json.dumps([dict(id=p['rows'][0]['id'], status='active', opening_shipped_quantity='0')]))
    monkeypatch.setattr(api, 'refresh_history_user', lambda request, db: user(['read']))
    assert client.post(BASE + 'confirm', files=files, data=form).status_code == 403
    assert db.scalar(select(func.count()).select_from(Line)) == 0


@pytest.mark.parametrize('header', [
    ['放产日期', '放产单号', 'PO/NO', '大货号', '订单数量', '货期'],
    ['放产日期', '放产单号', '合同号', '货号', '数量', '货期'],
])
def test_production_notice_does_not_become_a_customer_order(db, header):
    raw = excel(('Strottman放产表', [header, ['2026-01-02', 'R1', 'SC1', 'D1', 30, '2026-01-10']]))
    row, = read(db, raw, 'huakang-c', 'strottman')['rows']
    assert row['blocked'] and '放产通知' in str(row['issues'])


def test_huaxing_360_release_lines_are_distinct_only_with_explicit_contract_and_line(db):
    for ref, blocked in [('RL-901-2-1', False), ('RL-999-1-2', True), ('SO02', True)]:
        raw = excel(('ITEM表', [HEADER + ['备注'], ['901', 'RL-901-1-1', 'P1', 'A', 3],
                    ['901', ref, 'P1', 'A', 8], ['901', 'RL-901-9-1', '', 'A', 2, None, '备料单']]))
        first, second, stock = read(db, raw, customer='360')['rows']
        assert first['blocked'] is second['blocked'] is blocked
        assert stock['blocked'] and stock['section'] == 'stock'


def test_all_registered_scopes_can_parse_standard_item(db):
    from app.api.customer_order import CUSTOMER_FACTORY_OPTIONS
    raw = excel(('ITEM表', [HEADER, DETAIL]))
    for code, factories in CUSTOMER_FACTORY_OPTIONS.items():
        for factory in factories:
            parsed = read(db, raw, factory, code)
            assert parsed['layout'] == 'heyuan'
            row, = parsed['rows']
            assert row['product_no'] == '001-X' and row['quantity'] == '125', (factory, code)


def test_customer_headstart_uses_configured_sheet_offsets(db):
    raw = excel(('2026年HS客排期表', [[], [], [], [], [], ['', '', 'PO', '货号', '名称', '', '数量'],
                                     ['', '', 'HH1', 'X1', 'NAME', '', 50]]))
    row, = read(db, raw, 'huakang-a', 'headstart')['rows']
    assert row['layout'] == 'native' and row['reference_no'] == 'HH1' and row['quantity'] == '50'


@pytest.mark.parametrize('label,blocked', [(None, False), ('未走货', True), ('已走货订单', False), ('取消单', True)])
def test_accepted_order_summary_cancellation_divider_is_not_shipping_evidence(db, label, blocked):
    summary = [HEADER, *([[label]] if label else []), DETAIL, ['取消单']]
    raw = excel(('接单表', summary), ('正单评审表', [HEADER, ['已走货订单'], DETAIL]),
                ('ITEM表', [HEADER, ['已走货订单'], DETAIL]))
    row, = read(db, raw)['rows']
    assert row['section'] == 'shipped' and row['blocked'] is blocked


def test_maxx_multi_shipment_keeps_total_but_never_guesses_a_single_date(db):
    dates = '第一水：2026/7/6\n第二水：2026/7/13'
    raw = excel(('KFC公仔接单表 ', [MAXX[0], [*MAXX[1][:-1], dates]]))
    row, = read(db, raw)['rows']
    assert not row['blocked'] and row['quantity'] == '20'
    assert row['requested_ship_date'] == '' and dates in row['data']['note']
    assert '发送前' in str(row['issues'])


@pytest.mark.parametrize('conflict', [True, False])
def test_maxx_empty_item_uses_only_unique_agreed_summaries(db, conflict):
    header = HEADER + ['客名', '客出单日期', '单价HK']
    original = DETAIL + ['MAXX', '2026-9-24正单', 2.945]
    reviewer = original.copy()
    if conflict:
        reviewer[-1] = 4
    raw = excel(('接单表', [header, original]), ('正单评审表', [header, reviewer]), ('ITEM表', [HEADER]))
    rows = read(db, raw)['rows']
    if conflict:
        assert not rows
    else:
        row, = rows
        assert row['section'] == 'unknown' and row['data']['unit_price_hkd'] == '2.945'
        assert row['data']['received_date'] == '2026-09-24'
        assert not row['blocked'] and row['sheet'] == '接单表'


@pytest.mark.parametrize('wrong', [True, False])
def test_generated_links_require_same_order_and_full_product(db, wrong):
    from app.services.customer_order_unified import ITEM_HEADERS, ORDER_HEADERS
    item = ['2026-04-01', '正式PO', None, '53641', '53641', '001', 'LESLIE', '0018', None,
            'Test', 24, 4, '=K4/L4']
    item += [None] * (len(ITEM_HEADERS) - len(item))
    item.append("""=IF(LEN('接单表'!N4)=0,"",'接单表'!N4)""")
    order = ['2026-04-01', '正式PO', '53641', '53641', '001', 'LESLIE', '0018-X' if wrong else '0018',
             None, 'Test', 24, 4, 6, None, 13.44]
    data = excel(('生成说明', [['项目', '内容']]), ('接单表', [[], [], ORDER_HEADERS, order]),
                 ('ITEM待补资料', [[], [], [*ITEM_HEADERS, '单价HK'], item]))
    row, = read(db, data, customer='buzzbee')['rows']
    assert row['data']['carton_count'] == '6'
    assert row['blocked'] is wrong
    assert row['data']['unit_price_hkd'] == ('' if wrong else '13.44')
    assert '不自动扣库存' in str(row['issues'])


@pytest.mark.parametrize('customer,qty,reference', [('Other', 24, 'S'), ('Buyer', 12, 'S'), ('Buyer', 24, 'XX')])
def test_price_reference_must_agree_with_order_facts(db, customer, qty, reference):
    from app.services.customer_order_unified import ITEM_HEADERS, ORDER_HEADERS
    item = [None, '正式PO', None, 'C', 'S', 'P', 'Buyer', 'SKU', None, 'Test', 24, 4, 6]
    item += [None] * (len(ITEM_HEADERS) - len(item))
    item.append("='接单表'!N4")
    order = [None, '正式PO', 'C', reference, 'P', customer, 'SKU', None, 'Test', qty, 4, 6, None, 9.8]
    data = excel(('生成说明', [['项目', '内容']]), ('接单表', [[], [], ORDER_HEADERS, order]),
                 ('ITEM表', [[], [], [*ITEM_HEADERS, '单价HK'], item]))
    row, = read(db, data, customer='buzzbee')['rows']
    assert row['blocked'] and not row['data']['unit_price_hkd']


@pytest.mark.parametrize('old,new', [('W12345', 'W12345-01'), ('W12345-01', 'W12345')])
def test_seasons_version_reupload_protects_signed_and_scheduled_skus(db, old, new):
    from app.services.customer_order_unified import ITEM_HEADERS
    payload = preview(reference='S')
    payload.update(customer_code='seasons', customer_name='SEASONS')
    payload['rows'][0].update(po_no='P', contract_no='C', product_no=old)
    ingest(db, payload)
    reserve = [None, 'QF预备单', 'QF-01', 'C', 'S', 'P', 'Other', 'W12340混装', None, 'Test', 400]
    detail = [None, '正式PO', 'QF-02', 'C', 'S', 'P', 'ROSS', new, None, 'Test', '=K4/4*1']
    data = excel(('ITEM表', [[], [], ITEM_HEADERS, reserve, detail]))
    first, second = read(db, data, customer='seasons')['rows']
    assert first['blocked'] and first['section'] == 'stock'
    assert second['existing'] and second['blocked'] and not second['quantity']


def test_empty_item_cannot_promote_a_material_reference(db):
    header = HEADER + ['客名', '客出单日期', '单价HK']
    data = DETAIL + ['MAXX', '2026-9-24正单', 2.945]
    data[1] = 'MO'
    raw = excel(('接单表', [header, data]), ('正单评审表', [header, data]), ('ITEM表', [HEADER]))
    assert not read(db, raw)['rows']
