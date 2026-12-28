import json
from io import BytesIO
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from openpyxl import load_workbook

from app.models.shipping_mail import ShippingTask
from app.services import file_open, shipping_casdon, shipping_loading
from app.services.shipping_workbook_import import read_shipment_workbook


def render(lines, **fields):
    header = {'_cabinetLayout': shipping_casdon.LAYOUT, **fields}
    return shipping_loading.render_xls({'header': header, 'lines': lines})


@pytest.mark.parametrize('house, second', [('DK', 'X'), ('仙霸', 'Y')])
def test_extra_remark_keeps_edited_text_and_rejects_deleted_column_before_so(house, second):
    lines = [dict(tradingCompany=house, cabinetRemark='原备注', so=so, quantity=1) for so in ('001', '002')]
    ws = load_workbook(BytesIO(render(lines, includeExtraRemark=True))).active
    assert ws[second+'5'].value == '备注2' and ws[second+'7'].value is None
    ws[second+'5'] = '仓库说明'
    ws[second+'7'] = '另箱'
    edited = BytesIO()
    ws.parent.save(edited)
    first, last = read_shipment_workbook(edited.getvalue(), 'dk')['lines']
    assert (first['extraRemark'], last['extraRemark'], last['so']) == ('另箱', '', '002')
    ws.delete_cols(ws[second+'5'].column)
    changed = BytesIO()
    ws.parent.save(changed)
    with pytest.raises(HTTPException, match='SO 列位置'):
        read_shipment_workbook(changed.getvalue(), 'dk')


@pytest.mark.parametrize('vessel,voyage,printed', [
    ('EVER EON', '0841-004W', 'EVER EON/0841-004W'),
    ('EVER EON', '', 'EVER EON'), ('', '0841-004W', '0841-004W'), ('', '', None),
    ('M/V DEMO', '01/02', 'M/V DEMO/01/02'),
])
def test_cabinet_vessel_voyage_print_and_import(vessel, voyage, printed):
    raw = render([dict(tradingCompany='仙霸', quantity=1, so=so) for so in ('A', 'B')],
                 vessel=f' {vessel} ', voyage=f' {voyage} ')
    ws = load_workbook(BytesIO(raw)).active
    assert ws['C17'].value == printed
    header = read_shipment_workbook(raw, 'dk')['header']
    assert (header['vessel'], header['voyage']) == (vessel, voyage)
    ws['C17'] = 'M/V DEMO / 01/02' if vessel else '/ 01/02'
    edited = BytesIO()
    ws.parent.save(edited)
    restored = read_shipment_workbook(edited.getvalue(), 'dk')['header']
    assert (restored['vessel'], restored['voyage']) == ('M/V DEMO' if vessel else '', '01/02')


@pytest.mark.parametrize('pickup', [True, False])
def test_cabinet_mail_cargo_never_inherits_unrelated_header_data(pickup):
    raw = render([
        dict(contract='FIRST', so='SO-01', quantity=5),
        dict(contract='SECOND', so='SO-02', quantity=9, mailCargo=True),
        dict(contract='SECOND', so='SO-02', quantity=3, mailCargo=True, cartonMark='0005', brand='New', country='英国'),
    ], customerPickup=pickup, poNo='OLD', destinationCountry='德国', brandNote='Old')
    ws = load_workbook(BytesIO(raw)).active
    assert [ws[f'{col}7'].value for col in 'DOV'] == ['OLD', '德国', 'Old']
    assert [ws[f'{col}8'].value for col in 'CDHOV'] == ['SECOND', None, 9, None, None]
    assert [ws[f'{col}9'].value for col in 'DOV'] == ['0005', '英国', 'New']


@pytest.mark.parametrize('pickup', [True, False])
@pytest.mark.parametrize('house, notes, side', [('DK', 'W', 'X'), ('仙霸', 'X', 'Y')])
def test_cabinet_so_refs_stay_outside_print_and_keep_original_fields(pickup, house, notes, side):
    common = dict(tradingCompany=house, quantity=10, innerPack=2, category='塑胶', cabinetRemark='先装')
    header = dict(customerPickup=pickup, tradingCompany=house, soNo='MAIL-01', originPort='盐田',
                  dischargePort='鹿特丹', destination='TEST-DEST')
    lines = [dict(common, source={'so': '001/A'}, blankAfter=True), dict(common, so='001/a')]
    single = render(lines, **header)
    ws = load_workbook(BytesIO(single)).active
    assert ws['C15'].value == '001/A' and ws.column_dimensions[side].hidden
    assert [line['so'] for line in read_shipment_workbook(single, 'dk')['lines']] == ['001/A', '001/a']
    lines.append(dict(common, so='=TEST', cabinetRemark='后装'))
    raw = render(lines, **header)
    ws = load_workbook(BytesIO(raw)).active
    assert ws['C15'].value == '看右侧' and ws.print_area.endswith(f'${notes}$20')
    assert not ws.column_dimensions[side].hidden
    assert ws[side+'5'].value == 'SO' and ws[side+'10'].data_type == 's'
    assert [ws[side+str(r)].value for r in range(7, 11)] == ['001/A', None, '001/a', '=TEST']
    assert ws[notes+'10'].value == '后装' and not ws[side+'7'].border.right
    preview, = file_open.workbook_preview('柜单.xlsx', raw)
    assert preview['cells'][14][2]['v'] == '看右侧'
    assert [c['v'] for c in preview['cells'][6][-2:]] == ['先装', '001/A']
    draft = read_shipment_workbook(raw, 'dk')
    assert draft['header']['soNo'] == 'MAIL-01' and draft['header']['destination'] == 'TEST-DEST'
    assert draft['header']['dischargePort'] == '鹿特丹'
    assert [row['so'] for row in draft['lines']] == ['001/A', '001/a', '=TEST']
    assert draft['lines'][0]['blankAfter'] and draft['lines'][0]['category'] == '塑胶'
    ws[notes+'5'] = '人工调整备注标题'
    edited = BytesIO()
    ws.parent.save(edited)
    assert read_shipment_workbook(edited.getvalue(), 'dk')['lines'] == draft['lines']
    ws[side+'5'] = '移除 SO 标题'
    edited = BytesIO()
    ws.parent.save(edited)
    with pytest.raises(HTTPException, match='SO 列位置'):
        read_shipment_workbook(edited.getvalue(), 'dk')


