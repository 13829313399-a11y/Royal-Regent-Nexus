"""First supplier original for a manually received batch; never repost inventory."""
import json
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select

from app.models.carton_price_review import CartonPriceReview
from app.models.carton_procurement import CartonAuditEvent, CartonReceipt, CartonReceiptLine
from app.models.carton_special_requests import UnifiedDelivery
from app.services import carton_procurement as core

EVENT = "SUPPLIER_ORIGINAL_PRICE_ADOPTED"
DOCUMENT_EVENT = "MANUAL_DELIVERY_ORIGINAL_ATTACHED"


def updates(db, factory):
    return {json.loads(event.detail_json)["receipt_line_id"]: dict(json.loads(event.detail_json), occurred_at=event.created_at)
        for event in db.scalars(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == factory,
            CartonAuditEvent.event_type == EVENT).order_by(CartonAuditEvent.sequence))}


PRICE_EVIDENCE = "SUPPLIER_ORIGINAL_PRICE_RECORDED"


def price_evidence(records, line_id):
    for event in reversed(records):
        if event.event_type == PRICE_EVIDENCE and event.entity_id == line_id:
            return json.loads(event.detail_json)
    return None


def adopt(db, user, receipt_line, *, supplier_id, shipment_id, shipment_line_id, source_kind, raw_price, evidence, free=False, linked_original=None):
    """Attach supplier evidence inside the enclosing upload transaction."""
    from app.services import carton_price_correction as correction
    from app.services.carton_supplier_portal import supplier_access
    if linked_original is None:
        vendor = supplier_access(db, user, receipt_line.factory_id, "carton_supplier:edit")
        if vendor.id != supplier_id:
            raise HTTPException(403, "原单供应商不在当前授权范围")
    else:
        from app.services import carton_supplier_portal as portal
        portal.internal_permission(user, receipt_line.factory_id, "carton_procurement:read", "carton_procurement:receipt_write", "carton_procurement:inventory_write")
        portal.ensure_shipment_customers(db, user, linked_original)
        if (linked_original.id != shipment_id or linked_original.supplier_id != supplier_id
                or linked_original.factory_id != receipt_line.factory_id or linked_original.receipt_id != receipt_line.receipt_id
                or not linked_original.created_by):
            raise HTTPException(409, "关联送货原件的厂区、供应商或收料依据不一致")
    receipt = db.get(CartonReceipt, receipt_line.receipt_id)
    if receipt.status != "POSTED":
        raise HTTPException(409, "原收料已冲销或未入库，请先处理原记录")
    if receipt.factory_id != receipt_line.factory_id or receipt.supplier_id != supplier_id:
        raise HTTPException(409, "供应商与原收料不一致")
    if receipt_line.effective_quantity <= 0:
        return None
    try:
        value = Decimal(str(raw_price)) if raw_price not in (None, "") else None
        if value is not None and (not value.is_finite() or value < 0 or value >= Decimal("1000000000000") or value.normalize().as_tuple().exponent < -6):
            raise ValueError()
    except (InvalidOperation, ValueError):
        raise HTTPException(422, "供应商原单价无效") from None
    if value is None or value == 0 and not free:
        return None  # A missing price or unclassified zero supplies no quotation.
    current = correction.source(db, receipt.factory_id, receipt_line.id)
    previous = current["evidence"] or updates(db, receipt.factory_id).get(receipt_line.id)
    if linked_original is not None and current["review"] is None:
        # The warehouse associates an existing supplier submission. Establish a pending
        # payable basis before projecting it, never adopt its quoted price unilaterally.
        review = CartonPriceReview(id="CPR-"+uuid4().hex, factory_id=receipt.factory_id,
            supplier_id=supplier_id, receipt_line_id=receipt_line.id, source_kind=source_kind,
            shipment_id=shipment_id, shipment_line_id=shipment_line_id, original_unit_price=value,
            status="PENDING", revision=1, created_by=user.id, updated_by=user.id, updated_at=core.now_text())
        db.add(review)
        db.flush()
        current = correction.source(db, receipt.factory_id, receipt_line.id)
    if current["binding"] != (source_kind, shipment_id, shipment_line_id):
        raise HTTPException(409, "原单与收料行的唯一送货来源不一致")
    if previous:
        if previous["evidence"] != evidence or Decimal(previous["supplier_unit_price"]) != value:
            raise HTTPException(409, "本行已有不同原单价格证据，请在核价 / 改价核实")
        return previous
    detail = dict(receipt_line_id=receipt_line.id, receipt_id=receipt.id, shipment_line_id=shipment_line_id,
                  document_no=receipt.delivery_note_no, supplier_unit_price=str(value),
                  currency=core.normalize_currency(receipt_line.currency), unit=receipt_line.unit,
                  evidence=evidence, uploaded_by=linked_original.created_by if linked_original else user.id, original_free_confirmed=free, reason="东康补传含价原单")
    core._audit(db, user, receipt.factory_id, PRICE_EVIDENCE, "carton_receipt_line", receipt_line.id, detail)
    db.flush()
    fresh = correction.source(db, receipt.factory_id, receipt_line.id)
    proposal = current["state"]["proposal"]
    review = current["review"]
    if fresh["invalid"]:
        return detail
    if proposal and proposal["status"] not in {"APPLIED","WITHDRAWN"}:
        if proposal["status"] != "PENDING_SUPPLIER" or proposal["source_fingerprint"] != current["source_fingerprint"]:
            return detail
    elif not proposal and review and review.status == "PROPOSED" and review.proposed_unit_price == value:
        proposal = correction.legacy_proposal(db, user, fresh)
    elif not proposal and current["cost"] == value and current["payable"] is None and (not review or review.status != "PROPOSED"):
        data = dict(proposal_id="CPC-"+uuid4().hex, proposed_unit_price=str(value), free_confirmed=free,
                    document_no=receipt.delivery_note_no, document_date=receipt.acceptance_date,
                    reason="仓库原收料已确认同价同单位", warehouse_actor=receipt.confirmed_by or receipt.created_by, source_fingerprint=fresh["source_fingerprint"])
        correction.append_step(db, user, fresh, "PROPOSE", data)
        proposal = dict(data, id=data["proposal_id"])
    else:
        return detail
    if Decimal(proposal["proposed_unit_price"]) == value and all(
            p is None or p == value for p in (fresh["cost"],fresh["payable"])):
        correction.append_step(db, user, fresh, "SUPPLIER_CONFIRM", dict(proposal_id=proposal["id"],
            reason="东康原单与仓库同价同单位", supplier_actor=detail["uploaded_by"], agreed_source_fingerprint=fresh["source_fingerprint"], evidence=evidence))
    return detail


