"""Append the verified sales amendment to the current carton schedule, in the caller's transaction."""

from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal
import json
from math import ceil
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import inspect, select

from app.models.carton_procurement import CartonAuditEvent, CartonImportBatch
from app.models.customer_order_ledger import OrderLedgerLine
from app.services.auth import ALLOWED_FACTORY_IDS
from app.services.carton_schedule_display_evidence import source_kind, summary_object
from app.services.carton_schedule_quantity_matching import packing
from app.services.carton_schedule_tracking import normalized, tracked


def lock_for_change(db, user, factory):
    """Follow the same IAM -> factory -> ledger order as a confirmed business report."""
    if factory not in ALLOWED_FACTORY_IDS or not inspect(db.connection()).has_table(CartonImportBatch.__tablename__):
        return None
    from app.services.carton_special_requests import locked_actor
    current = locked_actor(db, user, factory)
    if factory == "huakang-b":
        from app.services.carton_schedule_huakang_b import authorize_business
        authorize_business(db, current, factory, "customer_order:write")
    return current


def _belongs(read, source, line):
    row = source.row
    data = read.projection(source.batch)
    business = summary_object(data, "business_source")
    code = row.get("schedule_customer_code")
    if not code or code != summary_object(data, "schedule_customer").get("customer_code"):
        return False
    binding = summary_object(row, "ledger_link")
    if binding:
        return (binding.get("customer_code") == line.customer_code
                and (not binding.get("line_id") or binding["line_id"] == line.id)
                and (not row.get("huakang_b") or (line.data.get("import_controls") or {}).get("huakang_b_archive")))
    if source_kind(data) not in {"GENERATED", "UPLOADED"} and source.batch.id not in read.references.promoted:
        return False
    if business.get("ledger_line_id"):
        return business["ledger_line_id"] == line.id and business.get("customer_code") == line.customer_code
    if data.get("huakang_b_format"):
        return (read.factory == "huakang-b" and code == line.customer_code
                and bool((line.data.get("import_controls") or {}).get("huakang_b_archive")))
    return business.get("customer_code") == line.customer_code


def _matches(line, row):
    if row.get("template") != "unified-item" or not tracked(row):
        return False
    contract = normalized(line.data.get("contract_no"))
    reference = normalized(row.get("source_reference") or row.get("customer_po") or row.get("contract_no"))
    po = normalized(line.data.get("po_no"))
    return (contract and contract == normalized(row.get("contract_no"))
            and reference and reference == normalized(line.reference_no)
            and normalized(line.product_no) and normalized(line.product_no) == normalized(row.get("item_no"))
            and (not po or not row.get("customer_po") or po == normalized(row["customer_po"])))


def _correct(row, line, previous, restoring):
    # Keep source coordinates and the warehouse's packaging rules. Never copy
    # commercial data or the ledger editor's internal remarks to a carton batch.
    item = deepcopy(row)
    for key in ("order_id", "order_no", "order_status", "matched_order_id", "match_basis",
                "procurement_state", "quantity_difference", "schedule_batch_id", "manual_ordered",
                "schedule_change", "schedule_identity", "schedule_identity_aliases", "schedule_identity_duplicate"):
        item.pop(key, None)
    if item.get("match_status") != "REVIEW_REQUIRED":
        item.pop("match_status", None)
        item.pop("suggestion", None)
    item["schedule_section"] = "CANCELLED" if line.status == "cancelled" else "PENDING"
    if restoring and item.get("order_type") == "取消单":
        item["order_type"] = "正单"
    if line.quantity is None:
        item.update(quantity=None, carton_count="")
    elif line.quantity != previous[1] or restoring:
        qty = float(line.quantity)
        if Decimal(str(qty)) != line.quantity:
            raise HTTPException(422, "订单数量精度超出纸箱排期范围，请核对")
        item["quantity"] = qty
        rule = packing(item.get("carton_rule"))
        item["carton_count"] = str(ceil(line.quantity / rule[1])) if rule else ""
    due = line.data.get("requested_ship_date") or ""
    if due != previous[2] or restoring:
        item.update(customer_due_date=due, source_customer_due_date=due)
    if due != previous[2]:
        # Sales invalidates dependent dates when the customer changes delivery.
        item.update(inspection_window="", source_inspection_window="")
        for field in ("line_q", "customer_q", "date_code", "inspection_date", "planned_inspection_date", "fcd_date"):
            if field in item:
                item[field] = ""
    if item.get("huakang_b"):
        item["cancel_balance"] = str(item["quantity"]) if line.status == "cancelled" else ""
    return item


def snapshot(line):
    return line.status, line.quantity, line.data.get("requested_ship_date") or ""


