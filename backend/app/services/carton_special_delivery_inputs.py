"""Read inputs for historical requests embedded in one authorized delivery ledger."""
from collections import defaultdict
from decimal import Decimal

from sqlalchemy import func, select

from app.models.carton_customer_assignment import CartonCustomerAssignment
from app.models.carton_procurement import CartonClosing, CartonCustomer, CartonInventoryMovement, CartonReceipt, CartonReceiptLine
from app.models.carton_special_requests import (SpecialAttachment, SpecialContinuation, SpecialLine, SpecialMessage,
    SpecialReceiptLink, SpecialRequest, SpecialShipment, SpecialShipmentLine, SpecialVersion)
from app.services.carton_supplier_read_inputs import batches


def _replacement_inputs(db, factory, rows, shipments):
    from app.services import carton_special_stock as stock
    from app.services.carton_procurement import now_text
    from app.services.carton_supplier_settlement import period_evidence

    requests = {row.id: row for row in rows if row.origin == stock.ORIGIN}
    actions = {}
    if requests:
        for item in stock.actions(db, factory):
            identifier = item.get("child_request_id")
            if identifier in requests:
                actions.setdefault(identifier, item)
    movements, reversals, latest_closing, blocked_periods = {}, set(), {}, defaultdict(set)
    observed_at = now_text()
    if actions:
        debit_ids = {allocation["debit_movement_id"] for item in actions.values() for allocation in item["allocations"]}
        for part in batches(sorted(debit_ids)):
            movements.update((m.id, m) for m in db.scalars(select(CartonInventoryMovement)
                .where(CartonInventoryMovement.factory_id == factory, CartonInventoryMovement.id.in_(part))))
            reversals.update(db.scalars(select(CartonInventoryMovement.reversal_of_movement_id)
                .where(CartonInventoryMovement.factory_id == factory, CartonInventoryMovement.reversal_of_movement_id.in_(part))))
        customers = {movement.customer_code for movement in movements.values()}
        for part in batches(sorted(customers)):
            latest_closing.update(db.execute(select(CartonClosing.customer_code, func.max(CartonClosing.period)).where(
                CartonClosing.factory_id == factory, CartonClosing.customer_code.in_(part),
                CartonClosing.status == "LOCKED").group_by(CartonClosing.customer_code)).all())
        periods_by_supplier = defaultdict(set)
        for key in actions:
            periods_by_supplier[requests[key].supplier_id].add(requests[key].created_at[:7])
        for supplier, periods in periods_by_supplier.items():
            periods.add(observed_at[:7])
            for part in batches(sorted(periods)):
                bills, allocations = period_evidence(db, factory, supplier, part)
                allocated = {row[key] for row in allocations for key in ("source_id", "target_id")}
                blocked_periods[supplier].update(bill.period for bill in bills if bill.status == "CONFIRMED" or "SETTLEMENT:" + bill.id in allocated)
    return dict(actions=actions, movements=movements, reversed=reversals, latest_closing=latest_closing, observed_at=observed_at,
        blocked_periods=blocked_periods, shipped={item.request_id for item in shipments})


def _receipt_evidence(db, factory, shipments):
    from app.services.carton_special_receiving import closures

    by_shipment = {s.id: s.request_id for s in shipments}
    shipped, linked, receipt_ids = defaultdict(list), defaultdict(list), defaultdict(set)
    by_paper = {}
    for part in batches(sorted(by_shipment)):
        for paper in db.scalars(select(SpecialShipmentLine).where(
                SpecialShipmentLine.factory_id == factory, SpecialShipmentLine.shipment_id.in_(part))):
            by_paper[paper.id] = paper.shipment_id
            shipped[by_shipment[paper.shipment_id]].append(paper)
    for part in batches(sorted(by_paper)):
        for link, paper, receipt in db.execute(select(SpecialReceiptLink, CartonReceiptLine, CartonReceipt)
                .join(CartonReceiptLine, CartonReceiptLine.id == SpecialReceiptLink.receipt_line_id)
                .join(CartonReceipt, CartonReceipt.id == CartonReceiptLine.receipt_id)
                .where(SpecialReceiptLink.factory_id == factory, CartonReceipt.factory_id == factory,
                       SpecialReceiptLink.shipment_line_id.in_(part))):
            shipment = by_paper[link.shipment_line_id]
            linked[by_shipment[shipment]].append((link, paper, receipt))
            receipt_ids[shipment].add(receipt.id)
    receipt_lines = defaultdict(list)
    for part in batches(sorted({rid for ids in receipt_ids.values() for rid in ids})):
        for paper in db.scalars(select(CartonReceiptLine).where(CartonReceiptLine.factory_id == factory,
                CartonReceiptLine.receipt_id.in_(part)).order_by(CartonReceiptLine.line_no)):
            receipt_lines[paper.receipt_id].append(paper)
    history, closed = defaultdict(list), defaultdict(dict)
    for part in batches(sorted(by_shipment)):
        for event, record in closures(db, factory, part):
            history[event.entity_id].append((event, record))
            totals = closed[by_shipment[event.entity_id]]
            for key, value in record["quantities"].items():
                totals[key] = totals.get(key, Decimal(0)) + Decimal(value)
    return shipped, linked, dict(receipt_ids=receipt_ids, receipt_lines=receipt_lines, closures=history), closed


