"""Post supplier receipts and identify confirmed quantities and charges."""
import json
from decimal import Decimal
from fastapi import HTTPException
from sqlalchemy import select
from app.models.carton_procurement import CartonAuditEvent, CartonOrder, CartonOrderLine
from app.models.carton_supplier_portal import SupplierShipment, SupplierShipmentUnmatchedLine
from app.schemas.carton_supplier_portal import ShipmentReceive
from app.schemas.carton_procurement import (
    CartonReceiptConfirmRequest,
    CartonReceiptCreate,
    CartonReceiptLineCreate,
)
from app.services import carton_positions as positions
from app.services import carton_supplier_notifications as shipment_notifications
from app.services import carton_supplier_receipt_link as receipt_link
from app.services.carton_procurement_imports import _dongkang_identity
from app.services.carton_procurement import (
    _audit,
    _create_receipt,
    _lock_receipt_factory,
    _pending_received_by_line,
    confirm_receipt,
    fulfilled_by_line,
    now_text,
)

from app.services.carton_supplier_access import (
    OPEN_STATES,
    VISIBLE_STATES,
    fingerprint,
    internal_permission,
)
from app.services.carton_supplier_delivery_status import (
    _shipment_sources,
    ensure_shipment_customers,
    outstanding,
    shipment_out,
)
from app.services.carton_supplier_orders import latest_issue


