"""Casdon D155 layout, labels and typography. All shipment data comes from the order."""
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Color, Font, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.page import PageMargins

from app.services.shipping_schedule import inner_pack
from app.services.shipping_sheet_layout import (
    PICKUP_TITLE, detail_slots, include_consolidation, inner_reference, is_simba, merge_detail_cells, pickup_note_text,
    ADDRESS_MARKER, put_literal as _put, selected_address, worksheet_name, wrapped_lines, write_pickup_summary,
)
from app.services.shipping_sheet_numbers import (
    CUBIC_FEET_PER_CBM, carton_cbm_from_dimensions, cbm_formula, manual_shipment_cbm,
    shipment_carton_volume, shipment_line_cbm, shipping_number,
)
from app.services.xlsx_formula import save_with_formula_results

LEGACY_LAYOUT = 'casdon-d155-v1'
UNIFIED_LAYOUT = 'casdon-d155-v2'
INNER_LAYOUT = 'casdon-d155-v3'
LAYOUT = 'casdon-d155-v4'
LAYOUTS = (LEGACY_LAYOUT, UNIFIED_LAYOUT, INNER_LAYOUT, LAYOUT)
HUAXING_TITLE = '华兴（河源）玩具制品有限公司'
HEADINGS = ('序号', '客名', '合同', '客PO', '工厂备案货号', '出货申报货号', '货物名称',
            '数量', '装箱数', '箱数', '板货', '总毛重', '总净重', '总体积', '目的国',
            '外箱尺寸CM', '', '', '单箱毛重', '单箱净重', '单箱体积', '品牌')
INNER_HEADINGS = HEADINGS[:8] + ('内装箱',) + HEADINGS[8:]
# Extra fields outside the print area preserve existing inputs on re-import.
EXTRA = ('number', 'consignee', 'cutoff', 'blNo', 'tableName', 'originPort', 'tradingCompany',
         'brandNote', 'poNo', 'shippingClerk', 'bookingDate', 'contractNo', 'filingCode', 'customer', 'destinationCountry', 'destination')
WIDTHS = (4.25, 8, 13, 13, 12, 18.25, 19, 8, 6, 7, 5, 8, 8, 8, 8, 6, 6, 6, 7, 7, 7, 11)


def current(header: dict) -> bool:
    return header.get('_cabinetLayout') in LAYOUTS


def is_pickup(header: dict) -> bool:
    return header.get('_cabinetLayout', LAYOUT) == LAYOUT and header.get('customerPickup') is True


def stamp_creation(header: dict, created_at: str) -> None:
    """Use the saved business timestamp, never the mail date or a later download time."""
    header.pop('sheetTime', None)
    header.update(_cabinetLayout=LAYOUT, sheetDate=created_at[:10])


def pickup_head(port: str, number: str) -> str:
    prefix = {'盐田': '盐', '蛇口': '蛇', '盐田港': '盐', '蛇口港': '蛇'}.get(port, port)
    number = number.removesuffix('柜').strip()
    if not number:
        return ''
    return ('' if number.startswith(prefix) else prefix) + number + '柜'


def _date(cell, value, *, time=False):
    if not value:
        return
    try:
        cell.value = datetime.fromisoformat(str(value).strip()).replace(tzinfo=None)
    except ValueError:
        _put(cell, str(value))
        return
    cell.number_format = 'yyyy/m/d h:mm' if time and len(str(value)) > 10 else 'yyyy/m/d'


def _d155_font(size=11, *, bold=False, color=None):
    return Font(name='微软雅黑', charset=134, size=size, bold=bold, color=color)


