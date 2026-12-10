"""Explicit domestic ZURU currency survives the same import/export pipeline."""
from io import BytesIO
from decimal import Decimal
import openpyxl
import pytest
from app.services import customer_order_zuru as zuru, customer_order_unified as unified
from app.services import customer_order_ledger as ledger
from app.schemas.customer_order import CustomerOrderImportPreviewOut
from app.schemas.customer_order_ledger import AmendIn
from test_customer_order_zuru_pdf import sample_pdf
from test_customer_order_zuru_unified import args, po_book, data
from test_zuru_original_summary import arguments
from test_customer_order_ledger import db, engine
from test_customer_order_zuru_api import client


def cny_pdf(**kwargs):
    return sample_pdf(currency='CNY', po_label='ZURU PO#', **kwargs)


@pytest.mark.parametrize('format', ['pdf', 'xlsx'])
def test_cny_explicit_header_identity_and_original_amount(format):
    if format == 'pdf':
        content = cny_pdf(contact='Yam Example')
    else:
        book = po_book()
        book.active['A6'] = 'ZURU PO#'
        book.active['W13'], book.active['Z13'] = 'Price CNY', 'Total CNY'
        content = data(book)
    result = zuru.parse_po('source.'+format, content)
    assert result['currency'] == 'CNY'
    assert len(result['lines']) == 2
    assert sum(Decimal(str(line['amount'])) for line in result['lines']) == 750
    rows, _, _ = zuru.create_rows([('source.'+format, content)], '2026-12-02', [])
    assert rows[0]['unit_price_cny'] == '2.5' and rows[0]['amount_cny'] == '250.0'
    assert rows[0]['unit_price_usd'] == rows[0]['amount_usd'] == rows[0]['unit_price_hkd'] == ''
    assert 'CNY' in rows[0]['lineage']['unit_price_cny']
    if format == 'pdf':
        assert result['merchandiser'] == 'Yam Example'


@pytest.mark.parametrize('format', ['pdf','xlsx'])
def test_cannot_mix_price_and_total_currencies(format):
    if format == 'pdf':
        content = sample_pdf(currency='USD',total_currency='CNY')
    else:
        book = po_book();book.active['Z13']='Total CNY';content=data(book)
    with pytest.raises(ValueError,match='多种币种'):
        zuru.parse_po('mixed.'+format,content)


def test_cny_totals_and_detail_math_remain_strict():
    with pytest.raises(ValueError,match='总计'):
        zuru.parse_po('bad.pdf',cny_pdf(bad_total=True))
    with pytest.raises(ValueError,match='单价与金额不符'):
        zuru.parse_po('bad.pdf',cny_pdf(first_values={9:'251'}))
    result = zuru.parse_po('rounding.pdf', cny_pdf(qty=2400,first_values={7:'322.9279',9:'775026.90'}))
    assert result['lines'][0]['amount'] == 775026.9


@pytest.mark.parametrize('native', [False, True])
def test_cny_preview_schema_and_export_use_separate_price_sheet(native):
    params = arguments() if native else args()
    params['po_files'] = [('domestic.pdf',cny_pdf()),('foreign.pdf',sample_pdf())]
    output, _, preview = unified.export_unified_customer_schedule(**params)
    schema = CustomerOrderImportPreviewOut.model_validate({**preview,'preview_fingerprint':'test'})
    assert schema.rows[0].unit_price_cny == '2.5'
    assert schema.rows[0].unit_price_usd == ''
    workbook = openpyxl.load_workbook(BytesIO(output))
    sheet=workbook['ZURU人民币价格明细']
    assert sheet['E1'].value=='单价CNY' and sheet['F1'].value=='金额CNY'
    assert sheet['E2'].value == 2.5 and sheet['F2'].value == 250
    if native:
        assert workbook['新单数据']['Q2'].value is None and workbook['新单数据'].max_column==18
    # Source identity remains original PO+Line even when documents disagree on currency.
    assert preview['rows'][0]['reference_no']=='4500999111-10'


