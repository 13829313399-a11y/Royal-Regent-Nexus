"""Goliath truck sheet contract, including data reused outside the printed grid."""
from datetime import date
from io import BytesIO

import pytest
from fastapi import HTTPException
from openpyxl import load_workbook

from app.services import file_open, shipping_bulk_truck, shipping_goliath
from app.services.shipping_sheet_numbers import shipment_line_cbm
from app.services.shipping_workbook_import import read_shipment_workbook


def export(lines, **header):
    return shipping_bulk_truck.render_bulk_xlsx({
        'factory_id': 'huadeng',
        'header': shipping_goliath.stamp({
            'shipper': '测试发货商', 'vehicle': 'D201', 'originPort': '蛇口', 'truckType': '5T',
            'transport': '测试运输', 'plate': '粤TEST', 'sheetDate': '2026-12-28', 'tradeTerm': 'FOB',
            'preparedDate': '2026-12-22', 'warehouseNo': '17', 'sharedTruck': '同车配送',
            'warehouseAddress': '测试地址', 'warehouseManager': '负责人', 'loadingNote': '拍照',
            'consolidator': '派车公司', 'fromName': '制表员', 'remark': '优先', 'tableName': '测试车表',
            'toNames': ['收件人甲', '收件人乙'], **header,
        }),
        'lines': lines,
    })


@pytest.mark.parametrize('pickup, house', [(False, 'Goliath'), (True, '仙霸')])
def test_truck_optional_terminal_detail(pickup, house):
    detail = 'MCT（海星港口），位于深圳蛇口'
    for show in (False, True):
        raw = export([dict(tradingHouse=house, quantity=12, innerPack=4)], customerPickup=pickup,
                     originPortDetail=detail, useDetailedAddress=show)
        assert load_workbook(BytesIO(raw)).active['C19'].value == (detail if show else '测试地址')
        header = read_shipment_workbook(raw, 'truck')['header']
        assert header['originPort'] == '蛇口' and header['warehouseAddress'] == '测试地址'
        assert bool(header.get('useDetailedAddress')) == show
        if show:
            assert header['originPortDetail'] == detail


@pytest.mark.parametrize('pickup, house', [(False, 'Goliath'), (True, '仙霸')])
def test_truck_consolidation_switch_preserves_so_and_round_trips(pickup, house):
    lines = [dict(tradingHouse=house, quantity=6, blankAfter=i == 1) for i in range(10)]
    header = dict(customerPickup=pickup, sharedTruck='同柜配送', mailSoNumbers=['SO001'])
    for show in (False, True):
        content = export(lines, **header, includeConsolidation=show)
        sheet = load_workbook(BytesIO(content), data_only=True).active
        assert sheet['G18'].value == '合计' and sheet['H18'].value == 60
        assert sheet['C19'].value == 'SO001' and sheet['C20'].value == '17号仓'
        assert (sheet['G19'].value, sheet['H19'].value) == (('拼柜：', '同柜配送') if show else (None, None))
        if not show:
            assert not any(cell.value in ('拼柜：', '拼车：', '同柜配送') for row in sheet for cell in row)
        preview, = file_open.workbook_preview('车单.xlsx', content)
        assert [cell['v'] for cell in preview['cells'][18][6:8]] == (['拼柜：', '同柜配送'] if show else ['', ''])
        restored = read_shipment_workbook(content, 'truck')['header']
        assert restored['includeConsolidation'] is show
        assert restored['sharedTruck'] == ('同柜配送' if show else '')


def test_existing_truck_workbook_with_old_caption_still_imports_its_value():
    header = {'_truckLayout': shipping_goliath.LAYOUT, 'sharedTruck': '旧车单内容'}
    content = shipping_goliath.render(header, [{'quantity': 6, 'tradingHouse': 'Test'}], 'huaxing')
    assert load_workbook(BytesIO(content)).active['G17'].value == '拼车：'
    restored = read_shipment_workbook(content, 'truck')['header']
    assert restored['includeConsolidation'] is True and restored['sharedTruck'] == '旧车单内容'


