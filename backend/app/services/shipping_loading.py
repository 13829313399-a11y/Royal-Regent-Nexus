"""Build DK container loading sheets from shipping tasks and the source email."""
import io
import json
import re
from collections import Counter
from copy import copy
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from uuid import uuid4

import xlrd
import xlwt
from fastapi import HTTPException
from sqlalchemy import select

from app.core.time import business_now
from app.models.shipping_mail import (
    ShippingDkDailyNumber,
    ShippingGeneratedDoc,
    ShippingLoadingSheet,
    ShippingMailItem,
    ShippingTask,
)
from app.models.customer_order_ledger import OrderLedgerLine
from app.services.auth import AuthContext
from app.services import file_open, shipping_casdon, shipping_exports
from app.services.shipping_mail.fields import normalize_origin_port, terminal_detail
from app.services.shipping_links import confirmed_mail_sos, draft_task, visible_tasks
from app.services.shipping_factories import apply_draft, capture, owner_key, schedule_evidence, schedule_owners
from app.services.shipping_mail_service import authorize, task_fields
from app.services.shipping_schedule import accepts_schedule_contract, inner_pack, product_name_pair
from app.services.transaction_lock import lock_transaction
from app.services.xls_formula import XlsFormula, write_xls_value
from app.services.shipping_sheet_layout import (
    copy_xls_with_space, detail_slots, normalize_extra_remarks, normalize_inner_packs, vessel_voyage, worksheet_name,
)
from app.services.shipping_sheet_numbers import (
    MANUAL_CBM_COLUMN, MANUAL_CBM_HEADER, manual_shipment_cbm, normalize_shipment_line,
    normalize_shipment_volume, shipment_carton_volume, shipment_line_cbm, shipping_number, xls_cbm,
)

SHIPPER = '华兴玩具制品（河源）有限公司'
PREPARERS = ('农建壮', '小美')
DEPARTMENT = 'W'


def _new_id() -> str:
    return f'load-{uuid4().hex}'


def _today() -> date:
    return business_now().date()


def _daily_counter(db, factory_id: str, day: str) -> ShippingDkDailyNumber:
    counter = db.get(ShippingDkDailyNumber, (factory_id, day))
    if counter is not None:
        return counter
    # On rollout, continue after the highest DK number already exported that day.
    last = 0
    for number, header in db.execute(select(ShippingLoadingSheet.number, ShippingLoadingSheet.header_json).where(
        ShippingLoadingSheet.factory_id == factory_id, ShippingLoadingSheet.sheet_date == day,
    )):
        match = re.fullmatch(r'W\s*([0-9]+)', number.strip(), re.IGNORECASE)
        if match and _sheet_variant(json.loads(header)) == 'dk':
            last = max(last, int(match[1]))
    return ShippingDkDailyNumber(factory_id=factory_id, business_day=day, last_number=last)


def next_number(db, factory_id: str) -> str:
    counter = _daily_counter(db, factory_id, _today().isoformat())
    return f'W{counter.last_number + 1}'


def _explicit_dk_number(db, factory_id: str, day: str, value: str, sheet_id: str) -> str:
    match = re.fullmatch(r'([DW]?)([1-9][0-9]{0,8})', value.strip(), re.IGNORECASE)
    if not match:
        raise HTTPException(422, '柜编号须为 D 或 W 加 1 至 9 位正整数，例如 D115。')
    # Older clients supplied bare digits to edit the W series.
    prefix = match[1].upper() or 'W'
    serial = int(match[2])
    number = f'{prefix}{serial}'
    for previous, header in db.execute(select(ShippingLoadingSheet.number, ShippingLoadingSheet.header_json).where(
        ShippingLoadingSheet.factory_id == factory_id, ShippingLoadingSheet.sheet_date == day,
        ShippingLoadingSheet.id != sheet_id,
    )):
        existing = re.fullmatch(rf'{prefix}\s*([0-9]+)', previous.strip(), re.IGNORECASE)
        if existing and int(existing[1]) == serial and _sheet_variant(json.loads(header)) == 'dk':
            raise HTTPException(409, f'本厂区当天已有 {number} 柜货单，请填写其他编号。')
    if prefix == 'W':
        counter = _daily_counter(db, factory_id, day)
        counter.last_number = max(counter.last_number, serial)
        db.add(counter)
    return number


def task_origin_port(task: ShippingTask, fields: dict) -> str:
    """An explicit origin on the linked booking takes precedence over an older schedule hint."""
    booking = str(fields.get('so_number') or '').strip()
    same_booking = not booking or booking == task.so_number
    origin = str(fields.get('from_port') or fields.get('port') or '').strip() if same_booking else ''
    if not task.mail_item_id or not origin:
        origin = str(task.port or origin).strip()
    if 'FLAG:' in origin.upper() or '@' in origin:
        return ''
    port = normalize_origin_port(origin)
    return '' if '码头' in port else port[:64]


def task_port_detail(task: ShippingTask, fields: dict, port: str) -> str:
    if not task.mail_item_id or str(fields.get('so_number') or '').strip() != task.so_number:
        return ''
    if not port or port != task_origin_port(task, fields):
        return ''
    return terminal_detail(fields, port)


def _container_label(value: str) -> str:
    match = re.search(r'(\d{2})\s*[xX*]?\s*(HQ|GP|HC|ST|OT|FR|RF)', value or '', re.I)
    if match:
        return f'{match.group(1)}{match.group(2).upper()}'
    return '40HQ'


def _number(value) -> float | None:
    if value in (None, ''):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _round(value: float | None) -> float | None:
    return round(value, 3) if value is not None else None


def _line_from_item(item: dict, fields: dict) -> dict:
    cartons = _number(item.get('cartons'))
    quantity = _number(item.get('quantity'))
    gross = _number(item.get('gross_weight'))
    net = _number(item.get('net_weight'))
    provided = _number(item.get('coefficient') or item.get('pack_qty') or item.get('pieces_per_carton'))
    if provided and not cartons and quantity:
        cartons = quantity / provided
    coefficient = provided or (quantity / cartons if quantity and cartons else None)
    if coefficient and cartons and not quantity:
        quantity = coefficient * cartons
    gross_per_carton = gross / cartons if gross and cartons else None
    net_per_carton = net / cartons if net and cartons else None
    total_quantity = quantity if quantity is not None else (cartons * coefficient if cartons and coefficient is not None else None)
    contract = fields.get('contract_no') or item.get('contract_no')
    if fields.get('booking_format') == 'Delivery Order':
        contract = item.get('contract_no') or contract
    return normalize_shipment_line({
        'id': uuid4().hex,
        'tradingCompany': 'DK',
        'brand': str(item.get('brand') or item.get('brand_name') or item.get('brandName') or '').strip(),
        'contract': str(contract or ''),
        'filingCode': str(item.get('product_code') or ''),
        'declareCode': str(item.get('product_code') or ''),
        'coefficient': _round(coefficient),
        'quantity': _round(total_quantity),
        'cartons': cartons,
        'grossWeight': gross,
        'netWeight': net,
        'cbm': shipping_number(item.get('cbm')),
        'cartonVolume': shipping_number(item.get('cartonVolume')),
        'category': '塑胶',
        'grossPerCarton': _round(gross_per_carton),
        'netPerCarton': _round(net_per_carton),
        'description': str(item.get('product_name') or ''),
        'department': DEPARTMENT,
        'pallet': None,
        'cartonMark': str(item.get('customer_po') or item.get('po') or ''),
    })


def compute_totals(lines: list[dict]) -> dict:
    def total(key: str) -> float:
        return round(sum(_number(line.get(key)) or 0 for line in lines), 3)
    return {
        'quantity': total('quantity'),
        'cartons': total('cartons'),
        'grossWeight': total('grossWeight'),
        'netWeight': total('netWeight'),
        'cbm': sum(shipment_line_cbm(line) or 0 for line in lines),
    }


def normalize_export_line(line: dict) -> dict:
    quantity = shipping_number(line.get('quantity'))
    cartons = shipping_number(line.get('cartons'))
    coefficient = shipping_number(line.get('coefficient'))
    if coefficient is not None and coefficient > 0:
        if cartons is None and quantity is not None:
            line = {**line, 'cartons': quantity / coefficient}
        elif quantity is None and cartons is not None:
            line = {**line, 'quantity': _round(cartons * coefficient)}
    return normalize_shipment_volume(line)


def _transport_company_name(value: str) -> str:
    return str(value or '').strip()


