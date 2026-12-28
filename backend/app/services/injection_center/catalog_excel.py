"""The only bulk write path for shared mold standards and plant machine corrections."""

from collections import Counter
from hashlib import sha256

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from . import catalog, excel
from .core_pull import NOT_REQUIRED, REQUIRED, normalized_size
from .engine import PLANTS, require

MACHINE_FIELDS = {
    "id": "机号",
    "rating": "机台机安",
    "core": "抽芯能力",
    "arm": "机械手",
    "fixture": "夹具",
    "kind": "机型",
    "workshop": "车间",
}
CAPABILITY = {"有": True, "无": False, "待核": None, "是": True, "否": False, "": None}
HEADS = {"catalog": catalog.FIELDS, "machines": MACHINE_FIELDS}


def machine_record(m):
    record = {k: m.get(k, "") for k in MACHINE_FIELDS}
    record["core"] = {True: "有", False: "无", None: "待核"}[m.get("core")]
    return record


def read_machine(record, data):
    m = data["machines"].get(record["id"])
    errors = {}
    if not m:
        errors["id"] = "机号不属于本厂，请先在机台资料新增"
    if not normalized_size(record["rating"]):
        errors["rating"] = "请填有效机安，如 14A"
    if record["core"] not in CAPABILITY:
        errors["core"] = "请填有、无或待核"
    for k, v in record.items():
        if len(v) > 1000:
            errors[k] = "内容过长"
    return {
        **record,
        "rating": normalized_size(record["rating"]),
        "core": CAPABILITY.get(record["core"]),
    }, errors


def title(kind, f):
    return "四厂工模资料" if kind == "catalog" else PLANTS[f] + "机台校正"


