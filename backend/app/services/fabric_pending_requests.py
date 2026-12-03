"""Read the events that affect outstanding requisitions, without replaying stock."""
from decimal import Decimal
from heapq import nlargest

from sqlalchemy import JSON, cast, select, type_coerce

from app.models.warehouse_operations import WarehouseOperation
from app.services import warehouse_operations as wh


def summary(db):
    wh.ensure_schema(db)
    w = WarehouseOperation
    # SQLite's JSON_EXTRACT reads the stored text directly. PostgreSQL needs a cast.
    body = type_coerce(w.payload_json, JSON) if db.get_bind().dialect.name == 'sqlite' else cast(w.payload_json, JSON)
    cutting = body['cutting_request']
    query = select(w.id, w.kind, w.business_date, w.sequence,
        body['original_id'].as_string(), body['quantity'].as_string(), body['item_name'].as_string(),
        body['item_code'].as_string(), body['unit'].as_string(), body['production_no'].as_string(),
        cutting['order_no'].as_string(), cutting['task_name'].as_string()).where(
            w.factory_id == wh.FACTORY, w.warehouse == 'fabric',
            w.kind.in_(['REQUEST', 'ISSUE', 'REQUEST_CLOSE', 'CORRECTION'])).order_by(w.sequence)
    pending, issues = {}, {}
    for uid, kind, day, seq, original, raw, name, code, unit, production, order, task in db.execute(query):
        if kind == 'REQUEST':
            pending[uid] = dict(id=uid, business_date=day, sequence=seq, item_name=name or code,
                order_no=order or production or '', task_name=task or '', unit=unit,
                remaining=wh.quantity(raw, '申请数量'))
        elif kind == 'ISSUE' and original in pending:
            amount = wh.quantity(raw, '实发数量')
            issues[uid] = (original, amount)
            pending[original]['remaining'] -= amount
        elif kind == 'CORRECTION' and original in issues:
            request_id, amount = issues.pop(original)
            if request_id in pending:
                pending[request_id]['remaining'] += amount
        elif kind in ('REQUEST_CLOSE', 'CORRECTION'):
            pending.pop(original, None)
    outstanding = [row for row in pending.values() if row['remaining'] > Decimal(0)]
    latest = nlargest(3, outstanding, key=lambda row: (row['business_date'], row['sequence']))
    return {'total': len(outstanding), 'items': [
        {key: row[key] for key in ('id', 'item_name', 'unit', 'order_no', 'task_name')}
        | {'remaining': wh.text(row['remaining'])} for row in latest]}