@pytest.mark.parametrize('pickup', [False, True])
@pytest.mark.parametrize('house, notes, side', [('DK', 'W', 'X'), ('仙霸', 'X', 'Y')])
def test_cabinet_explicit_single_so_merge_visible_beside_printed_remarks(pickup, house, notes, side):
    lines = [dict(tradingCompany=house, so='0002/A', quantity=10, sharedCells={'so': 'pair'},
                  filingCode=code, category='塑胶', blankAfter=code == '01') for code in ['01', '02']]
    raw = render(lines, customerPickup=pickup, soNo='HEADER-ORIGINAL')
    ws = load_workbook(BytesIO(raw)).active
    assert ws['C15'].value == ws[side+'7'].value == '0002/A'
    assert not ws.column_dimensions[side].hidden and ws.print_area.endswith(f'$A$1:${notes}$20')
    assert f'{side}7:{side}9' in ws.merged_cells
    preview, = file_open.workbook_preview('柜单.xlsx', raw)
    assert preview['cells'][6][-1]['rs'] == 3 and preview['cells'][6][-1]['v'] == '0002/A'
    draft = read_shipment_workbook(raw, 'dk')
    first, second = draft['lines']
    assert draft['header']['soNo'] == 'HEADER-ORIGINAL'
    assert first['so'] == second['so'] == '0002/A' and second['category'] == '塑胶'
    assert first['sharedCells']['so'] == second['sharedCells']['so']


@pytest.mark.parametrize('pickup', [False, True])
@pytest.mark.parametrize('house, notes, side', [('DK', 'W', 'X'), ('仙霸', 'X', 'Y')])
def test_cabinet_so_merges_follow_selected_groups_and_spacers_in_both_layouts(pickup, house, notes, side):
    lines = []
    for index, group in enumerate(['a', 'a', 'b', 'b', None, None]):
        cells = {'so': group} if group else {}
        if index in (1, 2):
            cells['remark'] = 'across-so-groups'
        lines.append(dict(tradingCompany=house, innerPack=2, contract=f'C-{index}', quantity=index + 1,
                          cabinetRemark='同一备注', sharedCells=cells, blankAfter=index in (0, 3),
                          so='000123/Ab' if group else '=TEST'))
    # The first number comes from a schedule, the next three are explicit.
    lines[0]['source'] = {'so': lines[0].pop('so')}
    raw = render(lines, customerPickup=pickup, soNo='HEADER')
    ws = load_workbook(BytesIO(raw), data_only=True).active
    expected = {f'{side}7:{side}9', f'{side}10:{side}11', f'{notes}9:{notes}10'}
    assert expected <= set(map(str, ws.merged_cells.ranges))
    assert [ws[f'{side}{r}'].value for r in range(7, 15)] == [
        '000123/Ab', None, None, '000123/Ab', None, None, '=TEST', '=TEST',
    ]
    assert ws[side+'13'].data_type == 's' and not ws.column_dimensions[side].hidden
    assert ws['H15'].value == 21 and ws['C17'].value == '看右侧'
    assert ws.print_area.endswith(f'$A$1:${notes}$22')
    preview, = file_open.workbook_preview('柜单.xlsx', raw)
    assert [preview['cells'][r][-1]['rs'] for r in (6, 9)] == [3, 2]

    draft = read_shipment_workbook(raw, 'dk')
    rows = draft['lines']
    assert draft['header']['soNo'] == 'HEADER'
    assert [row['so'] for row in rows] == ['000123/Ab'] * 4 + ['=TEST'] * 2
    assert [row['blankAfter'] for row in rows] == [line['blankAfter'] for line in lines]
    groups = [row.get('sharedCells', {}).get('so') for row in rows]
    assert groups[0] == groups[1] != groups[2] == groups[3] and all(groups[:4])
    assert groups[4:] == [None, None]
    again = load_workbook(BytesIO(render(rows, **draft['header']))).active
    assert expected <= set(map(str, again.merged_cells.ranges))


def test_cabinet_conflicting_so_group_stays_separate_and_excel_edits_are_authoritative():
    lines = [dict(so=so, quantity=1, sharedCells={'so': group})
             for so, group in [('A', 'conflict'), ('B', 'conflict'), ('B', 'pair'), ('B', 'pair')]]
    ws = load_workbook(BytesIO(render(lines))).active
    assert 'X7:X8' not in ws.merged_cells and [ws['X7'].value, ws['X8'].value] == ['A', 'B']
    ws.unmerge_cells('X9:X10')
    ws['X10'] = '0003'
    ws.merge_cells('X8:X9')
    edited = BytesIO()
    ws.parent.save(edited)
    rows = read_shipment_workbook(edited.getvalue(), 'dk')['lines']
    assert [row['so'] for row in rows] == ['A', 'B', 'B', '0003']
    assert rows[1]['sharedCells']['so'] == rows[2]['sharedCells']['so']
    assert all('so' not in row.get('sharedCells', {}) for row in (rows[0], rows[3]))


def test_cabinet_unassigned_so_list_preserves_blank_merged_rows_without_assigning_header_numbers():
    raw = render([dict(so='', quantity=1, sharedCells={'so': 'blank'}) for _ in range(2)], soNo='A,B')
    ws = load_workbook(BytesIO(raw)).active
    assert 'X7:X8' in ws.merged_cells and ws['X7'].value == 'A\nB'
    draft = read_shipment_workbook(raw, 'dk')
    assert draft['header']['soNo'] == 'A,B'
    first, second = draft['lines']
    assert not first.get('so') and not second.get('so')
    assert first['sharedCells']['so'] == second['sharedCells']['so']


def test_cabinet_header_so_list_does_not_assign_unrelated_rows():
    raw = render([dict(quantity=1)], soNo='001/A，002;001/a')
    ws = load_workbook(BytesIO(raw)).active
    assert ws['C15'].value == '看右侧' and ws['X7'].value == '001/A\n002'
    draft = read_shipment_workbook(raw, 'dk')
    assert draft['header']['soNo'] == '001/A，002;001/a' and not draft['lines'][0].get('so')
    single = render([dict(quantity=1)], soNo='001/A，001/a')
    assert load_workbook(BytesIO(single)).active['C15'].value == '001/A'
    assert read_shipment_workbook(single, 'dk')['header']['soNo'] == '001/A，001/a'


@pytest.mark.parametrize('pickup', [True, False])
def test_cabinet_optional_terminal_detail(pickup):
    detail = '妈湾集装箱码头，深圳市前海深港合作区临海大道 提空柜：深圳蛇口'
    for show in (False, True):
        raw = render([dict(tradingCompany='仙霸', quantity=10, innerPack=5)], number='D155', originPort='蛇口',
                     customerPickup=pickup, originPortDetail=detail, useDetailedAddress=show)
        ws = load_workbook(BytesIO(raw)).active
        assert ws['C14'].value == (detail if show else '蛇口')
        assert ws.max_row == 20
        header = read_shipment_workbook(raw, 'dk')['header']
        assert header['originPort'] == '蛇口'
        assert bool(header.get('useDetailedAddress')) == show
        if show:
            assert header['originPortDetail'] == detail and ws.row_dimensions[14].height >= 48