def _style_d155_fields(ws, total, ref, pickup, continuation, show_consolidation=True):
    """Apply the original field highlights after translating the optional inner-pack column."""
    red = 'FFFF0000'
    emphasis = _d155_font(bold=True, color=red)
    caption, vehicle = ('F3', 'O3') if pickup else ('G3', 'M3')
    consolidation_cells = (f'H{total+1}', f'J{total+1}') if show_consolidation else ()
    for font, addresses in (
        (_d155_font(14, bold=True, color=red), (caption,)),
        (_d155_font(10), ('F4', 'G4')),
        (emphasis, (vehicle, 'A4', 'C4', 'Q4', 'S4', 'W5', f'C{total+1}', f'C{total+5}')),
        (_d155_font(bold=True, color=Color(theme=1)), consolidation_cells),
    ):
        for address in addresses:
            ws[ref(address)].font = font
    for address in (caption, 'A4', 'Q4', 'S4'):
        ws[ref(address)].alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)

    # The original detail remarks stay beside the brand, hidden for pickup.
    for row in range(7, total):
        ws[ref(f'W{row}')].font = emphasis
    appendix = Font(name='新細明體', charset=134, size=12)
    for row in range(total+10+continuation, total+16+continuation):
        ws[f'A{row}'].font = ws[f'E{row}'].font = appendix
        ws.row_dimensions[row].height = 26


def _layout(ws, total, has_inner, ref, detail_remarks, pickup):
    ws.sheet_view.showGridLines = pickup
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = 'landscape'
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1 if total <= 21 else 0
    end = 'W' if detail_remarks and not pickup else 'V'
    ws.print_area = ref(f'A1:{end}{total + 7}')
    ws.print_title_rows = '1:6'
    ws.print_options.horizontalCentered = True
    ws.page_margins = PageMargins(left=.16, right=.16, top=.22, bottom=.22, header=.1, footer=.1)
    widths = WIDTHS[:8] + (7,) + WIDTHS[8:] if has_inner else WIDTHS
    if detail_remarks:
        widths += (18,)
    for i, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = width
    ws.column_dimensions['L' if has_inner else 'K'].hidden = True
    first_hidden = len(widths) if pickup else len(widths) + 1
    ws.column_dimensions.group(get_column_letter(first_hidden), get_column_letter(len(widths) + len(EXTRA)), hidden=True)
    edge = Side(style='thin', color='000000')
    border = Border(left=edge, right=edge, top=edge, bottom=edge)
    title = _d155_font(12)
    body = _d155_font()
    small = _d155_font(9)
    # D155 leaves the cells unfilled. Fit the sequence, counts, weights and dimensions.
    fit = Alignment(horizontal='center', vertical='center', shrink_to_fit=True)
    numeric = {1, *range(8, 15 + has_inner), *range(16 + has_inner, 22 + has_inner)}
    height = {1: 17.25, 2: 17.25, 3: 28, 4: 30, 5: 20, 6: 20, 7: 33, total+7: 24}
    if pickup:
        height.update({4: 19, 5: 18, 6: 18})
    for row in ws.iter_rows(min_row=1, max_row=total+7, max_col=len(widths)):
        r = row[0].row
        ws.row_dimensions[r].height = height.get(r, 30 if r <= total else 24)
        if detail_remarks:
            font = title if r < 3 else body
        else:
            font = Font(name='微软雅黑', size=12 if r < 3 else 10, bold=r == total)
        alignment = Alignment(horizontal='center' if r < 3 or 5 <= r <= total else 'left',
                              vertical='center', wrap_text=True)
        fit_numbers = detail_remarks and 7 <= r <= total
        for cell in row:
            cell.font = small if detail_remarks and r == total+6 and cell.column >= 3 else font
            cell.alignment = fit if fit_numbers and cell.column in numeric else alignment
            if 5 <= r <= total+5:
                cell.border = border
    row3 = ('A3:E3', 'F3:G3', 'I3:M3', 'O3:Q3', 'S3:V3') if pickup else ('A3:F3', 'G3:K3', 'M3:Q3')
    for area in (f'A1:{end}1', f'A2:{end}2', *row3, 'A4:B4', 'C4:E4',
                 'H4:M4', 'N4:P4', 'Q4:R4', 'S4:U4', 'P5:R5'):
        ws.merge_cells(ref(area))
    if detail_remarks:
        ws.merge_cells(ref('W5:W6'))
        _put(ws[ref('W5')], '备注')
    else:
        ws.merge_cells(ref('S3:V3'))
    if has_inner:
        ws.merge_cells('I5:I6')
    for c in 'ABCDEFGHIJKLMNOSTUV':
        ws.merge_cells(ref(f'{c}5:{c}6'))
    for offset, spans in (
        (1, 'AB CD HI JO PQ RV'), (2, 'AB CD FG HI JO PQ RV'), (3, 'AB CE HM OR TV'),
        (4, 'AB CV'), (5, 'AB CV'), (7, 'AG HQ RS TV'),
    ):
        for a, b in spans.split():
            last = end if b == 'V' else b
            ws.merge_cells(ref(f'{a}{total+offset}:{last}{total+offset}'))
    for c, name in enumerate(INNER_HEADINGS if has_inner else HEADINGS, 1):
        _put(ws.cell(5, c), name)
    for c, name in enumerate('长宽高', 16 + has_inner):
        _put(ws.cell(6, c), name)
    return len(widths) + 1


