"""Immutable cutover and supplier evidence from reviewed opening stock."""
import json
from decimal import Decimal
from collections import defaultdict, deque
from sqlalchemy import select
from fastapi import HTTPException

from app.models.carton_procurement import CartonAuditEvent, CartonSupplier, CartonInventoryMovement
from app.models.carton_positions import CartonPositionEntry
from app.services.carton_inventory_identity import FIELDS, inventory_key, legacy_key


CUTOVER_ID_PREFIX = "CIM-OPEN-"


def cutover_opening(movement):
    return movement.source_type == "HISTORY_INVENTORY" and movement.id.startswith(CUTOVER_ID_PREFIX)


def cutover_ids(rows):
    # Whole-batch cancellation is posted at each original cutover timestamp.
    # An individual reversal later in the ledger is an adjustment on that date.
    originals = {row.id: row for row in rows if cutover_opening(row)}
    ids = set(originals)
    for row in rows:
        original = originals.get(row.reversal_of_movement_id)
        if (original is not None and row.movement_type == "REVERSAL"
                and row.factory_id == original.factory_id and row.occurred_at == original.occurred_at
                and row.quantity == -original.quantity):
            ids.add(row.id)
    return ids


def opening_rows(db, factory, batch_ids=None):
    query = select(CartonAuditEvent).where(CartonAuditEvent.factory_id == factory,
        CartonAuditEvent.event_type == "HISTORY_INVENTORY_IMPORTED")
    if batch_ids is not None:
        query = query.where(CartonAuditEvent.entity_id.in_(batch_ids))
    return {row["movement_id"]: row for event in db.scalars(query)
            for row in json.loads(event.detail_json).get("rows", []) if row.get("movement_id")}


def supplier_id(suppliers, label):
    label = label.strip().casefold()
    if label == "东康":
        label = "heyuan-dongkang"
    matches = [s for s in suppliers if label in {s.id.casefold(), s.supplier_code.casefold(), s.supplier_name.casefold()}]
    if len(matches) != 1:
        raise HTTPException(422, "原供应商未唯一匹配本厂供方，请核对名称或编码；查不清可留空")
    return matches[0].id


RETURN_EVENT = "OPENING_RETURN_SOURCE_VERIFIED"


