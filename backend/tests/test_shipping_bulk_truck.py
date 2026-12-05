import io

import pytest
import xlrd
from openpyxl import load_workbook

from app.services import shipping_bulk_truck
from app.services.shipping_bulk_truck import _line, compute_totals, render_bulk_xlsx


def test_bulk_truck_line_math():
    line = _line({'product_code': '77794UQ1', 'quantity': 2400, 'cartons': 150,
                  'gross_weight': 861, 'net_weight': 578, 'cbm': 4.77}, '4500218843', '280386965')
    assert line['coefficient'] == 16
    assert line['quantity'] == 2400
    assert line['cartons'] == 150
    assert line['grossPerCarton'] == 5.74
    assert line['netPerCarton'] == 3.853
    assert line['grossWeight'] == 861
    assert line['netWeight'] == 578
    assert line['cbmPerCarton'] == pytest.approx(4.77 / 150)
    assert line['cartonVolume'] == pytest.approx(4.77 / 150 * 35.34)
    assert line['cbm'] == 4.77
    totals = compute_totals([line])
    assert totals['quantity'] == 2400
    assert totals['cartons'] == 150


def test_printed_truck_cbm_uses_cubic_feet_and_preserves_decimal_totals():
    content = render_bulk_xlsx({'lines': [
        {'cartons': 5, 'cartonVolume': 17.67, 'cbm': 99, 'blankAfter': True},
        {'cartons': 0, 'cartonVolume': 35.34},
    ]})
    book = xlrd.open_workbook(file_contents=content, formatting_info=True)
    sheet = book.sheet_by_index(0)
    assert sheet.cell_value(6, 19) == 17.67
    assert sheet.colinfo_map[19].hidden
    assert [sheet.cell_value(row, 11) for row in (6, 7, 8, 19)] == [2.5, '', 0, 2.5]
    total_style = book.xf_list[sheet.cell_xf_index(19, 11)]
    assert book.format_map[total_style.format_key].format_str == '0.00'


def test_bulk_truck_workbook_uses_supplied_xls_template():
    header = {
        'toNames': ['苏迪', '罗梓良'], 'fromName': '农建壮', 'sheetDate': '2026-10-31',
        'vehicle': 'W218', 'transport': '建联派', 'truckType': '3T', 'tradeTerm': 'FOB',
        'tableName': '2026年盐田散货W218车', 'cutoff': '2026-10-31T18:00', 'originPort': '盐田',
    }
    line = _line({'product_code': '77794UQ1', 'quantity': 2400, 'cartons': 150,
                  'gross_weight': 861, 'net_weight': 578, 'cbm': 4.77}, '4500218843', '280386965')
    content = render_bulk_xlsx({'header': header, 'lines': [line]})
    assert content[:4] == b'\xd0\xcf\x11\xe0'
    assert len(content) > 4000


@pytest.mark.parametrize('use_template', [True, False])
@pytest.mark.parametrize(
    ('warehouse_no', 'details'),
    [('8', '入港8号仓 1只3吨车如下：各'), ('', '3吨车如下:各')],
)
def test_truck_workbook_prints_table_name_above_lines(use_template, warehouse_no, details, monkeypatch, tmp_path):
    if not use_template:
        monkeypatch.setattr(shipping_bulk_truck, 'BULK_TEMPLATE', tmp_path / 'missing.xls')
    table_name = '我的公司运输，出东莞冠宏仓'
    content = render_bulk_xlsx({'header': {
        'tableName': table_name, 'transport': '建联派', 'originPort': '东莞冠宏仓',
        'warehouseNo': warehouse_no, 'truckCount': '1', 'truckType': '3吨', 'tradeTerm': 'EXW',
    }})
    expected = f'{table_name}  {details}'
    if use_template:
        book = xlrd.open_workbook(file_contents=content, formatting_info=True)
        sheet = book.sheet_by_index(0)
        assert (3, 4, 4, 12) in sheet.merged_cells
        assert sheet.cell_value(3, 4) == expected
        assert sheet.cell_value(3, 13) == '成交方式:EXW'
        assert book.xf_list[sheet.cell_xf_index(3, 4)].alignment.text_wrapped
    else:
        sheet = load_workbook(io.BytesIO(content)).active
        assert 'E4:O4' in sheet.merged_cells
        assert sheet['E4'].value == expected
        assert sheet['P4'].value == '成交方式：EXW'
        assert sheet['E4'].alignment.wrap_text


@pytest.mark.parametrize('use_template', [True, False])
def test_truck_workbook_exports_whole_cartons_and_weights(use_template, monkeypatch, tmp_path):
    if not use_template:
        monkeypatch.setattr(shipping_bulk_truck, 'BULK_TEMPLATE', tmp_path / 'missing.xls')
    line = _line({
        'quantity': 1200, 'coefficient': 26, 'gross_weight': 3046.153846,
        'net_weight': 2965.384615, 'cbm': 2.345,
    }, 'CONTRACT', 'SO')
    assert (line['quantity'], line['cartons'], line['grossWeight'], line['netWeight']) == (1200, 46, 3036, 2956)
    legacy = {'quantity': 5, 'cartons': 2.5, 'grossWeight': 1.5, 'netWeight': 0.49, 'cbm': 0.125}
    content = render_bulk_xlsx({'header': {}, 'lines': [line, legacy]})
    if use_template:
        sheet = xlrd.open_workbook(file_contents=content).sheet_by_index(0)
        assert sheet.row_values(6, 7, 12) == [1200, 46, 3036, 2956, 2.345]
        assert sheet.row_values(7, 7, 12) == [5, 3, 2, 0, 0.125]
        assert sheet.row_values(19, 8, 11) == [49, 3038, 2956]
    else:
        sheet = load_workbook(io.BytesIO(content)).active
        assert [cell.value for cell in sheet[6][5:10]] == [1200, 46, None, 3036, 2956]
        assert [cell.value for cell in sheet[7][5:10]] == [5, 3, None, 2, 0]
        assert sheet['K6'].value == '=IF(OR(G6="",O6=""),"",G6*(O6/35.34))'
        assert sheet['K8'].value == '=SUM(K6:K7)'
        assert sheet['O7'].value == pytest.approx(0.125 / 3 * 35.34)
        assert [sheet[cell].value for cell in ('G8', 'I8', 'J8')] == [49, 3038, 2956]
