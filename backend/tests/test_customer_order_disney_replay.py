"""Restoring omitted source USD prices must not duplicate a saved Disney PO."""
from copy import deepcopy
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.services import customer_order_unified as unified, customer_order_ledger as ledger
from test_customer_order_disney_factory import arguments, disney_po
from test_customer_order_ledger import db, engine


@pytest.mark.parametrize('factory', ['huaxing', 'huakang-d'])
@pytest.mark.parametrize('change', ['', 'cancelled', 'quantity', 'old-manual-usd',
    'new-manual-usd', 'old-manual-hkd', 'new-manual-factory', 'other-source', 'no-link', 'other-filename', 'other-customer'])
def test_disney_source_price_replay_preserves_history(db, factory, change):
    filename, content = disney_po()[0]
    args = arguments(factory, [(filename, content)])
    preview = unified.create_unified_customer_preview(**args)
    row = preview['rows'][0]
    old = deepcopy(preview)
    for key in ('unit_price_usd', 'amount_usd', 'factory_unit_price_hkd', 'factory_amount_hkd'):
        old['rows'][0].pop(key, None)
    if change == 'old-manual-usd': old['rows'][0]['unit_price_usd'] = '100'
    if change == 'old-manual-hkd': old['rows'][0]['unit_price_hkd'] = '100'
    if change == 'other-customer': old['customer_code'] = preview['customer_code'] = 'simba'
    common = dict(source_kind='formal', actor='test', reason='confirmed', controls={})
    first = ledger.import_preview(db, preview=old,
        files=[] if change == 'no-link' else [(filename, content, 'formal')], **common)
    db.commit()
    line = ledger.get_line(db, factory, first['items'][0]['id'])
    saved = deepcopy(line.data)
    line.shipped_quantity = Decimal(2)
    ledger.publish(db, line, ['production'], 'test')
    if change == 'cancelled': line.status = 'cancelled'
    db.commit()
    if change == 'quantity': row['quantity'] = '30001'
    if change == 'new-manual-usd': row['unit_price_usd'] = '100'
    if change == 'new-manual-factory': row['factory_unit_price_hkd'] = '8.12'
    if change == 'other-source':
        content += b'\n% revised original\n'
        preview = unified.create_unified_customer_preview(**{**args, 'po_files': [(filename, content)]})
    if change == 'other-filename':
        filename = 'renamed.pdf'
        preview = unified.create_unified_customer_preview(**{**args, 'po_files': [(filename, content)]})
    result = ledger.import_preview(db, preview=preview, files=[(filename, content, 'formal')], **common)
    assert result['created_count'] == (0 if change in ('', 'cancelled') else 1), result
    assert line.data == saved and line.version == 1
    assert line.shipped_quantity == Decimal(2)
    assert line.status == ('cancelled' if change == 'cancelled' else 'active')
    dispatch, = db.scalars(select(ledger.Dispatch).where(ledger.Dispatch.line_id == line.id)).all()
    assert dispatch.version == 1
    if change in ('', 'cancelled'):
        assert result['items'][0]['id'] == line.id
        assert any('已存台账及历史版本保留' in warning for warning in result['warnings'])
    db.commit()
    assert ledger.import_preview(db, preview=preview, files=[(filename, content, 'formal')], **common)['created_count'] == 0


def test_disney_old_order_with_fractional_hkd_cents_is_same_source(db):
    from test_customer_order_disney_new_formats import HK, make_pdf
    source = make_pdf(HK.replace('HK-', 'L-').replace('12 EA', '11 EA'))
    preview = unified.create_unified_customer_preview(**arguments('huaxing', [('order.pdf', source)]))
    assert Decimal(preview['rows'][0]['amount_hkd']) == Decimal('190.11')
    old = deepcopy(preview)
    for key in ('unit_price_usd', 'amount_usd', 'factory_unit_price_hkd', 'factory_amount_hkd'):
        old['rows'][0].pop(key, None)
    common = dict(files=[('order.pdf', source, 'formal')], source_kind='formal', actor='test', reason='', controls={})
    assert ledger.import_preview(db, preview=old, **common)['created_count'] == 1
    db.commit()
    assert ledger.import_preview(db, preview=preview, **common)['created_count'] == 0
