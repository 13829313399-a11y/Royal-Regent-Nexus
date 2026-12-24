"""The W217 loose-cargo worksheet for supported SO workspaces."""

import json
import re
from copy import copy
from datetime import date, datetime
from io import BytesIO
from itertools import islice
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException
from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.styles import Alignment, Border, Side
from openpyxl.utils.datetime import from_excel
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select

from app.core.time import business_now
from app.models.shipping_mail import ShippingGeneratedDoc, ShippingMailItem, ShippingTask
from app.services import file_open, shipping_exports
from app.services.shipping_mail_service import authorize
from app.services.shipping_sheet_layout import center_xlsx_table
from app.services.shipping_sheet_numbers import CUBIC_FEET_PER_CBM, carton_cbm_from_specification, cbm_formula, normalize_shipment_line, shipping_number, w217_weight
from app.services.sparse_worksheet import insert_rows
from app.services.transaction_lock import lock_transaction
from app.services.xlsx_formula import save_with_formula_results


SHEET_NAME = '26年W217车'
LEGACY_FILENAME = f'{SHEET_NAME}.xlsx'
MEDIA_TYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
MODULE = 'so_w217'
SUPPORTED_FACTORIES = frozenset({'huaxing', 'huakang-a', 'huakang-b', 'huakang-d'})
TEMPLATE = Path(__file__).resolve().parent.parent / 'templates' / 'yan_tian_bulk_truck.xlsx'
FIRST_DETAIL_ROW = 6
TEMPLATE_DETAIL_ROWS = 6
TEMPLATE_TOTAL_ROW = FIRST_DETAIL_ROW + TEMPLATE_DETAIL_ROWS
FOOTER_ROWS = 3
TEMPLATE_LAST_ROW = TEMPLATE_TOTAL_ROW + FOOTER_ROWS
SHIPPING_HEADER_START = 4
SHIPPING_HEADER_FIELDS = (('soNo', '柜S/O'), ('vesselVoyage', '船名航次'), ('blNo', '提单号'))
EXCEL_ROW_LIMIT = 1_048_576
MAX_DETAIL_ROWS = EXCEL_ROW_LIMIT - (TEMPLATE_LAST_ROW - TEMPLATE_DETAIL_ROWS)
DETAIL_HEADERS = (
    '序号', '洋行', '合约', '工厂备案货号', '出货申报货号', '数量', '箱数', '板数', '毛重', '净重',
    'CBM', '出口国家', '每箱毛重', '每箱净重', '每箱体积', '品牌', 'SO', 'PO', '船期', '备注',
)
Number = Annotated[float, Field(ge=0, allow_inf_nan=False)]
DimensionKey = Literal['rawLength', 'rawWidth', 'rawHeight', 'cartonLength', 'cartonWidth', 'cartonHeight', 'cbmPerCarton']


class W217Header(BaseModel):
    recipient: str = ''
    secondRecipient: str = ''
    truckHead: str = 'W 217 车'
    soNo: str | None = None
    vesselVoyage: str | None = None
    blNo: str | None = None
    sheetDate: date | None = None
    title: str = ''
    titleEdited: bool | None = None
    tradeTerm: str = ''
    preparer: str = ''
    preparedDate: date | None = None
    brand: str = ''
    tradingHouse: str = ''
    transportCompany: str = ''


class W217Line(BaseModel):
    actualFactoryId: str = Field(default='', max_length=64)
    factoryVersion: int | None = None
    factorySnapshot: dict | None = None
    blankAfter: bool = False
    tradingHouse: str = ''
    contract: str = ''
    filingCode: str = ''
    declareCode: str = ''
    piecesPerCarton: Annotated[int, Field(ge=0)] | None = None
    quantity: Number | None = None
    cartons: Number | None = None
    boards: Number | None = None
    country: str = ''
    grossPerCarton: Number | None = None
    netPerCarton: Number | None = None
    cartonVolume: Number | None = None
    cartonDimensions: dict[DimensionKey, Number | None] | None = None
    cbmOverride: Number | None = None
    brand: str = ''
    so: str = ''
    po: str = ''
    shippingNote: str = ''
    remark: str = ''

    @field_validator('quantity', 'cartons')
    @classmethod
    def round_units(cls, value: float | None) -> int | None:
        return normalize_shipment_line({'cartons': value})['cartons']

    def shipment_values(self, divisor: float) -> tuple[float | None, float | None, float | None]:
        """Use the same quantity, carton volume (ft³) and CBM for the register and Excel."""
        quantity = self.quantity if self.piecesPerCarton is None else (
            self.cartons * self.piecesPerCarton if self.cartons is not None else None
        )
        carton_cbm = carton_cbm_from_specification(self.cartonDimensions)
        carton_volume = self.cartonVolume if carton_cbm is None else carton_cbm * divisor
        cbm = self.cbmOverride
        if cbm is None and self.cartons is not None and carton_volume is not None:
            cbm = self.cartons * (carton_volume / divisor)
        return quantity, carton_volume, cbm