@pytest.mark.parametrize('house, port, prefix, cols', [
    ('Casdon', '盐田', '盐', 'INOVWX'),
    ('仙霸', '蛇口', '蛇', 'JOPWXY'),
])
def test_cabinet_pickup_header_print_and_reversible_notes(house, port, prefix, cols):
    vehicle, brand, remark, hidden = cols[2:]
    lines = [dict(tradingCompany=house, quantity=12, coefficient=6, cartons=2, innerPack=2,
                  blankAfter=i == 0, contract='0008', country='荷兰', cabinetRemark=note,
                  sharedCells={'remark': 'a', 'country': 'b'} if i < 2 else {})
             for i, note in enumerate(['先装', '先装', '后装'])]
    raw = render(lines, number='D155', truckHead='D155柜', originPort=port, customerPickup=True,
                 containerType='40HQ', remark='过时的内容', soNo='00123', vessel='DEMO', voyage='V1')
    ws = load_workbook(BytesIO(raw)).active
    assert 'F3:G3' in ws.merged_cells
    assert [ws[c+'3'].value for c in 'F'+cols[:3]] == [
        '客上车出货如下：', f'车头注明： {prefix}D155柜', '车型：', '40HQ',
    ]
    assert not any('备注' in str(cell.value) or '先装' in str(cell.value) for cell in ws[3])
    assert ws['F3'].font.sz == 14 and ws['F3'].alignment.horizontal == 'center'
    for key in ('F3', vehicle+'3', remark+'5', remark+'7', remark+'10'):
        assert ws[key].font.b and ws[key].font.color.rgb == 'FFFF0000'
    assert ws.column_dimensions[hidden].hidden and not ws.column_dimensions[remark].hidden
    assert f'$A$1:${remark}$20' in str(ws.print_area)
    assert [ws[key].value for key in (brand+'5', remark+'5', remark+'7', remark+'10')] == ['品牌', '备注', '先装', '后装']
    assert f'{remark}5:{remark}6' in ws.merged_cells and f'{remark}7:{remark}9' in ws.merged_cells
    assert ws['H13'].value == '=SUM(H7:H12)' and ws['C14'].value == port
    assert ws['C15'].value == '00123' and ws['C17'].value == 'DEMO/V1'
    restored = read_shipment_workbook(raw, 'dk')
    header, items = restored['header'], restored['lines']
    assert header['customerPickup'] is True and header['truckHead'] == 'D155柜'
    assert header['containerType'] == '40HQ' and header['originPort'] == port
    assert items[0]['blankAfter'] and items[0]['sharedCells'] == items[1]['sharedCells']
    assert [item['cabinetRemark'] for item in items] == ['先装', '先装', '后装']
    normal = load_workbook(BytesIO(render(items, **{**header, 'customerPickup': False}))).active
    assert normal['G3'].value == '车头注明：D155柜' and not normal.column_dimensions[remark].hidden
    assert normal[remark+'10'].value == '后装' and f'{remark}7:{remark}9' in normal.merged_cells


def test_cabinet_pickup_notes_stay_on_their_rows_and_keep_appendix_and_literal_text():
    lines = [dict(tradingCompany='CASDON', quantity=1, cabinetRemark=f'备注{i}') for i in range(1, 23)]
    raw = render(lines, customerPickup=True, paymentTerms='EXW', dischargePort='鹿特丹')
    ws = load_workbook(BytesIO(raw)).active
    assert ws['R3'].value is None and ws['S3'].value is None
    assert [ws[f'W{r}'].value for r in range(7, 29)] == [line['cabinetRemark'] for line in lines]
    assert '$W$36' in str(ws.print_area) and ws['A39'].value == 'Payment terms'
    result = read_shipment_workbook(raw, 'dk')
    assert result['header']['paymentTerms'] == 'EXW' and result['header']['dischargePort'] == '鹿特丹'
    assert result['lines'][-1]['cabinetRemark'] == '备注22'
    one = render([dict(quantity=1)], customerPickup=True, remark='=1+2\n第二行\n第三行')
    ws = load_workbook(BytesIO(one)).active
    cell = ws['W7']
    assert cell.value == '=1+2\n第二行\n第三行' and cell.data_type == 's'
    assert cell.alignment.wrap_text and ws.row_dimensions[7].height >= 54


@pytest.mark.parametrize('pickup', [True, False])
@pytest.mark.parametrize('name, shown', [
    ('CASDON', True), (' Casdon ', True), ('casdon', True),
    ('DK', False), ('CASDON UK', False), ('', False),
])
def test_cabinet_appendix_depends_on_printed_customers_only(pickup, name, shown):
    lines = [dict(tradingCompany='仙霸', quantity=4, innerPack=2, so='A'),
             dict(tradingCompany=name, quantity=6, brand='CASDON', customer='CASDON', so='B')]
    raw = render(lines, tradingCompany='CASDON', customerPickup=pickup, originPort='盐田',
                 paymentTerms='NET 30', dischargePort='温哥华', containerNo='TEST0001', poNo='00012')
    ws = load_workbook(BytesIO(raw)).active
    assert ws['I5'].value == '内装箱' and ws['Y8'].value == 'B'
    assert ws.print_area.endswith('$A$1:$X$20')
    if shown:
        assert [ws[f'A{r}'].value for r in range(23, 29)] == [
            'Payment terms', 'Port of Loading', 'Port of Discharge', 'End customer',
            'Customer PO number', 'Container number']
        assert [ws[f'E{r}'].value for r in range(23, 29)] == [
            'NET 30', 'Yantian', 'Vancouver', 'CASDON', '00012', 'TEST0001']
    else:
        assert ws.max_row == 20 and max(ws.row_dimensions) == 20
        assert all(area.max_row <= 20 for area in ws.merged_cells.ranges)
    header = read_shipment_workbook(raw, 'dk')['header']
    assert [header[key] for key in ('paymentTerms', 'originPort', 'dischargePort', 'endCustomer',
                                    'poNo', 'containerNo')] == [
        'NET 30', '盐田', '温哥华', 'CASDON', '00012', 'TEST0001']