def task_transport(task: ShippingTask, fields: dict) -> str:
    value = _transport_company_name(fields.get('transport_company') or fields.get('transportCompany') or '')
    if value:
        return value
    try:
        items = json.loads(task.items_json or '[]')
    except (TypeError, ValueError):
        items = []
    names = {
        name for item in items if isinstance(item, dict)
        and (name := _transport_company_name(item.get('transport_company') or item.get('transportCompany')))
    } if isinstance(items, list) else set()
    return names.pop() if len(names) == 1 else ''


def format_table_name(transport: str, origin_port: str) -> str:
    clean_transport = str(transport or '').strip().rstrip('，, ')
    carrier = (clean_transport if clean_transport.endswith('运输') else f'{clean_transport}运输') if clean_transport else ''
    clean_port = str(origin_port or '').strip()
    if carrier and clean_port:
        return f'{carrier}，出{clean_port}'
    if clean_port:
        return f'出{clean_port}'
    return carrier


def sheet_title(header: dict) -> str:
    explicit = str(header.get('tableName') or '').strip()
    if explicit:
        return explicit
    return format_table_name(str(header.get('transportCompany') or ''), str(header.get('originPort') or ''))


def sheet_stem(header: dict) -> str:
    so_number = str(header.get('soNo') or header.get('so_number') or '').strip()
    po_number = str(header.get('poNo') or header.get('po_no') or '').strip()
    reference = so_number or po_number
    return f'{sheet_title(header)}_{reference}' if reference else sheet_title(header)


def sheet_filename(header: dict) -> str:
    if shipping_casdon.current(header):
        return sheet_xlsx_filename(header)
    return shipping_exports._safe_name(f'{sheet_stem(header) or "SO出货表"}.xls')


def sheet_xlsx_filename(header: dict) -> str:
    return shipping_exports._safe_name(f'{sheet_stem(header) or "SO出货表"}.xlsx')


def _consignee(task: ShippingTask, fields: dict) -> str:
    value = str(fields.get('consignee') or fields.get('receiver') or '').strip()
    if value:
        return value
    try:
        items = json.loads(task.items_json or '[]')
    except (TypeError, ValueError):
        items = []
    for item in items if isinstance(items, list) else []:
        value = str((item or {}).get('consignee') or '').strip()
        if value:
            return value
    return ''


def _email_date(value: object) -> str:
    text = str(value or '').strip()
    if not text:
        return ''
    try:
        return parsedate_to_datetime(text).date().isoformat()
    except (TypeError, ValueError):
        return text[:10] if re.match(r'^\d{4}-\d{2}-\d{2}', text) else ''


def cabinet_fields(task: ShippingTask, fields: dict) -> dict:
    return {
        'plannedShipDate': getattr(task, 'planned_ship_date', '') or fields.get('planned_ship_date') or '',
        'siDeadline': getattr(task, 'si_deadline', '') or fields.get('si_deadline') or '',
        'customsCutoff': fields.get('customs_deadline') or fields.get('customs_cutoff') or '',
        'etd': fields.get('etd') or fields.get('maersk_etd') or '',
        'eta': fields.get('eta') or '',
        'terminal': fields.get('terminal') or '',
        'dischargePort': fields.get('to_port') or fields.get('port_of_discharge') or '',
        'customer': fields.get('customer') or task.customer or '',
    }


def _header(task: ShippingTask, fields: dict, number: str) -> dict:
    today = _today()
    try:
        items = json.loads(task.items_json or '[]')
    except (TypeError, ValueError):
        items = []
    po_no = ''
    contract_no = ''
    filing_code = ''
    brand_note = str(fields.get('brand') or fields.get('brand_name') or '')
    for item in items if isinstance(items, list) else []:
        po_no = po_no or str((item or {}).get('customer_po') or '').strip()
        contract_no = contract_no or str((item or {}).get('contract_no') or '').strip()
        filing_code = filing_code or str((item or {}).get('product_code') or '').strip()
        brand_note = brand_note or str((item or {}).get('brand') or '').strip()
    if fields.get('booking_format') == 'Delivery Order':
        contract_no = str(fields.get('contract_no') or '')
    transport_name = task_transport(task, fields)
    origin_port = task_origin_port(task, fields)
    return {
        'shipper': str(fields.get('shipper') or SHIPPER),
        'booking_format': fields.get('booking_format', ''),
        'shipment_mode': fields.get('shipment_mode', ''),
        'containerSo': fields.get('container_so', ''),
        'consignee': _consignee(task, fields) or '华登玩具制品有限公司',
        'tradingCompany': 'DK',
        'soNo': task.so_number or str(fields.get('so_number') or ''),
        'poNo': po_no,
        'contractNo': contract_no or str(fields.get('contract_no') or ''),
        'filingCode': filing_code,
        'vessel': str(fields.get('vessel_name') or ''),
        'voyage': str(fields.get('voyage_no') or ''),
        'containerType': _container_label(task.container_type or str(fields.get('container_type') or '')),
        'cutoff': task.cutoff_date or str(fields.get('cutoff_date') or ''),
        'sheetDate': today.isoformat(),
        'preparer': PREPARERS[0],
        'brandNote': brand_note,
        'originPort': origin_port,
        'transportCompany': transport_name,
        'tableName': format_table_name(transport_name, origin_port),
        'number': number,
        'plate': '',
        'containerNo': '',
        'sealNo': '',
        'tareWeight': '',
        'destinationCountry': task.destination_country or str(fields.get('destination_country') or ''),
        'destination': str(fields.get('destination') or fields.get('to_port') or ''),
        'bookingDate': str(fields.get('booking_date') or ''),
        'bookingNo': str(fields.get('booking_no') or fields.get('so_number') or ''),
        'tradeTerm': str(fields.get('trade_term') or 'FOB'),
        'shippingClerk': str(fields.get('shipping_clerk') or PREPARERS[0]),
        'truckHead': str(fields.get('truck_head') or ''),
        'cartonMark': str(fields.get('carton_mark') or ''),
        'blNo': str(fields.get('bl_no') or ''),
        'photoNote': '注，要照相',
        'department': DEPARTMENT,
        'remark': '',
    }


def draft(db, user: AuthContext, factory_id: str, task_id: str, *, mail_source: bool = False, variant: str = 'dk') -> dict:
    authorize(user, factory_id, 'read')
    task = db.scalar(select(ShippingTask).where(ShippingTask.id == task_id, ShippingTask.factory_id == factory_id))
    if task is None:
        raise HTTPException(404, '船务排期不存在')
    fields = task_fields(db, task)
    task = draft_task(db, task, fields)

    lines = []
    for item in json.loads(task.items_json or '[]'):
        line = _line_from_item(item, fields)
        if variant == 'dk':
            if names := product_name_pair(item):
                line['productNames'] = names
                line['description'] = line['description'] or names['zh']
            if count := inner_pack(item):
                line['innerPack'] = count
            line['declareCode'] = str(item.get('declare_code') or item.get('declareCode') or line['filingCode'])
            line['customer'] = str(item.get('customer') or item.get('customer_name') or item.get('client') or '')
            line['tradingCompany'] = str(item.get('trading_house') or item.get('trading_company')
                                         or item.get('tradingCompany') or '').strip()
            line['country'] = str(item.get('country') or item.get('destination_country') or '')
        line['source'] = {
            'contract': str(item.get('contract_no') or ''),
            'tradingHouse': str(item.get('trading_house') or item.get('trading_company') or task.customer or ''),
            'country': str(item.get('country') or item.get('destination_country') or ''),
            'brand': str(item.get('brand') or item.get('brand_name') or item.get('brandName') or ''),
            'so': str(item.get('so_number') or ''),
            'shippingNote': str(item.get('shipping_note') or item.get('shippingNote') or ''),
            'remark': str(item.get('remark') or ''),
            'grossWeight': _number(item.get('gross_weight')),
            'netWeight': _number(item.get('net_weight')),
            'cbm': _number(item.get('cbm')),
        }
        lines.append(line)
    number = '' if mail_source else next_number(db, factory_id)
    header = _header(task, fields, number)
    if variant == 'dk':
        header.update(cabinet_fields(task, fields))
        header['originPortDetail'] = task_port_detail(task, fields, header['originPort'])
        header['shipper'] = SHIPPER if factory_id == 'huaxing' else str(fields.get('shipper') or '').strip()
        if fields.get('container_so'):
            header['soNo'] = fields['container_so']
        declared = str(fields.get('trading_house') or fields.get('trading_company') or '').strip()
        companies = {line['tradingCompany'] for line in lines if line['tradingCompany']}
        if declared:
            header['tradingCompany'] = declared
        elif companies:
            header['tradingCompany'] = next(iter(companies)) if len(companies) == 1 else ''
        else:
            header['tradingCompany'] = str(header['customer'] or header['tradingCompany']).strip()
        for line in lines:
            line['tradingCompany'] = line['tradingCompany'] or declared or line['customer'] or header['tradingCompany']
    # W and HQ share this reader. DK takes its carrier from the source, never a factory mapping.
    if variant in ('w217', 'hq'):
        header['sheetDate'] = _email_date(fields.get('received_at')) or header['sheetDate']
        apply_draft(db, task, fields, header, lines)
    return {
        'number': number,
        **({'shipperFromMail': bool(header['shipper'])} if variant == 'dk' and factory_id != 'huaxing' else {}),
        'header': header,
        'lines': lines,
        'totals': compute_totals(lines),
        'taskId': task.id,
    }