class W217Draft(BaseModel):
    sourceTaskId: str = Field(default='', max_length=64)
    header: W217Header = Field(default_factory=W217Header)
    lines: list[W217Line] = Field(default_factory=list, max_length=MAX_DETAIL_ROWS)
    cbmDivisor: Literal[35.34, 35.4] | None = None


def authorize_factory(user, factory_id: str, action: str = 'read'):
    authorize(user, factory_id, action)
    if factory_id not in SUPPORTED_FACTORIES:
        raise HTTPException(404, '此出货表仅在华兴及华康 A、B、D 使用')


def _export_scope(factory_id: str):
    return ShippingGeneratedDoc.factory_id == factory_id, ShippingGeneratedDoc.module == MODULE


def _ordered_exports(factory_id: str):
    return select(ShippingGeneratedDoc).where(*_export_scope(factory_id)).order_by(
        ShippingGeneratedDoc.created_at.desc(), ShippingGeneratedDoc.id.desc(),
    )


def _saved_draft(doc: ShippingGeneratedDoc) -> W217Draft:
    return W217Draft(
        sourceTaskId=json.loads(doc.header_json).get('sourceTaskId') or '',
        header=W217Header.model_validate_json(doc.header_json),
        lines=json.loads(doc.lines_json),
    )


def latest_draft(db, user, factory_id: str) -> W217Draft:
    authorize_factory(user, factory_id)
    doc = db.scalar(_ordered_exports(factory_id).limit(1))
    return _saved_draft(doc) if doc is not None else W217Draft()


def _find_export(db, user, factory_id: str, export_id: str, action: str = 'read') -> ShippingGeneratedDoc:
    authorize_factory(user, factory_id, action)
    if action == 'write':
        lock_transaction(db, 'shipping-w217-exports', factory_id)
    doc = db.scalar(select(ShippingGeneratedDoc).where(
        *_export_scope(factory_id), ShippingGeneratedDoc.id == export_id,
    ))
    if doc is None:
        raise HTTPException(404, 'W217 导出记录不存在')
    return doc


def _line_values(lines: list[dict], field: str) -> list[str]:
    values = (str(line.get(field) or '').strip() for line in lines)
    return list(dict.fromkeys(value for value in values if value))


def _truck_filename(truck_head: str, year: int) -> str:
    head = re.sub(r'\s+', '', truck_head).rstrip('车')
    if not head:
        return ''
    head = re.sub(r'^w', 'W', head)
    return shipping_exports._safe_name(f'{year % 100:02d}年{head}车.xlsx')


def saved_filename(doc: ShippingGeneratedDoc, header: dict) -> str:
    if stem := header.get('filenameOverride'):
        return f'{stem}.xlsx'
    if doc.filename != LEGACY_FILENAME:
        return doc.filename
    # Older records all stored the template name, even for other truck numbers.
    for stamp in (header.get('preparedDate'), doc.created_at):
        try:
            year = date.fromisoformat(str(stamp)[:10]).year
        except ValueError:
            continue
        return _truck_filename(header.get('truckHead') or '', year) or doc.filename
    return doc.filename


