from io import BytesIO
from pathlib import Path

import pytest
from fastapi import HTTPException
from openpyxl import Workbook, load_workbook

from app.services.shipping_code_mapping import parse_code_mapping_workbook


MAPPING_TEMPLATE = (Path(__file__).resolve().parents[2] / 'src/features/shipping-management/assets'
                    / 'code-mapping-template.xlsx')


def _template_rows(book, factory='huadeng'):
    buffer = BytesIO()
    book.save(buffer)
    return parse_code_mapping_workbook(buffer.getvalue(), '货号映射管理-空白计算模板.xlsx', factory_id=factory)


@pytest.mark.parametrize('factory', ['huadeng', 'huaxing', 'huakang-b'])
def test_downloaded_mapping_template_preserves_codes_and_fields_without_cached_formulas(factory):
    book = load_workbook(MAPPING_TEMPLATE)
    sheet = book.active
    assert _template_rows(book, factory) == []
    for col, value in {'A': 123, 'B': 10, 'C': 8, 'D': '示例玩具', 'E': 9.75, 'F': 7.75, 'G': 6.5,
                       'I': 3.5, 'J': 3, 'O': '车缝', 'P': '英国', 'Q': '客户甲', 'R': '先装'}.items():
        sheet[col+'4'] = value
    sheet['A4'].number_format = '00000'
    sheet['A5'], sheet['D5'], sheet['I5'] = 'TEST', '纯字母', 2.3
    sheet['A6'], sheet['D6'] = 'A 001/02', '含空格'
    sheet['A7'], sheet['K7'], sheet['L7'], sheet['M7'] = 'CM', 30, 40, 50
    sheet['A8'], sheet['A9'] = '合计', 'TEST'
    sheet['D9'], sheet['I9'] = '纯字母', 2.3
    sheet['D10'] = '没有货号'
    rows = _template_rows(book, factory)
    assert [row['code'] for row in rows] == ['00123', 'TEST', 'A 001/02', 'CM']
    row = rows[0]
    assert [row[k] for k in ('cartons', 'perCarton', 'name', 'gross', 'net', 'category', 'country', 'customer', 'note')] == [
        '10', '8 个', '示例玩具', '3.5', '3', '车缝', '英国', '客户甲', '先装',
    ]
    assert [row[k] for k in ('cartonLength', 'cartonWidth', 'cartonHeight')] == ['25.4', '20.32', '17.78']
    cbm = 25.4 * 20.32 * 17.78 / 1_000_000
    assert float(row['volume']) == pytest.approx(cbm)
    assert float(row['cuft']) == pytest.approx(cbm * 35.34)
    assert rows[1]['gross'] == '2.3' and rows[1]['volume'] == '-'
    assert float(rows[3]['volume']) == pytest.approx(.06) and not rows[3]['rawHeight']
    # An Excel recalculation or the former C-column label must not add a copy.
    sheet['C2'] = '每箱个数'
    sheet['K4'], sheet['L4'], sheet['M4'] = 25.4, 20.32, 17.78
    sheet['N4'], sheet['H4'] = cbm, cbm * 35.34
    reloaded = _template_rows(book, factory)
    assert [r['sizeSpecId'] for r in reloaded] == [r['sizeSpecId'] for r in rows]
    assert reloaded[0]['legacySizeSpecId'] == rows[0]['legacySizeSpecId']


@pytest.mark.parametrize('factory', ['huadeng', 'huaxing'])
def test_legacy_mapping_source_column_keeps_cm_only_rows_and_current_template_identity(factory):
    book = load_workbook(MAPPING_TEMPLATE)
    sheet = book.active
    for col, value in {'A': '00123', 'C': 6, 'D': '玩具甲', 'I': 2.9, 'J': 1.57, 'K': 39.69, 'L': 33.97,
                       'M': 24.13, 'O': '塑胶', 'P': '英国', 'Q': '客户甲', 'R': '先装'}.items():
        sheet[col+'4'] = value
    sheet['A5'], sheet['Q5'] = 'A 002', '客户乙'
    current = _template_rows(book, factory)
    assert [row['code'] for row in current] == ['00123', 'A 002']

    sheet['C2'] = '每箱\n个数'
    sheet['P2'], sheet['Q2'], sheet['R2'], sheet['S2'] = '来源', '国家', '客户', '备注'
    sheet['P4'], sheet['Q4'], sheet['R4'], sheet['S4'] = '旧表', '英国', '客户甲', '先装'
    sheet['Q5'], sheet['R5'] = None, '客户乙'
    legacy = _template_rows(book, factory)
    assert legacy == current
    assert [legacy[0][key] for key in ('source', 'category', 'country', 'customer', 'note')] == [
        '尺码表', '塑胶', '英国', '客户甲', '先装',
    ]
    assert float(legacy[0]['volume']) == pytest.approx(39.69 * 33.97 * 24.13 / 1_000_000)
    assert legacy[1]['customer'] == '客户乙' and legacy[1]['volume'] == '-'

    sheet['P2'] = '其他字段'
    assert _template_rows(book, factory) == []