@pytest.mark.parametrize('pickup', [True, False])
@pytest.mark.parametrize('company, origin, discharge, english', [
    ('DK', '盐田', 'Vancouver', ['Yantian', 'Vancouver', 'DK']),
    ('仙霸', '深圳蛇口港', '鹿特丹', ['Shekou', 'Rotterdam', 'SIMBA']),
    ('自定义客名', '自定义港', '自定义码头', ['自定义港', '自定义码头', '自定义客名']),
])
def test_cabinet_english_appendix_and_original_values_on_import(pickup, company, origin, discharge, english):
    raw = render([dict(tradingCompany=company, contract='001', quantity=10, innerPack=2),
                  dict(tradingCompany='CASDON', contract='002', quantity=1)],
                 customerPickup=pickup, tradingCompany=company, originPort=origin, dischargePort=discharge,
                 poNo='00012-A', containerNo='TEST0001')
    ws = load_workbook(BytesIO(raw)).active
    assert ws['B7'].value == company and ws['C14'].value == origin
    assert [ws[f'E{r}'].value for r in range(24, 29)] == [*english, '00012-A', 'TEST0001']
    header = read_shipment_workbook(raw, 'dk')['header']
    assert header['originPort'] == origin and header['dischargePort'] == discharge
    assert header['tradingCompany'] == header['endCustomer'] == company
    assert header['poNo'] == '00012-A' and header['containerNo'] == 'TEST0001'
    ws['E25'] = 'Hamburg'
    ws['E26'] = 'Edited customer'
    edited = BytesIO()
    ws.parent.save(edited)
    header = read_shipment_workbook(edited.getvalue(), 'dk')['header']
    assert header['dischargePort'] == 'Hamburg' and header['endCustomer'] == 'Edited customer'


def test_v4_english_customer_without_translation_marker_remains_as_entered():
    raw = render([dict(quantity=10, tradingCompany='彩星'), dict(quantity=1, tradingCompany='CASDON')],
                 tradingCompany='彩星')
    ws = load_workbook(BytesIO(raw)).active
    # A pre-translation v4 file whose End customer was manually changed in Excel.
    assert ws['AD1'].value == 'PLAYMATES'
    ws['AD1'] = None
    ws['E26'] = 'PLAYMATES'
    old = BytesIO()
    ws.parent.save(old)
    header = read_shipment_workbook(old.getvalue(), 'dk')['header']
    assert header['tradingCompany'] == '彩星' and header['endCustomer'] == 'PLAYMATES'


@pytest.mark.parametrize('ports, expected, loading', [
    ({'originPort': '蛇口', 'terminal': '盐田国际码头'}, '蛇口', 'Shekou'),
    ({'originPort': '  南沙  ', 'terminal': '蛇口码头'}, '南沙', 'Nansha'),
    ({'originPort': '', 'terminal': '盐田国际码头'}, '', ''),
    ({'terminal': '旧单码头'}, '旧单码头', '旧单码头'),
])
def test_casdon_uses_one_departure_port_for_handover_and_loading(ports, expected, loading):
    lines = [dict(quantity=10, blankAfter=i in (8, 10), tradingCompany='仙霸') for i in range(1, 12)]
    lines[-1]['tradingCompany'] = 'CASDON'
    header = dict(ports, _cabinetLayout=shipping_casdon.LAYOUT, dischargePort='LOS ANGELES')
    original = header.copy()
    raw = shipping_casdon.render(header, lines)
    ws = load_workbook(BytesIO(raw)).active
    assert header == original
    assert ws['A21'].value == '交柜码头：' and ws['A31'].value == 'Port of Loading'
    assert (ws['C21'].value or '') == expected
    assert (ws['E31'].value or '') == loading
    assert ws['E32'].value == 'LOS ANGELES'
    restored = read_shipment_workbook(raw, 'dk')['header']
    assert restored['terminal'] == restored['originPort'] == expected


@pytest.mark.parametrize('pickup', [False, True])
@pytest.mark.parametrize('shipper, multiline', [
    ('华兴玩具制品（河源）有限公司', False),
    ('示例厂区玩具制品进出口国际贸易发展（河源）有限公司', True),
])
def test_cabinet_shipper_bold_in_workbook_and_preview(pickup, shipper, multiline):
    raw = render([dict(quantity=1)], customerPickup=pickup, shipper=shipper, number='D225柜')
    ws = load_workbook(BytesIO(raw)).active
    cell = ws['A3']
    assert ('A3:E3' if pickup else 'A3:F3') in ws.merged_cells
    assert cell.value == f'发货商: {shipper}'
    assert cell.font.name == '微软雅黑' and cell.font.sz == 11 and cell.font.bold
    assert cell.alignment.wrap_text and not cell.alignment.shrink_to_fit
    assert cell.alignment.horizontal == 'left' and cell.alignment.vertical == 'center'
    if multiline:
        assert ws.row_dimensions[3].height > 28
    else:
        assert ws.row_dimensions[3].height == 28
    preview, = file_open.workbook_preview('柜单.xlsx', raw)
    shown = preview['cells'][2][0]
    assert shown['v'] == cell.value and shown['bold'] and shown['fontSize'] == 11 and shown['wrap']
    assert read_shipment_workbook(raw, 'dk')['header']['shipper'] == shipper


@pytest.mark.parametrize('house, count, vehicle, date_label, date, remark, consolidation, volume', [
    ('DK', 2, 'M3', 'Q4', 'S4', 'W', 'J', 'N'),
    ('仙霸', 7, 'N3', 'R4', 'T4', 'X', 'K', 'O'),
])
def test_d155_fonts_and_unfilled_cells_follow_fields_and_moving_footer(
        house, count, vehicle, date_label, date, remark, consolidation, volume):
    lines = [dict(tradingCompany=house, quantity=12, blankAfter=i == 0, cabinetRemark='交接',
                  sharedCells={'remark': 'shared'}) for i in range(count)]
    lines[-1]['tradingCompany'] = 'CASDON'
    raw = render(lines, number='D5柜', plannedShipDate='2026-12-21', containerType='40HQ',
                 terminal='码头', consolidation='拼柜说明', photoNote='拍照\n留档')
    ws = load_workbook(BytesIO(raw)).active
    total = 7 + max(6, count + 1)

    def check(address, size=11, *, bold=False, color=None, name='微软雅黑'):
        cell = ws[address]
        font = cell.font
        actual = font.color.value if font.color else None
        assert (font.name, font.charset, font.sz, font.b, actual) == (name, 134, size, bold, color), address
        assert cell.fill.patternType is None, address

    red = 'FFFF0000'
    check('A1', 12)
    check('A2', 12)
    check('A3', 11, bold=True)
    check('G3', 14, bold=True, color=red)
    assert ws['G3'].alignment.horizontal == 'center'
    for address in ('F4', 'G4'):
        check(address, 10)
    for address in (vehicle, 'A4', 'C4', date_label, date, remark+'5', remark+'7', f'C{total+1}', f'C{total+5}'):
        check(address, bold=True, color=red)
    assert f'{remark}7:{remark}{count+7}' in ws.merged_cells
    for address in ('A5', 'I5', 'C7', 'H8', 'I9', f'G{total}', f'H{total}', f'A{total+7}'):
        check(address)
    assert ws[volume+'7'].alignment.shrink_to_fit and ws[volume+str(total)].alignment.shrink_to_fit
    for col in ('H', consolidation):
        check(f'{col}{total+1}', bold=True, color=1)
    check(f'C{total+6}', 9)
    for address in (f'A{total+10}', f'E{total+15}'):
        check(address, 12, name='新細明體')
    assert all(cell.fill.patternType is None for row in ws for cell in row)


