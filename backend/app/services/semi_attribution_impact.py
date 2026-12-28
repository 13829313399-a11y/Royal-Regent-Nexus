"""Physical movements and settlement facts for the receipt being reassigned."""

from decimal import Decimal

from fastapi import HTTPException

from app.services import semi_handoffs, warehouse_operations as wh


def ordinary(stock, entries, receipt_id):
    """Trace one material through its own transfer and return lots, never another output."""
    source = entries.get(receipt_id)
    if (
        not source
        or source.get('reversed')
        or source.get('attribution_split')
        or source['kind'] not in {'RECEIPT', 'F2_SPLIT'}
        or receipt_id not in stock
    ):
        return None
    unit = source['data']['unit']
    quantity = wh.decimal(source['data']['quantity'])
    outgoing = returned = Decimal(0)
    lots = {receipt_id: source}
    sent = {}
    movements = []

    def facts(row):
        d = row['data']
        return dict(
            kind=row['kind'],
            paper=d.get('source_no', ''),
            line=d.get('source_line', ''),
            day=row['business_date'],
            unit=unit,
        )

    # Rows are in posting order. A return is itself a new lot. An issue
    # from that lot and later transfers must still trace to this receipt.
    for row in entries.values():
        kind, data = row['kind'], row['data']
        if row.get('reversed'):
            continue
        if kind in wh.OUTBOUND | {'TRANSFER', 'REWORK_SEND'} and data.get('batch_id') in lots:
            if kind == 'TRANSFER':
                lots[row['id']] = row
            else:
                sent[row['id']] = kind
                if kind == 'ISSUE':
                    outgoing += wh.decimal(data['quantity'])
        elif kind == 'RETURN' and data.get('original_id') in sent:
            lots[row['id']] = row
            if sent[data['original_id']] == 'ISSUE':
                returned += wh.decimal(data['quantity'])
        else:
            continue
        movement = facts(row)
        if kind == 'RETURN' and sent[data['original_id']] != 'ISSUE':
            movement['kind'] = 'RAW_RETURN'
        origin = stock.get(data.get('batch_id'), {})
        movements.append(
            dict(
                **movement,
                quantity=data['quantity'],
                location=stock.get(row['id'], origin).get('location', ''),
                counterparty=data.get('counterparty', ''),
            )
        )
    balances = [
        dict(**facts(row), location=stock[key]['location'], quantity=stock[key]['quantity'])
        for key, row in lots.items()
        if key in stock and wh.decimal(stock[key]['quantity']) > 0
    ]
    issued = outgoing - returned
    on_hand = sum((wh.decimal(row['quantity']) for row in balances), Decimal(0))
    return dict(
        quantity=wh.text(quantity),
        unit=unit,
        outgoing=wh.text(outgoing),
        returned=wh.text(returned),
        issued=wh.text(issued),
        on_hand=wh.text(on_hand),
        movements=movements,
        balances=balances,
        other=wh.text(quantity - issued - on_hand),
    )


def external_amount(quantity, rate):
    # Use the same commercial rounding as the payable projection. Never let
    # a positive price silently become a free order.
    from app.services.semi_fees import rounded_amount

    rounded = rounded_amount(quantity, rate)
    if quantity > 0 and wh.decimal(rate) > 0 and rounded == 0:
        raise HTTPException(409, '目标委外金额不足一分，请先核实计量单位和单价')
    return format(rounded, 'f')


def _progress(task, change):
    data = task['data']
    plan = wh.decimal(data['quantity'])
    before = wh.decimal(task.get('received_quantity') or '0')
    after = before + change
    return dict(
        paper=data['source_no'],
        line=data.get('source_line', ''),
        planned=wh.text(plan),
        before=wh.text(before),
        after=wh.text(after),
        due=wh.text(max(Decimal(0), plan - after)),
        excess=wh.text(max(Decimal(0), after - plan)),
    )


def describe(stock, entries, change):
    original = entries[change['before_task_id']]
    target = entries[change['target_task_id']]
    point = entries[change['original_id']]
    quantity = wh.decimal(change['quantity'])
    downstream = [
        row
        for row in semi_handoffs.dependent_history(entries, point)
        if row['kind'] in {'ISSUE', 'RETURN', 'TRANSFER'} and not row.get('reversed')
    ]
    dispatch = [entries[key] for key in change['send_ids']]
    related = [*dispatch, entries[change['arrival_id']], point, *downstream]
    # The same assignment may be reconsidered later. Preserve the version
    # the operator saw, without including request IDs, rates or quote records.
    movements = []
    for row in sorted(related, key=lambda x: x['sequence']):
        data = row['data']
        movements.append(
            dict(
                kind=row['kind'],
                paper=data.get('source_no', ''),
                line=data.get('source_line', ''),
                day=row['business_date'],
                quantity=data['quantity'],
                unit=data.get('unit') or change['unit'],
                location=data.get('location', ''),
            )
        )
    balances = []
    for row in [point, *downstream]:
        batch = stock.get(row['id'])
        if batch and wh.decimal(batch['quantity']) > 0:
            balances.append(dict(location=batch['location'], quantity=batch['quantity'], unit=batch['unit']))
    issued = sum(
        (
            wh.decimal(row['data']['quantity']) * (1 if row['kind'] == 'ISSUE' else -1)
            for row in downstream
            if row['kind'] in {'ISSUE', 'RETURN'}
        ),
        Decimal(0),
    )
    on_hand = sum((wh.decimal(row['quantity']) for row in balances), Decimal(0))
    if on_hand + issued != quantity:
        raise HTTPException(409, '原点收、净领用与结余数量不相符，不能自动更改归属')
    return dict(
        previous=_progress(original, -quantity),
        target=_progress(target, quantity),
        product=target['data']['item_name'],
        item_code=target['data']['item_code'],
        processor=target['data']['counterparty'],
        issued=wh.text(issued),
        on_hand=wh.text(on_hand),
        movements=movements,
        balances=balances,
        before_billable=point['data'].get('fee_billable_quantity') or change['quantity'],
    )
