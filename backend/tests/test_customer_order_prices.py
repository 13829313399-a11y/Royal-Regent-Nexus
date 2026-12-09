from copy import deepcopy
from io import BytesIO
from decimal import Decimal
import openpyxl
import pytest
from app.services import customer_order_prices as prices
from app.services.customer_order_manual import decorate_manual_resolution_policy, apply_overrides_to_preview
from app.api.customer_order import _create_mapped_customer_preview, _export_mapped_customer_schedule, _preview_fingerprint
from test_zuru_original_summary import arguments
from test_customer_order_zuru_unified import po_book, data
from test_buzzbee_workbook_collaboration import accounts
from test_customer_order_ledger import db, engine


def filled(*rows):
    book = openpyxl.load_workbook(prices.TEMPLATE)
    for n, values in enumerate(rows or [('001-A', 2.125, 'USD', '订单单位')], 8):
        for col, value in enumerate(values, 2): book['PO单价'].cell(n, col, value)
    return data(book)


def catalog(entries=None):
    return dict(factory_id='huakang-a', customer_code='zuru', revision=1, sha256='a'*64, file_name='价格.xlsx',
        entries=entries or prices.parse_template(filled()))


def preview(**changes):
    row = dict(id='r', product_no='001-A', quantity='100', received_date='2026-12-08', customer_name='Buyer',
        po_no='00001', _zuru_currency='USD', issues=[], lineage={})
    row.update(changes)
    return dict(factory_id='huakang-a', customer_code='zuru', rows=[row])


@pytest.fixture
def active():
    token = prices.ACTIVE_REFERENCE.set(catalog())
    yield
    prices.ACTIVE_REFERENCE.reset(token)


def test_blank_template_is_not_an_empty_replacement():
    with pytest.raises(ValueError, match='没有填写'): prices.parse_template(prices.TEMPLATE.read_bytes())


def test_contract_column_is_optional_and_requires_text():
    old = openpyxl.load_workbook(BytesIO(filled()))
    del old['PO单价']['K7']
    assert prices.parse_template(data(old))[0]['contract_no'] == ''
    valid = ('001-A', 6.891, 'USD', '订单单位', '', '00001', '', '', '', 'RL-765431-10')
    assert prices.parse_template(filled(valid))[0]['contract_no'] == 'RL-765431-10'
    with pytest.raises(ValueError, match='正式合同号必须为文本'):
        prices.parse_template(filled((*valid[:-1], 10)))
    with pytest.raises(ValueError, match='包含公式'):
        prices.parse_template(filled((*valid[:-1], '="RL-765431-10"')))


@pytest.mark.parametrize('values', [(123,2,'USD','订单单位'),('001',-1,'USD','订单单位'),
    ('001','=1+1','USD','订单单位'),('001','NaN','USD','订单单位'),('001',2,'EUR','订单单位'),
    ('001',2,'USD','箱'),('001',2,'USD','订单单位','','','2026-12-10','2026-12-01'),
    ('001',2,'USD','订单单位','',123)])
def test_invalid_rows_reject_entire_file(values):
    with pytest.raises(ValueError): prices.parse_template(filled(('good',1,'USD','订单单位'), values))


def test_exact_match_decimal_and_provenance(active):
    p = preview(); decorate_manual_resolution_policy(p)
    row = p['rows'][0]
    assert row['unit_price_usd'] == '2.125' and row['amount_usd'] == '212.50'
    assert '第8行' in row['lineage']['unit_price_usd']
    assert not row.get('unit_price_hkd') and not row.get('factory_price_hkd')
    assert p['po_price_reference']['revision'] == 1
    assert p['summary']['blocked'] == 0


@pytest.mark.parametrize('field,value', [('unit_price_usd','0'),('unit_price_hkd','20'),('unit_price_usd','3')])
def test_order_price_or_amount_never_overwritten(active,field,value):
    p=preview(**{field:value}); decorate_manual_resolution_policy(p)
    assert p['rows'][0][field] == value
    assert not p['rows'][0].get('po_price_source')


def test_source_amount_preserved_while_missing_price_supplemented(active):
    p=preview(amount_usd='310');decorate_manual_resolution_policy(p)
    assert p['rows'][0]['unit_price_usd']=='2.125'
    assert p['rows'][0]['amount_usd']=='310'
    assert any(i['code']=='po_price_source_amount_conflict' for i in p['rows'][0]['issues'])


