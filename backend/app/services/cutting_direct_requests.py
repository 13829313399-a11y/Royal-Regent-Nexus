"""Order-bound cutting requests. No scheduled executor or plan is created."""
from collections import defaultdict
from decimal import Decimal
from typing import Annotated
from uuid import NAMESPACE_URL, uuid5

from pydantic import Field

from app.schemas.warehouse_operations import WarehouseDocumentRequest
from app.services import cutting_ops as c, cutting_orders as orders, cutting_materials as materials
from app.services import fabric_master as masters, warehouse_operations as wh
from app.services.cutting_planning_schemas import BusinessDate
from app.services.cutting_schemas import Command, Strict, Text, Quantity
from app.services.transaction_lock import lock_transaction

Positive = Annotated[int, Field(strict=True, ge=1)]


class Source(Strict):
    line_id: Text
    version: Positive


class Selection(Strict):
    orders: Annotated[list[Source], Field(min_length=1, max_length=50)]


class Part(Strict):
    line_id: Text
    row: Annotated[int, Field(strict=True, ge=0, le=299)]
    material_id: Text
    material_revision: Positive
    quantity: Quantity
    mapping_basis: Annotated[str, Field(max_length=500)] = ''


class Submit(Command, Selection):
    fingerprint: Annotated[str, Field(pattern='^[a-f0-9]{64}$')]
    business_date: BusinessDate
    due_date: BusinessDate | None = None
    parts: Annotated[list[Part], Field(min_length=1, max_length=600)]


def warehouse_ref(material):
    data = masters.record_data(material)['data']
    return dict(id=material.id, revision=material.revision, code=material.code, name=material.name,
                **{k: data.get(k, '') for k in ('spec', 'color', 'unit', 'category')})


def effective_requests(entries, sources):
    # Closed, unissued amounts can be requested again. Returns do not reopen an application.
    totals = defaultdict(Decimal)
    for request in entries.values():
        frozen = request['data'].get('cutting_request')
        if not frozen or request['kind'] != 'REQUEST' or request.get('reversed'):
            continue
        line = frozen['line_id']
        if line not in sources:
            continue
        amount = Decimal(request['issued_quantity'] if request.get('closed') else request['data']['quantity'])
        if not amount:
            continue
        if not materials.same_order(frozen, sources[line]):
            c.require(request.get('closed') or Decimal(request['issued_quantity']) == amount,
                      '旧订单或 BOM 仍有未发余量，请先核对并关闭余量')
            continue
        totals[line, frozen['row']] += amount
    return totals


def prepare(db, body):
    lock_transaction(db, 'cutting-master', c.FACTORY)
    wh.ensure_schema(db)
    masters.ensure_schema(db)
    sources = {}
    for src in sorted(body.orders, key=lambda item: item.line_id):
        c.require(src.line_id not in sources, '请勿重复选择订单', 422)
        _, data = orders.writable(db, src.line_id, src.version)
        materials.validate_order(db, data)
        sources[src.line_id] = data
    state = wh.procurement.lock_factory(db)
    stock, entries = wh.projection(db, 'fabric')
    used = effective_requests(entries, sources)
    catalog, matches = {}, defaultdict(list)
    for material in masters.records(db):
        if material.kind == 'MATERIAL' and material.status == 'ACTIVE':
            m = warehouse_ref(material)
            catalog[m['id']] = m
            matches[m['code'], m['name'], m['unit']].append(m)

    lines = []
    for src in body.orders:
        data = sources[src.line_id]
        bom = data['bom']
        for index, need in enumerate(bom['data']['requirements']):
            local = bom['material_references'][f"{need['material_id']}:{need['material_version']}"]
            candidates = matches[local['code'], local['name'], need['unit']]
            fabric = c.view(db, c.master(db, need['material_id']), need['material_version'])['data']['category'] == 'fabric'
            match = candidates[0] if len(candidates) == 1 and (candidates[0]['category'] == 'FABRIC') == fabric else None
            total = Decimal(need['quantity_per_set']) * data['target_sets']
            taken = used[src.line_id, index]
            lines.append(dict(line_id=src.line_id, version=src.version, dispatch_id=data['dispatch_id'],
                order_no=data['order']['reference_no'], product_no=data['order']['product_no'],
                bom_id=bom['id'], bom_version=bom['version'], target_sets=data['target_sets'],
                row=index, stage=need['stage'], code=local['code'], name=local['name'], unit=need['unit'],
                fabric=fabric, warehouse=match, theoretical=wh.text(total), applied=wh.text(taken),
                remaining=wh.text(max(Decimal(0), total - taken))))
    revision = max((e['sequence'] for e in entries.values()), default=0)
    return dict(lines=lines, revision=revision, fingerprint=c.payload_fingerprint(lines, 'order-materials')), sources, catalog, state, (stock, entries)


