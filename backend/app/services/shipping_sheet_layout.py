"""Lay out shipment details without adding artificial cargo to the source lines."""

import re
import unicodedata
from copy import copy
from itertools import groupby

from fastapi import HTTPException
from openpyxl.styles import Alignment, Border, Font
from openpyxl.utils import column_index_from_string, get_column_letter
from xlutils.filter import BaseFilter, XLRDReader, XLWTWriter, process

from app.services.shipping_schedule import inner_pack


PICKUP_TITLE = '客上车出货如下：'
ADDRESS_MARKER = '详细地址:'
SO_LIST_MARKER = 'unassigned-so-list'
SO_REFERENCE = '看右侧'
EXTRA_REMARK_HEADER = '备注2'


def remark_columns(has_inner: bool, extra_remark: bool, side_so: bool) -> dict[str, str]:
    """Physical columns for the current printed remarks and the non-printing SO."""
    first = 23 + int(has_inner)
    columns = {'remark': get_column_letter(first)}
    if extra_remark:
        columns['extraRemark'] = get_column_letter(first + 1)
    if side_so:
        columns['so'] = get_column_letter(first + 1 + int(extra_remark))
    return columns


def printed_remark(value):
    """Center the visible text, preserving internal spaces and explicit line breaks."""
    if not isinstance(value, str):
        return value
    lines = value.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    return '\n'.join(line.strip() for line in lines)


def format_remark_columns(ws, columns: dict[str, str], total: int) -> None:
    """Apply the same style to the printed notes before merging their detail cells."""
    font = Font(name='微软雅黑', charset=134, size=11, bold=True, color='FFFF0000')
    alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    for key in ('remark', 'extraRemark'):
        if key not in columns:
            continue
        for row in (5, *range(7, total)):
            cell = ws[f'{columns[key]}{row}']
            cell.font = font
            cell.alignment = alignment


def normalize_extra_remarks(header: dict, lines: list[dict]) -> None:
    """Keep cancelled text and merge keys out of newly saved history, including older draft resubmissions."""
    if header.get('includeExtraRemark') is True:
        for index, line in enumerate(lines, 1):
            if line.get('extraRemark') is not None and not isinstance(line['extraRemark'], str):
                raise HTTPException(422, f'第 {index} 行备注2请填写文字。')
        return
    for line in lines:
        line.pop('extraRemark', None)
        groups = line.get('sharedCells')
        if isinstance(groups, dict) and 'extraRemark' in groups:
            remaining = {key: value for key, value in groups.items() if key != 'extraRemark'}
            if remaining:
                line['sharedCells'] = remaining
            else:
                del line['sharedCells']


def vessel_voyage(vessel, voyage) -> str:
    name, trip = (str(value or '').strip() for value in (vessel, voyage))
    return '/'.join(filter(None, (name, trip)))


def put_vessel_voyage(sheet, address, total, extra, header):
    name, trip = (str(header.get(key) or '').strip() for key in ('vessel', 'voyage'))
    put_literal(sheet[address], vessel_voyage(name, trip))
    # A lone voyage or a slash within a field cannot be recovered from the printed value alone.
    if (trip and not name) or '/' in name or '/' in trip:
        put_literal(sheet.cell(total + 4, extra), name)
        put_literal(sheet.cell(total + 4, extra + 1), trip)


def so_numbers(values):
    """Compare SO references without changing their spelling, leading zeros or slashes."""
    unique = {}
    for value in values:
        for part in re.split(r'[\r\n,，;；、]+', str(value if value is not None else '')):
            number = part.strip()
            if number and number != SO_REFERENCE:
                unique.setdefault(number.casefold(), number)
    return list(unique.values())


def so_footer(numbers):
    return SO_REFERENCE if len(numbers) > 1 else next(iter(numbers), '')


def format_so_column(ws, column, total, unassigned=()):
    """Place the reference outside the printed grid. Never assign a header list to cargo rows."""
    ws.column_dimensions[column].width = 22
    ws.merge_cells(f'{column}5:{column}6')
    put_literal(ws[f'{column}5'], 'SO')
    if unassigned:
        put_literal(ws[f'{column}7'], '\n'.join(unassigned))
    font = Font(name='微软雅黑', size=10)
    for r in range(5, total):
        cell = ws[f'{column}{r}']
        cell.border = Border()
        cell.font = font
        cell.number_format = '@'
        multiline = '\n' in str(cell.value or '')
        cell.alignment = Alignment(horizontal='left', vertical='bottom' if r == 5 else 'center',
                                   wrap_text=multiline, shrink_to_fit=not multiline)
        if multiline:
            row = ws.row_dimensions[r]
            row.height = min(409, max(row.height or 0, 16 * wrapped_lines(cell.value, width=21)))


def selected_address(header: dict) -> str:
    if header.get('useDetailedAddress') is True:
        return str(header.get('originPortDetail') or '').strip()
    return ''


def include_consolidation(header: dict) -> bool:
    """An explicit cancellation hides both cells without changing the saved value."""
    return header.get('includeConsolidation') is not False


