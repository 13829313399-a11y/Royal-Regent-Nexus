"""Purchase commitments, versioned order status and acknowledgements."""
import hashlib
import json
import re
from collections import defaultdict
from datetime import date
from decimal import Decimal
from fastapi import HTTPException
from sqlalchemy import select
from app.models.carton_procurement import (
    CartonAuditEvent,
    CartonOrder,
    CartonOrderLine,
    CartonPurchaseOrderIssue,
)
from app.models.carton_supplier_portal import SupplierAttachment, SupplierCommitment
from app.schemas.carton_supplier_portal import (
    BatchCommitmentSave,
    CancellationAcknowledge,
    CommitmentSave,
    RushAcknowledge,
)
from app.services.carton_procurement import (
    _audit,
    _lock_receipt_factory,
    _purchase_order_issues,
    _purchase_order_pending_change,
    _purchase_order_snapshot,
    fulfilled_by_line,
    get_order_lines,
    now_text,
)

from app.services.carton_supplier_access import OPEN_STATES, VISIBLE_STATES, supplier_access
from app.services.carton_supplier_delivery_status import attachment_out, outstanding


def latest_issue(db, order, *, projection=None):
    return next((issue for issue in (projection["issues"] if projection is not None else _purchase_order_issues(db, order.id))
        if not _purchase_order_snapshot(issue).get("replenishment")), None)


def acceptance_summary(db, order, lines, *, projection=None):
    """Internal read projection of supplier confirmation for the current ordinary issue."""
    from app.services.carton_supplier_changes import response_state
    issue = next((issue for issue in projection["issues"] if not _purchase_order_snapshot(issue).get("replenishment")), None) if projection is not None else latest_issue(db, order)
    positive_ids = [line.id for line in lines if line.required_quantity > 0]
    result = dict(status="NOT_ISSUED", label="尚未发送供应商",
        issue_id=issue.id if issue else "", document_no=issue.document_no if issue else "",
        total_line_count=len(positive_ids), accepted_line_count=0, accepted_at="", delivery_differences=[])
    change_state = (projection["supplier_change_states"].get(issue.id, {}) if projection is not None and "supplier_change_states" in projection
        else response_state(db, order.factory_id, "REGULAR", issue.id)) if issue else {}
    if order.status == "CANCELLED":
        notice = cancellation_notice(db, order, issue)
        label = "未下单已取消，无需通知供应商" if not issue else "取消通知已收到" if notice and notice["acknowledged"] else "取消通知待供应商确认" if notice and notice["issued"] else "订单已取消，变更待生成"
        result.update(status="CANCELLED", label=label)
    elif not issue or order.status not in VISIBLE_STATES:
        pass
    elif _purchase_order_pending_change(order, lines, issue)[0] != "NONE":
        result.update(status="PENDING_CHANGE", label="变更待生成")
    elif change_state.get("status") == "DISPUTED":
        result.update(status="PENDING", label="供应商有异议，暂停执行")
    elif not positive_ids:
        result.update(status="NOT_REQUIRED", label="无需接单")
    else:
        commitments = [row for row in projection["commitments"] if row.factory_id == order.factory_id and row.issue_id == issue.id and row.order_line_id in positive_ids] if projection is not None else list(db.scalars(select(SupplierCommitment).where(
            SupplierCommitment.factory_id == order.factory_id,
            SupplierCommitment.issue_id == issue.id,
            SupplierCommitment.order_line_id.in_(positive_ids))).all())
        accepted = len(commitments)
        status, label = ("ACCEPTED", "供应商已接单") if accepted == len(positive_ids) else (
            ("PARTIAL", "供应商部分接单") if accepted else ("PENDING", "供应商待接单"))
        result.update(status=status, label=label, accepted_line_count=accepted,
            accepted_at=max((row.accepted_at for row in commitments), default=""))
        if not accepted and _purchase_order_snapshot(issue).get("opening_cutoff"):
            result.update(status="NOT_REQUIRED", label="期初原单，仓库可直接续收")
        papers = {line.id: line for line in lines}
        for commitment in sorted(commitments, key=lambda row: (papers[row.order_line_id].line_no, row.order_line_id)):
            try:
                days = (date.fromisoformat(commitment.promised_date) - date.fromisoformat(order.due_date)).days
            except (TypeError, ValueError):
                continue
            if days:
                result["delivery_differences"].append(dict(
                    order_line_id=commitment.order_line_id, packaging_type=papers[commitment.order_line_id].packaging_type,
                    planned_date=order.due_date, promised_date=commitment.promised_date, difference_days=days))
    return result


