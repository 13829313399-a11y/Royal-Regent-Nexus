"""Physical cloth rolls and the priced/free quantities kept on the same stock position."""
from collections import Counter
from decimal import Decimal

from fastapi import HTTPException


def is_roll(row):
    return row.get('material_category') == 'FABRIC' and bool(row.get('lot') and row.get('roll_no'))


def same_material(left, right):
    return all(left.get(key, '') == right.get(key, '') for key in
               ('item_code', 'item_name', 'unit', 'material_category', 'process_state'))


def verify_whole_labels(stock, entries):
    # A delivery can record the same label in several bins. Keep its quantities
    # available for normal issue without inferring several independent rolls.
    def identity(root):
        handover = entries.get(root['id'], {}).get('data', {}).get('handover_document_id')
        return (handover or root.get('receipt_stock_key') or root.get('source_no') or root['id'],
                root['item_code'], root['unit'], root['counterparty'], root['lot'].casefold(), root['roll_no'].casefold())

    repeated = Counter(identity(row) for row in stock.values()
                       if row['id'] == row['original_batch_id'] and is_roll(row))
    for row in stock.values():
        if row.get('physical_roll') and repeated[identity(stock[row['original_batch_id']])] > 1:
            row['physical_roll'] = False


def segments(paid, free):
    return dict(priced_quantity=format(Decimal(paid), 'f'), free_quantity=format(Decimal(free), 'f'))


def frozen_segments(quantity, basis):
    if not basis or not basis.get('quota_known'):
        return None
    paid = Decimal(basis['occupied_quantity'])
    return segments(paid, Decimal(quantity) - paid)


def debit_segments(stock, quantity, recorded=None):
    amounts = stock.get('valuation_segments')
    if not amounts:
        return None
    priced, free = (Decimal(amounts[key]) for key in ('priced_quantity', 'free_quantity'))
    if recorded is None:
        paid_debit = min(priced, quantity)
        recorded = segments(paid_debit, quantity - paid_debit)
    paid, unpaid = (Decimal(recorded[key]) for key in ('priced_quantity', 'free_quantity'))
    if paid < 0 or unpaid < 0 or paid + unpaid != quantity or paid > priced or unpaid > free:
        raise HTTPException(409, '所选卷的计价段或免费段已变化，请核对原批次')
    stock['valuation_segments'] = segments(priced - paid, free - unpaid)
    return recorded


def restore_segments(stock, amounts):
    if amounts is None:
        return
    previous = stock.get('valuation_segments', segments(0, 0))
    stock['valuation_segments'] = {
        key: format(Decimal(previous[key]) + Decimal(value), 'f')
        for key, value in amounts.items()
    }


def segment_credit_remaining(original):
    available = original['data'].get('moved_segments')
    if not available:
        return None
    credited = original.get('credited_segments', {})
    return {key: format(Decimal(value) - Decimal(credited.get(key, '0')), 'f') for key, value in available.items()}


def credit_segments(original, amounts, direction=1):
    if amounts:
        credited = original.get('credited_segments', {})
        original['credited_segments'] = {
            key: format(Decimal(credited.get(key, '0')) + direction * Decimal(value), 'f') for key, value in amounts.items()
        }


def returned_segments(original, quantity, recorded=None):
    if (remaining := segment_credit_remaining(original)) is None:
        return None
    amounts = debit_segments({'valuation_segments': remaining}, quantity, recorded)
    credit_segments(original, amounts)
    return amounts


def trace_flow(batch, body, before, quantity, identifier):
    if not is_roll(batch):
        return
    body.setdefault('roll_flow', dict(
        original_roll_id=batch['original_batch_id'], batch_id=batch['id'], roll_no=batch['roll_no'],
        lot=batch['lot'], before_quantity=format(before, 'f'), moved_quantity=format(quantity, 'f'),
        remaining_quantity=format(before - quantity, 'f'), remainder_batch_id=batch['id'] if before > quantity else '',
        destination=body.get('counterparty') or body.get('location', ''), document_id=identifier,
    ))


def batch_history(db, batch_id):
    from app.services import warehouse_operations as wh
    from app.services.fabric_issue_groups import lot_identity
    wh.ensure_schema(db)
    stock, entries = wh.projection(db, 'fabric')
    batch = wh.batch_for(stock, batch_id)
    identity = lot_identity(batch)
    siblings = [row for row in stock.values() if row['item_code'] == batch['item_code'] and row['unit'] == batch['unit']
                and row.get('material_category') == 'FABRIC' and lot_identity(row) == identity]
    roots = {row['original_batch_id'] for row in siblings}
    movements = [dict(id=row['id'], kind=row['kind'], date=row['business_date'], reversed=bool(row.get('reversed')),
                      flow=row['data']['roll_flow'], segments=row['data'].get('restored_segments') or row['data'].get('moved_segments'))
                 for row in entries.values() if row['data'].get('roll_flow', {}).get('original_roll_id') in roots]
    return dict(batches=sorted(siblings, key=lambda row: (row.get('roll_no', ''), row['location'], row['id'])),
                movements=movements[::-1])
