"""Read the shipment workbooks emitted by the cabinet and bulk truck renderers."""
from bisect import bisect_left, bisect_right
from datetime import date, datetime, time
from io import BytesIO
import re
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException
from openpyxl import load_workbook
from openpyxl.styles.numbers import is_datetime
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.xml.functions import iterparse
import xlrd

from app.services import shipping_casdon, shipping_goliath
from app.services.shipping_schedule import inner_pack
from app.services.shipping_sheet_layout import (
    ADDRESS_MARKER, SO_LIST_MARKER, SO_REFERENCE, is_simba, printed_remark, vessel_voyage,
)
from app.services.shipping_bulk_truck import HEADERS as TRUCK_XLSX_HEADERS
from app.services.shipping_sheet_numbers import (
    CUBIC_FEET_PER_CBM, MANUAL_CBM_COLUMN, MANUAL_CBM_HEADER, normalize_shipment_line, shipping_number,
    carton_cbm_from_dimensions, normalize_shipment_volume, shipment_line_cbm,
)


DK_TEMPLATE = ('序号', '洋行', '合同', '备案货号', '走货申报货号', '数量', '件数', '毛重', '净重', '体积CBM')
TRUCK_TEMPLATE = ('序号', '洋行', '合同', '备案货号', '走货申报货号', '货名', '玩具类别', '数量', '件数', '毛重', '净重')
MAX_WORKBOOK_ROWS = 65_536  # These two layouts also use the XLS format.


def _xls_value(cell, datemode):
    if cell.ctype == xlrd.XL_CELL_DATE:
        return xlrd.xldate_as_datetime(cell.value, datemode)
    return None if cell.ctype == xlrd.XL_CELL_ERROR else cell.value


def _casdon_columns(rows: list[list], has_inner: bool) -> tuple[bool, bool, bool]:
    """Resolve notes and SO once for both the merge reader and the detail reader."""
    first = len(shipping_casdon.HEADINGS) + int(has_inner)
    marker = _cell(rows[0], first)
    heading = _compact(_cell(rows[4], first)) == '备注'
    if marker == shipping_casdon.LAYOUT or (marker in shipping_casdon.LAYOUTS and heading):
        raise HTTPException(422, '柜货单版本与备注列位置不符，请核对表头')
    hidden = next((i for i in range(first + 1, first + 4) if _cell(rows[0], i) == shipping_casdon.LAYOUT), None)
    detail_remarks = hidden is not None or heading
    # Two printed notes can occupy the same width as one note plus SO. Check the saved
    # layout before accepting edited headings or a workbook with a deleted column.
    layout = _cell(rows[5], hidden) if hidden is not None and len(rows) > 5 else None
    extra_remark = layout in shipping_casdon.EXTRA_REMARK_MARKERS
    after_notes = first + 1 + int(extra_remark)
    side_so = detail_remarks and _text(_cell(rows[4], after_notes)).upper() == 'SO'
    if hidden is not None and (hidden != after_notes + int(side_so)
                               or (extra_remark and layout != shipping_casdon.EXTRA_REMARK_MARKERS[int(side_so)])):
        raise HTTPException(422, '柜货单备注或 SO 列位置不符，请核对表头')
    return detail_remarks, extra_remark, side_so


def _goliath_has_inner(rows):
    return (_matches(rows, 4, shipping_goliath.INNER_HEADINGS)
            or _matches(rows, 4, shipping_goliath.PICKUP_INNER_HEADINGS))


def _is_goliath(rows):
    return (_matches(rows, 4, shipping_goliath.HEADINGS)
            or _matches(rows, 4, shipping_goliath.LEGACY_HEADINGS) or _goliath_has_inner(rows))


def _goliath_columns(rows, has_inner) -> tuple[bool, bool]:
    """Both current variants put SO outside the printed remarks. Older sheets can be reversed."""
    shift = int(has_inner)
    markers = (shipping_goliath.PICKUP_DETAIL_MARKER, shipping_goliath.TRUCK_DETAIL_MARKER)
    if _cell(rows[0], 25 + shift) == shipping_goliath.LAYOUT and _cell(rows[0], 30 + shift) in markers:
        return True, True
    if _cell(rows[0], 29 + shift) in markers:
        return True, False
    remark_first = (_cell(rows[0], 24 + shift) not in shipping_goliath.LAYOUTS
                    and _text(_cell(rows[4], 22 + shift)) == '备注'
                    and _text(_cell(rows[4], 23 + shift)).upper() == 'SO')
    return remark_first, False


