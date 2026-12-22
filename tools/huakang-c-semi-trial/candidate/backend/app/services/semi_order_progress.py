"""Project semi-finished progress from explicit release, batch and original-document links."""
from decimal import Decimal

from app.services.warehouse_operations import decimal, text
from app.services import semi_handoffs as handoffs


REWORK_TOTALS = ('defect_returned', 'defect_stock', 'rework_sent', 'rework_returned', 'rework_closed', 'rework_pending',
                 'defect_to_normal', 'defect_scrapped')


def add_quantities(groups, item, **amounts):
    key = (item['item_code'], item['process_state'], item['unit'])
    if key not in groups:
        groups[key] = {field: item[field] for field in ('item_code', 'item_name', 'process_state', 'unit')}
    group = groups[key]
    for field, amount in amounts.items():
        group[field] = text(decimal(group.get(field, '0')) + amount)


def order_progress(stock, entries):
    releases = {
        row['id']: {'release_id': row['id'], 'received': Decimal(0), 'stock': {},
                    'processing': {}, 'packaging': {}, 'rework': {}, 'tasks': {}, 'document_ids': []}
        for row in entries.values() if row['kind'] == 'SEMI_RELEASE' and not row.get('reversed')
    }
    if not releases:
        return []

    for batch in stock.values():
        progress = releases.get(batch.get('release_id'))
        if progress and decimal(batch['quantity']) > 0:
            if handoffs.bucket(batch) == handoffs.DEFECT:
                add_quantities(progress['rework'], batch, defect_stock=decimal(batch['quantity']))
            else:
                add_quantities(progress['stock'], batch, quantity=decimal(batch['quantity']))

    for row in reversed(entries.values()):
        data = row['data']
        progress = releases.get(data.get('release_id'))
        if progress is None:
            continue
        progress['document_ids'].append(row['id'])
        if row.get('reversed'):
            continue
        if row['kind'] == 'RECEIPT':
            progress['received'] += decimal(data['quantity'])
        elif row['kind'] == 'PROCESS_SEND':
            outstanding = handoffs.balance(row, 'consumed_quantity', 'raw_returned_quantity')
            if outstanding > 0 and not entries[row['data']['task_id']].get('closed'):
                add_quantities(progress['processing'], data, quantity=outstanding)
        elif row['kind'] == 'TASK':
            planned = decimal(data['quantity'])
            received = decimal(row['received_quantity'])
            add_quantities(progress['tasks'], data, planned=planned, received=received,
                           extra_received=max(Decimal(0), received - planned),
                           pending=Decimal(0) if row.get('closed') else max(Decimal(0), planned - received))
        elif row['kind'] == 'PACK_SEND':
            sent = decimal(data['quantity'])
            received = decimal(row['received_quantity'])
            returned = decimal(row['returned_quantity'])
            closed = decimal(row.get('closed_quantity', '0'))
            add_quantities(progress['packaging'], data, sent=sent, received=received, returned=returned,
                           pending=sent - received - returned - closed)
        elif row['kind'] == 'DEFECT_RETURN':
            add_quantities(progress['rework'], data, defect_returned=decimal(data['quantity']))
        elif row['kind'] in {'DEFECT_TO_NORMAL', 'DEFECT_SCRAP'}:
            key = 'defect_to_normal' if row['kind'] == 'DEFECT_TO_NORMAL' else 'defect_scrapped'
            add_quantities(progress['rework'], data, **{key: decimal(data['quantity'])})
        elif row['kind'] == 'REWORK_SEND':
            add_quantities(progress['rework'], data, rework_sent=decimal(data['quantity']),
                           rework_returned=decimal(row.get('received_quantity', '0')),
                           rework_closed=decimal(row.get('closed_quantity', '0')),
                           rework_pending=handoffs.balance(row, 'received_quantity', 'closed_quantity'))

    rows = []
    for progress in reversed(releases.values()):
        release = entries[progress['release_id']]
        received = progress['received']
        difference = decimal(release['data']['quantity']) - received
        row = {**progress, 'received': text(received), 'pending_receipt': text(max(difference, Decimal(0))),
               'extra_received': text(max(-difference, Decimal(0)))}
        for group in progress['rework'].values():
            for field in REWORK_TOTALS:
                group.setdefault(field, '0')
        for name in ('stock', 'processing', 'packaging', 'rework', 'tasks'):
            groups = progress[name]
            row[name] = [groups[key] for key in sorted(groups)]
        rows.append(row)
    return rows