def _format_date(value: str) -> str:
    text = (value or '')[:10]
    try:
        day = date.fromisoformat(text)
    except ValueError:
        return value or ''
    return f'{day.year}年{day.month}月{day.day}日'


def _display_cutoff(value: str) -> str:
    if not value:
        return ''
    if 'T' in value:
        day, clock = value.split('T', 1)
        return f'{_format_date(day)} {clock[:5]}'
    return _format_date(value)


def _style_from_template(book, xf_index: int, *, centered: bool = False) -> xlwt.XFStyle:
    xf = book.xf_list[xf_index]
    style = xlwt.XFStyle()
    font = book.font_list[xf.font_index]
    style.font = xlwt.Font()
    style.font.name = font.name
    style.font.height = font.height
    style.font.bold = bool(font.bold)
    style.font.italic = bool(font.italic)
    style.font.underline = font.underline_type
    style.font.colour_index = font.colour_index
    style.font.struck_out = bool(font.struck_out)
    style.font.family = font.family
    style.font.charset = font.character_set
    border = xf.border
    style.borders = xlwt.Borders()
    style.borders.left = border.left_line_style
    style.borders.right = border.right_line_style
    style.borders.top = border.top_line_style
    style.borders.bottom = border.bottom_line_style
    style.borders.left_colour = border.left_colour_index
    style.borders.right_colour = border.right_colour_index
    style.borders.top_colour = border.top_colour_index
    style.borders.bottom_colour = border.bottom_colour_index
    background = xf.background
    if background.fill_pattern:
        style.pattern = xlwt.Pattern()
        style.pattern.pattern = background.fill_pattern
        style.pattern.pattern_fore_colour = background.pattern_colour_index
        style.pattern.pattern_back_colour = background.background_colour_index
    alignment = xf.alignment
    style.alignment = xlwt.Alignment()
    style.alignment.horz = xlwt.Alignment.HORZ_CENTER if centered else alignment.hor_align
    style.alignment.vert = xlwt.Alignment.VERT_CENTER if centered else alignment.vert_align
    style.alignment.wrap = alignment.text_wrapped
    style.alignment.rota = alignment.rotation
    style.alignment.inde = 0 if centered else alignment.indent_level
    style.alignment.shri = alignment.shrink_to_fit
    try:
        format_string = book.format_map[xf.format_key].format_str
    except KeyError:
        format_string = 'General'
    style.num_format_str = format_string or 'General'
    return style
DK_TEMPLATE = Path(__file__).resolve().parent.parent / 'templates' / 'dk_w11_coefficient.xls'


def _render_template(payload: dict) -> bytes:
    """Fill the original DK W11 workbook so borders, fills and print settings stay identical."""
    header = payload.get('header') or {}
    lines = payload.get('lines') or []
    book_in = xlrd.open_workbook(str(DK_TEMPLATE), formatting_info=True)
    for fmt in book_in.format_map.values():
        if fmt.format_str is None:
            fmt.format_str = 'General'
    slots = detail_slots(lines)
    extra = max(0, len(slots) - 5)
    book = copy_xls_with_space(book_in, 12, extra)
    sheet = book.get_sheet(0)
    sheet.name = worksheet_name(sheet_title(header), 'SO 出货表')
    book._Workbook__worksheets = [sheet]
    book._Workbook__worksheet_idx_from_name = {sheet.name: 0}
    book._Workbook__active_sheet = 0
    sheet.portrait = False
    sheet.paper_size_code = 9
    sheet.print_scaling = 100
    sheet.fit_num_pages = 1
    sheet.fit_width_to_pages = 1
    sheet.fit_height_to_pages = 1
    sheet.print_centered_horz = 1
    sheet.print_centered_vert = 1
    sheet.print_grid = False
    sheet.left_margin = 0.16
    sheet.right_margin = 0.16
    sheet.top_margin = 0.3
    sheet.bottom_margin = 0.3
    sheet.row(6).height = 800
    for row_index in range(0, 4):
        sheet.row(row_index).height = 760
    sheet.row(4).height = 600
    sheet.row(5).height = 620
    sheet.col(19).hidden = True
    sheet.col(MANUAL_CBM_COLUMN).hidden = True
    sheet.write(6, MANUAL_CBM_COLUMN, MANUAL_CBM_HEADER)
    sheet.write(6, 19, '每箱体积 (ft³)')
    source = book_in.sheet_by_index(0)
    cache: dict[tuple[int, bool], xlwt.XFStyle] = {}

    def style_at(row: int, col: int, centered: bool = False) -> xlwt.XFStyle:
        index = source.cell_xf_index(row, col)
        key = (index, centered)
        if key not in cache:
            cache[key] = _style_from_template(book_in, index, centered=centered)
        return cache[key]

    def write(row: int, col: int, value, style_row: int | None = None, style_col: int | None = None, style=None, *, detail=False, centered=False):
        style_row = row if style_row is None else style_row
        if not detail and row >= 12:
            row += extra
        row_obj = sheet.row(row)
        cells = getattr(row_obj, '_Row__cells', {})
        if col in cells:
            del cells[col]
        cell_style = style or style_at(style_row, style_col if style_col is not None else col, detail or centered)
        write_xls_value(book, sheet, row, col, value, cell_style)

    write(0, 0, f'发货商：{header.get("shipper") or SHIPPER}')
    write(0, 11, f'柜S/O:{header.get("soNo") or ""}')
    write(1, 0, f'收货商：{header.get("consignee") or ""}')
    write(1, 11, f'船名:{header.get("vessel") or ""}')
    write(2, 0, 'TO: ')
    write(2, 1, '谢国祥')
    write(2, 11, f'航次:{header.get("voyage") or ""}')
    write(3, 0, 'CC:')
    write(3, 1, 'Carmen')
    write(3, 11, f'提单号：{header.get("blNo") or ""}')
    write(3, 4, sheet_title(header))
    try:
        day = date.fromisoformat(str(header.get('sheetDate') or '')[:10])
        date_style = _style_from_template(book_in, source.cell_xf_index(4, 1))
        date_style.num_format_str = 'm/d'
        write(4, 1, datetime(day.year, day.month, day.day), style=date_style)
    except ValueError:
        write(4, 1, header.get('sheetDate') or '')
    write(4, 11, header.get('number') or '')
    write(4, 12, '柜')
    write(5, 1, header.get('destinationCountry') or '')
    write(5, 3, f'柜型:{header.get("containerType") or "40HQ"}')
    write(5, 5, f'成交方式：{header.get("tradeTerm") or "FOB"}')
    write(5, 11, '载柜号:')

    def header_align_style(row: int, col: int) -> xlwt.XFStyle:
        style = _style_from_template(book_in, source.cell_xf_index(row, col))
        style.alignment.horz = xlwt.Alignment.HORZ_LEFT
        style.alignment.vert = xlwt.Alignment.VERT_CENTER
        style.alignment.wrap = 1
        return style

    for row, text in (
        (0, f'柜S/O:{header.get("soNo") or ""}'),
        (1, f'船名:{header.get("vessel") or ""}'),
        (2, f'航次:{header.get("voyage") or ""}'),
        (3, f'提单号：{header.get("blNo") or ""}'),
        (4, header.get('number') or ''),
        (5, '载柜号:'),
    ):
        write(row, 11, text, style=header_align_style(row, 11))
    write(4, 12, '柜', style=header_align_style(4, 12))

    has_brand = any(line.get('brand') for line in lines)
    for col, text in enumerate(source.row_values(6, 0, 16)):
        write(6, col, text, centered=True)
    if has_brand:
        write(6, 16, '品牌', style_col=14, centered=True)
    for index in range(5 + extra):
        row = 7 + index
        # Repeat an ordinary cargo row when the original detail area grows.
        style_row = row if index < 5 else max(11, row - extra)
        if 5 <= index < 5 + extra:
            sheet.row(row).height = sheet.row(11).height
            sheet.row(row).height_mismatch = True
        slot = slots[index] if index < len(slots) else None
        if has_brand:
            write(row, 16, (slot[1].get('brand') or '') if slot else '', style_row=style_row, style_col=14, detail=True)
        if slot is None:
            for col in range(16):
                write(row, col, '', style_row=style_row, detail=True)
            continue
        number, line = slot
        values = [number, line.get('tradingCompany') or 'DK', line.get('contract') or '',
                  line.get('filingCode') or '', line.get('declareCode') or '', line.get('quantity'), line.get('cartons'),
                  line.get('grossWeight'), line.get('netWeight'), xls_cbm(line, row, 'G'), line.get('category') or '塑胶',
                  line.get('grossPerCarton'), line.get('netPerCarton'),
                  line.get('description') or '', line.get('cartonMark') or header.get('cartonMark') or '',
                  line.get('department') or DEPARTMENT]
        excel_row = row + 1
        if line.get('cartons') is not None and line.get('grossPerCarton') is not None:
            values[7] = XlsFormula(
                f'IF(OR(G{excel_row}="",L{excel_row}=""),"",ROUND(G{excel_row}*L{excel_row},0))',
                line.get('grossWeight'),
            )
        if line.get('cartons') is not None and line.get('netPerCarton') is not None:
            values[8] = XlsFormula(
                f'IF(OR(G{excel_row}="",M{excel_row}=""),"",ROUND(G{excel_row}*M{excel_row},0))',
                line.get('netWeight'),
            )
        for col, value in enumerate(values):
            write(row, col, value, style_row=style_row, detail=True)
        sheet.write(row, 19, shipment_carton_volume(line))
        if manual_shipment_cbm(line) is not None:
            sheet.write(row, MANUAL_CBM_COLUMN, True)

    write(15, 6, f'车牌:{header.get("plate") or ""}')
    write(16, 4, header.get('photoNote') or '注:要照相')
    write(16, 6, f'柜号：{header.get("containerNo") or ""}')
    write(17, 6, f'封条号：{header.get("sealNo") or ""}')
    write(17, 11, f'品牌:{header.get("brandNote") or ""}')
    tare = str(header.get('tareWeight') or '')
    write(18, 6, f'空柜重量:{tare}{"KGS" if tare and not tare.upper().endswith("KGS") else ""}')
    write(17, 16, '')
    write(18, 16, str(header.get('vehicle') or ''))
    write(18, 17, '')
    write(19, 4, '合计', centered=True)
    totals = compute_totals(lines)
    for col, key in ((5, 'quantity'), (6, 'cartons'), (7, 'grossWeight'), (8, 'netWeight'), (9, 'cbm')):
        letter = chr(ord('A') + col)
        formula = f'SUM({letter}8:{letter}{12 + extra})'
        value = XlsFormula(formula, totals[key], '0.00' if key == 'cbm' else '0')
        write(19, col, value, centered=True)
    write(20, 0, f' 截数期: {_display_cutoff(header.get("cutoff") or "")}')
    write(20, 8, f'      日期  : {_format_date(header.get("sheetDate") or "")}')
    write(20, 12, f'制表人: {header.get("preparer") or PREPARERS[0]}')

    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def render_xls(payload: dict) -> bytes:
    payload = {**payload, 'lines': [normalize_export_line(line) for line in payload.get('lines') or []]}
    if shipping_casdon.current(payload.get('header') or {}):
        return shipping_casdon.render(payload['header'], payload['lines'], factory_id=payload.get('factory_id', ''))
    if DK_TEMPLATE.exists():
        return _render_template(payload)
    return _render_built(payload)