def test_cny_quantity_override_invalidates_printed_total_and_warning():
    params=arguments();params['po_files']=[('domestic.pdf',cny_pdf())]
    preview=unified.create_unified_customer_preview(**params)
    row_id=preview['rows'][0]['id']
    output, _, result=unified.export_unified_customer_schedule(**params,manual_overrides=[dict(row_id=row_id,issue_key='x',field='quantity',value='120')])
    assert result['rows'][0]['amount_cny']==''
    assert any('金额：待核对' in issue['message'] for issue in result['rows'][0]['issues'])
    sheet=openpyxl.load_workbook(BytesIO(output))['ZURU人民币价格明细']
    assert sheet['D2'].value==120 and sheet['F2'].value is None
    assert result['rows'][0]['amount_usd']==''


def test_cny_ledger_repeat_save_and_quantity_amendment(db):
    params=arguments();params['po_files']=[('domestic.pdf',cny_pdf())]
    preview=unified.create_unified_customer_preview(**params)
    kwargs=dict(preview=preview,files=[('domestic.pdf',cny_pdf(),'formal')],source_kind='formal',actor='test',reason='confirmed',controls={})
    result=ledger.import_preview(db,**kwargs);db.commit()
    assert result['created_count']==2
    assert ledger.import_preview(db,**kwargs)['created_count']==0
    line=ledger.get_line(db,'huakang-a',result['items'][0]['id'])
    assert line.data['amount_cny']=='250.0' and line.data['amount_usd']==''
    ledger.amend(db,line,AmendIn(expected_revision=line.revision,quantity='120',requested_ship_date=line.data['requested_ship_date'],note='',reason='new quantity'),'test')
    assert line.data['amount_cny']=='' and line.data['unit_price_cny']=='2.5'


def test_cny_missing_price_still_keeps_explicit_currency_and_amount():
    result=zuru.parse_po('no-price.pdf',cny_pdf(omit=(7,)))
    assert result['currency']=='CNY' and result['lines'][0]['price'] is None
    assert result['lines'][0]['amount']==250



@pytest.mark.parametrize('currency', ['USD', 'CNY'])
def test_native_template_price_keeps_document_total_and_explains_price_source(currency):
    from app.api.customer_order import _create_mapped_customer_preview, _export_mapped_customer_schedule, _preview_fingerprint
    from app.services import customer_order_prices as prices
    from test_customer_order_prices import catalog, filled

    params = arguments(factory='huaxing')
    # Printed totals remain available even though the unit-price column is absent.
    params['po_files'] = [('amount-only.pdf', sample_pdf(omit=(7,), currency=currency))]
    entries = prices.parse_template(filled(('9560-S.001', 3.125, currency, '订单单位')))
    params['po_price_reference'] = {**catalog(entries), 'factory_id': 'huaxing'}

    preview = _create_mapped_customer_preview(**params)
    content, _, exported = _export_mapped_customer_schedule(**params)
    assert _preview_fingerprint(preview, params['received_date']) == _preview_fingerprint(exported, params['received_date'])
    currency_key = currency.lower()
    for result in (preview, exported):
        row = result['rows'][0]
        assert Decimal(row[f'unit_price_{currency_key}']) == Decimal('3.125')
        assert Decimal(row[f'amount_{currency_key}']) == Decimal('250')
        assert f'Total {currency}原金额' in row['lineage'][f'amount_{currency_key}']
        assert sum(issue['code'] == 'po_price_source_amount_conflict' for issue in row['issues']) == 1
        if currency == 'CNY':
            notice = next(issue['message'] for issue in row['issues'] if issue['code'] == 'zuru_cny_source')
            assert '单价 3.125 来自 PO 单价参照' in notice and '原单金额 250' in notice
            assert row['unit_price_usd'] == row['unit_price_hkd'] == ''

    workbook = openpyxl.load_workbook(BytesIO(content))
    try:
        if currency == 'CNY':
            sheet = workbook['ZURU人民币价格明细']
            assert (sheet['E2'].value, sheet['F2'].value) == (3.125, 250)
            assert workbook['新单数据']['Q2'].value is None
        else:
            sheet = workbook['新单数据']
            assert (sheet['Q2'].value, sheet['R2'].value) == (3.125, 250)
    finally:
        workbook.close()


