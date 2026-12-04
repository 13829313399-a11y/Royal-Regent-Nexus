"""Atomic dispatch and receipt orchestration over the existing source ledgers."""
import hashlib
import json
from decimal import Decimal
from fastapi import HTTPException
from sqlalchemy import select, func, or_
from app.models.carton_procurement import CartonAuditEvent, CartonReceipt, CartonReceiptLine
from app.models.carton_supplier_portal import SupplierShipment
from app.models.carton_special_requests import UnifiedDelivery, SpecialShipment, SpecialShipmentLine, SpecialReceiptLink
from app.schemas import carton_special_requests as ss, carton_supplier_portal as ps
from app.services import carton_special_requests as special, carton_supplier_portal as portal
from app.services.carton_source_links import delivery_children, delivery_extensions


def child_key(root, suffix):
    return hashlib.sha256((root + ":" + suffix).encode()).hexdigest()


def authorize(db, user, factory, external=False):
    if external: return special.supplier(db, user, factory).id
    special.core.require_carton_factory(factory)
    from app.services.carton_customer_assignment import can_receive_all_customers
    if not can_receive_all_customers(user, factory):
        raise HTTPException(403, "没有本厂统一收料权限")
    return portal.fixed_supplier(db, factory).id


def descriptors(db, user, factory, identifier, *, external=False, read_only_all=False):
    vendor = authorize(db, user, factory, external)
    group = db.get(UnifiedDelivery, identifier)
    if group:
        if group.factory_id != factory or group.supplier_id != vendor: raise HTTPException(404, "送货单不存在")
        data = delivery_children(db, group)
        formal_id, special_ids = data["formal_id"], data["special_ids"]
        note, day, created = group.delivery_note_no, group.delivery_date, group.created_at
    elif identifier.startswith("FORMAL:"):
        formal_id, special_ids = identifier[7:], []
        formal = db.get(SupplierShipment, formal_id)
        if not formal or formal.factory_id != factory or formal.supplier_id != vendor: raise HTTPException(404, "送货单不存在")
        note, day, created = formal.delivery_note_no, formal.delivery_date, formal.created_at
    elif identifier.startswith("SPECIAL:"):
        formal_id, special_ids = "", [identifier[8:]]
        shipment = db.get(SpecialShipment, special_ids[0])
        if not shipment or shipment.factory_id != factory or shipment.supplier_id != vendor: raise HTTPException(404, "送货单不存在")
        note, day, created = shipment.delivery_note_no, shipment.delivery_date, shipment.created_at
    else: raise HTTPException(404, "送货单不存在")
    formal = db.get(SupplierShipment, formal_id) if formal_id else None
    if formal and not external and not read_only_all: portal.ensure_shipment_customers(db, user, formal)
    specials = []
    for shipment_id in special_ids:
        shipment = db.get(SpecialShipment, shipment_id)
        if not shipment or shipment.factory_id != factory or shipment.supplier_id != vendor:
            raise HTTPException(409, "送货来源关联异常，请核对原单")
        special.access(db, user, factory, shipment.request_id, external=external, receiving=not external)
        specials.append(shipment)
    return formal, specials, note, day, created


def special_defects(db, factory, shipment_ids):
    if not shipment_ids:
        return {}
    return {row[0]: dict(zip(("damaged_quantity", "rejected_quantity", "unusable_quantity"), map(str, row[1:])))
        for row in db.execute(select(SpecialReceiptLink.shipment_line_id,
            func.sum(CartonReceiptLine.damaged_quantity), func.sum(CartonReceiptLine.rejected_quantity),
            func.sum(CartonReceiptLine.unusable_quantity)).join(CartonReceiptLine,
                CartonReceiptLine.id == SpecialReceiptLink.receipt_line_id).join(CartonReceipt,
                CartonReceipt.id == CartonReceiptLine.receipt_id).join(SpecialShipmentLine,
                SpecialShipmentLine.id == SpecialReceiptLink.shipment_line_id).where(
                SpecialReceiptLink.factory_id == factory, CartonReceipt.factory_id == factory,
                SpecialShipmentLine.shipment_id.in_(shipment_ids),
                CartonReceipt.status == "POSTED").group_by(SpecialReceiptLink.shipment_line_id))}


