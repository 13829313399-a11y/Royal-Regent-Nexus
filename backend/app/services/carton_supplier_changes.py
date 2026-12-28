"""Durable supplier work derived from immutable procurement versions and audit receipts.

No GET writes, notification delivery assumptions, or inventory/price side effects.
"""
import hashlib
import json
from collections import defaultdict
from copy import deepcopy
from datetime import date
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func, select

from app.models.carton_procurement import CartonAuditEvent, CartonOrder, CartonPurchaseOrderIssue
from app.models.carton_special_requests import SpecialRequest, SpecialVersion
from app.schemas.carton_supplier_portal import BatchCommitmentSave, CancellationAcknowledge
from app.services import carton_procurement as core, carton_supplier_portal as portal
from app.services.carton_replenishment import CANCELLED_EVENT
from app.services.carton_supplier_read_inputs import batches, order_inputs


def response_state(db, factory, source_kind, source_id):
    return response_states(db, factory, source_kind, [source_id])[source_id]


def _pending_response():
    return {"status": "PENDING", "reason": "", "promised_date": "", "read": False, "responded_at": "",
            "responded_by": "", "acceptance_id": "", "read_at": "", "history": []}


def response_states(db, factory, source_kind, source_ids):
    result = {identifier: _pending_response() for identifier in source_ids}
    if not result:
        return result
    events = db.scalars(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == factory,
        CartonAuditEvent.entity_type == "carton_supplier_change", CartonAuditEvent.entity_id.in_(source_ids),
        CartonAuditEvent.event_type.in_(["SUPPLIER_CHANGE_READ", "SUPPLIER_CHANGE_RESPONSE"]))
        .order_by(CartonAuditEvent.sequence)).all()
    for event in events:
        saved = json.loads(event.detail_json)
        if saved.get("source_kind") != source_kind:
            continue
        state = result[event.entity_id]
        state["history"].append({"status": "READ" if event.event_type == "SUPPLIER_CHANGE_READ" else saved["status"],
            "reason": saved.get("reason", ""), "promised_date": saved.get("promised_date", ""),
            "actor_name": event.actor_name, "created_at": event.created_at})
        if event.event_type == "SUPPLIER_CHANGE_READ":
            state.update(read=True, read_at=event.created_at)
        else:
            state.update(status=saved["status"], reason=saved.get("reason", ""),
                promised_date=saved.get("promised_date", ""), responded_at=event.created_at,
                responded_by=event.actor_name, acceptance_id=event.id if saved["status"] == "ACCEPTED" else "")
    return result


def record_response(db, user, factory, source_kind, source_id, status, *, reason="", promised_date=""):
    return core._audit(db, user, factory, "SUPPLIER_CHANGE_RESPONSE", "carton_supplier_change", source_id,
        {"source_kind": source_kind, "status": status, "reason": reason, "promised_date": promised_date})


def special_confirmations(db, factory, rows):
    """Resolve current responses and any legacy quote evidence for a batch of requests."""
    version_ids = {row.current_version_id for row in rows if row.current_version_id}
    owners = {}
    if version_ids:
        owners = dict(db.execute(select(SpecialVersion.id, SpecialVersion.request_id).where(
            SpecialVersion.factory_id == factory, SpecialVersion.id.in_(version_ids),
            SpecialVersion.request_id.in_([row.id for row in rows]))).all())
    states = response_states(db, factory, "SPECIAL", list(owners))
    result, legacy = {}, []
    for row in rows:
        valid_version = row.current_version_id and owners.get(row.current_version_id) == row.id
        state = dict(states[row.current_version_id]) if valid_version else _pending_response()
        state["version_id"] = row.current_version_id if valid_version else ""
        result[row.id] = state
        if row.status != "CANCELLED" and (row.origin == "SUPPLIER_EXTRA" or row.kind == "SUPPLIER_GIFT"):
            state.update(status="SUPPLIER_ORIGIN", acceptance_id="")
        elif (valid_version or not row.current_version_id) and state["status"] == "PENDING" and row.quote_version_id:
            legacy.append(row)
    if not legacy:
        return result
    quotes = {v.id: v for v in db.scalars(select(SpecialVersion).where(
        SpecialVersion.factory_id == factory, SpecialVersion.action == "QUOTE",
        SpecialVersion.id.in_([row.quote_version_id for row in legacy])))}
    latest = select(SpecialVersion.request_id, func.max(SpecialVersion.revision).label("revision")).where(
        SpecialVersion.factory_id == factory, SpecialVersion.request_id.in_([row.id for row in legacy]),
        SpecialVersion.action.in_(["SEND", "ADJUSTED", "MATERIAL_CHANGED", "CANCEL"])
    ).group_by(SpecialVersion.request_id).subquery()
    requirements = {v.request_id: v for v in db.scalars(select(SpecialVersion).join(latest,
        (SpecialVersion.request_id == latest.c.request_id) & (SpecialVersion.revision == latest.c.revision)
    ).where(SpecialVersion.factory_id == factory))}
    for row in legacy:
        quote, requirement = quotes.get(row.quote_version_id), requirements.get(row.id)
        if not quote or quote.request_id != row.id:
            continue
        if requirement and (quote.revision <= requirement.revision or
                            json.loads(requirement.snapshot_json).get("supplier_document_after_acceptance")):
            continue
        result[row.id].update(status="ACCEPTED", promised_date=row.promised_date,
            responded_by=quote.actor_name, responded_at=quote.created_at, acceptance_id=quote.id)
    return result