def _render_built(payload: dict) -> bytes:
    """Render the DK sheet with the exact W11 template geometry (33 rows / 17 columns)."""
    header = payload.get('header') or {}
    lines = payload.get('lines') or []
    slots = detail_slots(lines)
    extra = max(0, len(slots) - 5)
    totals = compute_totals(lines)
    book = xlwt.Workbook(encoding='utf-8')
    sheet = book.add_sheet(worksheet_name(sheet_title(header), 'SO 出货表'))
    sheet.col(19).hidden = True
    sheet.col(MANUAL_CBM_COLUMN).hidden = True
    sheet.write(6, MANUAL_CBM_COLUMN, MANUAL_CBM_HEADER)
    sheet.write(6, 19, '每箱体积 (ft³)')

    widths = [1900, 3264, 3264, 4454, 1632, 1568, 1952, 1920, 1792, 1344, 1632, 1600, 3402, 1300]
    for index, width in enumerate(widths):
        sheet.col(index).width = width
    for row in range(33 + extra):
        sheet.row(row).height = 620
    sheet.portrait = True
    sheet.paper_size_code = 9
    sheet.print_scaling = 70
    sheet.fit_num_pages = 1
    sheet.fit_width_to_pages = 1
    sheet.fit_height_to_pages = 1
    sheet.left_margin = 0.24
    sheet.right_margin = 0.16
    sheet.top_margin = 0.53
    sheet.bottom_margin = 0.51

    font = xlwt.Font(); font.name = '宋体'; font.height = 220
    bold_font = xlwt.Font(); bold_font.name = '宋体'; bold_font.height = 220; bold_font.bold = True
    title_font = xlwt.Font(); title_font.name = '宋体'; title_font.height = 240
    borders = xlwt.Borders()
    for side in ('left', 'right', 'top', 'bottom'):
        setattr(borders, side, xlwt.Borders.THIN)
    base = xlwt.XFStyle(); base.font = font; base.borders = borders
    bold = xlwt.XFStyle(); bold.font = bold_font; bold.borders = borders
    plain_bold = xlwt.XFStyle(); plain_bold.font = bold_font
    title = xlwt.XFStyle(); title.font = title_font
    date_style = xlwt.XFStyle(); date_style.num_format_str = 'm"月"d"日"'; date_style.font = font; date_style.borders = borders
    center = xlwt.Alignment(); center.horz = xlwt.Alignment.HORZ_CENTER; center.vert = xlwt.Alignment.VERT_CENTER; center.wrap = 1
    left = xlwt.Alignment(); left.horz = xlwt.Alignment.HORZ_LEFT; left.vert = xlwt.Alignment.VERT_CENTER; left.wrap = 1
    base.alignment = left; bold.alignment = center
    detail_style = copy(base)
    detail_style.alignment = center

    def put(row, col, value, style=base, *, detail=False):
        if row >= 12 and not detail:
            row += extra
        write_xls_value(book, sheet, row, col, value, style)

    merged = {
        (0, 10): (f'柜S/O:{header.get("soNo") or ""}', bold),
        (1, 10): (f'船名:{header.get("vessel") or ""}', bold),
        (2, 10): (f'航次:{header.get("voyage") or ""}', bold),
        (3, 10): (f'提单号：{header.get("blNo") or ""}', bold),
        (15, 5): (f'车牌:{header.get("plate") or ""}', title),
        (16, 5): (f'柜号：{header.get("containerNo") or ""}', title),
        (16, 10): (f'注:{header.get("brandNote") or ""}', title),
        (17, 5): (f'封条号：{header.get("sealNo") or ""}', title),
        (18, 5): (f'空柜重量:{header.get("tareWeight") or ""}', title),
    }
    for r1, c1, r2, c2 in (
        (0, 10, 0, 13), (1, 10, 1, 13), (2, 10, 2, 13), (3, 10, 3, 13),
        (15, 5, 15, 7), (16, 5, 16, 7), (16, 10, 16, 12), (17, 5, 17, 7),
        (17, 10, 17, 12), (18, 5, 18, 7), (18, 10, 18, 12), (19, 10, 19, 12),
    ):
        value, style = merged.get((r1, c1), ('', base))
        offset = extra if r1 >= 12 else 0
        sheet.write_merge(r1 + offset, r2 + offset, c1, c2, value, style)

    put(0, 0, f'发货商：{header.get("shipper") or SHIPPER}', plain_bold)
    put(1, 0, f'收货商：{header.get("consignee") or ""}', plain_bold)
    put(2, 0, 'TO: ', plain_bold)
    put(2, 1, '谢国祥', plain_bold)
    put(3, 0, 'CC:', plain_bold)
    put(3, 1, 'Carmen', plain_bold)

    try:
        day = date.fromisoformat(str(header.get('sheetDate') or '')[:10])
        put(4, 1, datetime(day.year, day.month, day.day), date_style)
    except ValueError:
        put(4, 1, header.get('sheetDate') or '')
    put(4, 4, sheet_title(header), plain_bold)
    put(4, 10, header.get('number') or '', bold)
    put(4, 11, '柜', plain_bold)
    put(5, 0, '国名：', plain_bold)
    put(5, 1, header.get('destinationCountry') or '', plain_bold)
    put(5, 4, f'     柜型:{header.get("containerType") or "40HQ"}', plain_bold)
    put(5, 10, '         载柜号:', plain_bold)

    headers = ['洋行', '合同', '备案货号', '走货申报货号', '数量', '件数', '毛重', '净重', '体积CBM',
               '玩具类别', 'KG/箱\n（毛重）', 'KG/箱\n（净重）', '每单/\n总件数', '部门']
    has_brand = any(line.get('brand') for line in lines)
    if has_brand:
        sheet.col(14).width = 3520
        headers.append('品牌')
    for col, text in enumerate(headers):
        put(6, col, text, bold)

    for index in range(5 + extra):
        row = 7 + index
        slot = slots[index] if index < len(slots) else None
        if slot is None:
            for col in range(len(headers)):
                put(row, col, '', detail_style, detail=True)
            continue
        _, line = slot
        values = [line.get('tradingCompany') or 'DK', line.get('contract') or '', line.get('filingCode') or '',
                  line.get('declareCode') or '', line.get('quantity'), line.get('cartons'),
                  line.get('grossWeight'), line.get('netWeight'), xls_cbm(line, row, 'F'),
                  line.get('category') or '塑胶', line.get('grossPerCarton'), line.get('netPerCarton'), line.get('description') or '',
                  line.get('department') or DEPARTMENT]
        if has_brand:
            values.append(line.get('brand') or '')
        for col, value in enumerate(values):
            if value is not None:
                put(row, col, value, detail_style, detail=True)
        sheet.write(row, 19, shipment_carton_volume(line))
        if manual_shipment_cbm(line) is not None:
            sheet.write(row, MANUAL_CBM_COLUMN, True)

    put(20, 3, '合计', bold)
    for col, key in ((5, 'cartons'), (6, 'grossWeight'), (7, 'netWeight')):
        put(20, col, totals[key], bold)
    put(20, 4, XlsFormula(f'SUM(E8:E{12 + extra})', totals['quantity']), bold)
    put(20, 8, XlsFormula(f'SUM(I8:I{12 + extra})', totals['cbm'], '0.00'), bold)

    put(16, 3, header.get('photoNote') or '注，要照相', title)

    put(22, 0, f' 截数期 {_display_cutoff(header.get("cutoff") or "")}', title)
    put(22, 7, f'      日期   {_format_date(header.get("sheetDate") or "")}', title)
    put(23, 0, ' 制表人:', title)
    put(23, 1, header.get('preparer') or PREPARERS[0], title)

    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def schedule_lines(db, user: AuthContext, factory_id: str, query: str) -> dict:
    authorize(user, factory_id, 'read')
    keyword = (query or '').strip().lower()
    if not keyword:
        raise HTTPException(422, '请输入合同号、SO 或备案货号')
    tasks = db.scalars(select(ShippingTask).where(ShippingTask.factory_id == factory_id)).all()
    rows = []
    seen = set()
    identify = owner_key(db, factory_id)
    evidence = schedule_evidence(db, factory_id, tasks)
    for task in visible_tasks(tasks):
        so_number = str(task.so_number or '')
        try:
            items = evidence[task.id] if task.id in evidence else json.loads(task.items_json or '[]')
        except (TypeError, ValueError):
            continue
        for item in items if isinstance(items, list) else []:
            contract = str((item or {}).get('contract_no') or '')
            if not accepts_schedule_contract(factory_id, contract):
                continue
            product = str((item or {}).get('product_code') or '')
            haystack = f'{contract} {so_number} {product}'.lower()
            if keyword not in haystack:
                continue
            key = (contract, product, so_number, identify(item, task.customer), item.get('customer_po'), item.get('quantity'))
            if key in seen:
                continue
            seen.add(key)
            customer = item.get('customer') or item.get('customer_name') or task.customer
            rows.append({**item, 'so_number': so_number, 'customer': customer})
            rows[-1].pop('_schedule_file', None)
    return {'lines': schedule_owners(db, factory_id, rows[:200])}


