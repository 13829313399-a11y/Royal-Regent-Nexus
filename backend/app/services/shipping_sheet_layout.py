"""Lay out shipment details without adding artificial cargo to the source lines."""

from fastapi import HTTPException
from xlutils.filter import BaseFilter, XLRDReader, XLWTWriter, process


def detail_slots(lines: list[dict]) -> list:
    """A numbered cargo line or an empty worksheet row, in print order."""
    slots = []
    for number, line in enumerate(lines, 1):
        slots.append((number, line))
        if line.get('blankAfter') is True:
            slots.append(None)
    return slots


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
