"""Huaxing SEASONS reservations. All fixtures are synthetic."""
from copy import deepcopy

import pytest

from test_spin_seasons_feedback import book, layout, roundtrip, row


def line(sku, quantity=100, *, reserve=False, explicit=True, po='ZPO900001'):
    result = row(reserve, quantity, po)
    result.update(product_no=sku, customer_name='ROSS' if reserve else 'ROSS PROCUREMENT INC.',
                  source_po_file_name='test.pdf', _seasons_source_sha256='a' * 64)
    if not reserve and not explicit:
        result.update(production_no='', _seasons_qf='', _seasons_explicit_qf=False)
    return result


def reserved(*skus):
    w = book()
    layout.export_rows(w, [line(s, reserve=True) for s in skus])
    for i, entry in enumerate(layout.entries(w['ITEM表']), 1):
        w['ITEM表'].cell(entry['cell'].row, 3).value = f'QF90000001-{i:02}'
    return roundtrip(w)


def assortment():
    w = reserved('W90001混装', 'W90002-02', 'W90003')
    parent, a, b = layout.entries(w['ITEM表'])
    for e in (a, b):
        e['quantity'].value = f"=K{parent['cell'].row}/2*1"
    return w, [line('W90001'), line('W90002', 50, explicit=False), line('W90003', 50, explicit=False)]


def items(w):
    return layout.entries(w['ITEM表'])


def assert_pairs(w, size):
    for name in layout.SHEETS:
        sheet = w[name]
        rows = layout.entries(sheet)
        assert len(rows) == 2 * size
        for pre, order in zip(rows[::2], rows[1::2]):
            assert pre['qf'] and not order['qf']
            assert pre['cell'].row + 1 == order['cell'].row < layout.markers(sheet)['预备单']
            assert pre['product'].startswith(order['product'])


@pytest.mark.parametrize('suffix', ['-1', '-01', '-02', '-03'])
def test_variant_preserves_production_id_and_split_balance(suffix):
    w = reserved('W90001' + suffix)
    first = line('W90001', 30)
    second = line('W90001', 70, po='ZPO900002')
    layout.export_rows(w, [first, first.copy(), second])
    w = roundtrip(w)
    assert w['ITEM表']['C4'].value == 'QF90000001-01'
    assert w['ITEM表']['K4'].value == '=((100)-K6)-K5'
    assert [e['product'] for e in items(w)] == ['W90001' + suffix] * 3
    assert first['product_no'] == second['product_no'] == 'W90001'
    assert [w['ITEM表'][f'C{i}'].value for i in (4, 5, 6)] == ['QF90000001-01'] * 3
    layout.export_rows(w, [line('W90001', reserve=True), first, second])
    assert len(items(w)) == 3
    assert 'ITEM待补资料' not in w.sheetnames
    assert w['ITEM表']['K4'].value == '=((100)-K6)-K5'


@pytest.mark.parametrize('case', ['ambiguous', 'customer', 'missing', 'other-qf', 'wrong-version',
                                  'formula', 'short', 'cancelled', 'other-sheet', 'mixed-id'])
def test_no_guessing_or_negative_stock(case):
    w = reserved('W90001-01', 'W90001-02') if case == 'ambiguous' else reserved('W90001-01')
    order = line('W90001')
    if case == 'customer':
        order['customer_name'] = 'ROSS UK'
    elif case == 'missing':
        order['_seasons_explicit_qf'] = False
    elif case == 'other-qf':
        order['_seasons_qf'] = 'QF90000002'
    elif case == 'wrong-version':
        order['product_no'] = 'W90001-02'
    elif case == 'formula':
        items(w)[0]['quantity'].value = '=INDIRECT("K25")'
    elif case == 'short':
        order['quantity'] = 101
    elif case == 'cancelled':
        sheet = w['接单表']
        i = layout.entries(sheet)[0]['cell'].row
        sheet.move_range(f'A{i}:AA{i}', rows=layout.boundary(sheet) + 1 - i)
    elif case == 'other-sheet':
        layout.entries(w['接单表'])[0]['cell'].value = 'W90001-03'
    elif case == 'mixed-id':
        w['ITEM表'].cell(items(w)[0]['cell'].row, 3).value = 'QF91111111-02'
    before = [e['quantity'].value for e in items(w)]
    layout.export_rows(w, [order])
    assert [e['quantity'].value for e in items(w) if e['qf']] == before
    assert any('不扣' in i['message'] for i in order['issues'])


