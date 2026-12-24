"""One read-only queue for ordinary requisitions and confirmed issue documents."""
import json
from collections import defaultdict
from heapq import nlargest

from sqlalchemy import JSON, cast, select, type_coerce

from app.models.material_handover import HandoverDocument
from app.models.warehouse_operations import WarehouseOperation
from app.services import material_handover as handover, warehouse_operations as wh

PAGE_SIZE = 3


def _json(db, column):
    # SQLite's JSON_EXTRACT reads the stored text directly. PostgreSQL needs a cast.
    return type_coerce(column, JSON) if db.get_bind().dialect.name == 'sqlite' else cast(column, JSON)


def _read_issues(db):
    w = WarehouseOperation
    body = _json(db, w.payload_json)
    cutting = body['cutting_request']
    query = select(w.id, w.kind, w.business_date, w.sequence, w.occurred_at,
        body['original_id'].as_string(), body['quantity'].as_string(), body['item_name'].as_string(),
        body['item_code'].as_string(), body['unit'].as_string(), body['production_no'].as_string(),
        cutting['order_no'].as_string(), cutting['task_name'].as_string(),
        body['handover_document_id'].as_string(), body['handover_line_id'].as_string()).where(
            w.factory_id == wh.FACTORY, w.warehouse == 'fabric',
            w.kind.in_(['REQUEST', 'ISSUE', 'REQUEST_CLOSE', 'CORRECTION'])).order_by(w.sequence)
    requests, issues = {}, {}
    for (uid, kind, day, seq, occurred, original, raw, name, code, unit, production,
         order, task, document_id, line_id) in db.execute(query):
        if kind == 'REQUEST':
            requests[uid] = dict(source='REQUEST', id=uid, business_date=day, sequence=seq, recorded=occurred,
                item_name=name or code, order_no=order or production or '', task_name=task or '', unit=unit,
                remaining=wh.quantity(raw, '申请数量'), processing_status='PENDING')
        elif kind == 'ISSUE' and (document_id or original in requests):
            issues[uid] = (original, document_id, line_id, wh.quantity(raw, '实发数量'))
        elif kind == 'CORRECTION':
            issues.pop(original, None)
            requests.pop(original, None)
        elif kind == 'REQUEST_CLOSE':
            requests.pop(original, None)

    # Only non-reversed issues count. A normal return is not a cancellation.
    by_document = defaultdict(dict)
    for original, document_id, line_id, quantity in issues.values():
        if document_id:
            amounts = by_document[document_id]
            amounts[line_id] = amounts.get(line_id, 0) + quantity
        elif original in requests:
            requests[original]['remaining'] -= quantity
            requests[original]['processing_status'] = 'PARTIAL'
    return [row for row in requests.values() if row['remaining'] > 0], by_document


def _pending_handovers(db, amounts):
    doc = HandoverDocument
    query = select(doc.id, doc.data_json, doc.confirmed_at, doc.created_at).where(
        doc.factory_id == wh.FACTORY, doc.status == 'CONFIRMED',
        _json(db, doc.data_json)['kind'].as_string() == 'ISSUE')
    for uid, raw, confirmed, created in db.execute(query):
        body = json.loads(raw)
        progress, status = handover.document_progress(body['lines'], amounts.get(uid, {}))
        pending = [line for line in body['lines'] if wh.decimal(progress[line['id']]['remaining']) > 0]
        if not pending:
            continue
        first = pending[0]
        # Count each source document once. Never add quantities across materials or units.
        yield dict(source='HANDOVER', id=uid, processing_status=status, business_date=body.get('document_date') or created[:10],
                   recorded=confirmed or created, sequence=0, source_no=body['source_no'],
                   counterparty=body['counterparty'], pending_line_count=len(pending),
                   item_name=first['item_name'] or first['item_code'],
                   unit=first['unit'] if len(pending) == 1 else '',
                   remaining=progress[first['id']]['remaining'] if len(pending) == 1 else None)


def summary(db, source='ALL', page=1, *, include_queue=False):
    handover.ensure_schema(db)
    requests, amounts = _read_issues(db)
    handovers = list(_pending_handovers(db, amounts))
    if source == 'REQUEST':
        rows = requests
    elif source == 'HANDOVER':
        rows = handovers
    else:
        rows = requests + handovers
    # Keep paged clients stable. A dashboard queue comes from a single read
    # snapshot so a newly posted issue cannot shift an item between pages.
    size = max(1, len(rows)) if include_queue else PAGE_SIZE
    pages = max(1, (len(rows) + size - 1) // size)
    page = min(page, pages)
    latest = nlargest(page * size, rows,
                      key=lambda row: (row['business_date'], row['recorded'], row['sequence'], row['id']))
    items = []
    for row in latest[(page - 1) * size:]:
        item = {key: value for key, value in row.items() if key not in ('sequence', 'recorded')}
        item['remaining'] = wh.text(row['remaining']) if row['source'] == 'REQUEST' else row['remaining']
        if not include_queue:
            item.pop('processing_status')
        items.append(item)
    return dict(total=len(requests) + len(handovers), request_total=len(requests), handover_total=len(handovers),
                source=source, page=page, pages=pages, items=items)
