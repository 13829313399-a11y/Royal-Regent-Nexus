"""Retain evidenced rows under user-selected generation policy, without guessing."""
from io import BytesIO

import pytest
from pypdf import PdfReader, PdfWriter

from app.services.huadeng_order_legacy.goliath_po_parser import parse_po as goliath
from app.services import customer_order_zuru as zuru
from test_customer_order_goliath_compact import compact, join
from test_customer_order_zuru_pdf import sample_pdf
from test_customer_order_zuru_unified import po_book, data


@pytest.fixture
def advisory():
    from app.services import customer_order_generation
    token = customer_order_generation._ADVISORY.set(True)
    try:
        yield
    finally:
        customer_order_generation._ADVISORY.reset(token)


@pytest.mark.parametrize('total', ['', '10.00'])
def test_goliath_bad_total_retains_source_prices_and_amounts(advisory, total):
    rows = goliath(compact(total=total), 'source.pdf')
    assert [(r['quantity'], r['unit_price_usd'], r['amount_usd']) for r in rows] == [
        ('600', '2.366', '1419.60'), ('10000', '1.2345', '12345.00')]
    assert all(any(flag['code'].startswith('goliath_total_') for flag in r['flags']) for r in rows)


def test_goliath_unknown_page_keeps_known_rows_and_explicit_page_finding(advisory):
    rows = goliath(join(compact(), compact(header=False, total='', continuation=True)), 'partial.pdf')
    assert len(rows) == 2
    assert all(r['source_file'] == 'partial.pdf' and r['source_sheet'] == 'PDF 第1页' for r in rows)
    assert all(any(f['code'] == 'source_partial_recognition' and '第2页' in f['text']
                   for f in r['flags']) for r in rows)


def test_goliath_missing_field_is_blank_not_taken_from_name(advisory):
    rows = goliath(compact(missing_qty=True, barcode='12345'), 'missing.pdf')
    assert rows[0]['quantity'] == rows[0]['barcode'] == ''
    assert rows[0]['english_name'] == 'Toy 7-Pack (12L)'
    assert rows[1]['quantity'] == '10000'
    assert any('12345' in f['text'] for f in rows[0]['flags'])
    assert any(f['code'] == 'goliath_number_unrecognized' for f in rows[0]['flags'])


def test_goliath_unknown_extra_column_does_not_become_known_values(advisory):
    rows = goliath(join(compact(), compact(extra_header='Qty', total='', continuation=True)), 'ambiguous.pdf')
    assert len(rows) == 2
    assert all(any(f['code'] == 'source_partial_recognition' for f in r['flags']) for r in rows)


def test_zuru_bad_totals_and_row_arithmetic_keep_originals(advisory):
    parsed = zuru.parse_po('source.pdf', sample_pdf(bad_total=True, first_values={9: '251', 10: '20'}))
    assert [(r['qty'], r['boxes'], r['price'], r['amount']) for r in parsed['lines']] == [
        (100, 20, 2.5, 251), (200, 50, 2.5, 500)]
    assert all(any('总计' in warning for warning in r['warnings']) for r in parsed['lines'])
    assert any('数量×单价' in warning for warning in parsed['lines'][0]['warnings'])
    assert any('装箱数' in warning for warning in parsed['lines'][0]['warnings'])


def test_zuru_missing_total_keeps_recognized_excel_lines(advisory):
    book = po_book()
    book.active.delete_rows(17)
    parsed = zuru.parse_po('source.xlsx', data(book))
    assert [r['qty'] for r in parsed['lines']] == [100, 200]
    assert all(any('总数量无法核对' in warning for warning in r['warnings']) for r in parsed['lines'])


def test_zuru_blank_page_is_visible_pending_source(advisory):
    writer = PdfWriter()
    for page in PdfReader(BytesIO(sample_pdf())).pages:
        writer.add_page(page)
    writer.add_blank_page(width=1000, height=700)
    output = BytesIO()
    writer.write(output)
    rows, _, _ = zuru.create_rows([('partial.pdf', output.getvalue())], '2026-12-03', [])
    assert len(rows) == 2
    assert all(any(i['code'] == 'source_partial_recognition' and '第2页' in i['message']
                   for i in row['issues']) for row in rows)


def test_zuru_cancellation_and_missing_identity_need_pending_fallback(advisory):
    # The ordinary-row adapter hardcodes 正单. It must not turn a cancellation
    # into a positive order; the common generation fallback owns this document.
    with pytest.raises(ValueError, match='标题'):
        zuru.parse_po('source.pdf', sample_pdf(title='ZURU CANCELLED PURCHASE ORDER'))
    book = po_book()
    book.active['C15'] = ''
    with pytest.raises(ValueError, match='SKU'):
        zuru.parse_po('missing.xlsx', data(book))