@pytest.mark.parametrize('reverse', [True, False])
def test_assortment_keeps_child_formulas_and_replay_is_idempotent(reverse):
    w, orders = assortment()
    if reverse:
        orders.reverse()
    warnings = ['QF90000001 / W90001 未提供对应QF预备数量，剩余数量未知，请另行核对预备单扣减', '其他提醒']
    layout.annotate(w, orders, warnings)
    assert warnings == ['其他提醒']
    assert all(not o['issues'] for o in orders)
    layout.export_rows(w, orders)
    w = roundtrip(w)
    for name in layout.SHEETS:
        sheet = w[name]
        entries = layout.entries(sheet)
        assert [bool(e['qf']) for e in entries] == [True] * 3 + [False] * 3
        assert [e['product'] for e in entries] == ['W90001混装', 'W90002-02', 'W90003'] * 2
        assert [e['cell'].row for e in entries] == list(range(4, 10))
        assert layout.boundary(sheet) == 18 + layout.SHEETS.index(name)
    parent = 4
    assert w['ITEM表']['K4'].value == '=(100)-K7'
    assert [w['ITEM表'][f'K{n}'].value for n in (8, 9)] == ['=K7/2*1'] * 2
    assert [w['ITEM表'][f'M{n}'].value for n in (8, 9)] == [None, None]
    assert [layout.component_quantity(w['ITEM表'], n) for n in (8, 9)] == [50, 50]
    assert [e['quantity'].value for e in items(w) if e['qf'] and e['cell'].row != parent] == [f'=K{parent}/2*1'] * 2
    before = [e['quantity'].value for e in items(w)]
    layout.export_rows(w, deepcopy(orders))
    assert [e['quantity'].value for e in items(w)] == before
    assert 'ITEM待补资料' not in w.sheetnames


@pytest.mark.parametrize('case', ['quantity', 'other-po', 'other-qf', 'other-source', 'missing',
                                  'duplicate', 'conflicting-qf', 'sole-child'])
def test_incomplete_or_conflicting_assortment_is_not_consumed(case):
    w, orders = assortment()
    if case == 'quantity':
        orders[1]['quantity'] = 49
    elif case == 'other-po':
        orders[1]['po_no'] = 'ZPO999999'
    elif case == 'other-qf':
        orders[1]['_seasons_qf'] = 'QF90000099'
    elif case == 'other-source':
        orders[1]['_seasons_source_sha256'] = 'b' * 64
    elif case == 'missing':
        orders.pop()
    elif case == 'duplicate':
        orders.append({**orders[1], 'quantity': 45})
    elif case == 'conflicting-qf':
        orders[1]['_seasons_conflicting_qf'] = True
    else:
        orders = [line('W90003', 50)]
    layout.export_rows(w, orders)
    reserves = [e for e in items(w) if e['qf']]
    assert len(reserves) == 3 and reserves[0]['quantity'].value == 100
    assert all(e['cell'].row > layout.markers(w['ITEM表'])['预备单'] for e in reserves)
    assert all(e['quantity'].value == f"=K{reserves[0]['cell'].row}/2*1" for e in reserves[1:])


