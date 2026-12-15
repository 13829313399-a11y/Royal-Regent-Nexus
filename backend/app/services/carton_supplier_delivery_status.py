"""Supplier shipment projections and warehouse access to delivery evidence."""
import json
from collections import defaultdict
from decimal import Decimal
from fastapi import HTTPException
from sqlalchemy import and_, or_, select
from app.models.carton_procurement import (
    CartonAuditEvent,
    CartonOrder,
    CartonOrderLine,
    CartonReceipt,
    CartonReceiptLine,
)
from app.models.carton_supplier_portal import (
    SupplierShipment,
    SupplierShipmentLine,
    SupplierShipmentUnmatchedLine,
)
from app.services import carton_supplier_receipt_link as receipt_link

from app.services.carton_supplier_access import _sample_link_id


def outstanding(db, line_ids):
    if not line_ids:
        return {}
    rows = db.execute(select(SupplierShipmentLine, SupplierShipment, CartonReceipt.status)
        .join(SupplierShipment, SupplierShipment.id == SupplierShipmentLine.shipment_id)
        .outerjoin(CartonReceipt, CartonReceipt.id == SupplierShipment.receipt_id)
        .where(or_(SupplierShipment.status == "SENT", and_(SupplierShipment.status == "RECEIVED", CartonReceipt.status == "REVERSED")),
            SupplierShipmentLine.order_line_id.in_(line_ids))).all()
    result = {}
    from app.services.carton_supplier_projection import shipment_progress
    pending = [(paper, shipment) for paper, shipment, _ in rows if not receipt_link.link_only(shipment)]
    projections = shipment_progress(db, [shipment for _, shipment in pending])
    for paper, shipment in pending:
        reserved = projections[shipment.id]["progress"][2][paper.id]["reserved_quantity"]
        result[paper.order_line_id] = result.get(paper.order_line_id, Decimal(0)) + reserved
    return result


def shipment_sources(db, shipment_ids):
    from app.services.carton_supplier_read_inputs import batches

    formal, unmatched, linked = defaultdict(list), defaultdict(list), defaultdict(set)
    for identifiers in batches(shipment_ids):
        for line in db.scalars(select(SupplierShipmentLine).where(
            SupplierShipmentLine.shipment_id.in_(identifiers)).order_by(SupplierShipmentLine.id)):
            formal[line.shipment_id].append(line)
            linked[line.shipment_id].add(json.loads(line.snapshot_json).get("original_unmatched_line_id"))
        for line in db.scalars(select(SupplierShipmentUnmatchedLine).where(
            SupplierShipmentUnmatchedLine.shipment_id.in_(identifiers)).order_by(SupplierShipmentUnmatchedLine.id)):
            if line.id not in linked[line.shipment_id]:
                unmatched[line.shipment_id].append(line)
    return {identifier: (formal[identifier], unmatched[identifier]) for identifier in shipment_ids}


def _shipment_sources(db, shipment):
    return shipment_sources(db, [shipment.id])[shipment.id]


def blocked_replacement_lines(db, factory, line_ids):
    from app.services.carton_replenishment_receipts import options_by_line, legacy_review_lines
    return set(options_by_line(db, factory, line_ids)) | legacy_review_lines(db, factory, line_ids)


def attachment_out(row):
    return {key: getattr(row, key) for key in ("id", "filename", "version", "size", "sha256", "created_at")}


def ensure_shipment_customers(db, user, shipment):
    from app.services.carton_customer_assignment import ensure_receipt_customer
    formal, unmatched = _shipment_sources(db, shipment)
    codes = set(db.scalars(select(CartonOrder.customer_code).join(CartonOrderLine, CartonOrderLine.order_id == CartonOrder.id)
        .where(CartonOrder.factory_id == shipment.factory_id, CartonOrderLine.id.in_([line.order_line_id for line in formal]))))
    codes.update(json.loads(line.snapshot_json).get("customer_code", "") for line in unmatched)
    for code in codes:
        ensure_receipt_customer(db, user, shipment.factory_id, code)


def visible_shipment(db, user, shipment):
    try:
        ensure_shipment_customers(db, user, shipment)
        return True
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
        return False