def test_casdon_layout_fields_and_calculations_round_trip():
    raw = render([{
        'contract': '000023', 'filingCode': '0020', 'declareCode': 'A/B', 'description': '=1+2',
        'cartonMark': '0003', 'quantity': 25, 'coefficient': 10, 'grossPerCarton': 2.5,
        'netPerCarton': 2.2, 'pallet': 3, 'brand': '测试品牌',
        'cartonDimensions': {'cartonLength': 40, 'cartonWidth': 20, 'cartonHeight': 10},
    }], number='W8', customer='测试客户', transportCompany='运输公司甲', shipper='甲厂',
        soNo='SO001', bookingNo='BOOK002', destinationCountry='德国', vessel='SHIP', voyage='003E',
        siDeadline='2026-02-01T12:30', customsCutoff='2026-02-04T17:30', cutoff='2026-02-02T10:00',
        plannedShipDate='2026-02-03', sheetDate='2026-01-31', sheetTime='17:30', terminal='盐田港', etd='2026-02-05',
        shippingClerk='制表人甲', warehouseManager='仓管甲', containerNo='箱001', sealNo='封001')
    ws = load_workbook(BytesIO(raw)).active
    assert ws['A1'].value == '甲厂' and ws['G3'].value == '车头注明：W8'
    assert ws['S4'].value.day == 3 and ws['T20'].value.isoformat() == '2026-01-31T00:00:00'
    assert ws['T20'].number_format == 'yyyy/m/d'
    assert ws['H4'].value == '运输公司：运输公司甲'
    assert ws['B7'].value == '测试客户' and ws['O7'].value == '德国'
    assert ws['G7'].data_type == 's' and ws['G7'].value == '=1+2'
    assert ws['C15'].value == 'SO001' and ws['F15'].value == 'BOOK002'
    assert ws['J15'].value == '箱001' and ws['R15'].value == '封001'
    assert ws['C17'].value == 'SHIP/003E'
    assert ws.column_dimensions['K'].hidden and ws.column_dimensions['X'].hidden
    assert '$A$1:$W$20' in str(ws.print_area)
    assert 'ROUND(H7/I7,0)' in ws['J7'].value
    assert 'ROUND(J7*S7,0)' in ws['L7'].value and 'ROUND(J7*T7,0)' in ws['M7'].value
    assert 'P7*Q7*R7' in ws['U7'].value and 'U7/35.34' in ws['N7'].value
    cached = load_workbook(BytesIO(raw), data_only=True).active
    assert [cached[c+'13'].value for c in 'HJKLM'] == [25, 3, 3, 8, 7]
    assert cached['N13'].value == pytest.approx(.024)
    draft = read_shipment_workbook(raw, 'dk')
    header = draft['header']
    assert [header[key] for key in ['number', 'soNo', 'bookingNo', 'vessel', 'voyage', 'terminal']] == [
        'W8', 'SO001', 'BOOK002', 'SHIP', '003E', '盐田港']
    assert header['siDeadline'] == '2026-02-01T12:30' and header['customsCutoff'] == '2026-02-04T17:30'
    assert header['cutoff'] == '2026-02-02T10:00' and header['etd'] == '2026-02-05'
    line, = draft['lines']
    assert line['cartonMark'] == '0003' and line['contract'] == '000023' and line['filingCode'] == '0020'
    assert not line['cartonsEdited'] and line['cbm'] == pytest.approx(.024)


def test_cabinet_name_selection_exports_only_the_selected_text_per_row():
    descriptions = ['玩具车', 'Toy car', '玩具车 / Toy car']
    lines = [
        dict(filingCode=f'00{i}', quantity=10, description=description,
             productNames={'zh': '玩具车', 'en': 'Toy car', 'display': display})
        for i, (description, display) in enumerate(zip(descriptions, ('zh', 'en', 'both')))
    ]
    raw = render(lines)
    ws = load_workbook(BytesIO(raw)).active
    assert [ws[f'G{n}'].value for n in range(7, 10)] == descriptions
    assert [line['description'] for line in read_shipment_workbook(raw, 'dk')['lines']] == descriptions


def test_simba_inner_pack_shifts_printed_and_hidden_columns_without_changing_calculations():
    base = dict(quantity=25, coefficient=10, grossPerCarton=2.5, netPerCarton=2.2, pallet=3,
                cartonDimensions={'cartonLength': 40, 'cartonWidth': 20, 'cartonHeight': 10})
    lines = [
        dict(base, tradingCompany='仙霸', innerPack=5, blankAfter=True, category='塑胶', department='W'),
        dict(base, tradingCompany='Dickie', brand='SIMBA', innerPack=4, cartonsEdited=True, cartons=6, cbmOverride=0),
        dict(base, tradingCompany='Simba Dickie Toys HK Ltd.', innerPack=2),
    ]
    fields = dict(tradingCompany='其他', plannedShipDate='2026-12-05', consolidation='合柜甲', containerNo='C001',
                  warehouseManager='仓管甲', destination='终点', etd='2026-12-06T11:30', photoNote='核对\n留档')
    raw = render(lines, **fields)
    ws = load_workbook(BytesIO(raw)).active
    assert [ws[f'{c}5'].value for c in 'HIJK'] == ['数量', '内装箱', '装箱数', '箱数']
    assert [ws[f'I{i}'].value for i in [7, 8, 9, 10, 13]] == [5, None, None, None, None]
    assert ws['K9'].value == 6 and ws['O9'].value == 0
    assert 'ROUND(H7/J7,0)' in ws['K7'].value and 'ROUND(K7*T7,0)' in ws['M7'].value
    assert 'ROUND(K7*U7,0)' in ws['N7'].value
    assert 'Q7*R7*S7' in ws['V7'].value and 'V7/35.34' in ws['O7'].value
    assert ws['K13'].value == '=SUM(K7:K12)'
    assert ws.column_dimensions['L'].hidden and ws.column_dimensions['Y'].hidden
    assert '$A$1:$X$20' in str(ws.print_area)
    cached = load_workbook(BytesIO(raw), data_only=True).active
    assert [cached[c+'13'].value for c in 'HKLMN'] == [75, 12, 9, 31, 27]
    assert cached['O13'].value == pytest.approx(.048)
    draft = read_shipment_workbook(raw, 'dk')
    assert all(draft['header'][key] == value for key, value in fields.items() if key != 'etd')
    assert draft['header']['etd'].startswith(fields['etd'])
    first, other, last = draft['lines']
    assert first['innerPack'] == 5 and first['blankAfter'] and first['pallet'] == 3
    assert first['category'] == '塑胶' and first['department'] == 'W'
    assert 'innerPack' not in other and other['cartonsEdited'] and other['cbmOverride'] == 0
    assert other['brand'] == 'SIMBA' and 'innerPack' not in last and last['coefficient'] == 10