@pytest.mark.parametrize("customer_code,marker", [
    ("shushupapa", "_shushupapa_unmapped_source_price"),
    ("disney", "_disney_currency_pending"),
])
def test_currency_unconfirmed_source_is_not_replaced_by_usd_reference(customer_code, marker):
    p = preview(**{marker: True})
    p.update(factory_id="huaxing", customer_code=customer_code)
    entry = ("001-A", 2.125, "USD", "订单单位", "", "00001")
    ref = catalog(prices.parse_template(filled(entry)))
    ref.update(factory_id="huaxing", customer_code=customer_code)
    token = prices.ACTIVE_REFERENCE.set(ref)
    try:
        decorate_manual_resolution_policy(p)
        assert not p["rows"][0].get("unit_price_usd")
        assert not p["rows"][0].get("po_price_source")
    finally:
        prices.ACTIVE_REFERENCE.reset(token)


@pytest.mark.parametrize('field,value', [('product_no','001'),('product_no','001-A2'),('_zuru_currency','CNY')])
def test_no_fuzzy_or_currency_switch(active,field,value):
    p=preview(**{field:value}); decorate_manual_resolution_policy(p)
    assert not p['rows'][0].get('unit_price_usd')


def test_scope_date_customer_po_and_ambiguous_prices():
    entries=prices.parse_template(filled(('001-A',2,'USD','订单单位','Buyer','00001','2026-12-01','2026-12-08')))
    token=prices.ACTIVE_REFERENCE.set(catalog(entries))
    try:
        for changes in [dict(received_date='2026-12-09'),dict(customer_name='Other'),dict(po_no='1')]:
            p=preview(**changes); decorate_manual_resolution_policy(p)
            assert not p['rows'][0].get('unit_price_usd')
        p=preview();p['factory_id']='huaxing'; decorate_manual_resolution_policy(p)
        assert not p['rows'][0].get('unit_price_usd')
        p=preview();decorate_manual_resolution_policy(p);assert p['rows'][0]['unit_price_usd']=='2'
        entries.append({**entries[0], 'price':'3'})
        p=preview();decorate_manual_resolution_policy(p)
        assert not p['rows'][0].get('unit_price_usd') and p['rows'][0]['issues'][0]['code']=='po_price_ambiguous'
        assert p['summary']['blocked']==0
    finally: prices.ACTIVE_REFERENCE.reset(token)


def test_identity_change_removes_prior_supplement_and_quantity_change_recalculates(active):
    p=preview();decorate_manual_resolution_policy(p)
    apply_overrides_to_preview(p,[dict(row_id='r',field='quantity',value='200')])
    assert p['rows'][0]['amount_usd']=='425.00'
    apply_overrides_to_preview(p,[dict(row_id='r',field='product_no',value='Other')])
    assert not p['rows'][0].get('unit_price_usd') and not p['rows'][0].get('amount_usd')


def test_explicit_price_clear_is_not_filled_back(active):
    p=preview();decorate_manual_resolution_policy(p)
    apply_overrides_to_preview(p,[dict(row_id='r',field='unit_price_usd',value='')])
    p['rows'][0]['unit_price_usd']=''  # customer adapter's explicit USD editor
    decorate_manual_resolution_policy(p)
    assert not p['rows'][0]['unit_price_usd'] and not p['rows'][0].get('po_price_source')


def test_caixing_raw_price_uses_source_discount_and_identity_clear():
    ref=catalog(prices.parse_template(filled(('001-A',2,'HKD','订单单位'))))
    ref['customer_code']='caixing'; ref['factory_id']='huaxing'
    token=prices.ACTIVE_REFERENCE.set(ref)
    try:
        p=preview(_zuru_currency='',_export_record={'product_no':'001-A','raw_unit_price_hkd':None,'price_factor':Decimal('.955'),'unit_price_hkd':None,'amount_hkd':None})
        p.update(customer_code='caixing',factory_id='huaxing')
        decorate_manual_resolution_policy(p);row=p['rows'][0]
        assert Decimal(row['unit_price_hkd'])==Decimal('1.910')
        assert row['_export_record']['raw_unit_price_hkd']==Decimal(2)
        apply_overrides_to_preview(p,[dict(row_id='r',field='product_no',value='OTHER')])
        assert row['_export_record']['unit_price_hkd'] is None
        assert row['_export_record']['raw_unit_price_hkd'] is None
    finally: prices.ACTIVE_REFERENCE.reset(token)