def special_confirmation(db, row):
    return special_confirmations(db, row.factory_id, [row])[row.id]


def _special_deleted(db, row):
    return bool(db.scalar(select(SpecialVersion.id).where(SpecialVersion.factory_id == row.factory_id,
        SpecialVersion.request_id == row.id, SpecialVersion.action == "DELETED").limit(1)))


def _replacement_stop(db, factory, issue_id, projection=None):
    if projection is not None and "replacement_stops" in projection:
        return projection["replacement_stops"].get(issue_id)
    return db.scalar(select(CartonAuditEvent).where(
        CartonAuditEvent.factory_id == factory, CartonAuditEvent.event_type == CANCELLED_EVENT,
        CartonAuditEvent.entity_type == "carton_purchase_order_issue", CartonAuditEvent.entity_id == issue_id))


def _source(db, user, factory, kind, identifier, *, internal=False, authorized_vendor=None, projection=None):
    from app.services import carton_special_requests as special
    if authorized_vendor is not None:
        # Only workspace supplies its already-authorized vendor within this read.
        vendor = authorized_vendor
        if vendor.factory_id != factory:
            raise ValueError("Supplier source factory mismatch")
    elif internal:
        portal.internal_permission(user, factory, "carton_procurement:read")
        vendor = portal.fixed_supplier(db, factory)
    else:
        vendor = portal.supplier_access(db, user, factory)
    if kind == "SPECIAL":
        version = db.get(SpecialVersion, identifier)
        row = db.get(SpecialRequest, version.request_id) if version and version.factory_id == factory else None
        if (not row or row.factory_id != factory or row.supplier_id != vendor.id
                or row.status == "SUBMITTED" or not special.is_published(db, row)
                or row.current_version_id != identifier or _special_deleted(db, row)):
            raise HTTPException(409, "特殊订单版本已变化或已归档，请刷新变更待办")
        if internal:
            special.access(db, user, factory, row.id)
        return row, version
    issue = db.get(CartonPurchaseOrderIssue, identifier)
    if not issue and kind == "REPLENISHMENT":
        # A stop is a distinct publication. Resolve its original issue before
        # applying the same factory, supplier, order and customer checks.
        original = db.scalar(select(CartonAuditEvent.entity_id).where(
            CartonAuditEvent.id == identifier, CartonAuditEvent.factory_id == factory,
            CartonAuditEvent.entity_type == "carton_purchase_order_issue",
            CartonAuditEvent.event_type == CANCELLED_EVENT))
        issue = db.get(CartonPurchaseOrderIssue, original) if original else None
    row = db.get(CartonOrder, issue.order_id) if issue and issue.factory_id == factory else None
    if (not row or row.factory_id != factory or row.supplier_id != vendor.id or row.deleted_at
            or row.status not in portal.VISIBLE_STATES):
        raise HTTPException(404, "未找到可访问的采购版本")
    snapshot = core._purchase_order_snapshot(issue)
    if bool(snapshot.get("replenishment")) != (kind == "REPLENISHMENT"):
        raise HTTPException(409, "采购版本类型不一致")
    current = portal.latest_issue(db, row, projection=projection) if kind == "REGULAR" else None
    if kind == "REGULAR" and (not current or current.id != identifier):
        raise HTTPException(409, "采购版本已更新，请刷新后核对最新版本")
    if internal:
        core.ensure_customer_operation(db, user, factory, row.customer_code)
    return row, issue


