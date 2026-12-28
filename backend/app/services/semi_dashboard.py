"""Read-only dashboard counters from one warehouse ledger snapshot."""

from collections import defaultdict
from decimal import Decimal, localcontext


def warehouse_summary(stock, entries, permissions):
    from app.services import semi_inventory_setup, semi_opening_carry, semi_fees

    with localcontext() as ctx:
        ctx.prec = 60
        balance = defaultdict(Decimal)
        for batch in stock.values():
            quantity = Decimal(batch['quantity'])
            if quantity:
                balance[batch['unit']] += quantity
        result = {
            'balances': [{'unit': unit, 'quantity': format(q, 'f')} for unit, q in sorted(balance.items())],
            'open_requests': sum(
                1
                for row in entries.values()
                if row['kind'] == 'REQUEST'
                and not row.get('closed')
                and not row.get('reversed')
                and Decimal(row['data']['quantity']) > Decimal(row.get('issued_quantity') or '0')
            ),
        }
        if permissions.get('correct'):
            requests = [row for row in entries.values() if row['data'].get('status') == 'PENDING']
            result['reviews'] = {
                'operations': sum(r['kind'] == 'F3_REVIEW_REQUEST' for r in requests),
                'attributions': sum(
                    r['kind'] == 'F2_ATTRIBUTION_REQUEST'
                    and (r['data'].get('scope') != 'OUTSIDE' or bool(permissions.get('master')))
                    for r in requests
                ),
                'counts': sum(
                    c['status'] == 'PENDING' for c in semi_inventory_setup.counts(entries).values()
                ),
                'openings': sum(c['status'] == 'DRAFT' for c in semi_opening_carry.rows(entries).values()),
            }
        if permissions.get('operate') or permissions.get('correct') or permissions.get('master'):
            from app.services import semi_damage

            result['pending_damage'] = sum(
                1 for r in semi_damage.incidents(entries) if r['status'] == 'PENDING'
            )
            result['fee_disputes'] = sum(
                1 for r in semi_fees.projected(entries) if not r.get('reversed') and r.get('disputed')
            )
        return result