def request_inputs(db, factory, vendor, identifiers, *, external):
    from app.services.carton_replenishment_receipts import receipt_links
    from app.services.carton_source_links import delivery_ids
    from app.services.carton_special_requests import count_evidence
    from app.services.carton_supplier_changes import special_confirmations

    if not identifiers:
        return {}
    result = {key: {"row": None, "authorized_vendor": vendor} for key in identifiers}
    rows, confirmations, members = {}, {}, set()
    grouped = defaultdict(lambda: defaultdict(list))
    for part in batches(sorted(identifiers)):
        query = select(SpecialRequest).where(SpecialRequest.factory_id == factory, SpecialRequest.id.in_(part))
        if external:
            query = query.where(SpecialRequest.supplier_id == vendor)
        own = list(db.scalars(query))
        rows.update((row.id, row) for row in own)
        confirmations.update(special_confirmations(db, factory, own))
        keys = [row.id for row in own]
        if not keys:
            continue
        members.update(db.scalars(select(SpecialContinuation.request_id).where(SpecialContinuation.factory_id == factory,
            SpecialContinuation.request_id.in_(keys))))
        for key, model, order in [
            ("lines", SpecialLine, (SpecialLine.line_no,)), ("attachments", SpecialAttachment, (SpecialAttachment.version,)),
            ("versions", SpecialVersion, (SpecialVersion.revision,)), ("messages", SpecialMessage, (SpecialMessage.created_at, SpecialMessage.id)),
            ("shipments", SpecialShipment, (SpecialShipment.created_at,)),
        ]:
            for obj in db.scalars(select(model).where(model.factory_id == factory, model.request_id.in_(keys)).order_by(*order)):
                grouped[obj.request_id][key].append(obj)
    if not rows:
        return result
    shipments = [shipment for key in rows for shipment in grouped[key]["shipments"]]
    shipped, linked, receipt_info, closed = _receipt_evidence(db, factory, shipments)
    groups = delivery_ids(db, factory) if shipments and not external else {}
    price_links = receipt_links(db, factory) if external else {}
    stock = _replacement_inputs(db, factory, rows.values(), shipments)
    assignees = defaultdict(set)
    if not external:
        codes = {row.customer_code.strip().upper() for row in rows.values() if row.customer_code}
        for part in batches(sorted(codes)):
            for code, owner in db.execute(select(CartonCustomer.customer_code, CartonCustomerAssignment.user_id)
                    .join(CartonCustomerAssignment, CartonCustomerAssignment.customer_id == CartonCustomer.id)
                    .where(CartonCustomer.factory_id == factory, CartonCustomerAssignment.factory_id == factory,
                           CartonCustomer.customer_code.in_(part))):
                assignees[code].add(owner)
    for key, row in rows.items():
        own = grouped[key]
        result[key].update({field: own[field] for field in ("lines", "attachments", "messages", "versions", "shipments")})
        result[key].update(row=row, member=key in members, confirmation=confirmations[key], groups=groups,
            deleted=any(v.action == "DELETED" for v in own["versions"]), price_links=price_links,
            stock=stock, closed=closed[key], counts=count_evidence(shipped[key], linked[key], closed[key]),
            assignees=assignees[row.customer_code.strip().upper()], **receipt_info)
    return result
