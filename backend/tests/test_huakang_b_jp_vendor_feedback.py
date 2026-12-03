"""Synthetic Vendor SD reply and 44-column bulk-copy regressions."""
from datetime import date, datetime
from io import BytesIO

import openpyxl
import pytest

from app.services.huakang_b_jp import intake, parser
from app.services.huakang_b_jp.clipboard import export_clipboard
from test_huakang_b_jp import mail
from test_huakang_b_jp_clipboard import document, fields
from test_huakang_b_jp_november_feedback import table


def current_table(sd='3/9', header='Vendor SD'):
    return table(['Item#', 'Description', 'QTY', header, 'PKG', 'Remark'], [
        ['25314-000-1A-004-SWG', 'Capsule toy', '6,000', sd, '3L', 'Embargo until 05/01/2027'],
        ['88329-000-1A-002-CB0', 'Playset', '3,000', sd, 'AC', ''],
    ])


def test_forwarded_current_vendor_sd_and_component_note_do_not_use_quoted_history():
    content = ('<p>录个问单</p><p>---- Forwarded Message ----</p>'
               '<p>Date: 11/26/2026 14:11</p><p>DDD/12/11 S/D 如下！</p>'
               '<p>#25314 all componnet 1/15 送达</p>' + current_table() +
               '<p>---- Replied Message ----</p><p>S/D 1/29 or 2/15</p>' + current_table('1/29 or 2/15'))
    rich, _, subject, stamp = parser.parse_eml(mail(content, 'Fw: Big W (Australia) enquiry', 'Thu, 26 Nov 2026 14:15:00 +0800'))
    result = parser.parse_order_email(rich, subject, stamp)
    assert len(result['orders']) == 2
    assert result['meta']['ddd'] == 'DDD 12/11'
    first, second = result['orders']
    assert [(r['qty'], r['cutoff_date'], r['ship_date']) for r in result['orders']] == [
        ('6000', '2027/3/9', '2027/3/2'), ('3000', '2027/3/9', '2027/3/2')]
    assert '散件1/15送达' in first['item_note']
    assert 'Embargo until 05/01/2027' in first['item_note']
    assert '散件' not in second['item_note'] and '1/15' not in second['item_note']
    assert all(r['ship_date_source'] == '表内' for r in result['orders'])


@pytest.mark.parametrize('header', ['Vendor SD', 'Vendor S/D', 'Vendor Ship Date'])
def test_vendor_date_aliases(header):
    result = parser.parse_order_email(current_table(header=header), 'enquiry', date(2026, 11, 26))
    assert all(r['cutoff_date'] == '2027/3/9' for r in result['orders'])


def test_duplicate_vendor_dates_remain_blank_and_explicit_promised_crd_still_wins():
    html = table(['Item#', 'Qty', 'Vendor SD', 'Vendor S/D'], [
        ['25314-000-1A-004-SWG', '6000', '3/9', '3/16']])
    result = parser.parse_order_email(html, 'enquiry', date(2026, 11, 26))
    assert result['orders'][0]['cutoff_date'] == ''
    assert any('Vendor SD 列不唯一' in w for w in result['warnings'])
    html = table(['Item#', 'Qty', 'Vendor SD', 'Promised CRD'], [
        ['25314-000-1A-004-SWG', '6000', '3/9', '3/16']])
    assert parser.parse_order_email(html, 'enquiry', date(2026, 11, 26))['orders'][0]['cutoff_date'] == '2027/3/16'


def test_unknown_component_phrase_is_retained_without_inventing_delivery():
    assert parser.normalize_note('all components pending') == 'all components pending'
    assert parser.normalize_note('some components 1/15 送达') == 'some components 1/15 送达'
    assert parser.normalize_note('All component要在12/22送到') == '散件12/22送到'


def test_generated_copy_keeps_commas_blank_check_column_alignment_and_numeric_values():
    row = dict(customer='Big W', customer_po='001234567890123456789', order_date='2026/11/26',
               item_t='25314', product_t='排期中文名', baby_item='25314', qty='6000', carton_t='4',
               ship_date='2027/03/02', cutoff_date='2027/03/09', price_t='1234.56789',
               factory_price_t='1000.25', note='DDD 12/11，散件1/15送达')
    content = intake.workbook([row, {**row, 'qty': '3000'}], 21615, '0126', '测试员', '跟单员')
    workbook = openpyxl.load_workbook(BytesIO(content))
    sheet = workbook.active
    assert sheet.max_column == 44 and sheet.max_row == 3
    assert sheet.cell(2, 13).value == 6000 and sheet.cell(2, 13).number_format == '#,##0'
    assert sheet.cell(2, 21).value == 1234.56789
    assert sheet.cell(2, 18).value == datetime(2027, 3, 2)
    assert sheet.cell(2, 39).value is None
    copy = export_clipboard(content)
    rows = fields(copy['text'])
    assert len(rows) == 2 and all(len(r) == 44 for r in rows)
    assert rows[0][12] == '6,000' and rows[1][12] == '3,000'
    assert rows[0][20] == '1,234.56789' and rows[0][23] == '1,000.25'
    assert rows[0][2] == row['customer_po'] and rows[0][5] == '25314'
    assert rows[0][27] == row['note']
    assert rows[0][38:] == ['', '跟单员', '测试员', '', '', '']
    assert 'x:num="1234.56789"' in copy['html'] and '>6,000</td>' in copy['html']
    assert '待核对' not in copy['text'] and '待核对' not in copy['html']


def test_historical_clipboard_omits_placeholder_without_rewriting_saved_check_state():
    row = [''] * 44
    row[0], row[12], row[27], row[38] = '0126-21615', 4000, '价格待核对', '待核对'
    original = document(row)
    copied = fields(export_clipboard(original)['text'])[0]
    assert copied[12] == '4,000' and copied[38] == '' and copied[27] == '价格待核对'
    assert openpyxl.load_workbook(BytesIO(original)).active.cell(2, 39).value == '待核对'
    row[38] = '已人工核对'
    assert fields(export_clipboard(document(row))['text'])[0][38] == '已人工核对'
