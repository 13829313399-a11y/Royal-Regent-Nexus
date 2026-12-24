import json
from io import BytesIO
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from openpyxl import load_workbook

from app.models.shipping_mail import ShippingTask
from app.services import shipping_casdon, shipping_loading
from app.services.shipping_workbook_import import read_shipment_workbook


def render(lines, **fields):
    header = {'_cabinetLayout': shipping_casdon.LAYOUT, **fields}
    return shipping_loading.render_xls({'header': header, 'lines': lines})


@pytest.mark.parametrize('pickup', [True, False])
def test_cabinet_optional_terminal_detail(pickup):
    detail = '妈湾集装箱码头，深圳市前海深港合作区临海大道 提空柜：深圳蛇口'
    for show in (False, True):
        raw = render([dict(tradingCompany='仙霸', quantity=10, innerPack=5)], number='D155', originPort='蛇口',
                     customerPickup=pickup, originPortDetail=detail, useDetailedAddress=show)
        ws = load_workbook(BytesIO(raw)).active
        assert ws['C14'].value == (detail if show else '蛇口')
        header = read_shipment_workbook(raw, 'dk')['header']
        assert header['originPort'] == '蛇口'
        assert bool(header.get('useDetailedAddress')) == show
        if show:
            assert header['originPortDetail'] == detail and ws.row_dimensions[14].height >= 48


@pytest.mark.parametrize('house, port, prefix, cols', [
    ('Casdon', '盐田', '盐', 'INORSVW'),
    ('仙霸', '蛇口', '蛇', 'JOPSTWX'),
])
def test_cabinet_pickup_header_print_and_reversible_notes(house, port, prefix, cols):
    head, label, vehicle, remark, summary, end, hidden = cols
    lines = [dict(tradingCompany=house, quantity=12, coefficient=6, cartons=2, innerPack=2,
                  blankAfter=i == 0, contract='0008', country='荷兰', cabinetRemark=note,
                  sharedCells={'remark': 'a', 'country': 'b'} if i < 2 else {})
             for i, note in enumerate(['先装', '先装', '后装'])]
    raw = render(lines, number='D155', truckHead='D155柜', originPort=port, customerPickup=True,
                 containerType='40HQ', remark='过时的内容', soNo='00123', vessel='DEMO', voyage='V1')
    ws = load_workbook(BytesIO(raw)).active
    assert 'F3:G3' in ws.merged_cells and f'{summary}3:{end}3' in ws.merged_cells
    assert [ws[c+'3'].value for c in 'F'+cols[:5]] == [
        '客上车出货如下：', f'车头注明： {prefix}D155柜', '车型：', '40HQ', '备注', '第1-2行：先装\n第3行：后装',
    ]
    assert ws['F3'].font.sz == 14 and ws['F3'].alignment.horizontal == 'center'
    assert all(ws[c+'3'].font.b and ws[c+'3'].font.color.rgb == 'FFFF0000' for c in ('F', vehicle, remark, summary))
    assert ws.column_dimensions[hidden].hidden and f'$A$1:${end}$20' in str(ws.print_area)
    assert ws[end+'5'].value == '品牌' and f'{hidden}7:{hidden}9' in ws.merged_cells
    assert ws['H13'].value == '=SUM(H7:H12)' and ws['C14'].value == port
    assert ws['C15'].value == '00123' and ws['C17'].value == 'DEMO / V1'
    restored = read_shipment_workbook(raw, 'dk')
    header, items = restored['header'], restored['lines']
    assert header['customerPickup'] is True and header['truckHead'] == 'D155柜'
    assert header['containerType'] == '40HQ' and header['originPort'] == port
    assert items[0]['blankAfter'] and items[0]['sharedCells'] == items[1]['sharedCells']
    assert [item['cabinetRemark'] for item in items] == ['先装', '先装', '后装']
    normal = load_workbook(BytesIO(render(items, **{**header, 'customerPickup': False}))).active
    assert normal['G3'].value == '车头注明：D155柜' and not normal.column_dimensions[hidden].hidden
    assert normal[hidden+'10'].value == '后装' and f'{hidden}7:{hidden}9' in normal.merged_cells


def test_cabinet_pickup_continuation_keeps_appendix_and_literal_text():
    lines = [dict(quantity=1, cabinetRemark=f'备注{i}') for i in range(1, 23)]
    raw = render(lines, customerPickup=True, paymentTerms='EXW', dischargePort='鹿特丹')
    ws = load_workbook(BytesIO(raw)).active
    assert ws['S3'].value.endswith('余下备注见表尾') and ws.row_dimensions[3].height <= 409
    assert ws['A37'].value == '备注（续）' and ws['C39'].value == '第22行：备注22'
    assert '$V$39' in str(ws.print_area) and ws['A42'].value == 'Payment terms'
    result = read_shipment_workbook(raw, 'dk')
    assert result['header']['paymentTerms'] == 'EXW' and result['header']['dischargePort'] == '鹿特丹'
    assert result['lines'][-1]['cabinetRemark'] == '备注22'
    one = render([dict(quantity=1)], customerPickup=True, remark='=1+2')
    cell = load_workbook(BytesIO(one)).active['S3']
    assert cell.value == '=1+2' and cell.data_type == 's'


