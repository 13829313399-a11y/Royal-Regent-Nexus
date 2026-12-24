"""Goliath 盐D180车 出货表. The template contains geometry and styles only."""
import json
import re
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.cell_range import CellRange
from openpyxl.worksheet.page import PageMargins

from app.core.time import business_now
from app.services.shipping_schedule import inner_pack
from app.services.shipping_sheet_layout import (
    PICKUP_TITLE, detail_slots, include_consolidation, inner_reference, is_simba, merge_detail_cells,
    ADDRESS_MARKER, put_literal as _put, selected_address, worksheet_name, wrapped_lines,
)
from app.services.shipping_sheet_numbers import (
    CUBIC_FEET_PER_CBM, carton_cbm_from_dimensions, cbm_formula, manual_shipment_cbm,
    shipment_carton_volume, shipment_line_cbm, shipping_number,
)
from app.services.xlsx_formula import save_with_formula_results

LEGACY_LAYOUT = 'goliath-d180-v1'
REMARK_LAYOUT = 'goliath-d180-v2'
LAYOUT = 'goliath-d180-v3'
LAYOUTS = (LEGACY_LAYOUT, REMARK_LAYOUT, LAYOUT)
PICKUP_DETAIL_MARKER = 'pickup-line-remarks'
MAIL_SO_MARKER = 'mail-so-v1:'
TEMPLATE = Path(__file__).resolve().parent.parent / 'templates' / 'truck_goliath_d180.json'
TITLES = {
    'huaxing': '华兴（河源）玩具制品有限公司',
    'huadeng': '华登（河源）玩具制品有限公司',
    'huakang-a': '华康A', 'huakang-b': '华康B', 'huakang-d': '华康D',
}
HEADINGS = ('序号', '客名/洋行', '合同', '客PO', '工厂备案货号', '出货申报货号', '货物名称',
            '数量', '装箱数', '箱数', '板货', '总毛重', '总净重', '总体积', '目的国',
            '外箱尺寸CM', '', '', '单箱毛重', '单箱净重', '单箱体积', '品牌')
LEGACY_HEADINGS = ('序号', '客名', *HEADINGS[2:])
INNER_HEADINGS = HEADINGS[:8] + ('内装箱',) + HEADINGS[8:]
PICKUP_INNER_HEADINGS = LEGACY_HEADINGS[:8] + INNER_HEADINGS[8:]
DIMENSIONS = ('cartonLength', 'cartonWidth', 'cartonHeight')
# Only editable fields absent from the printed form. Never serialize a task, identity or factory mapping.
HEADER_EXTRAS = (
    ('originPort', 'cargoType', 'truckCount', 'tableName', 'cutoff', 'arrivalCutoff'),
    ('bookingNo', 'contractNo', 'poNo', 'filingCode', 'brandName', 'tradingHouse'),
    ('consignee', 'consolidator', 'country', 'warehouseNo', 'scheduleText', 'exceptionNote'),
    ('orderNo', 'containerSo', 'brandNote', 'cc', 'tableNameEdited', 'vehicle'),
)


def d_truck_number(value: object) -> str:
    match = re.fullmatch(r'[Dd]?\s*([0-9]+)\s*车?', str(value or '').strip())
    return f'D{match[1]}' if match else ''


def stamp(header: dict, *, created_at: str | None = None) -> dict:
    # New exports use the same business timestamp as their history entry. Imports retain the stored date.
    prepared = created_at[:10] if created_at else header.get('preparedDate') or business_now().date().isoformat()
    if number := d_truck_number(header.get('vehicle')):
        header = {**header, 'vehicle': number}
    return {'toNames': [], 'truckType': '', 'cargoType': '散货', 'mailSoNumbers': [], 'includeConsolidation': True,
            **header, '_truckLayout': LAYOUT,
            'preparedDate': prepared}


def current(header: dict) -> bool:
    return header.get('_truckLayout') in LAYOUTS


def is_pickup(header: dict) -> bool:
    return header.get('_truckLayout') == LAYOUT and header.get('customerPickup') is True


def shared_columns(has_inner: bool, *, remark_first: bool = False) -> dict[str, str]:
    first, last = ('X', 'Y') if has_inner else ('W', 'X')
    return {'country': 'P' if has_inner else 'O', 'so': last if remark_first else first,
            'remark': first if remark_first else last}


