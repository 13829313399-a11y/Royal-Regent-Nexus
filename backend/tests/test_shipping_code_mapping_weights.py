from io import BytesIO

from openpyxl import Workbook

from app.services.shipping_code_mapping import parse_code_mapping_workbook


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