def submit(db, actor, body):
    preview, sources, catalog, state, projection = prepare(db, body)
    c.require(body.expected_version == preview['revision'] and body.fingerprint == preview['fingerprint'],
              '申请余量、物料版本或仓库记录已变化，请重新汇总')
    c.require(not body.due_date or body.due_date >= body.business_date, '需料日期不能早于申请日期', 422)
    available = {(r['line_id'], r['row']): r for r in preview['lines']}
    grouped = defaultdict(list)
    for part in body.parts:
        line = available.pop((part.line_id, part.row), None)
        c.require(line is not None, 'BOM 物料行重复或不属于已选订单', 422)
        c.require(part.quantity <= Decimal(line['remaining']), '本次申请超过未申请量，请核对已有申请', 422)
        m = catalog.get(part.material_id)
        c.require(m and m['revision'] == part.material_revision, '仓库物料已变更，请重新核对')
        c.require(m['unit'] == line['unit'] and (m['category'] == 'FABRIC') == line['fabric'],
                  '仓库物料类别和单位必须一致', 422)
        c.require(m == line['warehouse'] or len(part.mapping_basis) >= 4, '人工对应仓库物料须填写核对依据', 422)
        grouped[m['id']].append(part)

    ids, totals = [], []
    for group, (key, parts) in enumerate(grouped.items(), 1):
        m = catalog[key]
        total = wh.text(sum(p.quantity for p in parts))
        totals.append(dict(material=m, quantity=total, count=len(parts)))
        for number, part in enumerate(parts, 1):
            data = sources[part.line_id]
            bom = data['bom']
            need = bom['data']['requirements'][part.row]
            local = c.view(db, c.master(db, need['material_id']), need['material_version'])
            # Custody is with the requesting department. A resource is assigned only in a schedule.
            frozen = dict(scope='order', line_id=part.line_id, dispatch_id=data['dispatch_id'],
                order_no=data['order']['reference_no'], bom_id=bom['id'], bom_version=bom['version'],
                order_version=next(src.version for src in body.orders if src.line_id == part.line_id),
                target_sets=data['target_sets'], task_id='', task_name='订单领料', resource_id='',
                resource_version=0, resource_name='裁床部', execution='internal', plan_version=None,
                row=part.row, required_for_cutting=need['required_for_cutting'], stage=need['stage'],
                cutting_material=dict(id=local['id'], version=local['version'], code=local['code'], **local['data']),
                warehouse_material=m, mapping_basis=part.mapping_basis or '已核对编码、名称、类别及单位',
                batch_id=body.operation_id, group=group, group_quantity=total)
            payload = WarehouseDocumentRequest(factory_id=c.FACTORY, kind='REQUEST',
                request_id=uuid5(NAMESPACE_URL, f'cutting-batch:{actor.id}:{body.operation_id}:{group}:{number}'),
                source_system=materials.SOURCE, source_no=f'CUT-{body.operation_id}-{group}', source_line=str(number),
                source_version=str(frozen['order_version']), expected_revision=preview['revision'] + len(ids),
                business_date=body.business_date, due_date=body.due_date, reason=body.reason,
                quantity=wh.text(part.quantity), production_no=frozen['order_no'], purpose='订单领料',
                counterparty='裁床部', item_code=m['code'], item_name=m['name'], unit=m['unit'], material_category=m['category'])
            result = wh.post(db, actor, 'fabric', payload, _state=state, _commit=False,
                             _metadata={'cutting_request': frozen})
            ids.append(result['id'])
    return dict(batch_id=body.operation_id, ids=ids, groups=totals)