def test_dickie_per_po_partial_supplement_does_not_replace_existing_prices():
    from test_customer_order_dickie_multi_price import multi_price_order, preview as dickie_row
    row=dickie_row(multi_price_order('om'));row['received_date']='2026-12-08'
    ref=catalog(prices.parse_template(filled((row['product_no'],2,'HKD','订单单位'))))
    ref.update(customer_code='dickie',factory_id='huaxing')
    p=dict(factory_id='huaxing',customer_code='dickie',rows=[row])
    token=prices.ACTIVE_REFERENCE.set(ref)
    try:
        decorate_manual_resolution_policy(p)
        assert [d['unit_price_hkd'] for d in row['price_details']]==['12.25','2']
        assert Decimal(row['amount_hkd'])==Decimal('2190')
        assert Decimal(row['unit_price_hkd'])==Decimal('4.5625')
        apply_overrides_to_preview(p,[dict(row_id=row['id'],field='quantity',value='500')])
        decorate_manual_resolution_policy(p)
        assert row['unit_price_hkd']=='' and row['price_details'][1]['unit_price_hkd']==''
    finally: prices.ACTIVE_REFERENCE.reset(token)


def test_fallback_writer_identity_edit_invalidates_template_price(monkeypatch):
    from app.api import customer_order as api
    from app.services.customer_order_buzzbee import CustomerOrderWorkbookError
    args=arguments();book=po_book();book.active['W15']=None;book.active['Z15']=None
    args['po_files']=[('PO.xlsx',data(book))]
    ref=catalog(prices.parse_template(filled(('9560-S001',3,'USD','订单单位'))));args['po_price_reference']=ref
    p=api._create_mapped_customer_preview(**args);row=p['rows'][0]
    def failure(**kwargs): raise CustomerOrderWorkbookError('三张表取消单边界不一致')
    monkeypatch.setattr(api,'export_unified_customer_schedule',failure)
    # Real product edit key is exposed by standard readable preview decoration.
    issue=next(i for i in row['issues'] if i.get('edit_field')=='product_no') if any(i.get('edit_field')=='product_no' for i in row['issues']) else None
    if issue is None:
        # Force a native advisory identity finding to exercise the public edit validation.
        original=api.create_unified_customer_preview
        def with_issue(**kw):
            result=original(**kw);result['rows'][0]['issues'].append(dict(code='missing_product_no',field='product_no',severity='warning',message='核对货号'))
            return decorate_manual_resolution_policy(result)
        monkeypatch.setattr(api,'create_unified_customer_preview',with_issue)
        p=api._create_mapped_customer_preview(**args);row=p['rows'][0]
        issue=next(i for i in row['issues'] if i.get('edit_field')=='product_no')
    output,_,resolved=api._export_mapped_customer_schedule(**args,manual_overrides=[dict(row_id=row['id'],issue_key=issue['skip_key'],field='product_no',value='NEW')])
    assert resolved['rows'][0]['product_no']=='NEW'
    assert not resolved['rows'][0].get('unit_price_usd')


def test_casdon_preview_and_export_use_existing_workbook_fx(monkeypatch):
    from test_huadeng_source_prices import casdon, template
    from app.services.huadeng_order_legacy import casdon_po_parser
    from app.services import customer_order_unified as unified
    source=casdon();source.update(unit_price=0,total_usd=0,price_identified=False,amount_identified=False)
    monkeypatch.setattr(casdon_po_parser.CasdonPOParser,'parse',lambda *a:dict(po_number='P-NEW',customer='Test',ship_date='2026-12-01',lines=[source]))
    args=dict(factory_id='huadeng',customer_code='casdon',received_date='2026-12-08',po_files=[('po.pdf',b'fixture')],schedule_file_name='schedule.xlsx',schedule_content=template())
    baseline=unified.create_unified_customer_preview(**args);row=baseline['rows'][0]
    ref=catalog(prices.parse_template(filled((row['product_no'],2,'USD','订单单位'))));ref.update(factory_id='huadeng',customer_code='casdon')
    token=prices.ACTIVE_REFERENCE.set(ref)
    try:
        p=unified.create_unified_customer_preview(**args)
        assert p['rows'][0]['unit_price_usd']=='2'
        assert Decimal(p['rows'][0]['unit_price_hkd'])==Decimal('15.2')
        out,_,resolved=unified.export_unified_customer_schedule(**args)
        assert resolved['rows'][0]['unit_price_usd']=='2' and resolved['rows'][0]['unit_price_hkd']=='15.2'
        wb=openpyxl.load_workbook(BytesIO(out));assert any(c.value==2 for c in wb['接单表']['P'])
    finally:prices.ACTIVE_REFERENCE.reset(token)