def test_simba_column_only_appears_for_a_matching_row_in_new_cabinets():
    other = [{'tradingCompany': name, 'quantity': 6, 'brand': 'SIMBA', 'innerPack': 3}
             for name in ['DK', '', 'SIMBAX', 'NOT SIMBA', 'SIMBA', 'SIMBA HUNGARIA', '仙霸玩具有限公司']]
    other.append({'quantity': 3, 'innerPack': 1})
    for pickup in (False, True):
        raw = render(other, tradingCompany='仙霸', customerPickup=pickup)
        assert load_workbook(BytesIO(raw)).active['I5'].value == '装箱数'
    lines = [{'tradingCompany': 'SIMBA', 'quantity': 12, 'coefficient': 6},
             {'tradingCompany': ' 仙霸 ', 'quantity': 12, 'coefficient': 6, 'innerPack': 2}]
    ws = load_workbook(BytesIO(render(lines))).active
    assert ws['I5'].value == '内装箱' and ws['I7'].value is None and ws['J7'].value == 6
    assert ws['I8'].value == 2
    for version in [shipping_casdon.LEGACY_LAYOUT, shipping_casdon.UNIFIED_LAYOUT]:
        raw = render(lines, _cabinetLayout=version)
        old = load_workbook(BytesIO(raw)).active
        assert old['I5'].value == '装箱数' and old['W1'].value == version
        assert read_shipment_workbook(raw, 'dk')['lines'][0]['coefficient'] == 6


@pytest.mark.parametrize('house', ['仙霸', 'DK'])
def test_casdon_etd_eta_keep_explicit_midnight_distinct_from_missing_time(house):
    lines = [{'tradingCompany': house, 'contract': 'A1', 'quantity': 12}]
    for etd, eta in [
        ('2026-12-20', '2026-12-24T00:00:00'),
        ('2026-12-20T00:00:00', '2026-12-24'),
        ('2026-12-20T14:25:00', '2026-12-24T09:20:00'),
    ]:
        header = read_shipment_workbook(render(lines, etd=etd, eta=eta), 'dk')['header']
        assert (header['etd'], header['eta']) == (etd, eta)


@pytest.mark.parametrize('house, column', [('DK', 'T'), ('仙霸', 'U')])
@pytest.mark.parametrize('eta, fmt', [
    ('2026-12-24T14:25:00', 'yyyy/m/d'),
    ('2026-12-24T00:00:00', 'yyyy/m/d HH:MM'),
])
def test_casdon_eta_preserves_time_when_the_excel_format_changes(house, column, eta, fmt):
    raw = render([{'tradingCompany': house, 'contract': 'A1', 'quantity': 12}], eta=eta)
    workbook = load_workbook(BytesIO(raw))
    workbook.active[f'{column}16'].number_format = fmt
    modified = BytesIO()
    workbook.save(modified)
    assert read_shipment_workbook(modified.getvalue(), 'dk')['header']['eta'] == eta


@pytest.mark.parametrize('note', ['', '单行要求', '\n装柜拍照\n\n核对封条\n', '=1+2\n拍照'])
def test_casdon_loading_notes_keep_line_breaks_outside_the_cargo_totals(note):
    raw = render([{'contract': 'A1', 'quantity': 12, 'coefficient': 6}], photoNote=note)
    ws = load_workbook(BytesIO(raw)).active
    assert (ws['C18'].value or '') == note
    assert ws['C18'].data_type != 'f' and ws['C18'].alignment.wrap_text
    assert (ws.row_dimensions[18].height > 24) == ('\n' in note)
    assert ws['H13'].value == '=SUM(H7:H12)'
    draft = read_shipment_workbook(raw, 'dk')
    assert draft['header']['photoNote'] == note
    line, = draft['lines']
    assert line['quantity'] == 12 and line['cartons'] == 2


def test_casdon_expands_beyond_six_rows_and_preserves_overrides_and_gaps():
    rows = [{'quantity': 24, 'coefficient': 12, 'grossPerCarton': 1.25, 'cbm': .04} for _ in range(7)]
    rows[0].update(cartons=5, cartonsEdited=True, cbmOverride=0, blankAfter=True)
    rows[1].update(grossWeight=9)
    raw = render(rows, bookingNo='B01', soNo='S01', photoNote='拍照\n\n留档')
    ws = load_workbook(BytesIO(raw)).active
    assert ws['J7'].value == 5 and ws['N7'].value == 0 and ws['L9'].value == 9
    assert ws['A8'].value is None and ws['A14'].value == 7
    assert ws['L15'].value == '=SUM(L7:L14)'
    assert ws['C17'].value == 'S01' and ws['F17'].value == 'B01'
    assert ws['C20'].value == '拍照\n\n留档' and ws.row_dimensions[20].height > 24
    assert '$A$1:$W$22' in str(ws.print_area)
    cached = load_workbook(BytesIO(raw), data_only=True).active
    assert cached['L15'].value == 30 and cached['N15'].value == pytest.approx(.24)
    imported = read_shipment_workbook(raw, 'dk')['lines']
    assert len(imported) == 7 and imported[0]['blankAfter'] and imported[0]['cartonsEdited']
    assert imported[0]['cbmOverride'] == 0
    assert 'cbmOverride' not in imported[1]


def test_casdon_does_not_copy_sample_data_or_change_legacy_files():
    current = {'_cabinetLayout': shipping_casdon.LAYOUT, 'filenameOverride': '自定'}
    assert shipping_loading._sheet_filename(current, []) == '自定.xlsx'
    assert shipping_loading._sheet_filename({'filenameOverride': '自定'}, []) == '自定.xls'
    assert shipping_loading.render_xls({'header': {}, 'lines': []}).startswith(bytes.fromhex('d0cf11e0'))
    ws = load_workbook(BytesIO(render([{'quantity': 1}]))).active
    for address in ('A1', 'B7', 'C7', 'D7', 'E7', 'V7', 'C15', 'F15', 'C16', 'H16', 'E26'):
        assert ws[address].value is None
    assert ws['A20'].value == '制表人:' and ws['H20'].value == '仓库负责人：'


