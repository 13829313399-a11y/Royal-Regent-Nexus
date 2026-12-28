"""Read orders and paper-line progress, capacity and searchable order history."""
from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, ROUND_CEILING
from difflib import SequenceMatcher

from fastapi import HTTPException
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from app.models.carton_procurement import (
    CartonAuditEvent, CartonCustomer, CartonOrder, CartonOrderLine, CartonPurchaseOrderIssue,
    CartonReceipt, CartonReceiptLine,
)
from app.schemas.carton_procurement import (
    CartonOrderHistoryLineOut, CartonOrderHistorySuggestionOut, CartonOrderLineOut, CartonOrderOut,
)
from app.services.auth import AuthContext
from app.services.carton_customer_assignment import customer_predicate
from app.services.carton_dimensions import dimension_unit_for_display
from app.services.carton_order_entry import _order_lines
from app.services.carton_order_maintenance import order_deletion_block_reason
from app.services.carton_procurement_shared import (
    paper_item_no, quantity, require_carton_factory, required_carton_quantity,
)
from app.services.carton_purchase_batches import purchase_batch_out
from app.services.carton_quantity import rule as paper_rule, rule_data
from app.services.carton_replenishment import fulfilled_by_line, protected_by_line, replenished_by_line


def _pending_received_by_line(db: Session, line_ids: list[str]) -> dict[str, Decimal]:
    if not line_ids:
        return {}
    rows = db.execute(
        select(
            CartonReceiptLine.order_line_id,
            func.coalesce(func.sum(CartonReceiptLine.effective_quantity), 0),
        )
        .join(CartonReceipt, CartonReceipt.id == CartonReceiptLine.receipt_id)
        .where(
            CartonReceipt.status == "PENDING_CONFIRMATION",
            CartonReceiptLine.order_line_id.in_(line_ids),
        )
        .group_by(CartonReceiptLine.order_line_id)
    ).all()
    return {line_id: quantity(total) for line_id, total in rows}


def _posted_received_by_line(db: Session, line_ids: list[str]) -> dict[str, Decimal]:
    if not line_ids:
        return {}
    rows = db.execute(
        select(
            CartonReceiptLine.order_line_id,
            func.coalesce(func.sum(CartonReceiptLine.effective_quantity), 0),
        )
        .join(CartonReceipt, CartonReceipt.id == CartonReceiptLine.receipt_id)
        .where(
            CartonReceipt.status == "POSTED",
            CartonReceiptLine.order_line_id.in_(line_ids),
        )
        .group_by(CartonReceiptLine.order_line_id)
    ).all()
    return {line_id: quantity(total) for line_id, total in rows}


def _latest_completed_append_baseline(
    db: Session,
    order_id: str,
    *, detail_rows=None,
) -> tuple[Decimal, dict[str, Decimal]] | None:
    detail_rows = detail_rows if detail_rows is not None else db.scalars(
        select(CartonAuditEvent.detail_json)
        .where(
            CartonAuditEvent.entity_type == "carton_order",
            CartonAuditEvent.entity_id == order_id,
            CartonAuditEvent.event_type == "ORDER_APPENDED",
        )
        .order_by(CartonAuditEvent.sequence.desc())
    ).all()
    for detail_json in detail_rows:
        try:
            detail = json.loads(detail_json or "{}")
        except (TypeError, ValueError):
            continue
        if detail.get("previous_status") != "COMPLETED":
            continue
        try:
            baseline_quantity = quantity(Decimal(str(detail["before_quantity"])))
            before_required = {
                str(line_id): quantity(Decimal(str(value)))
                for line_id, value in (detail.get("before_required") or {}).items()
            }
        except (KeyError, TypeError, ValueError):
            continue
        return baseline_quantity, before_required
    return None