def test_caixing_unified_writer_preserves_raw_catalog_price_and_delivery_factor(monkeypatch):
    from app.services import customer_order_caixing as service, customer_order_unified as unified
    from test_customer_order_caixing import PLAYMATES_PO_TEXT
    from test_customer_order_huaxing_unified import template
    monkeypatch.setattr(service,'_extract_pdf_text',lambda *a:PLAYMATES_PO_TEXT)
    records=service.parse_caixing_pdf('x.pdf',b'%PDF synthetic')
    for record in records:record.raw_unit_price_hkd=record.raw_amount_hkd=None
    monkeypatch.setattr(service,'parse_caixing_pdf',lambda *a:deepcopy(records))
    ref=catalog(prices.parse_template(filled(*[(r.product_no,2,'HKD','订单单位') for r in records if r.product_no])))
    ref.update(factory_id='huaxing',customer_code='caixing')
    args=dict(factory_id='huaxing',customer_code='caixing',received_date='2026-12-08',po_files=[('po.pdf',b'%PDF synthetic')],schedule_file_name='schedule.xlsx',schedule_content=data(template('caixing')))
    token=prices.ACTIVE_REFERENCE.set(ref)
    try:
        p=unified.create_unified_customer_preview(**args)
        rid=next(r['id'] for r in p['rows'] if r.get('po_price_source'))
        out,_,result=unified.export_unified_customer_schedule(**args,manual_overrides=[dict(row_id=rid,field='requested_ship_date',value='2026-12-10',issue_key='')])
        row=next(r for r in result['rows'] if r['id']==rid)
        assert Decimal(row['source_unit_price_hkd'])==2
        assert Decimal(row['unit_price_hkd'])==Decimal('1.83')
        w=openpyxl.load_workbook(BytesIO(out))
        assert any(c.value==1.83 for c in w['接单表']['N'])
    finally:prices.ACTIVE_REFERENCE.reset(token)


def test_price_source_survives_ledger_save_and_new_session(db):
    from sqlalchemy.orm import Session
    from app.services import customer_order_ledger as ledger
    args=arguments(factory='huaxing');book=po_book();book.active['W15']=None;book.active['Z15']=None
    args['po_files']=[('PO.xlsx',data(book))]
    ref=catalog(prices.parse_template(filled(('9560-S001',3.125,'USD','订单单位'))));ref['factory_id']='huaxing'
    args['po_price_reference']=ref
    p=_create_mapped_customer_preview(**args)
    saved=ledger.import_preview(db,preview=p,files=[('PO.xlsx',data(book),'formal')],source_kind='formal',actor='synthetic',reason='验证',controls={})
    db.commit()
    with Session(db.get_bind()) as other:
        line=ledger.get_line(other,'huaxing',saved['items'][0]['id'])
        assert line.data['unit_price_usd']=='3.125'
        assert '版本1' in line.data['lineage']['unit_price_usd']
        assert line.data['po_price_source']


def test_catalog_change_during_worker_rejects_stale_result(monkeypatch):
    import asyncio
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from app.models.buzzbee_schedule import BuzzBeeScheduleBook
    from app.api.customer_order import run_schedule_job
    from fastapi import HTTPException
    database=create_engine('sqlite://');BuzzBeeScheduleBook.__table__.create(database)
    counter=iter([catalog(),{**catalog(),'revision':2}])
    monkeypatch.setattr(prices,'snapshot',lambda *a:next(counter))
    async def runner(*a,**kw):return {'rows':[]}
    with Session(database) as session, pytest.raises(HTTPException) as failure:
        asyncio.run(run_schedule_job(lambda:None,db=session,runner=runner,factory_id='huakang-a',customer_code='zuru',schedule_content=b'fixture'))
    assert failure.value.status_code==409


