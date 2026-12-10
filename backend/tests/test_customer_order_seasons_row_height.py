"""Huaxing Seasons reservation rows use the business workbook's fixed height."""

from app.services import customer_order_seasons_layout as layout
from test_spin_seasons_feedback import book, roundtrip, row


def test_new_reservation_height_is_fixed_across_the_three_exported_sheets():
    workbook = book()
    existing_heights = {}
    for offset, name in enumerate(layout.SHEETS):
        sheet = workbook[name]
        existing = layout.markers(sheet)['预备单'] + 1
        ref, po, sku, quantity = layout.columns(sheet)
        sheet.cell(existing, ref, 'QF90000002')
        sheet.cell(existing, po, 'QF90000002')
        sheet.cell(existing, sku, 'W90002')
        sheet.cell(existing, quantity, 40)
        existing_heights[name] = 31 + offset
        sheet.row_dimensions[existing].height = existing_heights[name]

    long_name = 'LONG DESCRIPTION ' * 15 + 'END'
    reservation = row(qf=True)
    reservation['product_name_en'] = long_name
    formal = row()
    formal.update(product_name_en=long_name, _seasons_explicit_qf=False)

    layout.export_rows(workbook, [reservation, formal])
    reopened = roundtrip(workbook)
    item_entries = {entry['po']: entry['cell'].row for entry in layout.entries(reopened['ITEM表'])}
    new_item = item_entries[reservation['po_no']]
    assert reopened['ITEM表'].cell(new_item, 10).value == long_name
    for name in layout.SHEETS:
        sheet = reopened[name]
        entries = {entry['po']: entry['cell'].row for entry in layout.entries(sheet)}
        new = entries[reservation['po_no']]
        assert sheet.row_dimensions[new].height == 25
        assert sheet.row_dimensions[new].customHeight
        assert sheet.row_dimensions[entries['QF90000002']].height == existing_heights[name]
        assert sheet.row_dimensions[entries[formal['po_no']]].height > 25
        name_cell = sheet.cell(new, 10 if name == 'ITEM表' else 9)
        assert name_cell.alignment.wrap_text
        if name != 'ITEM表':
            assert f"'ITEM表'!J{new_item}" in name_cell.value