def _protected_product_quantity(
    db: Session,
    order: CartonOrder,
    lines: list[CartonOrderLine],
    posted_received: dict[str, Decimal],
    pending_received: dict[str, Decimal],
    *, append_details=None,
) -> Decimal:
    if order.quantity_basis == "EXPLICIT":
        return None
    current_quantity = quantity(order.product_order_quantity)
    protected_cartons = {
        line.id: quantity(
            posted_received.get(line.id, Decimal(0))
            + pending_received.get(line.id, Decimal(0))
        )
        for line in lines
    }
    if not any(amount > 0 for amount in protected_cartons.values()):
        return Decimal(0)

    completed_append_baseline = _latest_completed_append_baseline(db, order.id, detail_rows=append_details)
    protected_candidates: list[Decimal] = []
    for line in lines:
        received_cartons = protected_cartons[line.id]
        if received_cartons <= 0:
            continue
        calculation = paper_rule(line)
        if calculation and calculation.manual_quantity is not None:
            # A deliberately fixed paper quantity is protected separately below;
            # it must never be inverted into a fictitious product capacity.
            continue
        if calculation and calculation.mode == "PER_CARTON":
            parent = lines[calculation.carton_line_no - 1]
            parent_rule = paper_rule(parent)
            if parent_rule and parent_rule.manual_quantity is not None:
                continue
            units_per_carton = quantity(parent.usage_quantity)
            received_cartons = (received_cartons / calculation.per_carton_quantity).to_integral_value(rounding=ROUND_CEILING)
            if completed_append_baseline is not None:
                baseline_quantity, baseline_required = completed_append_baseline
                # Read the recorded append baseline even for historical orders whose
                # parent is no longer eligible on new orders. Do not reprice or resave.
                baseline_cards = baseline_required.get(line.id)
                if baseline_cards is None:
                    baseline_boxes = required_carton_quantity(baseline_quantity, units_per_carton)
                    baseline_cards = (baseline_boxes * calculation.per_carton_quantity).to_integral_value(rounding=ROUND_CEILING)
                original_cartons = (baseline_cards / calculation.per_carton_quantity).to_integral_value(rounding=ROUND_CEILING)
                protected_candidates.append(quantity(baseline_quantity + (received_cartons - original_cartons) * units_per_carton)
                    if received_cartons >= original_cartons else quantity(received_cartons * units_per_carton))
            else:
                protected_candidates.append(quantity(received_cartons * units_per_carton))
            continue
        units_per_carton = quantity(line.usage_quantity)
        if completed_append_baseline is None:
            protected_candidates.append(quantity(received_cartons * units_per_carton))
            continue

        baseline_quantity, baseline_required = completed_append_baseline
        original_cartons = baseline_required.get(
            line.id,
            required_carton_quantity(baseline_quantity, units_per_carton),
        )
        if received_cartons >= original_cartons:
            extra_received_cartons = received_cartons - original_cartons
            protected_candidates.append(
                quantity(baseline_quantity + extra_received_cartons * units_per_carton)
            )
        else:
            # A later receipt reversal can make part of the old completed balance
            # unprotected again; in that case only the cartons still posted count.
            protected_candidates.append(quantity(received_cartons * units_per_carton))

    if not protected_candidates:
        return Decimal(0)
    return min(current_quantity, max(protected_candidates))