def test_realign_only_direct_template_references_by_full_identity():
    w = reserved('W90001-02', 'W90002')
    for name in layout.SHEETS[1:]:
        first, second = layout.entries(w[name])
        w[name].cell(first['cell'].row, 1).value = '=IF(LEN(ITEM表!A5)=0,"",ITEM表!A5)'
        w[name].cell(second['cell'].row, 2).value = "='ITEM表'!$B$5"
        w[name].cell(second['cell'].row, 1).value = '手工日期'
        w[name].cell(first['cell'].row, 2).value = '=IF(1,2,3)'
    layout.export_rows(w, [line('W90001')])
    w = roundtrip(w)
    for name in layout.SHEETS[1:]:
        first, _, second = layout.entries(w[name])
        assert w[name].cell(first['cell'].row, 1).value == '=IF(LEN(ITEM表!A4)=0,"",ITEM表!A4)'
        assert w[name].cell(second['cell'].row, 2).value == f"='ITEM表'!$B${items(w)[-1]['cell'].row}"
        assert w[name].cell(second['cell'].row, 1).value == '手工日期'
        assert w[name].cell(first['cell'].row, 2).value == '=IF(1,2,3)'


@pytest.mark.parametrize('case', ['original', 'wrong-hash', 'missing-notice', 'manual-balance', 'changed-order',
                                  '接单表', '正单评审表', 'manual-equal', 'custom-formula'])
def test_old_unlinked_requires_same_input_and_proven_missed_deduction(case):
    w = book()
    order = line('W90001')
    layout.export_rows(w, [order])
    layout.export_rows(w, [line('W90001-01', reserve=True)])
    info = w.create_sheet('生成说明')
    info['B2'] = '已按客户格式生成，问题另列供核对'
    info.append(['原文件', 'test.pdf', 'SHA256', ('b' if case == 'wrong-hash' else 'a') * 64])
    if case != 'missing-notice':
        w.create_sheet('待核对资料').append(['test.pdf', 'W90001', 'row', order['issues'][0]['message']])
    if case == 'manual-balance':
        items(w)[1]['quantity'].value = 80
    if case == 'changed-order':
        order['quantity'] = 90
    if case in layout.SHEETS[1:]:
        w[case]['J4'] = 73
    if case == 'manual-equal':
        w['接单表']['J4'] = 100
    if case == 'custom-formula':
        w['正单评审表']['J4'] = '=100-27'
    w['ITEM表']['AD4'] = '原有记录'
    for _ in range(2):
        current = {**deepcopy(order), 'issues': []}
        layout.annotate(w, [current])
        layout.export_rows(w, [current])
        w = roundtrip(w)
        assert len(items(w)) == 2
        if case in layout.SHEETS[1:] or case == 'custom-formula':
            assert any('J4 的正式单数量' in issue['message'] for issue in current['issues'])
            if case == 'custom-formula':
                assert w['正单评审表']['J4'].value == '=100-27'
            else:
                assert w[case]['J4'].value == 73
        if case in ('original', 'manual-equal'):
            assert_pairs(w, 1)
            assert w['ITEM表']['K4'].value == '=(100)-K5'
            assert w['ITEM表']['AD5'].value == '原有记录'
        else:
            assert items(w)[1]['quantity'].value == (80 if case == 'manual-balance' else 100)
            assert w['ITEM表']['AD4'].value == '原有记录'


def test_previews_use_same_batch_reservations_without_mutating_the_original():
    w = reserved('W90001-01')
    new = line('W90001-02', reserve=True)
    formal = line('W90001')
    layout.annotate(w, [formal, new])
    assert any('货号版本' in i['message'] for i in formal['issues'])
    assert len(items(w)) == 1
    layout.export_rows(w, [formal, new])
    assert [e['quantity'].value for e in items(w) if e['qf']] == [100, 100]


def test_summary_only_cancelled_po_cannot_be_added_again():
    w = reserved('W90001-01')
    formal = line('W90001')
    s = w['接单表']
    n = layout.boundary(s) + 1
    s.cell(n, 5).value, s.cell(n, 7).value = formal['po_no'], formal['product_no']
    layout.annotate(w, [formal])
    assert any('汇总表或历史区' in i['message'] for i in formal['issues'])
    layout.export_rows(w, [formal])
    assert len(items(w)) == 1 and items(w)[0]['quantity'].value == 100
    assert w['ITEM待补资料']['K4'].value == 100


