"""Existing PO budgets are separate from newly allocated production references."""
from copy import deepcopy
from io import BytesIO

import openpyxl
import pytest

from app.services import customer_order_unified as service
from app.services.huaxing_order_legacy.edu_schedule import normalize_edu_po
from app.services.huaxing_order_legacy import edu_grouped_export as grouped
from test_customer_order_edu_grouped_export import template, reserve, find_row
from test_edu_order_identity import po_bytes, preview_args
from test_customer_order_edu_ledger_compat import db, engine, edu_preview, seed_legacy, save


@pytest.mark.parametrize('raw,expected', [
    ('扣数PO#001234567', '001234567'), ('从po#225403834扣', '225403834'),
    ('从PO#226403082扣888套,余24套', '226403082'), (226401283, '226401283'),
    ('PO#P1', 'P1'), ('PO-001', 'PO-001'),
    ('PO#111 与 PO#222', 'PO#111 与 PO#222'), ('供参考 123456', '供参考 123456'),
])
def test_po_number_extraction_preserves_identity_and_multiple_references(raw, expected):
    assert normalize_edu_po(raw) == expected


def actual_shape_args(product='F12-BL201-C2010000', stock_product=None, po='225403834', quantity=360):
    wb = template()
    reserve(wb, 6, product=stock_product or product, reference='EDUHX00033', po=po, quantity='=3000-504-360-360-552')
    reserve(wb, 8, product=product, reference='EDUHX00034', po='UNRELATED', quantity=999)
    return preview_args(po_bytes(['NEW-CONTRACT'], products=[product], quantities=[quantity], pos=['从PO#'+po+'扣']), wb)


def test_existing_stock_deducted_no_new_green_row_and_reexport_is_idempotent():
    args = actual_shape_args()
    preview = service.create_unified_customer_preview(**args)
    row = preview['rows'][0]
    assert row['po_no'] == '225403834' and row['edu_reservation_row'] == '6'
    assert row['reference_no'] == 'EDUHX00033-1'
    assert row['production_no'] == '12810117'
    assert row['standard'] == '法国'
    output, _, _ = service.export_unified_customer_schedule(**args)
    book = openpyxl.load_workbook(BytesIO(output)); item = book['ITEM表']
    r = find_row(item, 'EDUHX00033')
    assert item.cell(r, 11).value == '=3000-504-360-360-552-360'
    assert item.cell(r-1, 6).value == '225403834'
    assert item.cell(r-1, 12).value == '1/16'
    assert item.cell(r-1, 13).value == f'=K{r-1}/16'
    assert item.cell(find_row(item, 'EDUHX00034'), 11).value == 999
    assert sum(grouped.is_reservation_row(item, r) for r in range(4, item.max_row+1)) == 2
    second, _, _ = service.export_unified_customer_schedule(**{**args, 'schedule_content': output})
    again = openpyxl.load_workbook(BytesIO(second))['ITEM表']
    assert again.cell(find_row(again, 'EDUHX00033'), 11).value == item.cell(r, 11).value
    assert again.max_row == item.max_row


def test_confirmed_mk050_family_groups_at_same_po_stock_without_truncating_sku():
    args = actual_shape_args(product='F12-MK050-C3010025', stock_product='F12-MK050-C3010000', po='226401283', quantity=240)
    output, _, preview = service.export_unified_customer_schedule(**args)
    item = openpyxl.load_workbook(BytesIO(output))['ITEM表']
    r = find_row(item, 'EDUHX00033')
    assert item.cell(r-1, 8).value == 'F12-MK050-C3010025'
    assert item.cell(r, 8).value == 'F12-MK050-C3010000'
    assert item.cell(r, 11).value.endswith('-240')
    assert preview['rows'][0]['edu_reservation_row'] == '6'


def test_other_color_suffix_does_not_share_stock_even_when_po_matches():
    args = actual_shape_args(product='F12-BN328-C0080023', stock_product='F12-BN328-C0080017')
    output, _, preview = service.export_unified_customer_schedule(**args)
    item = openpyxl.load_workbook(BytesIO(output))['ITEM表']
    assert preview['rows'][0]['edu_reservation_row'] == ''
    assert item.cell(find_row(item, 'EDUHX00033'), 11).value == '=3000-504-360-360-552'