def order_out(db: Session, order: CartonOrder, *, usage=None, projection=None) -> CartonOrderOut:
    from app.services.carton_order_split import plans
    from app.services.carton_supplier_portal import acceptance_summary
    from app.services.carton_supplier_delivery_status import outstanding
    lines = projection["lines"] if projection is not None else _order_lines(db, order.id)
    line_ids = [line.id for line in lines]
    from app.services.carton_replenishment_receipts import options_by_line, legacy_review_lines
    replenishment_options = projection["options"] if projection is not None else options_by_line(db, order.factory_id, line_ids)
    replenishment_review = projection["review"] if projection is not None else legacy_review_lines(db, order.factory_id, line_ids)
    posted_received = projection["protected"] if projection is not None else protected_by_line(db, line_ids)
    received = projection["received"] if projection is not None else fulfilled_by_line(db, line_ids)
    replenished = projection["replenished"] if projection is not None else replenished_by_line(db, line_ids)
    pending_received = projection["pending"] if projection is not None else _pending_received_by_line(db, line_ids)
    in_transit = projection["in_transit"] if projection is not None else outstanding(db, line_ids)
    protected_product_quantity = _protected_product_quantity(
        db,
        order,
        lines,
        posted_received,
        {key: max(Decimal(0), value - (posted_received.get(key, Decimal(0)) - received.get(key, Decimal(0)))) for key, value in pending_received.items()},
        append_details=projection["append_details"] if projection is not None else None,
    )
    from app.services.carton_usage import usage_by_key, aggregate_status, LABELS
    if usage is None:
        usage = usage_by_key(db, order.factory_id)
    usage_status = aggregate_status((usage.get(line.id, {}).get("status", "NOT_RECEIVED") for line in lines),
        sum((usage.get(line.id, {}).get("usage", Decimal(0)) for line in lines), Decimal(0)))
    deletion_reason = order_deletion_block_reason(db, order, projection=projection)
    initial_issue = (next((issue for issue in projection["issues"] if issue.document_type == "INITIAL"), None) if projection is not None else db.scalar(select(CartonPurchaseOrderIssue).where(
        CartonPurchaseOrderIssue.order_id == order.id,
        CartonPurchaseOrderIssue.document_type == "INITIAL",
    ).limit(1))) if order.status not in {"DRAFT", "CONFIRMED"} else None
    from app.services.carton_material_correction import records as material_records
    corrections = projection["material_corrections"] if projection is not None else material_records(db, order.factory_id, order.id)
    approved_materials = {row['order_line_id']: row['id'] for row in corrections if row['status'] == 'APPROVED'}
    from app.services.carton_order_split_trace import schedule_split_sources
    from app.services.carton_print_split import order_info as print_order_info
    from app.services.carton_order_division import order_info as division_info
    candidates = {item["replenishment_issue_id"]: item["document_no"]
                  for line in lines for item in replenishment_options.get(line.id, [])}
    if candidates:
        from app.services.carton_replenishment_receipts import used_issue_ids
        used = projection["used_replenishments"] if projection is not None else used_issue_ids(db, order.factory_id, candidates)
        candidates = {key: value for key, value in candidates.items() if key not in used}
    from app.services import carton_pack_completion as pack
    pack_intent=pack.latest_intent(db,order) if pack.enabled(order.factory_id) and order.order_kind=="REGULAR" and order.status in {"DRAFT","CONFIRMED"} else None
    return CartonOrderOut(
        master_config_id=order.master_config_id if pack.enabled(order.factory_id) else "",
        master_config_revision=order.master_config_revision if pack.enabled(order.factory_id) else 0,
        master_config_action=pack_intent["action"] if pack_intent else None,
        undoable_replenishments=[{"issue_id": key, "document_no": value} for key, value in sorted(candidates.items())],
        order_kind=order.order_kind, requester_name=order.requester_name, workshop_id=order.workshop_id,
        order_split=division_info(db, order),
        print_split=print_order_info(db, order),
        material_corrections=corrections,
        purchase_order_batch=purchase_batch_out(initial_issue) if initial_issue else None,
        supplier_acceptance=acceptance_summary(db, order, lines, projection=projection),
        split_records=projection["plans"] if projection is not None else plans(db, order.factory_id, order.id),
        schedule_split_source=projection.get("schedule_split_source") if projection is not None else schedule_split_sources(db, [order]).get(order.id),
        can_delete=not deletion_reason,
        deletion_block_reason=deletion_reason,
        usage_status=usage_status, usage_status_label=LABELS[usage_status],
        id=order.id,
        factory_id=order.factory_id,
        order_no=order.order_no,
        customer_code=order.customer_code,
        customer_name=order.customer_name,
        supplier_id=order.supplier_id,
        supplier_name=order.supplier_name_snapshot,
        customer_po=order.customer_po,
        contract_no=order.contract_no,
        item_no=order.item_no,
        product_name=order.product_name,
        net_weight_kg=order.net_weight_kg,
        gross_weight_kg=order.gross_weight_kg,
        quantity_basis=order.quantity_basis,
        product_order_quantity=order.product_order_quantity,
        order_date=order.order_date,
        customer_due_date=order.customer_due_date,
        safety_lead_days=order.safety_lead_days,
        due_date=order.due_date,
        plan_date_manual=bool(order.plan_date_manual),
        rush=bool(order.rush),
        rush_reason=order.rush_reason,
        rush_at=order.rush_at,
        rush_ack_at=order.rush_ack_at,
        rush_acknowledged=bool(order.rush and order.rush_ack_at),
        status=order.status,
        note=order.note,
        revision=order.revision,
        created_by=order.created_by,
        created_by_name=order.created_by_name,
        updated_by=order.updated_by,
        updated_by_name=order.updated_by_name,
        created_at=order.created_at,
        updated_at=order.updated_at,
        maximum_reducible_quantity=(max(Decimal(0), quantity(order.product_order_quantity - protected_product_quantity))
                                    if protected_product_quantity is not None else None),
        lines=[
            CartonOrderLineOut(
                item_no=paper_item_no(order, line),
                material_correction_id=approved_materials.get(line.id, ""),
                id=line.id,
                line_no=line.line_no,
                packaging_type=line.packaging_type,
                paper_quality=line.paper_quality,
                specification=line.specification,
                dimension_unit=dimension_unit_for_display(line.dimension_unit, line.specification),
                usage_quantity=line.usage_quantity,
                quantity_rule=rule_data(line),
                net_weight_kg=line.net_weight_kg,
                gross_weight_kg=line.gross_weight_kg,
                required_quantity=line.required_quantity,
                pending_received_quantity=pending_received.get(line.id, Decimal(0)),
                in_transit_quantity=in_transit.get(line.id, Decimal(0)),
                maximum_reducible_quantity=max(Decimal(0), line.required_quantity - max(posted_received.get(line.id, Decimal(0)), received.get(line.id, Decimal(0)) + pending_received.get(line.id, Decimal(0)))),
                received_quantity=received.get(line.id, Decimal(0)),
                replenished_quantity=replenished.get(line.id, Decimal(0)),
                replenishment_options=replenishment_options.get(line.id, []),
                replenishment_review_required=line.id in replenishment_review,
                remaining_quantity=max(
                    Decimal(0), quantity(line.required_quantity - received.get(line.id, Decimal(0)))
                ),
                unit=line.unit,
                unit_price=line.unit_price,
                currency=line.currency,
                price_source=line.price_source,
                note=line.note,
                process_note=line.process_note or "",
            )
            for line in lines
        ],
    )


