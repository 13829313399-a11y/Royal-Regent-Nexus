from io import BytesIO
from zipfile import ZipFile

import openpyxl
import pytest

from app.api import customer_order as api
from app.services.huadeng_order_legacy.casdon_po_parser import CasdonPOParser, confirmed_outer_pack, has_pack_note
from app.services import customer_order_unified as unified
from test_customer_order_goliath_compact import pdf_page
from test_customer_order_casdon_workbook import fixture, content


def source(notes='Pack Size: 6\nTotal Cartons: 200'):
    return '\n'.join(['Purchase Order No: 0000012345', 'Your Reference UK',
        'Order Date 04/12/2026', 'Shipment Date 05/04/2027',
        '1 45670 Toy Cook Set 95030095 1200 Each 3.50 4200.00', notes,
        '2 45671 Toy Play Set 95030095 30000 Each 0.60 18000.00',
        'Size pack: 10', 'Total Cartons: 3000', 'Packing Breakdown detail:',
        '#45672 Blue x 2', '#45673 Green x 3',
        '3 45671: AW26 version 0 0.00 0.00', 'Pack Size: 999',
        'Deliver To', 'Total Cartons: 999'])


def parameters(notes='Pack Size: 6\nTotal Cartons: 200', existing_quantity=None):
    book = fixture()
    sheet = book['ITEM表']
    sheet['H4'] = '45670'
    sheet['L4'] = 100  # A different old packaging value must not win.
    if existing_quantity is not None:
        for column in ('D', 'E', 'F'):
            sheet[f'{column}4'] = '0000012345'
        sheet['K4'] = existing_quantity
    return dict(customer_code='casdon', factory_id='huadeng', received_date='2026-12-05',
        schedule_file_name='casdon.xlsx', schedule_content=content(book),
        po_files=[('po.pdf', pdf_page([(30, 40+i*16, line) for i,line in enumerate(source(notes).splitlines())]))])


def test_pack_lines_are_not_product_names_or_additional_items():
    lines = CasdonPOParser()._parse_lines(source())
    assert len(lines) == 2
    assert [confirmed_outer_pack(v.to_dict()) for v in lines] == [6, 10]
    assert [v.description_en for v in lines] == ['Toy Cook Set', 'Toy Play Set']
    assert lines[1].total_cartons == 3000  # Unnumbered footer notes cannot leak back.


@pytest.mark.parametrize('boundary', ['Supplier: Packaging Co.', 'on behalf of the supplier', 'TOTAL NET USD 22200.00'])
def test_unrelated_footer_pack_does_not_attach_to_previous_product(boundary):
    lines = CasdonPOParser()._parse_lines(source(f'{boundary}\nPack Size: 6\nTotal Cartons: 200'))
    assert lines[0].description_en == 'Toy Cook Set'
    assert not has_pack_note(lines[0].to_dict())
    assert confirmed_outer_pack(lines[1].to_dict()) == 10


def test_first_import_without_matching_history_uses_reconciled_pdf_pack():
    args = parameters()
    preview = unified.create_unified_customer_preview(**args)
    assert [(r['units_per_carton'], r['carton_count']) for r in preview['rows']] == [('6', '200'), ('10', '3000')]
    output,_,_ = unified.export_unified_customer_schedule(**args)
    book = openpyxl.load_workbook(BytesIO(output))
    sheet = book['ITEM表']
    rows = [cell.row for cell in sheet['E'] if cell.value == '0000012345']
    assert [(sheet.cell(row, 11).value, sheet.cell(row, 12).value) for row in rows] == [(1200, 6), (30000, 10)]


@pytest.mark.parametrize('notes', ['Pack Size: 6', 'Total Cartons: 200',
    'Pack Size: TBD', 'Pack Size: TBD\nPack Size: 6\nTotal Cartons: 200',
    'Pack Size: 6\nTotal Cartons: 400', 'Pack Size: 0\nTotal Cartons: 200',
    'Pack Size: 6\nPack Size: 12\nTotal Cartons: 100'])
def test_ambiguous_pack_stays_blank_despite_history(notes):
    preview = unified.create_unified_customer_preview(**parameters(notes))
    row = preview['rows'][0]
    assert row['units_per_carton'] == row['carton_count'] == ''
    assert row['product_name_en'] == 'Toy Cook Set'
    assert any(i['code'] == 'casdon_pack_unresolved' for i in row['issues'])
    assert preview['summary']['blocked'] == 0


@pytest.mark.parametrize('existing_quantity', [1200, 1300])
def test_repeat_or_quantity_conflict_download_preserves_workbook_and_both_recognized_rows(existing_quantity):
    args = parameters(existing_quantity=existing_quantity)
    output, _, resolved = api._export_mapped_customer_schedule(**args)
    assert resolved['_generation_fallback']
    assert resolved['generation_notice']['mode'] == 'pending'
    workbook = openpyxl.load_workbook(BytesIO(output))
    assert workbook['本次识别结果'].max_row == 3
    # All original sheet XML, comments and relations survive the review export.
    changed_parts = {'[Content_Types].xml', 'xl/workbook.xml', 'xl/_rels/workbook.xml.rels'}
    with ZipFile(BytesIO(args['schedule_content'])) as original, ZipFile(BytesIO(output)) as review:
        for part in original.namelist():
            if part not in changed_parts:
                assert original.read(part) == review.read(part), part