@pytest.mark.parametrize('pickup, house, pack, cbm', [
    (True, 'FLEXPORT888', 'I', 'N'), (False, 'Goliath', 'I', 'N'), (True, '仙霸', 'J', 'O'),
])
def test_center_packing_and_volume_in_truck_sheet_and_preview(pickup, house, pack, cbm):
    line = dict(tradingHouse=house, quantity=1190, coefficient=70, cartons=17, cbmOverride=0.01)
    raw = export([dict(line, blankAfter=True)] + [line] * 9, customerPickup=pickup)
    sheet = load_workbook(BytesIO(raw)).active
    preview, = file_open.workbook_preview('车单.xlsx', raw)
    for address in (pack+'7', cbm+'7', pack+'17', cbm+'17', cbm+'18'):
        cell = sheet[address]
        assert cell.alignment.horizontal == cell.alignment.vertical == 'center'
        shown = preview['cells'][cell.row - 1][cell.column - 1]
        assert (shown['align'], shown['valign']) == ('center', 'middle')
    assert sheet[pack+'7'].value == 70 and sheet[cbm+'7'].value == 0.01
    assert sheet[cbm+'18'].value == f'=SUM({cbm}7:{cbm}17)'
    assert sheet['H7'].alignment.horizontal == 'left'


@pytest.mark.parametrize('pickup, house, last', [(False, 'Goliath', 'X'), (True, '仙霸', 'Y')])
def test_multiple_loading_requirements_wrap_and_round_trip_without_extra_cargo(pickup, house, last):
    lines = [dict(tradingHouse=house, quantity=6, blankAfter=i == 1) for i in range(10)]
    content = export(lines, customerPickup=pickup, loadingNote='=核对箱数\r\n先装大箱\n拍照留档')
    sheet = load_workbook(BytesIO(content), data_only=True).active
    expected = '=核对箱数\n先装大箱\n拍照留档'
    assert sheet['G18'].value == '合计' and sheet['H18'].value == 60
    assert f'C22:{last}22' in sheet.merged_cells and sheet.row_dimensions[22].height >= 63
    cell = sheet['C22']
    assert cell.value == expected and cell.data_type == 's' and cell.alignment.wrap_text
    assert cell.font.bold and cell.font.color.rgb == 'FFFF0000' and sheet['C24'].value == '制表员'
    preview, = file_open.workbook_preview('车单.xlsx', content)
    assert preview['cells'][21][2]['v'] == expected and preview['cells'][21][2]['wrap']
    draft = read_shipment_workbook(content, 'truck')
    assert draft['header']['loadingNote'] == expected and len(draft['lines']) == 10
    assert draft['header']['fromName'] == '制表员'


@pytest.mark.parametrize('pickup, house, column', [(False, '彩星', 'W'), (True, '仙霸', 'Y')])
def test_mail_only_footer_and_plain_address_survive_preview_and_workbook_import(pickup, house, column):
    lines = [dict(tradingHouse=house, quantity=1, so=f'SCHEDULE-{i}', mailSo=number)
             for i, number in enumerate(['', 'DO26-3221', 'do26-3221', 'ABC/001'])]
    raw = export(lines, customerPickup=pickup, bookingNo='OTHER', warehouseAddress='盐田',
                 mailSoNumbers=[' 001234 ', '001234', ''])
    expected = '001234\nDO26-3221\nABC/001'
    ws = load_workbook(BytesIO(raw)).active
    assert ws['C17'].value == expected and ws['C17'].alignment.wrap_text
    assert ws.row_dimensions[17].height >= 63 and ws['H17'].value == '同车配送'
    assert ws['A19'].value == '交仓地址：' and ws['C19'].value == '盐田'
    assert [ws[f'{column}{7+i}'].value for i in range(4)] == [row['so'] for row in lines]
    preview, = file_open.workbook_preview('车单.xlsx', raw)
    assert preview['cells'][16][2]['v'] == expected and preview['cells'][18][2]['v'] == '盐田'
    restored = read_shipment_workbook(raw, 'truck')
    assert restored['header']['mailSoNumbers'] == expected.splitlines()
    assert restored['header']['bookingNo'] == 'OTHER' and restored['header']['warehouseAddress'] == '盐田'
    copy = load_workbook(BytesIO(shipping_bulk_truck.render_bulk_xlsx(restored))).active
    assert copy['C17'].value == expected and copy['C19'].value == '盐田'


