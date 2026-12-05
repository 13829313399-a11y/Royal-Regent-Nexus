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
