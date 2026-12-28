"""Factory-wide XLSX for the same classified schedule sources as the summary."""
from collections import defaultdict
from io import BytesIO
import re

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.services.carton_schedule_summary import WORK_QUEUES, EffectiveSchedule, check_version, displayed, point, priority_key, summary_version
from app.services.carton_schedule_display_evidence import field_reason


COLUMNS = (
    ("客户", 21), ("当前分类", 17), ("排期分区", 14), ("订单类型", 14), ("合同号", 21),
    ("货号", 21), ("产品名称", 27), ("客户 PO", 19), ("SO 号", 19), ("数量", 13), ("装箱规则", 14),
    ("验货期", 23), ("客户走货期", 23), ("下单状态与变动说明", 48), ("关联采购单号", 40),
    ("来源文件", 36), ("原表页", 22), ("原表行号", 12), ("来源批次 ID", 40), ("折叠旧批次数", 14), ("来源摘要", 42), ("字段核对", 52),
)
QUEUE_NAMES = {"ATTENTION": "当前需处理", "DATA_ISSUE": "仅原表核对", "FUTURE": "后续待安排", "ORDERED": "已下单／历史"}
SECTION_NAMES = {"PENDING": "待下单", "SHIPPED": "已走货", "CANCELLED": "退单"}
TOTAL_TITLE = "全厂总表"
UNBOUND_TITLE = "未绑定客户"
AUDIT_TITLE = "原表核对"
INVALID_SHEET_NAME = re.compile(r"[\\/*?:\[\]]")
HEADER_FILL = PatternFill("solid", fgColor="0F766E")
HEADER_FONT = Font(bold=True, color="FFFFFF")
HEADER_ALIGNMENT = Alignment(vertical="center")
EXCEL_CELL_LIMIT = 32_767


def sheet_title(label, used):
    label = INVALID_SHEET_NAME.sub(" ", ILLEGAL_CHARACTERS_RE.sub("", label))
    label = " ".join(label.split()).strip("'") or "客户"
    index = 1
    while True:
        suffix = "" if index == 1 else f" ({index})"
        base = label.encode("utf-16-le")[:2 * (31 - len(suffix))].decode("utf-16-le", errors="ignore").rstrip(" '")
        name = (base or "客户") + suffix
        if name.casefold() not in used:
            used.add(name.casefold())
            return name
        index += 1


def text_cell(sheet, value):
    cell = WriteOnlyCell(sheet, value=ILLEGAL_CHARACTERS_RE.sub("", value))
    # Explicit OOXML text preserves leading zeros and treats all formula-like prefixes as data.
    cell.data_type = "s"
    return cell


def export_remarks(item):
    note = item.source.row.get("note")
    status = [item.display_label, *(f"{c['field']} {c['before'] or '未填'} → {c['after'] or '未填'}" for c in item.changes)]
    original = [f"原表备注：{note}"] if note else []
    warnings = []
    inventory = []
    if "暂停" in str(note or ""):
        warnings.append("暂停 · 下单前核实")
    if item.mother_hint:
        warnings.append(f"先核实母单 {item.mother_hint['contract_no']}（{item.mother_hint['order_no']}）")
        for stock in item.mother_hint["stock"]:
            inventory.append(f"母合同库存 {stock['packaging_type']} 入库 {stock['inbound']} / 出库 {stock['outbound']} / "
                             f"期初 {stock['opening']} / 净结存 {stock['balance']} {stock['unit']}")

    text = "\n".join([*status, *original, *warnings, *inventory])
    if len(text) <= EXCEL_CELL_LIMIT // 2:
        return text
    text = ILLEGAL_CHARACTERS_RE.sub("", text)
    if len(text.encode("utf-16-le")) <= 2 * EXCEL_CELL_LIMIT:
        return text

    # Only overflow rows move the purchase warnings ahead of unbounded source text.
    priority = "\n".join([*warnings, *status, *inventory, *original])
    suffix = "…（内容已截断，请回系统核对）"
    budget = 2 * (EXCEL_CELL_LIMIT - len(suffix))
    encoded = ILLEGAL_CHARACTERS_RE.sub("", priority).encode("utf-16-le")
    return encoded[:budget].decode("utf-16-le", errors="ignore") + suffix


def export_values(item, *, member=False):
    source, row = item.source, item.source.row
    sheet, number = point(row)
    section = row.get("schedule_section")
    fields = "；".join(reason for field, state in (source.fields or {}).items() if (reason := field_reason(field, state)))
    source_note = f"见折叠成员证据页 · {source.batch.id}/{sheet}/{number}" if item.folded and not member else ""
    return (
        item.customer_label, QUEUE_NAMES[item.queue], SECTION_NAMES.get(section, section), row.get("order_type"),
        row.get("contract_no"), row.get("item_no"), row.get("product_name"), row.get("customer_po"),
        row.get("source_reference"), row.get("quantity"), row.get("carton_rule"),
        row.get("inspection_window") or row.get("source_inspection_window"),
        row.get("customer_due_date") or row.get("source_customer_due_date"), export_remarks(item),
        "、".join(o["order_no"] for o in item.orders), source.batch.original_filename, sheet, number, source.batch.id,
        len({old.source.batch.id for old in item.folded}) if not member else 0, source_note, fields,
    )


def write_sheet(book, title, rows, columns=COLUMNS):
    sheet = book.create_sheet(title)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{len(rows) + 1}"
    header = []
    for index, (name, width) in enumerate(columns, 1):
        sheet.column_dimensions[get_column_letter(index)].width = width
        cell = text_cell(sheet, name)
        cell.fill, cell.font, cell.alignment = HEADER_FILL, HEADER_FONT, HEADER_ALIGNMENT
        header.append(cell)
    sheet.append(header)
    for values in rows:
        sheet.append(tuple(text_cell(sheet, value) if isinstance(value, str) else value for value in values))


def schedule_workbook(effective, context, *, refs=None, expected_version=""):
    customers = defaultdict(list)
    all_rows, evidence, audit_rows = [], [], []
    items = displayed(effective, context, refs)
    check_version(summary_version(effective, context, items), expected_version)
    for item in sorted(items, key=priority_key):
        row = export_values(item)
        if item.queue in WORK_QUEUES:
            all_rows.append(row)
            customers[EffectiveSchedule.customer_code(item.source.row)].append(row)
        else:
            audit_rows.append(row)
        if item.folded:
            sheet, number = point(item.source.row)
            representative = f"{item.source.batch.id}/{sheet}/{number}"
            evidence.append((representative, "代表行", *export_values(item, member=True)))
            evidence.extend((representative, "旧批次成员", *export_values(old, member=True)) for old in item.folded)

    book = Workbook(write_only=True)
    write_sheet(book, TOTAL_TITLE, all_rows)
    evidence_title = "折叠成员证据"
    if refs is not None:
        write_sheet(book, evidence_title, evidence, (("代表行坐标", 54), ("成员类型", 16), *COLUMNS))
    if audit_rows:
        write_sheet(book, AUDIT_TITLE, audit_rows)
    used = {title.casefold() for title in (TOTAL_TITLE, UNBOUND_TITLE, evidence_title, AUDIT_TITLE)}
    for code in sorted(customers, key=lambda c: (not c, customers[c][0][0].casefold(), c)):
        rows = customers[code]
        write_sheet(book, sheet_title(rows[0][0], used) if code else UNBOUND_TITLE, rows)
    output = BytesIO()
    book.save(output)
    output.seek(0)
    return output
