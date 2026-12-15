"""2026 盐田散货 W-series truck sheets (xlsx)."""
import io
import json
import re
from copy import copy
import xlrd
import xlwt
from datetime import date, datetime
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.styles import Alignment, Border, Font, Side
from openpyxl.utils import get_column_letter
from sqlalchemy import select

from app.core.time import business_date_from_timestamp, business_now
from app.models.shipping_mail import ShippingMailItem, ShippingTask
from app.services.auth import AuthContext
from app.services.legacy_excel_bridge import is_legacy_xls_workbook
from app.services.shipping_exports import INVALID_FILENAME_CHARS, normalize_filename_stem
from app.services.shipping_mail_service import authorize, task_fields
from app.services.shipping_loading import _style_from_template
from app.services.xls_formula import XlsFormula, write_xls_value
from app.services.xlsx_formula import save_with_formula_results
from app.services.shipping_sheet_layout import center_xlsx_table, copy_xls_with_space, detail_slots
from app.services.shipping_sheet_numbers import (
    MANUAL_CBM_COLUMN, MANUAL_CBM_HEADER, cbm_formula, manual_shipment_cbm, normalize_shipment_volume,
    shipment_carton_volume, shipment_line_cbm, shipping_number, xls_cbm,
)

TO_NAMES = ('苏迪', '罗梓良')
FROM_NAME = '农建壮'
HEADERS = ['序号', '洋行', '合约', '工厂备案货号', '出货申报货号', '数量', '箱数', '板数', '毛重', '净重',
           'CBM', '出口国家', '每箱毛重', '每箱净重', '每箱体积 (ft³)', '品牌', 'SO', 'PO', '船期', '备注']
BULK_TEMPLATE = Path(__file__).resolve().parent.parent / 'templates' / 'truck_w15.xls'


def cargo_type(header: dict) -> str:
    return '柜货' if header.get('cargoType') == '柜货' else '散货'


def normalize_export_naming(header: dict) -> dict:
    if 'cargoType' in header and header['cargoType'] not in ('散货', '柜货'):
        raise HTTPException(422, '货类请选择散货或柜货。')
    if 'filenameOverride' not in header:
        return header
    stem = normalize_filename_stem(header['filenameOverride'], allow_empty=True)
    return {**header, 'filenameOverride': stem}


def apply_filename_override(filename: str, header: dict) -> str:
    stem = header.get('filenameOverride')
    return f"{stem}{Path(filename).suffix or '.xls'}" if stem else filename


def export_filename(header: dict, created_at: str, extension: str = '.xls') -> str:
    def filename_part(value: object) -> str:
        return INVALID_FILENAME_CHARS.sub('_', str(value or '').strip()).strip(' .')

    port = filename_part(header.get('originPort'))
    vehicle = filename_part(header.get('vehicle')).removesuffix('车').strip()
    ship_date = business_date_from_timestamp(header.get('sheetDate')) or business_date_from_timestamp(created_at)
    if not ship_date or not port or not vehicle:
        return ''
    return f'{ship_date[:4]}年{port}{cargo_type(header)}{vehicle}车{extension}'


def format_table_name(transport: str, origin_port: str) -> str:
    clean_transport = str(transport or '').strip().rstrip('，, ')
    carrier = (clean_transport if clean_transport.endswith('运输') else f'{clean_transport}运输') if clean_transport else ''
    clean_port = str(origin_port or '').strip()
    if carrier and clean_port:
        return f'{carrier}，出{clean_port}'
    if clean_port:
        return f'出{clean_port}'
    return carrier


def _number(value) -> float | None:
    try:
        return float(value) if value not in (None, '') else None
    except (TypeError, ValueError):
        return None


def _po_text(value) -> str:
    return re.sub(r'^PO[-\s]*', '', str(value or '').strip(), flags=re.I)


def _round(value: float | None) -> float | None:
    return round(value, 3) if value is not None else None