def wrapped_lines(text, *, width=20):
    return sum(max(1, (sum(2 if unicodedata.east_asian_width(c) in 'WF' else 1 for c in part) + width - 1) // width)
               for part in str(text).split('\n'))


def put_literal(cell, value):
    if value is None or value == '':
        return
    cell.value = value
    if isinstance(value, str):
        cell.data_type = 's'  # Imported and typed strings stay literal, including leading = and zeros.


def is_simba(company) -> bool:
    return str(company or '').strip() == '仙霸'


def inner_reference(template: str) -> str:
    """Translate only our own A1 references and formulas, never cell contents."""
    def shift(match):
        col = column_index_from_string(match[1])
        return get_column_letter(col + (col >= 9))

    return re.sub(r'\b([A-Z]{1,2})(?=[1-9]\d*\b)', shift, template)


def normalize_inner_packs(lines: list[dict], house_key: str) -> None:
    """Only an explicitly selected Simba detail may save pieces per inner carton."""
    for index, line in enumerate(lines, 1):
        value = line.pop('innerPack', None)
        line.pop('inner_pack', None)
        if value in (None, '') or not is_simba(line.get(house_key)):
            continue
        count = inner_pack({'innerPack': value})
        if count is None:
            raise HTTPException(422, f'第 {index} 行内装箱请填写每内箱只数（正整数），或留空。')
        line['innerPack'] = count


def worksheet_name(title: str, fallback: str) -> str:
    """Keep the printed title intact. Excel forbids e.g. the slash in an A/S company name on tabs."""
    return re.sub(r'[\\/*?:\[\]\x00-\x1f]', '_', title).strip(" '")[:31].rstrip(" '") or fallback


def detail_slots(lines: list[dict]) -> list:
    """A numbered cargo line or an empty worksheet row, in print order."""
    slots = []
    for number, line in enumerate(lines, 1):
        slots.append((number, line))
        if line.get('blankAfter') is True:
            slots.append(None)
    return slots


def _shared_ranges(details, field, value, whole_remark=False):
    def group_key(entry):
        if field == 'remark' and whole_remark:
            return 'whole'
        groups = entry[1].get('sharedCells')
        key = groups.get(field) if isinstance(groups, dict) else None
        return key if isinstance(key, str) and key.strip() else None

    for key, group in groupby(details, group_key):
        if key is None:
            continue
        rows = [r for r, _ in group]
        # Merging deletes all but the anchor. Never hide conflicting values from an older client.
        if len(rows) > 1 and len({value(r) for r in rows}) == 1:
            yield rows[0], rows[-1]


def show_so_column(lines, row_sos, numbers):
    # Casdon needs the visibility decision before allocating its hidden metadata columns.
    # Empty strings and missing values both become blank cells in put_literal.
    def value(i):
        return None if row_sos[i] == '' else row_sos[i]

    return len(numbers) > 1 or any(_shared_ranges(enumerate(lines), 'so', value))


def merge_detail_cells(ws, slots, columns: dict[str, str], whole_remark=False):
    # A spacer inside a group contributes to its physical height, never to its membership.
    details = [(r, slot[1]) for r, slot in enumerate(slots, 7) if slot is not None]
    for field, column in columns.items():
        def value(r, col=column):
            return ws[f'{col}{r}'].value

        for start, end in _shared_ranges(details, field, value, whole_remark):
            ws.merge_cells(f'{column}{start}:{column}{end}')


def center_xlsx_table(sheet, header_row: int, total_row: int, columns: int) -> None:
    """Center table contents while retaining each cell's other alignment settings."""
    for row in sheet.iter_rows(min_row=header_row, max_row=total_row, max_col=columns):
        for cell in row:
            if cell.value is None:
                continue
            alignment = cell.alignment
            if (alignment.horizontal, alignment.vertical, alignment.indent, alignment.relativeIndent) == ('center', 'center', 0, 0):
                continue
            centered = copy(alignment)
            centered.horizontal = centered.vertical = 'center'
            centered.indent = centered.relativeIndent = 0
            cell.alignment = centered


def copy_xls_with_space(book, insert_at: int, extra: int):
    """Move the template footer as xlutils copies it, keeping merged cells and row styles."""
    source = book.sheet_by_index(0)
    if source.nrows + extra > 65536:
        raise HTTPException(422, '明细和空白行超过 XLS 行数上限')

    class ShiftRows(BaseFilter):
        def target_row(self, row):
            return row + extra if self.rdsheet is source and row >= insert_at else row

        def row(self, rdrowx, wtrowx):
            self.next.row(rdrowx, self.target_row(wtrowx))

        def cell(self, rdrowx, rdcolx, wtrowx, wtcolx):
            self.next.cell(rdrowx, rdcolx, self.target_row(wtrowx), wtcolx)

    writer = XLWTWriter()
    process(XLRDReader(book, 'shipping.xls'), ShiftRows(), writer)
    return writer.output[0][1]