def manual_group(db, factory, supplier, note):
    groups = list(db.scalars(select(UnifiedDelivery).where(UnifiedDelivery.factory_id == factory,
        UnifiedDelivery.supplier_id == supplier, UnifiedDelivery.delivery_note_no == note)))
    historical = next((group for group in groups if json.loads(group.children_json).get("source_origin") == "WAREHOUSE_MANUAL"), None)
    if historical:
        return historical
    from app.models.carton_supplier_portal import SupplierShipment, SupplierShipmentLine
    from types import SimpleNamespace
    note_row = db.scalar(select(SupplierShipment).where(SupplierShipment.factory_id == factory,
        SupplierShipment.supplier_id == supplier, SupplierShipment.delivery_note_no == note))
    if note_row:
        snapshots = list(db.scalars(select(SupplierShipmentLine.snapshot_json).where(SupplierShipmentLine.shipment_id == note_row.id)))
        if snapshots and all(json.loads(data).get("source_origin") == "WAREHOUSE_MANUAL" for data in snapshots):
            return SimpleNamespace(id="FORMAL:" + note_row.id, factory_id=factory, supplier_id=supplier,
                                   delivery_note_no=note, delivery_date=note_row.delivery_date)
    return None


def match(db, user, group, rows, day):
    from app.services.carton_unified_deliveries import project
    from app.services.carton_material_identity import material_conflicts
    from app.services.carton_procurement_imports import _dongkang_identity
    from app.services.carton_supplier_settlement import receipt_guard
    if any(row.get("requires_source_correction") for row in rows):
        raise HTTPException(409, "缺少货号，请补齐原送货单货号后重新导入；已填正式合同不能直接归入无单待核")
    data = project(db, user, group.factory_id, group.id, external=True)
    if day != group.delivery_date or len(rows) != len(data["lines"]) or not rows:
        raise HTTPException(409, "后补原单的日期、纸品行数与原手工收料不一致，请核对原单")
    if data["status"] != "RECEIVED" or data["requires_correction"]:
        raise HTTPException(409, "原手工收料尚未完成或已冲销，请先处理原记录")
    from app.services.carton_shipment_receiving import batches
    from app.services.carton_unified_deliveries import descriptors
    formal, _, _, _, _ = descriptors(db, user, group.factory_id, group.id, external=True)
    formal_batches = batches(db, formal) if formal else []
    # Supplier-facing projections omit internal receipt IDs. Check the original
    # posted batches even when every unit was rejected and no price review exists.
    receipt_ids = {batch["receipt_id"] for batch in formal_batches if batch.get("receipt_id")}
    receipt_ids.update(batch.get("receipt_id") or batch.get("id") for batch in data["receipts"])
    for identifier in receipt_ids:
        receipt = db.get(CartonReceipt, identifier) if identifier else None
        if not receipt or receipt.status != "POSTED" or receipt.factory_id != group.factory_id or receipt.supplier_id != group.supplier_id:
            raise HTTPException(409, "原手工收料状态或来源异常，请先核实")
        receipt_guard(db, receipt)
    legacy_papers = {source_id: receipt_line_id for batch in formal_batches
        for source_id, receipt_line_id in batch.get('warehouse_legacy_lines', {}).items()}

    def same_identity(row, paper):
        contract, item = (_dongkang_identity(row.get(key)) for key in ("contract_no", "item_no"))
        old_contract, old_item = (_dongkang_identity(paper.get(key)) for key in ("contract_no", "item_no"))
        if paper.get("business_kind") in {"SAMPLE", "MISC"} and paper.get("order_line_id"):
            number = _dongkang_identity(paper.get("order_no"))
            if row.get("order_line_id") and row["order_line_id"] != paper["order_line_id"]:
                return False
            if number and contract == number:
                return not item or item == old_item
            if number and item == number:
                return not contract or contract == old_contract
            if not contract or not item:
                return False
        return (contract, item) == (old_contract, old_item)

    used, result = set(), []
    for row in rows:
        if any(not row.get(key) or row[key] == "待复核" for key in ("paper_quality", "specification")):
            raise HTTPException(409, "后补原单缺少纸质或规格，不能自动匹配")
        matches = [paper for paper in data["lines"] if paper["id"] not in used
            and not material_conflicts(row, paper, dongkang_delivery=True)
            and same_identity(row, paper)
            and row.get("unit") == paper.get("unit") and paper.get("currency", "CNY") == "CNY"
            and Decimal(str(row["delivered_quantity"])) == Decimal(str(paper["quantity"]))]
        if len(matches) != 1:
            raise HTTPException(409, "后补原单与原收料的纸品、合同、货号、数量或单位不一致，或存在重复纸品，不能自动关联")
        paper = matches[0]; used.add(paper["id"])
        reviews = list(db.scalars(select(CartonPriceReview).where(CartonPriceReview.factory_id == group.factory_id,
            CartonPriceReview.supplier_id == group.supplier_id, CartonPriceReview.shipment_line_id == paper["id"])))
        targets = [(review.receipt_line_id, review.shipment_id, review.source_kind) for review in reviews]
        if not targets and paper['id'] in legacy_papers:
            targets = [(legacy_papers[paper['id']], formal.id, 'REGULAR')]
        for receipt_line_id, _, _ in targets:
            receipt = db.get(CartonReceipt, db.get(CartonReceiptLine, receipt_line_id).receipt_id)
            if receipt.status != "POSTED":
                raise HTTPException(409, "原收料包含冲销记录，请沿原验收记录核实")
            receipt_guard(db, receipt)
        if Decimal(str(paper.get("effective_quantity", "0"))) > 0 and not targets:
            raise HTTPException(409, "原收料价格关联不完整，请核实后补证")
        result.append((paper, row, targets))
    return result


