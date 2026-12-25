"""补料单 / Shipping Advice sheets."""
import json
import re
from copy import copy
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from itertools import groupby
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy import select

from app.models.shipping_mail import ShippingMailItem, ShippingTask
from app.services.auth import AuthContext
from app.services.customer_order_top_area import insert_rows
from app.services.shipping_sheet_layout import detail_slots
from app.services.shipping_sheet_numbers import shipping_number
from app.services.shipping_links import draft_task
from app.services.shipping_factories import apply_draft
from app.services.shipping_exports import automatic_supplement_name, normalize_filename_stem
from app.services.shipping_mail_service import authorize, task_fields
from app.services.xlsx_formula import save_with_formula_results

HEADERS = ['No.', 'Mix#', 'Container#', 'Seal#', 'Size', 'Item#', 'Description', 'Sales Conf.#',
           'P.O. No.#', 'Ctns', 'pallet', 'Qty (Pcs)', 'Booking#', 'Delivery Date', 'cbm',
           'G.W (kgs)', 'pack (pcs)', 'Container Tare Weight (kgs)', 'VGM (kgs)']

_GRID_EDGE = Side(style='thin', color='FF000000')
_GRID_BORDER = Border(left=_GRID_EDGE, right=_GRID_EDGE, top=_GRID_EDGE, bottom=_GRID_EDGE)

ENGLISH_VALUES = {
    '美国': 'USA', '德国': 'GERMANY', '英国': 'UNITED KINGDOM', '法国': 'FRANCE',
    '荷兰': 'NETHERLANDS', '加拿大': 'CANADA', '澳大利亚': 'AUSTRALIA',
    '日本': 'JAPAN', '韩国': 'SOUTH KOREA', '新加坡': 'SINGAPORE',
    '中国': 'CHINA', '中国台湾': 'TAIWAN', '越南': 'VIETNAM', '泰国': 'THAILAND',
    '马来西亚': 'MALAYSIA', '印度尼西亚': 'INDONESIA', '菲律宾': 'PHILIPPINES',
    '墨西哥': 'MEXICO', '巴西': 'BRAZIL', '阿联酋': 'UAE', '沙特阿拉伯': 'SAUDI ARABIA',
    '盐田': 'YANTIAN', '蛇口': 'SHEKOU', '南沙': 'NANSHA', '黄埔': 'HUANGPU',
    '赤湾': 'CHIWAN', '上海': 'SHANGHAI', '宁波': 'NINGBO', '青岛': 'QINGDAO', '厦门': 'XIAMEN',
}



PRODUCT_ENGLISH = {
    'Buzzbee 客上车玩具': 'Buzzbee Passenger Car Toys',
    'Buzzbee 拼装积木': 'Buzzbee Building Blocks',
    '客上车玩具': 'Passenger Car Toys',
    '拼装积木': 'Building Blocks',
    '遥控车': 'RC Car',
    '玩具枪': 'Toy Gun',
    '积木': 'Building Blocks',
    '玩具': 'Toys',
    '塑胶': 'Plastic',
    '毛绒': 'Plush',
    '电子': 'Electronic',
}

PRODUCT_PHRASES = (
    ('客上车玩具', 'Passenger Car Toys'), ('拼装积木', 'Building Blocks'),
    ('遥控车', 'RC Car'), ('玩具枪', 'Toy Gun'), ('积木', 'Building Blocks'),
    ('玩具', 'Toys'), ('塑胶', 'Plastic'), ('毛绒', 'Plush'),
)


def _english_description(value, fallback='') -> str:
    text = str(value or '').strip()
    if not text:
        return str(fallback or '')
    if text in PRODUCT_ENGLISH:
        return PRODUCT_ENGLISH[text]
    result = text
    for chinese, english in PRODUCT_PHRASES:
        result = result.replace(chinese, english)
    if any('\u4e00' <= char <= '\u9fff' for char in result):
        return str(fallback or result)
    return result