def test_usd_reimport_after_upgrade_does_not_create_new_currency_variants(db):
    from copy import deepcopy
    preview=unified.create_unified_customer_preview(**arguments())
    old=deepcopy(preview)
    for row in old['rows']:
        row.pop('unit_price_cny',None); row.pop('amount_cny',None)
    common=dict(files=[('PO.xlsx',data(po_book()),'formal')],source_kind='formal',actor='test',reason='confirmed',controls={})
    assert ledger.import_preview(db,preview=old,**common)['created_count']==2
    db.commit()
    assert ledger.import_preview(db,preview=preview,**common)['created_count']==0


def test_cny_production_http_schema_and_export(client):
    params=args(); params['po_files']=[('domestic.pdf',cny_pdf())]
    files=[('po_files',params['po_files'][0]),('schedule_file',(params['schedule_file_name'],params['schedule_content']))]
    fields=dict(factory_id='huaxing',received_date='2026-12-02')
    response=client.post('/api/customer-orders/zuru/preview-batch',data=fields,files=files)
    assert response.status_code==200,response.text
    preview=response.json()
    assert preview['rows'][0]['amount_cny']=='250.0' and preview['rows'][0]['amount_usd']==''
    response=client.post('/api/customer-orders/zuru/export-batch',data={**fields,'confirmed':'true','preview_fingerprint':preview['preview_fingerprint']},files=files)
    assert response.status_code==200,response.text
    assert openpyxl.load_workbook(BytesIO(response.content))['ZURU人民币价格明细']['F2'].value==250


@pytest.mark.parametrize('change', ['', 'other-source', 'manual-contact', 'incoming-contact', 'quantity'])
@pytest.mark.parametrize('contact_label', ['From:', 'From'])
def test_contact_parser_upgrade_only_reuses_same_original_and_same_business_facts(db,change,contact_label):
    from copy import deepcopy
    content=sample_pdf(contact='Kelly Example',contact_label=contact_label)
    legacy='Kelly Example USA,USA,USA' if contact_label.endswith(':') else ''
    params=arguments();params['po_files']=[('old.pdf',content)]
    preview=unified.create_unified_customer_preview(**params)
    old=deepcopy(preview)
    for row in old['rows']:
        assert row['_zuru_legacy_merchandiser']==legacy
        row['merchandiser']='Manually assigned' if change=='manual-contact' else row['_zuru_legacy_merchandiser']
    common=dict(source_kind='formal',actor='test',reason='confirmed',controls={})
    first=ledger.import_preview(db,preview=old,files=[('old.pdf',content,'formal')],**common)
    db.commit()
    if change=='other-source':
        content=content + b'\n% alternate file bytes\n'
        params['po_files']=[('new.pdf',content)]
        preview=unified.create_unified_customer_preview(**params)
    if change=='incoming-contact':
        for row in preview['rows']: row['merchandiser']='User changed current contact'
    if change=='quantity':
        for row in preview['rows']: row['quantity']=str(int(row['quantity'])+4)
    result=ledger.import_preview(db,preview=preview,files=[('renamed.pdf',content,'formal')],**common)
    assert result['created_count']==(2 if change else 0)
    original=ledger.get_line(db,'huakang-a',first['items'][0]['id'])
    assert original.version==1
    assert original.data['merchandiser']==('Manually assigned' if change=='manual-contact' else legacy)