def project(db, user, factory, identifier, *, external=False, read_only_all=False, inputs=None):
    if inputs is None:
        source = descriptors(db, user, factory, identifier, external=external, read_only_all=read_only_all)
    else:
        source = inputs["sources"][identifier]
    formal, shipments, note, day, created = source
    formal_input = inputs["formal"][formal.id] if inputs is not None and formal else None
    formal_out = portal.shipment_out(db, formal, internal=not external, projection=formal_input) if formal else None
    output, papers, receipts = [], [], []
    if formal_out:
        # Unified notes share the supplier's own frozen price with both sides.
        # Do not substitute the separate internal order cost for missing evidence,
        # or change the legacy portal's intentionally restricted projection.
        formal_sources, unmatched_sources = formal_input["sources"] if formal_input is not None else portal._shipment_sources(db, formal)
        original_by_id = {line.id: json.loads(line.snapshot_json) for line in formal_sources}
        original_by_id.update({line.id: dict(json.loads(line.snapshot_json),
            delivery_unit_price=json.loads(line.snapshot_json).get("unit_price")) for line in unmatched_sources})
        for line in formal_out["lines"]:
            original = original_by_id.get(line["id"])
            if original is not None:
                line.update(delivery_unit_price=original.get("delivery_unit_price"),
                    free_confirmed=original.get("free_confirmed") is True or original.get("pricing_kind") == "FREE", currency=original.get("currency", "CNY"),
                    source_origin=original.get("source_origin"), warehouse_unit_price=original.get("warehouse_unit_price"))
            papers.append(dict(line, source_kind="FORMAL", formal_shipment_id=formal.id))
        receipts.extend(batch for batch in formal_out.get("acceptance_history", []) if batch.get("receipt_id"))
    defect_totals = inputs["defects"] if inputs is not None else special_defects(db, factory, [row.id for row in shipments])
    correction = bool(formal_out and formal_out["requires_correction"])
    for shipment in shipments:
        if inputs is not None and shipment.request_id in inputs["special_details"]:
            detail = dict(inputs["special_details"][shipment.request_id])
        else:
            options = {"mark_assets_by_order": inputs["special_marks"], "inputs": inputs["special_requests"][shipment.request_id]} if inputs is not None else {}
            detail = special.detail(db, user, factory, shipment.request_id, external=external, receiving=not external, **options)
            if inputs is not None:
                inputs["special_details"][shipment.request_id] = dict(detail)
        chosen = next(value for value in detail["shipments"] if value["id"] == shipment.id)
        detail["shipments"] = [chosen]
        output.append(detail)
        receipts.extend(chosen["receipts"])
        correction = correction or any(item["status"] == "REVERSED" for item in chosen["receipts"])
        for line in chosen["lines"]:
            frozen = line["snapshot"]
            papers.append({**frozen, **defect_totals.get(line["id"], {}), "id": line["id"], "quantity": line["quantity"],
                "source_kind": "SPECIAL", "source_type": "SPECIAL_REQUEST", "order_line_id": None,
                "special_request_id": detail["id"], "special_shipment_id": shipment.id,
                "special_request_revision": detail["revision"], "original_special_line_id": line["request_line_id"],
                "origin": detail["origin"], "requester_name": detail["requester_name"], "workshop_id": detail["workshop_id"],
                "purpose": detail["purpose"], "customer_name": frozen.get("customer_name", ""), "customer_code": frozen.get("customer_code", ""),
                "order_no": detail["request_no"], "child_no": str(frozen["line_no"]),
                "contract_no": "", "customer_po": "", "currency": "CNY",
                "delivery_unit_price": None if frozen.get("source_origin") == "WAREHOUSE_MANUAL" else frozen["unit_price"],
                "free_confirmed": frozen["pricing_kind"] == "FREE",
                "remaining_quantity": line["remaining_quantity"], "receivable_quantity": line["remaining_quantity"],
                "closed_quantity": line.get("closed_quantity", "0"),
                "received_quantity": line["gross_received_quantity"], "effective_quantity": line["effective_received_quantity"]})
    from app.services.carton_supplier_manual_evidence import DOCUMENT_EVENT
    supplement = inputs["notes"].get((identifier, DOCUMENT_EVENT)) if inputs is not None else db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == factory,
        CartonAuditEvent.entity_id == identifier, CartonAuditEvent.event_type == DOCUMENT_EVENT))
    if supplement:
        original = json.loads(supplement.detail_json)
        by_source = {row["shipment_line_id"]: row for row in original["rows"]}
        for paper in papers:
            if paper["id"] in by_source:
                paper.update(delivery_unit_price=by_source[paper["id"]].get("unit_price"),
                    supplier_original_supplemented=True, supplier_original_file=original["evidence"]["filename"])
    pending = any(Decimal(str(paper.get("receivable_quantity", paper.get("remaining_quantity", "0")))) > 0 for paper in papers)
    correction = correction and pending
    status = formal_out["status"] if formal_out and not shipments else "RECEIPT_REVERSED" if correction else "SENT" if pending else "RECEIVED"
    from app.services.carton_delivery_reopening import events as reopen_events
    reopen_history = [dict(json.loads(event.detail_json), created_at=event.created_at) for kind, ids in [
        ("supplier_shipment", [formal.id] if formal else []), ("carton_special_shipment", [item.id for item in shipments])]
        for event in (sorted((e for i in set(ids) for e in inputs["reopened"].get((kind, i), [])), key=lambda e: e.sequence)
                      if inputs is not None else reopen_events(db, factory, kind, ids))]
    imported = inputs["notes"].get((identifier, 'SUPPLIER_DELIVERY_IMPORTED')) if inputs is not None else db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == factory,
        CartonAuditEvent.entity_id == identifier, CartonAuditEvent.event_type == 'SUPPLIER_DELIVERY_IMPORTED'))
    source_file = json.loads(imported.detail_json).get('source_file', {}) if imported else {}
    formal_allowed = bool(formal and (external or (formal.id in inputs["allowed"] if inputs is not None else portal.visible_shipment(db, user, formal))))
    formal_pending = bool(formal_out and (
        formal_out.get("requires_correction") or any(
            Decimal(str(line.get("receivable_quantity", line.get("remaining_quantity")) or 0)) > 0
            for line in formal_out["lines"])))
    special_allowed = any(item["continuation"] if external else item["permissions"]["can_receive"] for item in output)
    can_operate = (identifier.startswith("FORMAL:") and formal_allowed) or (
        special_allowed or (formal_allowed and formal_pending))
    return {"id": identifier, "factory_id": factory, "delivery_note_no": note, "delivery_date": day, "created_at": created,
        "source_filename": source_file.get('filename', ''), "source_sha256": source_file.get('sha256', ''),
        "formal": formal_out, "special": output, "lines": papers, "receipts": receipts,
        "requires_correction": correction, "can_operate": can_operate,
        "status": status, "shortfall_reopen_history": reopen_history,
        "revision": formal_out["revision"] if formal_out else max((item["revision"] for item in output), default=1)}