def list_exports(db, user, factory_id: str) -> list[dict]:
    authorize_factory(user, factory_id)
    records = []
    for doc in db.scalars(_ordered_exports(factory_id)):
        header = json.loads(doc.header_json)
        lines = json.loads(doc.lines_json)
        records.append({
            'id': doc.id, 'filename': saved_filename(doc, header), 'createdAt': doc.created_at,
            'trackViews': header.get('trackViews') is True,
            'truckHead': header.get('truckHead', ''), 'title': header.get('title', ''),
            'sheetDate': header.get('sheetDate'), 'lineCount': len(lines),
            'filingCodes': _line_values(lines, 'filingCode'), 'soNos': _line_values(lines, 'so'),
            'contractNos': _line_values(lines, 'contract'), 'exceptionReason': header.get('exceptionReason', ''),
        })
    return records


def saved_cbm_divisor(header: dict) -> float:
    # Earlier W217 exports were rendered with 35.4 and must reproduce that document.
    return CUBIC_FEET_PER_CBM if header.get('cbmDivisor') == CUBIC_FEET_PER_CBM else 35.4


def download_export(db, user, factory_id: str, export_id: str) -> tuple[str, bytes]:
    doc = _find_export(db, user, factory_id, export_id)
    header = json.loads(doc.header_json)
    return saved_filename(doc, header), render_workbook(_saved_draft(doc), divisor=saved_cbm_divisor(header))


def export_draft(db, user, factory_id: str, export_id: str) -> W217Draft:
    doc = _find_export(db, user, factory_id, export_id)
    return _saved_draft(doc).model_copy(update={'cbmDivisor': saved_cbm_divisor(json.loads(doc.header_json))})


def open_export(db, user, factory_id: str, export_id: str) -> dict:
    filename, content = download_export(db, user, factory_id, export_id)
    try:
        path = file_open.open_bytes(filename, content, require_launch=True)
    except OSError as exc:
        raise HTTPException(503, '无法启动表格应用，请检查文件关联后重试') from exc
    return {'filename': filename, 'path': path}


def preview_export(db, user, factory_id: str, export_id: str) -> dict:
    filename, content = download_export(db, user, factory_id, export_id)
    return {'filename': filename, 'sheets': file_open.workbook_preview(filename, content)}


def rename_export(db, user, factory_id: str, export_id: str, filename: str) -> dict:
    doc = _find_export(db, user, factory_id, export_id, 'write')
    header = json.loads(doc.header_json)
    header['filenameOverride'] = shipping_exports.normalize_filename_stem(filename)
    doc.header_json = json.dumps(header, ensure_ascii=False)
    filename = saved_filename(doc, header)
    db.commit()
    return {'filename': filename}


def set_export_exception(db, user, factory_id: str, export_id: str, reason: str) -> dict:
    doc = _find_export(db, user, factory_id, export_id, 'write')
    header = json.loads(doc.header_json)
    reason = reason.strip()
    header['exceptionReason'] = reason
    doc.header_json = json.dumps(header, ensure_ascii=False)
    db.commit()
    return {'exceptionReason': reason}


def delete_exports(db, user, factory_id: str, export_ids: list[str]) -> dict:
    authorize_factory(user, factory_id, 'write')
    lock_transaction(db, 'shipping-w217-exports', factory_id)
    ids = set(export_ids)
    result = db.execute(delete(ShippingGeneratedDoc).where(
        *_export_scope(factory_id), ShippingGeneratedDoc.id.in_(ids),
    ))
    if result.rowcount != len(ids):
        db.rollback()
        raise HTTPException(404, '所选 W217 导出记录已变化，请刷新后重试')
    db.commit()
    return {'deleted': len(ids)}


def _text(value) -> str:
    return '' if value is None else str(value)


def _identifier(cell) -> str:
    value = cell.value
    if isinstance(value, (float, int)) and not isinstance(value, bool) and float(value).is_integer():
        digits = str(int(value))
        mask = (cell.number_format or '').split(';', 1)[0]
        return digits.zfill(len(mask)) if re.fullmatch(r'0+', mask) else digits
    return _text(value)


def _date(value, epoch) -> date | None:
    try:
        if isinstance(value, (int, float)):
            value = from_excel(value, epoch)
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        return date.fromisoformat(str(value)[:10]) if value else None
    except (ValueError, OverflowError):
        return None


def _number(cell) -> float | None:
    if cell.value is None or not str(cell.value).strip():
        return None
    number = shipping_number(cell.value)
    if number is None or number < 0 or isinstance(cell.value, bool):
        raise HTTPException(422, f'「{SHEET_NAME}」的 {cell.coordinate} 须为非负数')
    return number


