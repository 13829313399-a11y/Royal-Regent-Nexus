"""Read the shipment workbooks emitted by the cabinet and bulk truck renderers."""
from datetime import date, datetime
from io import BytesIO
import re
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
import xlrd

from app.services.shipping_bulk_truck import HEADERS as TRUCK_XLSX_HEADERS
from app.services.shipping_sheet_numbers import (
    CUBIC_FEET_PER_CBM, MANUAL_CBM_COLUMN, MANUAL_CBM_HEADER, normalize_shipment_line, shipping_number,
)


DK_TEMPLATE = ('序号', '洋行', '合同', '备案货号', '走货申报货号', '数量', '件数', '毛重', '净重', '体积CBM')
TRUCK_TEMPLATE = ('序号', '洋行', '合同', '备案货号', '走货申报货号', '货名', '玩具类别', '数量', '件数', '毛重', '净重')
MAX_WORKBOOK_ROWS = 65_536  # These two layouts also use the XLS format.


def _xls_value(cell, datemode):
    if cell.ctype == xlrd.XL_CELL_DATE:
        return xlrd.xldate_as_datetime(cell.value, datemode)
    return None if cell.ctype == xlrd.XL_CELL_ERROR else cell.value


def _read_rows(raw: bytes) -> list[list]:
    try:
        if raw.startswith(b'PK'):
            with ZipFile(BytesIO(raw)) as archive:
                if sum(file.file_size for file in archive.infolist()) > 100 * 1024 * 1024:
                    raise HTTPException(413, '工作簿内容过大')
            workbook = load_workbook(BytesIO(raw), read_only=True, data_only=True, keep_links=False)
            try:
                sheet = workbook.worksheets[0]
                if sheet.max_row and sheet.max_row > MAX_WORKBOOK_ROWS:
                    raise HTTPException(413, '工作簿行数超过上限')
                rows = []
                for row in sheet.iter_rows(max_col=MANUAL_CBM_COLUMN + 1, values_only=True):
                    if len(rows) == MAX_WORKBOOK_ROWS:
                        raise HTTPException(413, '工作簿行数超过上限')
                    rows.append(list(row))
                return rows
            finally:
                workbook.close()
        with xlrd.open_workbook(file_contents=raw, on_demand=True) as workbook:
            sheet = workbook.sheet_by_index(0)
            return [[
                _xls_value(cell, workbook.datemode)
                for cell in sheet.row(row)[:MANUAL_CBM_COLUMN + 1]
            ] for row in range(sheet.nrows)]
    except (BadZipFile, InvalidFileException, xlrd.XLRDError, IndexError, KeyError, ValueError, OSError, SyntaxError) as error:
        raise HTTPException(422, '无法读取此 Excel 工作簿') from error


def _cell(row: list, index: int):
    return row[index] if 0 <= index < len(row) else None


def _text(value) -> str:
    if value is None:
        return ''
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value).strip()


def _compact(value) -> str:
    return ''.join(_text(value).split())


def _matches(rows: list[list], row: int, expected) -> bool:
    return len(rows) > row and tuple(map(_compact, rows[row][:len(expected)])) == tuple(map(_compact, expected))


def _label(rows: list[list], name: str, *, colon: str = '[:：]') -> str:
    pattern = re.compile(rf'^\s*{re.escape(name)}\s*{colon}\s*(.*?)\s*$', re.S)
    for row in rows:
        for value in row:
            if isinstance(value, str) and (match := pattern.match(value)):
                return match[1]
    return ''


def _day(value) -> str:
    if isinstance(value, (datetime, date)):
        return _text(value)[:10]
    if match := re.search(r'(\d{4})\D(\d{1,2})\D(\d{1,2})', _text(value)):
        try:
            return date(*map(int, match.groups())).isoformat()
        except ValueError:
            return ''
    return ''


def _cutoff(info: list[list]) -> str:
    text = _label(info, '截数期', colon='[:：]?')
    day = _day(text)
    clock = re.search(r'\b(\d{1,2}):(\d{2})\b', text)
    if day and clock:
        return f'{day}T{int(clock[1]):02d}:{clock[2]}'
    return day or text


def _detail_rows(rows: list[list], heading: int, total_col: int, *, numbered: bool, footer_size: int = 0,
                 trailing_gap: bool = False):
    total_row = next((index for index in range(heading + 1, len(rows))
                      if _compact(_cell(rows[index], total_col)) == '合计'
                      and (not numbered or shipping_number(_cell(rows[index], 0)) is None)), None)
    if total_row is None:
        raise HTTPException(422, '工作簿缺少出货单合计行')
    end = total_row - footer_size
    result = []
    gap = False
    for row in rows[heading + 1:end]:
        sequence = shipping_number(_cell(row, 0))
        has_detail = sequence is not None and sequence > 0 if numbered else any(_text(value) for value in row)
        if has_detail:
            if gap and result:
                result[-1] = (result[-1][0], True)
            result.append((row, False))
            gap = False
        elif result and not any(_text(value) for value in row):
            gap = True
    if not result:
        raise HTTPException(422, '工作簿里没有可导入的出货明细')
    if trailing_gap and gap:
        result[-1] = (result[-1][0], True)
    return result, rows[:heading] + rows[end:], total_row


