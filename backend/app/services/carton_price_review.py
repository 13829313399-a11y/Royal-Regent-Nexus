"""Per-acceptance payable agreement without rewriting vendor or stock evidence."""
import json
from decimal import Decimal, DecimalException
from uuid import uuid4
from fastapi import HTTPException
from sqlalchemy import select
from app.models.carton_price_review import CartonPriceReview
from app.models.carton_procurement import CartonAuditEvent, CartonReceipt, CartonReceiptLine, CartonInventoryMovement
from app.services import carton_procurement as core

PRICE_REVIEW_SUPPLIER_MISMATCH = "收料与核价记录的供应商归属不一致，须核实来源"


def original_price(source, source_kind):
    snapshot = json.loads(source.snapshot_json)
    if snapshot.get("source_origin") == "WAREHOUSE_MANUAL":
        return None, False
    raw = snapshot.get("delivery_unit_price") if source_kind == "REGULAR" and hasattr(source, "order_line_id") else snapshot.get("unit_price")
    try:
        value = Decimal(str(raw)) if raw not in (None, "") else None
        if value is not None and (not value.is_finite() or value < 0 or value >= Decimal("1000000000000") or value.normalize().as_tuple().exponent < -6):
            value = None
    except (DecimalException, ValueError, TypeError):
        value = None
    free = snapshot.get("free_confirmed") is True or snapshot.get("pricing_kind") == "FREE"
    return value, free


def record_line(db, user, receipt_line, source, shipment, acceptance, *, source_kind):
    """Called inside the existing receipt transaction after physical posting.

    Matching explicit vendor prices are immediately agreed. Every new receipt
    retains one agreement for its exact physical batch, including free lines.
    """
    original, free = original_price(source, source_kind)
    frozen = json.loads(source.snapshot_json)
    replacement_free = bool(frozen.get("replenishment_issue_id") and frozen.get("responsibility") == "SUPPLIER")
    supplied_value = getattr(acceptance, "unit_price", None)
    value = Decimal(supplied_value) if supplied_value is not None else Decimal(receipt_line.unit_price)
    action = getattr(acceptance, "price_action", "MATCH")
    kind = getattr(acceptance, "zero_price_kind", None)
    # Legacy gift corrections already carry an explicit free classification.
    # It permits recording zero; supplier agreement still follows matched below.
    if kind is None and getattr(acceptance, "no_order_decision", None) == "GIFT":
        kind = "FREE"
    reason = getattr(acceptance, "price_reason", "") or getattr(acceptance, "difference_reason", "")
    if replacement_free:
        value = Decimal(0)
        reason = "供应商责任补单按已确认责任免费换补；库存恢复原出库成本，不计应付"
    if action == "FREE" and value != 0:
        raise HTTPException(422, "确认免费必须明确填写零单价")
    if action == "PROPOSE" and supplied_value is None:
        raise HTTPException(422, "提出价格更正须填写明确单价")
    if receipt_line.effective_quantity <= 0:
        return
    matched = replacement_free or (action in {"MATCH", "FREE"} and original is not None and value == original and (original > 0 or free) and kind != "PENDING")
    if not matched and value == 0 and kind not in {"FREE", "PENDING"} and action not in {"FREE", "PENDING"}:
        raise HTTPException(422, "零单价须明确选择免费或待核价")
    pending = not replacement_free and (action == "PENDING" or kind == "PENDING")
    review = CartonPriceReview(id="CPR-" + uuid4().hex, factory_id=receipt_line.factory_id,
        supplier_id=shipment.supplier_id, receipt_line_id=receipt_line.id, source_kind=source_kind,
        shipment_id=shipment.id, shipment_line_id=source.id, original_unit_price=original,
        proposed_unit_price=None if pending else value, status="CONFIRMED" if matched else "PENDING" if pending else "PROPOSED",
        revision=1, reason=reason or ("按供应商原价核实收货" if matched else "仓库验收价格与供应商凭证不一致，待主管核定"),
        created_by=user.id, updated_by=user.id, updated_at=core.now_text())
    db.add(review)
    core._audit(db, user, review.factory_id, "PRICE_REVIEW_CREATED", "carton_price_review", review.id,
        {"revision": 1, "status": review.status, "original_unit_price": original, "original_free_confirmed": free,
         "proposed_unit_price": review.proposed_unit_price, "reason": review.reason})


def reviews_by_line(db, factory):
    return {row.receipt_line_id: row for row in db.scalars(select(CartonPriceReview).where(CartonPriceReview.factory_id == factory))}


