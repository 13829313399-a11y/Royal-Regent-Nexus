"""Order-specific fabric coverage. Advisory only; the warehouse owns physical stock."""
from collections import defaultdict
from decimal import Decimal, localcontext

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import aliased

from app.models.cutting_ops import CuttingOrder, CuttingOrderRevision
from app.models.customer_order_ledger import OrderLedgerLine
from app.services import cutting_ops as c, fabric_master as masters, warehouse_operations as wh
from app.services.auth import can


def permitted(user):
    return can(user, 'fabric_operations:read', c.FACTORY, 'pmc-warehouse')


def active_orders(db):
    # Stable order of first receipt, independent of filtering, draft edits and page.
    first = aliased(CuttingOrderRevision)
    return db.execute(select(CuttingOrder.line_id, CuttingOrderRevision.data)
        .join(CuttingOrderRevision, (CuttingOrderRevision.line_id == CuttingOrder.line_id)
              & (CuttingOrderRevision.version == CuttingOrder.version))
        .join(first, (first.line_id == CuttingOrder.line_id) & (first.version == 1))
        .join(OrderLedgerLine, OrderLedgerLine.id == CuttingOrder.line_id)
        .where(CuttingOrder.factory_id == c.FACTORY, OrderLedgerLine.factory_id == c.FACTORY,
               OrderLedgerLine.status == 'active', CuttingOrderRevision.data['bom']['id'].as_string().is_not(None))
        .order_by(first.created_at, CuttingOrder.line_id))


def quantity(value):
    return format(value.normalize(), 'f')


def allocate(orders, catalog, places, stock, entries, wanted):
    free, issued, pending = (defaultdict(Decimal) for _ in range(3))
    unknown, inspection, conflicts = set(), set(), set()
    from app.services.cutting_materials import same_order

    orders = list(orders)
    current = dict(orders)

    def matches(ref):
        # A redispatch can reuse a line ID. Old claims still reserve stock
        # but cannot cover a different dispatch or BOM revision.
        data = current.get(ref['line_id']) if ref else None
        return data is not None and same_order(ref, data)

    # Check all claimants before allocating. A mismatched old BOM must not
    # create a false shortage (or surplus) on a different order or page.
    for _, data in orders:
        bom = data['bom']
        for need in bom['data']['requirements']:
            ref = bom['material_references'][f"{need['material_id']}:{need['material_version']}"]
            if catalog.get(ref['code']) != (ref['name'], need['unit']):
                conflicts.add((ref['code'], need['unit']))
    for batch in stock.values():
        key = batch['item_code'], batch['unit']
        if batch.get('process_state') or Decimal(batch['quantity']) <= 0:
            continue
        if batch.get('material_category') != 'FABRIC' or batch.get('location_id') not in places:
            unknown.add(key)
            continue
        if batch['quality_status'] in {'HOLD', 'REJECTED'}:
            continue
        if catalog.get(key[0]) != (batch.get('item_name'), key[1]):
            conflicts.add(key)
            continue
        if batch['quality_status'] == 'PENDING_INSPECTION':
            inspection.add(key)
        free[key] += Decimal(batch['quantity'])
    # Projection already subtracts issues. Outstanding requests have first claim.
    for doc in entries.values():
        body = doc['data']
        if doc['kind'] != 'REQUEST' or doc.get('reversed') or body.get('process_state'):
            continue
        key = body['item_code'], body['unit']
        ref = body.get('cutting_request')
        sent = Decimal(doc['issued_quantity'])
        outstanding = Decimal(0) if doc.get('closed') else Decimal(body['quantity']) - sent
        if outstanding or (sent and ref):
            expected = (body.get('item_name'), key[1])
            linked = (ref or {}).get('cutting_material', {})
            if catalog.get(key[0]) != expected or (ref and (
                    linked.get('name') != expected[0] or linked.get('code') != key[0])):
                conflicts.add(key)
        if matches(ref):
            owner = ref['line_id'], key
            issued[owner] += sent
            pending[owner] += outstanding
        free[key] -= outstanding
    # Returned quantities are back in the warehouse, not in the order's hands.
    for doc in entries.values():
        if doc['kind'] == 'ISSUE' and not doc.get('reversed') and doc.get('returned_quantity'):
            req = entries.get(doc['data'].get('original_id'), {}).get('data', {})
            ref = req.get('cutting_request')
            if matches(ref):
                issued[ref['line_id'], (req['item_code'], req['unit'])] -= Decimal(doc['returned_quantity'])

    # A shortfall in open requests cannot be pledged to several orders at once.
    overdrawn = {k for k, value in free.items() if value < 0}
    result = {}

    def committed(pair):
        data = pair[1]
        return bool((data.get('planning', {}).get('published') or {}).get('stock_check'))

    # A late BOM association must not take stock from a committed order.
    for line_id, data in sorted(orders, key=committed, reverse=True):
        bom, lines = data['bom'], []
        has_material_activity = False
        for row, need in enumerate(bom['data']['requirements']):
            ref = bom['material_references'][f"{need['material_id']}:{need['material_version']}"]
            code, unit = key = ref['code'], need['unit']
            total = Decimal(need['quantity_per_set']) * data['target_sets']
            owner = line_id, key
            used = min(total, max(Decimal(0), issued[owner]))
            issued[owner] -= used
            waiting = min(total - used, pending[owner])
            pending[owner] -= waiting
            share = min(total - used - waiting, max(Decimal(0), free[key]))
            free[key] -= share
            covered = used + waiting + share
            if used or waiting:
                has_material_activity = True
            reason = ''
            if key in conflicts:
                reason = '未匹配唯一有效的同名、同编码、同单位布料'
            elif key in unknown:
                reason = '批次类别或库位待核实'
            elif key in overdrawn:
                reason = '未发申请超过可用量，需仓库核对'
            if line_id in wanted:
                lines.append(dict(row=row, code=code, name=ref['name'], unit=unit,
                    required=quantity(total), covered=None if reason else quantity(covered),
                    gap=None if reason else quantity(total - covered), reason=reason,
                    pending_inspection=key in inspection))
        if lines:
            state = ('unknown' if any(r['reason'] for r in lines) else
                     'short' if any(r['gap'] != '0' for r in lines) else 'ready')
            result[line_id] = dict(state=state, lines=lines, has_material_activity=has_material_activity, token=c.payload_fingerprint(dict(
                line_id=line_id, bom_id=bom['id'], version=bom['version'], sets=data['target_sets'], lines=lines), 'coverage'))
    return result