def acceptance_order_ids(db, orders, status):
    """Use the canonical current-issue projection before ledger counting/paging.

    Only three batched evidence reads are needed; a replenishment issue or an old
    commitment must never make the current ordinary purchase look accepted.
    """
    from collections import defaultdict
    matching_statuses = ("PENDING", "PARTIAL") if status == "AWAITING_ACCEPTANCE" else (status,)
    result = []
    for start in range(0, len(orders), 400):
        batch = orders[start:start + 400]
        identifiers = [order.id for order in batch]
        lines, issues, commitments = defaultdict(list), defaultdict(list), defaultdict(list)
        for row in db.scalars(select(CartonOrderLine).where(CartonOrderLine.order_id.in_(identifiers))):
            lines[row.order_id].append(row)
        for row in db.scalars(select(CartonPurchaseOrderIssue).where(
                CartonPurchaseOrderIssue.order_id.in_(identifiers)).order_by(CartonPurchaseOrderIssue.issue_sequence.desc())):
            issues[row.order_id].append(row)
        line_ids = [line.id for own in lines.values() for line in own]
        for row in db.scalars(select(SupplierCommitment).where(SupplierCommitment.order_line_id.in_(line_ids))):
            commitments[row.order_line_id].append(row)
        from app.services.carton_supplier_changes import response_states
        change_states = {factory: response_states(db, factory, "REGULAR", [issue.id for own in issues.values() for issue in own if issue.factory_id == factory])
            for factory in {order.factory_id for order in batch}}
        for order in batch:
            own = lines[order.id]
            projection = {"issues": issues[order.id], "commitments": [row for line in own for row in commitments[line.id]],
                "supplier_change_states": change_states[order.factory_id]}
            summary = acceptance_summary(db, order, own, projection=projection)
            if status == "LATE_PROMISE":
                if any(int(item.get("difference_days") or 0) > 0 for item in summary.get("delivery_differences", [])):
                    result.append(order.id)
            elif summary["status"] in matching_statuses:
                result.append(order.id)
    return result


def supplier_order(db, order_id, factory, supplier_id):
    order = db.scalar(select(CartonOrder).where(CartonOrder.id == order_id, CartonOrder.factory_id == factory,
        CartonOrder.supplier_id == supplier_id, CartonOrder.deleted_at.is_(None), CartonOrder.status.in_(VISIBLE_STATES)))
    if order is None or latest_issue(db, order) is None:
        raise HTTPException(404, "未找到可访问的已下单订单")
    return order


def executable(db, order, issue_id, *, allow_dispute=False, projection=None):
    from app.services.carton_print_split import guard
    guard(db, order)
    if order.deleted_at:
        raise HTTPException(409, "订单已归档删除，不能继续接单或发货")
    if order.status not in OPEN_STATES:
        raise HTTPException(409, "订单当前状态不允许接单或发货")
    issue = latest_issue(db, order, projection=projection)
    if not issue or issue.id != issue_id:
        raise HTTPException(409, "采购版本已变更，请刷新后重新确认接单")
    lines = projection["lines"] if projection is not None else get_order_lines(db, order.id)
    if _purchase_order_pending_change(order, lines, issue)[0] != "NONE":
        raise HTTPException(409, "订单存在未生成变更，旧承诺暂停执行，请等待内部生成后重新接单")
    from app.services.carton_supplier_changes import response_state
    if not allow_dispute and (projection["supplier_change_states"][issue.id] if projection is not None
                              else response_state(db, order.factory_id, "REGULAR", issue.id))["status"] == "DISPUTED":
        raise HTTPException(409, "供应商已提出异议，请在变更待办核对整单后重新同意")
    return issue