def _detail_merges(sheet, rows: list[list], kind: str) -> list[tuple[str, int, int]]:
    """Read actual vertical merges without loading the entire workbook in editable mode."""
    if kind == 'truck':
        if not _is_goliath(rows):
            return []
        has_inner = _goliath_has_inner(rows)
        remark_first, extra_remark = _goliath_columns(rows, has_inner)
        columns = shipping_goliath.shared_columns(has_inner, remark_first=remark_first, extra_remark=extra_remark)
    else:
        has_inner = _matches(rows, 4, shipping_casdon.INNER_HEADINGS)
        if not has_inner and not _matches(rows, 4, shipping_casdon.HEADINGS):
            return []
        detail_remarks, extra_remark, side_so = _casdon_columns(rows, has_inner)
        if not detail_remarks:
            return []
        columns = shipping_casdon.shared_columns(has_inner, side_so=side_so, extra_remark=extra_remark)
    fields = {column: field for field, column in columns.items()}
    ranges = []
    # ReadOnlyWorksheet omits merge information from iter_rows().
    with sheet._get_source() as source:
        for _, node in iterparse(source):
            if node.tag.endswith('}mergeCell'):
                match = re.fullmatch(r'([A-Z])([1-9]\d{0,4}):\1([1-9]\d{0,4})', node.get('ref', ''))
                if match and match[1] in fields:
                    start, end = int(match[2]), int(match[3])
                    if 7 <= start < end:
                        ranges.append((fields[match[1]], start, end))
                        if len(ranges) > len(rows) * len(fields):
                            raise HTTPException(422, '出货单合并区域过多')
            node.clear()
    return ranges


def _read_rows(raw: bytes, kind: str) -> tuple[list[list], list[tuple[str, int, int]]]:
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
                # Two printable notes and a non-printing SO can precede the hidden fields.
                for cells in sheet.iter_rows(max_col=len(shipping_casdon.INNER_HEADINGS) + 3 + len(shipping_casdon.EXTRA)):
                    if len(rows) == MAX_WORKBOOK_ROWS:
                        raise HTTPException(413, '工作簿行数超过上限')
                    row = [cell.value for cell in cells]
                    # In both Casdon layouts Excel stores a date and explicit midnight identically.
                    for col, label in ((14, 'ETD:'), (15, 'ETD:'), (19, 'ETA:'), (20, 'ETA:')):
                        value = row[col]
                        if row[col-1] == label and isinstance(value, datetime) and value.time() == time.min:
                            if is_datetime(cells[col].number_format.lower()) == 'date':
                                row[col] = value.date()
                    rows.append(row)
                return rows, _detail_merges(sheet, rows, kind)
            finally:
                workbook.close()
        with xlrd.open_workbook(file_contents=raw, on_demand=True) as workbook:
            sheet = workbook.sheet_by_index(0)
            return [[
                _xls_value(cell, workbook.datemode)
                for cell in sheet.row(row)[:MANUAL_CBM_COLUMN + 1]
            ] for row in range(sheet.nrows)], []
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


def _numbered_detail(row: list) -> bool:
    return (shipping_number(_cell(row, 0)) or 0) > 0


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
        has_detail = _numbered_detail(row) if numbered else any(_text(value) for value in row)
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
    if match := re.search(r'^(.*?)运输\s*[，,]\s*出(.+)$', title):
        return match[1].strip(), match[2].strip()
    return '', title[1:].strip() if title.startswith('出') else ''


