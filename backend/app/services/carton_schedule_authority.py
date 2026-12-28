"""Preserve sales demand and the uploaded evidence when a warehouse fills gaps."""
from app.services.carton_schedule_display_evidence import source_kind
from app.services.carton_schedule_tracking import demand_snapshot, identity, normalized
from app.services.carton_sites import CARTON_SITES


def adopted_batches(db, factory):
    from sqlalchemy import select
    from app.models.carton_procurement import CartonAuditEvent
    return set(db.scalars(select(CartonAuditEvent.entity_id).where(
        CartonAuditEvent.factory_id == factory, CartonAuditEvent.event_type == "BUSINESS_SCHEDULE_SYNCED")))


def sales_source(batch, data, promoted):
    return source_kind(data) in {"UPLOADED", "GENERATED"} or batch.id in promoted


def differences(a, b):
    left, right = demand_snapshot(a), demand_snapshot(b)
    fields = [title for key, title in (("quantity", "数量"), ("carton_rule", "装箱"),
              ("inspection_window", "验货期"), ("customer_due_date", "走货期"),
              ("packaging_version", "包装版本")) if left.get(key, "") != right.get(key, "")]
    for key, title in (("schedule_section", "排期状态"), ("customer_po", "客户 PO"), ("order_type", "订单类型")):
        if normalized(a.get(key)) != normalized(b.get(key)):
            fields.append(title)
    return fields


def protect_sales(db, factory, data, customer):
    """Called under the factory lock. An old sheet must not regain authority on replay."""
    if factory not in CARTON_SITES or source_kind(data):
        return
    from app.services.carton_schedule_read import schedule_read
    from app.services.carton_schedule_coverage import customer_of
    from app.services.carton_schedule_correction import pending_changes

    rows = [r for r in data.get("rows", []) if isinstance(r, dict)]
    terminal = data.get("huakang_b_terminal_rows") or []
    owned = {}
    pending = pending_changes(db, factory)
    with schedule_read(db, factory) as read:
        promoted = adopted_batches(db, factory)
        for batch, _ in read.ordered_entries:
            if batch.status == "REJECTED":
                continue
            origin = read.projection(batch)
            if customer_of(origin) != customer or not sales_source(batch, origin, promoted):
                continue
            for line in (*origin.get("rows", ()), *origin.get("huakang_b_terminal_rows", ())):
                if isinstance(line, dict):
                    key = identity(dict(line, schedule_customer_code=customer))
                    if key:
                        owned.setdefault(key, line)
        # A JP hold is a safety pause, never a substitute demand. An exact
        # reappearance may clear the pause only after the ledger check below.
        if factory == "huakang-b" and data.get("jp_report"):
            from collections import Counter
            from app.services.carton_schedule_summary import for_read
            current = for_read(read)
            counts = Counter(identity(dict(r, schedule_customer_code=customer)) for r in rows)
            matches = []
            for row in rows:
                key = identity(dict(row, schedule_customer_code=customer))
                prior = current.good.get(key)
                if (prior and key in owned and key in current.jp_holds and counts[key] == 1
                        and not current.blocked(key) and row.get("schedule_section") == "PENDING"
                        and not differences(prior.row, row)):
                    matches.append(key)
            if matches:
                data["jp_release_matches"] = matches
    pending = pending.keys() - owned.keys()
    reports = []
    for row in [*rows, *terminal]:
        key = identity(dict(row, schedule_customer_code=customer))
        if key not in owned and key not in pending:
            continue
        if key in pending:
            reason = "该行正在纠错，未替换"
        else:
            diff = differences(owned[key], row)
            reason = ("与业务排期的" + "、".join(diff) + "不符，沿用业务排期" if diff else "与业务排期相同，已跳过")
        reports.append(dict(sheet=row.get("source_sheet"), row=row.get("source_row"), reason=reason))
        row.update(supplement_skipped=reason, match_status="REVIEW_REQUIRED", suggestion=reason)
    if reports:
        data["supplement_report"] = reports
        data["matched_count"] = sum(r.get("match_status") == "MATCHED" for r in rows)