def _snapshot_line_no(value, order_no):
    if isinstance(value, int) and not isinstance(value, bool):
        number = value
    elif isinstance(value, str) and re.fullmatch(r"[0-9]+", value.strip()):
        number = int(value.strip())
    else:
        raise HTTPException(409, f"订单 {order_no} 的采购快照纸品行号无效，请核对原始采购记录")
    if number <= 0:
        raise HTTPException(409, f"订单 {order_no} 的采购快照纸品行号必须为正整数，请核对原始采购记录")
    return number


def order_out(db, order, *, internal=False, projection=None):
    issue = latest_issue(db, order, projection=projection)
    if not issue and not internal:
        return None
    current_lines = projection["lines"] if projection is not None else get_order_lines(db, order.id)
    snapshot = _purchase_order_snapshot(issue) if issue else _purchase_order_pending_change(order, current_lines, None)[3]
    header = snapshot.get("order", {})
    ids = [line.id for line in current_lines]
    fulfilled = projection["fulfilled"] if projection is not None else fulfilled_by_line(db, ids)
    shipped = projection["outstanding"] if projection is not None else outstanding(db, ids)
    from app.services import carton_replenishment_supplier as replacement
    from app.services.carton_replenishment_receipts import legacy_review_lines
    blocked = projection["legacy_review"] if projection is not None else legacy_review_lines(db, order.factory_id, ids)
    changed = _purchase_order_pending_change(order, current_lines, issue)[0] != "NONE"
    result = {key: header.get(key, "") for key in ("order_no", "customer_name", "contract_no", "customer_po", "item_no", "product_name")}
    result.update(id=order.id, order_kind=order.order_kind, status=order.status, revision=order.revision,
        **({"opening_cutoff": snapshot["opening_cutoff"]} if snapshot.get("opening_cutoff") else {}),
        issue_id=issue.id if issue else "", document_no=issue.document_no if issue else "尚未生成",
        order_date=header.get("order_date") or order.order_date,
        planned_date=snapshot.get("after_due_date", ""), awaiting_issue=changed, lines=[],
        rush=bool(order.rush), rush_reason=order.rush_reason,
        rush_at=order.rush_at, rush_acknowledged=bool(order.rush and order.rush_ack_at),
        rush_ack_at=order.rush_ack_at, rush_version=rush_version(db, order, projection=projection))
    from app.services.carton_material_correction import records, blocked_lines
    result["material_corrections"] = projection["corrections"] if projection is not None else records(db, order.factory_id, order.id)
    material_holds = {row["order_line_id"] for row in projection["corrections"] if row["status"] in {"PENDING", "RETURNED"}} if projection is not None else blocked_lines(db, order.factory_id, ids)
    result["cancellation_notice"] = cancellation_notice(db, order, issue, projection=projection)
    from app.services.carton_supplier_changes import response_state
    disputed = bool(issue and (projection["supplier_change_states"][issue.id] if projection is not None else response_state(db, order.factory_id, "REGULAR", issue.id))["status"] == "DISPUTED")
    if internal:
        from app.services.carton_order_split import plans
        result["customer_code"] = order.customer_code
        result["split_records"] = projection["split_records"] if projection is not None else plans(db, order.factory_id, order.id)
    from app.services.carton_print_split import order_info as print_info, held as print_held
    result["print_split"] = print_info(db, order)
    from app.services.carton_order_division import order_info as division_info
    result["order_split"] = division_info(db, order)
    from app.services.carton_order_split_trace import schedule_split_sources
    result["schedule_split_source"] = projection["schedule_source"] if projection is not None else schedule_split_sources(db, [order]).get(order.id)
    print_hold = bool(print_held(db, order))
    from app.services.carton_order_split import live_plans
    legacy_hold = any(row["status"] != "CANCELLED" for row in projection["split_records"]) if projection is not None else bool(live_plans(db, order.factory_id, order.id))
    commitments = {row.order_line_id: row for row in projection["commitments"]} if projection is not None else {}
    for item in snapshot.get("lines", []):
        line_id = str(item["id"])
        required = Decimal(str(item["after_required_quantity"]))
        commitment = commitments.get(line_id) if projection is not None else db.get(SupplierCommitment, line_id)
        accepted = bool(issue and commitment and commitment.issue_id == issue.id and not changed and not disputed)
        line = {key: item.get(key, "") for key in ("id", "line_no", "packaging_type", "paper_quality", "specification", "dimension_unit", "unit", "process_note")}
        if order.order_kind != "REGULAR":
            line["item_no"] = item.get("item_no") or snapshot["order"].get("item_no") or ""
        line_no = _snapshot_line_no(item.get("line_no"), order.order_no)
        line.update(line_no=line_no, child_no=f"{order.order_no}/{line_no:02d}", required_quantity=str(required),
            received_quantity=str(fulfilled.get(line_id, 0)), in_transit_quantity=str(shipped.get(line_id, 0)),
            remaining_to_ship=str(replacement.ordinary_capacity(db, order, line_id, projection=projection)),
            shipping_blocked_reason="旧拆分记录待转为独立订单，请联系仓库先处理拆单" if legacy_hold else "印刷拆单待回应，请先处理拆单变更待办" if print_hold else "供应商有异议，暂停执行，请沿变更待办核实" if disputed else "纸品资料更正待双方确认，暂停发货和正式入库" if line_id in material_holds else "此纸品有补单待核对，请联系内部仓库按原补单流程处理" if line_id in blocked else "",
            accepted=accepted, commitment_revision=commitment.revision if commitment else 0,
            promised_date=commitment.promised_date if commitment else "")
        if internal:
            line.update(unit_price=item.get("unit_price", "0"), currency=item.get("currency", "CNY"))
        result["lines"].append(line)
    result["replenishment_sources"] = replacement.sources(db, order, projection=projection)
    result["attachments"] = [attachment_out(row) for row in (projection["attachments"] if projection is not None else db.scalars(select(SupplierAttachment).where(
        SupplierAttachment.order_id == order.id, SupplierAttachment.factory_id == order.factory_id).order_by(SupplierAttachment.created_at.desc())).all())]
    return result


