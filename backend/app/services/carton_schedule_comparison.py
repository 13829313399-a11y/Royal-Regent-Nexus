"""Order and schedule comparisons. Never infer a change from the mere arrival of a newer file."""
from datetime import date
from decimal import Decimal, InvalidOperation
import json

from sqlalchemy import or_, select

from app.models.carton_procurement import CartonAuditEvent
from app.services.carton_schedule_decisions import differing_values, purchase_identity, row_dates, valid_dates


def creation_evidence(db, factory, orders):
    audit = CartonAuditEvent
    events = db.execute(select(audit.entity_id, audit.sequence, audit.detail_json).where(
        audit.factory_id == factory, audit.entity_type == "carton_order", audit.entity_id.in_(orders.keys()),
        audit.event_type == "ORDER_CREATED"))
    origins, missing = {}, {}
    for identifier, sequence, raw in events:
        missing[identifier] = sequence
        try:
            result = json.loads(raw)["request"]["result"]
        except (KeyError, TypeError, ValueError):
            continue
        if isinstance(result, dict) and result.get("id") == identifier and result.get("factory_id") == factory:
            origins[identifier] = sequence, result
            del missing[identifier]
    if not missing:
        return origins

    # Group and schedule batch creates retain the full results on their parent event.
    # Keep the individual creation sequence as the cut-off for the earlier schedule.
    batches = db.scalars(select(audit.detail_json).where(
        audit.factory_id == factory, audit.sequence > min(missing.values()),
        audit.event_type.in_(("ORDER_GROUP_CREATED", "SCHEDULE_BATCH_ORDERS_CREATED")),
        or_(*(audit.detail_json.contains(identifier, autoescape=True) for identifier in missing))))
    for raw in batches:
        try:
            results = json.loads(raw)["orders"]
        except (KeyError, TypeError, ValueError):
            continue
        if not isinstance(results, list):
            continue
        for result in results:
            if not isinstance(result, dict) or result.get("factory_id") != factory:
                continue
            identifier = result.get("id")
            if isinstance(identifier, str) and identifier in missing:
                origins[identifier] = missing[identifier], result
    return origins


def _number(value):
    try:
        parsed = Decimal(str(value))
        return parsed if parsed.is_finite() else None
    except (ValueError, InvalidOperation):
        return None


def _baseline(decisions, key, evidence):
    history = decisions.history[key]
    if not evidence:
        return None
    sequence, original = evidence
    previous = next((row for _, seq, row in history if seq and seq < sequence), None)
    if (not previous or history[0][2].get("schedule_identity_duplicate") or previous.get("schedule_identity_duplicate") or previous.get("legacy_match_stale")
            or not all(purchase_identity(original))
            or purchase_identity(original) != purchase_identity(previous, source=True)
            or purchase_identity(original) != purchase_identity(history[0][2], source=True)):
        return None
    signature = purchase_identity(original)
    if not (history[0][1] and history[0][1] != sequence):
        return None
    if (key, original["id"]) not in decisions.links_at:
        for other in decisions.source_claims[signature] - {key}:
            prior = next((r for _, seq, r in decisions.history[other] if seq and seq < sequence), None)
            if prior and purchase_identity(prior, source=True) == signature:
                return None
    return original, previous, history[0][1] > sequence


def _timing(baseline, field, current, scheduled):
    if not baseline or scheduled is None:
        return []
    original, previous, newer = baseline
    if field == "quantity":
        initial = _number(original.get("product_order_quantity"))
        prior = _number(previous.get("quantity"))
    else:
        initial_dates = valid_dates(original.get("customer_due_date"))
        initial = initial_dates[0] if len(initial_dates) == 1 else None
        dates = row_dates(previous, "customer_due_date")
        prior = dates[0] if len(dates) == 1 else None
    if initial is None or prior is None or (prior != scheduled and not newer):
        return []
    facts = []
    if initial != prior:
        facts.append("at_creation")
    if prior != scheduled:
        facts.append("schedule_changed")
    if initial != current:
        facts.append("order_changed")
    return facts


def comparison_fields(order, row, baseline=None):
    fields = []
    qty, dates = differing_values(order, row)
    ordered = order.product_order_quantity
    if qty is not None:
        fields.append(dict(field="quantity", schedule=format(qty, "f"), order=format(ordered, "f"),
                           delta=format(ordered - qty, "f"),
                           timing=_timing(baseline, "quantity", ordered, qty)))
    due = order.customer_due_date
    if dates:
        single = dates[0] if len(dates) == 1 and valid_dates(due) == [due] else None
        days = (date.fromisoformat(due) - date.fromisoformat(single)).days if single else None
        fields.append(dict(field="customer_due_date", schedule=" / ".join(dates), order=due, delta=days,
                           timing=_timing(baseline, "customer_due_date", due, single)))
    return fields


def comparison(order, decisions, key, evidence, decision):
    batch, _, row = decisions.history[key][0]
    fields = comparison_fields(order, row, _baseline(decisions, key, evidence))
    return dict(imported_at=batch.created_at, sheet=row.get("source_sheet"), row=row.get("source_row"),
                fields=fields, changes=(decision or {}).get("changes", []))
