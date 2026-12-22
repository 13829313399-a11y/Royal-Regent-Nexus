"""Replacement procurement: immutable demand, immediate warehouse issue, later receipt."""
import hashlib
import json
from collections import defaultdict
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import func, select

from app.models.carton_procurement import CartonAuditEvent, CartonInventoryMovement, CartonPurchaseOrderIssue, CartonReceipt, CartonReceiptLine
from app.schemas.carton_procurement import CartonInventoryMovementCreate, CartonReplenishmentOut


CANCELLED_EVENT = "ORDER_REPLENISHMENT_CANCELLED"


def cancelled_issue_ids(factory=None):
    query = select(CartonAuditEvent.entity_id).where(CartonAuditEvent.event_type == CANCELLED_EVENT)
    return query.where(CartonAuditEvent.factory_id == factory) if factory else query


def replenished_by_line(db, line_ids):
    if not line_ids:
        return {}
    return {line_id: -total for line_id, total in db.execute(select(
        CartonInventoryMovement.order_line_id, func.sum(CartonInventoryMovement.quantity),
    ).where(CartonInventoryMovement.order_line_id.in_(line_ids),
            CartonInventoryMovement.source_type == "ORDER_REPLENISHMENT",
            CartonInventoryMovement.source_id.not_in(cancelled_issue_ids()))
        .group_by(CartonInventoryMovement.order_line_id))}


def _line_events(db, line_ids, kinds):
    if not line_ids:
        return []
    return list(db.scalars(select(CartonAuditEvent).where(
        CartonAuditEvent.event_type.in_(kinds),
        CartonAuditEvent.entity_type == "carton_order_line",
        CartonAuditEvent.entity_id.in_(line_ids))))


def _posted_linked_samples(db, line_ids, *, events=None):
    if events is None:
        events = _line_events(db, line_ids, ["SUPPLIER_SAMPLE_LINKED"])
    links = [(event, json.loads(event.detail_json).get("sample_receipt_line_id")) for event in events]
    samples = {sample.id: (sample, receipt) for sample, receipt in db.execute(select(CartonReceiptLine, CartonReceipt)
        .join(CartonReceipt, CartonReceipt.id == CartonReceiptLine.receipt_id)
        .where(CartonReceiptLine.id.in_({sample_id for _, sample_id in links if sample_id})))} if links else {}
    for event, sample_id in links:
        sample, receipt = samples.get(sample_id, (None, None))
        if sample and receipt and sample.factory_id == event.factory_id == receipt.factory_id \
                and sample.source_type == "AD_HOC" and receipt.status == "POSTED":
            yield event.entity_id, sample


def fulfilled_by_line(db, line_ids):
    from app.services.carton_procurement import _posted_received_by_line, quantity
    from app.services.carton_opening_purchases import LINE_EVENT
    received = _posted_received_by_line(db, line_ids)
    events = _line_events(db, line_ids, [LINE_EVENT, "SUPPLIER_SAMPLE_LINKED"])
    for event in events:
        if event.event_type == LINE_EVENT:
            opening = Decimal(json.loads(event.detail_json)["received"])
            received[event.entity_id] = received.get(event.entity_id, Decimal(0)) + opening
    # A later formal order may reconcile an already-posted sample receipt. The
    # original AD_HOC receipt and inbound remain immutable and are counted once.
    for line_id, sample in _posted_linked_samples(db, line_ids, events=[e for e in events if e.event_type == "SUPPLIER_SAMPLE_LINKED"]):
        received[line_id] = received.get(line_id, Decimal(0)) + sample.effective_quantity
    replaced = replenished_by_line(db, line_ids)
    result = {line_id: quantity(received.get(line_id, Decimal(0)) - replaced.get(line_id, Decimal(0))) for line_id in line_ids}
    if any(value < 0 for value in result.values()):
        raise HTTPException(409, "有效收料不能少于已提交补单的出库数量，请先核对补单和收料记录")
    return result


def posted_receipt_sources(db, line_ids):
    result = defaultdict(dict)
    for line_id, receipt_line_id, qty in db.execute(select(
        CartonReceiptLine.order_line_id, CartonReceiptLine.id, CartonReceiptLine.effective_quantity,
    ).join(CartonReceipt, CartonReceipt.id == CartonReceiptLine.receipt_id).where(
        CartonReceipt.status == "POSTED", CartonReceiptLine.order_line_id.in_(line_ids),
    )):
        result[line_id][receipt_line_id] = str(qty)
    for line_id, sample in _posted_linked_samples(db, line_ids):
        result[line_id][sample.id] = str(sample.effective_quantity)
    return dict(result)


