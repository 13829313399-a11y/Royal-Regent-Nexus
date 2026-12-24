"""Lay out shipment details without adding artificial cargo to the source lines."""

import re
import unicodedata
from copy import copy
from itertools import groupby

from fastapi import HTTPException
from openpyxl.styles import Alignment
from openpyxl.utils import column_index_from_string, get_column_letter
from xlutils.filter import BaseFilter, XLRDReader, XLWTWriter, process

from app.services.shipping_schedule import inner_pack


PICKUP_TITLE = '客上车出货如下：'
ADDRESS_MARKER = '详细地址:'


def selected_address(header: dict) -> str:
    if header.get('useDetailedAddress') is True:
        return str(header.get('originPortDetail') or '').strip()
    return ''


def include_consolidation(header: dict) -> bool:
    """An explicit cancellation hides both cells without changing the saved value."""
    return header.get('includeConsolidation') is not False


def pickup_note_text(notes: list[str]) -> str:
    """Use detail sequence numbers, independent of spacers and the optional inner column."""
    if len(notes) == 1:
        return notes[0]
    blocks = []
    for note, group in groupby(enumerate(notes, 1), key=lambda pair: pair[1]):
        if not note:
            continue
        numbers = [number for number, _ in group]
        label = str(numbers[0]) if len(numbers) == 1 else f'{numbers[0]}-{numbers[-1]}'
        blocks.append(f'第{label}行：{note}')
    return '\n'.join(blocks)


def wrapped_lines(text, *, width=20):
    return sum(max(1, (sum(2 if unicodedata.east_asian_width(c) in 'WF' else 1 for c in part) + width - 1) // width)
               for part in str(text).split('\n'))


def write_pickup_summary(sheet, summary, footer_end, ref) -> int:
    """Write the visible pickup summary and return the number of continuation rows."""
    row = footer_end
    # A single Excel row cannot exceed 409 pt. Keep whole notes in the heading when possible.
    parts = summary.split('\n')
    height = 0
    cell = sheet[ref('S3')]
    for index, part in enumerate(parts):
        required = 20 * wrapped_lines(part)
        if height + required > 380:
            summary = '\n'.join([*parts[:index], '余下备注见表尾' if index else '详见表尾备注'])
            height += 20
            for note in parts[index:]:
                # Keep the continuation within the same printable width, including long CJK text.
                for offset in range(0, len(note), 56):
                    row += 1
                    sheet.merge_cells(f'A{row}:B{row}')
                    sheet.merge_cells(ref(f'C{row}:V{row}'))
                    if row == footer_end + 1:
                        put_literal(sheet[f'A{row}'], '备注（续）')
                        sheet[f'A{row}'].font = copy(cell.font)
                    detail = sheet[f'C{row}']
                    put_literal(detail, note[offset:offset + 56])
                    detail.font = copy(cell.font)
                    detail.alignment = Alignment(vertical='center', wrap_text=True)
                    sheet.row_dimensions[row].height = 22
            sheet.print_area = ref(f'A1:V{row}')
            break
        height += required
    put_literal(cell, summary)
    cell.alignment = Alignment(horizontal='left', vertical='center', wrap_text=True)
    sheet.row_dimensions[3].height = height
    return row - footer_end


def put_literal(cell, value):
    if value is None or value == '':
        return
    cell.value = value
    if isinstance(value, str):
        cell.data_type = 's'  # Imported and typed strings stay literal, including leading = and zeros.


def is_simba(company) -> bool:
    name = unicodedata.normalize('NFKC', str(company or '')).strip()
    return bool(re.match(r'^(?:仙霸|SIMBA)(?:$|[\s(/.,&\u3400-\u9fff-])', name, re.I))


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


def merge_detail_cells(ws, slots, columns: dict[str, str], whole_remark=False):
    # A spacer inside a group contributes to its physical height, never to its membership.
    details = [(r, slot[1]) for r, slot in enumerate(slots, 7) if slot is not None]
    for field, column in columns.items():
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
            if len(rows) > 1 and len({ws[f'{column}{r}'].value for r in rows}) == 1:
                ws.merge_cells(f'{column}{rows[0]}:{column}{rows[-1]}')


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