def test_original_geometry_fields_and_preview():
    content = export([{
        'tradingHouse': '测试客名', 'contract': 'C01', 'po': '00001', 'filingCode': '015.001',
        'declareCode': 'A.012', 'name': '=B12', 'quantity': 24, 'coefficient': 6, 'cartons': 4,
        'boards': '2', 'grossPerCarton': 1.625, 'netPerCarton': 1, 'country': '德国', 'brand': 'BR', 'so': 'SO1',
        'cartonDimensions': {'cartonLength': 30.0125, 'cartonWidth': 20, 'cartonHeight': 10},
    }], mailSoNumbers=['SO1'])
    assert content.startswith(b'PK')
    ws = load_workbook(BytesIO(content)).active
    assert ws.title == '测试车表' and ws.print_area.endswith('$A$1:$X$22')
    assert ws.page_setup.orientation == 'landscape' and ws.page_setup.fitToWidth == 1
    assert ws.sheet_properties.pageSetUpPr.fitToPage and ws.page_setup.fitToHeight == 0
    assert ws.column_dimensions['C'].width == 16.125 and ws.row_dimensions[7].height == 32.5
    assert ws.column_dimensions['Y'].hidden and not ws.column_dimensions['X'].hidden
    assert ws['R3'].value is None and ws['S3'].value is None and 'S3:V3' not in ws.merged_cells
    assert ws['X7'].alignment.wrap_text and ws['X7'].border.right.style == 'thin'
    for area in ('A1:X1', 'A2:X2', 'S4:U4', 'A5:A6', 'P5:R5', 'C19:X19', 'T22:X22'):
        assert area in ws.merged_cells
    assert ws['G3'].font.name == '微软雅黑' and ws['G3'].font.bold and ws['G3'].font.sz == 14
    assert ws['G3'].font.color.rgb == ws['H16'].font.color.rgb == 'FFFF0000'
    assert ws['B7'].fill.fgColor.rgb == ws['K5'].fill.fgColor.rgb == ws['C18'].fill.fgColor.rgb == 'FFFFFF00'
    assert ws['B8'].fill.fill_type is None and ws['G7'].data_type == 's'
    expected = {
        'A1': '华登（河源）玩具制品有限公司', 'A2': '成品出货单', 'A3': '发货商: 测试发货商',
        'G3': '车头注明： 蛇D201车', 'M3': '5T', 'X6': '备注', 'X7': '优先', 'G4': '车牌:粤TEST',
        'I4': '运输公司：测试运输', 'N4': '成交方式:FOB', 'W6': 'SO', 'A7': 1, 'B7': '测试客名',
        'C7': 'C01', 'D7': '00001', 'E7': '015.001', 'F7': 'A.012', 'G7': '=B12', 'H7': 24,
        'I7': 6, 'O7': '德国', 'P7': 30.0125, 'V7': 'BR', 'W7': 'SO1', 'G16': '合计',
        'C17': 'SO1', 'H17': '同车配送', 'C18': '17号仓', 'C19': '测试地址', 'C20': '拍照',
        'C22': '制表员', 'J22': '负责人',
    }
    for key, value in expected.items():
        assert ws[key].value == value, key
    assert ws['S4'].value.date() == date(2026, 12, 28) and ws['T22'].value.date() == date(2026, 12, 22)
    assert 'H7/I7' in ws['J7'].value and 'J7*S7' in ws['L7'].value and 'J7*T7' in ws['M7'].value
    assert 'P7*Q7*R7/1000000*J7' in ws['N7'].value and '*35.34' in ws['U7'].value
    for col in 'HJKLMN':
        assert ws[f'{col}16'].value == f'=SUM({col}7:{col}15)'
    values = load_workbook(BytesIO(content), data_only=True).active
    assert [values[f'{c}16'].value for c in 'HJKLM'] == [24, 4, 2, 7, 4]
    assert values['N16'].value == pytest.approx(4 * 30.0125 * 20 * 10 / 1e6)
    preview, = file_open.workbook_preview('车单.xlsx', content)
    assert (preview['totalRows'], preview['totalColumns']) == (22, 24)
    assert preview['cells'][5][23]['v'] == '备注' and preview['cells'][6][23]['v'] == '优先'
    assert preview['cells'][2][6]['color'] == '#ff0000' and preview['cells'][6][22]['v'] == 'SO1'
    assert preview['cells'][15][11]['v'] == '7'
    with pytest.raises(HTTPException, match='Casdon'):
        read_shipment_workbook(content, 'dk')