def workbook(kind, f, items):
    require(kind in HEADS, "请选择资料模板")
    require(len(items) <= 30000, "单次导出最多 30000 行")
    fields = HEADS[kind]
    wb = Workbook()
    sheet = wb.active
    sheet.title = title(kind, f)
    required = catalog.REQUIRED_FIELDS if kind == "catalog" else ("id", "rating")
    excel.put(sheet, [*fields.values(), "提示（无需填写）"])
    issues = []
    for item in items:
        record = item["values"]
        errors = dict(item.get("errors", {}))
        if kind == "machines" and not normalized_size(record.get("rating")):
            errors.setdefault("rating", "请核实实际机安")
        issues.append(errors)
        notes = dict(item.get("hints", {}))
        notes = {**errors, **notes}
        hints = " / ".join(f"{fields[k]} {v}" for k, v in notes.items() if k in fields)
        excel.put(sheet, [*[record.get(k) for k in fields], hints])

    def decorate(book):
        tab = book.active
        tab.column_dimensions[get_column_letter(len(fields) + 1)].width = 48
        tab.sheet_view.showGridLines = not items
        end = get_column_letter(len(fields))
        comments = {
            "mold": "每个工模一行，按文本保留开头的零。",
            "rating": "最低机安，例如 14A。机台小于工模机安时禁止排机。"
            if kind == "catalog"
            else "机台实际机安，例如 14A。请勿用吨位或机型代替。",
            "target": "白班和夜班合计，每日标准啤数。",
            "weight": "整啤净重，克。请与单件净重区分。",
            "water": "按百分比填写，例如 10%。",
            "coreRequirement": "请确认工模是否需要抽芯。",
            "arm": "按工模实际要求选择。原注中的特殊工艺请单独核实。"
            if kind == "catalog"
            else "填写设备实际能力。",
            "core": "未核实的机台请保留待核。",
            "fixture": "多种可用夹具以逗号隔开。"
            if kind == "machines"
            else "工模有夹具要求时填写。",
        }
        yellow = PatternFill("solid", fgColor="FFEA97")
        for j, k in enumerate(fields, 1):
            col = get_column_letter(j)
            if k in comments:
                tab.cell(1, j).comment = Comment(comments[k], "注塑排产中枢")
            if k in required:
                tab.cell(1, j).fill = PatternFill("solid", fgColor="1357A5")
                if not items:
                    tab.conditional_formatting.add(
                        f"{col}2:{col}30001",
                        FormulaRule(
                            formula=[
                                f'AND(COUNTA($A2:${end}2)>0,LEN(TRIM({col}2&""))=0)'
                            ],
                            fill=yellow,
                        ),
                    )
            if k == "water":
                tab.column_dimensions[col].number_format = "0.0#%"
            if k in ("mold", "id"):
                tab.column_dimensions[col].number_format = "@"
                tab.column_dimensions[col].width = 25
            if k in ("limits", "name"):
                tab.column_dimensions[col].width = 32
            opts = {
                "coreRequirement": [REQUIRED, NOT_REQUIRED],
                "core": ["有", "无", "待核"],
            }
            if kind == "catalog":
                opts["arm"] = ["无需", "单臂", "双臂"]
            if k in opts:
                d = DataValidation(
                    type="list",
                    formula1='"' + ",".join(opts[k]) + '"',
                    allow_blank=True,
                    showErrorMessage=True,
                )
                d.error = "请使用下拉选项"
                tab.add_data_validation(d)
                d.add(f"{col}2:{col}30001")
        for n, errors in enumerate(issues, 2):
            long = max(
                len(str(tab.cell(n, len(fields) + 1).value or "")),
                len(str(tab.cell(n, len(fields)).value or "")),
            )
            tab.row_dimensions[n].height = min(120, 22 + 16 * (long // 20))
            for j, k in enumerate(fields, 1):
                cell = tab.cell(n, j)
                if k in ("mold", "id"):
                    cell.number_format = "@"
                if k == "water":
                    cell.number_format = "0.0#%"
                if k in errors or (k in required and cell.value in (None, "")):
                    cell.fill = yellow
                    cell.font = Font(name="Microsoft YaHei", bold=True, color="764300")
        tab.sheet_view.zoomScale = 88
        tab.freeze_panes = "C2"
        tab.oddHeader.center.text = tab.title
        guide = book.create_sheet("填写说明")
        guide.sheet_view.showGridLines = False
        guide.append([tab.title + "　·　填写说明"])
        guide["A1"].font = Font(
            name="Microsoft YaHei", bold=True, size=14, color="FFFFFF"
        )
        guide["A1"].fill = PatternFill("solid", fgColor="203958")
        guide["A1"].alignment = Alignment(vertical="center", indent=1)
        guide.row_dimensions[1].height = 36
        for line in [
            "请在第一张表填写，黄色单元格需要补充或改正。最后一列提示仅供参考。",
            "必填列　" + "、".join(fields[k] for k in required),
            "每个编号只保留一行。编号列按文本填写，保留前导零。请填实际值，不要使用公式。",
            "机安按 14A 这样的格式填写。双色机等特殊要求请先核实真实规格。",
            *(
                [
                    "四厂共用一份参数，不填用料、单价、订单或厂区。",
                    "标准日产量含白夜两班。整啤与单件重量分别填写，单位为克。",
                    "水口比例用百分比或 0 至 1 的小数。工模不需要机械手时选“无需”。",
                    "机械手原注中的工艺要求请核实后录入备注。仅某台机装不下的，请在该厂机台资料登记禁用模具。",
                    "导入前先核对差异，选填项清空后会清除原值。",
                ]
                if kind == "catalog"
                else [
                    "本表仅更新当前厂区已有机台。停用状态、禁令、特殊限制不会被覆盖。",
                    "未确认的抽芯能力请保留待核。请核实机械手和可用夹具，多种夹具以逗号隔开。",
                ]
            ),
        ]:
            guide.append([line])
            n = guide.max_row
            cell = guide.cell(n, 1)
            cell.font = Font(
                name="Microsoft YaHei",
                bold=n == 3,
                color="1357A5" if n == 3 else "203958",
            )
            cell.fill = PatternFill(
                "solid", fgColor="EFF4FA" if n % 2 == 0 else "FFFFFF"
            )
            cell.alignment = Alignment(vertical="center", wrap_text=True, indent=1)
            guide.row_dimensions[n].height = 42
        guide.column_dimensions["A"].width = 105

    return excel.finish(wb, decorate=decorate)


def preview(db, f, data, raw, kind):
    require(kind in HEADS, "资料类型无效")
    heads = HEADS[kind]
    book = excel.load(raw)
    records = []
    try:
        sheet = book.worksheets[0]
        require(sheet.title == title(kind, f), "模板或厂区不符，请从本页下载")
        require(
            (sheet.max_row or 0) <= 30001 and (sheet.max_column or 0) <= len(heads) + 1,
            "资料列或行数超限",
        )
        it = sheet.iter_rows(max_col=len(heads) + 1)
        header = next(it, [])
        require(
            [c.value for c in header] == [*heads.values(), "提示（无需填写）"],
            "资料表头已变动，请重新下载模板",
        )
        for index, line in enumerate(it, 2):
            require(index <= 30001, "每次最多导入 30000 行")
            if all(c.value is None for c in line[:-1]):
                continue
            values = {k: catalog.clean(c.value) for k, c in zip(heads, line)}
            if kind == "catalog":
                values["mold"] = catalog.code(values["mold"])
                parsed, errors = catalog.validate(values)
            else:
                parsed, errors = read_machine(values, data)
            for k, c in zip(heads, line):
                if c.data_type in ("f", "e"):
                    errors[k] = "请改填实际值，不支持公式或错误值"
            key = next(iter(heads))
            records.append(
                {
                    "row": index,
                    "code": values[key],
                    "values": {
                        **values,
                        **{k: v for k, v in parsed.items() if k not in errors},
                    },
                    "errors": errors,
                }
            )
    finally:
        book.close()
    require(records, "没有可导入的资料")
    count = Counter(r["code"] for r in records)
    old = (
        catalog.lookup(db, catalog.SHARED, count)
        if kind == "catalog"
        else data["machines"]
    )
    for item in records:
        code = item["code"]
        errors = item["errors"]
        if code and count[code] > 1:
            errors[key] = "编号重复，请仅保留一行"
        before = old.get(code, {})
        if kind == "machines" and before:
            before = {k: before.get(k, None if k == "core" else "") for k in heads}
        item["diff"] = (
            {k: before.get(k) for k in heads if before.get(k) != item["values"].get(k)}
            if before and not errors
            else {}
        )
        item["state"] = (
            "待修正"
            if errors
            else "新增"
            if not before
            else "更新"
            if item["diff"]
            else "相同"
        )
    return {
        "type": kind,
        "rows": records,
        "summary": dict(Counter(r["state"] for r in records)),
        "digest": sha256(raw).hexdigest(),
        "fields": heads,
    }


def corrections(kind, f, rows):
    items = []
    for row in rows:
        if not row["errors"]:
            continue
        values = dict(row["values"])
        if kind == "machines" and "core" not in row["errors"]:
            values["core"] = machine_record(values)["core"]
        for k in row["errors"]:
            if "公式" in row["errors"][k]:
                values[k] = ""
        items.append({"values": values, "errors": row["errors"]})
    require(items, "没有待修正行")
    return workbook(kind, f, items)