def test_price_migration_upgrade_roundtrip_and_downgrade():
    import runpy
    from pathlib import Path
    from sqlalchemy import create_engine, inspect
    from sqlalchemy.orm import Session
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from app.models.customer_order_prices import CustomerPOPriceReference
    migration=runpy.run_path(str(Path(__file__).parents[1]/'alembic/versions/20261208_customer_po_prices.py'))
    database=create_engine('sqlite://')
    with database.begin() as connection, Operations.context(MigrationContext.configure(connection)):
        migration['upgrade']()
    with Session(database) as session:
        session.add(CustomerPOPriceReference(factory_id='huakang-a',customer_code='zuru',revision=1,file_name='p.xlsx',sha256='a'*64,actor='test',created_at='2026-12-08',entries=catalog()['entries'],content=b'file'))
        session.commit()
    with Session(database) as session:
        assert prices.snapshot(session,'huakang-a','zuru')['entries'][0]['price']=='2.125'
        assert prices.snapshot(session,'huaxing','zuru')['revision']==0
    with database.begin() as connection, Operations.context(MigrationContext.configure(connection)):
        migration['downgrade']()
    assert 'customer_po_price_references' not in inspect(database).get_table_names()


def test_buzzbee_reference_precedes_historical_schedule_price():
    from test_customer_order_buzzbee import build_wmc_po, build_schedule
    from app.services import customer_order_buzzbee as service
    ref=catalog(prices.parse_template(filled(('67771',2,'HKD','订单单位'))));ref.update(factory_id='huaxing',customer_code='buzzbee')
    token=prices.ACTIVE_REFERENCE.set(ref)
    try:
        args=dict(factory_id='huaxing',received_date='2026-12-08',po_files=[('po.xlsx',build_wmc_po())],schedule_file_name='schedule.xlsx',schedule_content=build_schedule())
        p=service.create_buzzbee_batch_preview(**args);decorate_manual_resolution_policy(p)
        assert p['rows'][0]['unit_price_hkd']=='2' and Decimal(p['rows'][0]['amount_hkd'])==6000
        out,_,resolved=service.export_buzzbee_batch_schedule(**args)
        assert resolved['rows'][0]['unit_price_hkd']=='2'
    finally:prices.ACTIVE_REFERENCE.reset(token)


def test_ubtech_customer_rmb_price_never_fills_factory_hkd(monkeypatch):
    from test_customer_order_ubtech import mock_pdf,args
    from app.services import customer_order_unified as service
    mock_pdf(monkeypatch)
    ref=catalog(prices.parse_template(filled(('3090000764',2,'HKD','订单单位'))));ref.update(factory_id='huakang-d',customer_code='ubtech')
    token=prices.ACTIVE_REFERENCE.set(ref)
    try:
        out,_,p=service.export_unified_customer_schedule(**args())
        row=p['rows'][0]
        assert row['_ubtech_price_rmb']=='17.7700' and not row['unit_price_hkd']
        assert not row.get('po_price_source')
        w=openpyxl.load_workbook(BytesIO(out));assert w['接单表']['N6'].value is None
    finally:prices.ACTIVE_REFERENCE.reset(token)


def test_original_amount_survives_unified_writer(monkeypatch):
    from app.services import customer_order_unified as service
    from test_customer_order_huaxing_unified import template
    row=preview(_zuru_currency='',unit_price_hkd='',amount_hkd='310',_huaxing_customer='maxx')['rows'][0]
    row.update(reference_no='PO1',contract_no='',status='warning',status_label='提醒',row_role='detail',item_sheet_name='ITEM表')
    ref=catalog(prices.parse_template(filled(('001-A',2.125,'HKD','订单单位'))));ref.update(factory_id='huaxing',customer_code='maxx')
    monkeypatch.setattr(service,'_create_customer_rows',lambda *a,**k:([deepcopy(row)],[],'synthetic'))
    token=prices.ACTIVE_REFERENCE.set(ref)
    try:
        out,_,resolved=service.export_unified_customer_schedule(customer_code='maxx',factory_id='huaxing',received_date='2026-12-08',po_files=[('po.pdf',b'fixture')],schedule_file_name='s.xlsx',schedule_content=data(template('maxx')))
        assert resolved['rows'][0]['amount_hkd']=='310'
        w=openpyxl.load_workbook(BytesIO(out))
        assert any(c.value==310 for c in w['接单表']['O'])
    finally:prices.ACTIVE_REFERENCE.reset(token)


def test_unified_history_does_not_override_catalog_or_original_amount():
    from app.services.customer_order_unified import _enrich_row, UnifiedHistoryRow
    history=UnifiedHistoryRow(row=4,product_no='001-A',customer_name='Buyer',unit_price_hkd='8')
    p=preview(_zuru_currency='',amount_hkd='310');row=p['rows'][0]
    _enrich_row(row,[history],'Buyer')
    assert row['unit_price_hkd']=='8' and row['amount_hkd']=='310'
    token=prices.ACTIVE_REFERENCE.set(catalog(prices.parse_template(filled(('001-A',2,'HKD','订单单位')))))
    try:
        decorate_manual_resolution_policy(p)
        assert row['unit_price_hkd']=='2' and row['amount_hkd']=='310'
    finally:prices.ACTIVE_REFERENCE.reset(token)