def test_mapping_template_does_not_merge_distinct_variants_or_read_hidden_rows_from_another_sheet():
    book = load_workbook(MAPPING_TEMPLATE)
    sheet = book.active
    for index, (count, name, weight) in enumerate([(4, '甲', 1), (6, '甲', 1), (4, '乙', 1), (4, '甲', 2)], 4):
        sheet[f'A{index}'], sheet[f'C{index}'], sheet[f'D{index}'], sheet[f'I{index}'] = 'ABC', count, name, weight
    hidden = book.copy_worksheet(sheet)
    hidden['A4'] = 'HIDDEN'
    hidden.sheet_state = 'hidden'
    rows = _template_rows(book)
    assert len({row['sizeSpecId'] for row in rows}) == 4
    assert all(row['code'] == 'ABC' for row in rows)


def test_mapping_template_saved_as_legacy_xls():
    import xlwt
    book = xlwt.Workbook()
    sheet = book.add_sheet('货号映射')
    original = load_workbook(MAPPING_TEMPLATE).active
    for row in original.iter_rows(min_row=1, max_row=3):
        for cell in row:
            if cell.value is not None:
                sheet.write(cell.row - 1, cell.column - 1, cell.value)
    sheet.write(3, 0, 123, xlwt.easyxf(num_format_str='00000'))
    sheet.write(3, 3, '示例')
    output = BytesIO()
    book.save(output)
    row, = parse_code_mapping_workbook(output.getvalue(), '货号映射.xls', factory_id='huadeng')
    assert (row['code'], row['name']) == ('00123', '示例')


def test_weight_mapping_prefers_filing_code_and_explicit_per_carton_kilos():
    book = Workbook()
    sheet = book.active
    sheet.append(['货号', '工厂备案货号', '合同号', '箱数', 'KG/箱（毛重）', '每箱净重', '毛重', '净重'])
    sheet.append(['OTHER', '001-a', 'C1', 10, 2.3, 0, 90, 50])
    sheet.append(['OTHER', '001-A', 'C2', 10, None, None, 90, 50])
    sheet.append(['OTHER', None, 'C3', 10, 3, 2])
    sheet.append(['OTHER', '001', 'C4', None, 4, None])
    sheet.append(['OTHER', 123, 'C5', 1, 3, 2])
    sheet['B6'].number_format = '00000'
    buffer = BytesIO()
    book.save(buffer)
    rows = parse_code_mapping_workbook(buffer.getvalue(), '货号映射.xlsx')
    assert [(row['code'], row['gross'], row['net']) for row in rows] == [
        ('001-a', '2.300', '0.000'), ('001-A', '9.000', '5.000'), ('001', '4.000', '-'), ('00123', '3.000', '2.000'),
    ]


def test_legacy_xls_filing_code_preserves_its_displayed_leading_zeros():
    import xlwt

    book = xlwt.Workbook()
    sheet = book.add_sheet('货号')
    for col, title in enumerate(['合同号', '备案货号', '每箱毛重']):
        sheet.write(0, col, title)
    sheet.write(1, 1, 123, xlwt.easyxf(num_format_str='00000'))
    sheet.write(1, 2, 2.5)
    sheet.write(2, 1, 123)
    sheet.write(2, 2, 9)
    buffer = BytesIO()
    book.save(buffer)
    rows = parse_code_mapping_workbook(buffer.getvalue(), '货号.xls')
    assert [(row['code'], row['gross']) for row in rows] == [('00123', '2.500'), ('123', '9.000')]


