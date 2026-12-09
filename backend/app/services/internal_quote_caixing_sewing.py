"""Dedicated Hua Xing / Playmates sewing sheets. Never add alternative plans together."""
from decimal import Decimal, InvalidOperation
from io import BytesIO
import re

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from app.services.internal_quote_sewing import is_sewing_labor

TITLE = "彩星车缝报价单 | Sewing Cost Sheet"
LABOR = "Die-cut & Sewing Labor & Handwork Labor"
HEADINGS = ("编号", "英文名称 / Description", "中文名称", "MOQ", "L/T", "每套用量", "单位", "单价 HK$", "损耗率", "每套成本 HK$")


def _text(value):
    return "" if value is None else str(value).strip()


def _number(value, label):
    try:
        number = Decimal(_text(value))
        if not number.is_finite() or number < 0:
            raise ValueError
        return number
    except (InvalidOperation, ValueError) as error:
        raise ValueError(f"{label}请填写非负数，公式请先在 Excel 中重算并保存") from error


def parse_plans(sheets, *, max_rows):
    plans = []
    for name, rows in sheets:
        def cell(r, c):
            return _text(rows[r - 1][c - 1]) if len(rows) >= r and len(rows[r - 1]) >= c else ""

        standard = cell(2, 2) == TITLE and cell(7, 6) == "每套用量"
        original = (cell(6, 2), cell(6, 4), cell(6, 6), cell(5, 7), cell(6, 8)) == (
            "Description", "MOQ", "Toy", "U/M", "(HK$)")
        if not standard and not original:
            continue
        if len(rows) > max_rows:
            raise ValueError(f"彩星车缝工作表 {name} 超过 {max_rows} 行，请拆分后导入")
        header = 7 if standard else 6
        sku = cell(5, 2) if standard else cell(8, 2).partition(" ")[0]
        default = _number(cell(3, 7) or "0.02", name + "材料损耗率") if standard else Decimal("0.02")
        groups = []
        group = None
        total = Decimal(0)
        for i in range(header + 1, len(rows) + 1):
            ref, en, cn, moq, lead, qty, unit, price, scrap, _ = (cell(i, j) for j in range(1, 11))
            label = f"{name} 第 {i} 行"
            # xlrd returns integer references as floats in legacy .xls workbooks.
            if original and re.fullmatch(r"\d+\.0+", ref):
                ref = ref.partition(".")[0]
            if original and (not ref.isdigit() or ref == "1"):
                continue
            if not qty and not price and not unit:
                if (standard and re.fullmatch(r"\d{2,}", ref) and isinstance(rows[i - 1][0], str) and (en or cn)
                        and not (re.search(r"\blabou?r\b", en, re.I) or "手工" in cn or "人工" in cn)) or (
                        original and ref == "2" and (en or cn)):
                    group = {"name": cn or en, "caixing_group_en": en, "caixing_plan": (cell(3, 2) or name) if name == "彩星车缝报价" else name,
                             "category": "clothes", "labor_rmb": 0, "materials": []}
                    groups.append(group)
                elif standard and (en or cn) and ref and en != LABOR:
                    raise ValueError(f"{label}缺少用量、单位或单价")
                continue
            if not ref and not (en or cn) and not qty and not price:
                continue
            if group is None or not (en or cn) or not unit:
                raise ValueError(f"{label}请填写部件、名称和单位")
            usage = _number(qty, label + "用量")
            if not usage:
                raise ValueError(f"{label}用量必须大于零")
            hkd = _number(price, label + "单价")
            labor = bool(re.search(r"\blabou?r\b", en, re.I) or is_sewing_labor(cn) or "及手工" in cn)
            rate = Decimal(0) if labor else (_number(scrap, label + "损耗率") if scrap else default)
            if rate > 1:
                raise ValueError(f"{label}损耗率请填 0% 至 100%")
            total += usage * hkd * (1 + rate)
            group["materials"].append({
                "item": cn or en, "part": "人工" if labor else "", "caixing_description": en,
                "caixing_moq": moq, "caixing_lead_time": lead, "caixing_unit": unit,
                "usage": float(usage), "unit_price_hkd": float(hkd), "unit_price_source_currency": "HKD",
                "markup": float(1 + rate), "extra_multiplier": 1, "source_row": i,
            })
        groups = [group for group in groups if group["materials"]]
        if not groups and len(sheets) == 1:
            raise ValueError("彩星车缝方案未填写材料或人工明细")
        if groups:
            plans.append({"sheet_name": name, "header_row": header, "sku": sku,
                          "row_count": sum(len(g["materials"]) for g in groups), "group_count": len(groups),
                          "total_hkd": f"{total:.4f}", "payload_fragment": {"quote_mode": "detail", "groups": groups}})
    return plans


def select_plan(preview, sheet):
    plans = preview.get("sewing_plans", [])
    if not plans and sheet is None:
        return
    choice = next((p for p in plans if p["sheet_name"] == sheet), None)
    if sheet is None and len(plans) == 1:
        choice = plans[0]
    if not choice:
        raise ValueError("请选择一份有效的彩星车缝方案")
    preview.update({key: choice[key] for key in ("sheet_name", "header_row", "row_count", "payload_fragment")})
    diff = preview["diff_summary"]
    diff.update(imported_rows=choice["row_count"], replace_result_rows=choice["row_count"],
                append_result_rows=diff["existing_rows"] + choice["row_count"])
    preview.pop("sewing_plans")


