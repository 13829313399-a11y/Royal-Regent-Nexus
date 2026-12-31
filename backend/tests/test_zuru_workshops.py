"""Synthetic references shaped like the A weekly books and D Jinshan tabs."""
from datetime import date
from io import BytesIO
from zipfile import ZipFile

import openpyxl
import pytest
from fastapi import HTTPException

from app.services import customer_order_unified as service, customer_order_history as history
from app.services import customer_order_ledger as ledger
from app.services import zuru_workshops as workshops
from app.schemas.customer_order_ledger import HistorySelection
from test_customer_order_ledger import engine, db
from test_customer_order_zuru_unified import po_book, data
from test_zuru_original_summary import arguments


def weekly(title='15784 系列', code='15784'):
    w = openpyxl.Workbook()
    s = w.active
    s.title = title
    s.append(['来单日期', '客户名称', '走货国家', '正单合同号', '客户PO号', 'SKU', '产品货号',
              '产品名称', 'PO数量', '内箱\n装箱数', '外箱装箱数', '总箱数', 'CRD', '验货日期', '客户名称'])
    for n, when in enumerate(['2026-12-01', '2026-12-01', '2027-01-03'], 1):
        s.append(['2026-10-10', 'Example', 'UK', '4500123000', '0001', f'4500123000-{n}0',
                  code+'-S001', '玩具', 100, 2, 4, 25, when])
    return w


def plan():
    w = openpyxl.Workbook()
    s = w.active
    s.title = '正单'
    for c, label in {'A': '接单日期', 'C': '客PO号', 'D': 'MA单号/放产单号', 'E': 'PO/NO', 'F': '客名',
                     'H': '大货号', 'I': '小货号', 'J': '货名', 'K': '订单数量', 'L': '总箱数', 'AM': '截数期',
                     'AN': '单价HK$', 'BG': '装箱数', 'BI': '明细 / 行号'}.items():
        s[c+'2'] = label
    for r, sku, when in [(3, '10017BQ2(12个装）', '2026-12-01'), (4, '10017BQ2', '2026-12-09'),
                         (6, '10045', '2026-12-01')]:
        for c, value in {'A': '2026-11-01', 'E': '4500222000', 'F': 'Buyer', 'H': sku, 'I': '平均装',
                         'K': 100, 'AM': when, 'AN': 12.5, 'BI': f'4500222000-{r}0'}.items():
            s[f'{c}{r}'] = value
    s['J7'], s['K7'] = '合计', '=SUM(K3:K6)'
    return w


def batch(*codes, factory='huakang-d', books=None):
    q = arguments(factory=factory, books=books or [('系列.xlsx', data(weekly())), ('生产计划.xlsx', data(plan()))])
    po = po_book()
    for n, code in enumerate(codes, 15):
        po.active[f'B{n}'], po.active[f'C{n}'] = code, code + ('-2024-S001' if code == '10017BQ2' else '-S001')
        po.active[f'J{n}'] = 2
    po.active['U13'] = 'CRD'
    po.active['U15'] = '2027-01-02'
    q['po_files'] = [('order.xlsx', data(po))]
    return q


def generate(args, **kwargs):
    content, filename, p = service.export_unified_customer_schedule(**args, **kwargs)
    return openpyxl.load_workbook(BytesIO(content)), filename, p


def test_d_has_distinct_copy_layouts_and_never_copies_history_or_invents_hk_prices():
    args = batch('15784', '10017BQ2')
    w, filename, preview = generate(args)
    assert filename.startswith('华康D_') and preview['input_template'] == 'HUAKANG_D_ZURU_PO_V2'
    assert w['新单数据']['G2'].value == '10017BQ2-2024-S001'
    assert w['新单数据']['Q2'].value == 2.5
    s = w['正单_新单']
    assert [s[c+'2'].value for c in ('C', 'E', 'H', 'I', 'K', 'L', 'AN', 'BG', 'BI')] == [
        '000200', '4500999001', '10017BQ2', None, 200, 50, None, 4, '4500999001-20']
    assert s['AM2'].value.date() == date(2026, 12, 1)
    s = w['15784 系列_新单']
    assert [s[c+'2'].value for c in ('B', 'E', 'G', 'J', 'O')] == ['Example Retail', '000100', '15784-S001', 2, None]
    assert s['M2'].value.date() == date(2027, 1, 2)
    assert '第3行后' in w['插入位置']['H2'].value  # not after unrelated SKU on line 6
    assert '4500222000-30' in w['插入位置']['I2'].value
    assert not any(c.data_type == 'f' for sheet in w for r in sheet for c in r)


