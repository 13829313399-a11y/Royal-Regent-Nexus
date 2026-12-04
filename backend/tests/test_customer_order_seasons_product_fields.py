"""Synthetic product clauses and page furniture; no private order documents."""
from copy import deepcopy

import pytest

from app.services.huaxing_order_legacy import shixin_schedule as parser
from app.services import customer_order_seasons_layout as layout
from test_spin_seasons_feedback import book, row, roundtrip

HEADER = '''SEASONS ORDER QUICK FORM
Quick Form
Edit By: STAFF Page: 2
--------------------
Seller: SAMPLE OQF No.: QF90000001
Customer Name: SAMPLE CUSTOMER Order Date: 2030/1/1
--------------------
Item Code 内容 / 摘要 / 货期 Qty/数量
--------------------
'''


@pytest.mark.parametrize('formal', [False, True])
def test_continued_product_uses_own_title_clauses_and_not_appendix(monkeypatch, formal):
    header = HEADER.replace('SEASONS ORDER QUICK FORM', 'PURCHASE ORDER').replace('Quick Form\n', '') if formal else HEADER
    first = 'W90001 OC #.: ZE900001 SHIPDATE: 2030/5/15 100 2.00 0% 200' if formal else 'W90001 SHIPDATE: 2030/5/15 100'
    second = 'W90002 OC #.: ZE900002 SHIPDATE: 2030/5/15 60 3.00 0% 180' if formal else 'W90002 SHIPDATE: 2030/5/15 60'
    text = f'''{header}{first}
To be Continued ...
{header}LIGHT UP DéCOR -组合款测试产品
HANG TAG -包装：客BRAND吊牌+TRY ME吊牌
-PRODUCT SIZE 1 X 2 -标准：产品符合美国标准
Packing : Inner: 0PCS Outer: 2PCS
ITEM NO.: W90001TEST
{second}
To be Continued ...
{header}PINK FLAMINGO 1.测试产品
HANG TAG WITH POLYBAG 产
TO FOB USD 16.78 2.小吊牌+胶袋包装
Packing : Inner: 1PCS Outer: 10PC
ITEM NO.: W90002TEST
1. 国家 美国/中国
2. 正常英文卡+通用吊牌
3. 其他产品需符合欧洲标准
4. DATE CODE: 000000
'''
    monkeypatch.setattr(parser, '_pdf_text', lambda data: (text, 3))
    parsed = parser.parse_order_documents(b'fixture', 'MPO9000001.pdf' if formal else 'QF90000001.pdf')
    a, b = parsed['records']
    assert a['english_name'] == 'LIGHT UP DéCOR'
    assert a['standard'] == '美国标准'
    assert a['packaging'] == '客BRAND吊牌+TRY ME吊牌'
    assert (a['quantity'], a['pack_qty'], a['cartons']) == (100, 2, 50)
    assert b['english_name'] == 'PINK FLAMINGO'
    assert b['packaging'] == '小吊牌+胶袋包装'
    assert b['standard'] == b['date_code'] == ''
    assert (b['quantity'], b['pack_qty'], b['cartons']) == (60, 10, 6)


@pytest.mark.parametrize('clause,expected', [
    ('HANG TAG 2.正常英文卡+W90001FCC 说明书', '英文卡+W90001FCC 说明书'),
    ('TO FOB USD 16.78 2.正常英文卡', '英文卡'),
    ('USE BATTERIES -包装：客BRAND吊牌', '客BRAND吊牌'),
    ('包装要求：彩盒+胶袋', '彩盒+胶袋'),
    ('2.客彩盒', '客彩盒'),
    ('2.小吊牌+胶袋包装', '小吊牌+胶袋包装'),
])
def test_full_product_packaging_and_carton_count_are_separate(clause, expected):
    pack, packaging = parser._packing_from_block(f'{clause}\nPacking: Inner: 1PCS Outer: 12PCS\nITEM NO.: W90001\n正常英文卡')
    assert pack == '12' and packaging == expected


