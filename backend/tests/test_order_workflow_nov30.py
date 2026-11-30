"""Regression for successive uploads, explicit EDU budgets and regional prices."""
from copy import copy
from io import BytesIO
from zipfile import ZipFile
from datetime import date, datetime
import openpyxl
import pytest
from openpyxl.styles import PatternFill
from app.services.huaxing_order_legacy import edu_grouped_export as edu
from app.services import customer_order_unified as unified
from test_customer_order_edu_grouped_export import template, order, reserve, PRODUCT, contents


def test_current_stock_is_created_above_shipped_rows_without_touching_old_budget():
    w=template(); reserve(w,6)
    old=w['ITEM表']['K6']; historical=w['ITEM表']['AE24']
    yellow=PatternFill('solid',fgColor='FFFFFF00')
    for name in edu.SHEETS:
        s=w[name]; ref,product,qty,_,_=edu._columns(s)
        for c in range(1,29): s.cell(12,c).fill=copy(yellow)
        s.cell(12,ref,'SHIPPED');s.cell(12,product,'NEW-SKU');s.cell(12,qty,99)
    edu.export_rows(w,[order(product_no='NEW-SKU', source_product_no='NEW-SKU', _edu_auto_reservation=True)])
    assert old.value=='=3000-300' and historical.value=='不能覆盖的人工扩展'
    for name in edu.SHEETS:
        s=w[name]; ref,product,_,_,_=edu._columns(s)
        added=[r for r in range(4,s.max_row+1) if s.cell(r,ref).value=='EDUHX00104']
        shipped=next(r for r in range(4,s.max_row+1) if s.cell(r,ref).value=='SHIPPED')
        assert max(added)<shipped
    stocks=edu.reservation_candidates(w,'NEW-SKU')
    assert len(stocks)==1 and stocks[0]['quantity']=='=300-300'
    before=contents(w)
    assert edu.export_rows(w,[order(product_no='NEW-SKU',source_product_no='NEW-SKU',_edu_auto_reservation=True)])['written']==0
    assert contents(w)==before


def test_existing_po_budget_is_preserved_and_reused_without_duplicating_po():
    w=template();s=w.create_sheet('PO订单');s.append(edu.PO_HEADERS)
    s.append(['2026-10-01','EDUHX00104',PRODUCT+'0003','Existing budget',1000,2,'=E2*F2'])
    edu.export_rows(w,[order(_edu_auto_reservation=True)])
    assert s.max_row==2 and s['E2'].value==1000 and s['F2'].value==2
    stock=edu.reservation_candidates(w,PRODUCT+'0003')[0]
    assert stock['reference_no']=='EDUHX00104' and stock['quantity']=='=1000-300'


def test_explicit_stock_cannot_use_a_different_full_sku():
    w=template();reserve(w,6,product=PRODUCT+'0023');before=contents(w)
    with pytest.raises(unified.CustomerOrderUnifiedError,match='备料'):
        edu.export_rows(w,[order(edu_reservation_row='6')])
    assert before==contents(w)


def test_huakang_d_recognized_prices_reach_both_summary_sheets(monkeypatch):
    from app.services.huakang_c_order_legacy.huakang_po_parser import HuakangPOParser
    from test_customer_order_regional import template as regional_template
    monkeypatch.setattr(HuakangPOParser,'parse',lambda *a:dict(customer_code='MAXX',po_number='P-001',customer_name='MAXX',lines=[dict(item_code='S-01',qty=100,unit_price_usd=2,unit_price_hkd=15.2,description='Toy',ship_date='2027-02-01')]))
    args=dict(factory_id='huakang-d',customer_code='maxx',received_date='2026-11-30',po_files=[('order.pdf',b'fixture')],schedule_file_name='schedule.xlsx',schedule_content=regional_template())
    output,_,p=unified.export_unified_customer_schedule(**args)
    row=p['rows'][0];w=openpyxl.load_workbook(BytesIO(output))
    for name in ('接单表','正单评审表'):
        s=w[name];r=next(r for r in range(4,s.max_row+1) if s.cell(r,7).value==row['product_no'])
        assert s.cell(r,14).value==float(row['unit_price_hkd'])
        assert s.cell(r,15).value==float(row['amount_hkd'])


@pytest.mark.parametrize('stamp', ['2026-11-01', '2026/11/01', date(2026,11,1), datetime(2026,11,1)])
def test_existing_unique_po_reference_restored_when_item_row_missing(stamp):
    from app.services.customer_order_edu import allocate_references
    w=template();s=w.create_sheet('PO订单');s.append(edu.PO_HEADERS)
    s.append([stamp,'EDUHX00112',PRODUCT+'0003','Budget',300,None,None])
    saved=BytesIO(); w.save(saved); w=openpyxl.load_workbook(BytesIO(saved.getvalue())); s=w['PO订单']
    row=order(reference_no='EDUHX00001',source_order_date='2026-11-01')
    allocate_references(w,[row]);assert row['reference_no']=='EDUHX00112'
    s.append(['2026-11-01','EDUHX00113',PRODUCT+'0003','Ambiguous',300,None,None])
    row=order(source_order_date='2026-11-01');allocate_references(w,[row])
    assert row['reference_no']=='EDUHX00114'


@pytest.mark.parametrize('quantity,duplicate', [('=100+200',False),('bad',False),(300,True)])
def test_unreadable_or_ambiguous_po_budget_warns_and_keeps_old_rows(quantity,duplicate):
    from app.services.customer_order_edu import prepare_controls, validate_controls
    w=template();s=w.create_sheet('PO订单');s.append(edu.PO_HEADERS)
    s.append(['2026-11-01','EDUHX00104',PRODUCT+'0003','Budget',quantity,None,None])
    if duplicate:s.append(['2026-11-01','EDUHX00104',PRODUCT+'0003','Another',quantity,None,None])
    row=order();prepare_controls(w,[row]);validate_controls(w,[row],[])
    assert row['_edu_skip_reservation']
    assert any('未自动建立或扣减' in i['message'] for i in row['issues'])
    report=edu.export_rows(w,[row])
    assert report['written']==1 and report['reservation_deductions']==[]
    assert s['E2'].value==quantity and s.max_row==(3 if duplicate else 2)