def test_d_plan_uses_validated_archive_rows_only_as_reference_even_with_old_headers(db):
    src = plan()
    for idx, name in enumerate(('取消单', '2026已完成单 '), 1):
        s = src.create_sheet(name, 0)
        s['E1'], s['G1'], s['J1'] = 'PO/NO', '大货号', '订单数量'
        s['E203'], s['H203'], s['K203'] = '4500999001', '10017BQ2(12个装）', 100
        s['BI203'] = f'4500999001-{idx}0'
    args = batch('10017BQ2', '10017BQ2', books=[('D.xlsx', data(src))])
    w, _, p = generate(args)
    assert '正单_新单' not in w and w['已有订单参考'].max_row == 3
    assert p['rows'][0]['_zuru_cancelled'] and p['rows'][1]['_zuru_completed']
    saved = ledger.import_preview(db, preview=p, files=[], source_kind='formal', actor='test', reason='', controls={})
    assert saved['created_count'] == 0 and saved['unapplied_count'] == 2
    src['取消单']['BI203'] = '4500999002-10'
    src['2026已完成单 ']['K203'] = 0
    w, _, _ = generate(batch('10017BQ2', '10017BQ2', books=[('D.xlsx', data(src))]))
    assert w['正单_新单'].max_row == 3


def test_d_same_day_includes_manual_orders_but_distinguishes_sample_history():
    from app.services.customer_order_zuru_native import references

    source = weekly()
    for contract, when, qty in [
        ('ZMPO260500', '2027-01-02', 15), ('ZMPO260500', '2027-01-02', 30),
        ('ZPO2511002', '', 80), ('Subtotal', '2027-01-02', 0),
    ]:
        source.active.append([None, None, None, contract, None, None, '15784-S001',
                              '手工单', qty, None, None, None, when])
    book = ('D.xlsx', data(source))
    _, _, history_rows = references(*book, factory_id='huakang-d')
    assert [h['contract_no'] for h in history_rows] == ['4500123000'] * 3 + ['ZMPO260500'] * 2
    assert not any(h['contract_no'] == 'ZPO2511002' for h in history_rows)
    w, _, _ = generate(batch('15784', '15784', books=[book]))
    assert '第6行后插入（同日末单后）' in w['插入位置']['H3'].value
    assert 'ZMPO260500' in w['插入位置']['I3'].value


def test_d_crd_sort_is_stable_and_recomputed_after_edit():
    args = batch('15784', '15784')
    w, _, p = generate(args)
    assert w['15784 系列_新单']['F2'].value == '4500999001-20'
    assert '第3行后' in w['插入位置']['H2'].value
    overrides = [dict(row_id=p['rows'][0]['id'], issue_key='x', field='requested_ship_date', value='2026-11-18')]
    w, _, _ = generate(args, manual_overrides=overrides)
    assert w['15784 系列_新单']['F2'].value == '4500999001-10'
    assert '第2行前' in w['插入位置']['H2'].value
    args['po_files'] = [('po.xlsx', data(po_book()))]
    with pytest.raises(service.CustomerOrderUnifiedError, match='不属于当前厂区'):
        generate(args)