def bin_voucher_allocator(parts, location, verified, reversals):
    """Reserve a return against its identified lot and its real physical bin."""
    local = [p for p in parts if p.location_id == location]
    plain_issue = False
    shared = any(p.transfer_id for p in local)
    for part in local:
        if part.quantity < 0 and part.movement_id not in verified:
            plain_issue = True
        if plain_issue and part.quantity > 0:
            # New stock came in after unassigned stock went out. Previously
            # confirmed returns can already occupy the only carried-over units.
            shared = True
            break
    if not shared:
        fresh = all(p.quantity > 0 and p.movement_id not in reversals for p in local)
        deposited = {p.movement_id: p.quantity for p in local}
        newly_reserved = defaultdict(Decimal)
        def direct(origin, limit, commit=False):
            possible = deposited.get(origin, 0)
            if not fresh:
                possible = balance = Decimal(0)
                for part in local:
                    balance += part.quantity
                    if part.movement_id == origin:
                        possible += part.quantity
                    else:
                        returned = reversals.get(part.movement_id, part.movement_id)
                        matched = sum((Decimal(a["quantity"]) for a in verified.get(returned, ())
                                       if a["movement_id"] == origin), Decimal(0))
                        possible += matched if part.quantity > 0 else -matched
                    possible = min(possible, balance)
            amount = max(0, min(limit, possible - newly_reserved[origin]))
            if commit:
                newly_reserved[origin] += amount
            return amount
        return direct

    # Within this paper only, each posting has two finite quantities: what was
    # left in its bin and what was sent onward. Every voucher shares those limits.
    limits = defaultdict(dict)
    balance, last, sent = defaultdict(Decimal), {}, {}

    def add(start, end, quantity):
        if start is not None and quantity > 0:
            limits[start][end] = limits[start].get(end, 0) + quantity

    def reserve(origin, target, limit, commit):
        if origin not in limits or target is None:
            return Decimal(0)
        # A trial can reroute its own units. Paths reserved by older returns
        # have already been deducted from limits and cannot be reused.
        remaining = defaultdict(dict, {a: dict(routes) for a, routes in limits.items()})
        total = Decimal(0)
        while total < limit:
            previous = {origin: None}
            queue = deque([origin])
            while queue and target not in previous:
                start = queue.popleft()
                for end, left in remaining[start].items():
                    if left > 0 and end not in previous:
                        previous[end] = start
                        queue.append(end)
            if target not in previous:
                break
            path, end = [], target
            while end != origin:
                path.append((previous[end], end))
                end = previous[end]
            taken = min(limit - total, *(remaining[a][b] for a, b in path))
            for a, b in path:
                remaining[a][b] -= taken
                remaining[b][a] = remaining[b].get(a, 0) + taken
            total += taken
        if commit:
            for start, ends in limits.items():
                for end in ends:
                    ends[end] = remaining[start][end]
        return total

    for part in parts:
        loc, amount, after = part.location_id, part.quantity, part.id
        before = last.get(loc)
        balance[loc] += amount
        # Consume all previously verified vouchers at the actual return bin,
        # before advancing its remaining balance to this posting.
        if amount < 0 and part.movement_id in verified:
            for item in verified[part.movement_id]:
                quantity = Decimal(item["quantity"])
                if reserve(item["movement_id"], before, quantity, True) != quantity:
                    raise HTTPException(409, "此前退货凭证与实际调仓数量未对平，请核对旧单及调拨记录")
        add(before, after, balance[loc] - max(amount, 0))
        last[loc] = after
        if part.transfer_id:
            if amount < 0:
                sent[part.transfer_id] = (before, -amount)
            else:
                outbound = sent.pop(part.transfer_id, None)
                if not outbound or outbound[1] != amount:
                    raise HTTPException(409, "调仓分账的调入和调出未对平，请核对调拨单")
                add(outbound[0], after, amount)
        elif amount > 0:
            restored = verified.get(reversals.get(part.movement_id))
            if restored:
                for item in restored:
                    add(item["movement_id"], after, Decimal(item["quantity"]))
            elif part.movement_id not in reversals:
                add(part.movement_id, after, amount)
    return lambda origin, limit, commit=False: reserve(origin, last.get(location), limit, commit)