def coverage(db, wanted, *, locked=False):
    wh.ensure_schema(db)
    masters.ensure_schema(db)
    if locked:
        wh.procurement.ensure_schema(db)
        wh.procurement.lock_factory(db)
    catalog = {}
    for material in masters.records(db):
        if material.kind != 'MATERIAL' or material.status != 'ACTIVE':
            continue
        info = masters.record_data(material)['data']
        catalog[material.code] = ((material.name, info['unit']) if material.code not in catalog
                                  and info.get('category') == 'FABRIC' else None)
    places = {r['id'] for r in wh.locations.catalog(db, 'fabric') if r['status'] == 'ACTIVE'}
    stock, entries = wh.projection(db, 'fabric')
    with localcontext() as ctx:
        ctx.prec = 50
        return allocate(active_orders(db), catalog, places, stock, entries, wanted)


def include(db, user, rows):
    selected = [r for r in rows if r.get('workflow_status') == 'awaiting_submission'
                and r['snapshot'].get('intake_kind') != 'cutting-schedule-v1']
    if not selected or not permitted(user):
        return
    try:
        checks = coverage(db, {r['line_id'] for r in selected})
    except HTTPException as exc:
        if exc.status_code not in {409, 422, 503}:
            raise
        checks = {}
    for row in selected:
        row['stock_check'] = checks.get(row['line_id'], dict(state='unknown', lines=[], token=''))


def recheck(db, user, line_id, token, state):
    c.require(permitted(user), '请由有布料仓读取权限的人员核对库存', 403)
    result = coverage(db, {line_id}, locked=True).get(line_id)
    c.require(result and result['state'] == state and result['token'] == token,
              '物料或可用量已变化，请刷新台账重新核对', 409)
    return result