def _publication_events(db, factory, entity_type, identifiers):
    return db.scalars(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == factory,
        CartonAuditEvent.entity_id.in_(identifiers),
        CartonAuditEvent.entity_type == entity_type,
        CartonAuditEvent.event_type.in_(["SUPPLIER_PAPER_ACCEPTED", "SUPPLIER_CANCELLATION_ACKNOWLEDGED",
                                        "SUPPLIER_REPLENISHMENT_ACCEPTED", CANCELLED_EVENT]))
        .order_by(CartonAuditEvent.sequence))


def _publication_history(db, row, current, kind, *, projection=None):
    """Superseded publication is not evidence that either party agreed to it."""
    if kind == "SPECIAL":
        versions = list(db.scalars(select(SpecialVersion).where(SpecialVersion.factory_id == row.factory_id,
            SpecialVersion.request_id == row.id, SpecialVersion.revision <= current.revision,
            SpecialVersion.action.in_(["SEND", "ADJUSTED", "MATERIAL_CHANGED", "CANCEL", "QUOTE", "APPROVE"]))
            .order_by(SpecialVersion.revision)))
        first_send = next((version.revision for version in versions if version.action == "SEND"), None)
        versions = [version for version in versions if first_send is not None and version.revision >= first_send]
        states = response_states(db, row.factory_id, kind, [version.id for version in versions])
        result, last_quote, requires_acceptance = [], None, False
        for version in versions:
            frozen = json.loads(version.snapshot_json)
            state = states[version.id]
            if version.action in {"SEND", "ADJUSTED", "MATERIAL_CHANGED", "CANCEL"}:
                last_quote = None
                requires_acceptance = bool(frozen.get("supplier_document_after_acceptance"))
            if version.action == "QUOTE":
                last_quote = version
            if state["status"] == "PENDING" and last_quote and not requires_acceptance and version.action in {"QUOTE", "APPROVE"}:
                state.update(status="ACCEPTED", responded_by=last_quote.actor_name, responded_at=last_quote.created_at)
            result.append({"source_id": version.id, "document_no": f"{row.request_no} / 版本 {version.revision}",
                "created_at": version.created_at, "action": version.action, "status": state["status"],
                "read": state["read"], "responded_by": state["responded_by"], "responded_at": state["responded_at"],
                "response_history": state["history"],
                "planned_date": frozen.get("required_date", ""), "reason": state["reason"],
                "superseded": version.id != current.id,
                "lines": [{"id": paper["id"], "packaging_type": paper.get("packaging_type", ""),
                    "paper_quality": paper.get("paper_quality", ""), "specification": paper.get("specification", ""),
                    "unit": paper.get("unit", ""), "quantity": "0" if frozen.get("status") == "CANCELLED" else str(paper.get("quantity", "0"))}
                    for paper in frozen.get("lines", [])]})
        return result
    versions = [issue for issue in reversed(projection["issues"] if projection is not None else core._purchase_order_issues(db, row.id))
        if issue.issue_sequence <= current.issue_sequence
        and bool(core._purchase_order_snapshot(issue).get("replenishment")) == (kind == "REPLENISHMENT")
        and (kind != "REPLENISHMENT" or issue.id == current.id)]
    states = {version.id: deepcopy(projection["replacement_states" if kind == "REPLENISHMENT" else "supplier_change_states"][version.id]) for version in versions} if projection is not None else response_states(db, row.factory_id, kind, [version.id for version in versions])
    accepted, cancel_acks, last_at = {}, set(), {}
    identifiers = [version.id for version in versions] if kind == "REPLENISHMENT" else [row.id]
    entity_type = "carton_purchase_order_issue" if kind == "REPLENISHMENT" else "carton_order"
    if projection is not None and "publication_events" in projection:
        by_entity = projection["publication_events"]
        events = sorted((event for identifier in identifiers for event in by_entity.get((entity_type, identifier), ())),
                        key=lambda event: event.sequence)
    else:
        events = _publication_events(db, row.factory_id, entity_type, identifiers)
    for event in events:
        saved = json.loads(event.detail_json)
        identifier = saved.get("issue_id")
        if event.event_type == "SUPPLIER_CANCELLATION_ACKNOWLEDGED":
            cancel_acks.add(identifier)
        elif saved.get("line_id"):
            accepted.setdefault(identifier, set()).add(saved["line_id"])
            last_at[identifier] = (event.actor_name, event.created_at)
    result = []
    for version in versions:
        frozen = core._purchase_order_snapshot(version)
        state = states[version.id]
        papers = frozen.get("lines", [])
        positive = {str(paper["id"]) for paper in papers if Decimal(str(paper.get("required_quantity_delta" if kind == "REPLENISHMENT" else "after_required_quantity", "0"))) > 0}
        if frozen.get("cancellation") and version.id in cancel_acks:
            state["status"] = "CANCEL_ACKNOWLEDGED"
        elif state["status"] == "PENDING" and positive and positive <= accepted.get(version.id, set()):
            state.update(status="ACCEPTED", responded_by=last_at[version.id][0], responded_at=last_at[version.id][1])
        elif state["status"] == "PENDING" and positive & accepted.get(version.id, set()):
            state.update(status="PARTIAL", responded_by=last_at[version.id][0], responded_at=last_at[version.id][1])
        result.append({"source_id": version.id, "document_no": version.document_no, "created_at": version.generated_at,
            "action": version.document_type, "status": state["status"], "read": state["read"],
            "responded_by": state["responded_by"], "responded_at": state["responded_at"], "reason": state["reason"],
            "response_history": state["history"],
            "planned_date": frozen.get("after_due_date", ""), "superseded": version.id != current.id,
            "lines": [{"id": paper["id"], "packaging_type": paper.get("packaging_type", ""),
                "paper_quality": paper.get("paper_quality", ""), "specification": paper.get("specification", ""),
                "unit": paper.get("unit", ""), "quantity": str(paper.get("required_quantity_delta", "0") if kind == "REPLENISHMENT" else paper.get("after_required_quantity", "0"))}
                for paper in papers]})
    return result