def _restore_shared_cells(rows, total, lines, merges, *, remark_key='cabinetRemark'):
    # Physical ranges edited in WPS can also include a spacer after the last item.
    numbers = [r for r, row in enumerate(rows[6:total], 7) if _numbered_detail(row)]
    previous_end = {}
    for field, start, end in sorted(merges):
        first, stop = bisect_left(numbers, start), bisect_right(numbers, end)
        if first == stop:
            continue
        if numbers[first] != start or end > total:
            raise HTTPException(422, '出货单合并区域须从明细行开始并在合计行之前结束')
        if start <= previous_end.get(field, 0):
            raise HTTPException(422, '出货单的明细合并区域重叠')
        previous_end[field] = end
        if stop == first + 1:
            continue
        key = remark_key if field == 'remark' else field
        value = lines[first][key]
        group = uuid4().hex
        for line in lines[first:stop]:
            if line[key] and line[key] != value:
                raise HTTPException(422, '出货单合并区域内的明细值不一致')
            line[key] = value
            line.setdefault('sharedCells', {})[field] = group


def _read_sailing(display, original_vessel, original_voyage):
    if display == vessel_voyage(original_vessel, original_voyage):
        return original_vessel, original_voyage
    # Also accept former "SHIP / 001E" and voyage-only "/ 001E" cells.
    if display.startswith('/ '):
        return '', display[2:].strip()
    vessel, sep, voyage = display.rpartition(' / ' if ' / ' in display else '/')
    return (vessel.strip(), voyage.strip()) if sep else (display, '')