def cancellation_notice(db, order, issue=None, *, projection=None):
    if order.status != "CANCELLED":
        return None
    issue = issue or latest_issue(db, order, projection=projection)
    if not issue:
        return None
    issued = bool(issue and _purchase_order_snapshot(issue).get("cancellation"))
    if issued and projection is not None:
        event = projection["order_events"].get((order.id, "SUPPLIER_CANCELLATION_ACKNOWLEDGED"))
    else:
        event = db.scalar(select(CartonAuditEvent).where(
            CartonAuditEvent.factory_id == order.factory_id, CartonAuditEvent.entity_type == "carton_order",
            CartonAuditEvent.entity_id == order.id, CartonAuditEvent.event_type == "SUPPLIER_CANCELLATION_ACKNOWLEDGED")
            .order_by(CartonAuditEvent.sequence.desc()).limit(1)) if issued else None
    saved = json.loads(event.detail_json) if event else {}
    acknowledged = bool(event and saved.get("issue_id") == issue.id
                        and (saved.get("order_revision") == order.revision or (
                            order.deleted_at and saved.get("order_revision") == issue.source_order_revision)))
    return {"issue_id": issue.id if issued else "", "order_revision": order.revision,
            "issued": issued, "acknowledged": acknowledged,
            "acknowledged_at": event.created_at if acknowledged else ""}


