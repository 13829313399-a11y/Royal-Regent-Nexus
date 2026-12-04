"""Synthetic native PDF regressions for compact Goliath tables and coverage."""
from io import BytesIO

from pypdf import PdfReader, PdfWriter
import pytest

from app.services.huadeng_order_legacy.goliath_po_parser import parse_po
from test_customer_order_goliath import _pdf_document, european_po


def compact(*, total='13764.60', extra_header='', missing_qty=False,
            missing_price=False, price_tail='5', barcode='18720077000010',
            continuation=False, header=True):
    entries=[(50,50,'Purchase Order'),(300,70,'Goliath Far East Ltd'),
        (50,260,'Order # T_10001 - PHK26_00001'),(50,275,'Order date 2 December 2026')]
    if header:
        entries += [(50,348,'Item'),(106,348,'Description'),(432,348,'Qty'),
            (463,337,'Item'),(463,348,'price'),(509,348,'Amount')]
    if extra_header:entries.append((300,348,extra_header))
    if not continuation:
        entries += [(55,368,'930001.005'),(112,368,'Toy 7-Pack (12L)'),
            (112,382,'OUTER BARCODE: '+barcode),(456,368,'2.366'),(497,368,'1,419.60')]
        if not missing_qty:entries.append((409,368,'600'))
    entries += [(55,410,'930002.006'),(112,410,'Toy Mini Keyboard'),(112,423,'CDU (12L)'),
        (112,436,'OUTER BARCODE: 18720077000027'),(409,410,'10,000'),(497,410,'12,345.00'),
        (55,455,'UKDOMPO0'),(112,480,'CRD: 10-MAR-2027'),
        (112,505,'UK PO NO.: PUK26_00001')]
    if not missing_price:entries.extend([(456,410,'1.234'),(472,423,price_tail)])
    if total:entries.append((320,575,'Total USD Excl. VAT '+total))
    return pdf_page(entries)


def pdf_page(entries):
    commands=[]
    for x,y,value in entries:
        escaped=value.replace('\\','\\\\').replace('(','\\(').replace(')','\\)')
        commands.append(f'BT /F1 8 Tf {x} {842-y} Td ({escaped}) Tj ET')
    return _pdf_document(commands)


def join(*pages):
    writer=PdfWriter()
    for content in pages:
        for page in PdfReader(BytesIO(content)).pages:writer.add_page(page)
    output=BytesIO();writer.write(output);return output.getvalue()


def test_compact_prices_barcode_crd_and_no_pack_guess():
    rows=parse_po(compact(),'untrusted-name.pdf')
    assert len(rows)==2
    assert [r['item_no'] for r in rows]==['930001.005','930002.006']
    assert [r['english_name'] for r in rows]==['Toy 7-Pack (12L)','Toy Mini Keyboard CDU (12L)']
    assert [r['quantity'] for r in rows]==['600','10000']
    assert [r['unit_price_usd'] for r in rows]==['2.366','1.2345']
    assert [r['amount_usd'] for r in rows]==['1419.60','12345.00']
    assert [r['barcode'] for r in rows]==['18720077000010','18720077000027']
    assert all(r['ship_date']=='2027-03-10' and r['customer_po']=='PUK26_00001' for r in rows)
    assert all(r['outer_pack']=='' and r['flags']==[] for r in rows)
    assert all(r['source_sheet']=='PDF 第1页' for r in rows)


def test_compact_empty_header_and_legal_pages_are_not_items():
    headers=[(50,348,'Item'),(106,348,'Description'),(269,348,'delivery date'),
        (376,348,'Casepack'),(432,348,'Qty'),(463,348,'price'),(509,348,'Amount')]
    content=join(compact(),pdf_page(headers+[(112,390,'Attachment: Goliath Purchase Order Legal Terms')]),
        pdf_page(headers+[(50,390,'All products must comply with applicable standards.')]))
    assert len(parse_po(content,'three-pages.pdf'))==2


def test_compact_continuation_items_are_included_with_page_provenance():
    content=join(compact(total='26109.60'),compact(total='',continuation=True))
    rows=parse_po(content,'multi.pdf')
    assert len(rows)==3
    assert rows[-1]['source_sheet']=='PDF 第2页'
    assert rows[-1]['source_row']==1
    assert rows[-1]['unit_price_usd']=='1.2345'


def test_unknown_continuation_is_never_silently_dropped():
    with pytest.raises(ValueError,match='第2页.*未识别商品表格'):
        parse_po(join(compact(),compact(header=False,total='',continuation=True)),'unknown.pdf')


@pytest.mark.parametrize('extra',['Unknown','Qty','price'])
def test_extra_unrecognized_column_is_not_treated_as_compact(extra):
    with pytest.raises(ValueError,match='第1页.*未识别商品表格'):
        parse_po(compact(extra_header=extra),'unknown.pdf')
    with pytest.raises(ValueError,match='未识别商品表格'):
        parse_po(european_po(unknown_layout=True),'eu.pdf')


def test_compact_missing_quantity_is_not_taken_from_description():
    with pytest.raises(ValueError,match='数量列无法明确定位'):
        parse_po(compact(missing_qty=True),'missing.pdf')


def test_compact_wrong_decimal_tail_is_reported():
    rows=parse_po(compact(price_tail='4'),'mismatch.pdf')
    assert any(f['code']=='price_amount_conflict' for f in rows[1]['flags'])


def test_compact_missing_price_is_not_back_calculated():
    row=parse_po(compact(missing_price=True),'missing.pdf')[1]
    assert row['unit_price_usd']=='' and row['amount_usd']=='12345.00'
    assert any(f['code']=='missing_unit_price_usd' for f in row['flags'])


@pytest.mark.parametrize('total',['13760.60',''])
def test_compact_total_must_reconcile(total):
    with pytest.raises(ValueError,match='总金额'):
        parse_po(compact(total=total),'mismatch.pdf')


@pytest.mark.parametrize('barcode',['12345','18720077000010 OTHER','18720077000010\nOUTER BARCODE: 18720077000999'])
def test_bad_or_ambiguous_barcode_does_not_become_verified(barcode):
    with pytest.raises(ValueError,match='外箱条码不明确'):
        parse_po(compact(barcode=barcode),'bad-barcode.pdf')