def search_products(db, user: AuthContext, factory_id: str, query: str) -> dict:
    authorize(user, factory_id, 'read')
    needle = (query or '').strip().lower()
    if not needle:
        return {'items': []}
    tokens = [token for token in re.split(r'[\s/,，]+', needle) if token]
    rows: list[dict] = []
    seen = set()
    identify = owner_key(db, factory_id)

    def add(item: dict, so_number: str = '', customer: str = '', source: str = 'schedule', task_id: str = '') -> None:
        code = str(item.get('product_code') or '').strip()
        contract = str(item.get('contract_no') or '').strip()
        if not code:
            return
        haystack = f'{code} {contract} {item.get("customer_po") or ""} {so_number} {item.get("booking_no") or ""} {item.get("product_name") or ""} {item.get("description") or ""}'.lower()
        compact = re.sub(r'\s+', '', haystack)
        if not all(token in haystack or re.sub(r'\s+', '', token) in compact for token in tokens):
            return
        key = (contract, code, so_number, identify(item, customer), item.get('customer_po'), item.get('quantity'))
        if key in seen:
            return
        seen.add(key)
        row = {**item, 'so_number': so_number, 'customer': item.get('customer') or item.get('customer_name') or customer, 'source': source}
        row.pop('mail_so', None)
        row.pop('_schedule_file', None)
        if source == 'schedule':
            row['_search_task'] = task_id
        rows.append(row)

    tasks = db.scalars(select(ShippingTask).where(ShippingTask.factory_id == factory_id)).all()
    evidence = schedule_evidence(db, factory_id, tasks)
    for task in visible_tasks(tasks):
        try:
            items = evidence[task.id] if task.id in evidence else json.loads(task.items_json or '[]')
        except (TypeError, ValueError):
            items = []
        for item in items if isinstance(items, list) else []:
            add(item or {}, str(task.so_number or ''), str(task.customer or ''), 'schedule', task.id)

    if rows:
        hits = rows[:200]
        matched = {row['_search_task'] for row in hits}
        mail_sos = confirmed_mail_sos(db, factory_id, (t for t in tasks if t.id in matched))
        for row in hits:
            if number := mail_sos.get(row.pop('_search_task')):
                row['mail_so'] = number
        return {'items': schedule_owners(db, factory_id, hits)}
    ledger = db.scalars(select(OrderLedgerLine).where(
        OrderLedgerLine.factory_id == factory_id,
        OrderLedgerLine.status == 'active',
    )).all()
    for line in ledger:
        data = line.data if isinstance(line.data, dict) else {}
        contract = str(data.get('contract_no') or '')
        add({
            **({'factory': data['factory_name']} if data.get('factory_name') else {}),
            'trading_house': data.get('trading_house') or data.get('trading_company') or data.get('tradingHouse') or data.get('洋行') or '',
            'product_code': line.product_no,
            'product_name': data.get('product_name_zh') or data.get('product_name') or '',
            **({'schedule_product_names': names} if (names := product_name_pair(data)) else {}),
            'quantity': float(line.quantity or 0),
            'cartons': data.get('carton_count'),
            'coefficient': data.get('coefficient'),
            **({'inner_pack': count} if (count := inner_pack(data)) else {}),
            'gross_weight': data.get('gross_weight'),
            'net_weight': data.get('net_weight'),
            'cbm': data.get('cbm'),
            'contract_no': contract,
            'customer_po': data.get('po_no'),
            'country': data.get('country'),
            'consignee': data.get('consignee'),
            'brand': data.get('brand') or data.get('brand_name') or data.get('brandName') or '',
        }, str(line.reference_no or ''), str(line.customer_name or ''), 'order')
    return {'items': schedule_owners(db, factory_id, rows[:200])}