def _compact_text(value) -> str:
    return ''.join(_text(value).split())


def _read_table(sheet):
    max_row = max(sheet.max_row or 0, TEMPLATE_LAST_ROW)
    rows = iter(sheet.iter_rows(max_row=min(max_row, EXCEL_ROW_LIMIT), max_col=len(DETAIL_HEADERS)))
    headers = list(islice(rows, FIRST_DETAIL_ROW - 1))
    if headers and tuple(_compact_text(cell.value) for cell in headers[-1]) != DETAIL_HEADERS:
        headers.extend(islice(rows, len(SHIPPING_HEADER_FIELDS)))
    if not headers or tuple(_compact_text(cell.value) for cell in headers[-1]) != DETAIL_HEADERS:
        raise HTTPException(422, f'「{SHEET_NAME}」的表头与出货表格式不符')

    first_detail_row = len(headers) + 1
    total_row = first_detail_row + TEMPLATE_DETAIL_ROWS
    last_row = total_row + FOOTER_ROWS
    details = []
    for row_number, row in enumerate(rows, start=first_detail_row):
        if row_number >= total_row and all(
            _compact_text(row[column_index].value).upper().replace('$', '')
            == f'=SUM({column}{first_detail_row}:{column}{row_number - 1})'
            for column_index, column in enumerate('FGHIJK', start=5)
        ):
            footer = list(islice(rows, FOOTER_ROWS))
            if len(footer) == FOOTER_ROWS:
                return headers, details, footer
            break
        if row_number >= total_row + 2:
            signer_label = _compact_text(row[11].value).upper().rstrip(':：')
            if signer_label == 'FROM' and all(cell.value is None for cell in (*row[:11], *row[14:])):
                prepared = next(rows, None)
                if prepared is not None:
                    return headers, details[:-2], [details[-1], row, prepared]
                break
        details.append(row)
        if row_number == last_row and max_row == last_row:
            return headers, details[:TEMPLATE_DETAIL_ROWS], details[-FOOTER_ROWS:]
    raise HTTPException(422, f'「{SHEET_NAME}」的合计和签名区格式不符')


def _labelled_header(value: object, label: str) -> str:
    text = _text(value)
    prefix = re.match(rf'^{label}\s*[:：]\s*', text)
    return text[prefix.end():].strip() if prefix else ''