@pytest.mark.parametrize('manual', [True, False])
def test_manual_summary_and_adjusted_price_survive(manual):
    w = reserved('W90001-01')
    s = w['正单评审表']
    n = layout.entries(s)[0]['cell'].row
    if manual:
        s[f'J{n}'] = 73
    s[f'L{n}'] = 8
    s[f'N{n}'] = "='接单表'!N10*1.1"
    layout.export_rows(w, [line('W90001', 20)])
    entry = next(e for e in layout.entries(s) if e['qf'])
    i = entry['cell'].row
    assert s[f'L{i}'].value == 8 and s[f'N{i}'].value.endswith('*1.1')
    if manual:
        assert s[f'J{i}'].value == 73
        assert next(e for e in items(w) if e['qf'])['quantity'].value == 100
    else:
        assert items(w)[0]['quantity'].value == '=(100)-K5'


def test_variant_qf_difference_is_pending_once():
    w = reserved('W90001-01')
    for _ in range(2):
        layout.export_rows(w, [line('W90001', 110, reserve=True)])
        w = roundtrip(w)
        assert w['ITEM待补资料'].max_row == 4 and len(items(w)) == 1


def test_lowercase_prior_debit_and_mixed_ratio_follow_moved_rows():
    w = reserved('W90001-01')
    layout.export_rows(w, [line('W90001', 30)])
    w['ITEM表']['K4'] = '=(100)-k5'
    layout.export_rows(w, [line('W90001', 60, po='ZPO900002')])
    assert w['ITEM表']['K4'].value == '=((100)-K6)-K5'
    w, orders = assortment()
    cell = items(w)[1]['quantity']
    cell.value = cell.value.lower()
    layout.export_rows(w, orders)
    assert w['ITEM表']['K6'].value == '=K4/2*1'


@pytest.mark.parametrize('column,value', [(3, 'QF91111111'), (5, 'QF91111111'), (2, '正式PO')])
def test_world_market_variant_does_not_bypass_conflicting_order_identity(column, value):
    from test_customer_order_seasons_reservation_link import _world_market_order, _world_market_reservation
    w = book()
    layout.export_rows(w, [_world_market_reservation()])
    w['ITEM表'].cell(items(w)[0]['cell'].row, column).value = value
    layout.export_rows(w, [_world_market_order(914, 'MPO900001')])
    assert next(e for e in items(w) if e['qf'])['quantity'].value == 2610


def test_receipts_are_bound_to_generation_block_not_independent_tab_numbers():
    w = book()
    for i, digest in enumerate('ab'):
        manifest = w.create_sheet('生成说明' if not i else '生成说明2')
        manifest['B2'] = '已按客户格式生成，问题另列供核对'
        manifest.append(['原文件', 'test.pdf', 'SHA256', digest * 64])
    w.create_sheet('待核对资料').append(['test.pdf', 'W90001', 'row', 'QF 关系或余量未能唯一确认，本次只新增正式单，不扣其他预备单。'])
    assert layout._missed_sources(w) == {('test.pdf', 'b' * 64, 'W90001')}
    w['生成说明2']['B2'] = '保留原排期，识别结果另列待核对页'
    assert not layout._missed_sources(w)


@pytest.mark.parametrize('reverse', [True, False])
def test_repeated_product_with_conflicting_qfs_cannot_choose_by_page_order(reverse):
    from app.services.huaxing_order_legacy import shixin_schedule as parser
    blocks = [f'W90001 OC: ZE900001 SHIPDATE: 2030/12/18 100 2.00 0 200.00\nPUMPKIN\nQF9000000{i}' for i in [1, 2]]
    source = '\n'.join(reversed(blocks) if reverse else blocks)
    records = parser._parse_document_lines(source, {'po_no': 'ZPO900001'}, False, 'source.pdf')
    assert len(records) == 2
    resolved = parser.reconcile_documents([dict(records=records)], [], preserve_differences=True)
    assert len(resolved['records']) == 2 and all(r['_advisory_source_difference'] for r in resolved['records'])