def _line(item: dict, contract: str, so_number: str) -> dict:
    cartons = shipping_number(item.get('cartons'))
    quantity = shipping_number(item.get('quantity'))
    coefficient = quantity / cartons if quantity and cartons else shipping_number(item.get('coefficient'))
    if cartons is None and quantity is not None and coefficient is not None and coefficient > 0:
        cartons = quantity / coefficient
    gross_weight = shipping_number(item.get('gross_weight'))
    net_weight = shipping_number(item.get('net_weight'))
    gross_per = gross_weight / cartons if gross_weight is not None and cartons else None
    net_per = net_weight / cartons if net_weight is not None and cartons else None
    cbm = _number(item.get('cbm'))
    return normalize_shipment_volume({
        'id': uuid4().hex, 'tradingHouse': 'ZURU', 'contract': str(item.get('contract_no') or contract),
        'filingCode': str(item.get('product_code') or ''), 'declareCode': str(item.get('product_code') or ''),
        'name': str(item.get('product_name') or ''),
        'coefficient': _round(coefficient),
        'quantity': _round(quantity),
        'cartons': cartons, 'boards': '',
        'grossWeight': gross_weight, 'netWeight': net_weight,
        'cbm': cbm, 'cartonVolume': shipping_number(item.get('cartonVolume')), 'country': '', 'grossPerCarton': _round(gross_per),
        'netPerCarton': _round(net_per), 'cbmPerCarton': shipping_number(item.get('cbmPerCarton')), 'brand': str(item.get('brand') or ''),
        'so': so_number, 'po': _po_text(item.get('customer_po')), 'shippingNote': str(item.get('shipping_note') or ''), 'remark': str(item.get('remark') or ''),
    })


def compute_totals(lines: list[dict]) -> dict:
    def total(key: str) -> float:
        return round(sum(_number(line.get(key)) or 0 for line in lines), 3)
    return {
        **{key: total(key) for key in ('quantity', 'cartons', 'grossWeight', 'netWeight')},
        'cbm': sum(shipment_line_cbm(line) or 0 for line in lines),
    }


def _blank_line(so_number: str) -> dict:
    return {
        'id': uuid4().hex, 'tradingHouse': 'ZURU', 'contract': '', 'filingCode': '', 'declareCode': '', 'name': '',
        'coefficient': None, 'quantity': None, 'cartons': None, 'boards': '', 'grossWeight': None,
        'netWeight': None, 'cbm': None, 'country': '', 'grossPerCarton': None, 'netPerCarton': None,
        'cbmPerCarton': None, 'brand': '', 'so': so_number, 'po': '', 'shippingNote': '', 'remark': '',
    }


