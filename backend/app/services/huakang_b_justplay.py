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
                                "生产备注", "抽办货期", "客Q货期") if headers.count(k) > 1)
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
        item = [get("来单日期"), kind, None, _text(get("合同")), so, _text(get("客PO")), _text(get("客名")),
                _text(get("货号")), get("产品名称"), None, get("数量"), get("装箱数"), get("箱数"), None,
                None, None, None, get("箱唛"), None, None, get("日期码"), None, None, get("抽办货期"),
                get("行Q期"), get("截数期"), None, None, None, get("订单备注"), get("国家"), _text(get("子货号")),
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


def parse_native(sheet):
    from app.services.carton_procurement_imports import _item_date_text, _parse_item_schedule, _text
    name, rows, epoch = sheet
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
    parsed.update(engine="huakang-b-justplay", business_details=commercial, source_warnings=warnings,
                  field_mappings=[dict(sheet=name, header_row=3, fields={"source_reference": "订单编号",
                    "customer_po": "客PO", "item_no": "子货号", "inspection_window": "行Q期", "customer_due_date": "截数期"})],
                  warnings=["按「华康B」页识别，汇总及其他页不计入在排。走货状态另行确认。"])
    return parsed