def _english(value) -> str:
    text = str(value or '').strip()
    return ENGLISH_VALUES.get(text, text)


def _name_part(value) -> str:
    text = ' '.join(str(value or '').split()).strip(' .')
    return '' if text.upper() in ('-', '—', '/', 'N/A', '待定', '未填写') else text


def _market(value) -> str:
    text = _english(_name_part(value)).upper()
    if text.replace('.', '') in ('US', 'USA', 'UNITED STATES', 'UNITED STATES OF AMERICA'):
        return 'USA'
    return text


def _customer(value, port: str) -> str:
    text = _name_part(value)
    # Customer / Market may already contain the destination, e.g. PLAYMATES-USA.
    if '-' in text or '/' in text:
        parts = re.split(r'\s*[-/]\s*', text)
        if _market(parts[-1]) in (port, *ENGLISH_VALUES.values()):
            text = '-'.join(parts[:-1]).strip()
    if not text or _market(text) in (port, *ENGLISH_VALUES.values()):
        return ''
    if re.fullmatch(
        r'(?:彩星(?:玩具(?:有限公司)?)?|CAIXING|PLAYMATES?(?:\s+TOYS(?:\s+LIMITED)?)?)'
        r'(?:\s*[(（](?:彩星(?:玩具)?|PLAYMATES?)[)）])?', text, re.I,
    ):
        return 'PLAYMATES'
    return text


def advice_filename(header: dict, lines: list, *, source_customer: str = '') -> str:
    """Only use a complete customer, discharge destination and booking. 'To' defaults to PLAYMATE on every template."""
    port = _market(header.get('portOfDischarge') or header.get('destinationCountry') or header.get('country'))
    if not port:
        return ''
    customer = next((name for value in (
        header.get('customerMarket'), header.get('customer'), header.get('brandName'),
        header.get('brandNote'), header.get('brand'), source_customer,
    ) if (name := _customer(value, port))), '')
    if not customer:
        return ''
    # The source S/O stays on the sheet and in the shipment register. Only map an
    # unchanged source number for naming, preserving edits and other bookings.
    explicit = _name_part(header.get('bookingNo'))
    source_so = _name_part(header.get('sourceSoNo')).casefold()
    bookings = {}
    for line in lines:
        if isinstance(line, dict) and (number := _name_part(line.get('booking'))):
            if explicit and number.casefold() == source_so:
                number = explicit
            bookings.setdefault(number.casefold(), number)
    booking = '_'.join(bookings.values()) or explicit or _name_part(header.get('soNo'))
    if not booking:
        return ''
    stem = automatic_supplement_name(f'{customer}-{port}-{booking}')
    try:
        return normalize_filename_stem(stem) + '.xlsx'
    except HTTPException:
        # A long multi-booking list must not hide the document or break the history page.
        return ''


def _header_value(header: dict, key: str):
    value = header.get(key) or ''
    if key == 'receipt' and header.get('receiptManual'):
        return str(value)
    if key in ('customerMarket', 'portOfLoading', 'portOfDischarge', 'origin', 'receipt'):
        return _english(value)
    return value


def _num(value) -> float | None:
    try:
        return float(value) if value not in (None, '') else None
    except (TypeError, ValueError):
        return None


def _round(value: float | None) -> float | None:
    return round(value, 3) if value is not None else None