def workspace(db, user, factory, *, external=False, responsibility_scope="OWN"):
    if responsibility_scope not in {"OWN", "ALL"}: raise HTTPException(422, "客户范围无效")
    vendor = authorize(db, user, factory, external)
    from app.services.carton_supplier_projection import shipment_page_inputs
    from app.services.carton_special_marks import associated_files
    from app.services.carton_special_delivery_inputs import request_inputs
    from app.services.carton_supplier_read_inputs import batches
    from app.services.carton_delivery_reopening import events as reopen_events
    from app.services.carton_supplier_manual_evidence import DOCUMENT_EVENT

    groups = list(db.scalars(select(UnifiedDelivery).where(UnifiedDelivery.factory_id == factory, UnifiedDelivery.supplier_id == vendor)))
    formal = {r.id: r for r in db.scalars(select(SupplierShipment).where(
        SupplierShipment.factory_id == factory, SupplierShipment.supplier_id == vendor))}
    specials = {r.id: r for r in db.scalars(select(SpecialShipment).where(
        SpecialShipment.factory_id == factory, SpecialShipment.supplier_id == vendor))}
    allowed = set(formal) if external else portal.visible_shipment_ids(db, user, factory, list(formal.values()))
    linked_formal, linked_special, sources = set(), set(), {}
    extensions = {}
    for ids in batches([group.id for group in groups]):
        extensions.update(delivery_extensions(db, factory, ids))
    for group in groups:
        children = delivery_children(db, group, extensions)
        formal_id, special_ids = children["formal_id"], children["special_ids"]
        linked_formal.add(formal_id)
        linked_special.update(special_ids)
        if formal_id in formal and formal_id not in allowed and responsibility_scope == "OWN":
            continue
        if any(i not in specials for i in special_ids):
            raise HTTPException(409, "送货来源关联异常，请核对原单")
        sources[group.id] = (formal.get(formal_id), [specials[i] for i in special_ids],
            group.delivery_note_no, group.delivery_date, group.created_at)
    for row in formal.values():
        if row.id not in linked_formal and (row.id in allowed or responsibility_scope == "ALL"):
            sources["FORMAL:" + row.id] = (row, [], row.delivery_note_no, row.delivery_date, row.created_at)
    for row in specials.values():
        if row.id not in linked_special:
            sources["SPECIAL:" + row.id] = (None, [row], row.delivery_note_no, row.delivery_date, row.created_at)
    notes, reopened = {}, {}
    for ids in batches(list(sources)):
        for event in db.scalars(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == factory,
                CartonAuditEvent.entity_id.in_(ids), CartonAuditEvent.event_type.in_([DOCUMENT_EVENT, 'SUPPLIER_DELIVERY_IMPORTED']))):
            notes.setdefault((event.entity_id, event.event_type), event)
    for kind, lookup in [("supplier_shipment", formal), ("carton_special_shipment", specials)]:
        for ids in batches(list(lookup)):
            for event in reopen_events(db, factory, kind, ids):
                reopened.setdefault((kind, event.entity_id), []).append(event)
    projected_rows = {formal_row.id: formal_row for formal_row, _, _, _, _ in sources.values() if formal_row is not None}
    request_ids = {row.request_id for _, own, _, _, _ in sources.values() for row in own}
    special_inputs = request_inputs(db, factory, vendor, request_ids, external=external)
    marks = associated_files(db, user, factory, external=external, request_ids=request_ids) if request_ids else {}
    defects = {}
    for ids in batches(list(specials)):
        defects.update(special_defects(db, factory, ids))
    inputs = dict(sources=sources, special_marks=marks, formal=shipment_page_inputs(db, list(projected_rows.values()), internal=not external),
        special_requests=special_inputs, special_details={}, defects=defects, allowed=allowed, notes=notes, reopened=reopened)
    items = []
    for identifier in sources:
        try:
            items.append(project(db, user, factory, identifier, external=external, inputs=inputs))
        except HTTPException as exc:
            if exc.status_code not in {403, 404}:
                raise
    items.sort(key=lambda item: (item["created_at"], item["id"]), reverse=True)
    options = {"workshops": []}
    if not external:
        from app.models.carton_master import CartonMasterRecord
        options["workshops"] = [{"id": row.id, "name": row.code} for row in db.scalars(select(CartonMasterRecord).where(
            CartonMasterRecord.factory_id == factory, CartonMasterRecord.kind == "WORKSHOP", CartonMasterRecord.status == "ACTIVE"))]
    return {"items": items, "total": len(items), "options": options}