@pytest.mark.parametrize('simba', [False, True])
def test_pickup_header_print_and_restore_individual_notes(simba):
    base = dict(tradingHouse='仙霸' if simba else 'Goliath', innerPack=3, quantity=24, coefficient=6,
                cartons=4, country='美国', so='SO1', remark='先装', sharedCells={'so': 's', 'remark': 'r'})
    raw = export([dict(base, blankAfter=True), base, dict(base, so='SO2', remark='后装', sharedCells={})],
                 customerPickup=True, originPort='盐田', vehicle='D180', truckType='10T', remark='')
    ws = load_workbook(BytesIO(raw)).active
    assert ws['A1'].value == '华登（河源）玩具制品有限公司' and ws['A3'].value == '发货商: 测试发货商'
    assert ws['F3'].value == '客上车出货如下：' and 'F3:G3' in ws.merged_cells
    assert ws['F3'].font.sz == 14 and ws['F3'].font.bold and ws['F3'].font.color.rgb == 'FFFF0000'
    assert ws['F3'].alignment.horizontal == 'center'
    assert ws['K3' if simba else 'J3'].value == '车头注明： 盐D180车'
    assert ws['P3' if simba else 'O3'].value == '车型：' and ws['Q3' if simba else 'P3'].value == '10T'
    for address in ('K3', 'P3', 'Q3') if simba else ('J3', 'O3', 'P3'):
        assert ws[address].alignment.horizontal == ws[address].alignment.vertical == 'center'
    assert not any(ws[c+'3'].value for c in ('ST' if simba else 'RS'))
    assert ws.row_dimensions[3].height == 20
    notes, so = 'XY' if simba else 'WX'
    assert [ws[notes+'5'].value, ws[so+'5'].value] == ['备注', 'SO']
    assert [ws[notes+'7'].value, ws[so+'7'].value] == ['先装', 'SO1']
    assert [ws[notes+'10'].value, ws[so+'10'].value] == ['后装', 'SO2']
    assert ws[notes+'7'].font.bold and ws[notes+'7'].font.color.rgb == 'FFFF0000'
    assert ws.print_area.endswith(f'$A$1:${so}$22')
    assert ws['B5'].value == '客名' and ws['I7'].value == (3 if simba else 6)
    assert ws['C17'].value is None and ws.column_dimensions['Z' if simba else 'Y'].hidden
    for col in (notes, so):
        assert not ws.column_dimensions[col].hidden
        assert f'{col}5:{col}6' in ws.merged_cells and f'{col}7:{col}9' in ws.merged_cells
    preview, = file_open.workbook_preview('车单.xlsx', raw)
    assert preview['totalColumns'] == 24 + simba
    assert preview['cells'][2][5]['color'] == '#ff0000'
    assert [preview['cells'][6][i + simba]['v'] for i in (22, 23)] == ['先装', 'SO1']
    for i in (9, 14, 15):
        cell = preview['cells'][2][i + simba]
        assert (cell['align'], cell['valign']) == ('center', 'middle')
    assert preview['cells'][15][7]['v'] == '72' and preview['cells'][15][9 + simba]['v'] == '12'
    draft = read_shipment_workbook(raw, 'truck')
    assert draft['header']['customerPickup'] is True
    assert draft['header']['vehicle'] == 'D180' and draft['header']['truckType'] == '10T'
    first, second, third = draft['lines']
    assert first['blankAfter'] and first['sharedCells'] == second['sharedCells']
    assert [first['remark'], second['remark'], third['remark']] == ['先装', '先装', '后装']
    assert [first['so'], second['so'], third['so']] == ['SO1', 'SO1', 'SO2']
    draft['header']['customerPickup'] = False
    normal = load_workbook(BytesIO(shipping_bulk_truck.render_bulk_xlsx(draft))).active
    assert normal['G3'].value == '车头注明： 盐D180车' and normal['F3'].value is None
    notes = 'Y' if simba else 'X'
    assert normal[f'{notes}6'].value == '备注' and not normal.column_dimensions[notes].hidden
    assert normal[f'{notes}7'].value == '先装' and normal[f'{notes}10'].value == '后装'


@pytest.mark.parametrize('old_pickup', [False, True])
def test_pickup_import_tracks_distinct_merged_ranges_in_both_column_orders(old_pickup):
    lines = [
        dict(so='001', remark='先装', sharedCells={'remark': 'r'}),
        dict(so='002', remark='先装', sharedCells={'remark': 'r', 'so': 's'}),
        dict(so='002', remark='后装', sharedCells={'so': 's'}),
    ]
    wb = load_workbook(BytesIO(export(lines, customerPickup=not old_pickup, remark='')))
    sheet = wb.active
    if old_pickup:
        # Previous pickup exports used the normal column order and a boolean marker.
        sheet['AD1'], sheet['F3'], sheet['J3'], sheet['P3'] = True, '客上车出货如下：', '车头注明： 蛇D201车', '5T'
        sheet['S3'] = '第1-2行：先装\n第3行：后装'
        sheet.column_dimensions['X'].hidden = True
    note, so = 'XW' if old_pickup else 'WX'
    assert f'{note}7:{note}8' in sheet.merged_cells and f'{so}8:{so}9' in sheet.merged_cells
    sheet[note+'7'] = '改为先装'
    sheet[note+'9'] = None
    raw = BytesIO()
    wb.save(raw)
    restored = read_shipment_workbook(raw.getvalue(), 'truck')
    assert restored['header']['customerPickup'] and restored['header']['truckType'] == '5T'
    a, b, c = restored['lines']
    assert [a['remark'], b['remark'], c['remark']] == ['改为先装', '改为先装', '']
    assert [a['so'], b['so'], c['so']] == ['001', '002', '002']
    assert a['sharedCells']['remark'] == b['sharedCells']['remark']
    assert b['sharedCells']['so'] == c['sharedCells']['so']