def write_sheet(workbook, sku="", product="", groups=None):
    blank = groups is None
    if blank:
        groups = [{"caixing_group_en": f"部件 {i} 英文名", "name": f"部件 {i} 中文名",
                   "materials": [{} for _ in range(n)] + [{"caixing_description": LABOR, "item": "裁床、车缝及手工", "part": "人工"}]}
                  for i, n in enumerate((16, 12, 7, 5), 1)]
    sheet = workbook.create_sheet("车缝方案" if blank else "彩星车缝报价")
    sheet.freeze_panes = "D8"
    sheet.sheet_view.showGridLines = False
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight = 1, 0
    sheet.print_title_rows = "1:7"
    for col, width in zip("ABCDEFGHIJ", (9, 48, 30, 12, 12, 13, 10, 15, 12, 17)):
        sheet.column_dimensions[col].width = width

    def line(r, values, fill, bold=False):
        sheet.row_dimensions[r].height = 29 if r == 2 else 22
        for j in range(1, 11):
            c = sheet.cell(r, j)
            if j <= len(values):
                c.value = values[j - 1]
                if isinstance(c.value, str):
                    c.data_type = "s"
            c.fill = PatternFill("solid", fgColor=fill)
            c.font = Font(name="Microsoft YaHei", size=13 if r == 2 else 10, bold=bold,
                          color="FFFFFF" if fill == "153B55" else "153B55" if bold else "12639C")
            c.alignment = Alignment(vertical="center")
            if j in (6, 8, 10):
                c.number_format = "0.0000"
            elif j == 9:
                c.number_format = "0.00%"

    line(2, ["", TITLE], "153B55", True)
    sheet.merge_cells("B2:J2")
    line(3, ["", groups[0].get("caixing_plan") or "车缝方案", "", "", "", "材料损耗率", .02, "", "合计 HK$"], "DBEAF2", True)
    sheet.merge_cells("B3:E3")
    line(4, ["", "每个方案使用独立工作表，按部件填中英文名称、用量、单位和港币单价。材料按损耗率计价，人工不计损耗。"], "F1F6FA")
    sheet.merge_cells("B4:J4")
    line(5, ["货号", sku, "品名", product], "DBEAF2", True)
    sheet.merge_cells("D5:J5")
    line(7, HEADINGS, "153B55", True)
    r, count = 8, 0
    subtotals = []
    for i, group in enumerate(groups, 1):
        line(r, [f"{i:02d}", group.get("caixing_group_en"), group.get("name")], "FFE9AC", True)
        first = r + 1
        for row in group["materials"]:
            r += 1
            count += 1
            labor = is_sewing_labor(row.get("item"), row.get("part"))
            line(r, [count, row.get("caixing_description"), row.get("item"), row.get("caixing_moq"),
                     row.get("caixing_lead_time"), row.get("usage"), row.get("caixing_unit"),
                     row.get("unit_price_hkd")], "F1F6FA" if r % 2 else "FFFFFF")
            sheet[f"I{r}"] = 0 if labor else (f'=IF(COUNT(F{r},H{r})=2,$G$3,"")' if blank else round(float(row["markup"]) - 1, 8))
            sheet[f"J{r}"] = f'=IF(COUNT(F{r},H{r})=2,F{r}*H{r}*(1+I{r}),"")'
        r += 1
        line(r, ["", f"部件 {i} 小计"], "D5ECE7", True)
        sheet[f"J{r}"] = f"=SUM(J{first}:J{r-1})"
        subtotals.append(f"J{r}")
        r += 1
    line(r, ["", "车缝合计 HK$"], "153B55", True)
    sheet[f"J{r}"] = "=" + "+".join(subtotals)
    sheet["J3"] = f"=J{r}"


def append_sewing_sheet(workbook, sku, product, calculation):
    """Build the editable selected plan from approved rows, never from the attachment."""
    groups = {}
    for row in [*calculation.get("line_breakdown", []), *calculation.get("pricing_breakdown", [])]:
        if row.get("category", "clothes") != "clothes" or row.get("kind") not in {
                "sewing_material", "sewing_labor", "sewing_quick"}:
            continue
        label = row.get("group") or row.get("doll_name") or "车衣"
        key = (row.get("caixing_plan"), row.get("caixing_group_en"), label)
        group = groups.setdefault(key, {"name": label, "caixing_plan": row.get("caixing_plan"),
                                       "caixing_group_en": row.get("caixing_group_en"), "materials": []})
        labor = row.get("cost_kind") == "labor" or row["kind"] == "sewing_labor"
        usage = Decimal(str(row.get("usage") or 1)) or Decimal(1)
        amount = Decimal(str(row.get("amount_hkd") or 0))
        markup = Decimal(str(row.get("markup") or 1)) if row.get("caixing_plan") and not labor else Decimal(1)
        price = Decimal(str(row.get("caixing_unit_price_hkd") or 0))
        if abs(usage * price * markup - amount) > Decimal("0.00005"):
            price = amount / usage / markup
        group["materials"].append({**row, "usage": float(usage), "unit_price_hkd": float(price),
                                   "markup": float(markup), "caixing_unit": row.get("caixing_unit") or "Pc",
                                   "item": row.get("item") or label, "part": "人工" if labor else ""})
    if groups:
        write_sheet(workbook, sku, product, list(groups.values()))


def download_template():
    workbook = Workbook()
    workbook.remove(workbook.active)
    write_sheet(workbook)
    stream = BytesIO()
    workbook.save(stream)
    return stream.getvalue()