def pending(db, user, factory, *, limit=3):
    """One SQL source snapshot for the count and bounded original-note preview."""
    vendor = authorize(db, user, factory)
    archived = select(UnifiedDelivery.id).where(UnifiedDelivery.factory_id == SupplierShipment.factory_id,
        UnifiedDelivery.supplier_id == SupplierShipment.supplier_id,
        UnifiedDelivery.delivery_note_no == SupplierShipment.delivery_note_no).exists()
    query = (select(SupplierShipment.id, SupplierShipment.delivery_note_no, SupplierShipment.delivery_date,
           CartonReceipt.status, func.count().over().label("total"))
        .outerjoin(CartonReceipt, CartonReceipt.id == SupplierShipment.receipt_id)
        .where(SupplierShipment.factory_id == factory, SupplierShipment.supplier_id == vendor, ~archived,
               or_(SupplierShipment.status == "SENT", CartonReceipt.status == "REVERSED"))
        .order_by(SupplierShipment.created_at.desc(), SupplierShipment.id.desc()))
    # Receiving authorization is factory-wide. The window and preview see one database snapshot.
    rows = db.execute(query.limit(max(1, limit))).all()
    return {"factory_id": factory, "total": rows[0].total if rows else 0, "items": [
        {"id": row.id, "delivery_note_no": row.delivery_note_no, "delivery_date": row.delivery_date,
         "requires_correction": row.status == "REVERSED"} for row in rows[:limit]]}