def _previous_paper_material(paper):
    return {key: paper.get(key, "") for key in ("packaging_type", "paper_quality", "specification", "dimension_unit", "item_no", "unit")}


def _task(db, user, row, version, kind, *, internal=False, projection=None):
    stop = _replacement_stop(db, row.factory_id, version.id, projection) if kind == "REPLENISHMENT" else None
    identifier = stop.id if stop else version.id
    if kind == "SPECIAL":
        state = special_confirmation(db, row)
    elif projection is None or (stop and "stop_states" not in projection):
        state = response_state(db, row.factory_id, kind, identifier)
    else:
        key = "stop_states" if stop else "replacement_states" if kind == "REPLENISHMENT" else "supplier_change_states"
        state = deepcopy(projection[key][identifier])
    cancelled = bool(stop) or (row.status == "CANCELLED" and kind != "REPLENISHMENT")
    if kind == "SPECIAL":
        after = json.loads(version.snapshot_json)
        previous = db.scalar(select(SpecialVersion).where(SpecialVersion.request_id == row.id,
            SpecialVersion.factory_id == row.factory_id, SpecialVersion.revision < version.revision,
            SpecialVersion.action.in_(["SEND", "ADJUSTED", "MATERIAL_CHANGED", "CANCEL", "QUOTE", "APPROVE"]))
            .order_by(SpecialVersion.revision.desc()).limit(1))
        before = json.loads(previous.snapshot_json) if previous else {}
        old_lines = {str(item["id"]): item for item in before.get("lines", [])}
        papers = [{**item, "before_quantity": str(old_lines.get(str(item["id"]), {}).get("quantity", "0")),
            "quantity": "0" if cancelled else str(item["quantity"]),
            "before_material": _previous_paper_material(old_lines.get(str(item["id"]), {}))}
            for item in after.get("lines", [])]
        current_ids = {str(item["id"]) for item in after.get("lines", [])}
        papers.extend({**item, "before_quantity": str(item["quantity"]), "quantity": "0", "removed": True,
            "before_material": _previous_paper_material(item)}
            for identifier, item in old_lines.items() if identifier not in current_ids)
        number, plan, created = row.request_no, row.required_date, version.created_at
        order_identity = after
        item_nos = list(dict.fromkeys(paper["item_no"] for paper in after.get("lines", []) if paper.get("item_no")))
        publication_version = version.revision
        before_date = before.get("required_date", "")
        before_manifest, after_manifest = before.get("material_manifest", []), after.get("material_manifest", [])
        customer_date, before_customer_date = "", ""
    else:
        after = core._purchase_order_snapshot(version)
        order_identity = after.get("order") or {}
        item_nos = [order_identity["item_no"]] if order_identity.get("item_no") else []
        if row.order_kind != "REGULAR":
            item_nos = list(dict.fromkeys([*item_nos, *(line["item_no"] for line in after.get("lines", []) if line.get("item_no"))]))
        publication_version = version.issue_sequence
        previous = next((issue for issue in projection["issues"] if issue.issue_sequence < version.issue_sequence), None) if projection is not None else db.scalar(select(CartonPurchaseOrderIssue).where(CartonPurchaseOrderIssue.order_id == row.id,
            CartonPurchaseOrderIssue.factory_id == row.factory_id,
            CartonPurchaseOrderIssue.issue_sequence < version.issue_sequence)
            .order_by(CartonPurchaseOrderIssue.issue_sequence.desc()).limit(1))
        old_lines = {str(item["id"]): item for item in core._purchase_order_snapshot(previous).get("lines", [])}
        papers = [{**item, "order_line_id": item["id"], "before_quantity": str(item.get("before_required_quantity", "0")),
            "quantity": str(item.get("required_quantity_delta", "0") if kind == "REPLENISHMENT" else item.get("after_required_quantity", "0")),
            "before_material": _previous_paper_material(old_lines.get(str(item["id"]), {}))}
            for item in after.get("lines", [])]
        number, plan, created = version.document_no, str(after.get("after_due_date", "")), version.generated_at
        before_date = str(after.get("before_due_date", ""))
        before_manifest, after_manifest = [], []
        customer_date = str(after.get("order", {}).get("customer_due_date") or "")
        before_customer_date = str(core._purchase_order_snapshot(previous).get("order", {}).get("customer_due_date") or "")
        if kind == "REGULAR":
            accepted = portal.acceptance_summary(db, row, projection["lines"] if projection is not None else core.get_order_lines(db, row.id), projection=projection)
            if cancelled:
                notice = portal.cancellation_notice(db, row, version)
                if notice and notice["acknowledged"]:
                    state["status"] = "CANCEL_ACKNOWLEDGED"
            elif accepted["status"] == "PENDING_CHANGE":
                state["status"] = "PENDING_ISSUE"
            elif state["status"] != "DISPUTED" and accepted["status"] == "ACCEPTED":
                state["status"] = "ACCEPTED"
            elif state["status"] != "DISPUTED" and accepted["status"] == "PARTIAL":
                state["status"] = "PARTIAL"
        elif stop:
            before_date, plan, created = plan, "", stop.created_at
            before_customer_date, customer_date = customer_date, ""
            papers = [{**_previous_paper_material(item), "id": item["id"], "order_line_id": item["id"],
                       "process_note": item.get("process_note") or "", "before_material": _previous_paper_material(item),
                       "before_quantity": str(item["required_quantity_delta"]), "quantity": "0",
                       "required_quantity": "0", "remaining_to_ship": "0"}
                      for item in after.get("lines", []) if Decimal(str(item.get("required_quantity_delta", 0))) > 0]
        else:
            from app.services import carton_replenishment_supplier as replacements
            source = next((item for item in replacements.sources(db, row) if item["issue_id"] == version.id), None)
            if source and state["status"] != "DISPUTED" and all(paper["accepted"] for paper in source["lines"]):
                state["status"] = "ACCEPTED"
            if source:
                papers = [{**item, "before_quantity": "0", "quantity": str(item["required_quantity"])} for item in source["lines"]]
    if kind == "REPLENISHMENT" and not stop and row.status == "CANCELLED":
        state["status"] = "CLOSED_BY_CANCELLATION"
    closed_without_acceptance = row.status == "COMPLETED" and kind != "REPLENISHMENT"
    if kind == "REPLENISHMENT" and not stop and row.status == "COMPLETED":
        closed_without_acceptance = bool(papers) and all(Decimal(str(paper.get("remaining_to_ship", "0"))) <= 0 for paper in papers)
    if closed_without_acceptance and state["status"] not in {"ACCEPTED", "CANCEL_ACKNOWLEDGED"}:
        state["status"] = "CLOSED_WITHOUT_ACCEPTANCE"
    live = kind != "SPECIAL"
    pending = live and state["status"] not in {"ACCEPTED", "CANCEL_ACKNOWLEDGED", "SUPPLIER_ORIGIN", "CLOSED_WITHOUT_ACCEPTANCE", "CLOSED_BY_CANCELLATION"}
    try:
        age_days = (date.fromisoformat(core.now_text()[:10]) - date.fromisoformat(created[:10])).days
    except ValueError:
        age_days = 0
    history = _publication_history(db, row, version, kind, projection=projection)
    reason = str(after.get("change_reason") or after.get("reason") or "")
    if stop:
        reason = str(json.loads(stop.detail_json).get("reason") or "")
        for entry in history:
            entry["superseded"] = True
        history.append({"source_id": stop.id, "document_no": number + " · 停止供应", "created_at": created,
                        "action": "CANCEL", "status": state["status"], "read": state["read"],
                        "responded_by": state["responded_by"], "responded_at": state["responded_at"],
                        "reason": state["reason"], "response_history": state["history"],
                        "planned_date": "", "superseded": False, "lines": papers})
    return {"source_kind": kind, "order_kind": row.kind if kind == "SPECIAL" else row.order_kind,
        "source_id": identifier, "factory_id": row.factory_id,
        **({"replenishment_issue_id": version.id} if stop else {}),
        "order_id": row.id, "order_no": row.request_no if kind == "SPECIAL" else row.order_no,
        "document_no": number, "expected_revision": row.revision, "status": state["status"],
        "publication_version": publication_version, "customer_name": order_identity.get("customer_name") or "",
        "contract_no": order_identity.get("contract_no") or "", "customer_po": order_identity.get("customer_po") or "",
        "item_nos": item_nos,
        "is_cancellation": cancelled, "read": state["read"], "read_at": state["read_at"],
        "reason": state["reason"], "responded_by": state["responded_by"], "responded_at": state["responded_at"],
        "promised_date": state["promised_date"], "planned_date": plan, "before_date": before_date,
        **({"acceptance_id": state["acceptance_id"]} if kind == "SPECIAL" else {}),
        "customer_due_date": customer_date, "before_customer_due_date": before_customer_date,
        "change_reason": reason,
        "created_at": created, "age_days": max(0, age_days), "overdue": pending and age_days >= 1,
        "action": "CANCEL" if cancelled else version.action if kind == "SPECIAL" else version.document_type,
        "responsibility": after.get("replenishment", {}).get("responsibility", ""), "lines": papers,
        "material_changed": before_manifest != after_manifest, "pending": pending,
        "publication_history": history,
        "can_respond": pending and state["status"] != "PENDING_ISSUE" and not internal and portal.supplier_permission(user, "carton_supplier:approve", row.factory_id)}