def readable_order_predicate(user, factory_id, *, receiving=False):
    from app.services.carton_special_requests import can_read_others, allowed
    scope = customer_predicate(user, factory_id, CartonOrder.customer_code)
    if not (can_read_others(user, factory_id) or allowed(user, factory_id, "order_adjust")):
        scope = and_(scope, CartonOrder.created_by == user.id, CartonOrder.status.in_(("DRAFT", "CONFIRMED")))
    if receiving:
        from app.services.carton_customer_assignment import can_receive_all_customers
        if can_receive_all_customers(user, factory_id):
            scope = or_(scope, CartonOrder.status.in_(("PENDING_SUPPLIER", "PARTIALLY_RECEIVED", "COMPLETED")))
    return or_(CartonOrder.order_kind == "REGULAR", scope)


def list_orders(
    db: Session,
    factory_id: str,
    *,
    customer_code: str = "",
    search: str = "",
    status_filter: str | tuple[str, ...] = "",
    due_from: str = "",
    due_to: str = "",
    limit: int = 50,
    offset: int = 0,
    customer_name: str = "", order_from: str = "", order_to: str = "",
    due_filter: str = "ALL", sort: str = "ORDER_DESC", collaboration_filter: str = "ALL",
    statistics: dict | None = None,
    order_kind: str = "REGULAR", order_reader=None, include_regular: bool = True, receiving: bool = False,
    user: AuthContext | None = None,
) -> tuple[int, list[CartonOrder]]:
    from app.services.carton_procurement import business_now

    query = select(CartonOrder).where(CartonOrder.factory_id == factory_id, CartonOrder.deleted_at.is_(None))
    if order_kind != "ALL":
        query = query.where(CartonOrder.order_kind == order_kind)
    if not include_regular:
        query = query.where(CartonOrder.order_kind != "REGULAR")
    if order_reader is not None:
        query = query.where(readable_order_predicate(order_reader, factory_id, receiving=receiving))
    if user is not None:
        query = query.where(customer_predicate(user, factory_id, CartonOrder.customer_code))
    if customer_code:
        query = query.where(CartonOrder.customer_code == customer_code)
    if customer_name:
        query = query.where(CartonOrder.customer_name == customer_name)
    if order_from:
        query = query.where(CartonOrder.order_date >= order_from)
    if order_to:
        query = query.where(CartonOrder.order_date <= order_to)
    today = business_now().date().isoformat()
    soon = (business_now().date() + timedelta(days=3)).isoformat()
    open_order = CartonOrder.status.notin_(["COMPLETED", "CANCELLED"])
    valid_due = and_(CartonOrder.due_date.is_not(None), CartonOrder.due_date != "")
    due_conditions = {
        "OVERDUE": and_(open_order, valid_due, CartonOrder.due_date < today),
        "TODAY": and_(open_order, CartonOrder.due_date == today),
        "DUE_SOON": and_(open_order, CartonOrder.due_date > today, CartonOrder.due_date <= soon),
        "UPCOMING": and_(open_order, CartonOrder.due_date > soon),
    }
    if due_filter in due_conditions:
        query = query.where(due_conditions[due_filter])
    if status_filter:
        statuses = (status_filter,) if isinstance(status_filter, str) else status_filter
        query = query.where(CartonOrder.status.in_(statuses))
    if due_from:
        query = query.where(CartonOrder.due_date >= due_from)
    if due_to:
        query = query.where(CartonOrder.due_date <= due_to)
    if search:
        # Match the ledger's joined display text, including translated status,
        # cross-field phrases and literal wildcard characters.
        pattern = "%" + search.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
        status_label = case({"DRAFT": "草稿", "CONFIRMED": "待下单", "PENDING_SUPPLIER": "已确认锁定",
            "PARTIALLY_RECEIVED": "部分收料", "COMPLETED": "已完成", "CANCELLED": "已取消"},
            value=CartonOrder.status, else_=CartonOrder.status)
        line_text = (CartonOrderLine.packaging_type + " " + CartonOrderLine.paper_quality + " "
            + CartonOrderLine.specification + case((CartonOrderLine.dimension_unit != "", " " + CartonOrderLine.dimension_unit), else_=""))
        searchable_lines = select(CartonOrderLine.order_id, CartonOrderLine.line_no, line_text.label("text")).where(
            CartonOrderLine.factory_id == factory_id).order_by(CartonOrderLine.order_id, CartonOrderLine.line_no).subquery()
        if db.get_bind().dialect.name == "postgresql":
            from sqlalchemy.dialects.postgresql import aggregate_order_by
            material_text = func.string_agg(searchable_lines.c.text, aggregate_order_by(" ", searchable_lines.c.line_no))
        else:
            material_text = func.group_concat(searchable_lines.c.text, " ")
        materials = select(searchable_lines.c.order_id, material_text.label("text")).group_by(searchable_lines.c.order_id).subquery()
        query = query.outerjoin(materials, materials.c.order_id == CartonOrder.id)
        display_text = (CartonOrder.order_no + " " + CartonOrder.customer_name + " " + CartonOrder.contract_no + " "
            + func.coalesce(CartonOrder.customer_po, "") + " " + CartonOrder.product_name + " " + CartonOrder.item_no
            + " " + status_label + " " + func.coalesce(materials.c.text, ""))
        from app.services.carton_order_split_search import destination_predicate
        query = query.where(or_(display_text.ilike(pattern, escape="!"), destination_predicate(db, factory_id, search)))
    if collaboration_filter != "ALL":
        from app.services.carton_supplier_portal import acceptance_order_ids
        matches = acceptance_order_ids(db, list(db.scalars(query)), collaboration_filter)
        query = query.where(CartonOrder.id.in_(matches))
    unpaginated = statistics is None and limit is None and offset == 0
    if statistics is not None:
        selected_ids = query.with_only_columns(CartonOrder.id).subquery()
        totals = db.execute(select(func.count(),
            *(func.sum(case((due_conditions[key], 1), else_=0)) for key in ("OVERDUE", "TODAY", "DUE_SOON")),
            func.sum(case((open_order, 1), else_=0)),
        ).select_from(CartonOrder).where(CartonOrder.id.in_(select(selected_ids.c.id)))).one()
        total = totals[0]
        statistics.update(zip(("overdue", "today", "dueSoon", "pending"), (int(value or 0) for value in totals[1:])))
    elif not unpaginated:
        total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    if limit == 0:
        return int(total), []
    if sort == "DUE_ASC":
        priority = case((~open_order, 5), (~valid_due, 4),
            (CartonOrder.due_date < today, 0), (CartonOrder.due_date == today, 1),
            (CartonOrder.due_date <= soon, 2), else_=3)
        ordering = (priority, CartonOrder.due_date, CartonOrder.order_no)
    elif sort == "DUE_DESC":
        ordering = (CartonOrder.due_date.desc(), CartonOrder.order_no)
    else:
        ordering = (CartonOrder.order_date.desc(), CartonOrder.order_no.desc())
    rows = list(
        db.scalars(
            query.order_by(*ordering)
            .limit(limit)
            .offset(offset)
        ).all()
    )
    return len(rows) if unpaginated else int(total), rows