def review_out(db, row, *, external=False):
    paper = db.get(CartonReceiptLine, row.receipt_line_id)
    receipt = db.get(CartonReceipt, paper.receipt_id)
    history = [dict(json.loads(event.detail_json), actor_user_id=event.actor_user_id,
                    occurred_at=event.created_at, action=event.event_type)
        for event in db.scalars(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == row.factory_id,
            CartonAuditEvent.entity_type == "carton_price_review", CartonAuditEvent.entity_id == row.id)
            .order_by(CartonAuditEvent.sequence))]
    for event in history:
        event.pop("response", None)
    if external:
        history = [{key: value for key, value in event.items() if key not in {"manual_unit_price", "amount_difference"}}
            for event in history if event["action"] != "PRICE_REVIEW_CORRECTION_APPLIED"]
    from app.services.carton_supplier_settlement import period_evidence
    period = (receipt.acceptance_date or "")[:7]
    bills, allocations = period_evidence(db, row.factory_id, row.supplier_id, {period}, paper.currency) if period else ([], [])
    locked = not period or bool(allocations) or any(bill.status == "CONFIRMED" for bill in bills)
    full_correction = correction_needed(db, row)
    result = {key: getattr(row, key) for key in ("id", "factory_id", "supplier_id", "receipt_line_id", "source_kind",
        "shipment_id", "shipment_line_id", "status", "revision", "reason", "updated_at")} | {
        "original_unit_price": str(row.original_unit_price) if row.original_unit_price is not None else None,
        "proposed_unit_price": str(row.proposed_unit_price) if row.proposed_unit_price is not None else None,
        "effective_unit_price": str(row.proposed_unit_price) if row.status == "CONFIRMED" else None,
        "currency": paper.currency, "document_no": receipt.delivery_note_no, "item_no": paper.item_no,
        "packaging_type": paper.packaging_type, "specification": paper.specification, "unit": paper.unit,
        "quantity": str(paper.effective_quantity), "receipt_status": receipt.status,
        "original_free_confirmed": bool(history and history[0].get("original_free_confirmed")),
        "history": history, "locked": locked, "need_full_correction": full_correction,
        "can_propose": receipt.status == "POSTED" and not locked and not full_correction,
        "actionable": receipt.status == "POSTED" and not locked and not full_correction}

    from app.services import carton_price_correction as correction
    flow = correction.state(correction.events(db,row.factory_id),row.receipt_line_id)
    result["revision"] += flow["revision"]
    applied = applied_corrections(db,row.factory_id).get(row.receipt_line_id)
    if applied and row.status == "CONFIRMED":
        result["effective_unit_price"] = result["proposed_unit_price"] = applied["unit_price"]
    proposal = flow["proposal"]
    if proposal and proposal["status"] != "APPLIED":
        if row.status != "CONFIRMED":
            result["status"] = "PROPOSED" if proposal["status"] == "PENDING_SUPPLIER" else "PENDING"
            result["proposed_unit_price"] = proposal["proposed_unit_price"]
    if external:
        result["history"] = [{k:v for k,v in event.items() if k in
            {"action","occurred_at","decision","revision","original_unit_price","proposed_unit_price","status"}} for event in result["history"]]
    return result


def correction_needed(db, row, target=None, *, checking_target=False):
    """Known cost changes use the supervisor-controlled receipt correction workflow."""
    from app.services.carton_price_correction import effective_price, events, COST_EVENT
    from app.services.carton_replenishment_receipts import receipt_links
    if receipt_links(db,row.factory_id).get(row.receipt_line_id,{}).get("responsibility") == "SUPPLIER": return False
    movement = db.scalar(select(CartonInventoryMovement).where(CartonInventoryMovement.factory_id == row.factory_id,
        CartonInventoryMovement.source_type == "RECEIPT", CartonInventoryMovement.source_line_id == row.receipt_line_id))
    if not movement: return False
    records=events(db,row.factory_id); price,_,known=effective_price(movement,records)
    applied=any(event.event_type==COST_EVENT and event.entity_id==movement.id for event in records)
    if applied: return True
    if not known: return False
    if checking_target: return target != price if target is not None else row.status == "CONFIRMED"
    return bool(applied or row.status == "CONFIRMED" or row.proposed_unit_price is not None and row.proposed_unit_price != price)


def free_contract(db,row):
    from app.services.carton_replenishment_receipts import receipt_links
    if receipt_links(db,row.factory_id).get(row.receipt_line_id,{}).get("responsibility")=="SUPPLIER": return True
    if row.source_kind=="SPECIAL":
        from app.models.carton_special_requests import SpecialShipment,SpecialRequest
        shipment=db.get(SpecialShipment,row.shipment_id)
        request=db.get(SpecialRequest,shipment.request_id) if shipment else None
        return bool(request and request.kind=="SUPPLIER_GIFT")
    from app.services.carton_source_links import classified_gift
    return classified_gift(db, db.get(CartonReceiptLine, row.receipt_line_id), row.shipment_id, row.shipment_line_id)