def dispatch(db, user, payload, *, commit=True, source=None, unmatched_lines=None):
    try:
        user = special.locked_actor(db, user, payload.factory_id)
        vendor = special.supplier(db, user, payload.factory_id, "carton_supplier:edit")
        digest = portal.fingerprint(payload)
        if source:
            digest = hashlib.sha256((digest + special.pack(dict(source_file=source,
                unmatched_lines=[line.model_dump(mode='json') for line in unmatched_lines or []]))).encode()).hexdigest()
        old = db.scalar(select(UnifiedDelivery).where(UnifiedDelivery.factory_id == payload.factory_id,
            UnifiedDelivery.created_by == user.id, UnifiedDelivery.request_key == payload.request_id))
        if old:
            if old.fingerprint != digest: raise HTTPException(409, "提交标识已用于其他送货内容")
            return project(db, user, payload.factory_id, old.id, external=True)
        extras = list(unmatched_lines or [])
        for number, item in enumerate(payload.extra_lines, 1):
            if item.unit_price == 0 and not item.free_confirmed:
                raise HTTPException(422, "额外送货零单价须明确确认免费")
            extras.append(ps.UnmatchedShipLine(source_sheet="东康手工送货单", source_row=number,
                item_no=item.item_no, packaging_type=item.packaging_type, paper_quality=item.paper_quality,
                specification=item.specification, quantity=item.quantity, unit=item.unit, unit_price=item.unit_price))
        evidence = source or ({"origin": "SUPPLIER_EXTRA", "extra_lines":
            [item.model_dump(mode="json") for item in payload.extra_lines]} if extras else None)
        # Bind manual extra-line provenance (including dimensions and explicit
        # free status) to the original command, beyond the paper projection.
        audit_id = "CAE-DISPATCH-" + hashlib.sha256(
            f"{payload.factory_id}:{user.id}:{payload.request_id}".encode()).hexdigest()
        previous = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.id == audit_id))
        if previous:
            detail = json.loads(previous.detail_json)
            if previous.event_type != "CARTON_DELIVERY_DISPATCHED" or detail.get("fingerprint") != digest:
                raise HTTPException(409, "此提交标识已用于其他送货内容")
            return project(db, user, payload.factory_id, detail["delivery_id"], external=True)
        if payload.special_requests:
            return dispatch_continuation(db, user, vendor, payload, digest, extras, evidence, commit=commit)
        shipment = portal.create_shipment(db, user, ps.ShipmentCreate(factory_id=payload.factory_id,
            request_id=payload.request_id, delivery_note_no=payload.delivery_note_no, delivery_date=payload.delivery_date,
            lines=payload.formal_lines, unmatched_lines=extras), commit=False, source=evidence)
        result = project(db, user, payload.factory_id, "FORMAL:" + shipment["id"], external=True)
        event = special.core._audit(db, user, payload.factory_id, "CARTON_DELIVERY_DISPATCHED", "supplier_shipment",
            shipment["id"], {"fingerprint": digest, "delivery_id": result["id"]})
        event.id = audit_id
        db.flush()
        if commit:
            db.commit()
        return result
    except Exception:
        db.rollback(); raise