def test_jp_reference_keeps_factory_price_separate():
    p=preview(_zuru_currency='',unit_price_hkd='10',amount_hkd='1000');p.update(factory_id='huakang-c',customer_code='jp')
    ref=catalog(prices.parse_template(filled(('001-A',2,'USD','订单单位'))));ref.update(factory_id='huakang-c',customer_code='jp')
    token=prices.ACTIVE_REFERENCE.set(ref)
    try:
        decorate_manual_resolution_policy(p);row=p['rows'][0]
        assert row['unit_price_hkd']=='10' and row['amount_hkd']=='1000'
        assert row['po_price_values']['unit_price_usd']=='2'
        assert prices.supplement_sheets(p)[0][1][1][3]=='2'
        apply_overrides_to_preview(p,[dict(row_id='r',field='product_no',value='OTHER')])
        assert not row['po_price_source']
    finally:prices.ACTIVE_REFERENCE.reset(token)


def test_360_distinguishes_rl_and_oh_prices_without_changing_factory_fields():
    def price(amount, contract):
        return ('001-A', amount, 'USD', '订单单位', '', '00001', '', '', '', contract)

    entries = prices.parse_template(filled(price(6.891, 'RL-765431-10'), price(6.85, 'OH-019')))
    reference = catalog(entries)
    reference.update(factory_id='huakang-a', customer_code='360')
    token = prices.ACTIVE_REFERENCE.set(reference)
    try:
        def priced_order(contract, oh='', usd=None):
            p = preview(contract_no=contract, customer_release_no=oh, unit_price_usd=usd,
                        unit_price_hkd='52.9416', amount_hkd='5294.16')
            p['customer_code'] = '360'
            decorate_manual_resolution_policy(p)
            row = p['rows'][0]
            assert row['unit_price_hkd'] == '52.9416' and row['amount_hkd'] == '5294.16'
            assert row['unit_price_usd'] == usd
            return p, row

        p, row = priced_order('RL-765431-10')
        assert row['po_price_values']['unit_price_usd'] == '6.891'
        assert row['po_price_values']['amount_usd'] == '689.10'
        assert 'RL-765431-10' in row['po_price_source']
        assert prices.supplement_sheets(p)[0][1][1][-1] == 'RL-765431-10'
        assert priced_order('RL-765431-19', 'OH-019')[1]['po_price_values']['unit_price_usd'] == '6.85'

        for unmatched in ('RL-765431-1', 'RL-765431-100', ''):
            p, row = priced_order(unmatched)
            assert 'po_price_values' not in row
            assert any(i['code'] == 'po_price_release_unmatched' for i in row['issues'])
            assert p['summary']['blocked'] == 0

        original = priced_order('RL-765431-10', usd='0')[1]
        assert original['unit_price_usd'] == '0'
        assert 'po_price_source' not in original and 'po_price_values' not in original

        p, row = priced_order('RL-765431-10', 'OH-019')
        assert 'po_price_values' not in row
        assert any(i['code'] == 'po_price_ambiguous' for i in row['issues'])
        assert p['summary']['blocked'] == 0

        entries.extend(prices.parse_template(filled(price(7.25, ''))))
        assert priced_order('RL-765431-10')[1]['po_price_source'].endswith(
            '正式合同号 RL-765431-10；独立客户PO价格，原排期出厂价保留')
        p, row = priced_order('RL-765431-11')
        assert 'po_price_values' not in row
        p, row = priced_order('RL-765431-10')
        apply_overrides_to_preview(p, [dict(row_id='r', field='quantity', value='200')])
        assert row['po_price_values']['amount_usd'] == '1378.20'
        apply_overrides_to_preview(p, [dict(row_id='r', field='contract_no', value='RL-765431-11')])
        assert 'po_price_source' not in row and 'po_price_values' not in row
        entries[:] = prices.parse_template(filled(price(7.25, '')))
        p, row = priced_order('RL-765431-10')
        assert 'po_price_values' not in row
        assert any(i['code'] == 'po_price_release_unmatched' for i in row['issues'])
    finally:
        prices.ACTIVE_REFERENCE.reset(token)