def _normalized_item_no(value: str) -> str:
    return re.sub(r"[\s._/#()（）+&-]+", "", value).casefold()


def _history_item_match(query: str, candidate: str) -> tuple[str, int] | None:
    if candidate == query:
        return "EXACT", 1000
    length_penalty = min(abs(len(candidate) - len(query)), 25)
    if candidate.startswith(query):
        return "PREFIX", 900 - length_penalty
    if query in candidate:
        return "CONTAINS", 800 - length_penalty
    ratio = SequenceMatcher(None, query, candidate).ratio()
    if ratio < 0.5:
        return None
    return "SIMILAR", int(ratio * 700) - length_penalty


def search_order_history_items(
    db: Session,
    factory_id: str,
    item_no: str,
    *,
    customer_code: str = "",
    limit: int = 8,
    user: AuthContext | None = None,
) -> list[CartonOrderHistorySuggestionOut]:
    factory_id = require_carton_factory(factory_id)
    raw_query = item_no.strip()
    normalized_query = _normalized_item_no(raw_query)
    if not normalized_query:
        raise HTTPException(status_code=422, detail="请输入要查找的历史货号")

    active_customers = dict(
        db.execute(
            select(CartonCustomer.customer_code, CartonCustomer.customer_name).where(
                CartonCustomer.factory_id == factory_id,
                CartonCustomer.status == "ACTIVE",
            )
        ).all()
    )
    if user is not None:
        permitted = set(db.scalars(select(CartonCustomer.customer_code).where(CartonCustomer.factory_id == factory_id,
            customer_predicate(user, factory_id, CartonCustomer.customer_code))))
        active_customers = {code: name for code, name in active_customers.items() if code in permitted}
    if not active_customers:
        return []

    recent_orders = list(
        db.scalars(
            select(CartonOrder)
            .where(
                CartonOrder.order_kind == "REGULAR", CartonOrder.factory_id == factory_id,
                CartonOrder.status != "CANCELLED",
                CartonOrder.customer_code.in_(list(active_customers)),
            )
            .order_by(CartonOrder.order_date.desc(), CartonOrder.created_at.desc())
            .limit(5000)
        ).all()
    )
    grouped: dict[tuple[str, str], dict[str, object]] = {}
    for order in recent_orders:
        if order.product_order_quantity is None or any((line.usage_quantity is None and not (paper_rule(line) and paper_rule(line).mode == "PER_CARTON")) or line.required_quantity <= 0 or not line.paper_quality or not line.specification for line in _order_lines(db, order.id)):
            continue
        key = (order.customer_code, order.item_no)
        if key not in grouped:
            grouped[key] = {"order": order, "order_count": 0}
        grouped[key]["order_count"] = int(grouped[key]["order_count"]) + 1

    preferred_customer = customer_code.strip()
    ranked: list[tuple[int, str, str, CartonOrder, int]] = []
    for (candidate_customer, candidate_item_no), group in grouped.items():
        matched = _history_item_match(
            normalized_query,
            _normalized_item_no(candidate_item_no),
        )
        if matched is None:
            continue
        match_type, score = matched
        if preferred_customer and candidate_customer == preferred_customer:
            score += 25
        order = group["order"]
        assert isinstance(order, CartonOrder)
        ranked.append(
            (
                score,
                order.order_date,
                order.created_at,
                order,
                int(group["order_count"]),
            )
        )
    ranked.sort(key=lambda row: (row[0], row[1], row[2]), reverse=True)
    selected = ranked[:limit]
    selected_order_ids = [row[3].id for row in selected]
    lines_by_order: dict[str, list[CartonOrderLine]] = defaultdict(list)
    if selected_order_ids:
        for line in db.scalars(
            select(CartonOrderLine)
            .where(CartonOrderLine.order_id.in_(selected_order_ids))
            .order_by(CartonOrderLine.order_id, CartonOrderLine.line_no)
        ).all():
            lines_by_order[line.order_id].append(line)

    suggestions: list[CartonOrderHistorySuggestionOut] = []
    for score, _order_date, _created_at, order, order_count in selected:
        matched = _history_item_match(normalized_query, _normalized_item_no(order.item_no))
        assert matched is not None
        match_type, _ = matched
        suggestions.append(
            CartonOrderHistorySuggestionOut(
                item_no=order.item_no,
                customer_code=order.customer_code,
                customer_name=active_customers[order.customer_code],
                product_name=order.product_name,
                latest_order_no=order.order_no,
                latest_contract_no=order.contract_no,
                latest_order_date=order.order_date,
                latest_product_order_quantity=order.product_order_quantity,
                order_count=order_count,
                match_type=match_type,
                match_score=score,
                lines=[
                    CartonOrderHistoryLineOut(
                        line_no=line.line_no,
                        packaging_type=line.packaging_type,
                        paper_quality=line.paper_quality,
                        specification=line.specification,
                        dimension_unit=dimension_unit_for_display(line.dimension_unit, line.specification),
                        usage_quantity=line.usage_quantity,
                        quantity_rule=rule_data(line, reusable=True),
                        net_weight_kg=line.net_weight_kg,
                        gross_weight_kg=line.gross_weight_kg,
                        unit=line.unit,
                        unit_price=line.unit_price,
                        currency=line.currency,
                        price_source=line.price_source,
                        note=line.note,
                        process_note=line.process_note,
                    )
                    for line in lines_by_order[order.id]
                ],
            )
        )
    return suggestions