def protected_by_line(db, line_ids):
    """Keep pre-replacement fulfillment protected without counting replacements twice."""
    result = fulfilled_by_line(db, line_ids)
    active_sources = posted_receipt_sources(db, line_ids)
    issue_ids = select(CartonInventoryMovement.source_id).where(
        CartonInventoryMovement.order_line_id.in_(line_ids),
        CartonInventoryMovement.source_type == "ORDER_REPLENISHMENT",
    )
    for raw in db.scalars(select(CartonPurchaseOrderIssue.snapshot_json).where(CartonPurchaseOrderIssue.id.in_(issue_ids))):
        evidence = json.loads(raw).get("replenishment", {})
        for line_id, value in evidence.get("protected_quantities", {}).items():
            if line_id in result:
                reversed_quantity = sum((Decimal(qty) for source_id, qty in evidence.get("receipt_sources", {}).get(line_id, {}).items()
                                         if source_id not in active_sources.get(line_id, {})), Decimal(0))
                result[line_id] = max(result[line_id], Decimal(value) - reversed_quantity)
    return result


def replenish_order(db, order_no, payload, user):
    from app.services import carton_procurement as core
    factory = core.require_carton_factory(payload.factory_id)
    core._lock_receipt_factory(db, factory)
    scope = json.dumps([factory, user.id, payload.request_id], separators=(",", ":"))
    event_id = "CAE-REPL-" + hashlib.sha256(scope.encode()).hexdigest()
    body = payload.model_dump(mode="json", exclude={"request_id"})
    for line in body["lines"]:
        line["quantity"] = format(core.quantity(Decimal(line["quantity"])), "f")
    fingerprint = hashlib.sha256(json.dumps([order_no, body], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    previous = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.id == event_id))
    if previous:
        evidence = json.loads(previous.detail_json)["request"]
        if evidence["fingerprint"] != fingerprint:
            raise HTTPException(409, "本次提交标识已用于不同的补单内容，请核对原补单")
        return CartonReplenishmentOut.model_validate(evidence["result"])

    order = core.get_order_by_no(db, factory, order_no)
    from app.services.carton_print_split import guard
    guard(db, order)
    from app.services.carton_customer_assignment import ensure_customer_operation
    ensure_customer_operation(db, user, factory, order.customer_code)
    if order.revision != payload.expected_revision:
        raise HTTPException(409, "订单已更新，请刷新后重新核对补单")
    if order.status not in {"PARTIALLY_RECEIVED", "COMPLETED"}:
        raise HTTPException(409, "补单仅适用于已经入库的有效订单")
    core._require_order_complete(db, order)
    lines = core._order_lines(db, order.id)
    line_ids = {line.id for line in lines}
    from app.services.carton_replenishment_receipts import legacy_review_lines
    if legacy_review_lines(db, factory, list(line_ids)):
        raise HTTPException(409, "该订单有未关联补单的历史收料，请先核对并更正关联后再补单")
    totals = defaultdict(Decimal)
    seen = set()
    for item in payload.lines:
        if item.order_line_id not in line_ids:
            raise HTTPException(422, "补单纸品不属于当前订单")
        key = (item.order_line_id, item.location_id)
        if key in seen:
            raise HTTPException(422, "同一纸品仓位不能重复填写")
        seen.add(key)
        totals[item.order_line_id] += item.quantity
    fulfilled = fulfilled_by_line(db, list(line_ids))
    protected = protected_by_line(db, list(line_ids))
    if any(qty > fulfilled[line_id] for line_id, qty in totals.items()):
        raise HTTPException(409, "补单数量不能超过该纸品当前有效收料数量")

    issues = core._purchase_order_issues(db, order.id)
    latest = issues[0] if issues else None
    pending_type, _, _, snapshot = core._purchase_order_pending_change(order, lines, latest)
    if pending_type != "NONE":
        raise HTTPException(409, "原订单有尚未生成的数量或交期变更，请先生成后再补单")
    sequence = (latest.issue_sequence if latest else 0) + 1
    number = 1 + sum(bool(core._purchase_order_snapshot(issue).get("replenishment")) for issue in issues)
    document_no = f"{order.order_no}-B{number:02d}"
    issue_id = "CPOI-" + uuid4().hex
    responsibility_label = "我方问题" if payload.responsibility == "OWN" else "供应商问题"
    reason = f"补单换补；责任：{responsibility_label}" + (f"；{payload.reason}" if payload.reason else "")
    movement_ids = []
    for item in payload.lines:
        movement, _, _ = core._prepare_inventory_movement(db, CartonInventoryMovementCreate(
            factory_id=factory, request_id=payload.request_id, order_line_id=item.order_line_id,
            movement_type="OUTBOUND", quantity=item.quantity, location_id=item.location_id,
            document_no=document_no, issue_kind="OTHER", reason=reason,
        ), user)
        movement.source_type = "ORDER_REPLENISHMENT"
        movement.source_id = issue_id
        movement.source_line_id = movement.id
        movement_ids.append(movement.id)
        db.flush()

    # Keep the ordinary order baseline unchanged. B documents execute replacement
    # quantities only; subsequent A/R/C issues still compare ordinary demand.
    snapshot["before_product_quantity"] = snapshot["after_product_quantity"]
    snapshot["product_quantity_delta"] = "0" if order.product_order_quantity is not None else None
    snapshot["before_due_date"] = snapshot["after_due_date"]
    snapshot["replenishment"] = {"responsibility": payload.responsibility, "responsibility_label": responsibility_label,
                                  "settlement_policy": "SUPPLIER_FREE" if payload.responsibility == "SUPPLIER" else "OWN_PAY_ON_RECEIPT",
                                  "reason": payload.reason, "movement_ids": movement_ids,
                                  "protected_quantities": {key: str(value) for key, value in protected.items() if key in totals},
                                  "receipt_sources": posted_receipt_sources(db, list(totals))}
    for line in snapshot["lines"]:
        line["before_required_quantity"] = line["after_required_quantity"]
        line["required_quantity_delta"] = str(totals.get(line["id"], Decimal(0)))
    order.status = "PARTIALLY_RECEIVED"
    order.revision += 1
    timestamp = core.now_text()
    order.updated_at, order.updated_by, order.updated_by_name = timestamp, user.id, user.display_name
    snapshot["order"]["revision"] = order.revision
    snapshot["order"]["status"] = order.status
    issue = CartonPurchaseOrderIssue(
        id=issue_id, factory_id=factory, order_id=order.id, order_no=order.order_no,
        document_no=document_no, document_type="ADJUSTMENT", issue_sequence=sequence,
        source_order_revision=order.revision, before_product_quantity=order.product_order_quantity,
        after_product_quantity=order.product_order_quantity,
        product_quantity_delta=Decimal(0) if order.product_order_quantity is not None else None,
        snapshot_json=json.dumps(snapshot, ensure_ascii=False, sort_keys=True),
        generated_by=user.id, generated_by_name=user.display_name, generated_at=timestamp,
    )
    db.add(issue)
    db.flush()
    result = CartonReplenishmentOut(order=core.order_out(db, order), issue=core._purchase_order_issue_out(issue))
    event = core._audit(db, user, factory, "ORDER_REPLENISHED", "carton_order", order.id,
        {"order_no": order_no, "document_no": document_no, "responsibility": responsibility_label,
         "reason": payload.reason, "quantities": {key: str(value) for key, value in totals.items()},
         "movement_ids": movement_ids, "issue_id": issue_id,
         "request": {"fingerprint": fingerprint, "result": result.model_dump(mode="json")}})
    event.id = event_id
    db.commit()
    return result

