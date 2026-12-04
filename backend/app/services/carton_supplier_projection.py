"""Bounded, request-local evidence for supplier reads; never used by write guards.

Authorization selects the orders before entering here. Quantities still come from
the canonical receipt/replenishment functions, with no cache across requests.
"""
from collections import defaultdict

from sqlalchemy import select

from app.models.carton_procurement import CartonAuditEvent, CartonReceipt, CartonReceiptLine
from app.models.carton_supplier_portal import SupplierAttachment
from app.services.carton_supplier_read_inputs import batches, order_inputs


def order_event_inputs(db, factory, orders, replacement_ids):
    import json
    from app.services import carton_replenishment_supplier as replacement
    from app.services.carton_replenishment import cancelled_issue_ids
    latest = {}
    affected = [o.id for o in orders if o.rush or o.status == 'CANCELLED']
    for part in batches(affected):
        for event in db.scalars(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == factory,
                CartonAuditEvent.entity_type == 'carton_order', CartonAuditEvent.entity_id.in_(part),
                CartonAuditEvent.event_type.in_(['ORDER_RUSH_MARKED', 'SUPPLIER_CANCELLATION_ACKNOWLEDGED']))
                .order_by(CartonAuditEvent.sequence)):
            latest[event.entity_id, event.event_type] = event
    promises, cancelled = {}, set()
    for part in batches(list(replacement_ids)):
        cancelled.update(db.scalars(cancelled_issue_ids(factory).where(CartonAuditEvent.entity_id.in_(part))))
        for event in db.scalars(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == factory,
                CartonAuditEvent.event_type == replacement.EVENT, CartonAuditEvent.entity_id.in_(part))
                .order_by(CartonAuditEvent.sequence)):
            detail = json.loads(event.detail_json)
            promises[event.entity_id, detail['line_id']] = detail
    return dict(order_events=latest, replacement_promises=promises, cancelled_replacements=cancelled)


def order_page_out(db, orders, *, internal=False):
    from app.services import carton_supplier_portal as portal
    from app.services import carton_replenishment_supplier as replacement
    from app.services.carton_replenishment_receipts import legacy_review_lines, options_by_line, receipt_links
    from app.services.carton_material_correction import records
    from app.services.carton_order_split import plans
    from app.services.carton_order_split_trace import schedule_split_sources
    result = []
    factory_changes = {}
    for batch in batches(orders):
        projected = order_inputs(db, batch)
        # Match order_out's early return before evaluating any quantity evidence.
        batch = [order for order in batch if internal or portal.latest_issue(db, order, projection=projected[order.id])]
        if not batch:
            continue
        factory = batch[0].factory_id
        line_ids = [line.id for order in batch for line in projected[order.id]["lines"]]
        fulfilled, pending, shipped, options, reserved, blocked, posted = {}, {}, {}, {}, {}, set(), defaultdict(int)
        replacements = projected[batch[0].id]["replacement_states"]
        links = receipt_links(db, factory) if replacements else {}
        events = order_event_inputs(db, factory, batch, replacements)
        for ids in batches(line_ids):
            fulfilled.update(portal.fulfilled_by_line(db, ids))
            pending.update(portal._pending_received_by_line(db, ids))
            shipped.update(portal.outstanding(db, ids))
            options.update(options_by_line(db, factory, ids))
            blocked.update(legacy_review_lines(db, factory, ids))
            reserved.update(replacement.reservations(db, factory, ids))
            if not links:
                continue
            for paper in db.scalars(select(CartonReceiptLine).join(CartonReceipt, CartonReceipt.id == CartonReceiptLine.receipt_id)
                    .where(CartonReceipt.factory_id == factory, CartonReceipt.status == "POSTED", CartonReceiptLine.order_line_id.in_(ids))):
                if paper.id in links:
                    posted[(links[paper.id]["replenishment_issue_id"], paper.order_line_id)] += paper.effective_quantity
        if factory not in factory_changes:
            corrections, splits = defaultdict(list), defaultdict(list)
            for record in records(db, factory):
                corrections[record["order_id"]].append(record)
            for plan in plans(db, factory):
                splits[plan["order_id"]].append(plan)
            factory_changes[factory] = corrections, splits
        corrections, splits = factory_changes[factory]
        traces = schedule_split_sources(db, batch)
        attachments = defaultdict(list)
        for row in db.scalars(select(SupplierAttachment).where(SupplierAttachment.factory_id == factory,
                SupplierAttachment.order_id.in_([order.id for order in batch])).order_by(SupplierAttachment.created_at.desc())):
            attachments[row.order_id].append(row)
        for order in batch:
            own = projected[order.id]
            own.update(events)
            own.update(fulfilled=fulfilled, pending=pending, outstanding=shipped, options=options,
                reserved=reserved, legacy_review=blocked, replacement_posted=posted,
                corrections=corrections[order.id], split_records=splits[order.id],
                schedule_source=traces.get(order.id), attachments=attachments[order.id])
            result.append(portal.order_out(db, order, internal=internal, projection=own))
    return result