def draft_bulk(db, user: AuthContext, factory_id: str, task_id: str) -> dict:
    authorize(user, factory_id, 'read')
    task = db.scalar(select(ShippingTask).where(ShippingTask.id == task_id, ShippingTask.factory_id == factory_id))
    if task is None:
        raise HTTPException(404, '船务排期不存在')
    fields = task_fields(db, task)

    contract = str(fields.get('contract_no') or '')
    country = str(task.destination_country or fields.get('destination_country') or '')
    raw_items = json.loads(task.items_json or '[]')
    first_item = raw_items[0] if raw_items and isinstance(raw_items[0], dict) else {}
    lines = [_line(item, contract, task.so_number or '') for item in raw_items]
    for line in lines:
        line['tradingHouse'] = task.customer or line.get('tradingHouse') or 'ZURU'
        if not line.get('country'):
            line['country'] = country
    if not lines:
        lines = [_blank_line(task.so_number or '')]
    vehicle = str(first_item.get('vehicle') or fields.get('vehicle') or 'W218').strip()
    truck_type = str(first_item.get('truck_type') or fields.get('truck_type') or '3T').strip()
    transport = str(first_item.get('transport_company') or fields.get('transport_company') or '建联派').strip()
    brand = str(first_item.get('brand') or fields.get('brand') or task.customer or '').strip()
    raw_port = str(task.port or fields.get('from_port') or '').strip()
    upper_port = raw_port.upper()
    origin_port = '蛇口' if ('蛇' in raw_port or 'SHEKOU' in upper_port) else ('盐田' if ('盐' in raw_port or 'YANTIAN' in upper_port or 'SHATOU' in upper_port) else raw_port)
    port_short = '蛇' if origin_port == '蛇口' else ('盐' if origin_port == '盐田' else '')
    warehouse_no = str(first_item.get('warehouse_no') or fields.get('warehouse_no') or '').strip()
    truck_count = str(first_item.get('truck_count') or fields.get('truck_count') or '1').strip() or '1'
    table_name = format_table_name(transport, origin_port)
    header = {
        'toNames': list(TO_NAMES), 'fromName': FROM_NAME,
        'sheetDate': task.planned_ship_date or date.today().isoformat(),
        'vehicle': vehicle, 'transport': transport, 'truckType': truck_type,
        'tradeTerm': str(fields.get('trade_term') or fields.get('tradeTerm') or 'EXW'),
        'tableName': table_name, 'cutoff': task.cutoff_date or str(fields.get('cutoff_date') or ''),
        'originPort': origin_port, 'cargoType': '散货',
        'warehouseNo': warehouse_no,
        'truckCount': truck_count,
        'brandName': brand, 'brandNote': brand,
        'tradingHouse': str(first_item.get('trading_house') or fields.get('trading_house') or fields.get('tradingHouse') or task.customer or ''),
        'shipper': str(fields.get('shipper') or '华兴玩具制品（河源）有限公司'),
        'plate': str(first_item.get('plate') or fields.get('plate') or ''),
        'consignee': str(fields.get('consignee') or '华登玩具制品有限公司'),
        'country': country,
        'arrivalCutoff': task.cutoff_date or str(fields.get('cutoff_date') or ''),
        'consolidator': '',
        'scheduleText': str(fields.get('schedule_text') or ''),
    }
    for line in lines:
        if header['tradingHouse']:
            line['tradingHouse'] = header['tradingHouse']
    return {'taskId': task.id, 'header': header, 'lines': lines, 'totals': compute_totals(lines)}


def _format_date(value: str) -> str:
    text = (value or '')[:10]
    try:
        day = date.fromisoformat(text)
    except ValueError:
        return value or ''
    return f'{day.year}年{day.month:02d}月{day.day:02d}日'