def _kg(value: float | Decimal) -> float:
    precise = Decimal(str(value)).quantize(Decimal('0.000000001'), rounding=ROUND_HALF_UP)
    return float(precise.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def _line(item: dict, fields: dict, task: ShippingTask) -> dict:
    ctns = _num(item.get('cartons'))
    qty = _num(item.get('quantity'))
    cbm_per = item.get('cbm') / ctns if item.get('cbm') and ctns else None
    gross = shipping_number(item.get('gross_weight'))
    gw_per = gross / ctns if gross is not None and ctns else None
    return {
        'id': uuid4().hex, 'mixNo': '',
        'containerNo': str(fields.get('container_no') or ''),
        'sealNo': str(fields.get('seal_no') or ''),
        'size': (task.container_type or fields.get('container_type') or '').replace('1*', ''),
        'itemNo': str(item.get('product_code') or ''), 'description': str(item.get('product_name') or ''),
        'salesConf': str(fields.get('contract_no') or item.get('contract_no') or ''), 'po': str(item.get('customer_po') or ''),
        'ctns': _round(ctns), 'pallet': '', 'qty': _round(qty),
        'booking': task.so_number or '',
        'deliveryDate': task.planned_ship_date or '',
        'cbmPerCarton': _round(cbm_per), 'cbm': _round(ctns * cbm_per) if ctns and cbm_per else None,
        'gwPerCarton': _round(gw_per), 'gw': _round(gross),
        'pack': _round(qty / ctns) if qty and ctns else '', 'tare': None, 'vgm': None,
    }


def _container_key(line: dict) -> str:
    return ''.join(str(line.get('containerNo') or '').upper().split())


def _weight_groups(lines: list[dict], header: dict) -> list[dict]:
    keys = [_container_key(line) for line in lines]
    named = set(keys) - {''}
    default = next(iter(named)) if len(named) == 1 else ''
    groups = {}
    for index, key in enumerate(keys):
        groups.setdefault(key or default, []).append(index)
    saved = header.get('containerTares')
    if not isinstance(saved, dict):
        saved = {}
    result = []
    for key, indices in groups.items():
        assignable = bool(key) or not named
        if key in saved:
            tare = shipping_number(saved[key])
        else:
            legacy = {shipping_number(lines[index].get('tare')) for index in indices}
            provided = {value for value in legacy if value is not None and value > 0}
            tare = next(iter(provided)) if len(provided) == 1 else None
        tare = tare if assignable and tare is not None and tare > 0 else None
        gross = [shipping_number(lines[index].get('gw')) for index in indices]
        vgm = (_kg(Decimal(str(tare)) + sum(Decimal(str(value)) for value in gross))
               if tare is not None and all(value is not None and value >= 0 for value in gross) else None)
        result.append({'indices': indices, 'tare': tare, 'vgm': vgm, 'assignable': assignable})
    return result


def compute_totals(lines: list[dict], header: dict | None = None) -> dict:
    def total(key: str) -> float:
        return round(sum(_num(line.get(key)) or 0 for line in lines), 3)
    totals = {key: total(key) for key in ('ctns', 'pallet', 'qty', 'cbm', 'gw')}
    groups = _weight_groups(lines, header or {})
    for key in ('tare', 'vgm'):
        totals[key] = _kg(sum(group[key] for group in groups)) if groups and all(group[key] is not None for group in groups) else None
    return totals


def _item_summary(lines):
    summary = {}
    for line in lines:
        key = (line.get('itemNo') or '', line.get('salesConf') or '')
        entry = summary.setdefault(key, {'pcs': 0, 'ctns': 0})
        entry['pcs'] += _num(line.get('qty')) or 0
        entry['ctns'] += _num(line.get('ctns')) or 0
    return summary


def draft_supplement(db, user: AuthContext, factory_id: str, task_id: str) -> dict:
    authorize(user, factory_id, 'read')
    task = db.scalar(select(ShippingTask).where(ShippingTask.id == task_id, ShippingTask.factory_id == factory_id))
    if task is None:
        raise HTTPException(404, '船务排期不存在')
    fields = task_fields(db, task)
    task = draft_task(db, task, fields)

    items = json.loads(task.items_json or '[]')
    lines = [_line(item, fields, task) for item in items]
    if not lines:
        lines = [{
            'id': uuid4().hex, 'mixNo': '', 'containerNo': '', 'sealNo': '', 'size': (task.container_type or '').replace('1*', ''),
            'itemNo': '', 'description': '', 'salesConf': '', 'po': '', 'ctns': None, 'pallet': '',
            'qty': None, 'booking': task.so_number or '', 'deliveryDate': task.planned_ship_date or '',
            'cbmPerCarton': None, 'cbm': None, 'gwPerCarton': None, 'gw': None, 'pack': '',
            'tare': None, 'vgm': None,
        }]
    header = {
        'to': 'PLAYMATE', 'from': 'ROYAL REGENT', 'subject': 'SHIPMENT ADVICE', 'ref': '',
        'date': date.today().isoformat(), 'customerMarket': str(task.customer or fields.get('customer') or ''),
        'vessel': ' '.join(part for part in (str(fields.get('vessel_name') or ''), str(fields.get('voyage_no') or '')) if part),
        'portOfLoading': str(fields.get('from_port') or task.port or ''),
        'portOfDischarge': str(task.destination_country or fields.get('destination_country') or ''),
        'etd': task.planned_ship_date or '',
        'invoice': '', 'origin': 'CHINA', 'receipt': '',
    }
    if booking := _name_part(fields.get('booking_no')):
        header.update(bookingNo=booking, sourceSoNo=task.so_number or '')
    brands = {name for item in items if (name := _name_part(item.get('brand')))}
    brand = fields.get('brand') or fields.get('brand_name') or (next(iter(brands)) if len(brands) == 1 else '')
    if brand:
        header['brandName'] = brand
    apply_draft(db, task, fields, header, lines)
    return {'taskId': task.id, 'header': header, 'lines': lines, 'totals': compute_totals(lines)}


def _as_date(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return value or ''


def _write_purchase_order(cell, value):
    if value is not None:
        cell.value = str(value)
        cell.data_type = 's'


def _format_detail_fields(sheet, slots, header_row, first_row, columns):
    edge = Side(style='thin', color='FFD0FAE5')  # Shipping UI's emerald-100 in sRGB.
    border = Border(left=edge, right=edge, top=edge, bottom=edge)

    def style_cell(cell):
        cell.fill = PatternFill()
        cell.border = border
        alignment = copy(cell.alignment)
        alignment.horizontal = 'center'
        alignment.vertical = 'center'
        cell.alignment = alignment
        font = copy(cell.font)
        font.color = 'FF000000'
        cell.font = font

    keys = [_container_key(slot[1]) if slot is not None else None for slot in slots]
    multiple_containers = len({key for key in keys if key}) > 1
    for field, column in columns.items():
        style_cell(sheet[f'{column}{header_row}'])
        signatures = []
        for index, (key, slot) in enumerate(zip(keys, slots)):
            if slot is not None:
                style_cell(sheet[f'{column}{first_row + index}'])
            if slot is None or (not key and multiple_containers):
                signatures.append((index, None))
                continue
            value = slot[1].get(field)
            signatures.append((key, key if field == 'containerNo' else str(value if value is not None else '').strip()))

        for _, chunk in groupby(enumerate(signatures, first_row), key=lambda entry: entry[1]):
            rows = [row for row, _ in chunk]
            if len(rows) > 1:
                sheet.merge_cells(f'{column}{rows[0]}:{column}{rows[-1]}')


def _write_container_weights(sheet, lines, header, first_row, total_row, gross_col, tare_col, vgm_col):
    rows = [row for row, slot in enumerate(detail_slots(lines), first_row) if slot is not None]
    groups = _weight_groups(lines, header)
    results = {}
    fmt = '#,##0.00'
    green = PatternFill('solid', fgColor='FF92D050')
    centered = Alignment(horizontal='center', vertical='center', wrap_text=True)
    helper_col = get_column_letter(max(sheet.max_column, sheet[f'{vgm_col}{first_row}'].column) + 1)
    for group in groups:
        group_rows = [rows[index] for index in group['indices']]
        first = group_rows[0]
        runs = [[row for _, row in chunk]
                for _, chunk in groupby(enumerate(group_rows), key=lambda entry: entry[1] - entry[0])]
        for run in runs:
            for column in (tare_col, vgm_col):
                for row in run:
                    cell = sheet[f'{column}{row}']
                    cell.border = _GRID_BORDER
                    if column == tare_col and run[0] == first and group['assignable']:
                        cell.fill = green
                if len(run) > 1:
                    sheet.merge_cells(f'{column}{run[0]}:{column}{run[-1]}')
                anchor = sheet[f'{column}{run[0]}']
                anchor.alignment = centered
                anchor.number_format = fmt
        if not group['assignable']:
            continue
        tare_cell = f'{tare_col}{first}'
        vgm_cell = f'{vgm_col}{first}'
        sheet[tare_cell] = group['tare']
        tare_font = copy(sheet[tare_cell].font)
        tare_font.color = 'FFFF0000'
        sheet[tare_cell].font = tare_font
        gross_ranges = []
        for _, chunk in groupby(enumerate(group['indices']), key=lambda entry: entry[1] - entry[0]):
            indices = [index for _, index in chunk]
            gross_ranges.append(f'{gross_col}{rows[indices[0]]}:{gross_col}{rows[indices[-1]]}')
        if len(gross_ranges) <= 128:
            gross = ','.join(gross_ranges)
            invalid = f'COUNT({gross})<{len(group_rows)},MIN({gross})<0'
            cargo_total = f'SUM({gross})'
        else:
            # A long interleaved shipment may exceed Excel's formula argument and length limits.
            sheet.column_dimensions[helper_col].hidden = True
            for row in group_rows:
                sheet[f'{helper_col}{row}'] = first
            tags = f'${helper_col}${first_row}:${helper_col}${total_row - 1}'
            gross = f'{gross_col}{first_row}:{gross_col}{total_row - 1}'
            invalid = (f'SUMPRODUCT(--({tags}={first}),--ISNUMBER({gross}))<{len(group_rows)},'
                       f'COUNTIFS({tags},{first},{gross},"<0")>0')
            cargo_total = f'SUMIF({tags},{first},{gross})'
        sheet[vgm_cell] = f'=IF(OR(COUNT({tare_cell})=0,{tare_cell}<=0,{invalid}),"",ROUND(ROUND({tare_cell}+{cargo_total},9),2))'
        if group['vgm'] is not None:
            results[vgm_cell] = group['vgm']

    if groups:
        tare_range = f'{tare_col}{first_row}:{tare_col}{total_row - 1}'
        address = f'{tare_col}{total_row}'
        sheet[address] = f'=IF(COUNT({tare_range})<{len(groups)},"",ROUND(ROUND(SUM({tare_range}),9),2))'
        sheet[address].number_format = fmt
        if all(group['tare'] is not None for group in groups):
            results[address] = _kg(sum(group['tare'] for group in groups))
    sheet[f'{vgm_col}{total_row}'] = None
    return results


def _render_template(payload: dict) -> bytes:
    template = Path(__file__).resolve().parent.parent / 'templates' / 'playmates_supplement.xlsx'
    header = payload.get('header') or {}
    lines = payload.get('lines') or []
    totals = compute_totals(lines, header)
    book = load_workbook(template)
    sheet = book.worksheets[0]

    sheet['C3'] = header.get('to') or 'PLAYMATE'
    sheet['C4'] = header.get('from') or 'ROYAL REGENT'
    sheet['C5'] = header.get('subject') or 'SHIPMENT ADVICE'
    sheet['C6'] = header.get('ref') or ''
    sheet['C7'] = _as_date(header.get('date'))
    for cell, key in (('E12', 'customerMarket'), ('E13', 'vessel'), ('E14', 'portOfLoading'),
                      ('E15', 'portOfDischarge'), ('E16', 'etd'), ('E17', 'invoice'),
                      ('E19', 'origin'), ('E20', 'receipt')):
        value = _header_value(header, key)
        sheet[cell] = _as_date(value) if key in ('etd',) else value
        if key == 'receipt':
            sheet[cell].data_type = 's'
    sheet['E18'] = totals['ctns']

    for merged in list(sheet.merged_cells.ranges):
        if 24 <= merged.min_row and merged.max_row <= 29:
            sheet.unmerge_cells(str(merged))
    slots = detail_slots(lines)
    extra = max(0, len(slots) - 6)
    total_row = 30 + extra
    if extra:
        insert_rows(book, sheet, 30, extra)
        for row in range(30, total_row):
            for col in range(1, 21):
                sheet.cell(row, col)._style = copy(sheet.cell(29, col)._style)
    for row in range(24, total_row):
        for column in range(1, 21):
            sheet.cell(row=row, column=column).value = None

    numeric_columns = ('K', 'L', 'M', 'P', 'Q', 'S', 'T')
    number_formats = {col: sheet[f'{col}24'].number_format for col in numeric_columns}

    for index, slot in enumerate(slots):
        if slot is None:
            continue
        _, line = slot
        row = 24 + index
        for column, fmt in number_formats.items():
            sheet[f'{column}{row}'].number_format = fmt
        values = {
            'B': line.get('mixNo'), 'C': line.get('containerNo'), 'E': line.get('sealNo'),
            'F': line.get('size'), 'G': line.get('itemNo'), 'H': _english_description(line.get('description'), line.get('itemNo')),
            'I': line.get('salesConf'), 'K': line.get('ctns'),
            'L': line.get('pallet'), 'M': line.get('qty'), 'N': line.get('booking'),
            'O': _as_date(line.get('deliveryDate')), 'P': line.get('cbm'), 'Q': shipping_number(line.get('gw')),
            'R': line.get('pack'),
        }
        for column, value in values.items():
            if value is not None:
                sheet[f'{column}{row}'] = value
        _write_purchase_order(sheet[f'J{row}'], line.get('po'))
    _format_detail_fields(sheet, slots, 22, 24, {'containerNo': 'C', 'sealNo': 'E', 'size': 'F', 'booking': 'N'})

    results = _write_container_weights(sheet, lines, header, 24, total_row, 'Q', 'S', 'T')
    for column, value in (('K', totals['ctns']), ('L', totals['pallet']), ('M', totals['qty']),
                          ('P', totals['cbm']), ('Q', totals['gw'])):
        if total_row > 24:
            sheet[f'{column}{total_row}'] = f'=SUM({column}24:{column}{total_row - 1})'
            results[f'{column}{total_row}'] = value
        else:
            sheet[f'{column}{total_row}'] = value
        sheet[f'{column}{total_row}'].number_format = number_formats[column]

    summary_start = 36 + extra
    for row in range(summary_start, summary_start + 4):
        for column in range(1, 7):
            sheet.cell(row=row, column=column).value = None
    summary = _item_summary(lines)
    summary_extra = max(0, len(summary) - 4)
    summary_total = 40 + extra + summary_extra
    if summary_extra:
        insert_rows(book, sheet, 40 + extra, summary_extra)
    row = summary_start
    for (item_no, contract), entry in summary.items():
        sheet[f'A{row}'] = item_no
        sheet[f'C{row}'] = entry['pcs']
        sheet[f'E{row}'] = round(entry['ctns'], 3)
        sheet[f'F{row}'] = contract
        row += 1
    sheet[f'C{summary_total}'] = round(sum(entry['pcs'] for entry in summary.values()), 3)
    sheet[f'E{summary_total}'] = round(sum(entry['ctns'] for entry in summary.values()), 3)
    if extra or summary_extra or len(slots) != len(lines):
        sheet.print_area = f'A3:T{summary_total}'

    return save_with_formula_results(book, sheet, results)


def render_supplement_xlsx(payload: dict) -> bytes:
    template = Path(__file__).resolve().parent.parent / 'templates' / 'playmates_supplement.xlsx'
    if template.is_file():
        return _render_template(payload)
    return _render_generated(payload)


def _render_generated(payload: dict) -> bytes:
    header = payload.get('header') or {}
    lines = payload.get('lines') or []
    totals = compute_totals(lines, header)
    book = Workbook()
    sheet = book.active
    sheet.title = '补料单'
    widths = [5, 7, 14, 14, 7, 10, 42, 14, 12, 8, 7, 9, 15, 11, 7, 10, 7, 12, 10]
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    thin = Side(style='thin', color='999999')
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    def put(cell, value, bold=False, bordered=False):
        target = sheet[cell]
        target.value = value
        target.font = Font(bold=bold)
        if bordered:
            target.border = border
        target.alignment = Alignment(vertical='center', wrap_text=True)

    put('C2', '更正补料', bold=True)
    put('A3', 'To', bold=True)
    put('C3', header.get('to') or 'PLAYMATE')
    put('A4', 'From', bold=True)
    put('C4', header.get('from') or 'ROYAL REGENT')
    put('A5', 'Subject', bold=True)
    put('C5', header.get('subject') or 'SHIPMENT ADVICE')
    put('A6', 'REF#', bold=True)
    put('C6', header.get('ref') or '')
    put('A7', 'Date', bold=True)
    put('C7', header.get('date') or '')
    put('A10', 'Please be advised of following shipment details :')

    rows = [
        ('Customer/ Market', 'customerMarket'), ('Name of Vessel', 'vessel'),
        ('Port of Loading', 'portOfLoading'), ('Port of Discharge', 'portOfDischarge'),
        ('E.T.D.', 'etd'), ('Invoice Number/Date', 'invoice'),
        ('Country of Origin', 'origin'), ('Place of receipt', 'receipt'),
    ]
    row = 12
    for label, key in rows:
        put(f'A{row}', label, bold=True)
        put(f'D{row}', ':')
        put(f'E{row}', _header_value(header, key))
        if key == 'receipt':
            sheet[f'E{row}'].data_type = 's'
        row += 1

    header_row = 21
    for index, text in enumerate(HEADERS, start=1):
        put(f'{get_column_letter(index)}{header_row}', text, bold=True, bordered=True)
    for column in ('R', 'S'):
        sheet[f'{column}{header_row}'].fill = PatternFill('solid', fgColor='FFFFFF00')

    start = header_row + 1
    slots = detail_slots(lines)
    for row, slot in enumerate(slots, start):
        if slot is None:
            continue
        seq, line = slot
        values = [seq, line.get('mixNo'), line.get('containerNo'), line.get('sealNo'), line.get('size'),
                  line.get('itemNo'), _english_description(line.get('description'), line.get('itemNo')), line.get('salesConf'), None,
                  line.get('ctns'), line.get('pallet'), line.get('qty'), line.get('booking'),
                  line.get('deliveryDate'), line.get('cbm'), shipping_number(line.get('gw')), line.get('pack')]
        for index, value in enumerate(values, start=1):
            put(f'{get_column_letter(index)}{row}', value if value is not None else '', bordered=True)
        _write_purchase_order(sheet[f'I{row}'], line.get('po'))
    row = start + len(slots)
    _format_detail_fields(sheet, slots, header_row, start, {'containerNo': 'C', 'sealNo': 'D', 'size': 'E', 'booking': 'M'})
    results = _write_container_weights(sheet, lines, header, start, row, 'P', 'R', 'S')
    for column, key in (('J', 'ctns'), ('K', 'pallet'), ('L', 'qty'), ('O', 'cbm'), ('P', 'gw')):
        put(f'{column}{row}', totals[key], bold=True, bordered=True)

    summary_row = row + 4
    for index, text in enumerate(['Item#', 'Mix NO', 'Pcs', 'Ctns', 'Sales Conf#'], start=1):
        put(f'{get_column_letter(index)}{summary_row}', text, bold=True, bordered=True)
    summary = _item_summary(lines)
    summary_row += 1
    for (item_no, contract), entry in summary.items():
        put(f'A{summary_row}', item_no, bordered=True)
        put(f'C{summary_row}', entry['pcs'], bordered=True)
        put(f'D{summary_row}', round(entry['ctns'], 3), bordered=True)
        put(f'E{summary_row}', contract, bordered=True)
        summary_row += 1

    return save_with_formula_results(book, sheet, results)
