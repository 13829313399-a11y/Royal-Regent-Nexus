"""Factory-wide XLSX for the same classified schedule sources as the summary."""
from collections import defaultdict
from io import BytesIO
import re

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.services.carton_schedule_summary import EffectiveSchedule, classified, point, priority_key


COLUMNS = (
    ("客户", 21), ("当前分类", 17), ("排期分区", 14), ("订单类型", 14), ("合同号", 21),
    ("货号", 21), ("产品名称", 27), ("客户 PO", 19), ("SO 号", 19), ("数量", 13), ("装箱规则", 14),
    ("验货期", 23), ("客户走货期", 23), ("下单状态与变动说明", 48), ("关联采购单号", 40),
    ("来源文件", 36), ("原表页", 22), ("原表行号", 12), ("来源批次 ID", 40),
)
QUEUE_NAMES = {"ATTENTION": "当前需处理", "FUTURE": "后续待安排", "ORDERED": "已下单／历史"}
SECTION_NAMES = {"PENDING": "待下单", "SHIPPED": "已走货", "CANCELLED": "退单"}
TOTAL_TITLE = "全厂总表"
UNBOUND_TITLE = "未绑定客户"
INVALID_SHEET_NAME = re.compile(r"[\\/*?:\[\]]")
HEADER_FILL = PatternFill("solid", fgColor="0F766E")
HEADER_FONT = Font(bold=True, color="FFFFFF")
HEADER_ALIGNMENT = Alignment(vertical="center")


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


def export_values(item):
    source, row = item.source, item.source.row
    sheet, number = point(row)
    remarks = [item.label, *(f"{c['field']} {c['before'] or '未填'} → {c['after'] or '未填'}" for c in source.difference)]
    section = row.get("schedule_section")
    return (
        item.customer_label, QUEUE_NAMES[item.queue], SECTION_NAMES.get(section, section), row.get("order_type"),
        row.get("contract_no"), row.get("item_no"), row.get("product_name"), row.get("customer_po"),
        row.get("source_reference"), row.get("quantity"), row.get("carton_rule"),
        row.get("inspection_window") or row.get("source_inspection_window"),
        row.get("customer_due_date") or row.get("source_customer_due_date"), "\n".join(remarks),
        "、".join(o["order_no"] for o in item.orders), source.batch.original_filename, sheet, number, source.batch.id,
    )


def write_sheet(book, title, rows):
    sheet = book.create_sheet(title)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNS))}{len(rows) + 1}"
    header = []
    for index, (name, width) in enumerate(COLUMNS, 1):
        sheet.column_dimensions[get_column_letter(index)].width = width
        cell = text_cell(sheet, name)
        cell.fill, cell.font, cell.alignment = HEADER_FILL, HEADER_FONT, HEADER_ALIGNMENT
        header.append(cell)
    sheet.append(header)
    for values in rows:
        sheet.append(tuple(text_cell(sheet, value) if isinstance(value, str) else value for value in values))


def schedule_workbook(effective, context):
    customers = defaultdict(list)
    all_rows = []
    for item in sorted(classified(effective, context), key=priority_key):
        row = export_values(item)
        all_rows.append(row)
        customers[EffectiveSchedule.customer_code(item.source.row)].append(row)

    book = Workbook(write_only=True)
    write_sheet(book, TOTAL_TITLE, all_rows)
    used = {TOTAL_TITLE.casefold(), UNBOUND_TITLE.casefold()}
    for code in sorted(customers, key=lambda c: (not c, customers[c][0][0].casefold(), c)):
        rows = customers[code]
        write_sheet(book, sheet_title(rows[0][0], used) if code else UNBOUND_TITLE, rows)
    output = BytesIO()
    book.save(output)
    output.seek(0)
    return output