def _as_date(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return value or ''


def _dispatch_heading(header: dict) -> str:
    table_name = str(header.get('tableName') or '').strip()
    warehouse_no = str(header.get('warehouseNo') or '').strip()
    truck_type = str(header.get('truckType') or '3T')
    if warehouse_no:
        port = str(header.get('originPort') or '')
        port_short = '蛇' if '蛇' in port else ('盐' if '盐' in port else '')
        tonnage = ''.join(char for char in truck_type if char.isdigit() or char == '.') or '3'
        count = str(header.get('truckCount') or '1').strip() or '1'
        details = f'入{port_short}港{warehouse_no}号仓 {count}只{tonnage}吨车如下：各'
    elif table_name.startswith('入') and '号仓' in table_name:
        return table_name
    else:
        details = f'{truck_type}车如下:各'
        if not table_name:
            return f"{header.get('transport') or ''}{details}"

    if not table_name or details in table_name:
        return table_name or details
    return f'{table_name}  {details}'


def _render_template(payload: dict) -> bytes:
    header = payload.get('header') or {}
    lines = payload.get('lines') or []
    totals = compute_totals(lines)
    book_in = xlrd.open_workbook(str(BULK_TEMPLATE), formatting_info=True)
    for fmt in book_in.format_map.values():
        if fmt.format_str is None:
            fmt.format_str = 'General'
    slots = detail_slots(lines)
    extra = max(0, len(slots) - 5)
    book = copy_xls_with_space(book_in, 11, extra)
    sheet = book.get_sheet(0)
    sheet.name = (header.get('tableName') or format_table_name(header.get('transport') or '', header.get('originPort') or '') or '盐田散货')[:31]
    book._Workbook__worksheets = [sheet]
    book._Workbook__worksheet_idx_from_name = {sheet.name: 0}
    book._Workbook__active_sheet = 0
    sheet.portrait = False
    sheet.paper_size_code = 9
    sheet.fit_num_pages = 1
    sheet.fit_width_to_pages = 1
    sheet.fit_height_to_pages = 1
    sheet.print_grid = False
    sheet.col(19).hidden = True
    sheet.col(MANUAL_CBM_COLUMN).hidden = True
    sheet.write(5, MANUAL_CBM_COLUMN, MANUAL_CBM_HEADER)
    sheet.write(5, 19, '每箱体积 (ft³)')
    source = book_in.sheet_by_index(0)
    cache: dict[tuple[int, bool, bool], xlwt.XFStyle] = {}

    def style_at(row: int, col: int, centered: bool = False, wrap: bool = False) -> xlwt.XFStyle:
        index = source.cell_xf_index(row, col)
        key = (index, centered, wrap)
        if key not in cache:
            style = _style_from_template(book_in, index, centered=centered)
            if wrap:
                style.alignment.wrap = xlwt.Alignment.WRAP_AT_RIGHT
            cache[key] = style
        return cache[key]

    def write(row: int, col: int, value, style_row: int | None = None, style_col: int | None = None, style=None, *, detail=False, centered=False):
        style_row = row if style_row is None else style_row
        if not detail and row >= 11:
            row += extra
        row_obj = sheet.row(row)
        cells = getattr(row_obj, '_Row__cells', {})
        if col in cells:
            del cells[col]
        cell_style = style or style_at(style_row, style_col if style_col is not None else col, detail or centered, wrap=detail and col == 5)
        write_xls_value(book, sheet, row, col, value, cell_style)

    to_names = header.get('toNames') or list(TO_NAMES)
    write(0, 0, '发货商：华兴玩具制品（河源）有限公司')
    write(1, 0, f"收货商：{header.get('consignee') or '华登玩具制品有限公司'}")
    write(2, 0, 'TO:')
    write(2, 1, to_names[0] if to_names else '')
    render_port = str(header.get('originPort') or '盐田')
    render_short = '蛇' if '蛇' in render_port else '盐'
    render_vehicle = str(header.get('vehicle') or '').strip()
    display_name = f'{render_short}客上车{render_vehicle}车' if render_vehicle else str(header.get('tableName') or '')
    write(2, 13, display_name)
    write(3, 0, 'CC:')
    write(3, 1, str(header.get('cc') or 'PAT'))
    heading_style = _style_from_template(book_in, source.cell_xf_index(3, 4))
    heading_style.alignment.wrap = xlwt.Alignment.WRAP_AT_RIGHT
    if str(header.get('tableName') or '').strip():
        title_row = sheet.row(3)
        title_row.height = max(title_row.height, 960)
        title_row.height_mismatch = True
    write(3, 4, _dispatch_heading(header), style=heading_style)
    write(3, 13, f"成交方式:{header.get('tradeTerm') or 'FOB'}")
    write(4, 0, '收件日期：')
    received_day = business_now().date()
    date_style = copy(style_at(4, 2))
    date_style.num_format_str = 'yyyy/m/d'
    write(4, 2, datetime(received_day.year, received_day.month, received_day.day), style=date_style)

    has_brand = any(line.get('brand') for line in lines)
    for col, text in enumerate(source.row_values(5, 0, 18)):
        write(5, col, text, centered=True)
    if has_brand:
        sheet.col(18).width = sheet.col(17).width
        write(5, 18, '品牌', style_col=17, centered=True)
    for index in range(13 + extra):
        row = 6 + index
        # Repeat an ordinary cargo row when the original detail area grows.
        style_row = row if index < 5 else max(10, row - extra)
        if 5 <= index < 5 + extra:
            sheet.row(row).height = sheet.row(10).height
            sheet.row(row).height_mismatch = True
        slot = slots[index] if index < len(slots) else None
        if has_brand:
            write(row, 18, (slot[1].get('brand') or '') if slot else '', style_row=style_row, style_col=17, detail=True)
        if slot is None:
            for col in range(18):
                write(row, col, '', style_row=style_row, detail=True)
            continue
        number, line = slot
        values = [number, line.get('tradingHouse') or 'Buzzbee', line.get('contract') or '',
                  line.get('filingCode') or '', line.get('declareCode') or '', line.get('productName') or line.get('name') or '',
                  line.get('category') or '塑胶', line.get('quantity'), line.get('cartons'),
                  line.get('grossWeight'), line.get('netWeight'),
                  xls_cbm(line, row, 'I'), line.get('so') or '', line.get('po') or '', line.get('totalCartons') or '',
                  line.get('grossPerCarton'), line.get('netPerCarton'), line.get('remark') or '']
        excel_row = row + 1
        if line.get('cartons') is not None and line.get('grossPerCarton') is not None:
            values[9] = XlsFormula(
                f'IF(OR(I{excel_row}="",P{excel_row}=""),"",ROUND(I{excel_row}*P{excel_row},0))',
                line.get('grossWeight'),
            )
        if line.get('cartons') is not None and line.get('netPerCarton') is not None:
            values[10] = XlsFormula(
                f'IF(OR(I{excel_row}="",Q{excel_row}=""),"",ROUND(I{excel_row}*Q{excel_row},0))',
                line.get('netWeight'),
            )
        for col, value in enumerate(values):
            write(row, col, value, style_row=style_row, detail=True)
        sheet.write(row, 19, shipment_carton_volume(line))
        if manual_shipment_cbm(line) is not None:
            sheet.write(row, MANUAL_CBM_COLUMN, True)

    write(11, 13, f"国家：{next((str(line.get('country') or '') for line in lines if line.get('country')), '')}")
    write(12, 13, str(header.get('consolidator') or ''))
    write(13, 13, str(header.get('scheduleText') or ''))
    write(14, 13, f"车牌：{header.get('plate') or ''}")
    write(15, 13, str(header.get('exceptionNote') or ''))
    write(17, 13, f"品牌：{header.get('brandNote') or ''}")
    for col in range(12, 19):
        write(19, col, '')
    write(19, 7, '合计', centered=True)
    for col, key in ((8, 'cartons'), (9, 'grossWeight'), (10, 'netWeight'), (11, 'cbm')):
        letter = get_column_letter(col + 1)
        value = XlsFormula(
            f'SUM({letter}7:{letter}{19 + extra})',
            totals[key],
            '0.00' if key == 'cbm' else '0',
        )
        write(19, col, value, centered=True)
    write(20, 0, f"截数期{_format_date(header.get('cutoff') or '')}")
    write(21, 0, f"制表人:{header.get('fromName') or FROM_NAME}")
    try:
        day = date.fromisoformat(str(header.get('sheetDate') or '')[:10])
        write(21, 13, f"日期：{day.year}/{day.month}/{day.day}")
    except ValueError:
        write(21, 13, f"日期：{header.get('sheetDate') or ''}")

    stream = io.BytesIO()
    book.save(stream)
    return stream.getvalue()


def render_bulk_xlsx(payload: dict) -> bytes:
    payload = {**payload, 'lines': [normalize_shipment_volume(line) for line in payload.get('lines') or []]}
    if BULK_TEMPLATE.is_file():
        return _render_template(payload)
    return _render_generated(payload)


def bulk_workbook_extension(content: bytes) -> str:
    return '.xls' if is_legacy_xls_workbook(content) else '.xlsx'


def _render_generated(payload: dict) -> bytes:
    header = payload.get('header') or {}
    lines = payload.get('lines') or []
    totals = compute_totals(lines)
    book = Workbook()
    sheet = book.active
    sheet.title = re.sub(r'[\\/*?:\[\]]', '', str(header.get('tableName') or ''))[:31].strip() or '盐田散货'
    widths = [5, 8, 14, 16, 14, 9, 8, 7, 9, 9, 8, 10, 9, 9, 9, 14, 16, 10, 18, 20]
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    thin = Side(style='thin', color='999999')
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    def put(cell, value, bold=False, bordered=True):
        target = sheet[cell]
        target.value = value
        target.font = Font(bold=bold)
        if bordered:
            target.border = border
        target.alignment = Alignment(vertical='center', wrap_text=True)

    put('B1', 'TO:', bold=True, bordered=False)
    for index, name in enumerate((header.get('toNames') or TO_NAMES)[:2], start=1):
        put(f'C{index}', name, bordered=False)
    put('L3', f"车头注明   W {header.get('vehicle') or '218'} 车", bordered=False)
    sheet['A4'] = business_now().date()
    sheet['A4'].number_format = 'yyyy/m/d'
    sheet.merge_cells('E4:O4')
    put('E4', _dispatch_heading(header), bordered=False)
    sheet.row_dimensions[4].height = 32
    put('P4', f"成交方式：{header.get('tradeTerm') or 'FOB'}", bordered=False)
    for index, text in enumerate(HEADERS, start=1):
        put(f'{get_column_letter(index)}5', text, bold=True)
    override_col = get_column_letter(MANUAL_CBM_COLUMN + 1)
    sheet.column_dimensions[override_col].hidden = True
    sheet.cell(5, MANUAL_CBM_COLUMN + 1, MANUAL_CBM_HEADER)

    row = 6
    results: dict[str, int | float] = {}
    for seq, line in enumerate(lines, start=1):
        carton_volume = shipment_carton_volume(line)
        cbm = shipment_line_cbm(line)
        values = [seq, line.get('tradingHouse'), line.get('contract'), line.get('filingCode'),
                  line.get('declareCode'), line.get('quantity'), line.get('cartons'), line.get('boards'),
                  line.get('grossWeight'), line.get('netWeight'), cbm, line.get('country'),
                  line.get('grossPerCarton'), line.get('netPerCarton'), carton_volume,
                  line.get('brand'), line.get('so'), line.get('po'), line.get('shippingNote'), line.get('remark')]
        for index, value in enumerate(values, start=1):
            put(f'{get_column_letter(index)}{row}', value if value is not None else '')
        if isinstance(line.get('brand'), str):
            sheet[f'P{row}'].data_type = 's'
        if manual_shipment_cbm(line) is not None:
            sheet.cell(row, MANUAL_CBM_COLUMN + 1, True)
        elif carton_volume is not None or cbm is None:
            put(f'K{row}', '=' + cbm_formula(f'G{row}', f'O{row}'))
            if cbm is not None:
                results[f'K{row}'] = cbm
        sheet[f'K{row}'].number_format = '0.00'
        row += 2 if line.get('blankAfter') is True else 1

    put(f'A{row}', '合计', bold=True)
    for column, key in (('F', 'quantity'), ('G', 'cartons'), ('I', 'grossWeight'), ('J', 'netWeight'), ('K', 'cbm')):
        value = f'=SUM(K6:K{row - 1})' if key == 'cbm' and row > 6 else totals[key]
        put(f'{column}{row}', value, bold=True)
    if row > 6:
        results[f'K{row}'] = totals['cbm']
    sheet[f'K{row}'].number_format = '0.00'
    center_xlsx_table(sheet, 5, row, MANUAL_CBM_COLUMN + 1)
    row += 2
    put(f'L{row}', 'FROM:', bordered=False)
    put(f'N{row}', header.get('fromName') or FROM_NAME, bordered=False)
    sheet[f'K{row + 1}'] = header.get('sheetDate') or ''
    sheet[f'K{row + 1}'].number_format = 'yyyy/m/d'

    try:
        return save_with_formula_results(book, sheet, results)
    finally:
        book.close()
