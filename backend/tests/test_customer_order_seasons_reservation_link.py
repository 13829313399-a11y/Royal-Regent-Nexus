from copy import deepcopy

import pytest

from test_spin_seasons_feedback import book, layout, roundtrip, row


def _world_market_order(quantity, po, **changes):
    source = row(False, quantity, po)
    source.update(product_no='W81626', customer_name='WORLD MARKET MANAGEMENT SERVICES LLC')
    source.update(changes)
    return source


def _world_market_reservation(quantity=2610, **changes):
    source = row(True, quantity)
    source.update(product_no='W81626-02', customer_name='WORLD MARKET')
    source.update(changes)
    return source


def _messages(order):
    return ' '.join(issue['message'] for issue in order['issues'])


def test_world_market_places_split_formal_orders_with_the_named_reservation():
    workbook = book()
    layout.export_rows(workbook, [_world_market_reservation()])
    reservation = layout.entries(workbook['ITEM表'])[0]
    reservation['quantity'].value = '2610'  # The manually maintained workbook may store a number as text.
    orders = [_world_market_order(914, 'MPO900001'), _world_market_order(1696, 'MPO900002')]
    layout.annotate(workbook, orders)
    assert all(not order['issues'] for order in orders)
    layout.export_rows(workbook, orders)
    workbook = roundtrip(workbook)

    for name in layout.SHEETS:
        selected = layout.entries(workbook[name])
        assert [item['product'] for item in selected] == ['W81626-02', 'W81626', 'W81626']
        assert all(item['cell'].row < layout.markers(workbook[name])['预备单'] for item in selected)
    entries = layout.entries(workbook['ITEM表'])
    assert entries[0]['quantity'].value == '=((2610)-K6)-K5'
    assert [item['quantity'].value for item in entries[1:]] == [1696, 914]
    layout.export_rows(workbook, deepcopy(orders))
    assert len(layout.entries(workbook['ITEM表'])) == 3
    assert workbook['ITEM表']['K4'].value == '=((2610)-K6)-K5'


def test_world_market_prefers_an_exact_sku_in_the_same_reservation():
    workbook = book()
    layout.export_rows(workbook, [_world_market_reservation(918, product_no='W81626'), _world_market_reservation()])
    layout.export_rows(workbook, [_world_market_order(914, 'MPO900001')])
    exact, formal, alternate = layout.entries(workbook['ITEM表'])
    assert exact['product'] == formal['product'] == 'W81626'
    assert exact['quantity'].value == '=(918)-K5'
    assert alternate['product'] == 'W81626-02' and alternate['quantity'].value == 2610


@pytest.mark.parametrize('reason', ['other-customer', 'unknown-formula', 'other-suffix', 'inactive'])
def test_world_market_never_deducts_from_an_unproven_variant(reason):
    workbook = book()
    layout.export_rows(workbook, [_world_market_reservation()])
    if reason == 'other-suffix':
        layout.export_rows(workbook, [_world_market_reservation(914, product_no='W81626-03')])
    elif reason == 'other-customer':
        entry = layout.entries(workbook['接单表'])[0]
        workbook['接单表'].cell(entry['cell'].row, 6).value = 'TARGET'
    elif reason == 'unknown-formula':
        layout.entries(workbook['ITEM表'])[0]['quantity'].value = '=INDIRECT("K20")'
    else:
        item = workbook['ITEM表']
        reserve = layout.entries(item)[0]['cell'].row
        inactive = layout.boundary(item) + 2
        item.move_range(f'A{reserve}:AA{reserve}', rows=inactive - reserve)

    formal = _world_market_order(914, 'MPO900001')
    layout.annotate(workbook, [formal])
    assert '不扣数' in _messages(formal)
    layout.export_rows(workbook, [formal])
    items = layout.entries(workbook['ITEM表'], active=False)
    reserve = next(entry for entry in items if entry['product'] == 'W81626-02')
    assert reserve['quantity'].value == ('=INDIRECT("K20")' if reason == 'unknown-formula' else 2610)
    assert reserve['cell'].row > layout.markers(workbook['ITEM表'])['预备单']
    assert [item['quantity'].value for item in items if item['po'] == 'MPO900001'] == [914]


def test_world_market_amount_shortfall_preserves_both_pos_and_does_not_go_negative():
    workbook = book()
    layout.export_rows(workbook, [_world_market_reservation(2592)])
    orders = [_world_market_order(914, 'MPO900001'), _world_market_order(1696, 'MPO900002')]
    layout.export_rows(workbook, orders)
    workbook = roundtrip(workbook)

    reserve, first, second = layout.entries(workbook['ITEM表'])
    assert reserve['quantity'].value == '=(2592)-K5'
    assert [first['quantity'].value, second['quantity'].value] == [914, 1696]
    assert '余量不足' in _messages(orders[1])
    layout.export_rows(workbook, deepcopy(orders))
    assert len(layout.entries(workbook['ITEM表'])) == 3
    assert workbook['ITEM表']['K4'].value == '=(2592)-K5'