def test_duplicate_same_po_stock_is_not_arbitrarily_deducted_or_recreated():
    wb = template()
    for r in (6,8):
        reserve(wb, r, product='F12-ZZ901-C9010000', po='123456', reference='EDUHX000'+str(r), quantity=500)
    args = preview_args(po_bytes(['C'], products=['F12-ZZ901-C9010000'], quantities=[100], pos=['PO#123456']), wb)
    output, _, preview = service.export_unified_customer_schedule(**args)
    row = preview['rows'][0]
    assert row['_edu_skip_reservation'] and not row['edu_reservation_row']
    item = openpyxl.load_workbook(BytesIO(output))['ITEM表']
    assert [item.cell(r,11).value for r in range(4,item.max_row+1) if grouped.is_reservation_row(item,r)] == [500,500]
    assert 'PO订单' not in openpyxl.load_workbook(BytesIO(output)).sheetnames


def test_child_sequence_scans_history_and_batch_without_replacing_original_budget():
    wb = template()
    reserve(wb, 6, product='F12-MK050-C3010000', po='123456', reference='EDUHX00033', quantity=1000)
    wb['ITEM表']['E24'] = 'EDUHX00033-4'  # Shipped historical child.
    args = preview_args(po_bytes(['C1','C2','C1'], products=['F12-MK050-C3010025']*3,
        pos=['123456']*3, quantities=[240]*3),wb)
    preview = service.create_unified_customer_preview(**args)
    assert {r['contract_no']:r['reference_no'] for r in preview['rows']} == {'C1':'EDUHX00033-5','C2':'EDUHX00033-6'}
    output,_,_=service.export_unified_customer_schedule(**args)
    item = openpyxl.load_workbook(BytesIO(output))['ITEM表']
    assert item.cell(find_row(item,'EDUHX00033'),11).value == '=1000-240-240'


def test_unknown_same_po_balance_does_not_create_replacement_budget():
    wb = template()
    reserve(wb,6, product='F12-ZZ901-C9010000', po='123456', quantity='=SUM(K100:K120)')
    args = preview_args(po_bytes(['C1'],products=['F12-ZZ901-C9010000'],pos=['123456']),wb)
    output,_,preview=service.export_unified_customer_schedule(**args)
    item=openpyxl.load_workbook(BytesIO(output))['ITEM表']
    assert preview['rows'][0]['_edu_skip_reservation']
    assert item.cell(find_row(item,'EDUHX00010'),11).value.startswith('=SUM(')
    assert 'PO订单' not in openpyxl.load_workbook(BytesIO(output)).sheetnames


def test_old_po_annotation_in_export_is_still_duplicate():
    args = actual_shape_args()
    output, _, _ = service.export_unified_customer_schedule(**args)
    book = openpyxl.load_workbook(BytesIO(output))
    for name, column in [('ITEM表',6),('接单表',5),('正单评审表',5)]:
        for row in book[name]:
            if row[column-1].value == '225403834': row[column-1].value = '从po#225403834扣'
    old = BytesIO(); book.save(old)
    again, _, _ = service.export_unified_customer_schedule(**{**args, 'schedule_content':old.getvalue()})
    item = openpyxl.load_workbook(BytesIO(again))['ITEM表']
    assert item.cell(find_row(item,'EDUHX00033'),11).value.endswith('-552-360')
    assert item.max_row == book['ITEM表'].max_row


@pytest.mark.parametrize('product',['F12-BL172-C0030000','MK050-C3010025','OTHER0001'])
def test_legacy_annotated_po_ledger_reuses_owned_identity_and_preserves_data(db, product):
    original = edu_preview(po='从po#225403834扣',product=product)
    line = seed_legacy(db, original)
    before = deepcopy(line.data)
    incoming = edu_preview(po='225403834',product=product)
    result = save(db, incoming)
    assert result['created_count'] == 0 and result['existing_count'] == 1
    assert result['items'][0]['id'] == line.id
    assert line.data == before and line.version == 1
    assert save(db,incoming)['created_count'] == 0