def _sheet_codes(header: dict, lines: list) -> list[str]:
    codes: list[str] = []
    for line in lines if isinstance(lines, list) else []:
        code = str(
            (line or {}).get('filingCode')
            or (line or {}).get('declareCode')
            or (line or {}).get('itemNo')
            or (line or {}).get('product_code')
            or ''
        ).strip()
        if code and code not in codes:
            codes.append(code)
    header_code = str(header.get('filingCode') or header.get('itemNo') or '').strip()
    if not codes and header_code:
        codes.append(header_code)
    return codes


def _safe_json_list(raw: str | None) -> list:
    try:
        parsed = json.loads(raw or '[]')
    except (TypeError, ValueError):
        return []
    return parsed if isinstance(parsed, list) else []


def _norm_set(values: list) -> set[str]:
    return {str(v).strip().lower() for v in values if str(v or '').strip()}


def build_filing_code_index(db, factory_id: str) -> dict:
    """Preload ShippingTask items and active OrderLedgerLine entries for filing-code resolution."""
    task_by_id: dict[str, ShippingTask] = {}
    entries: list[tuple[str, str, str, str]] = []
    tasks = db.scalars(select(ShippingTask).where(ShippingTask.factory_id == factory_id)).all()
    for task in tasks:
        task_by_id[task.id] = task
        for item in _safe_json_list(task.items_json):
            if not isinstance(item, dict):
                continue
            prod = str(item.get('product_code') or item.get('filingCode') or '').strip()
            if prod:
                entries.append((
                    str(task.so_number or ''),
                    str(item.get('contract_no') or ''),
                    str(item.get('customer_po') or ''),
                    prod,
                ))
    ledger_rows = db.scalars(select(OrderLedgerLine).where(
        OrderLedgerLine.factory_id == factory_id,
        OrderLedgerLine.status == 'active',
    )).all()
    for line in ledger_rows:
        raw_data = line.data
        if isinstance(raw_data, str):
            try:
                raw_data = json.loads(raw_data)
            except (TypeError, ValueError):
                raw_data = {}
        data = raw_data if isinstance(raw_data, dict) else {}
        prod = str(line.product_no or '').strip()
        if prod:
            entries.append((
                str(line.reference_no or ''),
                str(data.get('contract_no') or ''),
                str(data.get('po_no') or ''),
                prod,
            ))
    return {'task_by_id': task_by_id, 'entries': entries}


def resolve_filing_codes(
    db, factory_id: str, header: dict, lines: list, *,
    task_id: str = '', index: dict | None = None,
) -> list[str]:
    """Resolve filing codes from header/lines first, falling back to linked tasks and active order ledger."""
    codes = _sheet_codes(header, lines)
    if codes:
        return codes
    if db is None or not factory_id:
        return []
    idx = index if index is not None else build_filing_code_index(db, factory_id)
    task_so = ''
    if task_id and task_id in idx['task_by_id']:
        task = idx['task_by_id'][task_id]
        task_so = str(task.so_number or '').strip()
        task_codes: list[str] = []
        for item in _safe_json_list(task.items_json):
            if not isinstance(item, dict):
                continue
            prod = str(item.get('product_code') or item.get('filingCode') or '').strip()
            if prod and prod not in task_codes:
                task_codes.append(prod)
        if task_codes:
            return task_codes

    line_list = lines if isinstance(lines, list) else []
    so_candidates = _norm_set([
        header.get('soNo'), header.get('bookingNo'), task_so,
        *[(line or {}).get('so') for line in line_list],
        *[(line or {}).get('booking') for line in line_list],
    ])
    contract_candidates = _norm_set([
        header.get('contractNo'),
        *[(line or {}).get('contract') for line in line_list],
        *[(line or {}).get('salesConf') for line in line_list],
    ])
    po_candidates = _norm_set([
        header.get('poNo'), header.get('cartonMark'),
        *[(line or {}).get('po') for line in line_list],
        *[(line or {}).get('cartonMark') for line in line_list],
    ])

    matched: list[str] = []
    for ref, contract, po, prod in idx['entries']:
        r = ref.strip().lower()
        c = contract.strip().lower()
        p = po.strip().lower()
        if (r and r in so_candidates) or (c and c in contract_candidates) or (p and p in po_candidates):
            if prod not in matched:
                matched.append(prod)
    if matched:
        return matched

    for ref, _contract, _po, prod in idx['entries']:
        r = ref.strip().lower()
        if len(r) >= 6 and any(r in candidate for candidate in so_candidates):
            if prod not in matched:
                matched.append(prod)
    return matched


def sheet_code_filename(header: dict, lines: list) -> str:
    codes = _sheet_codes(header, lines)
    base = '_'.join(codes) if codes else 'SO出货表'
    return f'{base}.xls'


def _number_or_none(value):
    try:
        return float(value) if value not in (None, '') else None
    except (TypeError, ValueError):
        return None


def _hq_payload(header: dict, lines: list) -> dict:
    hq_lines = []
    for line in lines if isinstance(lines, list) else []:
        cartons = _number_or_none((line or {}).get('cartons'))
        cbm = _number_or_none((line or {}).get('cbm'))
        hq_lines.append({
            'id': str((line or {}).get('id') or uuid4().hex),
            'tradingHouse': str(header.get('tradingCompany') or (line or {}).get('tradingCompany') or ''),
            'contract': str((line or {}).get('contract') or ''),
            'filingCode': str((line or {}).get('filingCode') or ''),
            'declareCode': str((line or {}).get('declareCode') or ''),
            'brand': str((line or {}).get('brand') or header.get('brandNote') or ''),
            'coefficient': _number_or_none((line or {}).get('coefficient')),
            'quantity': _number_or_none((line or {}).get('quantity')),
            'cartons': cartons,
            'grossWeight': _number_or_none((line or {}).get('grossWeight')),
            'netWeight': _number_or_none((line or {}).get('netWeight')),
            'cbm': cbm,
            'cbmPerCarton': round(cbm / cartons, 6) if cbm and cartons else None,
            'country': str(header.get('destinationCountry') or ''),
            'grossPerCarton': _number_or_none((line or {}).get('grossPerCarton')),
            'netPerCarton': _number_or_none((line or {}).get('netPerCarton')),
            'remark': str((line or {}).get('description') or ''),
            'po': str((line or {}).get('po') or ''),
        })
    to_names = header.get('toNames')
    if not isinstance(to_names, list) or not to_names:
        to_names = ['苏迪', '罗梓良']
    return {
        'header': {
            'toNames': [str(name) for name in to_names if str(name).strip()],
            'fromName': str(header.get('shippingClerk') or '农建壮'),
            'sheetDate': str(header.get('sheetDate') or _today().isoformat()),
            'cutoff': str(header.get('cutoff') or ''),
            'number': str(header.get('truckHead') or header.get('number') or ''),
            'soNo': str(header.get('soNo') or ''),
            'poNo': '',
            'vesselVoyage': vessel_voyage(header.get('vessel'), header.get('voyage')),
            'blNo': '',
            'transportCompany': str(header.get('transportCompany') or ''),
            'containerType': str(header.get('containerType') or ''),
            'tradeTerm': str(header.get('tradeTerm') or 'FOB'),
            'plate': str(header.get('plate') or ''),
            'containerNo': str(header.get('containerNo') or ''),
            'sealNo': str(header.get('sealNo') or ''),
            'tareWeight': str(header.get('tareWeight') or ''),
            'originPort': str(header.get('originPort') or ''),
            'destinationCountry': str(header.get('destinationCountry') or ''),
        },
        'lines': hq_lines,
    }


def _sheet_variant(header: dict) -> str:
    return 'hq' if str(header.get('_variant') or '').lower() == 'hq' else 'dk'