def parse_workbook(content: bytes, *, restore_export: bool = False) -> W217Draft:
    try:
        with ZipFile(BytesIO(content)) as archive:
            if sum(item.file_size for item in archive.infolist()) > 100 * 1024 * 1024:
                raise HTTPException(413, '工作簿内容过大')
        workbook = load_workbook(BytesIO(content), read_only=True, keep_links=False)
        try:
            if SHEET_NAME not in workbook.sheetnames:
                raise HTTPException(422, f'工作簿里没有「{SHEET_NAME}」工作表')
            header_cells, details, footer = _read_table(workbook[SHEET_NAME])
            epoch = workbook.epoch
        finally:
            workbook.close()
    except (BadZipFile, InvalidFileException, KeyError, OSError, ValueError) as error:
        raise HTTPException(422, '无法读取此 Excel 工作簿') from error

    shipping_header = {}
    if len(header_cells) > FIRST_DETAIL_ROW - 1:
        for offset, (field, label) in enumerate(SHIPPING_HEADER_FIELDS):
            cells = header_cells[SHIPPING_HEADER_START - 1 + offset]
            if _compact_text(cells[9].value).rstrip('：:') != label:
                raise HTTPException(422, f'「{SHEET_NAME}」的表头与出货表格式不符')
            shipping_header[field] = _identifier(cells[11])
    rows = [tuple(cell.value for cell in row) for row in header_cells]
    title_row = rows[-2]
    header = W217Header(
        recipient=_text(rows[0][2]), secondRecipient=_text(rows[1][2]),
        truckHead=_text(rows[2][11]).removeprefix('车头注明').strip(),
        sheetDate=_date(title_row[0], epoch), title=_text(title_row[4]),
        tradeTerm=re.sub(r'^成交方式\s*[:：]\s*', '', _text(title_row[15])),
        preparer=_text(footer[1][13].value), preparedDate=_date(footer[2][10].value, epoch),
        brand=_labelled_header(rows[0][11], '品牌'), transportCompany=_labelled_header(rows[1][12], '运输公司'),
        **shipping_header,
    )
    lines = []
    legacy_volume = False
    for row_number, detail in enumerate(details, start=len(header_cells) + 1):
        row = tuple(cell.value for cell in detail)
        if restore_export and re.search(r'/\s*35\.4(?![\d.])', _text(row[10])):
            legacy_volume = True
        if lines and detail[0].number_format == ';;;' and all(value is None for value in row):
            lines[-1].blankAfter = True
            continue
        quantity = row[5]
        multiplication = rf'G{row_number}\s*\*\s*(\d+)'
        packing = re.fullmatch(rf'={multiplication}', _text(quantity), re.I) or re.fullmatch(
            rf'=IF\(G{row_number}="","",ROUND\({multiplication},0\)\)', _text(quantity), re.I,
        )
        if isinstance(quantity, str) and quantity.startswith('=') and packing is None:
            raise HTTPException(422, f'第 {row_number} 行的数量公式无法识别')
        lines.append(W217Line(
            tradingHouse=_text(row[1]), contract=_identifier(detail[2]), filingCode=_identifier(detail[3]), declareCode=_identifier(detail[4]),
            piecesPerCarton=int(packing[1]) if packing else None, quantity=None if packing else _number(detail[5]),
            cartons=_number(detail[6]), boards=_number(detail[7]), country=_text(row[11]),
            grossPerCarton=_number(detail[12]), netPerCarton=_number(detail[13]), cartonVolume=_number(detail[14]),
            cbmOverride=_number(detail[10]) if isinstance(row[10], (int, float)) else None,
            brand=_text(row[15]).strip(), so=_identifier(detail[16]), po=_identifier(detail[17]),
            shippingNote=_text(row[18]), remark=_text(row[19]),
        ))
    if restore_export:
        empty = W217Line()
        while lines and lines[-1] == empty:
            lines.pop()
    return W217Draft(header=header, lines=lines, cbmDivisor=35.4 if legacy_volume else None)


def _insert_template_rows(sheet, insert_at: int, extra_rows: int) -> None:
    moved_merges = [copy(merged) for merged in sheet.merged_cells.ranges if merged.min_row >= insert_at]
    for merged in moved_merges:
        sheet.unmerge_cells(str(merged))
    insert_rows(sheet, insert_at, extra_rows)
    for merged in moved_merges:
        merged.shift(row_shift=extra_rows)
        sheet.merge_cells(str(merged))

    for row_number in sorted(sheet.row_dimensions, reverse=True):
        if row_number >= insert_at:
            dimension = sheet.row_dimensions.pop(row_number)
            dimension.index = row_number + extra_rows
            sheet.row_dimensions[dimension.index] = dimension


def _extend_detail_area(sheet, first_detail_row: int, extra_rows: int) -> None:
    if not extra_rows:
        return

    insert_at = first_detail_row + TEMPLATE_DETAIL_ROWS - 1
    _insert_template_rows(sheet, insert_at, extra_rows)
    source_row = insert_at - 1
    for row_number in range(insert_at, insert_at + extra_rows):
        dimension = copy(sheet.row_dimensions[source_row])
        dimension.index = row_number
        sheet.row_dimensions[row_number] = dimension
        for column in range(1, len(DETAIL_HEADERS) + 1):
            sheet.cell(row_number, column)._style = copy(sheet.cell(source_row, column)._style)