def visible_shipment_ids(db, user, factory, shipments):
    from app.services import carton_customer_assignment as assignment
    from app.services.carton_supplier_read_inputs import batches
    from app.models.carton_procurement import CartonCustomer
    ids = [row.id for row in shipments]
    if assignment.can_receive_all_customers(user, factory) or assignment.unrestricted(user, factory):
        return set(ids)
    denied = set(db.scalars(select(CartonCustomer.customer_code).where(CartonCustomer.factory_id == factory,
        ~assignment.customer_predicate(user, factory, CartonCustomer.customer_code))))
    if not denied:
        return set(ids)
    sources = shipment_sources(db, ids)
    line_codes = {}
    for part in batches(list({line.order_line_id for formal, _ in sources.values() for line in formal})):
        line_codes.update(db.execute(select(CartonOrderLine.id, CartonOrder.customer_code)
            .join(CartonOrder, CartonOrder.id == CartonOrderLine.order_id)
            .where(CartonOrder.factory_id == factory, CartonOrderLine.id.in_(part))).all())
    allowed = set()
    for identifier, (formal, unmatched) in sources.items():
        codes = [line_codes.get(line.order_line_id, "") for line in formal]
        codes.extend(json.loads(line.snapshot_json).get("customer_code", "") for line in unmatched)
        if all(code.strip().upper() not in denied for code in codes):
            allowed.add(identifier)
    return allowed


def pending_shipments(db, user, factory, *, limit=3):
    """The dashboard counts original notes across all authorized paper sources."""
    from app.services.carton_unified_deliveries import pending
    return pending(db, user, factory, limit=limit)


def _closed_source_linkable(shipment, source, history, progress):
    from app.services import carton_shipment_receiving as receiving
    return bool(shipment.status == "NOT_RECEIVED" and not shipment.receipt_id and history
        and progress[source.id]["closed_quantity"] > 0
        and all(not batch.get("legacy_unsequenced")
            and receiving.entry(batch, source)
            and receiving.amount(receiving.entry(batch, source), "received_quantity") == 0 for batch in history))