def test_carton_workbook_uses_each_marked_unit_and_keeps_distinct_pack_sizes():
    book = Workbook()
    book.active.title = '说明'
    size = book.create_sheet('示例客户')
    size.append(['码表'])
    size.append(['保证章', '货号', '装箱数', '做箱SIZE inch', None, None, None, 'CUFT', '毛重（KG）',
                 '净重（KG）', '外箱唛CM', None, None, 'CBM'])
    size.append([None, None, '个', '纸质', 'L', 'W', 'H', None, None, None, '长', '宽', '高'])
    size.merge_cells('D2:G2')
    size.merge_cells('K2:M2')
    size.append([1, '00123 样品', '0/24', 'A=B', 8.75, 6.5, 8.875, 0.329826, 1.59, 1.36, 22.86, 17.145, 23.8125, 0.009332945])
    size.append([1, 123, '0/12', 'A=B', 8.75, 7.5, 6.375, None, None, None, 22.86, 19.685, 17.4625])
    size['B5'].number_format = '00000'
    size.append([1, '备注不应成为货号', '0/24', 'A=B', 8.75, 6.5, 8.875, None, None, None, 22.86, 17.145, 23.8125])
    size.append([1, '9999 不完整', 12, 'A=B', 8.75, 7.5, 6.375, None, None, None, 22.86, 19.685])
    hidden = book.copy_worksheet(size)
    hidden.sheet_state = 'hidden'
    wrong_units = book.copy_worksheet(size)
    wrong_units['D2'] = '做箱SIZECM'

    buffer = BytesIO()
    book.save(buffer)
    rows = parse_code_mapping_workbook(buffer.getvalue(), '尺码.xlsx')

    assert len(rows) == 2
    assert [(row['code'], row['perCarton'], row['customer']) for row in rows] == [
        ('00123', '24 个', '示例客户'), ('00123', '12 个', '示例客户'),
    ]
    assert len({row['sizeSpecId'] for row in rows}) == 2
    assert rows[0]['name'] == '样品'
    assert [rows[0][key] for key in ('rawLength', 'rawWidth', 'rawHeight')] == ['8.75', '6.5', '8.875']
    assert [rows[0][key] for key in ('cartonLength', 'cartonWidth', 'cartonHeight')] == ['22.86', '17.145', '23.8125']
    assert rows[0]['gross'] == rows[0]['net'] == '-'


def test_carton_workbook_recognizes_a_supported_template_without_data_rows():
    book = Workbook()
    sheet = book.active
    sheet.append(['货号', '做箱SIZE inch', None, None, '外箱唛CM'])
    sheet.append([None, 'L', 'W', 'H', '长', '宽', '高'])
    buffer = BytesIO()
    book.save(buffer)
    assert parse_code_mapping_workbook(buffer.getvalue(), '空白尺码表.xlsx') == []


def huaxing_schedule(visible=True, group='外箱SIZE (CM)'):
    book = Workbook()
    orders = book.active
    orders.title = '接单表'
    orders.append(['合同号', '货号', '装箱数'])
    orders.append(['CT-1', 'ORDER-1', 9])
    size = book.create_sheet('尺码')
    size.append([None, None, '彩盒SIZE (CM)', None, None, group, None, None, '外箱+彩盒+产品',
                 '彩盒+产品', '外箱SIZE (英寸)', None, None, None, None, None, None, '装柜数量（40HQ）'])
    size.append(['货号', '装箱数', 'L', 'W', 'H', 'L', 'W', 'H', '毛重 (KG)', '净重（KG）',
                 'L（英寸）', 'W（英寸）', 'H（英寸）', '毛重 (lbs)', '净重 (lbs)', 'CBM', 'CBFT', '数量'])
    size.merge_cells('F1:H1')
    size.column_dimensions['K'].hidden = True
    size.sheet_state = 'visible' if visible else 'hidden'
    for count, height, gross, net in [(4, 53, 3.85, 3.24), (6, 79, 5.61, 4.83)]:
        size.append([99011, count, 2, 3, 4, 37, 33, height, gross, net, 14.57, 12.99, height / 2.54,
                     gross * 2.2046, net * 2.2046, 37 * 33 * height / 1_000_000, 2.29 if count == 4 else 3.41, 999])
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def test_huaxing_schedule_reads_only_outer_cartons_and_keeps_kg_per_carton():
    raw = huaxing_schedule()
    filename = '2026-银辉排期2026-1-2.xlsx'
    rows = parse_code_mapping_workbook(raw, filename, factory_id='huaxing')
    assert [(r['code'], r['cartons'], r['perCarton'], r['cartonLength'], r['cartonWidth'], r['cartonHeight'],
             r['gross'], r['net'], r['volume'], r['cuft']) for r in rows] == [
        ('99011', '4', '-', '37', '33', '53', '3.85', '3.24', '0.064713', '2.29'),
        ('99011', '6', '-', '37', '33', '79', '5.61', '4.83', '0.096459', '3.41'),
    ]
    assert all(r['customer'] == '银辉' and r['source'] == '尺码表' and not r['contractNo']
               and r['quantity'] == '-' and not r['rawLength'] for r in rows)
    assert len({r['sizeSpecId'] for r in rows}) == 2
    assert rows == parse_code_mapping_workbook(raw, '2026-银辉排期2026-8-1.xlsx', factory_id='huaxing')
    other, = parse_code_mapping_workbook(raw, filename, factory_id='huakang-a')
    assert (other['code'], other['perCarton'], other['cartons']) == ('ORDER-1', '9.0 个', '-')


