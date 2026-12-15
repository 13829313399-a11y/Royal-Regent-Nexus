"""Synthetic statements only. No supplier files or database required."""
from datetime import date
from io import BytesIO

import pytest
import xlwt
from fastapi import HTTPException
from openpyxl import Workbook
from openpyxl.utils.datetime import to_excel

from app.services.carton_dongkang_reader import parse_statement


def _book(changes=None, *, legacy=False, sheet="对账单", second=False):
    data = [
        ["河源东康纸品有限公司"],
        ["TO：华康塑胶制品（东源）有限公司（A） 日期：2024/2/29"],
        ["送货日期", "送货单编号", "金额（RMB）", "重量（KG）", "备注"],
        [to_excel(date(2024, 2, 1)) + 0.25, 12, 9.99, 2.12345],
        ["2024年2月3日", "0013", "0.01", 1],
        ["合计总金额（RMB）：", None, 10, 3.12345],
        ["扣宿舍房租（RMB）：", None, 3],
        ["扣电费（RMB):"],
        ["本月合计总金额（RMB）：", None, 7],
    ]
    for (r, c), value in (changes or {}).items():
        data[r - 1].extend([None] * max(0, c - len(data[r - 1])))
        data[r - 1][c - 1] = value
    output = BytesIO()
    if legacy:
        book = xlwt.Workbook()
        book.add_sheet("发票").write(0, 0, "不计入")
        ws = book.add_sheet(sheet)
        for i, row in enumerate(data):
            for j, value in enumerate(row):
                if (i, j) == (3, 1):
                    ws.write(i, j, value, xlwt.easyxf(num_format_str="0000"))
                else:
                    ws.write(i, j, value)
    else:
        book = Workbook()
        book.active.title = "发票"
        book.active["A1"] = "=1/0"
        ws = book.create_sheet(sheet)
        for row in data:
            ws.append(row)
        ws["B4"].number_format = "0000"
        if second:
            book.create_sheet("对帐单")
    book.save(output)
    return output.getvalue()


def _read(content, filename="模拟.xlsx", factory="huakang-a", period="2024-02", currency="CNY"):
    return parse_statement(content, filename, factory, period, currency)


@pytest.mark.parametrize("legacy,sheet", [(True, "对帐单"), (False, "对账单")])
def test_dates_and_original_document_numbers(legacy, sheet):
    result = _read(_book(legacy=legacy, sheet=sheet), "模拟.xls" if legacy else "模拟.xlsx")
    assert result == {
        "sheet": sheet,
        "rows": [
            dict(row=4, date="2024-02-01", document_no="0012", amount="9.99", weight="2.12345"),
            dict(row=5, date="2024-02-03", document_no="0013", amount="0.01", weight="1"),
        ],
        "deductions": [dict(row=7, label="扣宿舍房租", amount="3.00")],
        "gross": "10.00",
        "net": "7.00",
    }


def test_no_deduction_and_optional_weight():
    result = _read(_book({
        (2, 1): "TO:华兴玩具制品(河源)有限公司 日期:2024-02-29",
        (3, 4): None, (4, 4): None, (5, 4): None, (6, 4): None,
        (7, 1): None, (7, 3): None, (9, 1): None, (9, 3): None,
    }), factory="huaxing")
    assert result["deductions"] == []
    assert result["gross"] == result["net"] == "10.00"
    assert result["rows"][0]["weight"] is None


def test_split_heading_and_swapped_columns():
    result = _read(_book({
        (2, 1): "TO:华康(A)", (2, 2): "日期：", (2, 3): date(2024, 2, 29),
        (3, 2): "金额（CNY）", (3, 3): "送货单号",
        (4, 2): 9.99, (4, 3): "DN-01", (5, 2): 0.01, (5, 3): "DN-02",
        (6, 2): 10, (6, 3): None, (7, 2): 3, (7, 3): None,
        (9, 2): 7, (9, 3): None,
    }))
    assert [r["document_no"] for r in result["rows"]] == ["DN-01", "DN-02"]


@pytest.mark.parametrize("changes,reason", [
    ({(1, 1): "其他纸品有限公司"}, "供应商"),
    ({(2, 1): "TO:华康(A) 日期:2024-03-01"}, "月份"),
    ({(2, 1): "TO:华康(B) 日期:2024-02-29"}, "厂区"),
    ({(2, 1): "TO:华康 日期:2024-02-29"}, "厂区"),
    ({(3, 3): "金额（USD）"}, "币种"),
    ({(3, 5): "金额（USD）"}, "币种"),
    ({(3, 5): "送货日期"}, "重复"),
    ({(4, 1): "2024-03-01"}, "月份"),
    ({(5, 2): " "}, "单号"),
    ({(5, 3): "NaN"}, "金额"),
    ({(5, 3): "1.222"}, "精确到分"),
    ({(5, 4): "不详"}, "重量"),
    ({(6, 3): 11}, "货款"),
    ({(6, 4): 1}, "重量"),
    ({(7, 3): "abc"}, "金额"),
    ({(7, 3): "=1+2"}, "缓存"),
    ({(7, 3): -3}, "正数"),
    ({(7, 1): "其他扣减"}, "无法识别"),
    ({(8, 4): 1}, "位置"),
    ({(9, 3): 6}, "净额"),
    ({(9, 1): None, (9, 3): None}, "缺少"),
])
def test_invalid_rows(changes, reason):
    with pytest.raises(HTTPException) as error:
        _read(_book(changes))
    assert error.value.status_code == 422
    assert reason in error.value.detail


@pytest.mark.parametrize("options", [
    {"factory": "huakang-b"}, {"period": "2024-01"}, {"currency": "USD"},
    {"filename": "模拟.xls"}, {"filename": "模拟.csv"},
])
def test_wrong_target_or_file_type(options):
    with pytest.raises(HTTPException) as error:
        _read(_book(), **options)
    assert error.value.status_code == 422


def test_sheet_and_file_limits():
    for content in (_book(sheet="别的表"), _book(second=True), b"PK", b"x" * (5 * 1024**2 + 1)):
        with pytest.raises(HTTPException) as error:
            _read(content)
        assert error.value.status_code == 422


def test_legacy_uncached_formula():
    with pytest.raises(HTTPException) as error:
        _read(_book({(8, 3): xlwt.Formula("2+2")}, legacy=True), "模拟.xls")
    assert "缓存" in error.value.detail
