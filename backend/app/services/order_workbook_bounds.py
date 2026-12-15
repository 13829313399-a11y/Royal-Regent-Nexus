"""Bounded range discovery for read-only XLSX sheets without optional dimensions."""
from xml.etree.ElementTree import iterparse

from fastapi import HTTPException
from openpyxl.utils.cell import coordinate_from_string, column_index_from_string


def worksheet_bounds(book, sheet, row_limit, column_limit, message, status=422):
    rows, columns = sheet.max_row, sheet.max_column
    if rows is None or columns is None:
        rows = columns = 0
        # Inspect stored coordinates instead of expanding sparse rows into millions
        # of empty cells. Callers already bound compressed and expanded file size.
        current_row = current_column = 0
        with book._archive.open(sheet._worksheet_path) as source:
            for event, element in iterparse(source, events=('start', 'end')):
                if event == 'end':
                    element.clear()
                    continue
                if element.tag == '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}row':
                    current_row = int(element.get('r', current_row + 1))
                    current_column = 0
                    rows = max(rows, current_row)
                elif element.tag == '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}c':
                    reference = element.get('r')
                    if reference:
                        column, row = coordinate_from_string(reference)
                        current_column = column_index_from_string(column)
                    else:
                        row = current_row
                        current_column += 1
                    rows = max(rows, row)
                    columns = max(columns, current_column)
                if rows > row_limit or columns > column_limit:
                    raise HTTPException(status, message)
    if rows > row_limit or columns > column_limit:
        raise HTTPException(status, message)
    return rows, columns


def worksheet_value_width(book, sheet, row_limit, column_limit, message, *, values_only_bounds=False):
    """Bound a schedule's real columns without expanding distant formatting.

    History can ignore style-only trailing rows. Inspect every stored cell even when dimension
    metadata understates the range; formulas count even without cached results.
    This is a read-only projection and never edits the uploaded workbook.
    """
    from lxml import etree

    if sum(info.file_size for info in book._archive.infolist()) > 200 * 1024**2:
        raise HTTPException(422, '排期解压后超过 200MB 限制')
    rows, columns = (0 if values_only_bounds else sheet.max_row or 0), 0
    if rows > row_limit:
        raise HTTPException(422, message)
    ns = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    current_row = current_column = 0
    with book._archive.open(sheet._worksheet_path) as source:
        parser = etree.iterparse(source, events=('start', 'end'),
                                 resolve_entities=False, no_network=True)
        for event, element in parser:
            if event == 'start' and element.tag == ns + 'row':
                current_row = int(element.get('r', current_row + 1))
                current_column = 0
                if not values_only_bounds:
                    rows = max(rows, current_row)
                if not 1 <= current_row <= (1048576 if values_only_bounds else row_limit):
                    raise HTTPException(422, message)
            elif event == 'end' and element.tag == ns + 'c':
                reference = element.get('r')
                if reference:
                    column, row = coordinate_from_string(reference)
                    current_column = column_index_from_string(column)
                else:
                    row = current_row
                    current_column += 1
                if not 1 <= row <= (1048576 if values_only_bounds else row_limit) or not 1 <= current_column <= 16384:
                    raise HTTPException(422, message)
                if not values_only_bounds:
                    rows = max(rows, row)
                meaningful = element.find(ns + 'f') is not None or any(
                    node.text not in (None, '') for node in element.iter()
                    if node.tag in {ns + 'v', ns + 't'})
                if meaningful:
                    rows = max(rows, current_row, row)
                    if rows > row_limit:
                        raise HTTPException(422, message)
                    columns = max(columns, current_column)
                    if columns > column_limit:
                        raise HTTPException(422, message)
                element.clear()
            elif event == 'end' and element.tag == ns + 'row':
                element.clear()
                while element.getprevious() is not None:
                    del element.getparent()[0]
        if parser.root.getroottree().docinfo.doctype:
            raise HTTPException(422, '排期 XML 不支持外部声明')
    return rows, columns
