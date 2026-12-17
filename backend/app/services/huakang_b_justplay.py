"""Huakang B Justplay report. One field mapping for intake and the Heyuan workbook."""
from dataclasses import dataclass
from decimal import Decimal
import re
from unicodedata import normalize

from fastapi import HTTPException

from app.services.order_workbook_bounds import worksheet_value_width

MAIN = "华康B"
SECTIONS = {MAIN: "在排订单", "问单": "问单", "华康B已验货": "已验货（走货另行确认）", "取消单": "取消单"}
ITEM = ["客出单日期", "订单类型", "生产单号", "Contract No."] + (
        "SO#/Reference P/O#: 客名 产品编号 产品中文名称 产品英文名称 "
        "數量 装箱 箱数 国家标准 说明书 贴纸 外箱贴纸 箱唛 布标规格 包装 日期码 是否上系统 放产日期 抽板日期 验货日期 "
        "客要求走货期 第三方公证行验货 验货结果 日期码2 备注 国家 子货号 报关货号 包装版本（原表） 验货状态 走货状态 "
        "出货日期（原表） 客Q货期（原表） 生产备注 备料备注 关联备料单 备料单余数 取消单余数 来源工作表 原表行号").split()
SUMMARY = [*ITEM[:2], *ITEM[3:14], "单价HK", "金额HK", "单价USD", "总金额USD",
           *ITEM[24:26], *ITEM[29:32], *ITEM[33:36], *ITEM[-2:]]
REQUIRED = ("订单编号 客名 客PO 来单日期 合同 货号 子货号 产品名称 版本 数量 装箱数 行Q期 截数期 货价(HK$) "
            "产值(万) 箱数 接单类型").split()


def label(value):
    return "".join(normalize("NFKC", str(value or "")).split())


def is_jp(tables):
    """Only the JP source report identifies the entire account. Never use a filename."""
    def matches(name, rows, _epoch):
        return bool(rows and len(rows[0]) > 4 and re.fullmatch({
            MAIN: "华康B车间JP客接单未完成报表",
            "问单": "华康B车间JP客问单排货报表",
            "华康B已验货": r"华康B车间JP客(?:[0-9]{4}年)?接单已验货排货报表",
            "取消单": "华康B车间JP客接单取消单报表",
        }[name], label(rows[0][4])))
    if not any(matches(*table) for table in tables):
        return False
    if not all(matches(*table) for table in tables):
        raise HTTPException(422, "JP 排货报表各分区的客户标题不一致，请核对原表")
    return True


def source_rows(sheet, height, width):
    identifiers = {"订单编号", "客名", "客PO", "合同", "货号", "子货号", "报关货号", "日期码"}
    columns = {}
    for number, cells in enumerate(sheet.iter_rows(max_row=height, max_col=width), 1):
        values = [cell.value for cell in cells]
        if number == 3:
            columns = {i: label(v) for i, v in enumerate(values) if label(v) in identifiers}
        elif number > 3:
            for i, key in columns.items():
                cell = cells[i]
                if cell.data_type == "e":
                    raise HTTPException(422, f"「{sheet.title}」第 {number} 行{key}含 Excel 错误，请核对原表")
                fmt = cell.number_format or ""
                if (type(cell.value) in (int, float) and float(cell.value).is_integer()
                        and re.fullmatch(r"0{1,255}", fmt)):
                    values[i] = str(int(cell.value)).zfill(len(fmt))
        yield tuple(values)


def native_sheets(book, *, include_history=False):
    from app.services.carton_procurement_imports import B_SCHEDULE_SCAN_ROWS
    if len(book.worksheets) > 24:
        raise HTTPException(422, "华康 B 排期工作表过多，请核对原文件")
    result = []
    for name in SECTIONS if include_history else (MAIN,):
        matches = [sheet for sheet in book.worksheets if label(sheet.title) == name]
        if not matches and name != MAIN:
            continue
        if len(matches) != 1 or matches[0].sheet_state != "visible":
            raise HTTPException(422, f"请上传 Justplay 排货报表，需有唯一可见的「{name}」工作表")
        sheet = matches[0]
        height, width = worksheet_value_width(book, sheet, B_SCHEDULE_SCAN_ROWS, 64,
            f"「{name}」工作表超出可读取范围，请拆分后重试", values_only_bounds=True)
        rows = list(source_rows(sheet, height, width)) if height and width else []
        result.append((name, rows, int(book.epoch.year == 1904)))
    return result