def prepare_return(db, movement, payload, user):
    """Pin the supplier for an independent opening return before posting stock."""
    from app.services.carton_procurement import _audit
    factory = movement.factory_id
    rows = list(db.scalars(select(CartonInventoryMovement).where(
        CartonInventoryMovement.factory_id == factory, CartonInventoryMovement.order_line_id.is_(None),
        *[getattr(CartonInventoryMovement, field) == getattr(movement, field) for field in FIELDS])))
    reversed_ids = {row.reversal_of_movement_id for row in rows if row.reversal_of_movement_id}
    credits = [r for r in rows if r.quantity > 0 and r.id not in reversed_ids and not r.reversal_of_movement_id]
    if not any(r.source_type == "HISTORY_INVENTORY" for r in credits):
        if payload.original_supplier or payload.original_document_no:
            raise HTTPException(409, "旧备份补证仅适用于独立期初库存，请核对原库存来源")
        return
    parts = list(db.scalars(select(CartonPositionEntry).where(CartonPositionEntry.factory_id == factory,
        CartonPositionEntry.inventory_key.in_([inventory_key(movement), legacy_key(movement)])).order_by(CartonPositionEntry.id)))
    balances = defaultdict(Decimal)
    for part in parts:
        balances[part.location_id] += part.quantity
    location = payload.location_id
    if not location:
        locations = [key for key, amount in balances.items() if amount > 0]
        if len(locations) != 1:
            raise HTTPException(422, "该库存分布在多个仓位，请选择实际操作仓位")
        location = locations[0]
    verified = {event.entity_id: json.loads(event.detail_json)["allocations"]
        for event in db.scalars(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == factory,
            CartonAuditEvent.event_type == RETURN_EVENT, CartonAuditEvent.entity_id.in_([r.id for r in rows])))}
    reversals = {r.id: r.reversal_of_movement_id for r in rows if r.reversal_of_movement_id}
    allocate = bin_voucher_allocator(parts, location, verified, reversals)
    credits = [r for r in credits if allocate(r.id, Decimal("0.0001")) > 0]
    originals = [r for r in credits if r.source_type == "HISTORY_INVENTORY"]
    if not originals:
        if payload.original_supplier or payload.original_document_no or not credits:
            raise HTTPException(409, "所选仓位没有可追溯的期初凭证余量，请核对原库存来源")
        return
    proofs = opening_rows(db, factory, {r.source_id for r in originals})
    document = payload.original_document_no.strip()
    explicitly_checked = bool(payload.original_supplier.strip() or document)
    incomplete = HTTPException(409, "无法确定供应商来源，请先凭旧备份核对本仓期初纸品，并填写原供应商及原凭证号，库存尚未扣减")
    if explicitly_checked:
        if not payload.original_supplier.strip() or not document:
            raise incomplete
        supplier = supplier_id(db.scalars(select(CartonSupplier).where(CartonSupplier.factory_id == factory)), payload.original_supplier)
    else:
        suppliers = {proofs.get(r.id, {}).get("original_supplier_id") for r in originals}
        documents = {proofs.get(r.id, {}).get("original_document_no") for r in originals}
        if (len(suppliers) != 1 or not all(suppliers) or len(documents) != 1 or len(credits) != len(originals)
                or any(not proofs.get(r.id, {}).get("original_document_no") for r in originals)):
            raise incomplete
        supplier = suppliers.pop()
    remaining = -movement.quantity
    allocations = []
    # Match an existing voucher first; never charge a blank source ahead of
    # the exact original the warehouse has already recorded.
    for origin in sorted(originals, key=lambda r: (
            not bool(proofs.get(r.id, {}).get("original_document_no")), r.occurred_at, r.id)):
        proof = proofs.get(origin.id, {})
        known_supplier, known_doc = proof.get("original_supplier_id"), proof.get("original_document_no")
        if (known_supplier and supplier != known_supplier) or (document and known_doc and known_doc != document):
            continue
        take = allocate(origin.id, remaining, commit=True)
        if take > 0:
            allocations.append({"movement_id": origin.id, "quantity": str(take), "original_document_no": known_doc or document})
            remaining -= take
        if remaining == 0:
            break
    if remaining:
        raise HTTPException(409, "本仓期初凭证可退数量不足或与所填原供应商、凭证不符，请核对原单")
    movement.source_type = "OPENING_RETURN"
    _audit(db, user, factory, RETURN_EVENT, "carton_inventory_movement", movement.id, {
        "supplier_id": supplier, "backup_checked": explicitly_checked, "location_id": location,
        "allocations": allocations})
    db.flush()


def verified_return_supplier(db, movement):
    event = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == movement.factory_id,
        CartonAuditEvent.event_type == RETURN_EVENT, CartonAuditEvent.entity_id == movement.id))
    return json.loads(event.detail_json)["supplier_id"] if event else None


def latest_inbound_dates(db, factory, movements):
    from app.services.carton_ledger_time import ledger_time
    batch_ids = {m.source_id for m in movements if m.source_type == "HISTORY_INVENTORY" and cutover_opening(m)}
    proofs = opening_rows(db, factory, batch_ids) if batch_ids else {}
    latest = {}
    for row in movements:
        if row.movement_type != "INBOUND" and not (
            row.source_type == "HISTORY_INVENTORY" and row.movement_type == "ADJUSTMENT" and row.quantity > 0
        ):
            continue
        key = inventory_key(row)
        value = proofs.get(row.id, {}).get("original_inbound_at") or row.occurred_at
        if key not in latest or ledger_time(value) > ledger_time(latest[key]):
            latest[key] = value
    return latest
