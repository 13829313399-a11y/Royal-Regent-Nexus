"""Internal comparison only. Never reconstruct missing prices from another package."""
import json
import re

from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter, quote_sheetname
from openpyxl.utils.cell import absolute_coordinate

from app.services.internal_quote_calculator import FREIGHT_ROUTE_DEFINITIONS
from app.services.internal_quote_edu_bom import EDU_ROUTE_BY_MOQ, edu_route_key

TITLE = "EDU三档对比"


def _mapping(source):
    if "结构化数据" not in source.sheetnames:
        return {}
    chunks = [row for row in source["结构化数据"].iter_rows(min_row=4, values_only=True)
              if row[0] == "customer_mapping" and row[1] == "quote"]
    try:
        chunks.sort(key=lambda r: int(r[8]))
        if not chunks or any(int(r[8]) != i or int(r[9]) != len(chunks) for i, r in enumerate(chunks, 1)):
            return {}
        data = json.loads("".join(r[10] for r in chunks))
        if isinstance(data, dict) and data.get("version") == "edu-v1" and isinstance(data.get("offer_cells"), dict):
            return data["offer_cells"]
    except (IndexError, ValueError, TypeError):
        pass
    return {}


def _new_sheet(book):
    sheet = book.create_sheet(TITLE)
    sheet.append(["EDU 包装与三档货价对比  ·  HKD / 件"])
    sheet.append(["各档引用本方案明细。价差按本方案报客价减本方案 10K 价，装箱、运费和倍率不同都会影响差额。"])
    sheet.append(["产品 / 方案版本", "装箱", "主箱 CUFT", "MOQ", "盐田路线", "倍率", "出厂价", "运费", "吊柜费", "货价", "较 10K 差额", "明细"])
    for i, width in enumerate((34, 14, 14, 10, 20, 10, 13, 12, 12, 14, 15, 16), 1):
        sheet.column_dimensions[get_column_letter(i)].width = width
    for i in (1, 2):
        sheet.merge_cells(start_row=i, end_row=i, start_column=1, end_column=12)
        sheet.row_dimensions[i].height = 26
    sheet["A1"].font = Font(name="微软雅黑", size=16, bold=True, color="0F766E")
    for cell in sheet[3]:
        cell.fill = PatternFill("solid", fgColor="0F766E")
        cell.font = Font(name="微软雅黑", color="FFFFFF", bold=True)
    sheet.row_dimensions[3].height = 23
    sheet.sheet_view.showGridLines = False
    sheet.freeze_panes = "B4"
    sheet.print_title_rows = "1:3"
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A3
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    return sheet


def append_comparison(target, source, names, index, label):
    sheet = target[TITLE] if index > 1 else _new_sheet(target)
    detail = source.worksheets[0]
    prefix = quote_sheetname(names[detail.title]) + "!"
    offers = _mapping(source)
    side = {}
    rows = {}
    for row in detail:
        if len(row) > 2 and row[1].value in ("运输方案", "运费", "吊柜费") and row[2].value == row[1].value:
            rows[row[1].value] = row[1].row
        for cell in row[3:-1]:
            if cell.value in ("装箱：", "CUFT:"):
                side[cell.value] = "=" + prefix + absolute_coordinate(row[cell.column].coordinate)
    labels = {key: title for key, title, *_ in FREIGHT_ROUTE_DEFINITIONS}
    start = sheet.max_row + 1
    rounded_prices = {}
    for offset, (moq, key) in enumerate(EDU_ROUTE_BY_MOQ.items()):
        n = start + offset
        refs = offers.get(str(moq))
        addr = refs[0] if isinstance(refs, list) and len(refs) == 1 else None
        fields = ["", side.get("装箱：", "—"), side.get("CUFT:", "—"), f"{moq // 1000}K", labels[key]]
        # Only a unique, issued intersection is authoritative. Legacy workbooks
        # may lack a tier or mapping. Keep the original and flag that row.
        valid = (isinstance(addr, str) and re.fullmatch(r"[A-Z]{1,3}[1-9]\d{0,5}", addr)
                 and "运输方案" in rows and "运费" in rows)
        if valid:
            price = detail[addr]
            col = price.column_letter
            header = detail[f"{col}{rows['运输方案']}"].value
            valid = (price.column >= 5 and header and edu_route_key({"name": header}) in ("", key)
                     and detail[f"B{price.row}"].value == f"报价（MOQ{moq // 1000}K）" and price.data_type == "f")
        if valid:
            rounded_prices[n] = f"ROUND({prefix}{absolute_coordinate(addr)},2)"
            fields.extend([f"={prefix}${col}${price.row - 2}", f"={prefix}$D${price.row}",
                           f"={prefix}${col}${rows['运费']}",
                           f"={prefix}${col}${rows['吊柜费']}" if "吊柜费" in rows else 0,
                           "=" + rounded_prices[n], "—"])
        else:
            fields.extend(["—"] * 4 + ["原表待核", "—"])
        sheet.append([*fields, "查看明细"])
        sheet.cell(n, 1).value = label
        sheet.cell(n, 1).data_type = "s"
        sheet.cell(n, 12).hyperlink = "#" + prefix + "A1"
        sheet.row_dimensions[n].height = 34
        for cell in sheet[n]:
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            cell.fill = PatternFill("solid", fgColor="F0FDFA" if index % 2 else "F1F5F9")
            cell.font = Font(name="微软雅黑", size=10, bold=cell.column == 10,
                             color="B45309" if not valid else "0F766E" if cell.column in (10, 12) else "334155")
            if cell.column in (3, 6, 7, 8, 9, 10, 11):
                cell.number_format = "0.0000" if cell.column in (3, 8, 9) else "0.00"
    # Sorting the comparison must never change which package supplies the baseline.
    if start + 2 in rounded_prices:
        for n, current in rounded_prices.items():
            sheet[f"K{n}"] = f"=ROUND({current}-{rounded_prices[start + 2]},2)"
    sheet.auto_filter.ref = f"A3:L{sheet.max_row}"
    sheet.print_area = f"A1:L{sheet.max_row}"