def shipment_progress(db, shipments):
    """Read formal/unmatched paper and receipt history once per bounded set."""
    import json
    from app.services import carton_supplier_portal as portal, carton_shipment_receiving as receiving

    result = {}
    by_factory = defaultdict(dict)
    for shipment in shipments:
        by_factory[shipment.factory_id][shipment.id] = shipment
    for factory, by_id in by_factory.items():
        for ids in batches(list(by_id)):
            inputs = receiving.read_batch_inputs(db, factory, ids)
            sources = portal.shipment_sources(db, ids)
            receipt_ids = {by_id[identifier].receipt_id for identifier in ids}
            for _, events in inputs.values():
                receipt_ids.update(json.loads(event.detail_json).get("receipt_id") for event in events)
            receipts = {}
            for part in batches(sorted(receipt_ids - {None, ""})):
                receipts.update((r.id, r) for r in db.scalars(select(CartonReceipt).where(
                    CartonReceipt.factory_id == factory, CartonReceipt.id.in_(part))))
            for identifier in ids:
                shipment = by_id[identifier]
                history = receiving.batches(db, shipment, inputs=inputs[identifier], receipts=receipts)
                formal, unmatched = sources[identifier]
                result[identifier] = dict(sources=(formal, unmatched), receipt=receipts.get(shipment.receipt_id),
                    progress=receiving.progress(db, shipment, formal + unmatched, history=history),
                    events=[e for e in inputs[identifier][1] if e.event_type in receiving.EVENTS],
                    receipts=receipts)
    return result


def shipment_page_inputs(db, shipments, *, internal):
    from app.models.carton_procurement import CartonOrderLine
    from app.services import carton_supplier_portal as portal
    from app.services.carton_material_correction import records

    projected = shipment_progress(db, shipments)
    if not shipments:
        return projected
    factory = shipments[0].factory_id
    assert all(row.factory_id == factory for row in shipments)
    corrections = defaultdict(list)
    for item in records(db, factory):
        corrections[item["order_line_id"]].append(item)
    approved = [key for key, items in corrections.items() if any(item["status"] == "APPROVED" for item in items)]
    corrected = {}
    for part in batches(approved):
        corrected.update((line.id, line) for line in db.scalars(select(CartonOrderLine).where(
            CartonOrderLine.factory_id == factory, CartonOrderLine.id.in_(part))))
    last_status = {}
    for part in batches(list(projected)):
        for entry in db.scalars(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == factory,
                CartonAuditEvent.entity_type == "supplier_shipment", CartonAuditEvent.entity_id.in_(part),
                CartonAuditEvent.event_type.in_(["SUPPLIER_SHIPMENT_DEFERRED", "SUPPLIER_SHIPMENT_NON_ARRIVAL_REOPENED"]))
                .order_by(CartonAuditEvent.sequence)):
            last_status[entry.entity_id] = entry
    samples, links = defaultdict(list), {}
    if internal:
        posted = {batch["receipt_id"] for own in projected.values() for batch in own["progress"][0]
                  if batch["receipt"] and batch["receipt"].status == "POSTED"}
        for part in batches(sorted(posted)):
            for line in db.scalars(select(CartonReceiptLine).where(CartonReceiptLine.receipt_id.in_(part),
                    CartonReceiptLine.source_type == "AD_HOC").order_by(CartonReceiptLine.line_no)):
                samples[line.receipt_id].append(line)
        for part in batches([portal._sample_link_id(line.id) for lines in samples.values() for line in lines]):
            links.update((e.id, e) for e in db.scalars(select(CartonAuditEvent).where(
                CartonAuditEvent.factory_id == factory, CartonAuditEvent.id.in_(part))))
    for identifier, own in projected.items():
        papers = own["sources"][0]
        own.update(corrections=[item for key in {p.order_line_id for p in papers} for item in corrections[key]],
            corrected=corrected, last_status=last_status.get(identifier), sample_links=links)
        ids = {batch["receipt_id"] for batch in own["progress"][0] if batch["receipt"] and batch["receipt"].status == "POSTED"}
        own["samples"] = sorted((line for rid in sorted(ids) for line in samples[rid]), key=lambda line: line.line_no)
    return projected