def _write_shipping_header(sheet, header: W217Header) -> int:
    values = [(label, getattr(header, field)) for field, label in SHIPPING_HEADER_FIELDS]
    # Saved workbooks created before the fields were added keep their original layout.
    if all(value is None for _, value in values):
        return 0

    _insert_template_rows(sheet, SHIPPING_HEADER_START, len(values))
    heading = sheet['L3']
    for row, (label, value) in enumerate(values, start=SHIPPING_HEADER_START):
        sheet.row_dimensions[row].height = sheet.row_dimensions[3].height
        label_cell, value_cell = sheet[f'J{row}'], sheet[f'L{row}']
        label_cell.value = f'{label}：'
        label_cell.font = copy(heading.font)
        label_cell.alignment = Alignment(horizontal='right', vertical='center')
        value_cell.value = value or None
        if value:
            value_cell.data_type = 's'
        value_cell.font = copy(heading.font)
        value_cell.alignment = Alignment(horizontal='center', vertical='center', shrink_to_fit=True)
        value_cell.border = Border(bottom=Side(style='thin', color='000000'))
        sheet.merge_cells(f'J{row}:K{row}')
        sheet.merge_cells(f'L{row}:P{row}')
    return len(values)


def render_workbook(draft: W217Draft, *, divisor=CUBIC_FEET_PER_CBM) -> bytes:
    workbook = load_workbook(TEMPLATE, keep_links=False)
    try:
        sheet = workbook.active
        sheet.title = SHEET_NAME
        workbook.calculation.calcMode = 'autoNoTable'
        workbook.calculation.fullCalcOnLoad = True
        workbook.calculation.iterate = True
        workbook.calculation.iterateCount = 100
        workbook.calculation.iterateDelta = 0.001
        header = draft.header
        header_offset = _write_shipping_header(sheet, header)
        first_detail_row = FIRST_DETAIL_ROW + header_offset
        title_row = first_detail_row - 2
        spacer_count = sum(line.blankAfter for line in draft.lines)
        detail_rows = max(TEMPLATE_DETAIL_ROWS, len(draft.lines) + spacer_count)
        if detail_rows > MAX_DETAIL_ROWS - header_offset:
            raise HTTPException(422, '明细和空白行超过工作表行数上限')
        _extend_detail_area(sheet, first_detail_row, detail_rows - TEMPLATE_DETAIL_ROWS)
        total_row = first_detail_row + detail_rows
        last_detail = total_row - 1
        for cell, value in {
            'C1': header.recipient, 'C2': header.secondRecipient, 'L3': f'车头注明   {header.truckHead}',
            'L1': f'品牌：{header.brand}' if header.brand else '',
            'M2': f'运输公司：{header.transportCompany}' if header.transportCompany else '',
            f'E{title_row}': header.title, f'P{title_row}': f'成交方式：{header.tradeTerm}', f'N{total_row + 2}': header.preparer,
        }.items():
            sheet[cell].value = value or None
            if value:
                sheet[cell].data_type = 's'
        sheet[f'A{title_row}'] = header.sheetDate
        sheet[f'A{title_row}'].number_format = 'yyyy"年"m"月"d"日"'
        sheet[f'K{total_row + 3}'] = header.preparedDate
        results: dict[str, int | float] = {}
        totals = dict.fromkeys('FGHIJK', 0)
        row = first_detail_row - 1
        for index in range(detail_rows - spacer_count):
            row += 1
            line = draft.lines[index] if index < len(draft.lines) else W217Line()
            quantity, carton_volume, cbm = line.shipment_values(divisor)
            if row == last_detail and (carton_volume is not None or line.brand):
                sheet.unmerge_cells(f'O{row}:P{row}')
                sheet[f'P{row}']._style = copy(sheet[f'P{row - 1}']._style)
            values = line.model_dump(exclude_defaults=True, exclude={'remark', 'blankAfter'})
            for column, value in {
                'A': index + 1 if values else None,
                'B': line.tradingHouse, 'C': line.contract, 'D': line.filingCode, 'E': line.declareCode,
                'F': line.quantity, 'G': line.cartons, 'H': line.boards, 'I': None, 'J': None, 'K': None,
                'L': line.country, 'M': line.grossPerCarton, 'N': line.netPerCarton, 'O': carton_volume,
                'P': line.brand, 'Q': line.so, 'R': line.po, 'S': line.shippingNote, 'T': line.remark,
            }.items():
                cell = sheet[f'{column}{row}']
                if isinstance(cell, MergedCell):
                    continue
                cell.value = None if value == '' else value
                if isinstance(value, str) and value:
                    cell.data_type = 's'
            if line.piecesPerCarton is not None:
                sheet[f'F{row}'] = f'=IF(G{row}="","",ROUND(G{row}*{line.piecesPerCarton},0))'
            for column, rate in (('I', 'M'), ('J', 'N')):
                sheet[f'{column}{row}'] = f'=IF(OR(G{row}="",{rate}{row}=""),"",ROUND(ROUND(G{row}*{rate}{row},12),0))'
            sheet[f'K{row}'] = (
                '=' + cbm_formula(f'G{row}', f'O{row}', divisor) if line.cbmOverride is None else line.cbmOverride
            )
            if divisor == CUBIC_FEET_PER_CBM:
                sheet[f'K{row}'].number_format = '0.00'
            cartons = line.cartons
            gross = w217_weight(cartons, line.grossPerCarton)
            net = w217_weight(cartons, line.netPerCarton)
            for column, result in zip(totals, (quantity, cartons, line.boards, gross, net, cbm)):
                if result is not None:
                    totals[column] += result
                    if sheet[f'{column}{row}'].data_type == 'f':
                        results[f'{column}{row}'] = result
            if line.blankAfter:
                row += 1
                for column in range(1, len(DETAIL_HEADERS) + 1):
                    cell = sheet.cell(row, column)
                    if not isinstance(cell, MergedCell):
                        cell.value = None
                # Recognize an intentional gap on re-import without storing visible data.
                sheet[f'A{row}'].number_format = ';;;'
        for column in 'FGHIJK':
            sheet[f'{column}{total_row}'] = f'=SUM({column}{first_detail_row}:{column}{last_detail})'
            results[f'{column}{total_row}'] = totals[column]
        if divisor == CUBIC_FEET_PER_CBM:
            sheet[f'K{total_row}'].number_format = '0.00'
        center_xlsx_table(sheet, first_detail_row - 1, total_row, len(DETAIL_HEADERS))
        return save_with_formula_results(workbook, sheet, results)
    finally:
        workbook.close()