@pytest.mark.parametrize('source_quantity', [2592, 2610])
def test_world_market_reimport_base_qf_does_not_duplicate_existing_suffix(source_quantity):
    workbook = book()
    layout.export_rows(workbook, [_world_market_reservation()])
    original = _world_market_reservation(source_quantity, product_no='W81626', source_file_name='original.pdf')
    first, second = _world_market_order(914, 'MPO900001'), _world_market_order(1696, 'MPO900002')
    layout.annotate(workbook, [first, original, second])
    assert ('另列待补资料' in _messages(original)) == (source_quantity != 2610)
    layout.export_rows(workbook, [first, original, second])
    workbook = roundtrip(workbook)

    items = layout.entries(workbook['ITEM表'])
    assert [item['product'] for item in items] == ['W81626-02', 'W81626', 'W81626']
    assert items[0]['quantity'].value == '=((2610)-K6)-K5'
    if source_quantity != 2610:
        assert workbook['ITEM待补资料']['K4'].value == source_quantity
        assert '保留排期余量' in workbook['ITEM待补资料']['AC4'].value
    else:
        assert 'ITEM待补资料' not in workbook.sheetnames
    layout.export_rows(workbook, deepcopy([first, original, second]))
    assert workbook['ITEM表']['K4'].value == '=((2610)-K6)-K5'
    if source_quantity != 2610:
        assert workbook['ITEM待补资料'].max_row == 4


def test_world_market_base_qf_reimport_with_inactive_variant_does_not_create_live_stock():
    workbook = book()
    layout.export_rows(workbook, [_world_market_reservation()])
    item = workbook['ITEM表']
    reserve = layout.entries(item)[0]['cell'].row
    inactive = layout.boundary(item) + 2
    item.move_range(f'A{reserve}:AA{reserve}', rows=inactive - reserve)
    source = _world_market_reservation(2610, product_no='W81626')
    layout.export_rows(workbook, [source])
    assert not layout.entries(item)
    assert len(layout.entries(item, active=False)) == 1
    assert '另列待补资料' in _messages(source)


def test_world_market_base_qf_reimport_with_mismatched_summary_does_not_create_live_stock():
    workbook = book()
    layout.export_rows(workbook, [_world_market_reservation()])
    item = workbook['ITEM表']
    reserve = layout.entries(item)[0]['cell'].row
    item.cell(reserve, 8).value = None
    source = _world_market_reservation(2610, product_no='W81626')
    layout.export_rows(workbook, [source])
    assert not layout.entries(item)
    assert len(layout.entries(workbook['接单表'])) == 1
    assert '在三张表中未对应' in _messages(source)


def test_world_market_replaying_prior_unlinked_formal_does_not_apply_a_new_deduction():
    workbook = book()
    formal = _world_market_order(914, 'MPO900001')
    layout.export_rows(workbook, [formal])
    layout.export_rows(workbook, [_world_market_reservation()])
    layout.export_rows(workbook, [deepcopy(formal)])
    existing, reserve = layout.entries(workbook['ITEM表'])
    assert existing['quantity'].value == 914 and reserve['quantity'].value == 2610
    assert reserve['cell'].row > layout.markers(workbook['ITEM表'])['预备单']


def test_world_market_prior_exact_suffix_deduction_counts_toward_later_base_order():
    workbook = book()
    layout.export_rows(workbook, [_world_market_reservation()])
    first = _world_market_order(914, 'MPO900001', product_no='W81626-02')
    layout.export_rows(workbook, [first])
    layout.export_rows(workbook, [_world_market_order(1696, 'MPO900002')])
    assert workbook['ITEM表']['K4'].value == '=((2610)-K6)-K5'


def test_world_market_exact_suffix_cannot_overdraw_after_prior_base_deduction():
    workbook = book()
    layout.export_rows(workbook, [_world_market_reservation()])
    first = _world_market_order(914, 'MPO900001')
    second = _world_market_order(1700, 'MPO900002', product_no='W81626-02')
    layout.export_rows(workbook, [first, second])
    assert workbook['ITEM表']['K4'].value == '=(2610)-K5'
    assert '余量不足' in _messages(second)
    assert [entry['quantity'].value for entry in layout.entries(workbook['ITEM表'])[1:]] == [914, 1700]


def test_seasons_separate_qf_identity_is_visible_in_preview_and_preserves_balance():
    workbook = book()
    prep_qf, formal_qf = 'QF90000001', 'QF90000002'
    reserved = row(True, 1000)
    reserved.update(product_no='W81228', customer_name='SEASONS USA', po_no=prep_qf, reference_no=prep_qf,
                    _seasons_qf=prep_qf, production_no=prep_qf)
    layout.export_rows(workbook, [reserved])
    formal = row(False, 1000)
    formal.update(product_no='W81228', customer_name='SEASONS USA,INC', _seasons_qf=formal_qf, production_no=formal_qf)
    layout.annotate(workbook, [formal])
    assert '单号不同' in _messages(formal) and prep_qf in _messages(formal) and formal_qf in _messages(formal)
    layout.export_rows(workbook, [formal])
    order, reserve = layout.entries(workbook['ITEM表'])
    assert order['quantity'].value == reserve['quantity'].value == 1000
    assert reserve['cell'].row > layout.markers(workbook['ITEM表'])['预备单']