def synchronize(db, actor, line, previous):
    from app.services.carton_import_batches import create_import_batch
    from app.services.carton_schedule_read import schedule_read
    from app.services.carton_schedule_summary import for_read

    if (snapshot(line) == previous or not line.data.get("contract_no")
            or line.data.get("source_kind") != "formal" or line.data.get("document_kind") == "cancellation"):
        return
    with schedule_read(db, line.factory_id) as read:
        effective = for_read(read)
        candidates = [(key, src) for key, src in effective.good.items()
                      if _matches(line, src.row) and _belongs(read, src, line)]
        if len(candidates) != 1:
            return
        key, src = candidates[0]
        row, batch = src.row, src.batch
        if effective.blocked(key) or effective.missing_hold(row, batch.id):
            return  # Do not release a packaging, full-file absence or identity hold.
        data = read.projection(batch)
        business = summary_object(data, "business_source")
        # A single warehouse demand can correspond to several formal intake
        # variants. Never let whichever one is edited first claim the demand.
        if not (summary_object(row, "ledger_link").get("line_id") or business.get("ledger_line_id")):
            siblings = db.scalars(select(OrderLedgerLine).where(
                OrderLedgerLine.factory_id == line.factory_id,
                OrderLedgerLine.customer_code == line.customer_code,
                OrderLedgerLine.id != line.id))
            if any(other.data.get("source_kind") == "formal"
                   and other.data.get("document_kind") != "cancellation"
                   and _matches(other, row) for other in siblings):
                return
        restoring = previous[0] == "cancelled" and line.status == "active"
        if row.get("schedule_section") != "PENDING" and not (
                restoring and row.get("schedule_section") == "CANCELLED"
                and (business.get("ledger_line_id") == line.id or summary_object(row, "ledger_link").get("cancelled_by") == line.id)):
            return  # A ledger edit cannot reopen a report cancellation or a shipment.
        code = row["schedule_customer_code"]
        if line.factory_id == "huakang-b":
            from app.services.carton_special_requests import ensure_customer_operation
            ensure_customer_operation(db, actor, line.factory_id, code)
        else:
            from app.services.carton_business_customers import existing_active
            if existing_active(db, line.factory_id, line.customer_code).customer_code != code:
                raise HTTPException(409, "业务客户与排期客户的关联已变化，请先核对客户归属")
        profile = dict(customer_code=code, source_system="CUSTOMER_ORDER_CENTER")
        days = [summary_object(summary, "schedule_coverage").get("as_of_date")
                for b, _ in read.ordered_entries if b.status != "REJECTED"
                and summary_object(summary := read.coverage_summary(b, include_rows=False), "schedule_customer").get("customer_code") == code]
        day = max(filter(None, days), default=None)
        if day:
            profile.update(scope_mode="INCREMENTAL", as_of_date=day)
        change = "取消" if line.status == "cancelled" else "恢复" if restoring else "更正"
        metadata = dict(system="CUSTOMER_ORDER_CENTER", source_kind="GENERATED", customer_code=line.customer_code,
                        ledger_line_id=line.id, ledger_version=line.version, previous_batch_id=batch.id,
                        received_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"))
        parsed = {k: deepcopy(data[k]) for k in ("engine", "field_mappings", "huakang_b_format") if k in data}
        parsed.update(rows=[_correct(row, line, previous, restoring)], business_source=metadata, warnings=[])
    # A generated JSON delta is NOT an uploaded workbook. The original remains
    # immutable. Reuse normal matching, review decisions, exceptions and audit.
    payload = json.dumps(parsed, ensure_ascii=False, sort_keys=True, default=str).encode()
    reference = line.reference_no[:64].replace("/", "-").replace("\\", "-")
    name = f"业务台账{change} · {reference} · v{line.version}.json"
    create_import_batch(db, line.factory_id, "WEEKLY_SCHEDULE",
        SimpleNamespace(filename=name, content_type="application/json"), payload, actor, profile,
        parsed_source=parsed, multi_customer_slice=True, authorize_import=lambda *_: actor)


def conflicts_with_hkb_ledger(db, rows):
    """Check pending rows when a warehouse action could release a paused demand.

    A cancellation during a JP hold intentionally creates no schedule delta.
    Its authority stays on the formal sales line, including on older uploads.
    """
    from collections import defaultdict
    from app.services.carton_schedule_quantity_matching import positive

    pending = defaultdict(list)
    for row in rows:
        if row.get("schedule_section") == "PENDING" and row.get("schedule_customer_code") and tracked(row):
            # A regular ITEM upload can replace a JP row too. A changed PO
            # cannot evade the hold when the schedule identity uses the SO.
            reference = row.get("source_reference") or row.get("customer_po") or row.get("contract_no")
            pending[(row["schedule_customer_code"], normalized(row.get("contract_no")),
                     normalized(row.get("item_no")), normalized(reference))].append(row)
    if not pending:
        return False
    # Include the first business version. If a backfill changes the customer
    # PO under the same SO, later cancellation can no longer match the row.
    lines = db.scalars(select(OrderLedgerLine).where(
        OrderLedgerLine.factory_id == "huakang-b",
        OrderLedgerLine.customer_code.in_({key[0] for key in pending})
    ).execution_options(yield_per=500))
    for line in lines:
        controls = summary_object(line.data, "import_controls")
        if not controls.get("huakang_b_archive") or line.data.get("source_kind") != "formal":
            continue
        key = (line.customer_code, normalized(line.data.get("contract_no")),
               normalized(line.product_no), normalized(line.reference_no))
        for row in pending.get(key, ()):
            if line.status == "cancelled" or not _matches(line, row):
                return True
            # A later normal business import can revise its own version. A
            # warehouse backfill must not undo a manual quantity/date change.
            if (line.version != controls.get("order_version")
                    and (positive(row.get("quantity")) != line.quantity
                         or normalized(row.get("customer_due_date")) != normalized(line.data.get("requested_ship_date")))):
                return True
    return False


def link_reupload(db, factory, data, rows, previous):
    """Carry the business identity through corrected files, even across a warehouse backfill.

    Only server-generated provenance or an exact, previously bound identity can
    establish a link. No filenames, display names or user-supplied IDs are used.
    """
    from app.services.carton_schedule_quantity_matching import positive
    from app.services.carton_schedule_tracking import identity

    business = summary_object(data, "business_source")
    origin = None
    if source_kind(data) in {"GENERATED", "UPLOADED"}:
        origin = business.get("customer_code")
        if factory == "huakang-b" and data.get("huakang_b_format"):
            origin = summary_object(data, "schedule_customer").get("customer_code")
    prior = {identity(r): r["ledger_link"] for values in previous.values() for r in values
             if summary_object(r, "ledger_link")}
    if factory == "huakang-b" and not origin:
        if conflicts_with_hkb_ledger(db, rows):
            raise HTTPException(409, "补导与业务台账的单号、取消或更正冲突，请联系业务核对原单")
        for group in previous.values():
            for r in group:
                if r.get("_business_customer") and r["_business_customer"] == r.get("schedule_customer_code"):
                    prior.setdefault(identity(r), {"customer_code": r["_business_customer"]})
        # Sales adoption of an existing warehouse upload is recorded by audit,
        # not by mutating the uploaded workbook or its immutable summary.
        adopted = {r["_batch_id"]: r.get("schedule_customer_code") for group in previous.values()
                   for r in group if r.get("huakang_b") and not r.get("ledger_link") and r.get("_batch_id")}
        if adopted:
            events = db.execute(select(CartonAuditEvent.entity_id, CartonAuditEvent.detail_json).where(
                CartonAuditEvent.factory_id == factory, CartonAuditEvent.entity_type == "carton_import_batch",
                CartonAuditEvent.event_type == "BUSINESS_SCHEDULE_SYNCED", CartonAuditEvent.entity_id.in_(adopted)))
            promoted = set()
            for batch_id, raw in events:
                try:
                    detail = json.loads(raw)
                except (ValueError, TypeError):
                    continue
                if (isinstance(detail, dict) and detail.get("source_kind") == "GENERATED"
                        and detail.get("customer_code") == adopted[batch_id]):
                    promoted.add(batch_id)
            for group in previous.values():
                for r in group:
                    if r.get("_batch_id") in promoted and r.get("schedule_customer_code") and not r.get("schedule_identity_duplicate"):
                        prior.setdefault(identity(r), {"customer_code": r["schedule_customer_code"]})
    linked = []
    for row in rows:
        row.pop("ledger_link", None)
        if not tracked(row) or not (key := identity(row)):
            continue
        record = dict(prior.get(key, {}))
        if origin:
            if record and record.get("customer_code") != origin:
                raise HTTPException(409, "本行已关联其他业务客户，请先核对客户归属")
            record["customer_code"] = origin
        if business.get("ledger_line_id"):
            record["line_id"] = business["ledger_line_id"]
            record["cancelled_by"] = record["line_id"] if row.get("schedule_section") == "CANCELLED" else ""
        elif record.get("line_id") and row.get("schedule_section") == "PENDING":
            linked.append((row, record["line_id"]))
        if record:
            row["ledger_link"] = record
    if not linked:
        return
    ids = {identifier for _, identifier in linked}
    lines = {line.id: line for line in db.scalars(select(OrderLedgerLine).where(
        OrderLedgerLine.factory_id == factory, OrderLedgerLine.id.in_(ids)))}
    for row, identifier in linked:
        line = lines.get(identifier)
        if (not line or line.status != "active" or not _matches(line, row)
                or positive(row.get("quantity")) != line.quantity
                or normalized(row.get("customer_due_date")) != normalized(line.data.get("requested_ship_date"))):
            raise HTTPException(409, "排期与业务台账最新更正或取消状态冲突，请核对原单后重传")