def test_wrong_review_price_link_is_repaired_by_order_not_by_sheet_offset():
    w = reserved('W90001-01', 'W90002')
    review = layout.entries(w['正单评审表'])[1]['cell']
    w['正单评审表'][f'N{review.row}'] = """=IF(LEN('接单表'!N4)=0,"",'接单表'!N4)"""
    layout.export_rows(w, [line('W90001')])
    target = layout.entries(w['接单表'])[-1]['cell'].row
    assert f"'接单表'!N{target}" in w['正单评审表'][f'N{review.row}'].value


def test_conflicting_reservation_contract_in_summary_blocks_deduction():
    w = reserved('W90001-01')
    for s in layout.SHEETS:
        w[s].cell(layout.entries(w[s])[0]['cell'].row, 4 if s == 'ITEM表' else 3).value = (
            'ZE900001' if s != '正单评审表' else 'ZE900099')
    layout.export_rows(w, [line('W90001')])
    assert next(e for e in items(w) if e['qf'])['quantity'].value == 100


def test_legacy_single_cell_type_lookup_recalculates_without_xlfn_single():
    from openpyxl.worksheet.formula import ArrayFormula
    w = reserved('W90001-02')
    for name in layout.SHEETS[1:]:
        cell = layout.entries(w[name])[0]['cell']
        n = cell.row
        index = 'INDEX(ITEM表!$B$4:$B$1150,1)'
        expr = (f'=IF(OR(LEN($D{n})=0,LEN($G{n})=0,COUNTIFS(ITEM表!$E$4:$E$1150,$D{n},'
                f'ITEM表!$H$4:$H$1150,$G{n})<>1),"",IFERROR(_xlfn.SINGLE(IF(LEN(_xlfn.SINGLE('
                f'{index}))=0,"",{index})),""))')
        w[name][f'B{n}'] = ArrayFormula(f'B{n}', expr)
        w[name][f'A{n}'] = ArrayFormula(f'A{n}', '=IFERROR(_xlfn.SINGLE(1),"")')
    layout.export_rows(w, [line('W90001')])
    w = roundtrip(w)
    for name in layout.SHEETS[1:]:
        assert w[name]['B4'].value == """=IF(LEN('ITEM表'!B4)=0,"",'ITEM表'!B4)"""
        assert w[name]['A4'].value.text == '=IFERROR(_xlfn.SINGLE(1),"")'


def test_ross_replay_matches_clerk_entry_and_keeps_corrections():
    w = reserved('W90001-02')
    order = dict(line('W90001'), requested_ship_date='2031-04-26')
    item = w['ITEM表']
    item['AD3'], item['AG3'] = '备注', '系列'
    r = items(w)[0]['cell'].row
    item[f'AD{r}'], item[f'AG{r}'] = '底座，包电包TRY ME', '样例'
    item[f'Z{r}'] = '2031-04-21'
    review = w['正单评审表']
    review['W3'], review['X3'] = '系列', '落货板数量'
    review.cell(layout.entries(review)[0]['cell'].row, 24).value = 3
    w['接单表'].cell(layout.entries(w['接单表'])[0]['cell'].row, 14).value = 4
    layout.annotate(w, [order])
    assert {i['field'] for i in order['issues']} == {'unit_price_hkd', 'requested_ship_date'}
    corrected = dict(order, requested_ship_date='2031-04-21', unit_price_hkd='4', _seasons_no_battery=True)
    layout.export_rows(w, [corrected])
    assert item['AD4'].value == '底座，包电包TRY ME' and item['AD5'].value == '底座，不包电'
    assert review['X5'].value == 3 and review['W5'].value == "='ITEM表'!AG5"
    item['K4'] = '=100-K5'
    w = roundtrip(w)
    warnings = ['QF90000001 / W90001 未提供对应QF预备数量，剩余数量未知，请另行核对预备单扣减']
    layout.annotate(w, [dict(order, issues=[])], warnings)
    assert warnings == []
    layout.export_rows(w, [order])
    assert len(items(w)) == 2 and w['ITEM表']['K4'].value == '=100-K5'
    assert w['接单表']['N5'].value == 4 and 'ITEM待补资料' in w.sheetnames