def test_huaxing_sizes_preserve_identifiers_and_skip_invalid_and_duplicate_rows():
    book = Workbook()
    size = book.active
    size.title = '尺码'
    size.append(['排期尺码'])
    size.append([None, None, '外箱 SIZE（CM）', None, None, '装柜数量'])
    size.append(['装箱数', '货号', '长', '宽', '高', '数量', 'CBM'])
    for count, code, height in [(4, 123, 53), (6, '00123', 53), (4, '00123', 53), (0, 234, 51),
                                (1.5, 345, 54), (4, None, 52), (4, '合计', 56), (6, 456, None), (4, 567, 0)]:
        size.append([count, code, 37, 33, height, 888, '=C4*D4*E4/1000000'])
    size['B4'].number_format = '00000'
    size.append([None, None, 36.83, 31.75, 52.705])
    buffer = BytesIO()
    book.save(buffer)
    rows = parse_code_mapping_workbook(buffer.getvalue(), '排期.xlsx', factory_id='huaxing')
    assert [(r['code'], r['cartons']) for r in rows] == [('00123', '4'), ('00123', '6')]
    assert len({r['sizeSpecId'] for r in rows}) == 2
    assert all(r['volume'] == '0.064713' and r['gross'] == r['net'] == r['customer'] == '-' for r in rows)


@pytest.mark.parametrize('visible,group', [(False, '外箱SIZE (CM)'), (True, '彩盒SIZE (CM)'), (True, '外箱SIZE (英寸)')])
def test_huaxing_schedule_never_substitutes_order_lines_for_unreadable_sizes(visible, group):
    with pytest.raises(HTTPException) as error:
        parse_code_mapping_workbook(huaxing_schedule(visible, group), '银辉排期.xlsx', factory_id='huaxing')
    assert error.value.status_code == 422 and '尺码' in error.value.detail


def test_huaxing_legacy_inch_first_sheet_can_still_be_named_size():
    book = Workbook()
    book.active.title = '接单表'
    size = book.create_sheet('尺码')
    size.append(['货号', '装箱数', '做箱SIZE inch', None, None, '外箱唛CM'])
    size.append([None, '个', 'L', 'W', 'H', '长', '宽', '高'])
    size.append(['00123', '0/24', 8.75, 6.5, 8.875, 22.86, 17.145, 23.8125])
    buffer = BytesIO()
    book.save(buffer)
    row, = parse_code_mapping_workbook(buffer.getvalue(), '尺码.xlsx', factory_id='huaxing')
    assert (row['code'], row['cartons'], row['perCarton'], row['rawLength']) == ('00123', '-', '24 个', '8.75')


def test_huaxing_size_tab_with_flat_headers_keeps_different_customers_and_ignores_order_tabs():
    book = Workbook()
    book.active.title = '订单明细'
    book.active.append(['合同号', '货号', '箱数'])
    book.active.append(['CT-2', 'ORDER-2', 12])
    size = book.create_sheet(' 尺码 ')
    size.append(['货号', '客户', '装箱数', '外箱长(cm)', '外箱宽(cm)', '外箱高(cm)'])
    for customer in ('客户甲', '客户乙', '客户甲'):
        size.append(['00123', customer, 3, 50, 45, 30])
    buf = BytesIO()
    book.save(buf)
    rows = parse_code_mapping_workbook(buf.getvalue(), '供货计划.xlsx', factory_id='huaxing')
    assert [(r['code'], r['customer'], r['cartons']) for r in rows] == [
        ('00123', '客户甲', '3'), ('00123', '客户乙', '3'),
    ]
    assert len({r['sizeSpecId'] for r in rows}) == 2
    size.sheet_state = 'hidden'
    buf = BytesIO()
    book.save(buf)
    with pytest.raises(HTTPException) as error:
        parse_code_mapping_workbook(buf.getvalue(), '供货计划.xlsx', factory_id='huaxing')
    assert error.value.status_code == 422 and '尺码' in error.value.detail