def workspace(db, user, factory, *, internal=False):
    if internal:
        portal.internal_permission(user, factory, "carton_procurement:read")
        vendor = portal.fixed_supplier(db, factory)
    else:
        vendor = portal.supplier_access(db, user, factory)
    items = []
    orders = db.scalars(select(CartonOrder).where(CartonOrder.factory_id == factory,
        CartonOrder.supplier_id == vendor.id, CartonOrder.deleted_at.is_(None), CartonOrder.status.in_(portal.VISIBLE_STATES))).all()
    for batch in batches(orders):
        projections = order_inputs(db, batch)
        publication_events = defaultdict(list)
        stops, stop_states = {}, {}
        replenishments = [version.id for data in projections.values() for version in data["issues"]
                          if core._purchase_order_snapshot(version).get("replenishment")]
        for entity_type, identifiers in (("carton_order", [row.id for row in batch]),
                                         ("carton_purchase_order_issue", replenishments)):
            for part in batches(identifiers):
                for event in _publication_events(db, factory, entity_type, part):
                    if event.event_type == CANCELLED_EVENT and entity_type == "carton_purchase_order_issue":
                        stops[event.entity_id] = event
                    else:
                        publication_events[(event.entity_type, event.entity_id)].append(event)
        for part in batches([stop.id for stop in stops.values()]):
            stop_states.update(response_states(db, factory, "REPLENISHMENT", part))
        for row in batch:
            projection = projections[row.id]
            projection["publication_events"] = publication_events
            projection.update(replacement_stops=stops, stop_states=stop_states)
            ordinary = portal.latest_issue(db, row, projection=projection)
            for version in projection["issues"]:
                replacement = bool(core._purchase_order_snapshot(version).get("replenishment"))
                if not replacement and (not ordinary or ordinary.id != version.id):
                    continue
                try:
                    owner, source = _source(db, user, factory, "REPLENISHMENT" if replacement else "REGULAR", version.id,
                        internal=internal, authorized_vendor=vendor, projection=projection)
                    items.append(_task(db, user, owner, source, "REPLENISHMENT" if replacement else "REGULAR", internal=internal, projection=projection))
                except HTTPException as exc:
                    if exc.status_code not in {403, 404, 409}:
                        raise
    for row in db.scalars(select(SpecialRequest).where(SpecialRequest.factory_id == factory,
            SpecialRequest.supplier_id == vendor.id, SpecialRequest.status != "SUBMITTED")):
        if row.status != "CANCELLED" and (row.origin == "SUPPLIER_EXTRA" or row.kind == "SUPPLIER_GIFT"):
            continue
        try:
            owner, source = _source(db, user, factory, "SPECIAL", row.current_version_id, internal=internal, authorized_vendor=vendor)
            items.append(_task(db, user, owner, source, "SPECIAL", internal=internal))
        except HTTPException as exc:
            if exc.status_code not in {403, 404, 409}:
                raise
    from app.services import carton_print_split as prints
    for plan in prints.records(db, factory):
        if plan.get("workflow") == "ORDER" or plan["supplier_id"] != vendor.id or plan["status"] == "DRAFT":
            continue
        if internal:
            from app.services.carton_customer_assignment import ensure_customer_operation
            try:
                ensure_customer_operation(db, user, factory, plan["customer_code"])
            except HTTPException as exc:
                if exc.status_code in {403, 404}: continue
                raise
        items.append(prints.task(plan, user, internal=internal))
    items.sort(key=lambda item: (not item["pending"], not item["is_cancellation"], item["created_at"], item["source_id"]))
    return {"items": items, "pending_count": sum(item["pending"] for item in items),
        "overdue_count": sum(item["overdue"] for item in items),
        "disputed_count": sum(item["status"] == "DISPUTED" for item in items)}