def authorize(db, user, factory, *, external=False, write=False):
    from app.services import carton_supplier_portal as portal
    core.require_carton_factory(factory)
    if external:
        # Fixed supplier is independent of whether a formal purchase exists.
        if not portal.supplier_permission(user, "carton_supplier:read", factory) or (write and not portal.supplier_permission(user, "carton_supplier:approve", factory)):
            raise HTTPException(403, "没有本厂供应商核价权限")
        return portal.fixed_supplier(db, factory).id
    from app.services.carton_special_requests import allowed
    if not all(allowed(user, factory, permission) for permission in ("read", "receipt_write", "inventory_write")):
        raise HTTPException(403, "没有本厂收料核价权限")
    return None


def customer_access(db, user, row):
    from app.services.carton_special_requests import ensure_customer_operation
    paper = db.get(CartonReceiptLine, row.receipt_line_id)
    ensure_customer_operation(db, user, row.factory_id, paper.customer_code)


def workspace(db, user, factory, *, external=False, shipment_id=None):
    supplier = authorize(db, user, factory, external=external)
    rows = db.scalars(select(CartonPriceReview).where(CartonPriceReview.factory_id == factory)
        .order_by(CartonPriceReview.updated_at.desc(), CartonPriceReview.id)).all()
    result = []
    for row in rows:
        if (supplier and row.supplier_id != supplier) or (shipment_id and row.shipment_id != shipment_id):
            continue
        if not external:
            try:
                customer_access(db, user, row)
            except HTTPException as exc:
                if exc.status_code != 403: raise
                continue
        result.append(review_out(db, row, external=external))
    return {"items": result}


def act(db, user, identifier, payload, *, external=False):
    from app.services.carton_special_requests import locked_actor
    from app.services.carton_supplier_portal import fingerprint
    from app.services.carton_supplier_settlement import ensure_open
    user = locked_actor(db, user, payload.factory_id)
    supplier = authorize(db, user, payload.factory_id, external=external, write=True)
    row = db.scalar(select(CartonPriceReview).where(CartonPriceReview.id == identifier,
        CartonPriceReview.factory_id == payload.factory_id))
    if row is None or (supplier and row.supplier_id != supplier):
        raise HTTPException(404, "未找到此厂区的核价记录")
    if not external: customer_access(db, user, row)
    digest = fingerprint(payload)
    action = "PRICE_REVIEW_DECIDED" if external else "PRICE_REVIEW_PROPOSED"
    for event in db.scalars(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == row.factory_id,
        CartonAuditEvent.entity_type == "carton_price_review", CartonAuditEvent.entity_id == row.id,
        CartonAuditEvent.actor_user_id == user.id, CartonAuditEvent.event_type == action)):
        detail = json.loads(event.detail_json)
        if detail.get("request_id") == payload.request_id:
            if detail.get("fingerprint") != digest: raise HTTPException(409, "提交标识已用于其他核价内容")
            return detail.get("response") or review_out(db, row, external=external)
    from app.services import carton_price_correction as correction
    from app.schemas.carton_price_correction import Action
    before = review_out(db, row, external=external)
    if row.status == "CONFIRMED" and not external:
        raise HTTPException(409, f"已确认价格请在核价 / 改价核实原收料行 {row.receipt_line_id}")
    if before["revision"] != payload.expected_revision:
        raise HTTPException(409, "价格版本已更新，请刷新后核对")
    current = correction.source(db, row.factory_id, row.receipt_line_id)
    if current["receipt"].acceptance_date:
        ensure_open(db, row.factory_id, row.supplier_id, current["receipt"].acceptance_date[:7], current["line"].currency)
    price = before["proposed_unit_price"] if external else payload.proposed_unit_price
    if not external and price is None:
        raise HTTPException(409, "请在核价 / 改价撤回，或填写新单价和修改原因")
    if not external and any(v is not None and v != price for v in (current["cost"], current["payable"])):
        raise HTTPException(409, "修改已知价格请在核价 / 改价填写新单价和修改原因")
    if external and payload.decision == "REJECT" and len(payload.reason.strip()) < 4:
        raise HTTPException(422, "退回须填写至少四字原因")
    request = Action(factory_id=row.factory_id, request_id="legacy-"+correction.digest([row.factory_id, user.id, payload.request_id])[:48], expected_revision=current["state"]["revision"],
        source_fingerprint=current["source_fingerprint"], reason=payload.reason or "东康确认本批价格",
        action=("SUPPLIER_CONFIRM" if payload.decision == "CONFIRM" else "SUPPLIER_DISPUTE") if external else "PROPOSE",
        proposed_unit_price=None if external else price, free_confirmed=getattr(payload,"free_confirmed",False),
        document_no=current["receipt"].delivery_note_no, document_date=current["receipt"].acceptance_date or None)
    correction.act(db, user, row.receipt_line_id, request, external=external, commit=False)
    result = review_out(db, row, external=external)
    core._audit(db,user,row.factory_id,action,"carton_price_review",row.id,
        dict(request_id=payload.request_id, fingerprint=digest, revision=result["revision"], status=result["status"],
             response=result, reason=payload.reason or ("供应商回复本批价格" if external else "仓库核价")))
    db.commit()
    return result