def test_pickup_wraps_long_notes_in_place_without_header_or_footer_summary():
    lines = [dict(tradingHouse='仙霸', filingCode=f'P{i}', remark=f'仓{i}') for i in range(1, 22)]
    lines[-1]['remark'] = '核对' * 100
    raw = export(lines, customerPickup=True, remark='')
    ws = load_workbook(BytesIO(raw)).active
    assert ws['T3'].value is None and ws['X7'].value == '仓1'
    assert ws['X27'].value == lines[-1]['remark'] and ws['X27'].alignment.wrap_text
    assert 32.5 < ws.row_dimensions[27].height <= 409
    assert ws['G28'].value == '合计' and ws.max_row == 34
    assert ws.print_area.endswith('$A$1:$Y$34')
    restored = read_shipment_workbook(raw, 'truck')
    assert [row['remark'] for row in restored['lines']] == [row['remark'] for row in lines]


def test_pickup_first_row_preserves_single_note_and_exception_without_creating_formulas():
    for note in ('', '=1+2'):
        raw = export([dict(filingCode='T01', remark=note)], customerPickup=True, remark='', exceptionNote='查验')
        first = load_workbook(BytesIO(raw)).active['W7']
        assert first.value == ('=1+2 / 查验' if note else '查验') and first.data_type == 's'
        restored = read_shipment_workbook(raw, 'truck')
        assert restored['lines'][0]['remark'] == note and restored['header']['exceptionNote'] == '查验'
    plain = load_workbook(BytesIO(export([dict(filingCode='T02')], customerPickup='false'))).active
    assert plain['F3'].value is None and plain['X6'].value == '备注'


def test_simba_column_moves_formulas_and_merged_cells_without_changing_totals():
    base = dict(quantity=24, coefficient=6, cartons=4, boards='2', grossWeight=8, netWeight=4,
                grossPerCarton=2, netPerCarton=1, country='德国', so='0001', remark='同车',
                sharedCells={'country': 'C', 'so': 'S', 'remark': 'R'}, shippingNote='周四',
                cartonDimensions={'cartonLength': 50, 'cartonWidth': 20, 'cartonHeight': 10})
    raw = export([
        dict(base, tradingHouse='仙霸', innerPack=3, blankAfter=True),
        dict(base, tradingHouse='彩星', innerPack=12, brand='SIMBA', cbmOverride=0),
        dict(base, tradingHouse='Simba Dickie Toys HK Ltd.', innerPack=2),
    ], remark='', exceptionNote='核对')
    sheet = load_workbook(BytesIO(raw)).active
    assert [sheet[f'{c}5'].value for c in 'HIJK'] == ['数量', '内装箱', '装箱数', '箱数']
    assert sheet['Z1'].value == shipping_goliath.LAYOUT and sheet.column_dimensions['Z'].hidden
    assert sheet.print_area.endswith('$A$1:$Y$22')
    assert {'I5:I6', 'Q5:S5', 'P7:P10', 'X7:X10', 'Y7:Y10', 'U22:Y22'} <= set(map(str, sheet.merged_cells.ranges))
    assert [sheet[f'I{r}'].value for r in (7, 8, 9, 10, 16)] == [3, None, None, 2, None]
    assert 'ROUND(H7/J7,0)' in sheet['K7'].value
    assert 'K7*T7' in sheet['M7'].value and 'K7*U7' in sheet['N7'].value
    assert 'Q7*R7*S7' in sheet['V7'].value and 'K7' in sheet['O7'].value
    values = load_workbook(BytesIO(raw), data_only=True).active
    assert [values[f'{c}16'].value for c in 'HKLMN'] == [72, 12, 6, 24, 12]
    assert values['O16'].value == pytest.approx(0.08)
    preview, = file_open.workbook_preview('车单.xlsx', raw)
    assert preview['totalColumns'] == 25 and preview['cells'][6][8]['v'] == '3'
    assert [preview['cells'][6][i]['rs'] for i in (15, 23, 24)] == [4, 4, 4]
    restored = read_shipment_workbook(raw, 'truck')
    first, other, last = restored['lines']
    assert first['innerPack'] == 3 and first['blankAfter'] and first['shippingNote'] == '周四'
    assert 'innerPack' not in other and other['cbmOverride'] == 0
    assert last['innerPack'] == 2 and last['coefficient'] == 6
    assert first['sharedCells'] == last['sharedCells'] and last['remark'] == '同车'
    assert restored['header']['warehouseManager'] == '负责人'
    assert restored['header']['preparedDate'] == '2026-12-22'
    assert restored['header']['sheetDate'] == '2026-12-28'
    assert restored['header']['transport'] == '测试运输' and restored['header']['exceptionNote'] == '核对'