@pytest.mark.parametrize('state', ['visible', 'hidden'])
@pytest.mark.parametrize('title', ['2026年出货登记', '2026年出货表', '货号映射'])
def test_huaxing_empty_size_sheet_does_not_block_a_named_shipping_register(state, title):
    book = Workbook()
    book.active.title = '接单表'
    book.create_sheet('尺码').sheet_state = state
    register = book.create_sheet(title)
    register.append(['合同号', '货号', '箱数'])
    register.append(['A123', 'P99', 4])
    buffer = BytesIO()
    book.save(buffer)
    row, = parse_code_mapping_workbook(buffer.getvalue(), '出货登记.xlsx', factory_id='huaxing')
    assert (row['contractNo'], row['code'], row['cartons']) == ('A123', 'P99', '4')


def disney_schedule(*, state='visible', complete=False, fill_later=False):
    book = Workbook()
    orders = book.active
    orders.title = '订单走货表'
    orders.append(['合同号', '货号', '箱数'])
    orders.append(['CT-1', 'ORDER-1', 88])
    book.create_sheet('接单表')
    size = book.create_sheet('尺码')
    if state == 'hidden':
        size.sheet_state = 'hidden'
    size.append([None] * 5 + ['外箱SIZE (CM)', None, None, '外箱SIZE (INCH)', None, None, '外箱SIZE (CM)'])
    size.append([None] * 5 + ['彩盒SIZE (CM)', None, None, '彩盒SIZE (英寸)', None, None, '外箱SIZE (CM)',
                              None, None, '外箱+彩盒+产品', '彩盒+产品', None, None, '外箱SIZE (英寸)'])
    size.merge_cells('L2:N2')
    size.append(['货号', '中文名称', '产品英文描述', '装箱数', '纸质', 'L', 'W', 'H', 'L（英寸）', 'W（英寸）', 'H（英寸）',
                 'L', 'W', 'H', '毛重 (KG)', '净重 (KG)', '毛重 (lbs)', '净重 (lbs)', 'L（英寸）', 'W（英寸）',
                 'H（英寸）', 'CBM', 'CBFT'])
    if complete:
        size.append([9900000001, '飞碟', 'MM FLYING DISC', 6, 'L+H+H', 3, 4, 5, 0, 0, 0, 24, 19.5, 24.5,
                     1.29, 0.15, 2.84, 0.33, 9.45, 7.68, 9.65, 0.011466, 0.404918])
    # A product and count, retail-box dimensions and formula zeroes do not identify a usable outer carton.
    size.append([9900000002, '飞船', 'MM ASTRO PULLBACK', 6, 'L+H+H', 3, 4, 5, 0, 0, 0, *([None] * 5), *([0] * 7)])
    size.append([9900000003, '回力车仔', 'MM SAFARI PULLBACK', 6])
    size.append([9900000004, '回力车', None, 6, *([None] * 7), 0, 0, 0, 0, 0])
    if fill_later:
        size.append(['000102', None, 'NEW ITEM', 2, *([None] * 7), 16, 18, 20])
    if state == 'missing':
        book.remove(size)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def test_disney_schedule_requires_outer_dimensions_even_with_a_code_and_carton_count():
    filename = '2026-迪士尼排期2026-1-2.xlsx'
    assert parse_code_mapping_workbook(disney_schedule(), filename, factory_id='huaxing') == []
    raw = disney_schedule(complete=True)
    row, = parse_code_mapping_workbook(raw, filename, factory_id='huaxing')
    assert (row['code'], row['name'], row['customer'], row['cartons'], row['perCarton']) == (
        '9900000001', '飞碟', '迪士尼', '6', '-',
    )
    assert [row[k] for k in ('cartonLength', 'cartonWidth', 'cartonHeight', 'gross', 'net', 'volume')] == [
        '24', '19.5', '24.5', '1.29', '0.15', '0.011466',
    ]
    old, = parse_code_mapping_workbook(raw, '排期.xlsx', factory_id='huaxing')
    assert old['customer'] == '-' and old['sizeSpecId'] == row['sizeSpecId']
    updated = parse_code_mapping_workbook(disney_schedule(complete=True, fill_later=True), filename, factory_id='huaxing')
    assert updated[0] == row
    assert [(r['code'], r['name'], r['cartons']) for r in updated[1:]] == [('000102', 'NEW ITEM', '2')]


@pytest.mark.parametrize('state', ['hidden', 'missing'])
def test_disney_schedule_never_falls_back_to_order_shipping_sheet(state):
    with pytest.raises(HTTPException) as exc:
        parse_code_mapping_workbook(disney_schedule(state=state), '迪士尼排期.xlsx', factory_id='huaxing')
    assert exc.value.status_code == 422 and '尺码' in exc.value.detail
