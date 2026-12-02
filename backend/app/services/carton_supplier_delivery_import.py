"""Preview Dongkang delivery notes and dispatch confirmed notes to factory receipt queues."""
import hashlib
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import select

from app.models.carton_procurement import CartonReceipt
from app.models.carton_supplier_portal import SupplierShipment
from app.schemas.carton_supplier_portal import ShipmentCreate, DeliveryRowSelection
from app.services import carton_supplier_portal as portal
from app.services import carton_supplier_receipt_link as receipt_link
from app.services import carton_supplier_manual_evidence as manual_evidence
from app.services import carton_delivery_import_special as special_import
from app.services.carton_material_identity import dimension_unit, material_conflicts
from app.services.carton_procurement_imports import _dongkang_identity, _parse_delivery_spreadsheet

MAX_IMPORT_ROWS = 500


def _source(filename, content):
    if not filename or len(filename) > 255 or any(char in filename for char in ('/', '\\', '\r', '\n', '\x00')):
        raise HTTPException(422, "送货单文件名无效")
    if Path(filename).suffix.lower() not in {".xls", ".xlsx"}:
        raise HTTPException(422, "请上传东康系统导出的 Excel 送货单（.xls 或 .xlsx）")
    if not content or len(content) > portal.MAX_FILE:
        raise HTTPException(422, "送货单文件不能为空且不能超过 10 MB")
    return hashlib.sha256(content).hexdigest()


def _same_text(left, right):
    return _dongkang_identity(left) == _dongkang_identity(right)


def _request_id(digest, factory_id, note_no):
    return "SUP-IMPORT-" + hashlib.sha256(f"{digest}|{factory_id}|{note_no}".encode()).hexdigest()


def _material_mismatch_reason(source, checked):
    if not checked:
        return "合同与货号存在订单，但没有需要发货的纸品，请核对订单数量"
    fields = {"纸品类型": "packaging_type", "纸质": "paper_quality", "规格": "specification"}

    def value(paper, label, *, order=False):
        if label == "尺寸单位":
            units = [dimension_unit(paper.get("dimension_unit")), dimension_unit(paper.get("specification"))]
            return " / ".join(dict.fromkeys(unit for unit in units if unit)) or ("cm" if order else "未注明")
        return str(paper.get(fields[label]) or "未填写")

    details = []
    for _, line, conflicts in checked[:3]:
        details.append("、".join(f"{label}（送货单：{value(source, label)}；订单：{value(line, label, order=True)}）"
                               for label in conflicts))
    suffix = f"；另有 {len(checked) - 3} 条纸品也不匹配" if len(checked) > 3 else ""
    return "纸品不一致：" + " / ".join(details) + suffix + "；请核对原单"


def _row_selections(raw):
    from pydantic import ValidationError
    try:
        if not isinstance(raw, list) or len(raw) > MAX_IMPORT_ROWS:
            raise ValueError()
        # New optional typed fields must not change legacy retry fingerprints.
        values = [DeliveryRowSelection.model_validate(item).model_dump(exclude_defaults=True) for item in raw]
        if len({(item["source_sheet"], item["source_row"]) for item in values}) != len(values):
            raise ValueError()
        return sorted(values, key=lambda item: (item["source_sheet"], item["source_row"]))
    except (ValueError, TypeError, ValidationError):
        raise HTTPException(422, "送货明细订单选择格式无效或重复") from None


def _parse_source_rows(filename, content, selections):
    """Decode and validate the file before taking any factory business lock."""
    parsed = _parse_delivery_spreadsheet(filename, content, strict_rows=True)
    rows = parsed["rows"]
    if len(rows) > MAX_IMPORT_ROWS or parsed["warnings"]:
        raise HTTPException(422, "送货单超过单次 500 行上限，请拆分原文件后重新导入")
    if any(row.get("template") != "dongkang-delivery" for row in rows):
        raise HTTPException(422, "送货单表头不是东康系统格式，请上传原系统导出的送货明细表")
    coordinates = {(row["source_sheet"], row["source_row"]) for row in rows}
    if any((item["source_sheet"], item["source_row"]) not in coordinates for item in selections):
        raise HTTPException(422, "所选明细不在当前送货文件中")
    return tuple(dict(row) for row in rows)