def shared_columns(has_inner: bool) -> dict[str, str]:
    return {'contract': 'C', 'country': 'P' if has_inner else 'O', 'remark': 'X' if has_inner else 'W'}


def render(header: dict, lines: list[dict], *, factory_id: str = '') -> bytes:
    wb = Workbook()
    ws = wb.active
    layout = header.get('_cabinetLayout', LAYOUT)
    pickup = is_pickup(header)
    legacy = layout == LEGACY_LAYOUT
    # The first editor with grouping stored per-line selections in v3 history.
    # Honor those selections on download without rewriting the saved record.
    has_notes = any('cabinetRemark' in line for line in lines)
    if layout == INNER_LAYOUT and (has_notes or any(line.get('sharedCells') for line in lines)):
        layout = LAYOUT
    detail_remarks = layout == LAYOUT
    # Only older inputs lack the port key. An explicitly cleared port must stay empty.
    if layout == LAYOUT and 'originPort' not in header:
        header = {**header, 'originPort': header.get('terminal')}

    def field(key):
        return str(header.get(key) or '').strip()

    origin_port = field('originPort')
    handover_port = origin_port if layout == LAYOUT else (field('terminal') or origin_port)

    # In new cabinets the printed customer and the saved trading house are one field.
    # An explicit blank must not revive an old, independently filled customer.
    company = field('tradingCompany') if 'tradingCompany' in header else field('customer')

    def customer_for(line):
        source = line.get('source') if isinstance(line.get('source'), dict) else {}
        if legacy:
            return line.get('customer') or field('customer') or source.get('tradingHouse')
        return line.get('tradingCompany', line.get('customer') or company or source.get('tradingHouse'))

    has_inner = layout in (INNER_LAYOUT, LAYOUT) and any(is_simba(line.get('tradingCompany')) for line in lines)
    ref = inner_reference if has_inner else str
    ws.title = worksheet_name(field('tableName') or field('number'), '成品出货单')
    slots = detail_slots(lines)
    t = 7 + max(6, len(slots))
    extra_col = _layout(ws, t, has_inner, ref, detail_remarks, pickup)
    if layout == LAYOUT and (detail := selected_address(header)):
        handover_port = detail
        _put(ws.cell(1, extra_col + 3), ADDRESS_MARKER)
        ws.row_dimensions[t+1].height = min(409, 24 * wrapped_lines(detail, width=21))
    whole_remark = field('remark') if not has_notes else ''
    title = HUAXING_TITLE if detail_remarks and factory_id == 'huaxing' else field('shipper')
    if pickup and factory_id == 'huadeng':
        title = '华登（河源）玩具制品有限公司'
    # Merged cells do not auto-fit in Excel. Keep blank lines, including the last one.
    note = str(header.get('photoNote') or '').replace('\r\n', '\n').replace('\r', '\n')
    ws.row_dimensions[t+5].height = min(409, 24 + 16 * note.count('\n'))
    vessel = field('vessel')
    if field('voyage'):
        vessel += ' / ' + field('voyage')
    show_consolidation = include_consolidation(header)
    values = {
        'A1': title, 'A2': '成品出货单', 'A3': '发货商: ' + field('shipper'),
        'A4': '箱号 ：', 'C4': field('boxRange'), 'F4': '车牌:' + field('plate'),
        'G4': '柜重 :' + field('tareWeight'), 'H4': '运输公司：' + field('transportCompany'),
        'N4': '成交方式:' + field('tradeTerm'), 'Q4': '出货日期:',
        f'G{t}': '合计', f'A{t+1}': '交柜码头：', f'C{t+1}': handover_port,
        f'A{t+2}': 'SO号码：', f'C{t+2}': field('soNo'), f'E{t+2}': '订仓号：',
        f'F{t+2}': field('bookingNo'), f'H{t+2}': '柜号：', f'J{t+2}': field('containerNo'),
        f'P{t+2}': '封条号：', f'R{t+2}': field('sealNo'),
        f'A{t+3}': 'SI时间：', f'G{t+3}': '截关时间：', f'N{t+3}': 'ETD:', f'S{t+3}': 'ETA:',
        f'A{t+4}': '船名/航次', f'C{t+4}': vessel, f'A{t+5}': '装货要求：', f'C{t+5}': note,
        f'A{t+7}': '制表人:' + (field('shippingClerk') or field('preparer')),
        f'H{t+7}': '仓库负责人：' + field('warehouseManager'), f'R{t+7}': '制表日期:',
    }
    if show_consolidation:
        values[f'H{t+1}'] = '拼柜：'
        values[f'J{t+1}'] = field('consolidation')
    continuation = 0
    if pickup:
        head = pickup_head(origin_port, field('number') or field('truckHead'))
        values.update(F3=PICKUP_TITLE, I3='车头注明： ' + head, N3='车型：', O3=field('containerType'), R3='备注')
        ws[ref('I3')].alignment = Alignment(horizontal='left', vertical='center', shrink_to_fit=True)
        ws[ref('R3')].font = ws[ref('S3')].font = _d155_font(bold=True, color='FFFF0000')
        summary = whole_remark or pickup_note_text([str(line.get('cabinetRemark') or '').strip() for line in lines])
        continuation = write_pickup_summary(ws, summary, t+7, ref)
        if continuation:
            ws.page_setup.fitToHeight = 0
        _put(ws.cell(1, extra_col+1), True)
        _put(ws.cell(1, extra_col+2), field('truckHead'))
    else:
        values.update(G3='车头注明：' + (field('truckHead') or field('number')), L3='车型：', M3=field('containerType'))
    if not detail_remarks:
        values.update(R3='备注', S3=field('remark'))
    for key, value in values.items():
        _put(ws[ref(key)], value)
    _date(ws[ref('S4')], field('plannedShipDate'))
    _date(ws[ref(f'T{t+7}')], field('sheetDate'))
    for col, key in [('C','siDeadline'), ('H','customsCutoff'), ('O','etd'), ('T','eta')]:
        _date(ws[ref(f'{col}{t+3}')], field(key), time=True)
    _put(ws.cell(1, extra_col), layout)
    for col, name in enumerate(('手填CBM', '手填箱数', '玩具类别', '部门', '洋行'), extra_col):
        _put(ws.cell(5, col), name)
    for col, key in enumerate(EXTRA, extra_col):
        _put(ws.cell(2, col), company if not legacy and key in ('customer', 'tradingCompany') else field(key))
    for offset, (name, value) in enumerate((
        ('Payment terms', field('paymentTerms')), ('Port of Loading', origin_port),
        ('Port of Discharge', field('dischargePort')), ('End customer', (field('endCustomer') or field('customer')) if legacy else company),
        ('Customer PO number', field('poNo') or next((line.get('cartonMark') for line in lines if line.get('cartonMark')), '')),
        ('Container number', field('containerNo')),
    ), t+10+continuation):
        ws.merge_cells(f'A{offset}:D{offset}')
        ws.merge_cells(ref(f'E{offset}:M{offset}'))
        _put(ws[f'A{offset}'], name)
        _put(ws[f'E{offset}'], value)

    cache = {}
    sums = dict.fromkeys('HJKLMN', 0)
    def formula(coord, expr, result):
        coord = ref(coord)
        ws[coord] = '=' + ref(expr)
        if result is not None:
            cache[coord] = result

    for r, slot in enumerate(slots, 7):
        if slot is None:
            continue
        seq, line = slot
        source = line.get('source') if isinstance(line.get('source'), dict) else {}
        dims = line.get('cartonDimensions') or {}
        dims = dims if isinstance(dims, dict) else {}
        count = shipping_number(line.get('cartons'))
        qty = shipping_number(line.get('quantity'))
        pack = shipping_number(line.get('coefficient'))
        manual = manual_shipment_cbm(line)
        volume = shipment_line_cbm(line)
        rate = shipment_carton_volume(line)
        auto = (not line.get('cartonsEdited') and qty is not None and pack and pack > 0
                and count is not None and count == int(qty / pack + .5))
        customer = customer_for(line)
        if has_inner and is_simba(line.get('tradingCompany')):
            _put(ws[f'I{r}'], inner_pack(line))
        fields = {
            'A': seq, 'B': customer,
            'C': line.get('contract') or field('contractNo'),
            'D': line.get('cartonMark') or field('poNo') or field('cartonMark'),
            'E': line.get('filingCode'), 'F': line.get('declareCode'), 'G': line.get('description'),
            'H': qty, 'I': pack, 'J': count, 'K': shipping_number(line.get('pallet')),
            'L': shipping_number(line.get('grossWeight')), 'M': shipping_number(line.get('netWeight')), 'N': volume,
            'O': line.get('country') or source.get('country') or field('destinationCountry'),
            'P': shipping_number(dims.get('cartonLength')), 'Q': shipping_number(dims.get('cartonWidth')),
            'R': shipping_number(dims.get('cartonHeight')), 'S': shipping_number(line.get('grossPerCarton')),
            'T': shipping_number(line.get('netPerCarton')), 'U': rate, 'V': line.get('brand') or field('brandNote'),
        }
        if detail_remarks:
            fields['W'] = whole_remark or line.get('cabinetRemark')
        hidden = (manual is not None, not auto and count is not None, line.get('category'),
                  line.get('department'), line.get('tradingCompany') if legacy else customer)
        for col, value in enumerate(hidden, extra_col):
            _put(ws.cell(r, col), value)
        for c, value in fields.items():
            _put(ws[ref(f'{c}{r}')], value)
        for col in sums:
            sums[col] += fields[col] or 0
        for col in 'PQRSTUN':
            ws[ref(f'{col}{r}')].number_format = '0.00'
        if auto:
            formula(f'J{r}', f'IF(OR(H{r}="",I{r}="",I{r}<=0),"",ROUND(H{r}/I{r},0))', count)
        # Retain explicit totals when a source has a rounded unit weight.
        for col, unit in [('L', 'S'), ('M', 'T')]:
            # Excel rounds decimal midpoints differently from the legacy binary calculation.
            # Keep the stored row total if a spreadsheet recalculation would change it.
            expected = None
            if count is not None and fields[unit] is not None:
                product = Decimal(str(count)) * Decimal(str(fields[unit]))
                expected = int(product.to_integral_value(rounding=ROUND_HALF_UP))
            if fields[col] == expected:
                formula(f'{col}{r}', f'IF(OR(J{r}="",{unit}{r}=""),"",ROUND(J{r}*{unit}{r},0))', fields[col])
        if carton_cbm_from_dimensions(dims) is not None:
            formula(f'U{r}', f'IF(COUNT(P{r}:R{r})<3,"",P{r}*Q{r}*R{r}/1000000*{CUBIC_FEET_PER_CBM})', rate)
        if manual is None and (rate is not None or volume is None):
            formula(f'N{r}', cbm_formula(f'J{r}', f'U{r}'), volume)
    if detail_remarks:
        merge_detail_cells(ws, slots, shared_columns(has_inner), whole_remark)
    for col, amount in sums.items():
        formula(f'{col}{t}', f'SUM({col}7:{col}{t-1})', amount)
    ws[ref(f'N{t}')].number_format = '0.00'
    if detail_remarks:
        _style_d155_fields(ws, t, ref, pickup, continuation, show_consolidation)
    return save_with_formula_results(wb, ws, cache)