def test_simba_depends_on_line_house_and_preserves_old_truck_layout():
    other = export([dict(tradingHouse='SIMBAX', brand='仙霸', innerPack=99),
                    dict(tradingHouse='', filingCode='02', innerPack=3)], tradingHouse='仙霸')
    ws = load_workbook(BytesIO(other)).active
    assert ws['I5'].value == '装箱数' and ws['B8'].value is None
    assert read_shipment_workbook(other, 'truck')['lines'][1]['tradingHouse'] == ''
    raw = shipping_bulk_truck.render_bulk_xlsx({
        'factory_id': 'huaxing', 'header': {'_truckLayout': 'goliath-d180-v2'},
        'lines': [dict(tradingHouse='仙霸', coefficient=12, quantity=24, cartons=2, remark='旧单')],
    })
    sheet = load_workbook(BytesIO(raw)).active
    assert sheet['I5'].value == '装箱数' and sheet['I7'].value == 12 and sheet['X7'].value == '旧单'
    restored = read_shipment_workbook(raw, 'truck')
    assert restored['lines'][0]['coefficient'] == 12
    new = load_workbook(BytesIO(shipping_bulk_truck.render_bulk_xlsx(restored))).active
    assert new['I5'].value == '内装箱' and new['I7'].value is None and new['J7'].value == 12


def test_selected_truck_groups_round_trip_with_spacers_and_exception():
    lines = [
        dict(country='德国', so='001' if index < 3 else '002', remark='同车', quantity=index + 1,
             blankAfter=index in (0, 3), filingCode=f'00{index}',
             sharedCells={'country': 'c1' if index < 2 else 'c2', 'remark': 'r',
                          **({'so': 's1'} if index < 3 else {})})
        for index in range(5)
    ]
    raw = export(lines, remark='', exceptionNote='检查')
    sheet = load_workbook(BytesIO(raw), data_only=True).active
    expected = {'O7:O9', 'O10:O13', 'W7:W10', 'X7:X13'}
    assert expected <= {str(area) for area in sheet.merged_cells.ranges}
    assert sheet['B5'].value == '客名/洋行' and sheet['H16'].value == 15
    assert sheet['W7'].value == '001' and sheet['W11'].value == sheet['W13'].value == '002'
    assert sheet['C17'].value is None and sheet['X7'].value == '同车 / 检查'
    preview, = file_open.workbook_preview('车单.xlsx', raw)
    assert [preview['cells'][6][i]['rs'] for i in (14, 22, 23)] == [3, 4, 7]
    restored = read_shipment_workbook(raw, 'truck')
    rows = restored['lines']
    assert [row['blankAfter'] for row in rows] == [True, False, False, True, False]
    assert [row['so'] for row in rows] == ['001'] * 3 + ['002'] * 2
    assert all(row['remark'] == '同车' and row['country'] == '德国' for row in rows)
    assert restored['header']['exceptionNote'] == '检查'
    groups = [row['sharedCells'] for row in rows]
    assert groups[0]['country'] == groups[1]['country'] != groups[2]['country']
    assert groups[0]['so'] == groups[2]['so'] and 'so' not in groups[3]
    assert len({group['remark'] for group in groups}) == 1
    again = shipping_bulk_truck.render_bulk_xlsx({**restored, 'factory_id': 'huadeng'})
    copy = load_workbook(BytesIO(again)).active
    assert expected <= {str(area) for area in copy.merged_cells.ranges}
    assert copy['X7'].value == '同车 / 检查'


def test_clearing_shared_values_does_not_restore_header_after_import_or_split():
    raw = export([dict(country='', so='', sharedCells={'country': 'c', 'so': 's'}) for _ in range(2)],
                 country='英国', bookingNo='默认SO')
    sheet = load_workbook(BytesIO(raw)).active
    assert 'O7:O8' in sheet.merged_cells and 'W7:W8' in sheet.merged_cells
    assert all(sheet[cell].value is None for cell in ('O7', 'W7', 'C17'))
    restored = read_shipment_workbook(raw, 'truck')
    assert restored['header']['bookingNo'] == '默认SO'
    for row in restored['lines']:
        del row['sharedCells']
    restored['lines'].append({'filingCode': '03'})
    copy = load_workbook(BytesIO(shipping_bulk_truck.render_bulk_xlsx(restored))).active
    assert all(copy[cell].value is None for cell in ('O7', 'O8', 'W7', 'W8'))
    assert copy['O9'].value == '英国' and copy['W9'].value == '默认SO'
    assert copy['C17'].value is None