def acknowledge_cancellation(db, user, order_id, payload: CancellationAcknowledge, *, commit=True):
    _lock_receipt_factory(db, payload.factory_id)
    supplier = supplier_access(db, user, payload.factory_id, "carton_supplier:approve")
    order = supplier_order(db, order_id, payload.factory_id, supplier.id)
    issue = latest_issue(db, order)
    if order.status != "CANCELLED" or not issue or not _purchase_order_snapshot(issue).get("cancellation"):
        raise HTTPException(409, "订单尚无当前取消变更单，请刷新并核对")
    if (issue.id != payload.issue_id or order.revision != payload.expected_order_revision
            or issue.source_order_revision != order.revision):
        raise HTTPException(409, "取消通知版本已变更，请刷新后确认")
    if not cancellation_notice(db, order, issue)["acknowledged"]:
        _audit(db, user, payload.factory_id, "SUPPLIER_CANCELLATION_ACKNOWLEDGED", "carton_order", order.id,
               {"issue_id": issue.id, "order_revision": order.revision, "document_no": issue.document_no})
    db.commit() if commit else db.flush()
    return order_out(db, order)


def rush_version(db, order, *, projection=None):
    """Bind acknowledgement to immutable marking evidence, including same-second re-marks."""
    if not order.rush:
        return ""
    if projection is not None:
        event = projection["order_events"].get((order.id, "ORDER_RUSH_MARKED"))
        marked = event.id if event else None
    else:
        marked = db.scalar(select(CartonAuditEvent.id).where(
            CartonAuditEvent.factory_id == order.factory_id,
            CartonAuditEvent.entity_type == "carton_order", CartonAuditEvent.entity_id == order.id,
            CartonAuditEvent.event_type == "ORDER_RUSH_MARKED",
        ).order_by(CartonAuditEvent.sequence.desc()).limit(1))
    return hashlib.sha256(json.dumps([order.factory_id, order.id, marked, order.rush_at,
        order.rush_reason, order.rush_by], ensure_ascii=False).encode()).hexdigest()


def acknowledge_rush(db, user, order_id, payload: RushAcknowledge, *, commit=True):
    _lock_receipt_factory(db, payload.factory_id)
    supplier = supplier_access(db, user, payload.factory_id, "carton_supplier:approve")
    order = supplier_order(db, order_id, payload.factory_id, supplier.id)
    if not order.rush:
        raise HTTPException(409, "该订单当前不是急单，请刷新核对")
    version = rush_version(db, order)
    if payload.expected_rush_version != version:
        raise HTTPException(409, "急单要求已变化，请刷新重看本次急单原因后再确认收到")
    if not order.rush_ack_at:
        order.rush_ack_at = now_text()
        order.rush_ack_by = user.id
        _audit(db, user, payload.factory_id, "SUPPLIER_RUSH_ACKNOWLEDGED", "carton_order", order.id,
               {"rush_at": order.rush_at, "rush_reason": order.rush_reason, "rush_version": version})
    db.commit() if commit else db.flush()
    return order_out(db, order)


def accept_line(db, user, line_id, payload: CommitmentSave):
    result = accept_lines(db, user, BatchCommitmentSave(factory_id=payload.factory_id, lines=[{
        "order_line_id": line_id, "issue_id": payload.issue_id,
        "expected_revision": payload.expected_revision, "promised_date": payload.promised_date,
    }]))
    return order_out(db, db.get(CartonOrder, result[0]))


