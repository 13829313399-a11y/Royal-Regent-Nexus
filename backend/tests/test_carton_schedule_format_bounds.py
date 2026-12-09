"""Distant formatting is not demand; distant values/formulas must not be lost."""
import asyncio
from io import BytesIO
from zipfile import ZipFile

import openpyxl
import pytest
from fastapi import HTTPException
from lxml import etree
from openpyxl.styles import PatternFill

from app.services.carton_procurement_imports import _parse_weekly
from app.services.customer_order_carton_schedule import parse_business_schedule
from app.services.customer_order_jobs import run_order_job
from test_carton_item_schedule import workbook, source_row


def changed_book(*, value=None, coordinate='XFD4', dimension='keep'):
    book = openpyxl.load_workbook(BytesIO(workbook([source_row()])))
    sheet = book['子弹枪ITEM表']
    sheet[coordinate] = value
    sheet[coordinate].fill = PatternFill('solid', fgColor='00FF00')
    stream = BytesIO(); book.save(stream)
    if dimension == 'keep':
        return stream.getvalue()
    output = BytesIO()
    with ZipFile(stream) as source, ZipFile(output, 'w') as target:
        for part in source.infolist():
            raw = source.read(part.filename)
            if part.filename.startswith('xl/worksheets/') and part.filename.endswith('.xml'):
                tree = etree.fromstring(raw)
                for node in tree.findall('{*}dimension'):
                    if dimension is None:
                        tree.remove(node)
                    else:
                        node.set('ref', dimension)
                raw = etree.tostring(tree)
            target.writestr(part, raw)
    return output.getvalue()


@pytest.mark.parametrize('dimension', ['keep', None, 'A1:A1'])
def test_far_formatting_and_inaccurate_dimensions_preserve_all_source_rows(dimension):
    source = changed_book(dimension=dimension)
    expected = _parse_weekly('normal.xlsx', workbook([source_row()]))
    actual = _parse_weekly('formatted.xlsx', source)
    assert actual == expected
    assert actual['rows'][0]['source_row'] == 4
    assert actual['rows'][0]['quantity'] == 360


@pytest.mark.parametrize('value', ['远端真实备注', 0, False, '=1', '=IF(1,"","")'])
@pytest.mark.parametrize('dimension', ['keep', None, 'A1:A1'])
def test_far_business_cells_and_uncached_formulas_still_reject(value, dimension):
    with pytest.raises(HTTPException) as error:
        _parse_weekly('source.xlsx', changed_book(value=value, coordinate='IW4', dimension=dimension))
    assert error.value.status_code == 422
    assert '256' in error.value.detail


def test_row_limit_is_unchanged_even_for_style_only_rows():
    with pytest.raises(HTTPException) as error:
        _parse_weekly('source.xlsx', changed_book(coordinate='A5001'))
    assert '5000' in error.value.detail


def test_worker_keeps_actionable_limit_error_instead_of_generic_failure():
    with pytest.raises(HTTPException) as error:
        asyncio.run(run_order_job(parse_business_schedule, 'source.xlsx', changed_book(value='保留')))
    assert error.value.status_code == 422
    assert '256' in error.value.detail and '子弹枪ITEM表' in error.value.detail


def test_worker_reads_formatted_schedule_without_mutating_original():
    source = changed_book()
    actual = asyncio.run(run_order_job(parse_business_schedule, 'source.xlsx', source))
    assert actual['rows'][0]['quantity'] == 360
    book = openpyxl.load_workbook(BytesIO(source))
    assert book['子弹枪ITEM表']['XFD4'].fill.fgColor.rgb == '0000FF00'