@pytest.mark.parametrize('ports, expected', [
    ({'originPort': '蛇口', 'terminal': '盐田国际码头'}, '蛇口'),
    ({'originPort': '  南沙  ', 'terminal': '蛇口码头'}, '南沙'),
    ({'originPort': '', 'terminal': '盐田国际码头'}, ''),
    ({'terminal': '旧单码头'}, '旧单码头'),
])
def test_casdon_uses_one_departure_port_for_handover_and_loading(ports, expected):
    lines = [dict(quantity=10, blankAfter=i in (8, 10), tradingCompany='仙霸') for i in range(1, 12)]
    header = dict(ports, _cabinetLayout=shipping_casdon.LAYOUT, dischargePort='LOS ANGELES')
    original = header.copy()
    raw = shipping_casdon.render(header, lines)
    ws = load_workbook(BytesIO(raw)).active
    assert header == original
    assert ws['A21'].value == '交柜码头：' and ws['A31'].value == 'Port of Loading'
    assert (ws['C21'].value or '') == (ws['E31'].value or '') == expected
    assert ws['E32'].value == 'LOS ANGELES'
    restored = read_shipment_workbook(raw, 'dk')['header']
    assert restored['terminal'] == restored['originPort'] == expected


@pytest.mark.parametrize('house, count, vehicle, date_label, date, remark, consolidation, volume', [
    ('DK', 2, 'M3', 'Q4', 'S4', 'W', 'J', 'N'),
    ('仙霸', 7, 'N3', 'R4', 'T4', 'X', 'K', 'O'),
])
def test_d155_fonts_and_unfilled_cells_follow_fields_and_moving_footer(
        house, count, vehicle, date_label, date, remark, consolidation, volume):
    lines = [dict(tradingCompany=house, quantity=12, blankAfter=i == 0, cabinetRemark='交接',
                  sharedCells={'remark': 'shared'}) for i in range(count)]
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
    check('G3', 14, bold=True, color=red)
    assert ws['G3'].alignment.horizontal == 'center'
    for address in ('F4', 'G4'):
        check(address, 10)
    for address in (vehicle, 'A4', 'C4', date_label, date, remark+'5', remark+'7', f'C{total+1}', f'C{total+5}'):
        check(address, bold=True, color=red)
    assert f'{remark}7:{remark}{count+7}' in ws.merged_cells
    for address in ('A3', 'A5', 'I5', 'C7', 'H8', 'I9', f'G{total}', f'H{total}', f'A{total+7}'):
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
    assert ws['C17'].value == 'SHIP / 003E'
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
    assert [ws[f'I{i}'].value for i in [7, 8, 9, 10, 13]] == [5, None, None, 2, None]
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
    assert other['brand'] == 'SIMBA' and last['innerPack'] == 2 and last['coefficient'] == 10


def test_simba_column_only_appears_for_a_matching_row_in_new_cabinets():
    other = [{'tradingCompany': name, 'quantity': 6, 'brand': 'SIMBA', 'innerPack': 3}
             for name in ['DK', '', 'SIMBAX', 'NOT SIMBA']]
    other.append({'quantity': 3, 'innerPack': 1})
    assert load_workbook(BytesIO(render(other, tradingCompany='仙霸'))).active['I5'].value == '装箱数'
    lines = [{'tradingCompany': 'SIMBA', 'quantity': 12, 'coefficient': 6},
             {'tradingCompany': '仙霸玩具有限公司', 'quantity': 12, 'coefficient': 6, 'innerPack': 2}]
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
    assert ws['E25'].value == 'LOS ANGELES'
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
    assert [ws[cell].value for cell in ('B7', 'B8', 'B9', 'E26')] == ['彩星', '逐行洋行', None, '彩星']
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
    assert [previous[key].value for key in ('A1', 'I5', 'T3', 'X1')] == [
        '原发货商', '内装箱', '整柜备注', shipping_casdon.INNER_LAYOUT]
    assert read_shipment_workbook(old, 'dk')['header']['remark'] == '整柜备注'
    for line in lines:
        line['sharedCells'] = {'contract': 'g'}
    upgraded = shipping_loading.render_xls({'factory_id': 'huaxing', 'header': header, 'lines': lines})
    ws = load_workbook(BytesIO(upgraded)).active
    assert ws['C14'].value == ws['E24'].value == '蛇口'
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