@dataclass
class Detail:
    number: int
    raw: tuple
    item: list
    price: Decimal | None
    amount: Decimal | None
    issues: list[str]

    def summary(self):
        s = self.item
        return [*s[:2], *s[3:14], self.price, self.amount, None, None,
                *s[24:26], *s[29:32], *s[33:36], *s[-2:]]


def details(name, rows, epoch):
    from app.services.carton_procurement_imports import _item_date_text, _number, _text
    headers = [label(v) for v in rows[2]] if len(rows) >= 3 else []
    invalid = [key for key in REQUIRED if headers.count(key) != 1]
    invalid.extend(k for k in ("箱唛", "日期码", "国家", "订单备注", "报关货号", "出货日期", "取消单余数",
                                "生产备注", "抽办货期", "客Q货期", "备注", "MO/转单") if headers.count(k) > 1)
    if invalid:
        raise HTTPException(422, f"「{name}」第 3 行表头缺少或重复字段 " + "、".join(invalid))
    for number, raw in enumerate(rows[3:], 4):
        if not any(v is not None and v != "" for v in raw):
            continue
        values = dict(zip(headers, raw))
        get = values.get
        so = _text(get("订单编号"))
        if so in {"汇总", "合计", "小计", "总计"} and not any(get(k) for k in ("客名", "合同", "客PO", "接单类型")):
            continue
        kind = _text(get("接单类型"))
        if not so or not kind or not _text(get("货号")):
            raise HTTPException(422, f"「{name}」第 {number} 行缺少订单编号、接单类型或货号，请核对原表")
        if (name == "问单" and kind != "问单") or (name == "取消单" and kind != "取消单"):
            raise HTTPException(422, f"「{name}」第 {number} 行接单类型与分区不符，请核对原表")
        price, output = _number(get("货价(HK$)")), _number(get("产值(万)"))
        if name == MAIN and kind == "正单" and any(v is not None and v < 0 for v in (price, output)):
            raise HTTPException(422, f"「{name}」第 {number} 行正单货价或产值为负数，请核对原表")
        amount = output * 10000 if output is not None else None
        inspection = "已验货" if name == "华康B已验货" else "未注明"
        note = _text(get("订单备注"))
        for field in ("备注", "MO/转单"):
            extra = _text(get(field))
            if extra and extra != note:
                note = "；".join(filter(None, (note, f"{field}：{extra}")))
        item = [get("来单日期"), kind, None, _text(get("合同")), so, _text(get("客PO")), _text(get("客名")),
                _text(get("货号")), get("产品名称"), None, get("数量"), get("装箱数"), get("箱数"), None,
                None, None, None, get("箱唛"), None, None, get("日期码"), None, None, get("抽办货期"),
                get("行Q期"), get("截数期"), None, None, None, note, get("国家"), _text(get("子货号")),
                _text(get("报关货号")), get("版本"), inspection, "待确认", get("出货日期"), get("客Q货期"),
                get("生产备注"), get("备料备注"), get("关联备料单(订单号)合同号"), get("备料单余数"),
                get("取消单余数"), name, number]
        issues = []
        if name == MAIN and kind == "正单":
            dates = [_item_date_text(get(key), epoch, iso_timestamp=True) for key in ("来单日期", "行Q期", "截数期")]
            if not all(dates):
                for key, value, original in zip(("来单日期", "行Q期", "截数期"), dates, (item[0], item[24], item[25])):
                    if not value:
                        issues.append(f"{key}缺失或格式不明（原值 {_text(original)[:60] or '空'}）")
            else:
                for key, value in zip(("来单日期", "行Q期"), dates[:2]):
                    if value > dates[2]:
                        issues.append(f"{key} {value} 晚于截数期 {dates[2]}")
            if not item[5]:
                issues.append("客 PO 为空，保留原订单编号")
            if price is None:
                issues.append("货价(HK$) 为空或无效")
            if amount is None:
                issues.append("产值(万) 为空或无效")
        yield Detail(number, raw, item, price, amount, issues)