def _measurements(row: list, cartons: int, gross: int, net: int, cbm: int, gross_rate: int, net_rate: int,
                  volume: int, *, has_override_column: bool) -> dict:
    def number(index: int):
        return shipping_number(_cell(row, index))

    line = normalize_shipment_line({
        'cartons': number(cartons), 'grossWeight': number(gross), 'netWeight': number(net),
        'grossPerCarton': number(gross_rate), 'netPerCarton': number(net_rate),
    })
    line.update(cbm=number(cbm), cartonVolume=number(volume))
    if has_override_column and _cell(row, MANUAL_CBM_COLUMN) == 1 and line['cbm'] is not None and line['cbm'] >= 0:
        line['cbmOverride'] = line['cbm']
    if line['cbm'] is None and line['cartons'] is not None and line['cartonVolume'] is not None:
        line['cbm'] = line['cartons'] * (line['cartonVolume'] / CUBIC_FEET_PER_CBM)
    return line


def _transport(title: str) -> tuple[str, str]:
    if match := re.search(r'^(.*?)运输\s*[，,]\s*出([^\s，,]+)', title):
        return match[1].strip(), match[2]
    return '', title[1:].strip() if title.startswith('出') else ''


def _cabinet(rows: list[list]) -> dict:
    template = _matches(rows, 6, DK_TEMPLATE)
    if not template and not _matches(rows, 6, DK_TEMPLATE[1:]):
        raise HTTPException(422, '所选文件不是本模块导出的 DK 柜货单')
    offset = 1 if template else 0
    details, info, total = _detail_rows(rows, 6, 3 + offset, numbered=template, footer_size=7 if template else 8)
    has_brand = _compact(_cell(rows[6], 16 if template else 14)) == '品牌'
    has_override_column = _cell(rows[6], MANUAL_CBM_COLUMN) == MANUAL_CBM_HEADER
    lines = []
    for row, blank_after in details:
        values = [_text(_cell(row, i + offset)) for i in range(14)]
        measured = _measurements(row, 5 + offset, 6 + offset, 7 + offset, 8 + offset, 10 + offset, 11 + offset, 19,
                                 has_override_column=has_override_column)
        quantity = shipping_number(_cell(row, 4 + offset))
        lines.append({
            'id': f'row-{len(lines) + 1}', 'blankAfter': blank_after, 'tradingCompany': values[0],
            'contract': values[1], 'filingCode': values[2], 'declareCode': values[3],
            'quantity': quantity, 'coefficient': None,
            **measured, 'category': values[9], 'description': values[12],
            'cartonMark': _text(_cell(row, 14)) if template else '', 'department': _text(_cell(row, 15 if template else 13)),
            'brand': _text(_cell(row, 16 if template else 14)) if has_brand else '',
        })
    number = _text(_cell(rows[4], 11 if template else 10))
    title = _text(_cell(rows[3 if template else 4], 4))
    transport, port = _transport(title)
    header = {
        'shipper': _label(info, '发货商'), 'consignee': _label(info, '收货商'),
        'soNo': _label(info, '柜S/O'), 'vessel': _label(info, '船名'), 'voyage': _label(info, '航次'),
        'blNo': _label(info, '提单号'), 'containerType': _label(info, '柜型'), 'tradeTerm': _label(info, '成交方式'),
        'sheetDate': _day(_cell(rows[4], 1)) or _day(_label(info, '日期')),
        'cutoff': _cutoff(info), 'tableName': title, 'number': number,
        'destinationCountry': _text(_cell(rows[5], 1)), 'tradingCompany': lines[0]['tradingCompany'],
        'contractNo': lines[0]['contract'], 'filingCode': lines[0]['filingCode'],
        'poNo': lines[0]['cartonMark'], 'cartonMark': lines[0]['cartonMark'],
        'plate': _label(info, '车牌'), 'containerNo': _label(info, '柜号'), 'sealNo': _label(info, '封条号'),
        'tareWeight': _label(info, '空柜重量').removesuffix('KGS'),
        'brandNote': _label(info, '品牌') if template else _text(_cell(rows[total - 4], 10)).removeprefix('注:'),
        'department': lines[0]['department'],
        'preparer': _label(info, '制表人') or (_text(_cell(rows[total + 3], 1)) if not template and len(rows) > total + 3 else ''),
        'transportCompany': transport, 'originPort': port, 'bookingDate': '',
        'vehicle': _text(_cell(rows[total - 1], 16)) if template else '',
        'photoNote': _text(_cell(rows[total - (3 if template else 4)], 4 if template else 3)),
    }
    header['shippingClerk'] = header['preparer']
    return {'number': number, 'header': header, 'lines': lines, 'taskId': '', 'totals': {}}


