"""Huakang C native PO intake with isolated cutting fixtures."""
from io import BytesIO

import openpyxl
import pytest
from reportlab.pdfgen.canvas import Canvas

from app.api import customer_order, customer_order_ledger
from app.core.config import settings
from app.services import customer_order_unified as unified
from test_cutting_customer_po_trial import (
    BASE, FACTORY, LEDGER, SCOPE, add_trial_roles, client, flow, login, ok, role_flow,
)
from test_customer_order_zuru_unified import data, po_book, template
from test_jakks_supplementary_contract import contract_text, workbook_bytes
from test_zuru_original_summary import original_book


@pytest.mark.parametrize('code', ['jakks', 'zuru'])
@pytest.mark.parametrize('operation', [unified.create_unified_customer_preview, unified.export_unified_customer_schedule])
def test_direct_worker_rejects_c_trial_by_default(code, operation):
    with pytest.raises(unified.CustomerOrderUnifiedError, match='不属于当前厂区'):
        operation(factory_id=FACTORY, customer_code=code, received_date='2026-12-01',
                  po_files=[('PO.xlsx', data(po_book()))], schedule_file_name='weekly.xlsx',
                  schedule_content=data(original_book()))


def test_zuru_unified_schedule_preserves_currency_and_line_numbers():
    output, _, preview = unified.export_unified_customer_schedule(
        factory_id=FACTORY, customer_code='zuru', cutting_intake=True, received_date='2026-12-01',
        po_files=[('PO.xlsx', data(po_book()))], schedule_file_name='schedule.xlsx',
        schedule_content=template())
    assert preview['factory_id'] == FACTORY
    book = openpyxl.load_workbook(BytesIO(output))
    assert book['ITEM表']['E5'].value == '4500999001-10'
    for sheet in ('接单表', '正单评审表'):
        assert book[sheet]['N5'].value is None and book[sheet]['P5'].value == 2.5


def contract_pdf(formal=True):
    output = BytesIO()
    pdf = Canvas(output)
    pdf.setFont('Helvetica', 10)
    for index, line in enumerate(contract_text(formal=formal).splitlines()):
        pdf.drawString(30, 780 - index * 16, line)
    pdf.save()
    return output.getvalue()


@pytest.mark.parametrize(('code', 'item', 'count'), [
    ('zuru', '9560-S001', 2), ('jakks', '416984-PB', 1),
])
def test_native_import_to_cutting(role_flow, monkeypatch, code, item, count):
    p = role_flow
    p.app.include_router(customer_order.router)
    p.app.include_router(customer_order_ledger.router)
    add_trial_roles(p.engine)
    from app.models.buzzbee_schedule import BuzzBeeScheduleBook
    BuzzBeeScheduleBook.__table__.create(p.engine, checkfirst=True)
    login(p, 'engineering')
    preview = f'/api/customer-orders/{code}/preview-batch'
    save = LEDGER + '/imports/' + code
    form = dict(factory_id=FACTORY, received_date='2026-12-01')
    if code == 'zuru':
        files = [('po_files', ('PO.xlsx', data(po_book()))),
                 ('schedule_file', ('weekly.xlsx', data(original_book()))),
                 ('schedule_files', ('items.xlsx', data(original_book(role='item'))))]
    else:
        files = [('po_files', ('formal.pdf', contract_pdf())),
                 ('schedule_file', ('schedule.xlsx', workbook_bytes()))]
    monkeypatch.setattr(settings, 'cutting_ops_enabled', False)
    assert p.post(preview, data=form, files=files).status_code == 400
    monkeypatch.setattr(settings, 'cutting_ops_enabled', True)
    # D has its own ZURU intake. A C-only user must still be denied.
    denied = p.post(preview, data=dict(form, factory_id='huakang-d'), files=files)
    assert denied.status_code == (403 if code == 'zuru' else 400)
    origin = 'huakang-a' if code == 'zuru' else 'huadeng'
    assert p.post(preview, data=dict(form, factory_id=origin), files=files).status_code == 403
    pre = ok(p.post(preview, data=form, files=files))
    assert pre['factory_id'] == FACTORY and pre['customer_code'] == code
    assert pre['input_template'].startswith('HUAKANG_C_' + code.upper())
    assert pre['summary']['total'] == count and pre['summary']['blocked'] == 0
    form.update(confirmed='true', preview_fingerprint=pre['preview_fingerprint'])
    assert p.post(save, data=dict(form, received_date='2026-12-02'), files=files).status_code == 409
    monkeypatch.setattr(settings, 'cutting_ops_enabled', False)
    assert p.post(save, data=form, files=files).status_code == 400
    monkeypatch.setattr(settings, 'cutting_ops_enabled', True)
    missing_schedule = p.post(save, data=form, files=[files[0]])
    assert missing_schedule.status_code == 400 and '配套排期' in missing_schedule.text
    result = ok(p.post(save, data=form, files=files))
    assert pre.get('warehouse_sync') is None and result['warehouse_sync'] is None
    assert result['created_count'] == count
    line = next(row for row in result['items'] if row['product_no'] == item)
    assert line['customer_name'] == code.upper() and line['factory_id'] == FACTORY
    assert ok(p.post(save, data=form, files=files))['created_count'] == 0
    url = LEDGER + '/lines/' + line['id'] + '/dispatch' + SCOPE
    ok(p.post(url, json={'expected_revision': line['revision'], 'recipients': ['cutting']}))
    login(p, 'clerk')
    assert p.post(preview, data=form, files=files).status_code == 403
    order = ok(p.get(BASE + '/orders/' + line['id'] + SCOPE))
    snapshot = order['current']['data']['order']
    assert snapshot['customer_name'] == code.upper() and snapshot['product_no'] == item
    assert 'unit_price_hkd' not in snapshot and 'unit_price_usd' not in snapshot


def test_jakks_supplement_formal_and_cancellation():
    def export(name, schedule, formal=True):
        return unified.export_unified_customer_schedule(
            factory_id=FACTORY, customer_code='jakks', cutting_intake=True, received_date='2026-12-01',
            po_files=[(name, contract_pdf(formal))], schedule_file_name='schedule.xlsx',
            schedule_content=schedule)[0]

    supplement = export('contract-SUP.pdf', workbook_bytes(), False)
    formal = export('contract.pdf', supplement)
    cancelled = export('contract-CXL.pdf', formal)
    for content, cancelled_expected in [(formal, False), (cancelled, True)]:
        rows = unified.read_unified_history(content, factory_id=FACTORY, customer_code='jakks')
        matches = [row for row in rows if row.contract_no == '811784']
        assert len(matches) == 1 and (matches[0].order_type == '取消单') == cancelled_expected