def receive_shipment(db, user, shipment_id, payload: ShipmentReceive, *, commit=True):
    internal_permission(user, payload.factory_id, "carton_procurement:receipt_write", "carton_procurement:inventory_write")
    _lock_receipt_factory(db, payload.factory_id)
    row = db.scalar(select(SupplierShipment).where(SupplierShipment.id == shipment_id, SupplierShipment.factory_id == payload.factory_id))
    if not row:
        raise HTTPException(404, "未找到此厂区的发货单")
    ensure_shipment_customers(db, user, row)
    from app.services.carton_customer_assignment import ensure_receipt_customer
    for item in payload.lines:
        if item.customer_code:
            ensure_receipt_customer(db, user, payload.factory_id, item.customer_code)
    digest = fingerprint(payload)
    for event in db.scalars(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == payload.factory_id,
        CartonAuditEvent.entity_type == "supplier_shipment", CartonAuditEvent.entity_id == row.id,
        CartonAuditEvent.event_type.in_({"SUPPLIER_SHIPMENT_RECEIVED", "SUPPLIER_SHIPMENT_NOT_RECEIVED", "SUPPLIER_SHIPMENT_DEFERRED"}))).all():
        saved = json.loads(event.detail_json)
        if event.actor_user_id == user.id and saved.get("acceptance", {}).get("request_id") == payload.request_id:
            saved_fingerprint = saved.get("request_fingerprint") or fingerprint(ShipmentReceive.model_validate(saved["acceptance"]))
            if saved_fingerprint != digest:
                raise HTTPException(409, "此收料提交标识已用于其他内容，请核对原记录")
            return shipment_out(db, row, internal=True)
    from app.services import carton_shipment_receiving as receiving
    formal, unmatched = _shipment_sources(db, row)
    history, correction_batch, progress = receiving.progress(db, row, formal + unmatched)
    previous_receipt = correction_batch["receipt"] if correction_batch else None
    correction = previous_receipt is not None
    if receipt_link.link_only(row):
        raise HTTPException(409, "此单是后补凭证，请关联已入库记录，不能再次收料入库")
    if correction and len(payload.correction_reason.strip()) < 4:
        raise HTTPException(422, "原收料已冲销，更正验收须填写至少四字原因")
    if row.status in {"RECEIVED", "NOT_RECEIVED"} and not correction:
        if row.confirmed_by == user.id and row.confirmation_request_id == payload.request_id and row.confirmation_fingerprint == digest:
            return shipment_out(db, row, internal=True)
        raise HTTPException(409, "此发货单已确认收料，不可重复入库")
    from app.services.carton_source_links import ensure_native_shipment_writable
    ensure_native_shipment_writable(db, row)
    if row.revision != payload.expected_revision:
        raise HTTPException(409, "发货单版本已变更，请刷新")
    carried = {paper.id: receiving.closure_sources(correction_batch, paper) for paper in formal + unmatched} if correction_batch else {}
    if any(carried.values()):
        from app.services.carton_supplier_evidence_guard import ensure_evidence_open
        from app.services.carton_supplier_settlement import _posting_date
        old_day = previous_receipt.acceptance_date or (_posting_date(previous_receipt.confirmed_at) if previous_receipt.confirmed_at else "")
        ensure_evidence_open(db, payload.factory_id, row.supplier_id, row.delivery_date, old_day,
            *(entry["acceptance_date"] for entries in carried.values() for entry in entries))
    if (not correction and not history and not payload.new_delivery_confirmation and any(item.received_quantity > 0 for item in payload.lines)
        and receipt_link.matching_receipts(db, payload.factory_id, row.supplier_id,
            receipt_link.shipment_papers(db, row), note_no=row.delivery_note_no, include_linked=True)):
        raise HTTPException(409, "存在相同纸品和数量的已入库记录：后补送货单请关联原记录；确为新一批到货须明确核对后确认")
    source = formal + unmatched
    supplied = {item.shipment_line_id: item for item in payload.lines}
    if len(supplied) != len(payload.lines) or set(supplied) != {item.id for item in source}:
        raise HTTPException(422, "必须逐条核对整张发货单，不可漏行或混入其他单据")
    active_order_keys = {(_dongkang_identity(order.contract_no), _dongkang_identity(order.item_no))
        for order in db.scalars(select(CartonOrder).where(
            CartonOrder.factory_id == payload.factory_id, CartonOrder.status != "CANCELLED")).all()} if any(
                isinstance(line, SupplierShipmentUnmatchedLine) for line in source) else set()
    reject_all = all(item.received_quantity == 0 for item in payload.lines)
    if not reject_all or payload.remaining_action == "CLOSE" or any(item.close_remaining for item in payload.lines) or correction:
        from app.services.carton_supplier_settlement import date_check, ensure_open
        date_check(payload.acceptance_date.isoformat())
        ensure_open(db, payload.factory_id, row.supplier_id, payload.acceptance_date.isoformat()[:7])
    formal_ids = [line.order_line_id for line in formal]
    from app.services.carton_material_correction import guard_lines, records as material_records
    from app.services.carton_supplier_read_inputs import batches, order_inputs
    formal_models = {line.id: (line, order) for line, order in db.execute(select(CartonOrderLine, CartonOrder)
        .join(CartonOrder, CartonOrder.id == CartonOrderLine.order_id).where(
            CartonOrderLine.id.in_(formal_ids), CartonOrderLine.factory_id == payload.factory_id,
            CartonOrder.factory_id == payload.factory_id, CartonOrder.supplier_id == row.supplier_id,
            CartonOrder.deleted_at.is_(None), CartonOrder.status.in_(VISIBLE_STATES)))}
    orders = list({order.id: order for _, order in formal_models.values()}.values())
    projections = {}
    for group in batches(orders):
        projections.update(order_inputs(db, group))
    approved = {entry['order_line_id']: entry for entry in material_records(db, payload.factory_id)
                if entry['status'] == 'APPROVED' and entry['order_line_id'] in formal_models} if formal_ids else {}
    guard_lines(db, payload.factory_id, [shipped.order_line_id for shipped in formal
        if progress[shipped.id]["receivable_quantity"] > 0 and (item := supplied[shipped.id]).received_quantity
        > item.damaged_quantity + item.rejected_quantity + item.unusable_quantity])
    fulfilled = fulfilled_by_line(db, formal_ids)
    pending = _pending_received_by_line(db, formal_ids)
    reserved = outstanding(db, formal_ids)
    own_reservations = {}
    for shipped in formal:
        own_reservations[shipped.order_line_id] = progress[shipped.id]["reserved_quantity"]
    receipt_lines = []
    receipt_sources = []
    receipt_locations = positions.selected_locations(db, payload.factory_id, (
        part.location_id for paper in payload.lines for part in paper.location_allocations))
    classified_customers = {}
    original_replacements = {}
    if correction and previous_receipt:
        from app.services.carton_replenishment_receipts import receipt_links
        from app.services.carton_procurement import _receipt_lines
        links = receipt_links(db, payload.factory_id)
        for paper in _receipt_lines(db, previous_receipt.id):
            if paper.id in links and paper.order_line_id:
                original_replacements.setdefault(paper.order_line_id, set()).add(links[paper.id]['replenishment_issue_id'])
    for shipped in source:
        item = supplied[shipped.id]
        closing = payload.remaining_action == "CLOSE" or item.close_remaining
        available_quantity = progress[shipped.id]["receivable_quantity"]
        if item.received_quantity > available_quantity:
            if correction:
                raise HTTPException(409, "更正实收超过原冲销批次可更正的数量，请核对原收料")
            raise HTTPException(422, "实收不能超过本送货单剩余待收数量")
        effective = item.received_quantity - item.damaged_quantity - item.rejected_quantity - item.unusable_quantity
        if effective < 0:
            raise HTTPException(422, "不可用数量不能超过实收")
        if available_quantity == 0:
            continue  # Already handled papers remain visible but cannot post again.
        if isinstance(shipped, SupplierShipmentUnmatchedLine):
            snapshot = json.loads(shipped.snapshot_json)
            if item.received_quantity == 0:
                if item.no_order_decision:
                    raise HTTPException(422, "未到货的无单纸品不能标记为样板箱或送错货")
                continue
            if item.no_order_decision == "WRONG_DELIVERY":
                if effective != 0:
                    raise HTTPException(422, "送错货必须全部拒收")
                continue
            if correction:
                previous_line = receiving.entry(correction_batch, shipped)
                if (previous_line.get("no_order_decision") not in {"SAMPLE", "MISC", "GIFT", "UNORDERED"}
                    or Decimal(str(previous_line.get("received_quantity") or 0)) <= 0):
                    raise HTTPException(422, "此无单纸品未形成原历史收料，不能借其他纸品冲销新增应付")
                if any(getattr(item, field) != previous_line.get(field, "")
                       for field in ("no_order_decision", "customer_code", "requested_by", "workshop_id")):
                    raise HTTPException(422, "历史更正须保留原纸品分类、客户、需求人及车间来源")
            elif item.no_order_decision not in {"SAMPLE", "MISC", "GIFT"}:
                raise HTTPException(422, "请先确认来货来源。正单须补建或关联正式订单，样板、杂单及免费赠送请选择对应入库类型")
            if item.workshop_id:
                from app.services.carton_master import workshop_snapshot
                workshop_snapshot(db, payload.factory_id, item.workshop_id)
            if not correction:
                prior = next((receiving.entry(batch, shipped) for batch in history
                    if batch.get("receipt") and batch["receipt"].status == "POSTED"
                    and receiving.entry(batch, shipped).get("no_order_decision") in {"SAMPLE", "MISC", "GIFT"}), None)
                if prior and any(getattr(item, key) != prior.get(key, "") for key in
                                 ("no_order_decision", "customer_code", "requested_by", "workshop_id")):
                    raise HTTPException(409, "继续收余货须保留已入库批次的类型、客户、需求人及车间")
                from app.services.carton_price_review import original_price
                supplier_price, supplier_free = original_price(shipped, "REGULAR")
                if item.no_order_decision == "GIFT":
                    if supplier_price is not None and supplier_price > 0:
                        raise HTTPException(422, "供应商原单有收费价格，请先核实赠送，不能直接改为免费")
                elif item.unit_price != (supplier_price or Decimal(0)):
                    raise HTTPException(422, "入库单价须沿用供应商送货原价，缺价请保留待供应商补价")
            if effective <= 0:
                raise HTTPException(422, "样板、杂单或赠品有效入库数量须大于 0；全部拒收请选择送错货")
            # A formal order entered after vendor import must be reconciled as a formal receipt.
            if snapshot.get("contract_no") and (
                _dongkang_identity(snapshot["contract_no"]), _dongkang_identity(snapshot["item_no"])) in active_order_keys:
                raise HTTPException(409, "此无单纸品已存在相同合同和货号的正式订单，请先核对，不得按样板箱或赠品绕过正式订单入库")
            if item.no_order_decision == "UNORDERED" and item.unit_price <= 0:
                raise HTTPException(422, "无落单入库必须填写大于零的单价")
            if item.no_order_decision == "GIFT" and item.unit_price != 0:
                raise HTTPException(422, "免费赠送的单价必须为 0")
            if not item.location_allocations:
                raise HTTPException(422, "样板、杂单或赠品有效入库须分配实际仓位")
            positions.validate_allocations(db, payload.factory_id,
                [allocation.model_dump(mode="json") for allocation in item.location_allocations], effective, locations=receipt_locations)
            customer_code = item.customer_code
            if customer_code.startswith("__"):
                raise HTTPException(422, "分类库存标记由原单验收生成，不可冒充客户")
            if not customer_code and item.no_order_decision in {"SAMPLE", "MISC", "GIFT"}:
                customer_code, label = {"SAMPLE": ("__SAMPLE__", "样板需求"),
                    "MISC": ("__WORKSHOP_MISC__", "车间杂用"), "GIFT": ("__SUPPLIER_GIFT__", "供应商赠送")}[item.no_order_decision]
                classified_customers[customer_code] = label
            receipt_lines.append(CartonReceiptLineCreate(source_type="AD_HOC", unordered_receipt=item.no_order_decision == "UNORDERED", supplier_extra_line_id=shipped.id if snapshot.get("source_origin") == "SUPPLIER_EXTRA" else "",
                dimension_unit=item.dimension_unit, customer_code=customer_code,
                contract_no=(snapshot.get("contract_no") or "") if item.no_order_decision == "UNORDERED" or snapshot.get("source_origin") == "SUPPLIER_EXTRA" else (snapshot.get("contract_no") or row.delivery_note_no), item_no=snapshot["item_no"],
                packaging_type=snapshot["packaging_type"], paper_quality=snapshot["paper_quality"],
                specification=snapshot["specification"], unit=item.unit or snapshot["unit"], currency="CNY",
                delivered_quantity=available_quantity if closing else item.received_quantity, received_quantity=item.received_quantity,
                damaged_quantity=item.damaged_quantity, rejected_quantity=item.rejected_quantity,
                unusable_quantity=item.unusable_quantity, unit_price=item.unit_price,
                zero_price_kind="FREE" if item.no_order_decision == "GIFT" else item.zero_price_kind,
                location_allocations=item.location_allocations,
                feedback_note=f"{'无落单入库' if item.no_order_decision == 'UNORDERED' else ('免费赠送' if item.no_order_decision == 'GIFT' else '无正式订单杂单' if item.no_order_decision == 'MISC' else '无正式订单样板箱')}；用途：{item.sample_purpose.strip() or '未填写'}；需求人：{item.requested_by}；车间：{item.workshop_id}；{item.difference_reason}"))
            receipt_sources.append((shipped, item))
            continue
        if item.no_order_decision or item.customer_code or item.sample_purpose or item.requested_by or item.workshop_id:
            raise HTTPException(422, "正式订单纸品不得选择无单处理")
        linked = formal_models.get(shipped.order_line_id)
        if not linked or latest_issue(db, linked[1], projection=projections[linked[1].id]) is None:
            raise HTTPException(404, "未找到可访问的已下单订单")
        line, order = linked
        if order.status not in OPEN_STATES and item.received_quantity > 0:
            raise HTTPException(409, "关联订单当前不允许收料")
        available = line.required_quantity - fulfilled.get(line.id, 0) - pending.get(line.id, 0) - (reserved.get(line.id, 0) - own_reservations.get(line.id, 0))
        if effective > available:
            raise HTTPException(409, "有效实收超过剩余需求，其他待确认送货或收料数量已受保护")
        if effective > 0:
            if not item.location_allocations:
                raise HTTPException(422, "有效入库数量大于 0 时必须选择实际入库仓位并分配数量")
            positions.validate_allocations(db, payload.factory_id,
                [allocation.model_dump(mode="json") for allocation in item.location_allocations], effective, locations=receipt_locations)
        if item.received_quantity == 0:
            continue  # Non-arrival remains shipment evidence, never a fabricated receipt line.
        material_correction = approved.get(line.id)
        frozen_replacement = json.loads(shipped.snapshot_json).get("replenishment_issue_id")
        if frozen_replacement and effective > 0:
            from app.services.carton_replenishment_supplier import validate_issue
            validate_issue(db, order, frozen_replacement)
        if item.replenishment_issue_id and item.replenishment_issue_id != frozen_replacement:
            raise HTTPException(409, "验收补单来源必须与原送货行一致，普通送货不能改关联补单")
        replacement_id = frozen_replacement
        if frozen_replacement and json.loads(shipped.snapshot_json).get("responsibility") == "SUPPLIER" and item.unit_price != 0:
            raise HTTPException(422, "供应商责任补单免费换补，不可填写收费价格")
        prior_ids = original_replacements.get(line.id, set())
        if prior_ids:
            if len(prior_ids) != 1 or replacement_id and replacement_id not in prior_ids:
                raise HTTPException(409, '原批次补单来源须保持一致，请核实原收料')
            replacement_id = next(iter(prior_ids))
        zero_price_kind = ("FREE" if item.price_action == "FREE" else "PENDING" if item.price_action == "PENDING" and item.unit_price == 0 else item.zero_price_kind)
        if item.unit_price == 0 and item.price_action == "PROPOSE" and json.loads(shipped.snapshot_json).get("source_origin") == "WAREHOUSE_MANUAL":
            # Warehouse may propose free; only confirmed evidence establishes a zero stock cost.
            zero_price_kind = "PENDING"
        receipt_lines.append(CartonReceiptLineCreate(replenishment_issue_id=replacement_id, material_correction_id=material_correction['id'] if material_correction else '',
            order_line_id=line.id, delivered_quantity=available_quantity if closing else item.received_quantity,
            received_quantity=item.received_quantity, damaged_quantity=item.damaged_quantity, rejected_quantity=item.rejected_quantity,
            unusable_quantity=item.unusable_quantity, unit_price=item.unit_price,
            zero_price_kind=zero_price_kind, paper_quality=item.paper_quality,
            specification=item.specification, location_allocations=item.location_allocations, feedback_note=item.difference_reason))
        receipt_sources.append((shipped, item))
    try:
        if reject_all and payload.remaining_action == "WAIT" and not any(item.close_remaining for item in payload.lines) and not correction:
            row.revision += 1
            _audit(db, user, payload.factory_id, "SUPPLIER_SHIPMENT_DEFERRED", "supplier_shipment", row.id,
                {"acceptance": payload.model_dump(mode="json"), "request_fingerprint": digest,
                 "reason": "本次暂无实到，余货继续待收", "revision": row.revision})
            if commit: db.commit()
            else: db.flush()
            return shipment_out(db, row, internal=True)
        if correction:
            row.status = "SENT"  # Also recovers reversed notes recorded before the reversal hook existed.
            row.receipt_id = previous_receipt.id
            db.flush()
        receipt = None
        if receipt_lines:
            receipt = _create_receipt(db, CartonReceiptCreate(factory_id=payload.factory_id, supplier_id=row.supplier_id,
                delivery_note_no=row.delivery_note_no, delivery_date=row.delivery_date, acceptance_date=payload.acceptance_date.isoformat(),
                note=f"供应商发货单 {row.id}，逐纸品核实实际收到，差异保留待收需求" +
                    (f"；更正原收料 {previous_receipt.receipt_no}：{payload.correction_reason}" if correction else ""),
                lines=receipt_lines), user, commit=False, supplier_shipment_id=row.id, supplier_classified_customers=classified_customers,
                corrects_receipt_id=previous_receipt.id if correction else None,
                shipment_batch_key=payload.request_id if history and not correction else None)
            confirm_receipt(db, receipt.id, CartonReceiptConfirmRequest(factory_id=payload.factory_id, expected_revision=receipt.revision, split_confirmation=payload.split_confirmation), user, commit=False)
            from app.services.carton_price_review import record_line
            from app.services.carton_procurement import _receipt_lines
            for paper, (source_paper, acceptance) in zip(_receipt_lines(db, receipt.id), receipt_sources):
                record_line(db, user, paper, source_paper, row, acceptance, source_kind="REGULAR")
        # The core lock helper expires ORM state, so update the shipment only after core posting.
        row.revision += 1
        row.confirmed_by = user.id; row.confirmed_at = now_text()
        row.confirmation_request_id = payload.request_id; row.confirmation_fingerprint = digest
        row.acceptance_json = json.dumps(payload.model_dump(mode="json"), ensure_ascii=False)
        _audit(db, user, payload.factory_id, "SUPPLIER_SHIPMENT_NOT_RECEIVED" if reject_all else "SUPPLIER_SHIPMENT_RECEIVED", "supplier_shipment", row.id,
            {"receipt_id": receipt.id if receipt else None, "acceptance": payload.model_dump(mode="json"),
             "delivery_quantities": {paper.id: str((progress[paper.id]["receivable_quantity"] if payload.remaining_action == "CLOSE" or supplied[paper.id].close_remaining
                 else supplied[paper.id].received_quantity) + sum((Decimal(entry["quantity"]) for entry in carried.get(paper.id, [])), Decimal(0))) for paper in source},
             **({"carried_closures": carried} if any(carried.values()) else {}),
             "request_fingerprint": digest, "supersedes_receipt_id": previous_receipt.id if correction else None})
        db.flush()
        batches, next_correction, updated = receiving.progress(db, row, source)
        has_pending = next_correction or any(item["remaining_quantity"] > 0 for item in updated.values())
        row.status = "SENT" if has_pending else ("RECEIVED" if any(item["received_quantity"] > 0 for item in updated.values()) else "NOT_RECEIVED")
        row.receipt_id = next_correction["receipt_id"] if next_correction else next((batch["receipt_id"] for batch in reversed(batches) if batch.get("receipt_id")), None)
        if has_pending:
            notice = shipment_notifications.create_notification(db, row)
            notice.status = "unread"; notice.handled_at = ""; notice.read_at = ""
            notice.message = "已登记本次实收，余货继续待收；请沿原送货单办理下一次入库。"
        else:
            shipment_notifications.handle_notification(db, row)
        if commit: db.commit()
        else: db.flush()
        return shipment_out(db, row, internal=True)
    except Exception:
        db.rollback()
        raise