def shipment_out(db, row, *, internal=False, projection=None):
    result = {key: getattr(row, key) for key in ("id", "delivery_note_no", "delivery_date", "status", "revision", "created_at", "confirmed_at")}
    receipt = projection["receipt"] if projection is not None else db.get(CartonReceipt, row.receipt_id) if row.receipt_id else None
    correction = bool(receipt and receipt.status == "REVERSED")
    result["requires_correction"] = correction
    if correction:
        result["status"] = "RECEIPT_REVERSED"
    result["lines"] = []
    result["source_filename"] = ""
    result["source_sha256"] = ""
    formal, unmatched = projection["sources"] if projection is not None else _shipment_sources(db, row)
    from app.services import carton_shipment_receiving as receiving
    from app.services.carton_material_correction import HOLD, receipt_specification, records as material_records
    formal_ids = {paper.order_line_id for paper in formal}
    corrections = projection["corrections"] if projection is not None else [entry for entry in material_records(db, row.factory_id)
                   if entry["order_line_id"] in formal_ids] if formal_ids else []
    held = {entry["order_line_id"] for entry in corrections if entry["status"] in HOLD}
    batches, correction_batch, progress = projection["progress"] if projection is not None else receiving.progress(db, row, formal + unmatched)
    correction = correction_batch is not None
    result["requires_correction"] = correction
    if correction:
        result["status"] = "RECEIPT_REVERSED"
        receipt = correction_batch["receipt"]
    approved_ids = {entry["order_line_id"] for entry in corrections if entry["status"] == "APPROVED"}
    corrected_papers = (projection["corrected"] if projection is not None else {paper.id: paper for paper in db.scalars(select(CartonOrderLine).where(
        CartonOrderLine.id.in_(approved_ids)))}) if approved_ids and (row.status == "SENT" or correction) else {}
    for line in formal:
        snapshot = json.loads(line.snapshot_json)
        source_file = snapshot.get("source_file") or {}
        result["source_filename"] = result["source_filename"] or source_file.get("filename", "")
        result["source_sha256"] = result["source_sha256"] or source_file.get("sha256", "")
        item = {key: snapshot.get(key, "") for key in ("order_no", "contract_no", "customer_po", "item_no", "customer_name", "child_no", "packaging_type", "paper_quality", "specification", "unit")}
        item.update(id=line.id, order_line_id=line.order_line_id, quantity=str(line.quantity), source_type="FORMAL_ORDER",
                    business_kind=snapshot.get("business_kind", "REGULAR"))
        item.update(replenishment_issue_id=snapshot.get("replenishment_issue_id"),
            replenishment_document_no=snapshot.get("replenishment_document_no"), responsibility=snapshot.get("responsibility"))
        item["material_correction_pending"] = line.order_line_id in held
        current_paper = corrected_papers.get(line.order_line_id) if line.order_line_id in approved_ids else None
        if current_paper is not None:
            item.update(packaging_type=current_paper.packaging_type, paper_quality=current_paper.paper_quality,
                specification=receipt_specification(db, current_paper, approved=True), dimension_unit=current_paper.dimension_unit,
                material_correction_note='已按双方确认的资料更正；原送货资料保留')
        if internal:
            item.update(unit_price=snapshot.get("unit_price", "0"),
                delivery_unit_price=snapshot.get("delivery_unit_price"),
                free_confirmed=snapshot.get("free_confirmed") is True or snapshot.get("pricing_kind") == "FREE",
                currency=snapshot.get("currency", "CNY"))
            if snapshot.get("original_unmatched_line_id"):
                item["original_unmatched_line_id"] = snapshot["original_unmatched_line_id"]
            original = snapshot.get("original_source_material")
            if original:
                item["source_material"] = {key: original.get(key) for key in ("packaging_type", "paper_quality", "specification", "source_sheet", "source_row")}
                if original.get("packaging_type_explicit") is False:
                    item["source_material"]["packaging_type"] = ""
        result["lines"].append(item)
    for line in unmatched:
        snapshot = json.loads(line.snapshot_json)
        source_file = snapshot.get("source_file") or {}
        result["source_filename"] = result["source_filename"] or source_file.get("filename", "")
        result["source_sha256"] = result["source_sha256"] or source_file.get("sha256", "")
        item = {key: snapshot.get(key, "") for key in ("order_no", "contract_no", "customer_po", "item_no", "customer_name", "child_no", "packaging_type", "paper_quality", "specification", "unit")}
        item.update(id=line.id, order_line_id=None, quantity=str(line.quantity), source_type="AD_HOC_REVIEW")
        if internal:
            item.update(unit_price=str(snapshot["unit_price"]) if snapshot.get("unit_price") is not None else None,
                delivery_unit_price=snapshot.get("unit_price"),
                free_confirmed=snapshot.get("free_confirmed") is True or snapshot.get("pricing_kind") == "FREE", currency="CNY",
                closed_source_linkable=_closed_source_linkable(row, line, batches, progress))
        classified = next((receiving.entry(batch, line) for batch in reversed(batches)
            if batch.get("receipt") and batch["receipt"].status == "POSTED"
            and receiving.entry(batch, line).get("no_order_decision") in {"SAMPLE", "MISC", "GIFT"}), None)
        if classified:
            item["business_kind"] = {"SAMPLE": "SAMPLE", "MISC": "MISC", "GIFT": "UNKNOWN"}[classified["no_order_decision"]]
            if internal:
                item["receipt_classification"] = {key: classified.get(key, "") for key in
                    ("no_order_decision", "customer_code", "requested_by", "sample_purpose", "workshop_id")}
        result["lines"].append(item)
    accepted = json.loads(row.acceptance_json or "{}")
    for item in result["lines"]:
        item.update({key: str(value) for key, value in progress[item["id"]].items()
            if key != "reserved_quantity" or internal})
    result["partially_received"] = row.status == "SENT" and any(item["received_quantity"] > 0 for item in progress.values())
    result["requires_receipt_link"] = receipt_link.link_only(row)
    result["linked_existing_receipt"] = bool(accepted.get("linked_existing_receipt"))
    result["acceptance_date"] = accepted.get("acceptance_date")
    # Supplier sees actual quantities/discrepancies, never internal cost or warehouse IDs.
    result["acceptance_lines"] = [{key: item.get(key) for key in ("shipment_line_id", "received_quantity", "damaged_quantity", "rejected_quantity", "unusable_quantity", "difference_reason", "no_order_decision")} for item in accepted.get("lines", [])]
    if batches:
        result["acceptance_lines"] = []
        for paper in formal + unmatched:
            entries = [receiving.entry(batch, paper) for batch in batches if receiving.allocated(batch, paper) > 0
                and (not batch["receipt"] or batch["receipt"].status == "POSTED")]
            if not entries:
                continue
            result["acceptance_lines"].append({"shipment_line_id": paper.id,
                **{key: str(progress[paper.id][key]) for key in receiving.QUANTITIES},
                "difference_reason": "；".join(dict.fromkeys(item.get("difference_reason", "") for item in entries if item.get("difference_reason"))),
                "no_order_decision": next((item.get("no_order_decision") for item in reversed(entries) if item.get("no_order_decision")), "")})
    last_status_event = projection["last_status"] if projection is not None else db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == row.factory_id,
        CartonAuditEvent.entity_type == "supplier_shipment", CartonAuditEvent.entity_id == row.id,
        CartonAuditEvent.event_type.in_({"SUPPLIER_SHIPMENT_DEFERRED", "SUPPLIER_SHIPMENT_NON_ARRIVAL_REOPENED"}))
        .order_by(CartonAuditEvent.sequence.desc()).limit(1))
    pending_detail = json.loads(last_status_event.detail_json) if last_status_event else {}
    result["pending_reason"] = pending_detail.get("reason", "") if row.status == "SENT" and pending_detail.get("revision") == row.revision else ""
    result["acceptance_history"] = []
    events = projection["events"] if projection is not None else db.scalars(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == row.factory_id,
        CartonAuditEvent.entity_type == "supplier_shipment", CartonAuditEvent.entity_id == row.id,
        CartonAuditEvent.event_type.in_({"SUPPLIER_SHIPMENT_RECEIVED", "SUPPLIER_SHIPMENT_NOT_RECEIVED", receipt_link.EVENT}))
        .order_by(CartonAuditEvent.sequence)).all()
    for event in events:
        detail = json.loads(event.detail_json)
        prior = projection["receipts"].get(detail.get("receipt_id")) if projection is not None else db.get(CartonReceipt, detail["receipt_id"]) if detail.get("receipt_id") else None
        acceptance = detail.get("acceptance") or {}
        result["acceptance_history"].append({**({"receipt_id": prior.id} if internal and prior else {}), "confirmed_at": event.created_at,
            "acceptance_date": acceptance.get("acceptance_date"), "status": prior.status if prior else ("NOT_RECEIVED" if event.event_type == "SUPPLIER_SHIPMENT_NOT_RECEIVED" else "RECEIVED"),
            "lines": [{key: item.get(key) for key in ("shipment_line_id", "received_quantity", "damaged_quantity", "rejected_quantity", "unusable_quantity", "difference_reason", "no_order_decision")}
                for item in acceptance.get("lines", [])]})
    if correction and not any(batch["receipt"] and batch["receipt"].status == "POSTED" for batch in batches):
        result["acceptance_date"] = None
        result["acceptance_lines"] = []  # Old acceptance is history, not current received quantity.
    if internal:
        result["legacy_correction_lines"] = [item for item in (correction_batch["acceptance"].get("lines", []) if correction_batch else [])
            if item.get("no_order_decision") in {"SAMPLE", "MISC", "GIFT", "UNORDERED"} and Decimal(str(item.get("received_quantity") or 0)) > 0]
        result["receipt_id"] = receipt.id if receipt else row.receipt_id
        result["receipt_status"] = receipt.status if receipt else None
        receipt_lines = projection["samples"] if projection is not None else db.scalars(select(CartonReceiptLine).where(
            CartonReceiptLine.receipt_id.in_([batch["receipt_id"] for batch in batches if batch["receipt"] and batch["receipt"].status == "POSTED"]),
            CartonReceiptLine.source_type == "AD_HOC").order_by(CartonReceiptLine.line_no)).all()
        result["sample_receipts"] = []
        for receipt_line in receipt_lines:
            link = projection["sample_links"].get(_sample_link_id(receipt_line.id)) if projection is not None else db.scalar(select(CartonAuditEvent).where(
                CartonAuditEvent.id == _sample_link_id(receipt_line.id),
                CartonAuditEvent.factory_id == row.factory_id))
            result["sample_receipts"].append({
                "receipt_line_id": receipt_line.id, "customer_code": receipt_line.customer_code,
                "customer_name": receipt_line.customer_name, "contract_no": receipt_line.contract_no,
                "item_no": receipt_line.item_no, "packaging_type": receipt_line.packaging_type,
                "paper_quality": receipt_line.paper_quality, "specification": receipt_line.specification,
                "unit": receipt_line.unit, "quantity": str(receipt_line.effective_quantity),
                "linked_order_line_id": link.entity_id if link else "",
            })
    return result