def attach(db, user, group, rows, day, evidence):
    from app.services.carton_supplier_evidence_guard import ensure_evidence_open
    old = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == group.factory_id,
        CartonAuditEvent.event_type == DOCUMENT_EVENT, CartonAuditEvent.entity_id == group.id))
    if old:
        saved = json.loads(old.detail_json)
        if saved["evidence"] != evidence:
            raise HTTPException(409, "此手工收料已补供应商原单，后续更改请沿原价格更正流程处理")
        return dict(id=group.id, delivery_note_no=group.delivery_note_no, linked_existing_receipt=True)
    ensure_evidence_open(db, group.factory_id, group.supplier_id, day)
    pairs = match(db, user, group, rows, day)
    for paper, row, targets in pairs:
        for receipt_line_id, shipment_id, source_kind in targets:
            adopt(db, user, db.get(CartonReceiptLine, receipt_line_id), supplier_id=group.supplier_id,
                shipment_id=shipment_id, shipment_line_id=paper['id'], source_kind=source_kind,
                raw_price=row.get("unit_price"), evidence=evidence, free=False)
    core._audit(db, user, group.factory_id, DOCUMENT_EVENT, "carton_unified_delivery", group.id,
        {"evidence": evidence, "rows": [{"shipment_line_id": paper["id"], **row} for paper, row, _ in pairs]})
    return dict(id=group.id, delivery_note_no=group.delivery_note_no, linked_existing_receipt=True)