def test_mixed_contract_goes_only_to_selected_workshop_and_not_invoiced_pages():
    books = [('A.xlsx', data(weekly('7115 、71159排期', '7115')))]
    a = batch('71159', '15784', factory='huakang-a', books=books)
    w, _, p = generate(a)
    assert [r['product_no'] for r in p['rows']] == ['71159-S001']
    assert w['7115 、71159排期_新单']['G2'].value == '71159-S001'
    assert '插入位置' not in w
    assert any('华康D' in note for note in p['warnings'])
    d = batch('71159', '15784')
    d['po_files'] = a['po_files']
    w, _, p = generate(d)
    assert [r['product_no'] for r in p['rows']] == ['15784-S001']
    assert len(workshops.A) == 35 and len(workshops.D) == 38 and not workshops.A & workshops.D
    assert workshops.family('MBQ10-100496-S001') == 'MBQ10'
    assert not workshops.other_workshop('huaxing', '15784-S001')
    p['factory_id'] = 'huakang-a'
    with pytest.raises(HTTPException, match='不属于当前厂区'):
        ledger.import_preview(None, preview=p, files=[], source_kind='formal', actor='test', reason='', controls={})


def test_a_empty_sheet_and_same_headers_do_not_redirect_to_an_archive():
    src = weekly('92145排期', '92145')
    src.copy_worksheet(src.active).title = '92145已验货'
    src.active.delete_rows(2, 3)
    src.copy_worksheet(src.active).title = '92120'
    w, _, _ = generate(batch('92145', '92120', factory='huakang-a', books=[('a.xlsx', data(src))]))
    assert w['92145排期_新单']['G2'].value == '92145-S001'
    assert w['92120_新单']['G2'].value == '92120-S001'
    assert '92145已验货_新单' not in w


@pytest.mark.parametrize('factory', ['huakang-a', 'huadeng'])
def test_shifted_cancellation_reference_never_reopens_order(db, factory):
    a = weekly('77903', '77903')
    s = a.create_sheet('取消单')
    s.append(['物料明细', '正单合同号', '客户PO号', 'SKU', '产品货号', 'PO数量', 'CRD'])
    s.append(['4500999001', '000100', '4500999001-10', '77903-S001', 100, '2027-01-02'])
    no_offset = a.create_sheet('取消订单')
    no_offset.append(['正单合同号', '客户PO号', 'SKU', '产品货号', 'PO数量', 'CRD'])
    no_offset.append(['合计'])
    w, _, p = generate(batch('77903', '77903', factory=factory, books=[('a.xlsx', data(a))]))
    assert w['已有订单参考']['F2'].value == '4500999001-10'
    assert w['77903_新单']['F2'].value == '4500999001-20'
    saved = ledger.import_preview(db, preview=p, files=[], source_kind='formal', actor='test', reason='', controls={})
    assert saved['created_count'] == saved['unapplied_count'] == 1
    assert saved['items'][0]['reference_no'] == '4500999001-20'


@pytest.mark.parametrize('factory', ['huakang-a', 'huaxing'])
def test_wps_whole_row_sort_metadata_is_not_an_order_error(factory):
    raw = data(weekly('9554排期', '9554'))
    out = BytesIO()
    with ZipFile(BytesIO(raw)) as src, ZipFile(out, 'w') as dst:
        for path in src.namelist():
            content = src.read(path)
            if path == 'xl/worksheets/sheet1.xml':
                content = content.replace(b'</worksheet>', b'<autoFilter ref="A1:M4"><sortState ref="1:4">'
                                          b'<sortCondition ref="M1"/></sortState></autoFilter></worksheet>')
            dst.writestr(path, content)
    rows, _ = history.parse_workbook(out.getvalue(), factory=factory, customer='zuru')
    assert len(rows) == 3 and rows[-1]['reference_no'] == '4500123000-30'


@pytest.mark.parametrize('plan_first', [True, False])
@pytest.mark.parametrize('other_version', [True, False])
def test_d_formal_and_short_plan_do_not_duplicate_same_contract_line(db, plan_first, other_version):
    raw = plan()
    if other_version:
        raw.active['H3'] = '10017BQ2-2024-S002'
    raw.active['E3'] = '4500999001'
    raw.active['BI3'] = '4500999001-20'
    content = data(raw)
    args = batch('9554', '10017BQ2', books=[('plan.xlsx', content)])
    w, _, p = generate(args)
    assert w['新单数据'].max_row == (2 if other_version else 1)
    assert ('已有订单参考' in w) != other_version
    def read():
        return history.preview(db, content, 'plan.xlsx', 'huakang-d', 'zuru', 'ZURU')
    if plan_first:
        parsed = read()
        history.confirm(db, parsed=parsed, content=content, fingerprint=parsed['fingerprint'],
                        selections=[HistorySelection(id=parsed['rows'][0]['id'], status='active', opening_shipped_quantity='0')],
                        cutoff_date=date(2025, 1, 1), reason='核对历史记录', actor='test')
    result = ledger.import_preview(db, preview=p, files=[], source_kind='formal', actor='test', reason='', controls={})
    db.flush()
    assert result['created_count'] == int(not plan_first or other_version)
    assert [r['existing'] for r in read()['rows']] == [plan_first or not other_version, False, False]


