"""Upgrade retries require exact original evidence; do not mutate confirmed history."""
from copy import deepcopy
from decimal import Decimal
from app.services import customer_order_unified as unified, customer_order_ledger as ledger
from test_customer_order_ledger import db, engine
from test_customer_order_seasons_factory import arguments
from test_spin_seasons_feedback import book
from test_customer_order_huaxing_unified import data
from test_customer_order_seasons_product_fields import HEADER
from app.services.huaxing_order_legacy import shixin_schedule as parser
import pytest


def preview_fixture(monkeypatch, *, wrong_filename=False, content=b'original-source', factory='huaxing'):
    text=f'''{HEADER}W90001 SHIPDATE: 2030/5/15 100
To be Continued ...
{HEADER}SAMPLE DéCOR -组合款产品
HANG TAG -包装：客BRAND吊牌
-SIZE: 1 X 2 -标准：产品符合美国标准
Packing: Inner: 0PCS Outer: 2PCS
ITEM NO.: W90001TEST'''
    monkeypatch.setattr(parser,'_pdf_text',lambda _: (text,2))
    params=arguments(factory)
    filename='QF99000001.pdf' if wrong_filename else 'QF90000001.pdf'
    params.update(po_files=[(filename,content)])
    if factory=='huaxing': params['schedule_content']=data(book())
    return unified.create_unified_customer_preview(**params), filename


@pytest.mark.parametrize('wrong_filename', [False, True])
@pytest.mark.parametrize('factory', ['huaxing', 'huakang-d'])
@pytest.mark.parametrize('change', ['', 'quantity', 'old-manual-name', 'new-manual-pack', 'other-source', 'no-link', 'cancelled'])
def test_source_proven_upgrade_replay_does_not_duplicate_or_rewrite(db,monkeypatch,wrong_filename,change,factory):
    preview,filename=preview_fixture(monkeypatch,wrong_filename=wrong_filename,factory=factory)
    source=preview['rows'][0]
    old=deepcopy(preview)
    old['rows'][0].update(source['_seasons_legacy_fields'])
    if factory=='huaxing': old['rows'][0]['product_name_zh']=''
    if change=='old-manual-name': old['rows'][0]['product_name_en']='Manually approved title'
    common=dict(source_kind='formal',actor='test',reason='confirmed',controls={})
    first=ledger.import_preview(db,preview=old,files=[] if change=='no-link' else [(filename,b'original-source','formal')],**common)
    db.commit()
    line=ledger.get_line(db,factory,first['items'][0]['id'])
    saved=deepcopy(line.data)
    line.shipped_quantity=Decimal(2)
    ledger.publish(db,line,['production'],'test')
    db.commit()
    if change=='cancelled': line.status='cancelled';db.commit()
    if change=='quantity': source['quantity']='101'
    if change=='new-manual-pack': source['packaging']='User selected packaging'
    content=b'different-source' if change=='other-source' else b'original-source'
    if change=='other-source':
        preview,filename=preview_fixture(monkeypatch,wrong_filename=wrong_filename,content=content,factory=factory)
    result=ledger.import_preview(db,preview=preview,files=[(filename,content,'formal')],**common)
    assert result['created_count']==(0 if change in ('','cancelled') else 1),result
    assert line.data==saved and line.version==1
    assert line.shipped_quantity==Decimal(2)
    from sqlalchemy import select
    dispatch,=db.scalars(select(ledger.Dispatch).where(ledger.Dispatch.line_id==line.id)).all()
    assert dispatch.version==1
    assert line.status==('cancelled' if change=='cancelled' else 'active')
    if change in ('','cancelled'):
        assert result['items'][0]['id']==line.id
        assert any('已存台账及历史版本保留' in w for w in result['warnings'])
    db.commit()
    assert ledger.import_preview(db,preview=preview,files=[(filename,content,'formal')],**common)['created_count']==0


@pytest.mark.parametrize('factory',['huaxing','huakang-d'])
def test_old_filename_qf_export_cannot_double_count(factory,monkeypatch):
    from io import BytesIO
    import openpyxl
    from app.services import customer_order_seasons_layout as layout
    preview,filename=preview_fixture(monkeypatch,wrong_filename=True,factory=factory)
    current=preview['rows'][0]
    params=arguments(factory)
    wb=openpyxl.load_workbook(BytesIO(params['schedule_content']))
    old={**current,**current['_seasons_legacy_fields']}
    # Simulate previously exported active rows using the old filename identity.
    for name in layout.SHEETS:
        if name=='ITEM表': unified._write_item_row(wb[name],5,old)
        else: unified._write_summary_row(wb[name],5,old,item_row=5,item_sheet=wb['ITEM表'])
    params.update(po_files=[(filename,b'original-source')],schedule_content=data(wb))
    output,_,result=unified.export_unified_customer_schedule(**params)
    wb=openpyxl.load_workbook(BytesIO(output))
    assert any('旧 QF' in issue['message'] for issue in result['rows'][0]['issues'])
    active=[e for e in layout.entries(wb['ITEM表']) if e['product']==current['product_no']]
    assert len(active)==1 and active[0]['po']==old['po_no']
    assert active[0]['quantity'].value==100
    assert 'ITEM待补资料' in wb.sheetnames