@pytest.mark.parametrize('factory', ['huaxing', 'huakang-d'])
def test_disney_reference_requires_customer_po(factory):
    entries = prices.parse_template(filled(
        ('001-A', 2.50, 'USD', '订单单位'),
        ('001-A', 6.875, 'USD', '订单单位', '', '00001'),
        ('001-A', 7.425, 'USD', '订单单位', '', '00002'),
    ))
    token = prices.ACTIVE_REFERENCE.set({**catalog(entries), 'factory_id': factory, 'customer_code': 'disney'})
    try:
        for po, expected in [('00001', '6.875'), ('00002', '7.425'), ('00003', None), ('', None)]:
            p = preview(po_no=po, unit_price_hkd='9.5')
            p.update(factory_id=factory, customer_code='disney')
            decorate_manual_resolution_policy(p)
            assert p['rows'][0].get('unit_price_usd') == expected
            assert p['rows'][0]['unit_price_hkd'] == '9.5'
            assert p['summary']['blocked'] == 0
        p = preview(unit_price_usd='0')
        p.update(factory_id=factory, customer_code='disney')
        decorate_manual_resolution_policy(p)
        assert p['rows'][0]['unit_price_usd'] == '0'
    finally:
        prices.ACTIVE_REFERENCE.reset(token)


@pytest.mark.parametrize('ambiguous_history', [False, True])
def test_360_added_reference_price_requires_unique_linked_po(db, ambiguous_history):
    from app.services import customer_order_ledger as ledger

    contract = 'RL-765431-10'
    original = preview(contract_no=contract, reference_no=contract, source_po_file_name='OH.pdf')
    original['customer_code'] = '360'
    files = [('OH.pdf', b'same source PO', 'formal')]
    second_file = ('OH.pdf', b'different source PO', 'formal')

    def save(payload, sources=files):
        return ledger.import_preview(db, preview=payload, files=sources, source_kind='formal',
                                     actor='test', reason='测试复用记录', controls={})

    old = save(original, [*files, second_file] if ambiguous_history else files)
    assert old['created_count'] == 1
    assert 'po_price_values' not in old['items'][0].get('data', {})

    reference = catalog(prices.parse_template(filled(('001-A', 6.891, 'USD', '订单单位',
                                                       '', '00001', '', '', '', contract))))
    reference['customer_code'] = '360'
    token = prices.ACTIVE_REFERENCE.set(reference)
    try:
        supplemented = deepcopy(original)
        decorate_manual_resolution_policy(supplemented)
        assert supplemented['rows'][0]['po_price_values']['unit_price_usd'] == '6.891'

        if ambiguous_history:
            replay = save(supplemented, [second_file])
            assert (replay['created_count'], replay['existing_count']) == (1, 0)
            assert replay['items'][0]['id'] != old['items'][0]['id']
            return
        replay = save(supplemented)
        assert (replay['created_count'], replay['existing_count']) == (0, 1)
        assert replay['items'][0]['id'] == old['items'][0]['id']
        assert any('同一原件已保存' in warning for warning in replay['warnings'])
        stored = ledger.get_line(db, 'huakang-a', old['items'][0]['id'])
        assert 'po_price_values' not in stored.data and stored.version == 1 and stored.quantity == 100

        changed = deepcopy(supplemented)
        changed['rows'][0]['quantity'] = '110'
        assert save(changed)['created_count'] == 1
        assert save(supplemented, [second_file])['created_count'] == 1
    finally:
        prices.ACTIVE_REFERENCE.reset(token)


def test_legacy_caixing_adds_supplement_sheet_before_its_existing_conversion(monkeypatch):
    from app.services import customer_order_caixing as service
    from test_customer_order_caixing import PLAYMATES_PO_TEXT,build_caixing_schedule
    monkeypatch.setattr(service,'_extract_pdf_text',lambda *a:PLAYMATES_PO_TEXT)
    records=service.parse_caixing_pdf('x.pdf',b'%PDF synthetic')
    for record in records:record.raw_unit_price_hkd=record.raw_amount_hkd=None
    monkeypatch.setattr(service,'parse_caixing_pdf',lambda *a:deepcopy(records))
    monkeypatch.setattr(service,'_prepare_caixing_schedule',lambda *a:service.PreparedCaixingSchedule(build_caixing_schedule(),False,True))
    converted=[]
    def convert(content,**kwargs):converted.append(content);return b'synthetic-xls'
    monkeypatch.setattr(service,'convert_xlsx_to_legacy_xls',convert)
    ref=catalog(prices.parse_template(filled(*[(r.product_no,2,'HKD','订单单位') for r in records if r.product_no])));ref.update(factory_id='huaxing',customer_code='caixing')
    token=prices.ACTIVE_REFERENCE.set(ref)
    try:
        service.export_caixing_batch_schedule(factory_id='huaxing',received_date='2026-12-08',po_files=[('p.pdf',b'fixture')],schedule_file_name='s.xls',schedule_content=b'fixture')
        w=openpyxl.load_workbook(BytesIO(converted[0]));assert 'PO单价补入明细' in w.sheetnames
        assert any('2*0.955' in str(c.value) for s in w for c in s._cells.values())
    finally:prices.ACTIVE_REFERENCE.reset(token)