def _sheet_filename(
    header: dict, lines: list, *,
    db=None, factory_id: str = '', task_id: str = '', index: dict | None = None, cabinet_number: str = '',
) -> str:
    variant = _sheet_variant(header)
    ext = '.xlsx' if shipping_casdon.current(header) else '.xls'
    if variant == 'dk':
        if stem := header.get('filenameOverride'):
            return f'{stem}{ext}'
        trading_company = str(header.get('tradingCompany') or '').strip()
        if not trading_company:
            trading_company = next((
                name for line in lines if isinstance(line, dict)
                if (name := str(line.get('tradingCompany') or '').strip())
            ), '')
        port = str(header.get('originPort') or '').strip()
        number = str(cabinet_number or header.get('number') or '').strip()
        match = re.fullmatch(r'([DW]?)\s*([0-9]+)(?:\s*柜)?', number, re.IGNORECASE)
        if shipping_casdon.current(header) and shipping_casdon.is_pickup(header):
            trip = f"{match[1].upper() or 'W'}{match[2]}柜" if match else number
            return shipping_exports.pickup_filename(trading_company, port, trip, ext)
        if match and (match[1].upper() == 'D' or (trading_company and port)):
            prefix = match[1].upper() or 'W'
            port_mark = {'盐田': '盐', '蛇口': '蛇'}.get(port, port)
            cabinet = f'{port_mark}{prefix}{match[2]}柜'
            stem = ' '.join(part for part in (trading_company, cabinet, '出货表') if part)
            return shipping_exports._safe_name(stem + ext)
    codes = resolve_filing_codes(db, factory_id, header, lines, task_id=task_id, index=index)
    if variant == 'hq':
        base = '_'.join(codes) if codes else f"HQ柜出货_{header.get('soNo') or header.get('number') or '未命名'}"
        return f'{base}.xlsx'
    base = '_'.join(codes) if codes else 'SO出货表'
    return f'{base}{ext}'


_FACTORY_FIELDS = ('actualFactoryId', 'factoryVersion', 'factorySnapshot', 'factoryReview', 'factoryCarrier')


def dk_factory_history(
    header: dict, lines: list, existing: ShippingLoadingSheet | ShippingGeneratedDoc | None = None, *,
    regenerate: bool = False,
) -> tuple[dict, list]:
    """Ignore client assignments. On edits keep only the original sheet's own unchanged cargo snapshots."""
    if not isinstance(lines, list) or any(not isinstance(line, dict) for line in lines):
        raise HTTPException(422, '请核对明细格式')

    def without_mapping(record):
        return {key: value for key, value in record.items() if key not in _FACTORY_FIELDS}

    def restore(record, original):
        record.update({key: original[key] for key in _FACTORY_FIELDS if key in original})

    suggested = header.get('factoryCarrier')
    header = without_mapping(header)
    lines = [without_mapping(line) for line in lines]
    if existing is None:
        if suggested and suggested == header.get('transportCompany') and not header.get('transportCompanyEdited'):
            port = header.get('originPort')
            if header.get('tableName') == format_table_name(suggested, port):
                header['tableName'] = format_table_name('', port)
            header['transportCompany'] = ''
        return header, lines

    if not regenerate:
        restore(header, json.loads(existing.header_json or '{}'))

    def identity(line):
        # Regeneration creates fresh line IDs. Require a unique match including the original quantity.
        cargo = tuple(str(line.get(k) or '').strip() for k in ('contract', 'filingCode', 'cartonMark'))
        return (*cargo, shipping_number(line.get('quantity')) if regenerate else str(line.get('id') or '').strip())

    # Reordering, adding or splitting rows must not transfer an old assignment by position.
    originals = {}
    for old in _safe_json_list(existing.lines_json):
        if isinstance(old, dict):
            key = identity(old)
            if (not regenerate and key[3]) or (key[0] and key[1]):
                originals[key] = old if key not in originals else None
    counts = Counter(identity(line) for line in lines)
    for line in lines:
        key = identity(line)
        old = originals.get(key)
        if old and counts[key] == 1:
            restore(line, old)
    return header, lines


def document_task_id(db, record: ShippingGeneratedDoc, header: dict) -> str:
    """A local historic document can have a missing task, but not borrow a live foreign task."""
    source = header.get('sourceTaskId') if record.module == 'so_w217' else record.task_id
    if not source:
        return ''
    local = db.scalar(select(ShippingTask.factory_id == record.factory_id).where(ShippingTask.id == source))
    if local is False:
        raise HTTPException(409, '原单据的任务与当前厂区不一致，请重新选择本厂资料')
    return source if local else ''


def export_source_task(db, factory_id: str, task_id: str) -> ShippingTask | None:
    """Resolve a source within this site before allocating numbers or saving a copy.

    A supplement can use the id of an exported truck instead of a task. Historic
    exports may outlive their task. Standalone workbook keys have no source row.
    """
    if not task_id:
        return None
    task = db.scalar(select(ShippingTask).where(
        ShippingTask.factory_id == factory_id, ShippingTask.id == task_id,
    ))
    if task is not None:
        return task

    doc = ShippingGeneratedDoc
    sheet = ShippingLoadingSheet
    invalid = HTTPException(409, '当前厂区无法使用该来源，请重新选择本厂排期或单据')
    if task_id.startswith('legacy:'):
        # Only record_export can resolve a legacy reference, by site and module.
        raise invalid
    source = db.scalar(select(doc).where(doc.factory_id == factory_id, doc.id == task_id))
    if source is not None:
        # Truck-sourced supplements use a document id. Check its original task too.
        document_task_id(db, source, json.loads(source.header_json or '{}'))
        return None
    # Older clients also send opaque keys. A stale local copy must never
    # legitimize a foreign source. Check for a conflict without loading its data.
    if db.scalar(select(
        select(ShippingTask.id).where(ShippingTask.factory_id != factory_id, ShippingTask.id == task_id).exists()
        | select(doc.id).where(doc.factory_id != factory_id, (doc.id == task_id) | (doc.task_id == task_id)).exists()
        | select(sheet.id).where(sheet.factory_id != factory_id, (sheet.id == task_id) | (sheet.task_id == task_id)).exists()
    )):
        raise invalid
    if task_id.startswith(('task-', 'gen-', 'w217-', 'load-', 'export-')):
        # Do not distinguish a missing system id from one in another factory.
        saved_here = db.scalar(select(
            select(doc.id).where(doc.factory_id == factory_id, doc.task_id == task_id).exists()
            | select(sheet.id).where(sheet.factory_id == factory_id, (sheet.id == task_id) | (sheet.task_id == task_id)).exists()
        ))
        if not saved_here:
            raise invalid
    return None


def export_sheet(db, user: AuthContext, factory_id: str, payload: dict) -> tuple[str, bytes, str]:
    authorize(user, factory_id, 'import')
    header = dict(payload.get('header') or {})
    header.pop('filenameOverride', None)
    lines = payload.get('lines') or []
    task_id = str(payload.get('taskId') or '').strip()
    # A formal cabinet export supersedes its task's generated register entry.
    if task_id.startswith('task-file-') or (factory_id == 'huaxing' and (task_id or payload.get('sheetId'))):
        lock_transaction(db, 'shipping-mail-records', factory_id)
    task = export_source_task(db, factory_id, task_id)
    variant = 'hq' if str(payload.get('variant') or 'dk').lower() == 'hq' else 'dk'
    sheet_id = str(payload.get('sheetId') or '')
    if variant == 'hq':
        capture(db, factory_id, lines)
    if sheet_id or variant == 'dk':
        lock_transaction(db, 'shipping-dk-number', factory_id)
    if variant == 'hq' and task is not None:
        email_day = _email_date(task_fields(db, task).get('received_at'))
        if email_day:
            header['sheetDate'] = email_day
    existing_sheet = None
    if sheet_id:
        existing_sheet = db.scalar(select(ShippingLoadingSheet).where(
            ShippingLoadingSheet.id == sheet_id, ShippingLoadingSheet.factory_id == factory_id,
        ))
        if existing_sheet is None:
            raise HTTPException(404, '要覆盖的柜货单不存在')
        original_header = json.loads(existing_sheet.header_json or '{}')
        if _sheet_variant(original_header) != variant:
            raise HTTPException(409, '柜货单类型不一致，请重新选择原单据')
        if stem := original_header.get('filenameOverride'):
            header['filenameOverride'] = stem
    if variant == 'dk':
        if factory_id == 'huaxing' and existing_sheet is None:
            header.setdefault('shipper', SHIPPER)
        header, lines = dk_factory_history(header, lines, existing_sheet)
        normalize_extra_remarks(header, lines)
        normalize_inner_packs(lines, 'tradingCompany')
        lines = [normalize_export_line(line) for line in lines]
    issued_at = business_now()
    day = issued_at.date().isoformat()
    created_at = issued_at.replace(tzinfo=None).isoformat(timespec='microseconds')
    if variant == 'dk':
        shipping_casdon.stamp_creation(header, created_at)
    header['_variant'] = variant
    override = str(payload.get('cabinetNumberOverride') or '').strip()
    # Overwriting a past sheet moves it to today's register, even if an old
    # client did not send an explicit number. Recheck D numbers under the lock.
    if variant == 'dk' and not override and existing_sheet is not None and re.fullmatch(r'D[1-9][0-9]{0,8}', existing_sheet.number):
        override = existing_sheet.number
    if variant == 'dk' and override:
        number = _explicit_dk_number(db, factory_id, day, override, sheet_id)
    elif existing_sheet is not None:
        number = existing_sheet.number
    elif variant == 'dk':
        counter = _daily_counter(db, factory_id, day)
        counter.last_number += 1
        db.add(counter)
        number = f'W{counter.last_number}'
    else:
        number = str(header.get('number') or '').strip() or next_number(db, factory_id)
    header['number'] = number
    if variant == 'dk' and number.startswith('D') and override:
        header['truckHead'] = f'{number}柜'
    totals = compute_totals(lines)
    filename = _sheet_filename(header, lines, db=db, factory_id=factory_id, task_id=task_id)
    if variant == 'hq':
        from app.services import shipping_zuru
        content = shipping_zuru.render_hq_xlsx(_hq_payload(header, lines))
    else:
        content = render_xls({'factory_id': factory_id, 'header': header, 'lines': lines})
    if existing_sheet is not None:
        existing_sheet.number = number
        existing_sheet.sheet_date = day
        existing_sheet.task_id = task_id
        existing_sheet.header_json = json.dumps(header, ensure_ascii=False)
        existing_sheet.lines_json = json.dumps(lines, ensure_ascii=False)
        existing_sheet.totals_json = json.dumps(totals, ensure_ascii=False)
        existing_sheet.created_by = user.id
        existing_sheet.created_at = created_at
        sheet = existing_sheet
    else:
        sheet = ShippingLoadingSheet(
            id=_new_id(), factory_id=factory_id, number=number,
            sheet_date=day, task_id=task_id,
            header_json=json.dumps(header, ensure_ascii=False),
            lines_json=json.dumps(lines, ensure_ascii=False),
            totals_json=json.dumps(totals, ensure_ascii=False),
            created_by=user.id, created_at=created_at,
        )
        db.add(sheet)
    db.commit()
    return filename, content, number