def preview(db, user, filename, content, row_selections=None, *, _parsed_rows=None):
    digest = _source(filename, content)
    factories = {supplier.factory_id for supplier in portal.supplier_factories(db, user)
        if portal.supplier_permission(user, "carton_supplier:edit", supplier.factory_id)}
    if not factories:
        raise HTTPException(403, "没有可导入送货单的厂区权限")
    selections = _row_selections([] if row_selections is None else row_selections)
    chosen = {(item["source_sheet"], item["source_row"]): item for item in selections}
    # Confirmation supplies private, already validated server-generated rows.
    # Candidate identities and demand are still read freshly under its locks.
    rows = _parse_source_rows(filename, content, selections) if _parsed_rows is None else _parsed_rows
    factories &= {row.get("destination_factory_id") for row in rows}
    workspaces = {factory: portal.workspace(db, user, factory, include_shipments=False) for factory in factories}
    suppliers = {factory: portal.supplier_access(db, user, factory, "carton_supplier:edit") for factory in factories}
    archived_numbers = {factory: special_import.archived_order_numbers(db, factory, vendor.id)
                        for factory, vendor in suppliers.items()}
    # One paper can have ordinary and B demand. Preserve both explicit source
    # identities; never merge their quotas or infer a replacement responsibility.
    for workspace in workspaces.values():
        workspace["orders"] = [entry for order in workspace["orders"] for entry in [order, *[
            dict(order, issue_id=source["issue_id"], document_no=source["document_no"],
                planned_date=source["planned_date"], awaiting_issue=False, lines=source["lines"],
                replenishment=True, responsibility=source["responsibility"])
            for source in order.get("replenishment_sources", []) if not source.get("cancelled")]]]
    groups = {}
    for source_row in rows:
        factory = source_row.get("destination_factory_id") or ""
        note_no = source_row.get("delivery_note_no") or ""
        key = (factory, note_no)
        group = groups.setdefault(key, {"factory_id": factory, "destination": source_row.get("destination") or "",
            "delivery_note_no": note_no, "delivery_date": source_row.get("delivery_date") or "",
            "ready": False, "issues": [], "rows": []})
        item = {field: source_row.get(field) for field in ("source_sheet", "source_row", "contract_no", "item_no",
            "packaging_type", "packaging_type_explicit", "paper_quality", "specification", "delivered_quantity")}
        item["unit"] = "个"
        # The generic spreadsheet reader uses zero for empty numeric cells.
        # At the supplier-original boundary, preserve whether a price existed.
        item["unit_price"] = source_row.get("unit_price") if source_row.get("unit_price_provided") else None
        item["unit_price_provided"] = bool(source_row.get("unit_price_provided"))
        item.update(order_no="", child_no="", order_line_id="", issue_id="", order_revision=0, candidates=[], status="BLOCKED", reason="")
        group["rows"].append(item)
        if factory not in factories:
            item["reason"] = "送货厂区无法识别或不在当前账号服务范围"
            continue
        if not note_no or not source_row.get("delivery_date"):
            item["reason"] = "送货单号或送货日期为空"
            continue
        if source_row["delivery_date"] != group["delivery_date"]:
            item["reason"] = "同一送货单存在不同送货日期"
            continue
        try:
            date.fromisoformat(source_row["delivery_date"])
            quantity = Decimal(str(source_row.get("delivered_quantity")))
            if not quantity.is_finite() or quantity <= 0 or quantity.as_tuple().exponent < -4:
                raise ValueError()
        except (ValueError, TypeError, InvalidOperation):
            item["reason"] = "发货数量或送货日期无效"
            continue
        contract_orders = [order for order in workspaces[factory]["orders"]
            if order.get("order_kind", "REGULAR") == "REGULAR" and _same_text(order["contract_no"], source_row["contract_no"])] if source_row.get("contract_no") else []
        orders = [order for order in contract_orders if _same_text(order["item_no"], source_row["item_no"])]
        # New sample and workshop papers may have no contract/item. A real SP
        # document on the original note is sufficient to identify the order.
        main_special = [order for order in workspaces[factory]["orders"] if order.get("order_kind") in {"SAMPLE", "WORKSHOP_MISC"}
            and any(_same_text(order["order_no"], source_row.get(field) or "") for field in ("contract_no", "item_no"))]
        if main_special:
            main_ids = {order["id"] for order in main_special}
            if len(main_ids) > 1 or any(order["id"] not in main_ids for order in orders):
                item["requires_source_correction"] = True
                item["reason"] = "送货单号与合同货号指向不同订单，请核对原单"
                continue
            orders = main_special
            item["order_kind"] = "SAMPLE" if main_special[0]["order_kind"] == "SAMPLE" else "MISC"
        if _dongkang_identity(source_row.get("contract_no")) in archived_numbers[factory]:
            item["requires_source_correction"] = True
            item["reason"] = ("原单号同时对应主订单和历史申请，请核对原送货单" if orders else
                              "该单号属于历史纸品申请，只可追溯原送货单")
            continue
        if _dongkang_identity(source_row.get("contract_no")) and not _dongkang_identity(source_row.get("item_no")) and not main_special:
            item["requires_source_correction"] = True
            item["reason"] = "缺少货号，请补齐原送货单货号后重新导入；已填正式合同不能直接归入无单待核"
            continue
        if not orders and str(source_row.get("contract_no") or "").strip().upper().startswith("SP-"):
            item["requires_source_correction"] = True
            item["reason"] = "未找到此厂区的样板或杂单，请核对原送货单号"
            continue
        if not orders:
            if all(source_row.get(key) not in (None, "", "待复核")
                   for key in ("packaging_type", "paper_quality", "specification")):
                item.update(status="AD_HOC_REVIEW", reason="未找到正式订单；由仓库明确核实无落单入库、样板箱、赠品或送错货")
            else:
                item["reason"] = "未匹配订单且纸品类型、纸质或规格缺失，请核对原单"
            continue
        candidates = [(order, line) for order in orders for line in order["lines"]
            if Decimal(line["required_quantity"]) > 0 and (not order.get("replenishment") or Decimal(line["remaining_to_ship"]) > 0)]
        original_item = source_row.get("item_no") or ""
        if main_special and original_item and not _same_text(original_item, main_special[0]["order_no"]):
            identified = [(order, line) for order, line in candidates if line.get("item_no") or order.get("item_no")]
            if identified:
                candidates = [(order, line) for order, line in identified if _same_text(
                    line.get("item_no") or order.get("item_no"), original_item)]
                if not candidates:
                    item["requires_source_correction"] = True
                    item["reason"] = "原单客户料号与所指样板或杂单纸品不一致，请核对原单"
                    continue
        checked = [(order, line, material_conflicts(source_row, line, dongkang_delivery=True))
                   for order, line in candidates]
        candidates = [(order, line) for order, line, conflicts in checked if not conflicts]
        item["candidates"] = [{"order_line_id": line["id"], "issue_id": order["issue_id"],
            "order_revision": order["revision"], "order_no": order["order_no"], "customer_po": order["customer_po"],
            "document_no": order["document_no"], "planned_date": order["planned_date"], "status": order["status"],
            "required_quantity": line["required_quantity"], "remaining_to_ship": line["remaining_to_ship"],
            "child_no": line["child_no"], "unit": line["unit"], "replenishment": bool(order.get("replenishment")),
            "responsibility": order.get("responsibility")} for order, line in candidates] if len(candidates) > 1 else []
        selected = chosen.get((item["source_sheet"], item["source_row"]))
        if selected:
            if selected.get("free_confirmed") and not main_special:
                item["reason"] = "仅可对已匹配的样板或杂单原表确认免费"
                continue
            if selected.get('source_kind', 'REGULAR') != 'REGULAR':
                item['reason'] = '所选订单类型与当前原单不一致'
                continue
            candidates = [(order, line) for order, line in candidates if line["id"] == selected["order_line_id"] and order["issue_id"] == selected["issue_id"]]
            if len(candidates) != 1:
                item["reason"] = "所选订单不在同厂区、同合同货号及纸品的有效候选中"
                continue
            order, line = candidates[0]
            if order["issue_id"] != selected["issue_id"] or order["revision"] != selected["order_revision"]:
                item["reason"] = "所选订单或采购版本已变更，请重新选择并核对"
                continue
        elif len(candidates) != 1:
            item["reason"] = _material_mismatch_reason(source_row, checked) if not candidates else "匹配到多张订单，请明确选择对应订单纸品并重新校验"
            continue
        order, line = candidates[0]
        item.update(order_no=order["order_no"], child_no=line["child_no"],
            order_line_id=line["id"], issue_id=order["issue_id"], order_revision=order["revision"], unit=line["unit"],
            document_no=order["document_no"], responsibility=order.get("responsibility"), replenishment=bool(order.get("replenishment")))
        item["receipt_link_eligible"] = bool(not order.get("replenishment") and order["issue_id"] and order["status"] != "CANCELLED"
            and not order["awaiting_issue"] and not line["shipping_blocked_reason"])
        if order["status"] not in portal.OPEN_STATES or order["awaiting_issue"]:
            item["reason"] = "订单已结束或采购版本有待生成变更"
        elif any(Decimal(paper["required_quantity"]) > 0 and not paper["accepted"] for paper in order["lines"]):
            item["reason"] = "此订单尚未整单确认接单"
        elif order.get("responsibility") == "SUPPLIER" and item["unit_price"] not in (None, 0, Decimal(0)):
            item["reason"] = "供应商责任补单必须免费，请核实供应商原单价"
        elif line["shipping_blocked_reason"]:
            item["reason"] = line["shipping_blocked_reason"]
        elif quantity > Decimal(line["remaining_to_ship"]):
            item["reason"] = f"发货数量超过剩余未送 {line['remaining_to_ship']} {line['unit']}"
        elif main_special and order.get("responsibility") != "SUPPLIER":
            special_import.validate_native_price(item, selected)
        else:
            item.update(status="READY", reason="已匹配")
    for group in groups.values():
        for item in group["rows"]:
            selected = chosen.get((item["source_sheet"], item["source_row"]))
            if selected and item["order_line_id"] != selected["order_line_id"]:
                item.update(status="BLOCKED", reason="所选订单不属于当前可匹配明细")

        factory = group["factory_id"]
        note_no = group["delivery_note_no"]
        shipment_exists = False
        receipt_exists = False
        if factory in factories and note_no:
            from app.services.carton_supplier_evidence_guard import ensure_evidence_open
            supplier = suppliers[factory]
            try:
                ensure_evidence_open(db, factory, supplier.id, group["delivery_date"])
            except HTTPException as error:
                if error.status_code not in {409, 422}:
                    raise
                group["issues"].append(error.detail)
            manual = manual_evidence.manual_group(db, factory, supplier.id, note_no)
            if manual:
                group.update(manual_delivery_id=manual.id, existing_receipt_count=1, receipt_link_ready=False, ready=False)
                try:
                    if group["issues"]:
                        raise HTTPException(409, "；".join(group["issues"]))
                    if any((row["source_sheet"], row["source_row"]) in chosen for row in group["rows"]):
                        raise HTTPException(409, "后补手工收料原单不能重新选择订单")
                    manual_evidence.match(db, user, manual, group["rows"], group["delivery_date"])
                    group["receipt_link_ready"] = True
                    for row in group["rows"]:
                        row.update(status="READY", reason="已匹配手工收料；仅补供应商原单与单价，不重复入库")
                except HTTPException as error:
                    if error.status_code not in {409, 422}:
                        raise
                    group["issues"].append(error.detail)
                continue
            shipment_exists = bool(db.scalar(select(SupplierShipment.id).where(SupplierShipment.factory_id == factory,
                SupplierShipment.delivery_note_no == note_no).limit(1)))
            from app.models.carton_special_requests import SpecialShipment, UnifiedDelivery
            shipment_exists = shipment_exists or any(db.scalar(select(model.id).where(
                model.factory_id == factory, model.supplier_id == supplier.id,
                model.delivery_note_no == note_no).limit(1)) for model in (SpecialShipment, UnifiedDelivery))
            receipt_exists = bool(db.scalar(select(CartonReceipt.id).where(CartonReceipt.factory_id == factory,
                CartonReceipt.delivery_note_no == note_no).limit(1)))
            if shipment_exists:
                group["issues"].append("此厂区的供应商送货单号已经登记")
        duplicates = {line_id for line_id, count in Counter(row["order_line_id"] for row in group["rows"]
            if row["order_line_id"]).items() if count > 1}
        if duplicates:
            group["issues"].append("同一原单同纸品不能同时归普通采购与补单或多张补单；请供应商拆为真实单据，原始行保留且不能转无单入库")
        if len(group["rows"]) > 200:
            group["issues"].append("一张送货单最多 200 条纸品")
        group["existing_receipt_count"] = 0
        if factory in factories and note_no and not group["issues"] and all(row.get("receipt_link_eligible") for row in group["rows"]):
            paper_ids = {row["order_line_id"] for row in group["rows"]}
            currencies = dict(db.execute(select(portal.CartonOrderLine.id, portal.CartonOrderLine.currency)
                .where(portal.CartonOrderLine.id.in_(paper_ids))).all())
            by_id = {line["id"]: line | {"contract_no": order["contract_no"], "item_no": line.get("item_no") or order["item_no"],
                "currency": currencies[line["id"]]}
                for order in workspaces[factory]["orders"] for line in order["lines"] if line["id"] in paper_ids}
            papers = [by_id[row["order_line_id"]] | {"order_line_id": row["order_line_id"], "quantity": row["delivered_quantity"]} for row in group["rows"]]
            supplier = portal.supplier_access(db, user, factory, "carton_supplier:edit")
            group["existing_receipt_count"] = len(receipt_link.matching_receipts(db, factory, supplier.id, papers, note_no=note_no))
        group["receipt_link_ready"] = group["existing_receipt_count"] > 0
        group["ready"] = bool(factory in factories and note_no and group["rows"] and not receipt_exists
            and not group["issues"] and all(row["status"] in {"READY", "AD_HOC_REVIEW"} for row in group["rows"]))
        if receipt_exists:
            group["issues"].append("此单号已有收料；后补原文件请选择仅关联已有入库")
    return {"filename": filename, "sha256": digest, "row_count": len(rows), "groups": list(groups.values())}


