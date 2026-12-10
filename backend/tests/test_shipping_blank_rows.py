from io import BytesIO

import pytest
import xlrd
from openpyxl import load_workbook

from app.services import shipping_bulk_truck, shipping_loading, shipping_supplement, shipping_w217


def cargo(count):
    return [
        dict(contract=f'C{i}', itemNo=f'I{i}', quantity=i, qty=i, cartons=1, ctns=1,
             blankAfter=i in (1, count))
        for i in range(1, count + 1)
    ]


@pytest.mark.parametrize('kind', ['dk', 'truck'])
def test_xls_spacers_do_not_hide_later_cargo_or_footer(kind):
    lines = cargo(14)
    payload = {'lines': lines}
    if kind == 'dk':
        content = shipping_loading.render_xls(payload)
        start, total_col = 7, 6
    else:
        content = shipping_bulk_truck.render_bulk_xlsx(payload)
        start, total_col = 6, 8
    sheet = xlrd.open_workbook(file_contents=content).sheet_by_index(0)
    for gap in (start + 1, start + 15):
        assert not any(sheet.row_values(gap))
    assert [sheet.cell_value(start + i, 0) for i in (0, 2, 14)] == [1, 2, 14]
    assert sheet.cell_value(start + 14, 2) == 'C14'
    total_row = next(i for i in range(start + 16, sheet.nrows)
                     if any(str(value).strip() == '合计' for value in sheet.row_values(i)))
    assert sheet.cell_value(total_row, total_col) == 14


def test_w217_spacers_survive_reimport_without_formulas_or_serial_numbers():
    svc = shipping_w217
    lines = [svc.W217Line(contract=line['contract'], quantity=line['qty'], blankAfter=line['blankAfter'])
             for line in cargo(7)]
    draft = svc.W217Draft(lines=lines)
    content = svc.render_workbook(draft)
    book = load_workbook(BytesIO(content))
    sheet = book.active
    for gap in (7, 14):
        assert all(cell.value is None for cell in sheet[gap])
    assert (sheet['A8'].value, sheet['C8'].value) == (2, 'C2')
    assert sheet['F15'].value == '=SUM(F6:F14)'
    book.close()
    assert svc.parse_workbook(content) == draft


def test_supplement_spacers_split_merges_and_preserve_detail_and_item_totals():
    lines = cargo(7)
    content = shipping_supplement.render_supplement_xlsx({'lines': lines})
    book = load_workbook(BytesIO(content))
    sheet = book.active
    for gap in (25, 32):
        assert all(cell.value is None for cell in sheet[gap])
        assert all(not (area.min_row <= gap <= area.max_row) for area in sheet.merged_cells.ranges)
    assert sheet['G26'].value == 'I2' and sheet['G31'].value == 'I7'
    assert sheet['A45'].value == 'I7' and sheet['C46'].value == 28
    assert '$T$46' in sheet.print_area
    book.close()
    cached = load_workbook(BytesIO(content), data_only=True)
    assert cached.active['M33'].value == 28
    cached.close()