def test_truck_does_not_hide_conflicts_or_merge_equal_unselected_values():
    lines = [dict(country='中国', so=str(i), remark='同值', sharedCells={'so': 'conflict'}) for i in range(2)]
    book = load_workbook(BytesIO(export(lines, remark='')))
    sheet = book.active
    assert not {'O7:O8', 'W7:W8', 'X7:X8'} & {str(area) for area in sheet.merged_cells.ranges}
    assert [sheet[f'W{r}'].value for r in (7, 8)] == ['0', '1']
    sheet['B5'] = '客名'
    sheet.merge_cells('O7:O8')
    sheet['O7'] = '加拿大'
    raw = BytesIO()
    book.save(raw)
    rows = read_shipment_workbook(raw.getvalue(), 'truck')['lines']
    assert all(row['country'] == '加拿大' and set(row['sharedCells']) == {'country'} for row in rows)
    sheet.merge_cells('W7:W16')
    raw = BytesIO()
    book.save(raw)
    with pytest.raises(HTTPException, match='合计行之前'):
        read_shipment_workbook(raw.getvalue(), 'truck')


def test_variable_detail_and_trailing_spacers_round_trip():
    lines = [
        {'so': f'SO{r}', 'po': f'000{r}', 'contract': 'C', 'quantity': 100, 'coefficient': 10, 'cartons': 10,
         'boards': '1', 'cartonVolume': 3.534, 'grossPerCarton': 2.15, 'netPerCarton': 1.85,
         'blankAfter': r in (0, 10), 'shippingNote': '船期', 'remark': '行备注'}
        for r in range(11)
    ]
    lines[0].update(cbmOverride=0, cartonDimensions={'cartonLength': 50, 'cartonWidth': 20, 'cartonHeight': 5})
    lines[1].update(cbmOverride=2.12345)
    content = export(lines, exceptionNote='注意', warehouseName='一号库', truckCount=2, cargoType='柜货')
    values = load_workbook(BytesIO(content), data_only=True).active
    assert values['A8'].value is None and values['A9'].value == 2 and values['A19'].value is None
    assert values['N7'].value == 0 and values['N20'].value == pytest.approx(11.12345)
    assert values['H20'].value == 1100 and values['J20'].value == 110 and values['K20'].value == 11
    assert values['L20'].value == 242 and values['M20'].value == 209
    assert values['C21'].value is None and 'C23:X23' in values.merged_cells
    assert values.print_area.endswith('$A$1:$X$26')
    assert values['X7'].value == '优先 / 行备注 / 注意'
    assert values['X8'].value is None and values['X9'].value == '行备注'
    restored = read_shipment_workbook(content, 'truck')
    header, rows = restored['header'], restored['lines']
    assert len(rows) == 11 and [i for i, row in enumerate(rows) if row['blankAfter']] == [0, 10]
    assert header['warehouseName'] == '一号库' and header['warehouseNo'] == '17'
    assert header['consolidator'] == '派车公司' and header['sharedTruck'] == '同车配送'
    assert header['originPort'] == '蛇口' and header['vehicle'] == 'D201' and header['cargoType'] == '柜货'
    assert header['toNames'] == ['收件人甲', '收件人乙'] and header['tableName'] == '测试车表'
    assert not header.get('remark') and header['exceptionNote'] == '注意'
    assert rows[0]['remark'] == '优先 / 行备注'
    assert rows[0]['cbmOverride'] == 0 and rows[1]['cbmOverride'] == 2.12345
    assert rows[-1]['remark'] == '行备注' and rows[-1]['shippingNote'] == '船期'
    assert rows[0]['cartonDimensions']['cartonHeight'] == 5 and rows[0]['po'] == '0000'
    assert shipment_line_cbm(rows[-1]) == pytest.approx(1)
    again = shipping_bulk_truck.render_bulk_xlsx({**restored, 'factory_id': 'huaxing'})
    copy = load_workbook(BytesIO(again), data_only=True).active
    assert copy['A1'].value == '华兴（河源）玩具制品有限公司'
    assert copy['N20'].value == pytest.approx(values['N20'].value)
    assert copy['S3'].value is None and copy['X7'].value == '优先 / 行备注 / 注意'


