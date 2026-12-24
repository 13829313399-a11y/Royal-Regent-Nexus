from io import BytesIO
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook

from app.services import file_open, shipping_supplement
from app.services.shipping_supplement import _line, compute_totals, render_supplement_xlsx


def test_supplement_line_math_and_totals():
    task = SimpleNamespace(container_type='1*40HQ', so_number='SZPM39654400', planned_ship_date='2026-06-16')
    line = _line({'product_code': '40624', 'product_name': 'PNP PUP TOTES', 'cartons': 1760,
                  'quantity': 5280, 'cbm': 24.64, 'gross_weight': 2604.8, 'customer_po': 'OE-1931976'},
                 {'contract_no': 'SE -1926407'}, task)
    assert line['size'] == '40HQ'
    assert line['ctns'] == 1760
    assert line['qty'] == 5280
    assert line['cbmPerCarton'] == 0.014
    assert line['cbm'] == 24.64
    assert line['gwPerCarton'] == 1.48
    assert line['gw'] == 2604.8
    totals = compute_totals([line])
    assert totals['ctns'] == 1760
    assert totals['qty'] == 5280
    assert totals['tare'] is None
    assert totals['vgm'] is None
    zero = _line({'cartons': 1, 'gross_weight': 0}, {}, task)
    assert zero['gw'] == 0 and zero['gwPerCarton'] == 0


@pytest.mark.parametrize(('render', 'cell'), [
    (render_supplement_xlsx, 'E20'), (shipping_supplement._render_generated, 'E19'),
])
@pytest.mark.parametrize(('receipt', 'manual', 'expected'), [
    ('', False, None), ('中国', False, 'CHINA'), ('盐田', True, '盐田'), ('=A1', True, '=A1'),
])
def test_place_of_receipt_preserves_manual_text_and_legacy_translation(render, cell, receipt, manual, expected):
    book = load_workbook(BytesIO(render({'header': {'receipt': receipt, 'receiptManual': manual}, 'lines': []})))
    try:
        assert book.active[cell].value == expected
        assert book.active[cell].data_type != 'f'
    finally:
        book.close()


def test_supplement_export_is_xlsx():
    header = {
        'to': 'PLAYMATE', 'from': 'ROYAL REGENT', 'subject': 'SHIPMENT ADVICE', 'ref': '',
        'date': '2026-06-16', 'customerMarket': 'PLAYMATES-USA', 'vessel': 'MOL COURAGE/0067E',
        'portOfLoading': 'YANTIAN', 'portOfDischarge': 'USA', 'etd': '2026-06-21',
        'invoice': 'RPM00076', 'origin': 'CHINA', 'receipt': '',
    }
    task = SimpleNamespace(container_type='40HQ', so_number='SZPM39654400', planned_ship_date='2026-06-16')
    line = _line({'product_code': '40624', 'product_name': 'PNP PUP TOTES', 'cartons': 1760,
                  'quantity': 5280, 'cbm': 24.64, 'gross_weight': 2604.8}, {'contract_no': 'SE-1926407'}, task)
    content = render_supplement_xlsx({'header': header, 'lines': [line]})
    assert shipping_supplement.advice_filename(header, [line]) == 'PLAYMATES-USA-SZPM39654400.xlsx'
    assert content[:2] == b'PK'
    assert len(content) > 4000


@pytest.mark.parametrize('customer', [
    '彩星', '彩星玩具', '彩星玩具有限公司', 'playmates', 'PLAYMATES（彩星玩具）', 'PLAYMATES / USA',
])
def test_advice_name_normalizes_customer_and_market_and_deduplicates_bookings(customer):
    header = {'customerMarket': customer, 'portOfDischarge': '美国', 'transportCompany': 'HMM',
              'vessel': 'ONE HONOLULU', 'bookingNo': 'old'}
    lines = [{'booking': 'SZPM39654400'}, {'booking': ' szpm39654400 '}, {'booking': '00042'}]
    assert shipping_supplement.advice_filename(header, lines) == 'PLAYMATES-USA-SZPM39654400_00042.xlsx'


def test_advice_name_prefers_explicit_booking_only_for_unedited_source_so():
    header = {'customerMarket': 'PLAYMATES', 'portOfDischarge': 'U.S.A.',
              'bookingNo': 'SZPM39654400', 'sourceSoNo': 'DK-SO'}
    lines = [{'booking': 'DK-SO'}, {'booking': 'SZPM39654400'}, {'booking': '00012'}]
    assert shipping_supplement.advice_filename(header, lines) == 'PLAYMATES-USA-SZPM39654400_00012.xlsx'
    assert lines[0]['booking'] == 'DK-SO'
    assert shipping_supplement.advice_filename(header, [{'booking': 'NEW'}]) == 'PLAYMATES-USA-NEW.xlsx'