def _casdon(rows: list[list], merges, *, has_inner: bool = False) -> dict:
    detail_remarks, extra_remark, side_so = _casdon_columns(rows, has_inner)
    if has_inner:
        # Put the optional I column at the end so every D155 index below stays stable.
        rows = [row[:8] + row[9:] + [_cell(row, 8)] for row in rows]
    details, _, total = _detail_rows(rows, 5, 6, numbered=True)
    if len(rows) < total + 8 or _compact(_cell(rows[total+2], 0)).rstrip('：:') != 'SO号码':
        raise HTTPException(422, 'Casdon 柜货单缺少 SO 或交接资料区')
    extra = len(shipping_casdon.HEADINGS) + int(detail_remarks) + int(extra_remark) + int(side_so)
    layout = _cell(rows[0], extra)
    own = layout in shipping_casdon.LAYOUTS
    original_so = _text(_cell(rows[0], extra+7)) if layout == shipping_casdon.LAYOUT else ''
    unassigned = side_so and _cell(rows[total+1], extra) == SO_LIST_MARKER
    pickup = layout == shipping_casdon.LAYOUT and _cell(rows[0], extra+1) == 1
    lines = []
    for row, gap in details:
        def text(index):
            return _text(_cell(row, index))

        def number(index):
            return shipping_number(_cell(row, index))

        dims = dict(zip(('cartonLength', 'cartonWidth', 'cartonHeight'), map(number, (15, 16, 17))))
        line = {
            'id': f'row-{len(lines)+1}', 'blankAfter': gap, 'customer': text(1),
            'contract': text(2), 'cartonMark': text(3), 'filingCode': text(4),
            'declareCode': text(5), 'description': text(6), 'quantity': number(7),
            'coefficient': number(8), 'cartons': number(9), 'pallet': number(10),
            'grossWeight': number(11), 'netWeight': number(12), 'cbm': number(13),
            'country': text(14), 'grossPerCarton': number(18), 'netPerCarton': number(19),
            'cartonVolume': number(20), 'brand': text(21), 'tradingCompany': text(26) if layout == shipping_casdon.LEGACY_LAYOUT else text(1),
            'cartonsEdited': bool(_cell(row, extra+1)) if own else number(9) is not None,
            'category': text(extra+2) if own else '', 'department': text(extra+3) if own else '',
        }
        if detail_remarks:
            line['cabinetRemark'] = text(22)
            if extra_remark:
                line['extraRemark'] = text(23)
            if side_so:
                # A list in the first SO cell belongs to the header only, even
                # when the underlying empty detail cells were merged.
                line['so'] = '' if unassigned else text(extra-1)
            elif not side_so and original_so.startswith(shipping_casdon.SO_HEADER_MARKER):
                line['so'] = text(extra+5)
        if has_inner and is_simba(line['tradingCompany']):
            line['innerPack'] = inner_pack({'innerPack': row[-1]})
        if own and _cell(row, extra) == 1 and number(13) is not None:
            line['cbmOverride'] = number(13)
        if carton_cbm_from_dimensions(dims) is not None:
            line['cartonDimensions'] = dims
            line['cartonVolume'] = carton_cbm_from_dimensions(dims) * CUBIC_FEET_PER_CBM
        if line['cartons'] is None and line['quantity'] is not None and (line['coefficient'] or 0) > 0:
            line['cartons'] = line['quantity'] / line['coefficient']
        line = normalize_shipment_volume(line)
        line['cbm'] = shipment_line_cbm(line)
        lines.append(line)

    if detail_remarks and merges:
        _restore_shared_cells(rows, total, lines, merges)

    def value(r, col):
        return _text(_cell(rows[r], col)) if r < len(rows) else ''

    def after(r, col):
        parts = re.split('[:：]', value(r, col), maxsplit=1)
        return parts[-1].strip() if len(parts) == 2 else ''

    header = {key: value(1, i) for i, key in enumerate(shipping_casdon.EXTRA, extra)} if own else {}
    if extra_remark:
        header['includeExtraRemark'] = True
    appendix = total + 10
    truck_head = after(2, 8 if pickup else 6)
    if pickup:
        header['customerPickup'] = True
        original = value(0, extra+2)
        if truck_head == shipping_casdon.pickup_head(header['originPort'], header['number'] or original):
            truck_head = original
        # A long pickup summary may have added continuation rows after the signatures.
        appendix = next((r for r in range(appendix, len(rows)) if value(r, 0) == 'Payment terms'), appendix)
    omitted = layout == shipping_casdon.LAYOUT and value(0, extra+8) == shipping_casdon.NO_APPENDIX_MARKER
    payment = value(0, extra+9) if omitted else value(appendix, 4)
    discharge = value(0, extra+4) if omitted else value(appendix+2, 4)
    end_customer = header['tradingCompany'] if omitted else value(appendix+3, 4)
    if layout == shipping_casdon.LAYOUT and not omitted:
        # Restore the source spelling only if the visible English cell was not edited.
        if discharge and discharge == value(0, extra+5) and value(0, extra+4):
            discharge = value(0, extra+4)
        if end_customer and end_customer == value(0, extra+6) and header['tradingCompany']:
            end_customer = header['tradingCompany']
    note = _cell(rows[total+5], 2)
    vessel, voyage = _read_sailing(value(total+4, 2), value(total+4, extra), value(total+4, extra+1))
    first = lines[0]
    header.update({
        'shipper': after(2, 0) or ('' if detail_remarks else value(0, 0)), 'truckHead': truck_head,
        'containerType': value(2, 14 if pickup else 12), 'remark': '' if detail_remarks else value(2, 18), 'boxRange': value(3, 2),
        'plate': after(3, 5), 'tareWeight': after(3, 6), 'transportCompany': after(3, 7),
        'tradeTerm': after(3, 13), 'plannedShipDate': _day(_cell(rows[3], 18)),
        'terminal': value(total+1, 2), 'consolidation': value(total+1, 9),
        'soNo': value(total+2, 2), 'bookingNo': value(total+2, 5),
        'containerNo': value(total+2, 9), 'sealNo': value(total+2, 17),
        'siDeadline': value(total+3, 2)[:16], 'customsCutoff': value(total+3, 7)[:16],
        'etd': value(total+3, 14), 'eta': value(total+3, 19),
        'vessel': vessel, 'voyage': voyage, 'photoNote': note if isinstance(note, str) else _text(note),
        'preparer': after(total+7, 0), 'warehouseManager': after(total+7, 7),
        'sheetDate': _day(_cell(rows[total+7], 19)),
        'destinationCountry': header.get('destinationCountry', first['country']),
        'paymentTerms': payment, 'dischargePort': discharge,
        'customer': header.get('customer', first['customer']), 'endCustomer': end_customer,
        'department': first['department'],
    })
    if original_so.startswith(shipping_casdon.SO_HEADER_MARKER):
        header['soNo'] = original_so.removeprefix(shipping_casdon.SO_HEADER_MARKER)
    elif header['soNo'] == SO_REFERENCE:
        header['soNo'] = ''
    appendix_po = '' if omitted else value(appendix+4, 4)
    header.update({k: header.get(k) or v for k, v in {
        'number': '', 'consignee': '', 'cutoff': '', 'bookingDate': '', 'originPort': '' if omitted else value(appendix+1, 4),
        'shippingClerk': header['preparer'],
        'tradingCompany': header.get('tradingCompany', '') if own and layout != shipping_casdon.LEGACY_LAYOUT else first['tradingCompany'],
        'contractNo': first['contract'], 'filingCode': first['filingCode'], 'brandNote': first['brand'],
        'poNo': first['cartonMark'] or (appendix_po if appendix_po != first['contract'] else ''),
    }.items()})
    if own:
        header['includeConsolidation'] = value(total+1, 7) == '拼柜：'
        if value(0, extra + 3) == ADDRESS_MARKER:
            header.update(originPortDetail=header['terminal'], useDetailedAddress=True)
    return {'number': header['number'], 'header': header, 'lines': lines, 'taskId': '', 'totals': {}}


