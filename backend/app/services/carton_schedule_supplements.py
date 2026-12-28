"""Carton-only replay of supplementary contracts and explicit restorations."""
from collections import defaultdict

from app.services.carton_schedule_tracking import RESTORED, SUPPLEMENT, normalized


def authority_problem(row, prior, *, business, prior_business, ambiguous):
    """Trust a restoration only across two unambiguous, related sales snapshots."""
    if row.get("schedule_section") != "PENDING":
        return ""
    kind = str(row.get("order_type") or "").strip()
    previous = prior.row if prior else {}
    state = previous.get("schedule_section")
    if kind == RESTORED:
        if not business or not prior_business or ambiguous or not (
            state == "CANCELLED" or state == "PENDING" and previous.get("order_type") == RESTORED
        ):
            return "恢复单缺少可核实的业务退单"
        if not normalized(row.get("customer_po")) or (
            normalized(previous.get("customer_po")) != normalized(row.get("customer_po"))
        ):
            return "恢复单的客户 PO 待核实"
    if kind == SUPPLEMENT and state in {"CANCELLED", "SHIPPED"}:
        return "补充合同不能恢复退单或已走货排期"
    return ""


def formal_po_fill(before, after):
    """A new PO is metadata only with an unchanged, complete SO identity."""
    from app.services.carton_schedule_tracking import identity
    return (before.get("order_type") == SUPPLEMENT and after.get("order_type") in {"正式PO", "正单"}
            and before.get("schedule_section") == after.get("schedule_section") == "PENDING"
            and not normalized(before.get("customer_po")) and bool(normalized(after.get("customer_po")))
            and bool(normalized(before.get("source_reference"))) and bool(normalized(after.get("source_reference")))
            and bool(identity(before)) and identity(before) == identity(after)
            and not any(r.get("schedule_identity_duplicate") or r.get("legacy_match_stale")
                        or r.get("supplement_skipped") for r in (before, after)))


def reference_holds(sources, supplementary):
    """Never remove an SO suffix to join orders. Hold both sides of a possible match.

    Exact identities have already been coalesced. Different controls can represent
    genuine splits. Index by customer, contract and full item to keep replay linear.
    """
    scopes = defaultdict(list)
    for key, source in sources.items():
        row = source.row
        scope = (normalized(row.get("schedule_customer_code")), normalized(row.get("item_no")))
        scopes[(*scope, "contract", normalized(row.get("contract_no")))].append((key, source))
        # A provisional contract number can change on a formal PO. Never merge
        # on SO alone, but do prevent re-ordering under a replacement number.
        if reference := normalized(row.get("source_reference")):
            scopes[(*scope, "so", reference)].append((key, source))
    holds = {}
    for (_, _, field, _), group in scopes.items():
        if len(group) < 2 or not any(key in supplementary for key, _ in group):
            continue
        # A new SO must not silently resurrect a terminal supplementary demand
        # or create a second purchase beside an older formal order.
        if not any(src.row.get("order_type") != SUPPLEMENT or src.row.get("schedule_section") != "PENDING"
                   for _, src in group):
            continue
        for key, src in group:
            if src.row.get("schedule_section") == "PENDING":
                holds[key] = ("补充合同与原单合同号不同，核对后再采购" if field == "so" else
                              "补充合同与原单 SO 或 PO 不同，核对后再采购")
    return holds


def distinct_references(read, schedule):
    """Only two coexisting lines with distinct SO and PO can be attested as independent."""
    import json
    from sqlalchemy import select
    from app.models.carton_procurement import CartonAuditEvent

    if not schedule.reference_holds:
        return {}
    groups = defaultdict(list)
    contracts = defaultdict(set)
    for key, source in schedule.good.items():
        row = source.row
        group = tuple(normalized(row.get(k)) for k in ("schedule_customer_code", "contract_no", "item_no"))
        groups[group].append((key, source))
        contracts[group[0], group[2], normalized(row.get("source_reference"))].add(group[1])
    confirmed = set(read.db.scalars(select(CartonAuditEvent.entity_id).where(
        CartonAuditEvent.factory_id == read.factory, CartonAuditEvent.event_type == "CARTON_DISTINCT_SO")))
    options = {}
    for group, members in groups.items():
        if not all(group) or len(members) != 2:
            continue
        if any(key not in schedule.reference_holds or key in schedule.conflicts or key in schedule.other_types
               or schedule.missing_hold(src.row, src.batch.id)
               or src.row.get("order_type") not in {"补充合同", "正单", "正式PO"}
               or src.row.get("schedule_section") != "PENDING" or src.row.get("schedule_identity_duplicate")
               or src.row.get("legacy_match_stale") or src.row.get("date_review_required")
               or src.row.get("huakang_b") or src.row.get("match_status") == "AMBIGUOUS"
               for key, src in members):
            continue
        # A second contract sharing the SO must remain on hold.
        if any(len(contracts[group[0], group[2], normalized(src.row.get("source_reference"))]) != 1
               for _, src in members):
            continue
        if len({src.batch.id for _, src in members}) != 1:
            continue
        if any(len({normalized(src.row.get(field)) for _, src in members} - {""}) != 2
               for field in ("source_reference", "customer_po")):
            continue
        rows = [{k: src.row.get(k) for k in ("source_reference", "customer_po", "quantity", "carton_rule",
                                               "customer_due_date", "source_sheet", "source_row")}
                for _, src in sorted(members)]
        from hashlib import sha256
        tag = sha256(json.dumps([read.factory, group, members[0][1].batch.id, rows], sort_keys=True,
                                default=str).encode()).hexdigest()
        for key, _ in members:
            if tag in confirmed:
                del schedule.reference_holds[key]
            else:
                options[key] = dict(token=tag, rows=rows)
    return options