def _truck(rows: list[list]) -> dict:
    template = _matches(rows, 5, TRUCK_TEMPLATE)
    if not template and not _matches(rows, 4, TRUCK_XLSX_HEADERS):
        raise HTTPException(422, '所选文件不是本模块导出的盐田散货车货单')
    details, info, total = _detail_rows(rows, 5 if template else 4, 7 if template else 0, numbered=True, trailing_gap=not template)
    has_brand = not template or _compact(_cell(rows[5], 18)) == '品牌'
    has_override_column = _cell(rows[5 if template else 4], MANUAL_CBM_COLUMN) == MANUAL_CBM_HEADER
    lines = []
    for row, blank_after in details:
        def text(index: int) -> str:
            return _text(_cell(row, index))

        columns = (8, 9, 10, 11, 15, 16, 19) if template else (6, 8, 9, 10, 12, 13, 14)
        measured = _measurements(row, *columns, has_override_column=has_override_column)
        quantity = shipping_number(_cell(row, 7 if template else 5))
        lines.append({
            'id': f'row-{len(lines) + 1}', 'blankAfter': blank_after, 'tradingHouse': text(1), 'contract': text(2),
            'filingCode': text(3), 'declareCode': text(4), 'name': text(5) if template else '',
            'category': text(6) if template else '', 'quantity': quantity,
            'coefficient': None,
            **measured, 'country': _label(info, '国家') if template else text(11), 'boards': '' if template else text(7),
            'brand': text(18 if template else 15) if has_brand else '', 'so': text(12 if template else 16),
            'po': text(13 if template else 17), 'totalCartons': text(14) if template else '',
            'shippingNote': '' if template else text(18), 'remark': text(17 if template else 19), 'manual': True,
        })
    title = _text(_cell(rows[3], 4))
    dispatch = re.search(r'入([盐蛇]?)港(\S+?)号仓\s+([^\s只]+)只([\d.]+)吨车如下[：:]各$', title)
    truck_type = re.search(r'(\d+(?:\.\d+)?[T吨]|客上车|W)车如下[：:]各$', title)
    dispatch_suffix = dispatch or truck_type
    title_prefix = title[:dispatch_suffix.start()] if dispatch_suffix else ''
    table_name = title_prefix.rstrip() if dispatch_suffix and (not title_prefix or title_prefix.endswith('  ')) else title
    transport, port = _transport(table_name)
    vehicle_text = _text(_cell(rows[2], 13 if template else 11))
    vehicle_match = re.fullmatch(r'(?:[盐蛇]客上车|车头注明)\s*(.+?)\s*车', vehicle_text)
    vehicle = (vehicle_match[1] if template else re.sub(r'^W\s+', '', vehicle_match[1])) if vehicle_match else ''
    port_mark = dispatch[1] if dispatch and dispatch[1] else vehicle_text[:1] if template and vehicle_match else ''
    brand = _label(info, '品牌')
    header = {
        'tableName': table_name, 'tableNameEdited': bool(table_name), 'transport': transport,
        'originPort': port or {'盐': '盐田', '蛇': '蛇口'}.get(port_mark, ''),
        'vehicle': vehicle, 'cargoType': '柜货' if '柜货' in title else '散货',
        'warehouseNo': dispatch[2] if dispatch else '', 'truckCount': dispatch[3] if dispatch else '',
        'truckType': f'{dispatch[4]}T' if dispatch else truck_type[1].replace('吨', 'T') if truck_type else '',
        'toNames': ([_text(_cell(rows[2], 1))] if template else [_text(_cell(row, 2)) for row in rows[:2]]),
        'fromName': _label(info, '制表人') if template else _text(_cell(rows[total + 2], 13)) if len(rows) > total + 2 else '',
        'sheetDate': (_day(_label(info, '日期')) if template else _day(_cell(rows[total + 3], 10)) if len(rows) > total + 3 else '')
        or _day(_cell(rows[4], 2) if template else _cell(rows[3], 0)),
        'shipper': _label(info, '发货商'), 'consignee': _label(info, '收货商'), 'tradeTerm': _label(info, '成交方式'),
        'cutoff': _cutoff(info), 'plate': _label(info, '车牌'), 'brandName': brand, 'brandNote': brand,
        'tradingHouse': lines[0]['tradingHouse'], 'contractNo': lines[0]['contract'], 'filingCode': lines[0]['filingCode'],
        'bookingNo': lines[0]['so'], 'poNo': lines[0]['po'], 'country': lines[0]['country'],
        'consolidator': _text(_cell(rows[total - 7], 13)) if template else '',
        'scheduleText': _text(_cell(rows[total - 6], 13)) if template else '',
        'exceptionNote': _text(_cell(rows[total - 4], 13)) if template else '',
        'cc': _text(_cell(rows[3], 1)) if template else '',
    }
    return {'header': header, 'lines': lines, 'taskId': f'workbook-{uuid4().hex}', 'totals': {}}


def read_shipment_workbook(raw: bytes, kind: str) -> dict:
    rows = _read_rows(raw)
    return _cabinet(rows) if kind == 'dk' else _truck(rows)