def save_export(db, user, factory_id: str, draft: W217Draft) -> tuple[str, bytes]:
    authorize_factory(user, factory_id, 'import')
    generated_at = business_now()
    year = (draft.header.preparedDate or generated_at.date()).year
    filename = _truck_filename(draft.header.truckHead, year)
    if not filename:
        raise HTTPException(422, '请填写车头注明后再生成 W 车出货单')
    divisor = draft.cbmDivisor or CUBIC_FEET_PER_CBM
    # Keep one independent export per W sheet. Only persist provenance for a corroborated SO.
    provenance = {}
    if draft.sourceTaskId:
        from app.services.transaction_lock import lock_transaction
        lock_transaction(db, 'shipping-mail-records', factory_id)
        task = db.scalar(select(ShippingTask).where(
            ShippingTask.id == draft.sourceTaskId, ShippingTask.factory_id == factory_id,
            ShippingTask.source.in_(('mail', 'schedule')),
        ))
        mail = db.scalar(select(ShippingMailItem).where(
            ShippingMailItem.id == task.mail_item_id, ShippingMailItem.factory_id == factory_id,
            ShippingMailItem.status == 'confirmed',
        )) if task and task.mail_item_id else None
        if not mail:
            raise HTTPException(409, '原邮件任务已变化，请刷新并核对出货资料')
        so = str(json.loads(mail.fields_json).get('so_number') or '').strip().casefold()
        if so and so in {str(s or '').strip().casefold() for s in [draft.header.soNo, *(line.so for line in draft.lines)]}:
            provenance['sourceTaskId'] = draft.sourceTaskId
    from app.services.shipping_factories import capture
    saved_lines = draft.model_dump(mode='json')['lines']
    capture(db, factory_id, saved_lines)
    content = render_workbook(draft, divisor=divisor)
    record_id = f'w217-{uuid4().hex}'
    db.add(ShippingGeneratedDoc(
        id=record_id, factory_id=factory_id, task_id=record_id, module=MODULE, filename=filename,
        header_json=json.dumps({**draft.header.model_dump(mode='json'), **provenance,
                                'trackViews': True, 'cbmDivisor': divisor}, ensure_ascii=False),
        lines_json=json.dumps(saved_lines, ensure_ascii=False),
        created_at=generated_at.replace(tzinfo=None).isoformat(timespec='microseconds'), created_by=user.id,
    ))
    db.commit()
    return filename, content