@pytest.mark.parametrize('native', [True,False])
def test_zuru_preview_export_and_saved_source_are_consistent(native):
    from test_customer_order_zuru_unified import args as unified_args
    args=arguments() if native else unified_args()
    book=po_book();book.active['W15']=None;book.active['Z15']=None
    args['po_files']=[('PO.xlsx',data(book))]
    ref=catalog(prices.parse_template(filled(('9560-S001',3.125,'USD','订单单位'))))
    ref['factory_id']=args['factory_id']
    args['po_price_reference']=ref
    p=_create_mapped_customer_preview(**args)
    assert p['rows'][0]['unit_price_usd']=='3.125'
    assert Decimal(p['rows'][1]['unit_price_usd'])==Decimal('2.5')
    output,_,resolved=_export_mapped_customer_schedule(**args)
    assert Decimal(resolved['rows'][0]['amount_usd'])==Decimal('312.50')
    assert _preview_fingerprint(p,args['received_date'])==_preview_fingerprint(resolved,args['received_date'])
    wb=openpyxl.load_workbook(BytesIO(output))
    assert 'PO单价补入明细' in wb.sheetnames
    assert '3.125' in [str(c.value) for c in wb['PO单价补入明细'][2]]
    if native: assert wb['新单数据']['Q2'].value==3.125
    other=deepcopy(p);other['po_price_reference']['revision']=2
    assert _preview_fingerprint(other,args['received_date'])!=_preview_fingerprint(p,args['received_date'])


def test_api_scope_permissions_atomic_replace_and_revision(accounts, monkeypatch):
    client=accounts('prices-sales',factory='huakang-a')
    client._transport.raise_server_exceptions = True
    from app.services import business_authz
    monkeypatch.setattr(business_authz.settings, 'authz_mode', 'enforce')
    base='/api/customer-order-prices/zuru'
    query={'factory_id':'huakang-a'}
    assert client.get(base,params=query).json()['revision']==0
    headers={'X-Customer-PO-Prices':'1'}
    def upload(content,rev=0): return client.post(base,data={**query,'expected_revision':rev},files={'file':('price.xlsx',content)},headers=headers)
    original=filled()
    response=upload(original);assert response.status_code==200,response.text
    assert response.json()['count']==1
    assert upload(filled()).status_code==409
    assert upload(filled(('bad',-1,'USD','订单单位')),1).status_code==400
    assert client.get(base,params=query).json()['revision']==1
    assert client.get(base+'/current',params=query).content==original
    # The standard sales position has explicit cross-factory read rights. References remain separate.
    other=client.get(base,params={'factory_id':'huaxing'});assert other.status_code==200
    assert other.json()['count']==0 and not other.json()['can_write']
    assert client.post(base,data={'factory_id':'huaxing','expected_revision':0},files={'file':('price.xlsx',original)},headers=headers).status_code==403
    assert client.get('/api/customer-order-prices/disney',params=query).status_code==400
    assert client.post(base,data={**query,'expected_revision':1},files={'file':('price.xlsx',filled())}).status_code==403
    assert client.get(base+'/template',params=query).content==prices.TEMPLATE.read_bytes()
    from test_customer_order_zuru_api import actor
    from app.services.auth import get_current_user
    client.app.dependency_overrides[get_current_user] = lambda: actor(factory='huakang-a')
    try:
        assert client.get(base,params={'factory_id':'huaxing'}).status_code==403
        assert client.post(base,data={**query,'expected_revision':1},files={'file':('price.xlsx',original)},headers=headers).status_code==403
    finally: client.app.dependency_overrides.pop(get_current_user)