def test_d_annotated_contract_requires_independent_line_and_unknown_crd_stays_manual():
    w = weekly()
    w.active['D2'] = '4500999001（原PO：4500123000）'
    w.active['F2'] = '4500999001-10'
    args = batch('15784', '15784', books=[('f.xlsx', data(w))])
    po = openpyxl.load_workbook(BytesIO(args['po_files'][0][1]))
    po.active['X5'] = po.active['U16'] = None
    args['po_files'] = [('po.xlsx', data(po))]
    out, _, _ = generate(args)
    assert out['已有订单参考']['F2'].value == '4500999001-10'
    assert out['新单数据']['F2'].value == '4500999001-20'
    assert out['插入位置']['G2'].value is None
    assert '缺失' in out['插入位置']['H2'].value
    assert workshops.contract_line('4500999001（旧）', '4500999002-10') == '4500999001（旧）'


def test_d_identical_layout_versions_cannot_share_an_anchor():
    books = [('1.xlsx', data(plan())), ('2.xlsx', data(plan()))]
    w, _, _ = generate(batch('10017BQ2', '10045', books=books))
    assert '正单_新单' not in w
    assert '未匹配唯一工作表' in w['插入位置']['H2'].value
    assert w['新单数据'].max_row == 3


def test_plan_keeps_dash_variant_and_uses_it_for_matching_and_placement():
    ref = plan()
    ref.active['H3'] = '10049-B（无闪粉）'
    ref.active['E3'], ref.active['BI3'] = '4500999001', '4500999001-10'
    args = batch('10049', '10049', books=[('生产.xlsx', data(ref))])
    po = openpyxl.load_workbook(BytesIO(args['po_files'][0][1]))
    po.active['C15'] = po.active['C16'] = '10049-B-S001'
    args['po_files'] = [('po.xlsx', data(po))]
    out, _, _ = generate(args)
    assert out['正单_新单']['H2'].value == '10049-B'
    assert out['已有订单参考']['F2'].value == '4500999001-10'
    assert '第3行后' in out['插入位置']['H2'].value


@pytest.mark.parametrize('factory,title', [('huakang-a', '15786系列'), ('huakang-d', '92121')])
def test_other_workshop_sheet_cannot_admit_unassigned_codes(db, factory, title):
    raw = data(weekly(title, '157147'))
    parsed = history.preview(db, raw, 'book.xlsx', factory, 'zuru', 'ZURU')
    assert parsed['summary']['total'] == parsed['summary']['blocked'] == 3
    assert all(any('对应车间' in i for i in r['issues']) for r in parsed['rows'])


def test_huaxing_migrated_weekly_reference_is_not_new_demand_on_po_replay(db):
    raw = weekly('Iteam表 ', '9560')
    raw.active['D2'] = '4500999001'
    raw.active['F2'] = '4500999001-10'
    raw.active['E2'] = '000100'
    contents = data(raw)
    parsed = history.preview(db, contents, 'weekly.xlsx', 'huaxing', 'zuru', 'ZURU')
    choice = HistorySelection(id=parsed['rows'][0]['id'], status='active', opening_shipped_quantity='20')
    history.confirm(db, parsed=parsed, content=contents, selections=[choice], fingerprint=parsed['fingerprint'],
                    cutoff_date=date(2026, 11, 15), reason='核对历史走货', actor='test')
    db.commit()
    preview = service.create_unified_customer_preview(**arguments('huaxing', [('weekly.xlsx', contents)]))
    for expected in (1, 0):
        result = ledger.import_preview(db, preview=preview, files=[], source_kind='formal',
                                       actor='test', reason='', controls={})
        db.commit()
        assert result['created_count'] == expected and result['existing_count'] == 2 - expected
        original = next(x for x in result['items'] if x['reference_no'] == '4500999001-10')
        assert int(original['shipped_quantity']) == 20
        assert original['data']['history_migration']['row'] == 2