def parse_native(tables):
    from app.services.carton_procurement_imports import _item_date_text, _parse_item_schedule, _text
    name, rows, epoch = tables[0]
    # Retain physical positions even across subtotals so previews, archive and ledger agree.
    projected = [[], [], ITEM] + [[] for _ in rows[3:]]
    commercial, warnings = {}, []
    for detail in details(name, rows, epoch):
        projected[detail.number - 1] = detail.item
        if detail.item[1] == "正单":
            received = _item_date_text(detail.item[0], epoch, iso_timestamp=True)
            commercial[detail.number] = dict(received_date=received, country=_text(detail.item[30]),
                date_code=_text(detail.item[20]), carton_mark=_text(detail.item[17]),
                unit_price_hkd=_text(detail.price), amount_hkd=_text(detail.amount))
            warnings.extend(f"华康B 第 {detail.number} 行 · {issue}" for issue in detail.issues)
    parsed = _parse_item_schedule([(name, projected, epoch)], huakang_b=True)
    if is_jp(tables):
        from app.services.carton_procurement_imports import B_SCHEDULE_SCAN_ROWS, MAX_IMPORT_ROWS
        counts = {MAIN: len(parsed["rows"])}
        if not counts[MAIN]:
            raise HTTPException(422, "华康B 主表没有排货明细")
        for section, raw, mode in tables[1:]:
            # Let the ITEM parser enforce the same section and type rules. Restore the
            # physical source coordinate after the synthetic partition heading.
            items = [detail.item for detail in details(section, raw, mode)]
            counts[section] = len(items)
            if not items:
                continue
            extra = _parse_item_schedule([(section, [[], [], ITEM, [SECTIONS[section]], *items], mode)], huakang_b=True)
            for key in ("rows", "huakang_b_history"):
                for row in extra[key]:
                    row["source_row"] = int(row["original_row"])
                    parsed[key].append(row)
            parsed["review_count"] += extra["review_count"]
        if sum(counts.values()) + 8 > B_SCHEDULE_SCAN_ROWS or len(parsed["rows"]) > MAX_IMPORT_ROWS:
            raise HTTPException(422, "JP 排期超过统一表可回读范围，请核对原表")
        parsed.update(jp_report=True, section_counts=counts, jp_complete=set(counts) == set(SECTIONS))
        missing = set(SECTIONS) - counts.keys()
        if missing:
            warnings.append("未提供" + "、".join(sorted(missing)) + "，无法完整核对旧单，请补齐原表")
    parsed.update(engine="huakang-b-justplay", business_details=commercial, source_warnings=warnings,
                  field_mappings=[dict(sheet=name, header_row=3, fields={"source_reference": "订单编号",
                    "customer_po": "客PO", "item_no": "子货号", "inspection_window": "行Q期", "customer_due_date": "截数期"})],
                  warnings=["按「华康B」页识别，汇总及其他页不计入在排。走货状态另行确认。"])
    return parsed


def jp_item_title(value):
    return label(value) in {"华康BJustplay|河源业务统一排期", "ITEM表|华康BJustplay·河源业务统一排期"}


