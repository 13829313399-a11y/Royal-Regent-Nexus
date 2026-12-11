"""Standard month-opening purchase workbook; parsed by the isolated file worker."""
from datetime import datetime
from io import BytesIO
from pathlib import Path

from fastapi import HTTPException
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

from app.services.order_workbook_bounds import worksheet_value_width

SHEET = "在途采购期初"
FIELDS = {
    "cutoff": "月首切账日", "order_no": "原采购单号", "customer": "客户名称或编码",
    "contract_no": "合同号", "item_no": "货号", "customer_po": "客户PO",
    "order_date": "原下单日期", "due_date": "交期", "packaging_type": "纸品类型",
    "paper_quality": "纸质", "specification": "规格", "dimension_unit": "尺寸单位",
    "unit": "计量单位", "ordered_quantity": "原订纸品数量", "received_quantity": "切账前已收数量",
    "unit_price": "单价", "currency": "币种", "kind": "订单类型", "product_quantity": "产品订单数量",
    "source_line": "原单纸品行号", "requester": "原申请人", "workshop": "领用车间",
}
def template():
    book = Workbook()
    sheet = book.active
    sheet.title = SHEET
    sheet.append(list(FIELDS.values()))
    sheet.freeze_panes = "C2"
    for cell in sheet[1]:
        cell.font = Font(bold=True)
        column = sheet.column_dimensions[cell.column_letter]
        column.width = 21
        column.number_format = "@"
    notes = book.create_sheet("填写说明")
    for message in (
        "在台账选好厂区，一行一条原采购纸品，同一张单重复填写表头资料。六厂均使用本厂原东康身份。",
        "只填月首交接时尚有余量的采购单。多纸品订单可含已收齐的行。原订减切账前已收即为待收，已发在路上仍算待收。",
        "原采购单号、客户、合同、货号与客户PO按文本填写，保留前导零。客户PO及产品订单数量可留空；产品数量不等于纸品数量。",
        "日期填年-月-日。未收填 0；每行填写原单单价、原币种、尺寸单位和计量单位，不混算个、张、套。",
        "订单类型留空为正单，也可填样板或杂单。正单必填客户、合同、货号。同一原单的多条纸品按原行顺序填写。",
        "同单纸品明细完全相同时，按原件填写不同原行号。样板、杂单可填原申请人及本厂已维护的领用车间。",
        "确认后从收料入库的待收订单续收。导入本身只恢复采购进度，库存结余与期初往来分别办理。",
    ):
        notes.append([message])
    notes.column_dimensions["A"].width = 110
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def read_file(filename, content):
    """Called inside the disposable file worker. Only the standard sheet is imported."""
    if Path(filename).suffix.lower() != ".xlsx":
        raise HTTPException(422, "请使用系统下载的 xlsx 在途采购期初模板")
    book = load_workbook(BytesIO(content), read_only=True, data_only=False)
    try:
        if SHEET not in book.sheetnames:
            raise HTTPException(422, "缺少在途采购期初工作表，请使用标准模板")
        sheet = book[SHEET]
        height, width = worksheet_value_width(book, sheet, 5001, len(FIELDS), "模板超过 5000 行或含模板外列")
        values = sheet.iter_rows(max_row=height, max_col=width, values_only=True)
        if list(next(values, ())) != list(FIELDS.values()):
            raise HTTPException(422, "表头与在途采购期初模板不一致，请下载最新模板")
        result = []
        for number, cells in enumerate(values, 2):
            if all(value is None or value == "" for value in cells):
                continue
            row = {}
            for field, value in zip(FIELDS, cells, strict=True):
                if isinstance(value, str) and value.startswith("="):
                    raise HTTPException(422, f"第 {number} 行{FIELDS[field]}请粘贴为值")
                if field in {"order_no", "contract_no", "item_no", "customer_po", "customer"} and value is not None and not isinstance(value, str):
                    raise HTTPException(422, f"第 {number} 行{FIELDS[field]}请按文本填写，保留完整编号")
                if isinstance(value, datetime):
                    value = value.date()
                row[field] = "" if value is None else str(value).strip()
            result.append(dict(row, row_number=number))
        if not result:
            raise HTTPException(422, "在途采购期初表中没有明细")
        return result
    finally:
        book.close()