def test_old_truck_download_is_unchanged_and_import_moves_the_note_once():
    assert shipping_goliath.first_remark('整车', '先装 / 整车') == '先装 / 整车'
    assert shipping_goliath.first_remark('整车', '整车检查') == '整车 / 整车检查'
    content = shipping_bulk_truck.render_bulk_xlsx({
        'factory_id': 'huaxing',
        'header': {'_truckLayout': 'goliath-d180-v1', 'remark': '整车', 'exceptionNote': '异常',
                   'bookingNo': '总单', 'originPort': '盐田', 'vehicle': 'D100', 'toNames': ['甲', '乙']},
        'lines': [{'so': '001', 'remark': '首行', 'cbmOverride': 0, 'blankAfter': True, 'shippingNote': '周五'},
                  {'so': '002', 'remark': '第二行'}],
    })
    old = load_workbook(BytesIO(content)).active
    assert old['S3'].value == '整车 / 异常' and old['AA7'].value == '首行'
    assert old['X1'].value == 'goliath-d180-v1' and old.column_dimensions['X'].hidden
    assert old.print_area.endswith('$A$1:$V$22') and old.page_setup.scale == 77
    restored = read_shipment_workbook(content, 'truck')
    header, lines = restored['header'], restored['lines']
    assert header['_truckLayout'] == 'goliath-d180-v3' and not header.get('remark')
    assert header['bookingNo'] == '总单' and header['toNames'] == ['甲', '乙']
    assert lines[0]['cbmOverride'] == 0 and lines[0]['blankAfter'] and lines[0]['shippingNote'] == '周五'
    assert [line['remark'] for line in lines] == ['整车 / 首行', '第二行']
    again = shipping_bulk_truck.render_bulk_xlsx({**restored, 'factory_id': 'huaxing'})
    ws = load_workbook(BytesIO(again)).active
    assert [ws[key].value for key in ('X7', 'X8', 'X9')] == ['整车 / 首行 / 异常', None, '第二行']
    assert read_shipment_workbook(again, 'truck')['lines'][0]['remark'] == '整车 / 首行'


def test_edited_visible_truck_remarks_are_authoritative_and_literal():
    content = export([{'remark': '相同', 'so': '01'}, {'remark': '=1+2', 'so': '02'},
                      {'remark': '备注很长' * 14, 'so': '03'}], remark='相同', exceptionNote='延迟')
    book = load_workbook(BytesIO(content))
    ws = book.active
    assert ws['X7'].value == '相同 / 延迟' and ws['X8'].data_type == 's'
    assert ws['X8'].value == '=1+2' and ws.row_dimensions[9].height > 32.5
    ws['X7'].value = None
    ws['X9'].value = '已改'
    buffer = BytesIO()
    book.save(buffer)
    restored = read_shipment_workbook(buffer.getvalue(), 'truck')
    assert [line['remark'] for line in restored['lines']] == ['', '=1+2', '已改']
    assert not restored['header'].get('exceptionNote')
    updated = shipping_bulk_truck.render_bulk_xlsx({**restored, 'factory_id': 'huadeng'})
    assert load_workbook(BytesIO(updated)).active['X7'].value is None


@pytest.mark.parametrize('note', ['换货', '注明 / 换货', '换货 / 其他'])
def test_exception_already_present_in_first_remark_survives_round_trip(note):
    content = export([{'so': 'SO-A', 'remark': note}, {'so': 'SO-B', 'remark': '换货检查'}],
                     remark='', exceptionNote='换货')
    ws = load_workbook(BytesIO(content)).active
    assert ws['X7'].value == note
    restored = read_shipment_workbook(content, 'truck')
    assert restored['header']['exceptionNote'] == '换货'
    assert [line['remark'] for line in restored['lines']] == [note, '换货检查']


def test_manual_truck_can_be_resubmitted_without_a_cargo_type_or_valid_dimensions():
    line = {'cartons': 3, 'cartonVolume': 3.534, 'so': 'SO1',
            'cartonDimensions': {'cartonLength': 0, 'cartonWidth': 20, 'cartonHeight': 30}}
    content = export([line], bookingNo='HEADER-SO')
    ws = load_workbook(BytesIO(content)).active
    assert 'MIN(P7:R7)>0' in ws['N7'].value
    assert load_workbook(BytesIO(content), data_only=True).active['N7'].value == pytest.approx(0.3)
    restored = read_shipment_workbook(content, 'truck')
    header = shipping_bulk_truck.normalize_export_naming(restored['header'])
    assert header['cargoType'] == '散货' and header['bookingNo'] == 'HEADER-SO'
    assert restored['lines'][0]['so'] == 'SO1' and not header['warehouseName']
    header['warehouseNo'] = '42'
    again = shipping_bulk_truck.render_bulk_xlsx({**restored, 'factory_id': 'huaxing'})
    assert load_workbook(BytesIO(again)).active['C18'].value == '42号仓'