def test_huaxing_sku_precedes_row_counter_in_weekly_sheet():
    w = weekly('Iteam表 ', '9560')
    w.active.insert_cols(1, 3)
    for n, name in enumerate(('序号', '系统', 'MA单号'), 1):
        w.active.cell(1, n, name)
    w.active['A2'] = '7'
    rows, _ = history.parse_workbook(data(w), factory='huaxing', customer='zuru')
    assert rows[0]['reference_no'] == '4500123000-10'


@pytest.mark.parametrize('first,second', [('9560-S001', 'other'), ('other', '9560-S001')])
@pytest.mark.parametrize('factory', ['huaxing', 'huadeng'])
def test_changing_weekly_reference_cannot_duplicate_same_po(db, factory, first, second):
    from test_zuru_original_summary import original_book
    po = arguments(factory)['po_files']
    snapshots = []
    for code in (first, second, first):
        args = arguments(factory, [('week.xlsx', data(original_book(item=code)))])
        args['po_files'] = po
        preview = service.create_unified_customer_preview(**args)
        assert bool(preview['rows'][0]['product_name_zh']) == (code == '9560-S001')
        result = ledger.import_preview(db, preview=preview, files=[(*po[0], 'formal')], source_kind='formal',
                                       actor='test', reason='', controls={})
        db.commit()
        assert result['created_count'] == (0 if snapshots else 2)
        snapshots.append({x['id']: x['data']['product_name_zh'] for x in result['items']})
    assert snapshots[0] == snapshots[1] == snapshots[2]


def test_huadeng_completed_reference_is_not_an_active_order(db):
    source = weekly('77903', '77903')
    finished = source.create_sheet('已完成')
    finished.append(['正单合同号', '客户PO号', 'SKU', '产品货号', 'PO数量', 'CRD'])
    finished.append(['4500999001', '000100', '4500999001-10', '77903-S001', 100, '2027-01-02'])
    _, _, preview = generate(batch('77903', '77903', factory='huadeng', books=[('week.xlsx', data(source))]))
    saved = ledger.import_preview(db, preview=preview, files=[], source_kind='formal', actor='test', reason='', controls={})
    assert saved['created_count'] == saved['unapplied_count'] == 1
    assert saved['items'][0]['reference_no'] == '4500999001-20'


@pytest.mark.parametrize('difference', ['name', 'manual', 'file', 'price'])
def test_huadeng_weekly_names_only_reuse_the_same_unedited_original(db, difference):
    from test_zuru_original_summary import original_book

    po, = arguments('huadeng')['po_files']
    for i, label in enumerate(('玩具（PDQ装）', '玩具4PCS/箱')):
        book = original_book()
        book.active['G3'] = label
        args = arguments('huadeng', [('week.xlsx', data(book))])
        args['po_files'] = [po]
        preview = service.create_unified_customer_preview(**args)
        row = preview['rows'][0]
        preview['rows'] = [row]
        assert row['product_name_zh'] == label
        controls = {}
        if i and difference == 'manual':
            controls['manual_overrides'] = [{'row_id': row['id'], 'field': 'product_name_zh'}]
        if i and difference == 'price':
            row['unit_price_usd'] = '100'
        content = b'another file' if i and difference == 'file' else po[1]
        result = ledger.import_preview(db, preview=preview, files=[(po[0], content, 'formal')],
                                       source_kind='formal', actor='test', reason='', controls=controls)
        db.commit()
        if i and difference == 'name':
            assert result['created_count'] == 0 and result['items'][0]['data']['product_name_zh'] == '玩具（PDQ装）'
            assert any('中文品名不同' in w for w in result['warnings'])
        else:
            assert result['created_count'] == 1