def test_ross_different_qf_versions_or_summary_only_do_not_consume():
    w = reserved('W90001-01')
    layout.export_rows(w, [line('W90001'), line('W90001-01')])
    assert len(items(w)) == 1 and items(w)[0]['quantity'].value == 100
    w = reserved('W90001-01')
    w['接单表']['E4'], w['接单表']['G4'] = 'ZPO900001', 'W90001-01'
    layout.export_rows(w, [line('W90001')])
    assert len(items(w)) == 1 and items(w)[0]['quantity'].value == 100


def test_ross_order_preserves_other_reservations_and_cross_sheet_refs():
    w = reserved('W90001-01', 'W90002', 'W90003-02')
    first, untouched, third = items(w)
    w['ITEM表'].cell(untouched['cell'].row, 30).value = '未转正'
    w.create_sheet('备查')['A1'] = f"='ITEM表'!K{untouched['cell'].row}"
    layout.export_rows(w, [line('W90003'), line('W90001')])
    assert [e['product'] for e in items(w)] == ['W90001-01']*2 + ['W90003-02']*2 + ['W90002']
    assert w['备查']['A1'].value == f"='ITEM表'!K{items(w)[-1]['cell'].row}"
    assert w['ITEM表'].cell(items(w)[-1]['cell'].row, 30).value == '未转正'
    assert w['ITEM表']['K4'].value == '=(100)-K5' and w['ITEM表']['K6'].value == '=(100)-K7'


def test_ross_mixed_component_history_requires_same_po():
    from app.services.customer_order_huaxing_unified import read_history
    w, orders = assortment()
    layout.export_rows(w, orders)
    assert [r.quantity for r in read_history(w, 'seasons')][-2:] == ['50', '50']
    w['ITEM表']['F8'] = 'OTHER'
    assert layout.component_quantity(w['ITEM表'], 8) is None


@pytest.mark.parametrize('summary_only', [True, False])
def test_old_base_po_then_versioned_po_cannot_consume_remaining_balance(summary_only):
    w = reserved('W90001-01')
    layout.export_rows(w, [line('W90001', 30)])
    for name in layout.SHEETS:
        e = layout.entries(w[name])[1]
        e['cell'].value = None if name == 'ITEM表' and summary_only else 'W90001'
    w['ITEM表']['C5'] = 'QF90000001'
    w = roundtrip(w)
    layout.export_rows(w, [line('W90001-01', 30)])
    assert w['ITEM表']['K4'].value == '=(100)-K5'
    assert w['ITEM表']['K5'].value == 30 and 'ITEM待补资料' in w.sheetnames
    assert len(items(w)) == (1 if summary_only else 2)
    assert all(len(layout.entries(w[name])) == 2 for name in layout.SHEETS[1:])


def test_ross_promotion_keeps_unrelated_cross_sheet_sum():
    w = reserved('W90001', 'W90002', 'W90003')
    w.create_sheet('备查')['A1'] = "=SUM('ITEM表'!K9:K10)"
    layout.export_rows(w, [line('W90003')])
    assert w['备查']['A1'].value == "=SUM('ITEM表'!K11:K12)"
    assert w['ITEM表']['K11'].value + w['ITEM表']['K12'].value == 200