def list_sheets(db, user: AuthContext, factory_id: str, limit: int = 50, variant: str | None = None) -> list[dict]:
    authorize(user, factory_id, 'read')
    rows = db.scalars(
        select(ShippingLoadingSheet)
        .where(ShippingLoadingSheet.factory_id == factory_id)
        .order_by(ShippingLoadingSheet.created_at.desc())
        .limit(limit)
    ).all()
    index = build_filing_code_index(db, factory_id)
    result = []
    for row in rows:
        header = json.loads(row.header_json or '{}')
        current = _sheet_variant(header)
        if variant and current != variant:
            continue
        lines = json.loads(row.lines_json or '[]')
        codes = resolve_filing_codes(db, factory_id, header, lines, task_id=row.task_id, index=index)
        result.append({
            'id': row.id, 'number': row.number, 'sheetDate': row.sheet_date,
            'filename': _sheet_filename(
                header, lines, db=db, factory_id=factory_id, task_id=row.task_id, index=index, cabinet_number=row.number,
            ),
            'filingCodes': codes,
            'variant': current,
            'task_id': row.task_id,
            'soNo': header.get('soNo') or '',
            'contractNo': header.get('contractNo') or '',
            'transportCompany': _transport_company_name(header.get('transportCompany') or ''),
            'originPort': header.get('originPort') or '',
            'createdAt': row.created_at, 'totals': json.loads(row.totals_json or '{}'),
        })
    return result


def _load_sheet(db, user: AuthContext, factory_id: str, sheet_id: str):
    authorize(user, factory_id, 'read')
    row = db.get(ShippingLoadingSheet, sheet_id)
    if row is None or row.factory_id != factory_id:
        raise HTTPException(404, '柜货单不存在')
    header = json.loads(row.header_json or '{}')
    lines = json.loads(row.lines_json or '[]')
    return row, header, lines


def get_sheet(db, user: AuthContext, factory_id: str, sheet_id: str) -> dict:
    row, header, lines = _load_sheet(db, user, factory_id, sheet_id)
    header['transportCompany'] = _transport_company_name(header.get('transportCompany') or '')
    codes = resolve_filing_codes(db, factory_id, header, lines, task_id=row.task_id)
    return {
        'sourceFactoryId': row.factory_id,
        'id': row.id, 'number': row.number, 'sheetDate': row.sheet_date,
        'filename': _sheet_filename(header, lines, db=db, factory_id=factory_id, task_id=row.task_id, cabinet_number=row.number),
        'createdAt': row.created_at,
        'filingCodes': codes, 'variant': _sheet_variant(header),
        'task_id': row.task_id,
        'header': header, 'lines': lines, 'totals': json.loads(row.totals_json or '{}'),
    }


def download_sheet(db, user: AuthContext, factory_id: str, sheet_id: str) -> tuple[str, bytes]:
    row, header, lines = _load_sheet(db, user, factory_id, sheet_id)
    header['transportCompany'] = _transport_company_name(header.get('transportCompany') or '')
    filename = _sheet_filename(header, lines, db=db, factory_id=factory_id, task_id=row.task_id, cabinet_number=row.number)
    variant = _sheet_variant(header)
    if variant == 'hq':
        from app.services import shipping_zuru
        content = shipping_zuru.render_hq_xlsx(_hq_payload(header, lines))
    else:
        content = render_xls({'factory_id': factory_id, 'header': header, 'lines': lines})
    return filename, content


def open_sheet(db, user: AuthContext, factory_id: str, sheet_id: str) -> dict:
    filename, content = download_sheet(db, user, factory_id, sheet_id)
    path = file_open.open_bytes(filename, content)
    return {'opened': True, 'path': path, 'filename': filename, 'sheets': file_open.workbook_preview(filename, content)}


def preview_sheet(db, user: AuthContext, factory_id: str, sheet_id: str) -> dict:
    filename, content = download_sheet(db, user, factory_id, sheet_id)
    return {'opened': False, 'path': '', 'filename': filename, 'sheets': file_open.workbook_preview(filename, content)}


def update_sheet_header(db, user: AuthContext, factory_id: str, sheet_id: str, payload: dict) -> dict:
    authorize(user, factory_id, 'write')
    lock_transaction(db, 'shipping-dk-number', factory_id)
    row, header, lines = _load_sheet(db, user, factory_id, sheet_id)
    allowed = ('contractNo', 'soNo', 'vessel', 'voyage', 'plate', 'containerNo', 'sealNo', 'tareWeight')
    for key in allowed:
        if key in payload:
            header[key] = str(payload.get(key) or '')
    row.header_json = json.dumps(header, ensure_ascii=False)
    filename = _sheet_filename(header, lines, db=db, factory_id=factory_id, task_id=row.task_id, cabinet_number=row.number)
    db.commit()
    return {'updated': True, 'filename': filename}


def rename_sheet(db, user: AuthContext, factory_id: str, sheet_id: str, filename: str) -> dict:
    authorize(user, factory_id, 'write')
    lock_transaction(db, 'shipping-dk-number', factory_id)
    row, header, lines = _load_sheet(db, user, factory_id, sheet_id)
    if _sheet_variant(header) != 'dk':
        raise HTTPException(404, 'DK 柜货单不存在')
    header['filenameOverride'] = shipping_exports.normalize_filename_stem(filename)
    row.header_json = json.dumps(header, ensure_ascii=False)
    db.commit()
    return {'filename': _sheet_filename(header, lines)}


def delete_sheet(db, user: AuthContext, factory_id: str, sheet_id: str, *, revision: str | None = None) -> dict:
    from app.services.shipping_shipments import check_revision

    authorize(user, factory_id, 'write')
    lock_transaction(db, 'shipping-dk-number', factory_id)
    row = db.get(ShippingLoadingSheet, sheet_id)
    if row is None or row.factory_id != factory_id:
        raise HTTPException(404, '柜货单不存在')
    check_revision(row, revision)
    header = json.loads(row.header_json or '{}')
    if row.sheet_date == _today().isoformat() and _sheet_variant(header) == 'dk':
        # Remember legacy numbers even if the first action after rollout is deletion.
        db.add(_daily_counter(db, factory_id, row.sheet_date))
    db.delete(row)
    db.commit()
    return {'deleted': True}