def _confirmed_shipment(db, user, factory, note_no, mode, request_id, selected_rows):
    import json
    from app.models.carton_procurement import CartonAuditEvent
    from app.models.carton_special_requests import UnifiedDelivery
    from app.services import carton_unified_deliveries as unified

    old_group = db.scalar(select(UnifiedDelivery).where(UnifiedDelivery.factory_id == factory,
        UnifiedDelivery.created_by == user.id, UnifiedDelivery.request_key == request_id))
    if old_group:
        supplier = portal.supplier_access(db, user, factory, 'carton_supplier:edit')
        if manual_evidence.manual_group(db, factory, supplier.id, note_no):
            return None
        if old_group.supplier_id != supplier.id:
            raise HTTPException(403, '账号无权访问此供应商的原送货单')
        event = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.entity_id == old_group.id,
            CartonAuditEvent.factory_id == factory, CartonAuditEvent.event_type == 'SUPPLIER_DELIVERY_IMPORTED'))
        saved = json.loads(event.detail_json) if event else {}
        if mode != 'SHIPMENT' or not event or saved.get('source_file', {}).get('row_selections', []) != selected_rows:
            raise HTTPException(409, '此原文件已按另一订单选择或方式登记，请核对原送货单')
        return unified.project(db, user, factory, old_group.id, external=True)
    existing = db.scalar(select(SupplierShipment).where(SupplierShipment.factory_id == factory,
        SupplierShipment.created_by == user.id, SupplierShipment.request_id == request_id))
    if existing:
        supplier = portal.supplier_access(db, user, factory, "carton_supplier:edit")
        if manual_evidence.manual_group(db, factory, supplier.id, note_no):
            return None
        if existing.supplier_id != supplier.id:
            raise HTTPException(403, "账号无权访问此供应商的原送货单")
        evidence = db.scalar(select(portal.CartonAuditEvent).where(portal.CartonAuditEvent.entity_id == existing.id,
            portal.CartonAuditEvent.event_type == "SUPPLIER_SHIPMENT_CREATED", portal.CartonAuditEvent.factory_id == factory))
        saved = json.loads(evidence.detail_json) if evidence else {}
        old_mode = saved.get("registration_mode", "SHIPMENT")
        if saved.get("source_file", {}).get("row_selections", []) != selected_rows:
            raise HTTPException(409, "此原文件已按另一订单选择登记，请核对原送货单")
        if old_mode != mode:
            raise HTTPException(409, "此原文件已按另一种提交方式登记，不可改为再次发货")
        return portal.shipment_out(db, existing)
    return None