def _cabinet(rows: list[list], merges) -> dict:
    if _matches(rows, 4, shipping_casdon.INNER_HEADINGS):
        return _casdon(rows, merges, has_inner=True)
    if _matches(rows, 4, shipping_casdon.HEADINGS):
        return _casdon(rows, merges)
    template = _matches(rows, 6, DK_TEMPLATE)
    if not template and not _matches(rows, 6, DK_TEMPLATE[1:]):
        raise HTTPException(422, '所选文件不是 Casdon 柜货单或历史 DK 柜货单')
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


def _goliath(rows: list[list], merges) -> dict:
    has_inner = _goliath_has_inner(rows)
    remark_first, extra_remark = _goliath_columns(rows, has_inner)
    so_col, remark_col = (23 + int(extra_remark), 22) if remark_first else (22, 23)
    # Normalize to the original coordinates, keeping the optional I value at the end.
    if has_inner:
        rows = [row[:8] + row[9:] + [_cell(row, 8)] for row in rows]
    details, _, total = _detail_rows(rows, 5, 6, numbered=True)

    def value(row, col):
        return _cell(rows[row], col) if row < len(rows) else None

    def text(row, col):
        return _text(value(row, col))

    def after(row, col):
        return re.split('[:：]', text(row, col), maxsplit=1)[-1].strip()

    # Older truck sheets have the same first 22 labels as Casdon. Require the truck handover section.
    if (text(4 if remark_first else 5, so_col).upper() != 'SO' or text(total+1, 0).rstrip('：:') != 'SO号码'
            or text(total+2, 0).rstrip('：:') != '交仓名称' or len(rows) < total + 7):
        raise HTTPException(422, '所选文件不是带 SO 列及交仓资料的 Goliath 车单/散货单')
    # v1 used X for the manual-CBM flag. In v2 X is editable and the
    # header metadata and first three detail flags start one column later.
    legacy = value(0, 23) == shipping_goliath.LEGACY_LAYOUT
    current_col = 24 + int(extra_remark)
    current = value(0, current_col) in (shipping_goliath.REMARK_LAYOUT, shipping_goliath.LAYOUT)
    if (value(0, 23) in (shipping_goliath.REMARK_LAYOUT, shipping_goliath.LAYOUT)
            or value(0, current_col) == shipping_goliath.LEGACY_LAYOUT or value(0, current_col + 1) in shipping_goliath.LAYOUTS
            or (has_inner and (legacy or value(0, current_col) == shipping_goliath.REMARK_LAYOUT))):
        raise HTTPException(422, '车单版本与备注列位置不符，请核对表头')
    own = legacy or current
    if remark_first and (text(4, remark_col) != '备注' or (own and value(0, current_col) != shipping_goliath.LAYOUT)):
        raise HTTPException(422, '车单备注列与 SO 列位置不符，请核对表头')
    pickup = (value(0, current_col) == shipping_goliath.LAYOUT and value(0, current_col + 5) in (1, shipping_goliath.PICKUP_DETAIL_MARKER)) or (
        not own and text(2, 5).rstrip('：:') == shipping_goliath.PICKUP_TITLE.rstrip('：:'))
    detail_remarks = current or remark_first or (not own and text(5, 23) == '备注')
    extra = current_col if detail_remarks else 23
    unassigned = current and value(total+1, extra) == SO_LIST_MARKER
    lines = []
    for row, gap in details:
        def field(index):
            return _text(_cell(row, index))

        dims = {key: shipping_number(_cell(row, col)) for col, key in enumerate(shipping_goliath.DIMENSIONS, 15)}
        if own and (per_box := shipping_number(_cell(row, current_col + 4))) is not None:
            dims['cbmPerCarton'] = per_box
        measured = _measurements(row, 9, 11, 12, 13, 18, 19, 20, has_override_column=False)
        if own and _cell(row, extra) == 1 and measured['cbm'] is not None:
            measured['cbmOverride'] = measured['cbm']
        if any(dims.values()):
            measured['cartonDimensions'] = dims
            if own and (original := shipping_number(_cell(row, current_col + 3))) is not None:
                measured['cartonVolume'] = original
        lines.append(normalize_shipment_volume({
            'id': f'row-{len(lines) + 1}', 'manual': True, 'blankAfter': gap or (own and _cell(row, extra + 1) == 1),
            'tradingHouse': field(1) or (lines[-1]['tradingHouse'] if lines and not own else ''),
            'contract': field(2), 'po': field(3), 'filingCode': field(4), 'declareCode': field(5),
            'name': field(6), 'quantity': shipping_number(_cell(row, 7)), 'coefficient': shipping_number(_cell(row, 8)),
            'boards': field(10), 'country': field(14), 'brand': field(21), 'so': '' if unassigned else field(so_col), **measured,
            'shippingNote': field(extra + 2) if own else '',
            'remark': field(remark_col) if detail_remarks else field(26) if legacy else '',
        }))
        if extra_remark:
            lines[-1]['extraRemark'] = field(23)
        if has_inner and is_simba(lines[-1]['tradingHouse']):
            lines[-1]['innerPack'] = inner_pack({'innerPack': row[-1]})
    header = {}
    if extra_remark:
        header['includeExtraRemark'] = True
    if own:
        for r, keys in enumerate(shipping_goliath.HEADER_EXTRAS, 1):
            for col, key in enumerate(keys, extra):
                header[key] = text(r, col) if key != 'tableNameEdited' else value(r, col) == 1
    if pickup:
        header['customerPickup'] = True
    if text(3, 0).rstrip('：:') == '船名/航次':
        header['vessel'], header['voyage'] = _read_sailing(text(3, 2), text(total+4, extra), text(total+4, extra+1))
    heading = after(2, 9 if pickup else 6).removesuffix('车').strip()
    port = header.get('originPort') or {'盐': '盐田', '蛇': '蛇口'}.get(heading[:1], '')
    prefix = {'盐田': '盐', '蛇口': '蛇'}.get(port, port)
    vehicle = header.get('vehicle', '')
    if shipping_goliath.truck_head(port, vehicle).removesuffix('车') != heading:
        vehicle = heading.removeprefix(prefix)
    first = lines[0]
    warehouse = text(total+2, 2)
    so = text(total+1, 2)
    if own and not value(0, extra + 3) and warehouse == shipping_goliath.warehouse_label(header['warehouseNo']):
        warehouse = ''
    snapshot = text(0, extra + 4) if own else ''
    if current and snapshot.startswith(shipping_goliath.MAIL_SO_MARKER):
        # Restore only the mail snapshot, never turn the footer into a detail default.
        header['mailSoNumbers'] = snapshot.removeprefix(shipping_goliath.MAIL_SO_MARKER).splitlines()
    elif not own or so != snapshot:
        header['bookingNo'] = so if so != '看右侧' else header.get('bookingNo') or first['so']
    if not header.get('cargoType'):
        header['cargoType'] = '散货'
    note = first['remark'] if detail_remarks else text(2, 18)
    exception = header.get('exceptionNote')
    # Older sheets printed the original spacing. New ones retain it only in the hidden source.
    if remark_first and exception and f' / {exception} / ' not in f' / {note} / ':
        exception = printed_remark(exception)
    already_in_line = current and value(6, extra + 5) == 1 and f' / {exception} / ' in f' / {note} / '
    if exception and not already_in_line:
        if note == exception or note.endswith(' / ' + exception):
            note = '' if note == exception else note.removesuffix(' / ' + exception)
        elif detail_remarks:
            # A user replaced or cleared the first remark. Do not re-append a removed exception on export.
            header.pop('exceptionNote')
    first['remark'] = note if detail_remarks else shipping_goliath.first_remark(note, first['remark'])
    # X is a hidden metadata column on older sheets. Only share the editable note, without its exception suffix.
    if not detail_remarks:
        merges = [area for area in merges if area[0] != 'remark']
    _restore_shared_cells(rows, total, lines, merges, remark_key='remark')
    if current:
        header['includeConsolidation'] = text(total+1, 6).rstrip('：:') in ('拼柜', '拼车')
        for line in lines:
            for key, source in (('so', 'bookingNo'), ('country', 'country')):
                if not line[key] and header.get(source):
                    line[key + 'Edited'] = True
    header.update({
        'vehicle': vehicle, 'originPort': port, 'truckType': text(2, 15 if pickup else 12),
        'shipper': after(2, 0), 'plate': after(3, 6), 'transport': after(3, 8), 'tradeTerm': after(3, 13),
        'sheetDate': _day(value(3, 18)), 'sharedTruck': text(total+1, 7), 'warehouseName': warehouse,
        'warehouseAddress': re.sub(r'^仓库地址\s*[:：]\s*', '', text(total+3, 2)),
        'loadingNote': text(total+4, 2), 'fromName': text(total+6, 2), 'warehouseManager': text(total+6, 9),
        'preparedDate': _day(value(total+6, 19)),
        'toNames': [text(0, c) for c in (extra + 1, extra + 2) if own and text(0, c)],
    })
    if current and (address := text(total+3, extra)).startswith(ADDRESS_MARKER):
        header.update(originPortDetail=header['warehouseAddress'], useDetailedAddress=True,
                      warehouseAddress=address.removeprefix(ADDRESS_MARKER))
    for key, fallback in {
        'tableName': '', 'cutoff': '', 'warehouseNo': warehouse.removesuffix('号仓'),
        'brandName': first['brand'], 'brandNote': first['brand'], 'tradingHouse': first['tradingHouse'],
        'contractNo': first['contract'], 'filingCode': first['filingCode'], 'poNo': first['po'], 'country': first['country'],
    }.items():
        header.setdefault(key, fallback)
    return {'header': shipping_goliath.stamp(header), 'lines': lines, 'taskId': f'workbook-{uuid4().hex}', 'totals': {}}


def _truck(rows: list[list], merges) -> dict:
    if _is_goliath(rows):
        return _goliath(rows, merges)
    template = _matches(rows, 5, TRUCK_TEMPLATE)
    if not template and not _matches(rows, 4, TRUCK_XLSX_HEADERS):
        raise HTTPException(422, '所选文件不是 Goliath 车单/散货单或历史散货车货单')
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
    vehicle_match = re.fullmatch(r'(?:.{0,64}?客上车|车头注明)\s*(.+?)\s*车', vehicle_text)
    vehicle = (vehicle_match[1] if template else re.sub(r'^W\s+', '', vehicle_match[1])) if vehicle_match else ''
    port_mark = dispatch[1] if dispatch and dispatch[1] else (
        vehicle_text.split('客上车', 1)[0].strip() if template and vehicle_match and '客上车' in vehicle_text else ''
    )
    brand = _label(info, '品牌')
    header = {
        'tableName': table_name, 'tableNameEdited': bool(table_name), 'transport': transport,
        'originPort': port or {'盐': '盐田', '蛇': '蛇口'}.get(port_mark, port_mark),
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
    rows, merges = _read_rows(raw, kind)
    return _cabinet(rows, merges) if kind == 'dk' else _truck(rows, merges)