def first_remark(legacy, detail) -> str:
    """Keep both notes when moving the former header into the first shipment line."""
    note = str(legacy or '').strip()
    line = str(detail or '').strip()
    if not note or f' / {note} / ' in f' / {line} / ':
        return line
    return f'{note} / {line}' if line else note


def _day(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return str(value or '')


def truck_head(port: str, vehicle: str) -> str:
    prefix = {'盐田': '盐', '蛇口': '蛇'}.get(port, port)
    number = vehicle.removesuffix('车').strip()
    if not number:
        return ''
    if prefix and not number.startswith(prefix):
        number = prefix + number
    return number + '车'


def warehouse_label(number: str) -> str:
    return number + '号仓' if number.isdigit() else number


@lru_cache(maxsize=5)
def _template(detail_remarks, has_inner, pickup):
    spec = json.loads(TEMPLATE.read_text(encoding='utf-8'))
    if pickup:
        spec['merges'] += ['F3:G3', 'J3:N3', 'P3:Q3', 'W5:W6', 'X5:X6']
        row = spec['rows']['3']['styles']
        row[5], row[9] = row[6], row[11]  # Red caption, regular black vehicle text.
    if detail_remarks:
        # The original ends at V with an unframed SO reference in W. Extend the
        # printable grid through SO and remarks, retaining the v1 template for history.
        spec['widths'][-1:] = [24, 17] if pickup else [17, 24]
        extended = {'A1:V1': 'A1:X1', 'A2:V2': 'A2:X2', 'C19:V19': 'C19:X19', 'T22:V22': 'T22:X22'}
        spec['merges'] = [extended.get(area, area) for area in spec['merges'] if area != 'S3:V3']
        for key, row in spec['rows'].items():
            r = int(key)
            cells = row['styles']
            if r in (5, 6):
                cells[-1:] = [cells[4], cells[4]]
            elif 7 <= r <= 16:
                cells[-1:] = [41, 42] if pickup else [42, 41]  # 41 wraps notes, 42 fits SO.
            elif 17 <= r <= 20:
                cells[-2:] = [cells[-3], cells[-3], cells[-2]]
            else:
                cells[-1:] = [cells[-2], cells[-2]]
    if has_inner:
        # Insert before outer packing. Copy its style without modifying the other cached layouts.
        spec['widths'].insert(8, 7)
        for row in spec['rows'].values():
            row['styles'].insert(8, row['styles'][8])
        spec['merges'] = [inner_reference(area) for area in spec['merges']] + ['I5:I6']
    edge = Side(style='thin', color='FF000000')
    styles = {}
    for key, item in spec['styles'].items():
        styles[int(key)] = (
            Font(**item['font']), Alignment(**item.get('alignment', {})),
            Border(**{side: edge for side in item.get('border', [])}),
            PatternFill('solid', fgColor=item['fill']) if item.get('fill') else PatternFill(),
            item.get('number', 'General'),
        )
    return spec, styles


def _layout(sheet, total, slots, detail_remarks, has_inner, pickup):
    spec, styles = _template(detail_remarks, has_inner, pickup)
    sheet.sheet_format.defaultRowHeight = 14.25
    sheet.sheet_format.defaultColWidth = 9
    for i, width in enumerate(spec['widths'], 1):
        sheet.column_dimensions[get_column_letter(i)].width = width
    if detail_remarks:
        first_hidden = 'Z' if has_inner else 'Y'
        sheet.column_dimensions.group(first_hidden, 'AE' if has_inner else 'AD', hidden=True)
        last_printed = 'Y' if has_inner else 'X'
        sheet.print_area = f'A1:{last_printed}{total + 6}'
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
    else:
        sheet.column_dimensions.group('X', 'AC', hidden=True)
        sheet.print_area = f'A1:V{total + 6}'
        sheet.page_setup.scale = 77
    sheet.page_setup.orientation = 'landscape'
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.page_margins = PageMargins(**spec['margins'])
    # Other columns reuse the same template styles. Center only these numeric fields.
    headings = INNER_HEADINGS if has_inner else HEADINGS
    centered_columns = {headings.index(name) + 1 for name in ('装箱数', '总体积')}
    centered_number = Alignment(horizontal='center', vertical='center', shrink_to_fit=True)
    for r in range(1, total + 7):
        # Repeat the standard detail style for extra cargo. Keep the final spacer and footer intact.
        source = 16 + r - total if r >= total else min(r, 14)
        if r == total - 1 and (len(slots) < total - 7 or slots[-1] is None):
            source = 15
        row = spec['rows'][str(source)]
        sheet.row_dimensions[r].height = row['height']
        for col, style in enumerate(row['styles'], 1):
            c = sheet.cell(r, col)
            c.font, c.alignment, c.border, c.fill, c.number_format = styles[style]
            if 7 <= r <= total and col in centered_columns:
                c.alignment = centered_number
    for address in spec['merges']:
        area = CellRange(address)
        if area.min_row >= 16:
            area.shift(row_shift=total - 16)
        sheet.merge_cells(str(area))


def _detail_value(line, field, fallback):
    # Explicit clears survive a split. Older unedited lines still inherit the header.
    cells = line.get('sharedCells')
    if line.get(field + 'Edited') is True or (isinstance(cells, dict) and cells.get(field)):
        return line.get(field)
    return line.get(field) or fallback


def mail_so_text(header, lines):
    # Keep the original spelling and slash in a booking, e.g. ABC/001.
    numbers = header.get('mailSoNumbers')
    values = list(numbers) if isinstance(numbers, list) else []
    values.extend(line.get('mailSo') for line in lines)
    unique = {}
    for value in values:
        if not isinstance(value, str):
            continue
        for part in value.splitlines():
            number = part.strip()
            if number and number != '看右侧':
                unique.setdefault(number.lower(), number)
    return '\n'.join(unique.values())


def _labels(sheet, header, lines, total, factory_id, detail_remarks, has_inner, ref, pickup):
    def field(key):
        return str(header.get(key) or '').strip()

    name = truck_head(field('originPort'), field('vehicle'))
    if 'mailSoNumbers' in header:
        so = mail_so_text(header, lines)
        so_snapshot = MAIL_SO_MARKER + so
        if so:
            row = total + 1
            sheet[f'C{row}'].alignment = Alignment(horizontal='left', vertical='center', wrap_text=True)
            sheet.row_dimensions[row].height = min(409, 21 * wrapped_lines(so, width=48))
    else:
        # Re-downloading a pre-change document must not lose its historical SO.
        numbers = {str(_detail_value(line, 'so', field('bookingNo')) or '').strip() for line in lines}
        numbers.discard('')
        so = '看右侧' if len(numbers) > 1 else next(iter(numbers), '' if lines else field('bookingNo'))
        so_snapshot = so
    warehouse = field('warehouseName') or warehouse_label(field('warehouseNo'))
    address = field('warehouseAddress')
    if header.get('_truckLayout') == LAYOUT and (detail := selected_address(header)):
        _put(sheet[ref(f'Y{total+3}')], ADDRESS_MARKER + address)
        address = detail
        sheet[ref(f'C{total+3}')].alignment = Alignment(horizontal='left', vertical='center', wrap_text=True)
        row = sheet.row_dimensions[total+3]
        row.height = min(409, max(row.height or 0, 21 * wrapped_lines(detail, width=116)))
    loading_note = field('loadingNote').replace('\r\n', '\n').replace('\r', '\n')
    if header.get('_truckLayout') == LAYOUT and loading_note:
        # Keep the handover and signature coordinates stable for workbook import.
        row = total + 4
        sheet.merge_cells(ref(f'C{row}:X{row}'))
        sheet[f'C{row}'].alignment = Alignment(horizontal='left', vertical='center', wrap_text=True)
        sheet.row_dimensions[row].height = min(409, 21 * wrapped_lines(loading_note, width=116))
    for coord, value in {
        'A1': TITLES.get(factory_id, field('shipper')), 'A2': '成品出货单',
        'A3': '发货商: ' + field('shipper'),
        'J3' if pickup else 'G3': '车头注明： ' + name,
        'O3' if pickup else 'L3': '车型：', 'P3' if pickup else 'M3': field('truckType'),
        'G4': '车牌:' + field('plate'), 'I4': '运输公司：' + field('transport'),
        'N4': '成交方式:' + field('tradeTerm'), 'Q4': '出货日期:', 'S4': _day(header.get('sheetDate')),
        'P6': '长', 'Q6': '宽', 'R6': '高', f'G{total}': '合计',
        f'A{total+1}': 'SO号码：', f'C{total+1}': so,
        f'A{total+2}': '交仓名称：', f'C{total+2}': warehouse,
        f'A{total+3}': '交仓地址：', f'C{total+3}': address,
        f'A{total+4}': '装货要求：', f'C{total+4}': loading_note,
        f'A{total+6}': '制表人:', f'C{total+6}': field('fromName'),
        f'H{total+6}': '仓库负责人：', f'J{total+6}': field('warehouseManager'),
        f'R{total+6}': '制表日期:', f'T{total+6}': _day(header.get('preparedDate')),
    }.items():
        _put(sheet[ref(coord)], value)
    if include_consolidation(header):
        # History saved before the switch was added retains its original caption.
        _put(sheet[ref(f'G{total+1}')], '拼柜：' if 'includeConsolidation' in header else '拼车：')
        _put(sheet[ref(f'H{total+1}')], field('sharedTruck'))
    if pickup:
        caption = sheet['F3']
        _put(caption, PICKUP_TITLE)
        caption.alignment = Alignment(horizontal='center', vertical='center')
        for address in ('J3', 'O3', 'P3'):
            sheet[ref(address)].alignment = Alignment(horizontal='center', vertical='center', shrink_to_fit=True)
        _put(sheet[ref('AD1')], PICKUP_DETAIL_MARKER)
        _put(sheet[ref('W5')], '备注')
        _put(sheet[ref('X5')], 'SO')
        red = Font(name='微软雅黑', size=11, bold=True, color='FFFF0000')
        sheet[ref('W5')].font = red
        for row in range(7, total):
            sheet[ref(f'W{row}')].font = red
    else:
        _put(sheet[ref('W6')], 'SO')
    if detail_remarks:
        if not pickup:
            _put(sheet[ref('X6')], '备注')
        _put(sheet[ref('AD6')], '首行备注已有异常说明')
    else:
        _put(sheet['R3'], '备注')
        _put(sheet['S3'], ' / '.join(dict.fromkeys(filter(None, (field('remark'), field('exceptionNote'))))))
        _put(sheet['AA6'], '行备注')
    extra = 24 + detail_remarks + has_inner
    _put(sheet.cell(1, extra), header['_truckLayout'])
    _put(sheet.cell(1, extra + 3), bool(field('warehouseName')))
    _put(sheet.cell(1, extra + 4), so_snapshot)
    for col, label in enumerate(('手填CBM', '插入空行', '船期'), extra):
        _put(sheet.cell(6, col), label)
    _put(sheet[ref('AB6')], '原始单箱体积')
    _put(sheet[ref('AC6')], '单箱立方米')
    if pickup:
        headings = PICKUP_INNER_HEADINGS if has_inner else LEGACY_HEADINGS
    else:
        headings = INNER_HEADINGS if has_inner else HEADINGS if detail_remarks else LEGACY_HEADINGS
    for col, label in enumerate(headings, 1):
        _put(sheet.cell(5, col), label)
    for r, fields in enumerate(HEADER_EXTRAS, 2):
        for col, key in enumerate(fields, extra):
            _put(sheet.cell(r, col), header.get(key))
    for col, person in enumerate((header.get('toNames') or [])[:2], extra + 1):
        _put(sheet.cell(1, col), person)


def render(header: dict, lines: list[dict], factory_id: str) -> bytes:
    slots = detail_slots(lines)
    total = max(16, 7 + len(slots))
    book = Workbook()
    sheet = book.active
    sheet.title = worksheet_name(str(header.get('tableName') or header.get('vehicle') or ''), '成品出货单')
    detail_remarks = header.get('_truckLayout') != LEGACY_LAYOUT
    pickup = is_pickup(header)
    has_inner = header.get('_truckLayout') == LAYOUT and any(is_simba(line.get('tradingHouse')) for line in lines)
    ref = inner_reference if has_inner else str
    _layout(sheet, total, slots, detail_remarks, has_inner, pickup)
    _labels(sheet, header, lines, total, factory_id, detail_remarks, has_inner, ref, pickup)
    results = {}
    sums = dict.fromkeys('HJKLMN', 0)
    first_with_exception = None
    # The writer translates base coordinates via ref() after building each row.
    columns = shared_columns(False, remark_first=pickup)

    def formula(address, expression, value):
        address = ref(address)
        sheet[address] = '=' + ref(expression)
        if value is not None:
            results[address] = value

    for r, slot in enumerate(slots, 7):
        if slot is None:
            continue
        sequence, line = slot
        dims = line.get('cartonDimensions')
        dims = dims if isinstance(dims, dict) else {}
        qty, pack, count = (shipping_number(line.get(key)) for key in ('quantity', 'coefficient', 'cartons'))
        manual = manual_shipment_cbm(line)
        volume, rate = shipment_line_cbm(line), shipment_carton_volume(line)
        values = {
            'A': sequence,
            'B': line.get('tradingHouse') if header.get('_truckLayout') == LAYOUT
            else line.get('tradingHouse') or header.get('tradingHouse'),
            'C': line.get('contract') or header.get('contractNo'), 'D': line.get('po') or header.get('poNo'),
            'E': line.get('filingCode'), 'F': line.get('declareCode'), 'G': line.get('name'),
            'H': qty, 'I': pack, 'J': count, 'K': shipping_number(line.get('boards')),
            'L': shipping_number(line.get('grossWeight')), 'M': shipping_number(line.get('netWeight')),
            'N': volume, 'O': _detail_value(line, 'country', header.get('country')),
            **{col: shipping_number(dims.get(key)) for col, key in zip('PQR', DIMENSIONS)},
            'S': shipping_number(line.get('grossPerCarton')), 'T': shipping_number(line.get('netPerCarton')),
            'U': rate, 'V': line.get('brand') or header.get('brandName'),
            columns['so']: _detail_value(line, 'so', header.get('bookingNo')),
            'AB': shipping_number(line.get('cartonVolume')) if dims else None,
            'AC': shipping_number(dims.get('cbmPerCarton')),
        }
        flags = (manual is not None, line.get('blankAfter') is True, line.get('shippingNote'))
        remark = line.get('remark')
        if detail_remarks:
            values[columns['remark']] = first_remark(header.get('remark'), remark) if sequence == 1 else remark
            if sequence == 1:
                remark = values[columns['remark']]
                exception = str(header.get('exceptionNote') or '').strip()
                if exception:
                    if f' / {exception} / ' in f' / {remark} / ':
                        # The same text belongs to both fields. Keep the editable line intact on import.
                        _put(sheet[ref('AD7')], True)
                    else:
                        remark = f'{remark} / {exception}' if remark else exception
                        # Add the sheet-level suffix only after comparing the editable group values.
                        first_with_exception = remark
            values['Y'], values['Z'], values['AA'] = flags
            if remark:
                # Allow long notes to wrap without changing ordinary row heights.
                wrapped = wrapped_lines(remark)
                if wrapped > 2:
                    sheet.row_dimensions[r].height = min(409, 17 * wrapped)
        else:
            values['X'], values['Y'], values['Z'] = flags
            values['AA'] = remark
        for col, value in values.items():
            _put(sheet[ref(f'{col}{r}')], value)
        if has_inner and is_simba(line.get('tradingHouse')):
            _put(sheet[f'I{r}'], inner_pack(line))
        if values['K'] is None:
            _put(sheet[ref(f'K{r}')], line.get('boards'))
        for col in sums:
            sums[col] += values[col] or 0
        if qty is not None and pack and pack > 0 and count is not None and count == int(qty / pack + .5):
            formula(f'J{r}', f'IF(OR(H{r}="",I{r}="",I{r}<=0),"",ROUND(H{r}/I{r},0))', count)
        for col, unit in (('L', 'S'), ('M', 'T')):
            expected = None
            if count is not None and values[unit] is not None:
                product = Decimal(str(count)) * Decimal(str(values[unit]))
                expected = int(product.to_integral_value(rounding=ROUND_HALF_UP))
            # Keep explicit totals if the source only supplied a rounded unit weight.
            if values[col] == expected:
                formula(f'{col}{r}', f'IF(OR(J{r}="",{unit}{r}=""),"",ROUND(J{r}*{unit}{r},0))', values[col])
        valid_size = f'COUNT(P{r}:R{r})=3,MIN(P{r}:R{r})>0'
        if carton_cbm_from_dimensions(dims) is not None:
            formula(f'U{r}', f'IF(AND({valid_size}),P{r}*Q{r}*R{r}/1000000*{CUBIC_FEET_PER_CBM},"")', rate)
        if manual is None and (rate is not None or volume is None):
            by_size = f'P{r}*Q{r}*R{r}/1000000*J{r}'
            by_rate = cbm_formula(f'J{r}', f'U{r}')
            formula(f'N{r}', f'IF(AND({valid_size},J{r}<>""),{by_size},{by_rate})', volume)
    if detail_remarks:
        physical = shared_columns(has_inner, remark_first=pickup)
        merge_detail_cells(sheet, slots, physical)
        _put(sheet[physical['remark'] + '7'], first_with_exception)
    for col, value in sums.items():
        formula(f'{col}{total}', f'SUM({col}7:{col}{total-1})', value)
    return save_with_formula_results(book, sheet, results)