def dispatch_continuation(db, user, vendor, payload, digest, extras, evidence, *, commit):
    from app.services.carton_supplier_evidence_guard import ensure_evidence_open

    factory = payload.factory_id
    note = payload.delivery_note_no
    ensure_evidence_open(db, factory, vendor.id, payload.delivery_date)
    for model in (UnifiedDelivery, SupplierShipment, SpecialShipment, CartonReceipt):
        if db.scalar(select(model.id).where(model.factory_id == factory, model.supplier_id == vendor.id,
                                            model.delivery_note_no == note).limit(1)):
            raise HTTPException(409, "供应商原送货单号已登记，请核对原单")
    formal_id = ""
    if payload.formal_lines or extras:
        formal = portal.create_shipment(db, user, ps.ShipmentCreate(factory_id=factory,
            request_id=child_key(payload.request_id, "FORMAL"), delivery_note_no=note,
            delivery_date=payload.delivery_date, lines=payload.formal_lines, unmatched_lines=extras),
            commit=False, source=evidence)
        formal_id = formal["id"]
    special_ids = []
    for item in payload.special_requests:
        result = special.ship(db, user, item.id, ss.Ship(factory_id=factory,
            request_id=child_key(payload.request_id, item.id), expected_revision=item.expected_revision,
            version_id=item.version_id, delivery_note_no=note, delivery_date=payload.delivery_date, lines=item.lines),
            commit=False, allow_shared_note=True, source=evidence)
        special_ids.append(next(shipment["id"] for shipment in result["shipments"] if shipment["delivery_note_no"] == note))
    group = UnifiedDelivery(id=special.uid("CUD-"), factory_id=factory, supplier_id=vendor.id,
        delivery_note_no=note, delivery_date=payload.delivery_date.isoformat(),
        children_json=special.pack({"formal_id": formal_id, "special_ids": special_ids}), request_key=payload.request_id,
        fingerprint=digest, created_by=user.id, created_at=special.core.now_text())
    db.add(group)
    db.flush()
    if evidence:
        special.core._audit(db, user, factory, "SUPPLIER_DELIVERY_IMPORTED", "carton_unified_delivery",
                            group.id, {"source_file": evidence, "registration_mode": "SHIPMENT"})
        db.flush()
    result = project(db, user, factory, group.id, external=True)
    if commit:
        db.commit()
    return result


def receive(db, user, identifier, payload):
    try:
        user = special.locked_actor(db, user, payload.factory_id)
        formal, shipments, _, _, _ = descriptors(db, user, payload.factory_id, identifier)
        digest, saved = special.replay(db, user, payload, "UNIFIED_RECEIVE", identifier)
        if saved: return saved
        available = {shipment.id: shipment for shipment in shipments}
        for item in payload.special:
            shipment = available.get(item.shipment_id)
            if shipment is None or shipment.request_id != item.request_id:
                raise HTTPException(422, "样板或杂单明细不属于此原送货单")
            request = special.access(db, user, payload.factory_id, item.request_id, receiving=True)
            special.require_continuation(db, request)
        if payload.formal:
            if formal is None: raise HTTPException(422, "此送货单没有采购订单明细")
            portal.receive_shipment(db, user, formal.id, ps.ShipmentReceive(factory_id=payload.factory_id,
                request_id=child_key(payload.request_id, "FORMAL"), acceptance_date=payload.acceptance_date,
                **payload.formal.model_dump()), commit=False, delivery_group_id=identifier)
        for item in payload.special:
            shipment = available[item.shipment_id]
            special.receive(db, user, shipment.request_id, shipment.id, ss.Receive(factory_id=payload.factory_id,
                request_id=child_key(payload.request_id, shipment.id), expected_revision=item.expected_revision,
                acceptance_date=payload.acceptance_date, lines=item.lines, received_kind=item.received_kind,
                workshop_id=item.workshop_id, requester_name=item.requester_name,
                remaining_action=item.remaining_action, close_reason=item.close_reason), commit=False)
        result = project(db, user, payload.factory_id, identifier)
        event = special.core._audit(db, user, payload.factory_id, "UNIFIED_RECEIVED", "carton_unified_delivery", identifier,
            {"fingerprint": digest, "request_id": payload.request_id, "response": result})
        event.id = special.replay_id(user, payload)
        db.commit()
        return result
    except Exception:
        db.rollback(); raise


def reopen_shortfall(db, user, identifier, payload):
    from app.services import carton_delivery_reopening as reopening
    try:
        user = special.locked_actor(db, user, payload.factory_id)
        formal, shipments, _, _, _ = descriptors(db, user, payload.factory_id, identifier)
        digest, saved = special.replay(db, user, payload, "UNIFIED_REOPEN_SHORTFALL", identifier)
        if saved: return saved
        if not identifier.startswith("FORMAL:") or payload.special:
            raise HTTPException(409, "历史送货单仅供追溯")
        if payload.formal:
            if formal is None: raise HTTPException(422, "此原单没有普通采购明细")
            reopening.formal(db, user, formal, payload.formal, payload.reason)
        result = project(db, user, payload.factory_id, identifier)
        event = special.core._audit(db, user, payload.factory_id, "UNIFIED_CLOSURE_REOPENED", "carton_unified_delivery", identifier,
            {"fingerprint": digest, "request_id": payload.request_id, "response": result})
        event.id = special.replay_id(user, payload)
        db.commit()
        return result
    except Exception:
        db.rollback(); raise