def test_advice_name_uses_discharge_port_and_never_assumes_template_recipient_is_customer():
    header = {'customerMarket': 'USA', 'portOfDischarge': '美国', 'to': 'PLAYMATE', 'bookingNo': '00042'}
    assert not shipping_supplement.advice_filename(header, [])
    assert shipping_supplement.advice_filename({**header, 'brandName': '彩星'}, []) == 'PLAYMATES-USA-00042.xlsx'
    other = {**header, 'customerMarket': 'ROSS', 'portOfDischarge': 'Long Beach', 'country': '美国'}
    assert shipping_supplement.advice_filename(other, []) == 'ROSS-LONG BEACH-00042.xlsx'
    assert shipping_supplement.advice_filename(other, [{'booking': 'AB/12'}]) == 'ROSS-LONG BEACH-AB_12.xlsx'
    assert not shipping_supplement.advice_filename({**other, 'bookingNo': ''}, [])
    assert not shipping_supplement.advice_filename({**other, 'customerMarket': '客' * 100}, [])


@pytest.mark.parametrize(('render', 'heading', 'start', 'columns', 'po_column'), [
    (render_supplement_xlsx, 22, 24, ('C', 'E', 'F', 'N'), 'J'),
    (shipping_supplement._render_generated, 21, 22, ('C', 'D', 'E', 'M'), 'I'),
])
def test_supplement_merges_matching_shipment_fields_without_crossing_cabinets_or_gaps(render, heading, start, columns, po_column):
    shared = {'containerNo': 'CAT1', 'sealNo': '001', 'size': '40HQ', 'booking': '00042'}
    lines = [
        {**shared, 'itemNo': 'A01'},
        {**shared, 'itemNo': 'A02', 'containerNo': 'cat 1'},
        {**shared, 'itemNo': 'A03', 'sealNo': '002', 'booking': '00043', 'po': '=1+2', 'blankAfter': True},
        {**shared, 'itemNo': 'A04'},
        {**shared, 'itemNo': 'B01', 'containerNo': 'CAT2'},
        {**shared, 'itemNo': 'U01', 'containerNo': ''},
        {**shared, 'itemNo': 'U02', 'containerNo': ''},
    ]
    book = load_workbook(BytesIO(render({'lines': lines})))
    sheet = book.active
    container, seal, size, booking = columns
    detail_merges = {str(area) for area in sheet.merged_cells.ranges
                     if start <= area.min_row < start + 8 and area.min_col == area.max_col
                     and area.min_col in {sheet[f'{column}{start}'].column for column in columns}}
    assert detail_merges == {
        f'{container}{start}:{container}{start + 2}', f'{seal}{start}:{seal}{start + 1}',
        f'{size}{start}:{size}{start + 2}', f'{booking}{start}:{booking}{start + 1}',
    }
    assert [sheet[f'{column}{start}'].value for column in columns] == ['CAT1', '001', '40HQ', '00042']
    for column in columns:
        for row in (heading, start, start + 5):
            cell = sheet[f'{column}{row}']
            assert cell.fill.patternType is None
            assert cell.font.color.rgb == 'FF000000'
            assert cell.alignment.horizontal == cell.alignment.vertical == 'center'
            for side in (cell.border.top, cell.border.bottom, cell.border.left, cell.border.right):
                assert side.style == 'thin' and side.color.rgb == 'FFD0FAE5'
        merged = sheet[f'{column}{start + 1}']
        assert merged.border.left.style == merged.border.right.style == 'thin'
        assert merged.border.left.color.rgb == merged.border.right.color.rgb == 'FFD0FAE5'
    assert sheet[f'{seal}{start + 2}'].value == '002'
    assert sheet[f'{booking}{start + 2}'].value == '00043'
    po = sheet[f'{po_column}{start + 2}']
    assert po.value == '=1+2' and po.data_type == 's'
    assert all(cell.value is None for cell in sheet[start + 3])
    assert sheet[f'{container}{start + 5}'].value == 'CAT2'
    book.close()