def accept_lines(db, user, payload: BatchCommitmentSave, *, commit=True, resolve_dispute=False):
    _lock_receipt_factory(db, payload.factory_id)
    supplier = supplier_access(db, user, payload.factory_id, "carton_supplier:approve")
    validated, replacement_lines = [], []
    from app.services import carton_replenishment_supplier as replacement
    for item in payload.lines:
        line = db.get(CartonOrderLine, item.order_line_id)
        if not line or line.factory_id != payload.factory_id:
            raise HTTPException(404, "未找到纸品子单")
        order = supplier_order(db, line.order_id, payload.factory_id, supplier.id)
        issue = db.get(CartonPurchaseOrderIssue, item.issue_id)
        if issue and _purchase_order_snapshot(issue).get("replenishment"):
            replacement.validate_issue(db, order, item.issue_id, allow_dispute=resolve_dispute)
            paper = next((paper for source in replacement.sources(db, order) if source["issue_id"] == item.issue_id
                for paper in source["lines"] if paper["id"] == line.id), None)
            previous = replacement.commitment(db, payload.factory_id, item.issue_id, line.id)
            if paper is None or previous.get("revision", 0) != item.expected_revision:
                raise HTTPException(409, "补单纸品或接单版本已变化，请刷新")
            replacement_lines.append((item, order, previous))
            continue
        executable(db, order, item.issue_id, allow_dispute=resolve_dispute)
        if line.required_quantity <= 0:
            raise HTTPException(409, f"纸品 {order.order_no}/{line.line_no} 需求已取消")
        row = db.get(SupplierCommitment, line.id)
        if (row.revision if row else 0) != item.expected_revision:
            raise HTTPException(409, f"纸品 {order.order_no}/{line.line_no} 接单版本已变更，请刷新")
        validated.append((item, line, order, row))
    whole_versions = {}
    for item, line, order, row in validated:
        if order.order_kind != "REGULAR":
            whole_versions.setdefault((order.id, item.issue_id), []).append(item)
    for (order_id, issue_id), items in whole_versions.items():
        required = {line.id for line in get_order_lines(db, order_id) if line.required_quantity > 0}
        if {item.order_line_id for item in items} != required or len({item.promised_date for item in items}) != 1:
            raise HTTPException(422, "样板或杂单须整版一次确认全部有效纸品，并使用同一承诺交期")
    whole_replacements = defaultdict(list)
    for item, order, _previous in replacement_lines:
        if order.order_kind != "REGULAR":
            whole_replacements[(order.id, item.issue_id)].append(item)
    for (order_id, issue_id), items in whole_replacements.items():
        order = db.get(CartonOrder, order_id)
        required = {paper["id"] for source in replacement.sources(db, order) if source["issue_id"] == issue_id
                    for paper in source["lines"] if Decimal(str(paper["required_quantity"])) > 0}
        if {item.order_line_id for item in items} != required or len({item.promised_date for item in items}) != 1:
            raise HTTPException(422, "样板或杂单补单须整版确认，并使用同一承诺交期")
    order_ids = []
    for item, line, order, row in validated:
        if not row:
            row = SupplierCommitment(order_line_id=line.id, factory_id=payload.factory_id, revision=0)
            db.add(row)
        previous_date = row.promised_date
        previous_issue_id = row.issue_id
        row.issue_id = item.issue_id; row.promised_date = item.promised_date.isoformat(); row.revision += 1
        row.accepted_by = user.id; row.accepted_at = now_text()
        _audit(db, user, payload.factory_id, "SUPPLIER_PAPER_ACCEPTED", "carton_order", order.id,
            {"line_id": line.id, "issue_id": row.issue_id, "promised_date": row.promised_date, "revision": row.revision, "previous_promised_date": previous_date,
             "previous_issue_id": previous_issue_id, "promise_updated": bool(previous_issue_id == row.issue_id and previous_date)})
        if order.id not in order_ids:
            order_ids.append(order.id)
    for item, order, previous in replacement_lines:
        _audit(db, user, payload.factory_id, replacement.EVENT, "carton_purchase_order_issue", item.issue_id,
            {"line_id": item.order_line_id, "issue_id": item.issue_id, "promised_date": item.promised_date.isoformat(),
             "revision": previous.get("revision", 0) + 1, "previous_promised_date": previous.get("promised_date", "")})
        if order.id not in order_ids: order_ids.append(order.id)
    db.commit() if commit else db.flush()
    return order_ids