def respond(db, user, payload):
    if payload.source_kind == "PRINT":
        from app.services.carton_print_split import respond as print_response
        return print_response(db, user, payload)
    from app.services import carton_special_requests as special
    user = special.locked_actor(db, user, payload.factory_id)
    row, version = _source(db, user, payload.factory_id, payload.source_kind, payload.source_id)
    if payload.action != "READ" and not portal.supplier_permission(user, "carton_supplier:approve", payload.factory_id):
        raise HTTPException(403, "此操作需要供应商接单确认权限")
    stop = _replacement_stop(db, payload.factory_id, version.id) if payload.source_kind == "REPLENISHMENT" else None
    if stop and (payload.source_id != stop.id or payload.action not in {"READ", "ACK_CANCEL"}):
        raise HTTPException(409, "该补单已撤销，请刷新后核对停止供应通知")
    data = payload.model_dump(mode="json")
    digest = hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    replay_id = "CAE-CHANGE-" + hashlib.sha256(f"{payload.factory_id}:{user.id}:{payload.request_id}".encode()).hexdigest() if payload.request_id else ""
    saved = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.id == replay_id)) if replay_id else None
    if saved:
        evidence = json.loads(saved.detail_json)
        if evidence.get("fingerprint") != digest:
            raise HTTPException(409, "提交标识已用于其他变更回应")
        return evidence["result"]
    if payload.source_kind == "SPECIAL":
        raise HTTPException(409, "历史纸品变更只供查证，请在当前采购单办理")
    if row.revision != payload.expected_revision:
        raise HTTPException(409, "订单修订已变化，请刷新后重新核对")
    if payload.action != "READ" and row.status == "COMPLETED" and payload.source_kind != "REPLENISHMENT":
        raise HTTPException(409, "此订单已收料完成，仅保留历史回执，不补造供应商接单")
    if stop and response_state(db, payload.factory_id, payload.source_kind, stop.id)["status"] == "CANCEL_ACKNOWLEDGED":
        raise HTTPException(409, "这张补单的停止供应通知已确认，请刷新查看回执")
    cancelled = bool(stop) or (row.status == "CANCELLED" and payload.source_kind != "REPLENISHMENT")
    if payload.action == "ACCEPT" and row.order_kind != "REGULAR" and not cancelled:
        current = _task(db, user, row, version, payload.source_kind)
        if current["status"] == "ACCEPTED":
            raise HTTPException(409, "该版已接单。修改承诺交期请在订单台账核对各行当前版本后整版提交")
    if payload.action == "READ":
        if not response_state(db, payload.factory_id, payload.source_kind, payload.source_id)["read"]:
            core._audit(db, user, payload.factory_id, "SUPPLIER_CHANGE_READ", "carton_supplier_change", payload.source_id,
                {"source_kind": payload.source_kind})
    elif payload.action == "DISPUTE":
        if not payload.reason.strip():
            raise HTTPException(422, "请填写具体异议，便于双方核实")
        record_response(db, user, payload.factory_id, payload.source_kind, version.id, "DISPUTED", reason=payload.reason)
    elif payload.action == "ACK_CANCEL":
        if not cancelled:
            raise HTTPException(409, "此版本不是当前取消通知")
        if payload.source_kind == "REGULAR":
            portal.acknowledge_cancellation(db, user, row.id, CancellationAcknowledge(factory_id=payload.factory_id,
                issue_id=version.id, expected_order_revision=row.revision), commit=False)
        acknowledgement = record_response(db, user, payload.factory_id, payload.source_kind, payload.source_id,
                                          "CANCEL_ACKNOWLEDGED")
        if stop:
            from app.services.carton_supplier_notifications import handle_replenishment_stop
            handle_replenishment_stop(db, version, acknowledgement.created_at)
    else:
        if cancelled:
            raise HTTPException(409, "已取消订单只能确认收到停止通知，不能继续接单")
        if payload.promised_date is None:
            raise HTTPException(422, "确认接单须填写承诺交期")
        promise = payload.promised_date.isoformat()
        if payload.source_kind == "REPLENISHMENT":
            from app.services import carton_replenishment_supplier as replacements
            source = next((item for item in replacements.sources(db, row) if item["issue_id"] == version.id), None)
            papers = source["lines"] if source else []
        else:
            projected = portal.order_out(db, row)
            papers = projected["lines"]
        selected = [{"order_line_id": paper["id"], "issue_id": version.id,
            "expected_revision": paper["commitment_revision"], "promised_date": promise}
            for paper in papers if Decimal(str(paper["required_quantity"])) > 0]
        if not selected:
            raise HTTPException(409, "当前版本没有待执行纸品")
        portal.accept_lines(db, user, BatchCommitmentSave(factory_id=payload.factory_id, lines=selected),
            commit=False, resolve_dispute=True)
        record_response(db, user, payload.factory_id, payload.source_kind, version.id, "ACCEPTED", promised_date=promise)
        if payload.source_kind == "REGULAR" and core._purchase_order_snapshot(version).get("order_division_id"):
            core._refresh_order_statuses(db, {row.id}, user)
    db.flush()
    result = _task(db, user, row, version, payload.source_kind)
    if replay_id:
        event = core._audit(db, user, payload.factory_id, "SUPPLIER_CHANGE_REQUEST", "carton_supplier_change", payload.source_id,
            {"fingerprint": digest, "result": result})
        event.id = replay_id
    db.commit()
    return result