@pytest.mark.parametrize(('render', 'row', 'tare_col', 'vgm_col', 'bottom'), [
    (render_supplement_xlsx, 24, 'S', 'T', 30),
    (shipping_supplement._render_generated, 22, 'R', 'S', 25),
])
def test_supplement_merges_and_calculates_one_carrier_tare_per_container(render, row, tare_col, vgm_col, bottom):
    lines = [
        {'containerNo': 'CAT1', 'itemNo': 'A01', 'gw': 2604.8, 'tare': 3700},
        {'containerNo': 'cat 1', 'itemNo': 'A02', 'gw': '3738.94', 'tare': 3700},
        {'containerNo': 'CAT2', 'itemNo': 'B01', 'gw': 100},
    ]
    header = {'containerTares': {'CAT2': 3400}}
    assert compute_totals(lines, header)['tare'] == 7100
    assert compute_totals(lines, header)['vgm'] == 13543.74
    content = render({'header': header, 'lines': lines})
    workbook = load_workbook(BytesIO(content))
    sheet = workbook.active
    assert {f'{tare_col}{row}:{tare_col}{row+1}', f'{vgm_col}{row}:{vgm_col}{row+1}'} <= {
        str(area) for area in sheet.merged_cells.ranges
    }
    assert sheet[f'{tare_col}{row}'].fill.fgColor.rgb.endswith('92D050')
    assert sheet[f'{tare_col}{row}'].font.color.rgb.endswith('FF0000')
    assert sheet[f'{tare_col}{row}'].value == 3700
    assert sheet[f'{vgm_col}{row}'].data_type == 'f'
    assert sheet[f'{vgm_col}{bottom}'].value is None
    workbook.close()

    cached = load_workbook(BytesIO(content), data_only=True)
    assert cached.active[f'{vgm_col}{row}'].value == 10043.74
    assert cached.active[f'{vgm_col}{row+2}'].value == 3500
    assert cached.active[f'{tare_col}{bottom}'].value == 7100
    cached.close()


def test_incomplete_tare_and_gross_are_left_pending():
    lines = [{'containerNo': 'CAT1', 'gw': 200, 'tare': 3700}, {'containerNo': 'CAT1', 'gw': 150, 'tare': 3400}]
    assert compute_totals(lines)['tare'] is None
    header = {'containerTares': {'CAT1': 3700}}
    lines[1]['gw'] = None
    assert compute_totals(lines, header)['vgm'] is None
    workbook = load_workbook(BytesIO(render_supplement_xlsx({'header': header, 'lines': lines})), data_only=True)
    assert workbook.active['S24'].value == 3700
    assert workbook.active['T24'].value is None
    workbook.close()


def test_supplement_rounds_the_full_decimal_sum_before_display():
    header = {'containerTares': {'': 2347}}
    lines = [{'gw': 13.78}, {'gw': 433.875}]
    content = render_supplement_xlsx({'header': header, 'lines': lines})
    workbook = load_workbook(BytesIO(content), data_only=True)
    assert workbook.active['T24'].value == 2794.66
    workbook.close()


def test_supplement_merges_later_runs_and_does_not_total_unassigned_cargo():
    lines = [
        {'containerNo': 'CAT1', 'gw': 10},
        {'containerNo': 'CAT2', 'gw': 20},
        {'containerNo': 'CAT1', 'gw': 30},
        {'containerNo': 'CAT1', 'gw': 40},
        {'containerNo': '', 'gw': 50, 'tare': 3000},
    ]
    header = {'containerTares': {'CAT1': 3700, 'CAT2': 3400, '': 3000}}
    assert compute_totals(lines, header)['tare'] is None
    assert compute_totals(lines, header)['vgm'] is None
    content = render_supplement_xlsx({'header': header, 'lines': lines})
    workbook = load_workbook(BytesIO(content), data_only=True)
    sheet = workbook.active
    assert {'S26:S27', 'T26:T27'} <= {str(area) for area in sheet.merged_cells.ranges}
    assert (sheet['T24'].value, sheet['T25'].value) == (3780, 3420)
    assert all(sheet[cell].value is None for cell in ('S26', 'T26', 'S28', 'T28', 'S30'))
    workbook.close()


def test_supplement_keeps_an_editable_formula_for_many_interleaved_rows():
    lines = [{'containerNo': key, 'gw': 0.5, 'blankAfter': True}
             for _ in range(140) for key in ('CAT1', 'CAT2')]
    header = {'containerTares': {'CAT1': 3700, 'CAT2': 3400}}
    content = shipping_supplement._render_generated({'header': header, 'lines': lines})
    workbook = load_workbook(BytesIO(content))
    assert workbook.active.column_dimensions['T'].hidden
    assert 'SUMIF' in workbook.active['S22'].value
    assert len(workbook.active['S22'].value) < 256
    workbook.close()
    cached = load_workbook(BytesIO(content), data_only=True)
    assert cached.active['S22'].value == 3770
    assert cached.active['S24'].value == 3470
    cached.close()
    preview = file_open.workbook_preview('supplement.xlsx', content, max_rows=32)
    assert preview[0]['totalColumns'] == 19
    assert any('3,770.00' in cells for cells in preview[0]['rows'])