def test_schedule_fields_are_distinct_from_header_and_binary_rounding_is_preserved(monkeypatch):
    task = ShippingTask(factory_id='huaxing', so_number='BOOK', customer='买方', destination_country='美国',
                        items_json=json.dumps([{
                            'customer': '分部', 'country': '加拿大', 'product_code': '001', 'declare_code': 'A/002',
                            'quantity': 45, 'cartons': 15, 'gross_weight': 61.49999999999999,
                        }]))
    db = Mock()
    db.scalar.return_value = task
    monkeypatch.setattr(shipping_loading, 'authorize', Mock())
    monkeypatch.setattr(shipping_loading, 'task_fields', lambda *_: {
        'so_number': 'BOOK', 'container_so': 'CONT', 'to_port': 'LOS ANGELES', 'destination': 'CINCINNATI',
    })
    monkeypatch.setattr(shipping_loading, 'draft_task', lambda _, t, fields: t)
    draft = shipping_loading.draft(db, Mock(), 'huaxing', 'x', mail_source=True)
    assert draft['header']['destination'] == 'CINCINNATI'
    draft['lines'][0].update(grossPerCarton=4.1, grossWeight=None)
    raw = render(draft['lines'], **draft['header'])
    ws = load_workbook(BytesIO(raw)).active
    assert ws['C15'].value == 'CONT' and ws['F15'].value == 'BOOK'
    assert ws.max_row == 20
    assert read_shipment_workbook(raw, 'dk')['header']['dischargePort'] == 'LOS ANGELES'
    assert ws['E7'].value == '001' and ws['F7'].value == 'A/002'
    assert ws['B7'].value == '分部' and ws['O7'].value == '加拿大'
    assert ws['L7'].value == 61
    assert load_workbook(BytesIO(raw), data_only=True).active['L13'].value == 61

    item, = json.loads(task.items_json)
    task.items_json = json.dumps([{**item, 'trading_house': '甲行'}])
    revised = shipping_loading.draft(db, Mock(), 'huaxing', 'x', mail_source=True)
    assert revised['header']['tradingCompany'] == revised['lines'][0]['tradingCompany'] == '甲行'
    task.items_json = json.dumps([{**item, 'trading_house': name} for name in ('甲行', '乙行')])
    mixed = shipping_loading.draft(db, Mock(), 'huaxing', 'x', mail_source=True)
    assert mixed['header']['tradingCompany'] == ''
    assert [line['tradingCompany'] for line in mixed['lines']] == ['甲行', '乙行']


def test_unified_customer_uses_the_trading_house_and_preserves_legacy_downloads():
    header = {'tradingCompany': '彩星', 'customer': '邮件抬头', 'endCustomer': '旧最终客户'}
    lines = [{'tradingCompany': '彩星', 'customer': '旧客名', 'quantity': 10},
             {'tradingCompany': '逐行洋行', 'customer': '旧客名', 'quantity': 20},
             {'tradingCompany': '', 'customer': '不应恢复', 'quantity': 1}]
    raw = render(lines, **header)
    ws = load_workbook(BytesIO(raw)).active
    assert [ws[cell].value for cell in ('B7', 'B8', 'B9')] == ['彩星', '逐行洋行', None]
    assert ws.max_row == 20
    assert ws['AB8'].value == ws['B8'].value
    ws['B8'] = '表内修改'
    modified = BytesIO()
    ws.parent.save(modified)
    draft = read_shipment_workbook(modified.getvalue(), 'dk')
    assert draft['header']['tradingCompany'] == '彩星'
    assert [row['tradingCompany'] for row in draft['lines']] == ['彩星', '表内修改', '']
    legacy = render(lines, **header, _cabinetLayout=shipping_casdon.LEGACY_LAYOUT)
    old = load_workbook(BytesIO(legacy)).active
    assert (old['B7'].value, old['E26'].value) == ('旧客名', '旧最终客户')
    assert read_shipment_workbook(legacy, 'dk')['lines'][1]['tradingCompany'] == '逐行洋行'


@pytest.mark.parametrize('house,country,brand,note,extra', [
    ('DK', 'O', 'V', 'W', 'X'), ('仙霸', 'P', 'W', 'X', 'Y'),
])
def test_selected_cabinet_merges_preserve_group_boundaries_spacers_and_reimport(house, country, brand, note, extra):
    lines = []
    for index in range(11):
        dest = '丹麦' if index < 3 else '中国' if index < 7 else '加拿大'
        remark = '送华兴' if index < 4 else '送华康' if index < 8 else '送华登'
        groups = {'country': dest, 'remark': remark}
        if index < 7:
            groups['contract'] = 'A' if index < 3 else 'B'
        lines.append(dict(contract='00023', country=dest, cabinetRemark=remark, sharedCells=groups,
                          filingCode=f'00{index}', blankAfter=index in (7, 9), brand='测试品牌',
                          tradingCompany=house if index == 0 else 'DK', quantity=10, coefficient=5))
    header = dict(_cabinetLayout=shipping_casdon.LAYOUT, shipper='单据发货商', remark='旧表头汇总',
                  destination='目的地', photoNote='装柜前拍照')
    raw = shipping_loading.render_xls({'factory_id': 'huaxing', 'header': header, 'lines': lines})
    ws = load_workbook(BytesIO(raw), data_only=True).active
    assert ws['A1'].value == '华兴（河源）玩具制品有限公司'
    assert ws['A3'].value == '发货商: 单据发货商'
    assert not any(cell.value in ('备注', '旧表头汇总') for cell in ws[3])
    assert ws[brand+'5'].value == '品牌' and ws[note+'5'].value == '备注'
    assert not ws.column_dimensions[note].hidden and ws.column_dimensions[extra].hidden
    assert f'$A$1:${note}$27' in str(ws.print_area)
    merges = {str(area) for area in ws.merged_cells.ranges}
    assert {f'A1:{note}1', f'{note}5:{note}6', 'C7:C9', 'C10:C13',
            f'{country}7:{country}9', f'{country}10:{country}13', f'{country}14:{country}19',
            f'{note}7:{note}10', f'{note}11:{note}14', f'{note}16:{note}19'} <= merges
    assert all(ws[f'C{r}'].value == '00023' for r in (7, 10, 14, 16, 17, 19))
    assert [ws[note+str(r)].value for r in (7, 11, 16)] == ['送华兴', '送华康', '送华登']
    assert ws['A15'].value is None and ws['A18'].value is None and ws['H20'].value == 110
    draft = read_shipment_workbook(raw, 'dk')
    assert draft['header']['shipper'] == '单据发货商' and draft['header']['remark'] == ''
    assert draft['header']['destination'] == '目的地' and draft['header']['photoNote'] == '装柜前拍照'
    for key in ('contract', 'country', 'cabinetRemark', 'filingCode', 'blankAfter'):
        assert [item[key] for item in draft['lines']] == [item[key] for item in lines]
    again = load_workbook(BytesIO(render(draft['lines'], **draft['header']))).active
    assert {str(area) for area in again.merged_cells.ranges} == merges