def confirm(db, user, filename, content, expected_sha256, selections, row_selections=None, *, refresh_actor=None):
    if _source(filename, content) != expected_sha256:
        raise HTTPException(409, "送货单文件与预览时不同，请重新预览")
    selections = [(item[0], item[1], item[2] if len(item) == 3 else "SHIPMENT") for item in selections]
    keys = [(factory, note) for factory, note, _ in selections]
    if not selections or len(selections) > 100 or len(keys) != len(set(keys)) or any(mode not in {"SHIPMENT", "EXISTING_RECEIPT"} for _, _, mode in selections):
        raise HTTPException(422, "请选择 1 至 100 张不重复的送货单")
    row_selections = _row_selections([] if row_selections is None else row_selections)
    for factory in sorted({key[0] for key in keys}):
        portal.supplier_access(db, user, factory, "carton_supplier:edit")
    rows = _parse_source_rows(filename, content, row_selections)
    sent = []
    try:
        from app.services.identity_policy import lock_mutation, fresh_actor
        lock_mutation(db)
        for factory in sorted({key[0] for key in keys}):
            portal._lock_receipt_factory(db, factory)
        user = refresh_actor() if refresh_actor else fresh_actor(db, user.id)
        coordinates = {}
        for row in rows:
            key = row.get("destination_factory_id") or "", row.get("delivery_note_no") or ""
            coordinates.setdefault(key, set()).add((row["source_sheet"], row["source_row"]))
        choices_by_note = {key: [item for item in row_selections if
            (item["source_sheet"], item["source_row"]) in coordinates.get(key, ())] for key in keys}
        replayed = {}
        for factory, note_no, mode in selections:
            key = factory, note_no
            if key in coordinates:
                saved = _confirmed_shipment(db, user, factory, note_no, mode,
                    _request_id(expected_sha256, factory, note_no), choices_by_note[key])
                if saved is not None:
                    replayed[key] = saved
        if len(replayed) == len(keys):
            db.commit()
            return {"shipments": [replayed[factory, note] for factory, note, _ in sorted(selections)]}
        result = preview(db, user, filename, content, row_selections, _parsed_rows=rows)
        groups = {(group["factory_id"], group["delivery_note_no"]): group for group in result["groups"]}
        if any(key not in groups for key in keys):
            raise HTTPException(422, "所选送货单不在上传文件中")
        for factory, note_no, mode in sorted(selections):
            if (factory, note_no) in replayed:
                sent.append(replayed[factory, note_no])
                continue
            group = groups[(factory, note_no)]
            if group.get("manual_delivery_id"):
                if mode != "EXISTING_RECEIPT":
                    raise HTTPException(409, "此单已手工入库，只能后补原单，不能再次发货")
                supplier = portal.supplier_access(db, user, factory, "carton_supplier:edit")
                manual = manual_evidence.manual_group(db, factory, supplier.id, note_no)
                if any((row["source_sheet"], row["source_row"]) in {(item["source_sheet"], item["source_row"]) for item in row_selections} for row in group["rows"]):
                    raise HTTPException(409, "后补手工收料原单不能重新选择订单")
                sent.append(manual_evidence.attach(db, user, manual, group["rows"], group["delivery_date"],
                    {"filename": filename, "sha256": expected_sha256}))
                continue
            request_id = _request_id(expected_sha256, factory, note_no)
            selected_rows = choices_by_note[factory, note_no]
            if not group["receipt_link_ready" if mode == "EXISTING_RECEIPT" else "ready"]:
                problem = next((row["reason"] for row in group["rows"] if row["status"] == "BLOCKED"), "")
                raise HTTPException(409, f"送货单 {note_no} 无法确认：{problem or '；'.join(group['issues'])}")
            source = {"filename": filename, "sha256": expected_sha256, "row_selections": selected_rows,
                "rows": [row['source_row'] for row in group['rows']],
                "delivery_materials": {row['order_line_id']: {key: row.get(key) for key in (
                    'packaging_type', 'packaging_type_explicit', 'paper_quality', 'specification', 'source_sheet', 'source_row')}
                    for row in group['rows'] if row['order_line_id']},
                "delivery_unit_prices": {row['order_line_id']: row['unit_price']
                    for row in group['rows'] if row['order_line_id']}}
            reviewed = {(item['source_sheet'], item['source_row']) for item in selected_rows}
            if any((row['source_sheet'], row['source_row']) not in reviewed for row in group['rows']
                   if row.get('order_kind') in {'SAMPLE', 'MISC'}):
                raise HTTPException(409, '请重新预览并核对样板或杂单的当前订单版本')
            payload = ShipmentCreate(factory_id=factory, request_id=request_id, delivery_note_no=note_no,
                registration_mode=mode,
                delivery_date=date.fromisoformat(group["delivery_date"]), lines=[{
                    "order_line_id": row["order_line_id"], "issue_id": row["issue_id"],
                    "quantity": row["delivered_quantity"],
                    **({"unit_price": row["unit_price"], "free_confirmed": True} if row.get("free_confirmed") else {})
                } for row in group["rows"] if row["status"] == "READY" or mode == "EXISTING_RECEIPT"],
                unmatched_lines=[{"source_sheet": row["source_sheet"], "source_row": row["source_row"],
                    "contract_no": row["contract_no"] or "", "item_no": row["item_no"],
                    "packaging_type": row["packaging_type"], "paper_quality": row["paper_quality"],
                    "specification": row["specification"], "quantity": row["delivered_quantity"], "unit": row["unit"],
                    "unit_price": row["unit_price"]}
                    for row in group["rows"] if row["status"] == "AD_HOC_REVIEW"])
            sent.append(portal.create_shipment(db, user, payload, commit=False, source=source))
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"shipments": sent}
