"""Excel formulas with a cached value for readers that do not recalculate BIFF8."""

import struct
from copy import copy
from dataclasses import dataclass

import xlwt
from xlwt.Cell import FormulaCell
from xlwt.UnicodeUtils import upack2


class CachedFormulaCell(FormulaCell):
    """BIFF8 cached result: previews match the snapshot; Excel still recalculates edits."""
    def __init__(self, row, col, style, formula, value):
        super().__init__(row, col, style, formula, calc_flags=3)
        self.value = value

    def get_biff_data(self):
        record = super().get_biff_data()
        if isinstance(self.value, (int, float)):
            return record[:10] + struct.pack('<d', self.value) + record[18:]
        if self.value == '':
            return record
        payload = upack2(str(self.value))
        return (record[:10] + b'\x00\x00\x00\x00\x00\x00\xff\xff' + record[18:]
                + struct.pack('<HH', 0x0207, len(payload)) + payload)


@dataclass(frozen=True)
class XlsFormula:
    expression: str
    value: float | None
    number_format: str | None = None


def write_xls_value(book, sheet, row, col, value, style):
    if isinstance(value, XlsFormula):
        if value.number_format:
            style = copy(style)
            style.num_format_str = value.number_format
        formula = xlwt.Formula(value.expression)
        cell = CachedFormulaCell(row, col, book.add_style(style), formula, value.value if value.value is not None else '')
        sheet.row(row).insert_cell(col, cell)
    else:
        sheet.write(row, col, value if value is not None else '', style)
