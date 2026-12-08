"""Recognized customer PO corrections must not double-count the same original."""
from copy import deepcopy
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.services import customer_order_unified as unified, customer_order_ledger as ledger
from test_customer_order_goliath import european_po, template
from test_customer_order_ledger import db, engine


@pytest.mark.parametrize('change', ['', 'cancelled', 'quantity', 'old-manual-po',
    'new-manual-po', 'other-source', 'no-link', 'other-filename', 'other-customer', 'other-factory'])
def test_goliath_proven_po_replay_preserves_saved_order_and_history(db, change):
    content = european_po(note_date='20-JAN-2026', notes=('CUSTOMER PO#: 000TEST',))
    filename = 'source.pdf'
    args = dict(factory_id='huadeng', customer_code='goliath', received_date='2026-12-07',
        po_files=[(filename, content)], schedule_file_name='schedule.xlsx', schedule_content=template())
    preview = unified.create_unified_customer_preview(**args)
    row = preview['rows'][0]
    assert row['_goliath_source_po_no'] == row['po_no'] == '000TEST'
    old = deepcopy(preview)
    old['rows'][0]['po_no'] = row['_goliath_legacy_po_no']
    if change == 'old-manual-po': old['rows'][0]['po_no'] = 'MANUAL-OLD'
    if change == 'other-customer':
        old['customer_code'] = preview['customer_code'] = 'simba'
    if change == 'other-factory':
        old['factory_id'] = preview['factory_id'] = 'huakang-d'
    common = dict(source_kind='formal', actor='test', reason='confirmed', controls={})
    first = ledger.import_preview(db, preview=old,
        files=[] if change == 'no-link' else [(filename, content, 'formal')], **common)
    db.commit()
    line = ledger.get_line(db, preview['factory_id'], first['items'][0]['id'])
    saved = deepcopy(line.data)
    line.shipped_quantity = Decimal(2)
    ledger.publish(db, line, ['production'], 'test')
    if change == 'cancelled': line.status = 'cancelled'
    db.commit()
    if change == 'quantity': row['quantity'] = '30001'
    if change == 'new-manual-po': row['po_no'] = 'MANUAL-NEW'
    if change == 'other-source':
        content += b'\n% a different original\n'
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