def apply_sources(db, factory, supplier_id, rows):
    """Project the last effective agreement without changing any source or inventory evidence."""
    from app.services.carton_supplier_manual_evidence import updates
    from app.services.carton_supplier_settlement import money

    reviews = reviews_by_line(db, factory)
    adopted = updates(db, factory)
    corrections = applied_corrections(db, factory)
    for row in rows:
        if row["kind"] != "RECEIPT":
            continue
        line_id = row["source_key"].removeprefix("RECEIPT:")
        review = reviews.get(line_id)
        if review and review.supplier_id != supplier_id:
            row.update(unit_price=None, amount=None)
            row["issues"].append(PRICE_REVIEW_SUPPLIER_MISMATCH)
            continue
        if review:
            row["price_review"] = {"id": review.id, "status": review.status, "revision": review.revision}
            row["issues"] = [issue for issue in row["issues"] if issue != "入库单价待核实"]
            price = review.proposed_unit_price if review.status == "CONFIRMED" else None
            row["unit_price"] = str(price) if price is not None else None
            row["amount"] = str(money(Decimal(row["quantity"]) * price)) if price is not None else None
            if price is None:
                row["issues"].append("送货价格待仓库核定，不能完成月结确认")
        if line_id in adopted:
            row["supplier_price_update"] = adopted[line_id]
        correction = corrections.get(line_id)
        if correction:
            row.update(unit_price=correction["unit_price"],
                       amount=str(money(Decimal(row["quantity"]) * Decimal(correction["unit_price"]))),
                       price_correction=correction)
            row["issues"] = [issue for issue in row["issues"]
                             if issue not in {"入库单价待核实", "送货价格待双方核实，不能完成月结确认", "送货价格待仓库核定，不能完成月结确认"}]


def applied_corrections(db, factory):
    result = {}
    events = db.scalars(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == factory,
        CartonAuditEvent.event_type.in_(["INVENTORY_PRICE_CORRECTED", "PRICE_REVIEW_CORRECTION_APPLIED"]))
        .order_by(CartonAuditEvent.sequence))
    for event in events:
        data = json.loads(event.detail_json)
        line = data.get("receipt_line_id")
        if line and data.get("correction_id"):
            price = data["unit_price"] if event.event_type == "INVENTORY_PRICE_CORRECTED" else data["proposed_unit_price"]
            result[line] = dict(id=data["correction_id"], event_id=event.id, unit_price=str(price))
    return result


def vendor_price_inputs(db, factory):
    from app.services.carton_supplier_manual_evidence import updates

    reviews = {row.receipt_line_id: row for row in db.scalars(select(CartonPriceReview).where(
        CartonPriceReview.factory_id == factory))}
    return reviews, applied_corrections(db, factory), updates(db, factory)


def apply_vendor(db, factory, supplier_id, receipt_line_id, vendor, effective_quantity, *, inputs=None):
    reviews, corrections, adopted_prices = vendor_price_inputs(db, factory) if inputs is None else inputs
    review = reviews.get(receipt_line_id)
    if review and review.supplier_id != supplier_id:
        if vendor is None:
            return None
        return dict(vendor, unit_price=None, amount=None, price_difference=None,
                    price_warning=PRICE_REVIEW_SUPPLIER_MISMATCH)
    correction=corrections.get(receipt_line_id)
    if not review and not correction: return vendor
    from app.services.carton_supplier_settlement import money
    value = dict(vendor or {})
    if correction and "original_unit_price" not in value: value["original_unit_price"] = vendor.get("unit_price") if vendor else None
    price = Decimal(correction["unit_price"]) if correction else review.proposed_unit_price if review.status == "CONFIRMED" else None
    value.update(unit_price=str(price) if price is not None else None,
        amount=str(money(Decimal(effective_quantity) * price)) if price is not None else None,
        quantity=str(effective_quantity), price_difference="0" if price is not None else None,
        price_warning="" if price is not None else (value.get("price_warning") or "送货价格待仓库核定"))
    if review: value.update(price_review_id=review.id,price_review_status=review.status,price_review_revision=review.revision)
    adopted = adopted_prices.get(receipt_line_id)
    if adopted:
        value.update(original_unit_price=adopted["supplier_unit_price"])
    if correction: value["price_correction"]=correction
    return value
