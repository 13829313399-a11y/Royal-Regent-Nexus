"""Create supplier delivery notes and their original source lines."""
import json
from decimal import Decimal
from uuid import uuid4
from fastapi import HTTPException
from sqlalchemy import select
from app.models.carton_procurement import (
    CartonOrder,
    CartonOrderLine,
    CartonPurchaseOrderIssue,
    CartonReceipt,
)
from app.models.carton_supplier_portal import (
    SupplierShipment,
    SupplierShipmentLine,
    SupplierShipmentUnmatchedLine,
)
from app.schemas.carton_supplier_portal import ShipmentCreate
from app.services import carton_supplier_notifications as shipment_notifications
from app.services import carton_supplier_receipt_link as receipt_link
from app.services.carton_procurement_imports import _dongkang_identity
from app.services.carton_procurement import (
    _audit,
    _lock_receipt_factory,
    _pending_received_by_line,
    _purchase_order_pending_change,
    _purchase_order_snapshot,
    fulfilled_by_line,
    now_text,
    paper_item_no,
)

from app.services.carton_supplier_access import VISIBLE_STATES, fingerprint, supplier_access
from app.services.carton_supplier_delivery_status import shipment_out
from app.services.carton_supplier_orders import executable, latest_issue


def create_shipment(db, user, payload: ShipmentCreate, *, commit=True, source=None, allow_shared_note=False):
    _lock_receipt_factory(db, payload.factory_id)
    # A first extra-only delivery establishes service evidence for this factory.
    # The marker is issued by the unified dispatch service after validating the manual lines.
    first_extra = bool(not payload.lines and payload.unmatched_lines and (source or {}).get("origin") == "SUPPLIER_EXTRA")
    supplier = supplier_access(db, user, payload.factory_id, "carton_supplier:edit", require_sources=not first_extra)
    late = payload.registration_mode == "EXISTING_RECEIPT"
    if late and (not source or payload.unmatched_lines):
        raise HTTPException(422, "后补凭证必须来自原送货单文件，且整单已匹配正式纸品")
    if payload.unmatched_lines and not source:
        raise HTTPException(422, "无单明细只能来自已预览的原始送货单")
    from app.models.carton_special_requests import SpecialShipment
    if not allow_shared_note and db.scalar(select(SpecialShipment.id).where(SpecialShipment.factory_id == payload.factory_id,
        SpecialShipment.supplier_id == supplier.id, SpecialShipment.delivery_note_no == payload.delivery_note_no)):
        raise HTTPException(409, "此送货单已关联样板或车间需求，不可再次登记正式送货")
    digest = fingerprint(payload)
    previous = db.scalar(select(SupplierShipment).where(SupplierShipment.factory_id == payload.factory_id,
        SupplierShipment.created_by == user.id, SupplierShipment.request_id == payload.request_id))
    if previous:
        if previous.supplier_id != supplier.id or previous.fingerprint != digest:
            raise HTTPException(409, "此发货提交标识已用于其他内容")
        return shipment_out(db, previous)
    from app.services.carton_supplier_evidence_guard import ensure_evidence_open
    ensure_evidence_open(db, payload.factory_id, supplier.id, payload.delivery_date)
    if db.scalar(select(SupplierShipment.id).where(SupplierShipment.factory_id == payload.factory_id,
        SupplierShipment.supplier_id == supplier.id, SupplierShipment.delivery_note_no == payload.delivery_note_no)):
        raise HTTPException(409, "此供应商送货单号已经登记")
    if not late and db.scalar(select(CartonReceipt.id).where(CartonReceipt.factory_id == payload.factory_id,
        CartonReceipt.supplier_id == supplier.id, CartonReceipt.delivery_note_no == payload.delivery_note_no)):
        raise HTTPException(409, "此送货单已有收料记录，请核对原单，不可再次登记发货")
    if payload.unmatched_lines:
        active_keys = {(_dongkang_identity(order.contract_no), _dongkang_identity(order.item_no))
            for order in db.scalars(select(CartonOrder).where(
                CartonOrder.factory_id == payload.factory_id, CartonOrder.status != "CANCELLED")).all()}
        if any(item.contract_no and (_dongkang_identity(item.contract_no),
                _dongkang_identity(item.item_no)) in active_keys for item in payload.unmatched_lines):
            raise HTTPException(409, "无单纸品已有相同合同和货号的正式订单，请重新预览并核对")
    ids = [item.order_line_id for item in payload.lines]
    authorized = {line.id: (line, order) for line, order in db.execute(select(CartonOrderLine, CartonOrder).join(CartonOrder,
        CartonOrder.id == CartonOrderLine.order_id).where(CartonOrderLine.id.in_(ids),
            CartonOrderLine.factory_id == payload.factory_id, CartonOrder.factory_id == payload.factory_id,
            CartonOrder.supplier_id == supplier.id, CartonOrder.deleted_at.is_(None), CartonOrder.status.in_(VISIBLE_STATES)))}
    if authorized.keys() != set(ids):
        raise HTTPException(404, "未找到可访问的纸品子单")
    from app.services.carton_material_correction import guard_lines
    from app.services.carton_mark_associations import freeze_files, freeze_sources
    from app.services.carton_supplier_read_inputs import order_inputs, batches
    from app.services import carton_replenishment_supplier as replacement
    from app.services.carton_replenishment_receipts import legacy_review_lines, options_by_line

    guard_lines(db, payload.factory_id, ids)
    order_models = list({order.id: order for _, order in authorized.values()}.values())
    projections = {}
    for group in batches(order_models):
        projections.update(order_inputs(db, group))
    if any(latest_issue(db, order, projection=projections[order.id]) is None for order in order_models):
        raise HTTPException(404, "未找到可访问的已下单订单")
    selected_issues = {issue.id: issue for chunk in batches(list({item.issue_id for item in payload.lines}))
        for issue in db.scalars(select(CartonPurchaseOrderIssue).where(CartonPurchaseOrderIssue.id.in_(chunk)))}
    commitments = {row.order_line_id: row for projection in projections.values() for row in projection["commitments"]}
    blocked = legacy_review_lines(db, payload.factory_id, ids)
    shared = dict(legacy_review=blocked, options=options_by_line(db, payload.factory_id, ids),
                  reserved=replacement.reservations(db, payload.factory_id, ids),
                  fulfilled=fulfilled_by_line(db, ids), pending=_pending_received_by_line(db, ids)) if ids and not late else {}
    snapshots = []
    checked_orders = set()
    execution, mark_manifests = {}, {}
    mark_sources = None
    for item in payload.lines:
        if item.unit_price == 0 and not item.free_confirmed:
            raise HTTPException(422, "零单价必须明确确认本行免费")
        line, order = authorized[item.order_line_id]
        projection = projections[order.id]
        selected_issue = selected_issues.get(item.issue_id)
        is_replacement = bool(selected_issue and _purchase_order_snapshot(selected_issue).get("replenishment"))
        replacement_source = None
        if is_replacement:
            if late: raise HTTPException(409, "补单须沿本次真实送货验收，不支持关联普通历史收料")
            issue = replacement.validate_issue(db, order, item.issue_id)
            replacement_source = next(source for source in replacement.sources(db, order) if source["issue_id"] == issue.id)
            paper = next((paper for paper in replacement_source["lines"] if paper["id"] == line.id), None)
            if not paper or not all(paper["accepted"] for paper in replacement_source["lines"]):
                raise HTTPException(409, "此补单尚未整单确认接单，请先确认补单纸品及承诺交期")
            available = Decimal(paper["remaining_to_ship"])
            vendor_price = item.unit_price if item.unit_price is not None else (source or {}).get("delivery_unit_prices", {}).get(line.id)
            if replacement_source["responsibility"] == "SUPPLIER" and vendor_price is not None and Decimal(str(vendor_price)) != 0:
                raise HTTPException(422, "供应商责任补单必须免费，请核实原送货单价格")
        elif late:
            issue = latest_issue(db, order, projection=projection)
            if (order.status == "CANCELLED" or not issue or issue.id != item.issue_id
                or _purchase_order_pending_change(order, projection["lines"], issue)[0] != "NONE"):
                raise HTTPException(409, "后补凭证的采购版本已变更或订单已取消，请重新预览")
        else:
            key = order.id, item.issue_id
            if key not in execution:
                execution[key] = executable(db, order, item.issue_id, projection=projection)
            issue = execution[key]
        if not is_replacement and not late and order.id not in checked_orders:
            for paper in _purchase_order_snapshot(issue).get("lines", []):
                if Decimal(str(paper.get("after_required_quantity", "0"))) <= 0:
                    continue
                commitment = commitments.get(str(paper["id"]))
                if not commitment or commitment.issue_id != issue.id:
                    raise HTTPException(409, f"订单 {order.order_no} 尚有纸品未确认接单，请先完成整单接单")
            checked_orders.add(order.id)
        if line.id in blocked:
            raise HTTPException(409, "此纸品有补单待核对，请联系内部仓库按原补单流程处理")
        commitment = commitments.get(line.id)
        if not is_replacement and not late and (not commitment or commitment.issue_id != issue.id):
            raise HTTPException(409, "请先确认当前版本纸品子单及承诺交期")
        if not is_replacement and not late:
            available = replacement.ordinary_capacity(db, order, line.id, projection={**projection, **shared})
        if not late and item.quantity > available:
            raise HTTPException(409, f"纸品 {order.order_no}/{line.line_no} 超过当前未送数量")
        snapshots.append({"business_kind": "MISC" if order.order_kind == "WORKSHOP_MISC" else order.order_kind, "order_no": order.order_no, "contract_no": order.contract_no, "customer_po": order.customer_po,
            "item_no": paper_item_no(order, line), "customer_name": order.customer_name, "child_no": f"{order.order_no}/{line.line_no:02d}",
            **{key: str(getattr(line, key)) for key in ("packaging_type", "paper_quality", "specification", "dimension_unit", "unit", "unit_price", "currency")},
            **({"delivery_unit_price": str(source["delivery_unit_prices"][line.id]) if source["delivery_unit_prices"][line.id] is not None else None}
                if source and line.id in source.get("delivery_unit_prices", {}) else {}),
            **({"delivery_unit_price": str(item.unit_price), "free_confirmed": item.free_confirmed}
                if item.unit_price is not None else {}),
            **({"original_source_material": source["delivery_materials"][line.id]}
                if source and line.id in source.get("delivery_materials", {}) else {}),
            **({"source_file": {key: source[key] for key in ("filename", "sha256", "rows") if key in source}}
                if source else {})})
        if order.id not in mark_manifests:
            if mark_sources is None:
                mark_sources = freeze_sources(db, user, payload.factory_id)
            mark_manifests[order.id] = freeze_files(db, user, order, sources=mark_sources)
        snapshots[-1]['file_manifest'] = mark_manifests[order.id]
        if replacement_source:
            snapshots[-1].update(replenishment_issue_id=issue.id, replenishment_document_no=issue.document_no,
                responsibility=replacement_source["responsibility"])
            if replacement_source["responsibility"] == "SUPPLIER":
                snapshots[-1].update(delivery_unit_price="0", free_confirmed=True)
    late_candidates = receipt_link.matching_receipts(db, payload.factory_id, supplier.id,
        [snapshot | {"order_line_id": item.order_line_id, "quantity": str(item.quantity)}
            for snapshot, item in zip(snapshots, payload.lines)], note_no=payload.delivery_note_no) if late else []
    if late and not late_candidates:
        raise HTTPException(409, "没有可整单关联的已入库记录，请核对原收料；后补凭证不会新建收料")
    row = SupplierShipment(id=f"CSS-{uuid4().hex}", factory_id=payload.factory_id, supplier_id=supplier.id,
        delivery_note_no=payload.delivery_note_no, delivery_date=payload.delivery_date.isoformat(), status="SENT", revision=1,
        request_id=payload.request_id, fingerprint=digest, created_by=user.id, created_at=now_text(),
        acceptance_json=json.dumps({"registration_mode": "EXISTING_RECEIPT",
            "candidate_receipt_ids": [receipt.id for receipt, _ in late_candidates]}) if late else "{}")
    db.add(row); db.flush()
    for index, item in enumerate(payload.lines):
        db.add(SupplierShipmentLine(id=f"{row.id}-{index+1:03d}", shipment_id=row.id, factory_id=payload.factory_id,
            order_line_id=item.order_line_id, issue_id=item.issue_id, quantity=item.quantity,
            snapshot_json=json.dumps(snapshots[index], ensure_ascii=False)))
    for index, item in enumerate(payload.unmatched_lines):
        snapshot = item.model_dump(mode="json") | {"order_no": "", "child_no": "", "customer_name": "",
            "customer_po": "", "source_file": source or {}}
        if source and source.get("origin") == "SUPPLIER_EXTRA":
            extra = source["extra_lines"][index]
            snapshot.update(source_origin="SUPPLIER_EXTRA", free_confirmed=extra["free_confirmed"],
                            dimension_unit=extra["dimension_unit"], purpose=extra["purpose"])
        db.add(SupplierShipmentUnmatchedLine(id=f"{row.id}-U{index+1:03d}", shipment_id=row.id,
            factory_id=payload.factory_id, source_sheet=item.source_sheet, source_row=item.source_row,
            quantity=item.quantity, snapshot_json=json.dumps(snapshot, ensure_ascii=False)))
    _audit(db, user, payload.factory_id, "SUPPLIER_SHIPMENT_CREATED", "supplier_shipment", row.id,
        {"delivery_note_no": row.delivery_note_no, "lines": [item.model_dump(mode="json") for item in payload.lines],
         "registration_mode": payload.registration_mode,
         "unmatched_lines": [item.model_dump(mode="json") for item in payload.unmatched_lines],
         **({"source_file": source} if source else {})})
    shipment_notifications.create_notification(db, row)
    if commit:
        db.commit()
    else:
        db.flush()
    return shipment_out(db, row)
