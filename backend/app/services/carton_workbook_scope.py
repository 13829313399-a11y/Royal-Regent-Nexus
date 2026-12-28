"""Check the entire archived workbook in the file worker, separately from demand parsing."""
from io import BytesIO
import logging
import re

from openpyxl import load_workbook

from app.services.customer_order_history_layout import COMMON, key
from app.services.order_workbook_bounds import worksheet_value_width

log = logging.getLogger(__name__)
_ID = ("contract_no", "reference_no", "po_no", "product_no")
_EXTRA = {"订单编号": "reference_no", "客po": "po_no", "客戶": "customer_name",
          "客戶名稱": "customer_name", "客户名": "customer_name", "customer": "customer_name",
          "customername": "customer_name", "客户简称": "customer_name"}


def _field(value):
    # Generated trace columns retain the source column letter, e.g. "G · 客名".
    header = key(re.sub(r"^[A-Z]{1,3} *· *", "", str(value or "")))
    return COMMON.get(header) or _EXTRA.get(header)


def _matches(row, fields, belongs, *, item=False, known=None, converted=False):
    customers = [value for field, value in zip(fields, row) if field == "customer_name"]
    labels = [v for v in customers if v is not None and str(v).strip()]
    if labels:
        return all(belongs(value) for value in labels)
    data = {field: str(value or "").strip() for field, value in zip(fields, row) if field in _ID}
    identity = tuple(data.get(k, "") for k in _ID)
    if not any(identity):
        # Section boundaries and formatting are not orders. Unattributed price
        # or quantity rows on an annex cannot establish ownership.
        return (item and not customers) or sum(v not in ("", None) for v in row) <= 1
    if item:
        # Some customer-specific originals have no customer column. The converter
        # also preserves their blanks on an explicitly scoped generated workbook.
        return not customers or converted
    return bool(known and identity in known and identity[-1] and any(identity[:-1]))


def _rows(book, sheet, limit):
    height, width = worksheet_value_width(book, sheet, limit, 256, "请核对原表范围", values_only_bounds=True)
    if height and width:
        yield from sheet.iter_rows(max_row=height, max_col=width, values_only=True)


def _annex(book, sheet, limit, belongs, *, known=None):
    fields = None
    for n, row in enumerate(_rows(book, sheet, limit), 1):
        if fields is None:
            candidate = [_field(v) for v in row]
            if "customer_name" in candidate or ("product_no" in candidate and set(candidate).intersection(_ID[:-1])):
                fields = candidate
                continue
            values = [v for v in row if v not in ("", None)]
            if not values:
                continue
            # Permit only non-order headings, aggregate totals and the documented
            # exchange-rate control before a trace / review table starts.
            title = str(values[0])
            total = (re.search(r"(?:汇总|合计|总计|小计)$", title) and len(values) <= 2
                     and (len(values) == 1 or isinstance(values[1], (int, float))))
            heading = ("河源业务统一排期" in title or " ｜ 原表明细" in title or title.endswith("附页"))
            rate = (sheet.title in ("接单表", "正单评审表") and len(values) in (2, 3)
                    and values[1] == "汇率（港币/美元）" and (len(values) == 2 or isinstance(values[2], (int, float))
                    or values[2] == '=IF(接单表!P1="","",接单表!P1)'))
            if n == 1 and (total or heading and (len(values) == 1 or rate)):
                continue
            notes = ("对应原表列名", "台账导出明细", "仅保留原表明细", "港币单价取原货价", "数量为台账订单量")
            if n == 2 and len(values) == 1 and title.startswith(notes):
                continue
            return False
        elif not _matches(row, fields, belongs, known=known):
            return False
    return True


def _guide(book, sheet, limit, heading):
    rows = _rows(book, sheet, limit)
    first = next(rows, ())
    return (tuple(first[:3]) == heading and len(first) == 3
            and not any(_field(cell) == "customer_name" for row in rows for cell in row))


def sales_book(info, rows, factory, code, belongs, complete, limit):
    plans = {plan.title: plan for plan in info["plans"]}
    known = {tuple(str(row["data"].get(k) or "").strip() for k in _ID) for row in rows}
    book = load_workbook(BytesIO(info["plain"]), read_only=True, keep_links=False)
    try:
        converted = complete and "映射说明" in book.sheetnames
        for sheet in book:
            plan = plans.get(sheet.title)
            if plan:
                fields = [_field(header) or field for header, field in zip(plan.headers, plan.fields)]
                for row in sheet.iter_rows(min_row=plan.header + 1, max_row=plan.rows,
                                           max_col=len(fields), values_only=True):
                    if not _matches(row, fields, belongs, item=plan.role == "item", known=known, converted=converted):
                        return False
            elif converted and sheet.title == "映射说明":
                if not _guide(book, sheet, limit, ("河源统一排期 · 转换来源", factory, code)):
                    return False
            elif converted and re.fullmatch(r"原表明细[0-9]+", sheet.title):
                if not _annex(book, sheet, limit, belongs, known=known):
                    return False
            else:
                return False
        return True
    finally:
        book.close()


def with_b_scope(parsed, content):
    """A review-only source must not invalidate the warehouse publication."""
    from app.services.carton_procurement_imports import B_SCHEDULE_SCAN_ROWS
    from app.services.carton_schedule_tracking import normalized
    from app.services.huakang_b_justplay import SECTIONS, label

    parsed["workbook_scope"] = "review"
    native = parsed.get("engine") == "huakang-b-justplay"
    names = {normalized(r["source_customer_name"]) for r in (*parsed["rows"], *parsed["huakang_b_history"])}
    if not names or "" in names:
        return parsed
    if parsed.get("jp_report"):
        names.update(("jp", "justplay", "just play"))
    primary = set(SECTIONS) if native else {"ITEM表"}
    extra = ({"接单汇总", "每月生意额情况", "车衣部", "车衣部已验货", "条件格式规则(取消)"} if native else
             {"接单表", "正单评审表", *("原始_" + s for s in SECTIONS)})
    try:
        book = load_workbook(BytesIO(content), read_only=True, keep_links=False)
        try:
            for sheet in book:
                title = label(sheet.title)
                if title in primary:
                    # These sheets are mapped row by row, including historical JP sections.
                    continue
                if title == "映射说明" and not native:
                    if not _guide(book, sheet, B_SCHEDULE_SCAN_ROWS, ("华康B · 来源核对", "明细行数", "说明")):
                        return parsed
                elif title not in extra or not _annex(
                        book, sheet, B_SCHEDULE_SCAN_ROWS, lambda value: normalized(value) in names):
                    return parsed
            parsed["workbook_scope"] = "verified"
        finally:
            book.close()
    except Exception:
        log.warning("Could not determine whole-file ownership for Huakang B")
    return parsed