def confirm_distinct(db, user, payload):
    from fastapi import HTTPException
    from app.services import carton_procurement as core, carton_schedule_coverage as coverage
    from app.services.carton_schedule_read import schedule_read
    from app.services.carton_schedule_summary import for_read
    from app.services.carton_sites import CARTON_SITES

    factory = payload.factory_id
    if factory not in CARTON_SITES:
        raise HTTPException(403, "当前厂区不可核对")
    user = coverage.locked_import_actor(db, user, factory)
    with schedule_read(db, factory) as read:
        effective = for_read(read)
        source = effective.by_point.get((payload.batch_id, payload.source_sheet, payload.source_row))
        pair = effective.distinct.get(effective.key(source.row)) if source else None
        if not pair or pair["token"] != payload.token:
            raise HTTPException(409, "排期已变化或已处理，请刷新后核对")
        customer = effective.customer_code(source.row)
        coverage.authorize(db, user, factory, customer, write=True)
        core._audit(db, user, factory, "CARTON_DISTINCT_SO", "carton_schedule_identity", payload.token,
                    dict(operation="确认两条 SO 为独立需求", customer_code=customer,
                         contract_no=source.row["contract_no"], item_no=source.row["item_no"],
                         batch_id=payload.batch_id, rows=pair["rows"], reason=payload.reason))
        db.commit()
    return {"status": "CONFIRMED"}


def legacy_supplement(row):
    """Only reclassify the exact old type-only rejection on a projected copy."""
    from app.services.carton_schedule_summary import valid_quantity
    return (row.get("schedule_change") == "NOT_TRACKED"
            and row.get("schedule_section") == "PENDING" and row.get("order_type") == SUPPLEMENT
            and row.get("match_status") == "REVIEW_REQUIRED"
            and row.get("suggestion") == "补充合同：待人工确认，不计入正单下单核对"
            and row.get("schedule_customer_code") and row.get("contract_no") and row.get("item_no")
            and valid_quantity(row) and not any(row.get(field) for field in (
                "date_review_required", "order_id", "manual_ordered", "supplement_skipped", "order_no")))


def intake_check(summary):
    """Count the actual incoming rows. Never imply these are all new purchases."""
    from collections import Counter
    from app.services.carton_schedule_business_evidence import template_example
    from app.services.carton_schedule_summary import valid_quantity
    from app.services.carton_schedule_tracking import identity, tracked
    from app.services.carton_schedule_display_evidence import summary_list

    rows = [r for r in summary_list(summary, "rows") if isinstance(r, dict)
            and r.get("template") == "unified-item" and not template_example(r)]
    if not rows:
        return None
    counts = Counter(identity(r) for r in rows if not r.get("supplement_skipped"))
    issues = Counter()
    pending = supplements = 0
    for row in rows:
        if row.get("schedule_section") != "PENDING":
            continue
        pending += 1
        supplements += int(row.get("order_type") == SUPPLEMENT)
        if row.get("supplement_skipped"):
            issues["补导未替换"] += 1
        elif not str(row.get("order_type") or "").strip():
            issues["缺订单类型"] += 1
        elif not tracked(row):
            issues["未知订单类型"] += 1
        elif not row.get("schedule_customer_code") or not identity(row):
            issues["缺客户、合同或货号"] += 1
        elif not valid_quantity(row):
            issues["数量无效"] += 1
        elif counts[identity(row)] > 1:
            issues["同批重号"] += 1
        elif row.get("date_review_required"):
            issues["日期待核实"] += 1
        elif row.get("order_type") == RESTORED:
            issues["需核实原退单"] += 1
        elif row.get("match_status") in {"AMBIGUOUS", "REVIEW_REQUIRED"} and not legacy_supplement(row):
            issues["匹配待核实"] += 1
    return dict(total=len(rows), pending=pending, supplements=supplements,
                complete=pending - sum(issues.values()), issues=dict(issues))