@pytest.mark.parametrize('old_name', ['', 'SEASONS ORDER QUICK FORM', 'MANUAL PRODUCT NAME'])
@pytest.mark.parametrize('qf', [False, True])
def test_reexport_fills_gaps_and_page_title_only_preserving_manual_values(old_name, qf):
    wb = book()
    incoming = row(qf)
    incoming.update(product_name_en=old_name, standard='', packaging='Packing: Inner: 1PCS Outer: 10PCS')
    layout.export_rows(wb, [deepcopy(incoming)])
    before = {}
    linked_fields = {}
    for name in layout.SHEETS:
        ws = wb[name]
        entry, = layout.entries(ws)
        n = entry['cell'].row
        before[name] = (entry['quantity'].value, ws.cell(n, 14 if name != 'ITEM表' else 4).value)
        linked_fields[name] = (ws.cell(n, 9).value, ws.cell(n, 13).value)
        ws.cell(n, 30, '人工备注')
    incoming.update(product_name_en='SOURCE DéCOR', standard='美国标准', packaging='小吊牌+胶袋包装')
    layout.export_rows(wb, [deepcopy(incoming)])
    wb = roundtrip(wb)
    for name in layout.SHEETS:
        ws = wb[name]
        entry, = layout.entries(ws)
        n = entry['cell'].row
        if name == 'ITEM表':
            assert ws.cell(n, 10).value == (old_name if old_name.startswith('MANUAL') else 'SOURCE DéCOR')
            assert ws.cell(n, 14).value == '美国标准'
        else:
            assert (ws.cell(n, 9).value, ws.cell(n, 13).value) == linked_fields[name]
            assert ws.cell(n, 9).data_type == ws.cell(n, 13).data_type == 'f'
        assert ws.cell(n, 30).value == '人工备注'
        assert (entry['quantity'].value, ws.cell(n, 14 if name != 'ITEM表' else 4).value) == before[name]
    n = layout.entries(wb['ITEM表'])[0]['cell'].row
    assert wb['ITEM表'].cell(n, 20).value == '小吊牌+胶袋包装'
    wb['ITEM表'].cell(n, 20, '人工确认包装')
    wb['ITEM表'].cell(n, 14, '人工确认标准')
    layout.export_rows(wb, [deepcopy(incoming)])
    assert wb['ITEM表'].cell(n, 20).value == '人工确认包装'
    assert wb['ITEM表'].cell(n, 14).value == '人工确认标准'


@pytest.mark.parametrize('clause', ['2.正常英文卡 3.0/2装', '包装：英文卡 3.0/2装', '包装：英文卡 -标准：产品符合美国标准'])
def test_converted_inline_clauses_do_not_enter_packaging(clause):
    pack, packaging = parser._packing_from_block(f'W90001 SHIPDATE: 2030/5/15 100 SAMPLE {clause} Packing: Inner: 0PCS Outer: 2PCS')
    assert (pack, packaging) == ('2', '英文卡')


@pytest.mark.parametrize('negative', ['不符合', '无需符合', '不需要符合', '不必符合', '无须符合', '不要求符合'])
def test_negated_standard_is_not_a_requirement(negative):
    assert parser._standard_from_block(f'1.{negative}美国标准，需符合欧洲标准') == '欧洲标准'


def test_reexport_enriches_static_summary_cells_but_preserves_formulas_and_cancelled_rows():
    wb = book()
    incoming = row(True)
    layout.export_rows(wb, [deepcopy(incoming)])
    for name in layout.SHEETS[1:]:
        ws = wb[name]
        n = layout.entries(ws)[0]['cell'].row
        ws.cell(n, 9, 'SEASONS ORDER QUICK FORM')
        ws.cell(n, 13).value = None
    incoming.update(product_name_en='SOURCE TITLE', standard='美国标准')
    layout.export_rows(wb, [deepcopy(incoming)])
    for name in layout.SHEETS[1:]:
        ws = wb[name]
        n = layout.entries(ws)[0]['cell'].row
        assert (ws.cell(n, 9).value, ws.cell(n, 13).value) == ('SOURCE TITLE', '美国标准')
    # Once a row is in the cancellation lane, a repeated PO does not enrich it.
    ws = wb['ITEM表']
    n = layout.entries(ws)[0]['cell'].row
    ws.cell(n, 10, 'SEASONS ORDER QUICK FORM')
    ws.cell(n - 1, 1, '取消单')
    layout.export_rows(wb, [deepcopy(incoming)])
    old, = [e for e in layout.entries(ws, active=False) if e['product'] == incoming['product_no']]
    assert ws.cell(old['cell'].row, 10).value == 'SEASONS ORDER QUICK FORM'