def test_only_explicit_merges_are_exported_and_edited_workbook_ranges_are_authoritative():
    lines = [dict(contract='001', country=country, cabinetRemark='=保留原文', quantity=1,
                  sharedCells={'contract': 'a', 'country': 'b'}) for country in ['中国', '日本']]
    ws = load_workbook(BytesIO(render(lines))).active
    assert 'C7:C8' in ws.merged_cells and 'O7:O8' not in ws.merged_cells
    assert ws['O8'].value == '日本'
    assert 'W7:W8' not in ws.merged_cells and ws['W8'].data_type == 's'
    ws.unmerge_cells('C7:C8')
    ws['C8'] = '002'
    ws.merge_cells('W7:W8')
    out = BytesIO()
    ws.parent.save(out)
    first, second = read_shipment_workbook(out.getvalue(), 'dk')['lines']
    assert [first['contract'], second['contract']] == ['001', '002']
    assert first['sharedCells'] == second['sharedCells'] and set(first['sharedCells']) == {'remark'}
    assert second['cabinetRemark'] == '=保留原文'


@pytest.mark.parametrize('house,note,heading', [('DK', 'W', '备\n注'), ('仙霸', 'X', '交接备注')])
def test_edited_remark_heading_keeps_visible_and_hidden_fields(house, note, heading):
    lines = [dict(tradingCompany=house, contract='012', country='丹麦', cabinetRemark='核对',
                  quantity=4, category='塑胶', sharedCells=dict(contract='a', country='b', remark='c'))] * 2
    sheet = load_workbook(BytesIO(render(lines, number='D010'))).active
    sheet[note+'5'] = heading
    out = BytesIO()
    sheet.parent.save(out)
    restored = read_shipment_workbook(out.getvalue(), 'dk')
    assert restored['header']['number'] == 'D010'
    second = restored['lines'][1]
    assert [second[key] for key in ('contract', 'country', 'cabinetRemark', 'category')] == ['012', '丹麦', '核对', '塑胶']
    assert set(second['sharedCells']) == {'contract', 'country', 'remark'}
    sheet.unmerge_cells(f'A1:{note}1')
    sheet[note+'1'] = shipping_casdon.LAYOUT
    out = BytesIO()
    sheet.parent.save(out)
    with pytest.raises(HTTPException, match='版本与备注列位置不符'):
        read_shipment_workbook(out.getvalue(), 'dk')


def test_import_merges_ending_in_a_spacer_excludes_the_next_order():
    raw = render([{'contract': '001', 'quantity': 1}, {'contract': '001', 'quantity': 2, 'blankAfter': True},
                  {'contract': '002', 'quantity': 3}])
    sheet = load_workbook(BytesIO(raw)).active
    sheet.merge_cells('C7:C9')
    out = BytesIO()
    sheet.parent.save(out)
    lines = read_shipment_workbook(out.getvalue(), 'dk')['lines']
    assert [line['contract'] for line in lines] == ['001', '001', '002']
    assert lines[1]['blankAfter'] and 'sharedCells' not in lines[2]
    saved = load_workbook(BytesIO(render(lines))).active
    assert 'C7:C8' in saved.merged_cells and 'C9' not in saved.merged_cells


def test_v3_preserves_old_downloads_but_renders_existing_editor_groups_and_whole_notes():
    lines = [{'tradingCompany': '仙霸', 'contract': '01', 'quantity': 2} for _ in range(2)]
    header = {'_cabinetLayout': shipping_casdon.INNER_LAYOUT, 'shipper': '原发货商', 'remark': '整柜备注',
              'originPort': '蛇口', 'terminal': '盐田国际码头'}
    old = shipping_loading.render_xls({'factory_id': 'huaxing', 'header': header, 'lines': lines})
    previous = load_workbook(BytesIO(old)).active
    assert previous['C14'].value == '盐田国际码头' and previous['E24'].value == '蛇口'
    assert previous['G3'].font.sz == 10 and previous['G3'].font.color is None
    assert previous['A3'].font.sz == 10 and not previous['A3'].font.bold
    assert [previous[key].value for key in ('A1', 'I5', 'T3', 'X1')] == [
        '原发货商', '内装箱', '整柜备注', shipping_casdon.INNER_LAYOUT]
    assert read_shipment_workbook(old, 'dk')['header']['remark'] == '整柜备注'
    for line in lines:
        line['sharedCells'] = {'contract': 'g'}
    upgraded = shipping_loading.render_xls({'factory_id': 'huaxing', 'header': header, 'lines': lines})
    ws = load_workbook(BytesIO(upgraded)).active
    assert ws['C14'].value == '蛇口' and ws.max_row == 20
    assert ws['G3'].font.sz == 14 and ws['G3'].font.color.rgb == 'FFFF0000'
    assert ws['A1'].value == '华兴（河源）玩具制品有限公司'
    assert 'C7:C8' in ws.merged_cells and 'X7:X8' in ws.merged_cells and ws['X7'].value == '整柜备注'
    assert header['_cabinetLayout'] == shipping_casdon.INNER_LAYOUT


@pytest.mark.parametrize('pickup', [False, True])
def test_cancelled_consolidation_is_omitted_from_the_document_and_restored_on_confirm(pickup):
    lines = [{'tradingCompany': 'DK', 'quantity': 12}]
    base = {'number': 'D155', 'consolidation': '同柜A', 'originPort': '盐田', 'soNo': 'SO001', 'customerPickup': pickup}
    normal = render(lines, **base)
    sheet = load_workbook(BytesIO(normal)).active
    assert sheet['H14'].value == '拼柜：' and sheet['J14'].value == '同柜A'
    assert sheet['H14'].font.b and sheet['J14'].font.b
    assert read_shipment_workbook(normal, 'dk')['header']['includeConsolidation'] is True

    cancelled = render(lines, **{**base, 'includeConsolidation': False})
    sheet = load_workbook(BytesIO(cancelled)).active
    assert sheet['H14'].value is None and sheet['J14'].value is None
    assert not any(cell.value in ('拼柜：', '同柜A') for row in sheet for cell in row)
    assert not sheet['H14'].font.b and not sheet['J14'].font.b
    assert sheet['C14'].value == '盐田' and sheet['C15'].value == 'SO001'
    restored = read_shipment_workbook(cancelled, 'dk')['header']
    assert restored['includeConsolidation'] is False and restored['consolidation'] == ''

    confirmed = render(lines, **{**restored, 'consolidation': '同柜A', 'includeConsolidation': True})
    sheet = load_workbook(BytesIO(confirmed)).active
    assert sheet['H14'].value == '拼柜：' and sheet['J14'].value == '同柜A'