def _main_trace(sheets):
    from app.services.carton_procurement_imports import _text
    data = next((raw for name, raw, _ in sheets if name == "原始_华康B"), [])
    headers = [label(h) for h in data[2]] if len(data) > 2 else []
    if any(headers.count(h) != 1 for h in ("来源工作表", "原表行号", "订单编号", "合同", "子货号", "客名", "接单类型")):
        raise HTTPException(422, "缺少 JP 原始主表的追溯列，请用原表重新生成")
    if any(headers.count(h) > 1 for h in ("备注", "MO/转单")):
        raise HTTPException(422, "JP 原始主表备注列重复，请核对")
    result = {}
    for values in data[3:]:
        if not any(values):
            continue
        record = dict(zip(headers, values))
        number = _text(record["原表行号"])
        if record["来源工作表"] != MAIN or not number or number in result:
            raise HTTPException(422, "原始_华康B 工作表行号重复或来源不明")
        result[number] = record
    return result


def read_jp_item(parsed, sheet, sheets):
    """Join the private commercial fields only after validating the matching row."""
    from collections import Counter
    from app.services.carton_procurement_imports import _item_date_text, _text, _number
    _, rows, epoch = sheet
    if not jp_item_title(rows[0][0]):
        return
    summaries = next((data for name, data, _ in sheets if name == "接单表"), [])
    if (len(summaries) < 4 or label(summaries[0][0]) not in {
            "接单表|华康BJustplay统一排期", "接单表|华康BJustplay·河源业务统一排期"}
            or list(map(label, summaries[2])) != list(map(label, SUMMARY))
            or list(map(label, rows[2])) != list(map(label, ITEM))):
        raise HTTPException(422, "JP 统一表缺少配套接单表或列顺序有变，请用原表重新生成")
    trace = _main_trace(sheets)
    commercial, warnings = {}, []
    counts = Counter()
    for row in [*parsed["rows"], *parsed["huakang_b_history"]]:
        n = row["source_row"]
        values = rows[n-1]
        summary = summaries[n-1] if n <= len(summaries) else []
        origin = row.get("original_sheet")
        if origin not in SECTIONS or len(summary) != len(SUMMARY) or any(
                _text(values[i]) != _text(summary[j]) for i, j in
                ((1, 1), (3, 2), (4, 3), (5, 4), (6, 5), (7, 6), (10, 9),
                 (11, 10), (31, 21), (33, 22), (43, 25), (44, 26))):
            raise HTTPException(422, f"JP 接单表和 ITEM 表第 {n} 行不一致，请用同一原表重新生成")
        counts[origin] += 1
        if origin == MAIN:
            source = trace.pop(_text(row.get("original_row")), None)
            if not source or any(_text(source[h]) != _text(values[i]) for h, i in (
                    ("订单编号", 4), ("合同", 3), ("子货号", 31), ("客名", 6), ("接单类型", 1))):
                raise HTTPException(422, f"JP 原始主表和 ITEM 表第 {n} 行无法对应，请用原表重新生成")
            note = row.get("note", "")
            for field in ("备注", "MO/转单"):
                extra = _text(source.get(field))
                if extra and extra != note and f"{field}：{extra}" not in note:
                    note = "；".join(filter(None, (note, f"{field}：{extra}")))
            row["note"] = note
        if origin != MAIN or row["order_type"] != "正单":
            continue
        price, amount = map(_number, summary[13:15])
        if any(value is not None and value < 0 for value in (price, amount)):
            raise HTTPException(422, f"接单表第 {n} 行港币单价或金额为负数，请核对")
        if price is None or amount is None:
            warnings.append(f"接单表第 {n} 行港币单价或金额缺失，请核对原件")
        commercial[n] = dict(received_date=_item_date_text(values[0], epoch, iso_timestamp=True),
            country=_text(values[30]), date_code=_text(values[20]), carton_mark=_text(values[17]),
            unit_price_hkd=_text(price), amount_hkd=_text(amount))
    if trace or not counts[MAIN]:
        raise HTTPException(422, "JP 原始主表和 ITEM 表行数不一致，请核对是否缺行")
    headings = {label(row[0]) for row in rows[3:] if row and not any(row[1:])}
    parsed.update(jp_report=True, section_counts=dict(counts), business_details=commercial,
                  source_warnings=warnings, jp_complete=all(label(name) in headings for name in SECTIONS.values()))