def test_packing_line_composite_still_supplies_carton_quantity():
    assert parser._packing_from_block('Packing: 12/288装')[0] == '288'


def test_wps_inline_packaging_stops_at_next_clause():
    from io import BytesIO
    from openpyxl import Workbook
    wb = Workbook();ws=wb.active
    ws.append(['SEASONS ORDER QUICK FORM'])
    ws.append(['OQF No.: QF90000001'])
    ws.append(['W90001 SHIPDATE: 2030/5/15 100', 'SAMPLE 2.正常英文卡 3.0/2装', 'Packing: Inner: 0PCS Outer: 2PCS'])
    out=BytesIO();wb.save(out)
    parsed=parser.parse_order_documents(out.getvalue(), 'converted.xlsx', allow_pending=True)
    r,=parsed['records']
    assert r['packaging']=='英文卡' and r['pack_qty']==2


def test_explicit_oqf_body_wins_over_misspelled_filename(monkeypatch):
    text = '''SEASONS ORDER QUICK FORM
OQF No.: QF19000001-01
W90001 SHIPDATE: 2030/5/15 10
SAMPLE PRODUCT
Packing: Outer: 2PCS'''
    monkeypatch.setattr(parser,'_pdf_text',lambda data:(text,1))
    result=parser.parse_order_documents(b'fixture','QF9000001.pdf',allow_pending=True)
    assert result['records'][0]['oqf_no']=='QF19000001-01'
    assert result['records'][0]['_legacy_oqf_no']=='QF9000001'
    assert any('按正文' in warning for warning in result['warnings'])
    with pytest.raises(ValueError,match='不同 OQF'):
        parser._document_header(text+'\nOQF No.: QF19000002','QF9000001.pdf',True)


def test_formal_po_can_reference_distinct_qfs_per_product(monkeypatch):
    text = '''PURCHASE ORDER
OQF No.: QF90000001
W90001 OC #.: ZE900001 SHIPDATE: 2030/5/15 100 2.00 0% 200
FIRST PRODUCT
**QF90000001**
Packing: Outer: 2PCS
ITEM NO.: W90001TEST
OQF No.: QF90000002
W90002 OC #.: ZE900002 SHIPDATE: 2030/5/15 60 3.00 0% 180
SECOND PRODUCT
**QF90000002**
Packing: Outer: 10PCS
ITEM NO.: W90002TEST'''
    monkeypatch.setattr(parser, '_pdf_text',lambda _: (text,2))
    result=parser.parse_order_documents(b'fixture','MPO90000001.pdf',allow_pending=True)
    assert [r['oqf_no'] for r in result['records']]==['QF90000001','QF90000002']
    assert all(r['_explicit_qf'] for r in result['records'])


def test_old_filename_qf_in_schedule_is_pending_without_double_reservation():
    wb=book()
    old=row(True)
    layout.export_rows(wb,[deepcopy(old)])
    incoming=deepcopy(old)
    incoming.update(reference_no='QF19000001',po_no='QF19000001',production_no='QF19000001',_seasons_qf='QF19000001',
                    _seasons_legacy_fields={'po_no':old['po_no']},_seasons_source_fields={'po_no':'QF19000001'})
    before={name:len(layout.entries(wb[name])) for name in layout.SHEETS}
    layout.annotate(wb,[incoming])
    assert any('旧 QF' in i['message'] for i in incoming['issues'])
    layout.export_rows(wb,[incoming])
    assert {name:len(layout.entries(wb[name])) for name in layout.SHEETS}==before
    assert 'ITEM待补资料' in wb.sheetnames
    assert layout.entries(wb['ITEM表'])[0]['po']==old['po_no']