def undo_replenishment(db, order_no, issue_id, payload, user):
    from app.models.auth import SystemNotification
    from app.models.carton_supplier_portal import SupplierShipmentLine
    from app.services import carton_procurement as core, carton_positions as positions
    from app.services.carton_supplier_evidence_guard import ensure_evidence_open
    factory = core.require_carton_factory(payload.factory_id)
    core._lock_receipt_factory(db, factory)
    order = core.get_order_by_no(db, factory, order_no)
    core.ensure_customer_operation(db, user, factory, order.customer_code)
    issue = db.get(CartonPurchaseOrderIssue, issue_id)
    if not issue or issue.order_id != order.id or issue.factory_id != factory or not core._purchase_order_snapshot(issue).get("replenishment"):
        raise HTTPException(404, "未找到此订单的补单版本")
    key = hashlib.sha256(f"{factory}:{user.id}:{payload.request_id}".encode()).hexdigest()
    event_id = "CAE-B-UNDO-" + key
    used = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.id == event_id))
    if used and used.entity_id != issue_id:
        raise HTTPException(409, "提交标识已用于撤销另一张补单")
    prior = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == factory,
        CartonAuditEvent.entity_id == issue_id, CartonAuditEvent.event_type == CANCELLED_EVENT))
    if prior:
        evidence = json.loads(prior.detail_json)
        if evidence["request_id"] == payload.request_id and prior.actor_user_id == user.id and evidence["reason"] == payload.reason and evidence["expected_revision"] == payload.expected_revision:
            return evidence
        raise HTTPException(409, "此补单已撤销")
    if order.revision != payload.expected_revision:
        raise HTTPException(409, "订单已变化，请重新核对补单")
    if db.scalar(select(SupplierShipmentLine.id).where(SupplierShipmentLine.issue_id == issue_id).limit(1)):
        raise HTTPException(409, "已有发货记录，不能撤销补单")
    from app.services.carton_replenishment_receipts import receipt_links
    if any(link.get("replenishment_issue_id") == issue_id for link in receipt_links(db, factory).values()):
        raise HTTPException(409, "已有补单收料记录，不能撤销")
    stock = list(db.scalars(select(CartonInventoryMovement).where(CartonInventoryMovement.factory_id == factory,
        CartonInventoryMovement.source_type == "ORDER_REPLENISHMENT", CartonInventoryMovement.source_id == issue_id)))
    if not stock:
        raise HTTPException(409, "缺少原补单扣库记录")
    now = core.now_text()
    ensure_evidence_open(db, factory, order.supplier_id, issue.generated_at[:10], now[:10])
    reversals = []
    for debit in stock:
        for timestamp in (debit.occurred_at, now):
            core._ensure_period_open(db, factory, debit.customer_code, timestamp)
        if db.scalar(select(CartonInventoryMovement.id).where(CartonInventoryMovement.reversal_of_movement_id == debit.id)):
            raise HTTPException(409, "原坏损扣库已冲回，请核对库存流水")
        reversal = CartonInventoryMovement(**{key: getattr(debit, key) for key in (
            "factory_id", "order_line_id", "customer_code", "customer_name", "contract_no", "item_no", "packaging_type",
            "paper_quality", "specification", "unit", "currency", "unit_price", "location", "workshop_id", "workshop_name", "issue_kind")},
            id="CIM-" + uuid4().hex, movement_type="REVERSAL", quantity=-debit.quantity, document_no="REV-" + issue.document_no,
            source_type="REVERSAL", source_id=debit.id, source_line_id=debit.id, reversal_of_movement_id=debit.id,
            reason=payload.reason, actor_user_id=user.id, actor_name=user.display_name, occurred_at=now)
        positions.post(db, reversal, reverse=debit)
        core._audit(db, user, factory, "INVENTORY_MOVEMENT_REVERSED", "carton_inventory_movement", debit.id,
                    {"reversal_id": reversal.id, "reason": payload.reason})
        reversals.append(reversal.id)
    evidence = dict(request_id=payload.request_id, expected_revision=payload.expected_revision, reason=payload.reason,
                    order_no=order_no, issue_id=issue_id, document_no=issue.document_no, movement_ids=reversals)
    cancel_event = core._audit(db, user, factory, CANCELLED_EVENT, "carton_purchase_order_issue", issue_id, evidence)
    cancel_event.id = event_id
    db.add(SystemNotification(id="carton-stop-" + issue_id, target_user_id="", target_permission="carton_supplier:read",
        target_factory_id=factory, target_department="", type="carton_replenishment_cancelled", title=f"停止供应补单 {issue.document_no}",
        message=payload.reason, payload_json=json.dumps({"factory_id": factory, "order_no": order_no, "issue_id": issue_id}),
        status="unread", created_at=now, read_at="", handled_at=""))
    order.revision += 1
    order.updated_at, order.updated_by, order.updated_by_name = now, user.id, user.display_name
    db.flush()
    core._refresh_order_statuses(db, {order.id}, user)
    db.commit()
    return evidence
