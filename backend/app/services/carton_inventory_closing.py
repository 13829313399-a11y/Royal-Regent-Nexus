"""Generate, review, lock and unlock the inventory cost closing."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.carton_procurement import (
    CartonAuditEvent, CartonClosing, CartonInventoryMovement, CartonSupplier,
)
from app.schemas.carton_procurement import (
    CartonClosingGenerateRequest, CartonClosingOut, CartonClosingStatusRequest,
    CartonClosingUnitQuantities, CartonClosingUnlockRequest, CartonInventoryPriceConfirmRequest,
    CartonPricingIssueOut,
)
from app.services.auth import AuthContext
from app.services.carton_inventory_valuation import Valuation, cost_key, load_valuation, value_movements
from app.services.carton_ledger_time import ledger_rows, ledger_time
from app.services.carton_opening_evidence import cutover_ids
from app.services.carton_procurement_shared import (
    MONEY_QUANTUM, normalize_currency, quantity, require_carton_factory,
)


def _period_bounds(period: str) -> tuple[str, str]:
    year, month = (int(part) for part in period.split("-"))
    start = date(year, month, 1)
    end = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    return start.isoformat(), end.isoformat()


def _pricing_issues(valuation: Valuation, customer_code: str, currency: str) -> list[dict]:
    issues = [(row, "盘盈无可用结存成本，请核实盘盈单价" if row.source_type == "STOCKTAKE"
               else "入库单价待核实（原单价为 0）", True) for row in valuation.missing]
    issues += [(row, message, False) for row, message in valuation.errors]
    result = []
    seen = set()
    for row, message, can_price in issues:
        if row.customer_code != customer_code or normalize_currency(row.currency) != currency:
            continue
        if (row.id, message) in seen:
            continue
        seen.add((row.id, message))
        result.append(dict(movement_id=row.id, source_type=row.source_type,
                           contract_no=row.contract_no, paper_quality=row.paper_quality,
                           specification=row.specification, location=row.location,
                           gain_quantity=row.quantity if row.source_type == "STOCKTAKE" and row.quantity > 0 else None,
                           receipt_line_id=row.source_line_id if row.source_type == "RECEIPT" else None,
                           document_no=row.document_no, item_no=row.item_no,
                           packaging_type=row.packaging_type, occurred_at=row.occurred_at,
                           unit=row.unit, currency=currency, message=message, can_price=can_price))
    return result


_CLOSING_FIELDS = ("opening_quantity", "inbound_quantity", "outbound_quantity", "adjustment_quantity", "ending_quantity", "ending_amount")


def _closing_entries(rows, period, *, legacy=False):
    from app.services.carton_inventory_report import flow_category
    start, end = (ledger_time(day) for day in _period_bounds(period))
    openings = cutover_ids(rows)
    by_id = {row.id: row for row in rows}
    for row in rows:
        timestamp = ledger_time(row.occurred_at)
        if timestamp >= end:
            continue
        if timestamp < start or row.id in openings:
            yield row, "opening", row.quantity
            continue
        category = row.movement_type if legacy else flow_category(row, by_id)
        field = {"INBOUND": "inbound", "OUTBOUND": "outbound"}.get(category, "adjustment")
        yield row, field, -row.quantity if field == "outbound" else row.quantity


def _closing_unit_quantities(rows, period, *, legacy=False):
    units = defaultdict(lambda: {field: Decimal(0) for field in _CLOSING_FIELDS[:-1]})
    for row, field, delta in _closing_entries(rows, period, legacy=legacy):
        values = units[row.unit]
        values[field + "_quantity"] += delta
        values["ending_quantity"] += row.quantity
    return [{"unit": unit, **{field: format(quantity(value), "f") for field, value in values.items()}}
            for unit, values in sorted(units.items())]


_CLOSING_SNAPSHOT_EVENTS = ("CLOSING_GENERATED", "INVENTORY_PRICE_CONFIRMED",
                            "INVENTORY_PRICE_CORRECTED", "INVENTORY_MOVEMENT_REVERSED")


def _saved_closing_units(db, closing, context=None):
    if context is not None:
        return context["units"].get(closing.id)
    # Extend existing immutable generation/price evidence; never rewrite a locked row.
    events = db.scalars(select(CartonAuditEvent).where(
        CartonAuditEvent.factory_id == closing.factory_id,
        CartonAuditEvent.event_type.in_(_CLOSING_SNAPSHOT_EVENTS),
        CartonAuditEvent.detail_json.contains(f'"{closing.id}"'),
    ).order_by(CartonAuditEvent.sequence.desc()))
    for event in events:
        snapshots = json.loads(event.detail_json or "{}").get("closing_unit_snapshots", {})
        if closing.id in snapshots:
            return snapshots[closing.id]
    return None


def _closing_current_snapshot(db: Session, closing: CartonClosing, valuation: Valuation, context=None, *, legacy=False) -> dict[str, Decimal]:
    _, end = _period_bounds(closing.period)
    rows = (ledger_rows(db, closing.factory_id, before=end, customer=closing.customer_code) if context is None else
            [row for row in context["rows"] if row.customer_code == closing.customer_code and ledger_time(row.occurred_at) < ledger_time(end)])
    result = {field: Decimal(0) for field in _CLOSING_FIELDS}
    rows = [row for row in rows if normalize_currency(row.currency) == normalize_currency(closing.currency)]
    for row, field, delta in _closing_entries(rows, closing.period, legacy=legacy):
        result[field + "_quantity"] += delta
        result["ending_quantity"] += row.quantity
        result["ending_amount"] += valuation.amounts[row.id]
    result["ending_amount"] = result["ending_amount"].quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)
    return result


def _closing_snapshot_stale(db: Session, closing: CartonClosing, valuation: Valuation, context=None) -> bool:
    saved = _saved_closing_units(db, closing, context)
    rows = [row for row in (context["rows"] if context is not None else ledger_rows(db, closing.factory_id))
            if row.customer_code == closing.customer_code and normalize_currency(row.currency) == normalize_currency(closing.currency)]

    def matches(legacy):
        snapshot = _closing_current_snapshot(db, closing, valuation, context, legacy=legacy)
        return (all(getattr(closing, field) == value for field, value in snapshot.items())
                and (saved is None or saved == _closing_unit_quantities(rows, closing.period, legacy=legacy)))

    # Only a locked snapshot can retain the old all-reversals-as-adjustments convention.
    return not (matches(False) or (closing.status == "LOCKED" and matches(True)))


def _closing_audit_snapshot(closing: CartonClosing) -> dict:
    return {name: getattr(closing, name) for name in (*_CLOSING_FIELDS, "period", "customer_code", "currency",
        "status", "revision", "confirmed_by", "confirmed_at", "locked_by", "locked_at", "generated_at")}


def closing_out(db: Session, closing: CartonClosing, context=None) -> CartonClosingOut:
    if context is None:
        context = _closing_read_context(db, closing.factory_id)
    result = CartonClosingOut.model_validate(closing)
    saved = _saved_closing_units(db, closing, context)
    result.quantities_by_unit = [CartonClosingUnitQuantities(**item) for item in saved or []]
    result.quantity_snapshot_missing = saved is None
    _, end = _period_bounds(closing.period)
    if context is None:
        valuation = load_valuation(db, closing.factory_id, before=end)
    else:
        if end not in context["valuations"]:
            context["valuations"][end] = value_movements(
                [row for row in context["rows"] if ledger_time(row.occurred_at) < ledger_time(end)], context["events"])
        valuation = context["valuations"][end]
    result.snapshot_stale = _closing_snapshot_stale(db, closing, valuation, context)
    if closing.status != "LOCKED":
        result.pricing_issues = [CartonPricingIssueOut(**issue) for issue in
                                 _pricing_issues(valuation, closing.customer_code, closing.currency)]
        result.pricing_issues.extend(_prior_locked_price_issues(db, closing, context))
    return result


def _closing_read_context(db, factory):
    # Serialize header/evidence/ledger reads with all inventory writers. Acquiring
    # the lock expires any ORM header loaded before a concurrent regeneration.
    from app.services.carton_procurement import lock_transaction

    lock_transaction(db, "carton-inventory", factory)
    events = list(db.scalars(select(CartonAuditEvent).where(
        CartonAuditEvent.factory_id == factory).order_by(CartonAuditEvent.sequence.desc())))
    units = {}
    for event in events:
        if event.event_type in _CLOSING_SNAPSHOT_EVENTS:
            for identifier, values in json.loads(event.detail_json or "{}").get("closing_unit_snapshots", {}).items():
                units.setdefault(identifier, values)
    return {"rows": ledger_rows(db, factory), "events": events, "units": units, "valuations": {}}


def closing_outputs(db, closings):
    contexts = {factory: _closing_read_context(db, factory) for factory in sorted({row.factory_id for row in closings})}
    return [closing_out(db, closing, contexts[closing.factory_id]) for closing in closings]


def _prior_locked_price_issues(db: Session, closing: CartonClosing, context=None) -> list[CartonPricingIssueOut]:
    previous = db.scalar(select(CartonClosing).where(
        CartonClosing.factory_id == closing.factory_id,
        CartonClosing.customer_code == closing.customer_code,
        CartonClosing.currency == closing.currency,
        CartonClosing.period < closing.period,
        CartonClosing.status == "LOCKED",
    ).order_by(CartonClosing.period.desc()).limit(1))
    if previous is None:
        return []
    _, end = _period_bounds(previous.period)
    if context is None:
        valuation = load_valuation(db, closing.factory_id, before=end)
    else:
        if end not in context["valuations"]:
            context["valuations"][end] = value_movements(
                [row for row in context["rows"] if ledger_time(row.occurred_at) < ledger_time(end)], context["events"])
        valuation = context["valuations"][end]
    amount = sum((b.amount for key, b in valuation.balances.items()
                  if key[1] == closing.customer_code and key[-1] == closing.currency), Decimal(0))
    if amount.quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP) == previous.ending_amount and not _closing_snapshot_stale(db, previous, valuation, context):
        return []
    return [CartonPricingIssueOut(
        movement_id=previous.id, document_no=f"{previous.period} 已锁账月结", item_no="", packaging_type="",
        occurred_at=f"{previous.period}-01", unit="", currency=closing.currency,
        message="历史锁账数量或金额与当前库存计价不一致，须先单独核对历史账务；系统不会改写已锁账快照",
    )]


def confirm_inventory_price(db: Session, movement_id: str, payload: CartonInventoryPriceConfirmRequest, user: AuthContext) -> None:
    from app.services.carton_procurement import _audit, lock_transaction

    factory_id = require_carton_factory(payload.factory_id)
    lock_transaction(db, "carton-inventory", factory_id)
    # Serialize price decisions with one another; original quantity/price evidence
    # is never overwritten. The existing closing permission guards this action.
    db.execute(update(CartonSupplier).where(CartonSupplier.factory_id == factory_id)
               .values(updated_at=CartonSupplier.updated_at))
    row = db.get(CartonInventoryMovement, movement_id)
    if row is None or row.factory_id != factory_id:
        raise HTTPException(status_code=404, detail="库存流水不存在")
    if row.source_type == "RECEIPT":
        raise HTTPException(409, f"收料行 {row.source_line_id} 请进入核价 / 改价，由双方核对")
    imported = row.source_type == "HISTORY_INVENTORY" and row.movement_type == "ADJUSTMENT" and db.scalar(
        select(CartonAuditEvent.id).where(CartonAuditEvent.factory_id == factory_id,
            CartonAuditEvent.entity_id == row.source_id, CartonAuditEvent.event_type == "HISTORY_INVENTORY_IMPORTED").limit(1))
    gain = row.source_type == "STOCKTAKE" and row.movement_type == "ADJUSTMENT"
    if not (imported or gain) or row.reversal_of_movement_id or db.scalar(select(CartonInventoryMovement.id).where(
            CartonInventoryMovement.factory_id == factory_id, CartonInventoryMovement.reversal_of_movement_id == row.id)):
        raise HTTPException(409, "单边补价仅适用于未冲销的期初库存或已入账盘盈")
    from app.services.carton_supplier_settlement import movement_guard
    movement_guard(db, row)
    if row.quantity <= 0 or row.movement_type == "REVERSAL" or row.unit_price != 0:
        raise HTTPException(status_code=409, detail="仅可核实缺价的期初或盘盈正调整记录")
    from app.services.carton_price_correction import COST_EVENT
    existing = db.scalar(select(CartonAuditEvent.id).where(
        CartonAuditEvent.factory_id == factory_id,
        CartonAuditEvent.entity_type == "carton_inventory_movement",
        CartonAuditEvent.event_type.in_(["INVENTORY_PRICE_CONFIRMED", COST_EVENT]),
        CartonAuditEvent.entity_id == row.id,
    ))
    if existing:
        raise HTTPException(status_code=409, detail="该单价已核实，请刷新月结")
    if gain:
        from app.models.carton_stocktake import CartonStocktake, CartonStocktakeLine
        doc = db.get(CartonStocktake, row.source_id)
        line = db.get(CartonStocktakeLine, row.source_line_id)
        if (not doc or doc.factory_id != factory_id or doc.status != "POSTED"
                or not line or line.factory_id != factory_id or line.stocktake_id != doc.id
                or line.movement_id != row.id or line.difference != row.quantity):
            raise HTTPException(409, "盘盈流水与已入账盘点单不一致，请核对原单")
        # A zero at posting can also mean a provisional average. In that case
        # resolve the original receipts/openings, never override their cost here.
        valuation = load_valuation(db, factory_id)
        if not any(source.id == row.id for source in valuation.missing):
            raise HTTPException(409, "盘盈成本由原库存计价，请核对原库存单价")
        if any(cost_key(source) == cost_key(row) for source, _ in valuation.errors):
            raise HTTPException(409, "盘盈库存有计价异常，请核对原单")
    affected = list(db.scalars(select(CartonClosing).where(
        CartonClosing.factory_id == factory_id, CartonClosing.customer_code == row.customer_code,
        CartonClosing.currency == normalize_currency(row.currency),
        CartonClosing.period >= ledger_time(row.occurred_at).strftime("%Y-%m"),
    )).all())
    if any(c.status == "LOCKED" for c in affected):
        raise HTTPException(status_code=409, detail="补价会影响已锁账月份，须先由主管单独核对历史账务")
    price_event = _audit(db, user, factory_id, "INVENTORY_PRICE_CONFIRMED", "carton_inventory_movement", row.id,
           {"unit_price": payload.unit_price, "zero_price_confirmed": payload.unit_price == 0 and payload.zero_price_confirmed,
            "reason": payload.reason, "document_no": row.document_no, "item_no": row.item_no,
            "currency": row.currency, "unit": row.unit})
    _refresh_unlocked_closings(db, factory_id, affected, price_event, user)
    db.commit()


def _refresh_unlocked_closings(db, factory_id, affected, event, user):
    from app.services.carton_procurement import now_text

    # Corrections require another review of affected unlocked snapshots.
    for closing in affected:
        closing.status = "DRAFT"
        closing.revision += 1
        closing.confirmed_by = closing.confirmed_at = ""
    db.flush()
    unit_snapshots = {}
    for closing in affected:
        _, end = _period_bounds(closing.period)
        valuation = load_valuation(db, factory_id, before=f"{end}T")
        rows = ledger_rows(db, factory_id, before=end, customer=closing.customer_code)
        rows = [row for row in rows if normalize_currency(row.currency) == closing.currency]
        for field, value in _closing_current_snapshot(db, closing, valuation, {"rows": rows}).items():
            setattr(closing, field, value)
        closing.generated_by = user.id
        closing.generated_by_name = user.display_name
        closing.generated_at = now_text()
        unit_snapshots[closing.id] = _closing_unit_quantities(rows, closing.period)
    detail = json.loads(event.detail_json)
    detail["closing_unit_snapshots"] = unit_snapshots
    event.detail_json = json.dumps(detail, ensure_ascii=False, sort_keys=True)


def inventory_month_report(db: Session, factory_id: str, period: str) -> list[dict]:
    """Project posted movements without generating or revising closing records."""
    factory_id = require_carton_factory(factory_id)
    try:
        _, end = _period_bounds(period)
    except ValueError as exc:
        raise HTTPException(422, "请选择有效的报表月份") from exc
    cutoff = ledger_time(end)
    context = _closing_read_context(db, factory_id)
    movements = [row for row in context["rows"] if ledger_time(row.occurred_at) < cutoff]
    valuation = value_movements(movements, context["events"])
    groups = defaultdict(list)
    for row in movements:
        groups[(row.customer_code, normalize_currency(row.currency))].append(row)
    unresolved = {(row.customer_code, normalize_currency(row.currency)) for row in valuation.missing}
    unresolved.update((row.customer_code, normalize_currency(row.currency)) for row, _ in valuation.errors)
    report = []
    for (customer, currency), rows in sorted(groups.items()):
        amount = sum((valuation.amounts[row.id] for row in rows), Decimal(0))
        report.append({
            "customer_code": customer,
            "customer_name": rows[-1].customer_name,
            "currency": currency,
            "quantities_by_unit": _closing_unit_quantities(rows, period),
            "ending_amount": None if (customer, currency) in unresolved else
                format(amount.quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP), "f"),
        })
    return report


def generate_closings(
    db: Session,
    payload: CartonClosingGenerateRequest,
    user: AuthContext,
) -> list[CartonClosing]:
    from app.services.carton_procurement import _audit, _lock_receipt_factory, now_text, uuid4

    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    _, end = _period_bounds(payload.period)
    movements = ledger_rows(db, factory_id, before=end)
    if payload.customer_code:
        movements = [row for row in movements if row.customer_code == payload.customer_code]
    valuation = load_valuation(db, factory_id, before=f"{end}T")
    customer_names: dict[str, str] = {}
    aggregates: dict[tuple[str, str], dict[str, Decimal]] = defaultdict(
        lambda: {
            "opening": Decimal(0),
            "inbound": Decimal(0),
            "outbound": Decimal(0),
            "adjustment": Decimal(0),
            "ending": Decimal(0),
            "amount": Decimal(0),
        }
    )
    for movement, field, delta in _closing_entries(movements, payload.period):
        customer_names[movement.customer_code] = movement.customer_name
        currency = normalize_currency(movement.currency)
        values = aggregates[(movement.customer_code, currency)]
        values[field] += delta
        values["ending"] += movement.quantity
        values["amount"] += valuation.amounts[movement.id]

    timestamp = now_text()
    closings: list[CartonClosing] = []
    previous_snapshots = []
    unit_snapshots = {}
    for (customer_code, currency), values in sorted(aggregates.items()):
        existing = db.scalar(
            select(CartonClosing).where(
                CartonClosing.factory_id == factory_id,
                CartonClosing.period == payload.period,
                CartonClosing.customer_code == customer_code,
                CartonClosing.currency == currency,
            )
        )
        if existing is not None and existing.status == "LOCKED":
            closings.append(existing)
            continue
        if existing is not None:
            previous_snapshots.append({"id": existing.id, **_closing_audit_snapshot(existing)})
        closing = existing or CartonClosing(
            id=f"CCL-{uuid4().hex}",
            factory_id=factory_id,
            period=payload.period,
            customer_code=customer_code,
            customer_name=customer_names[customer_code],
            opening_quantity=Decimal(0),
            inbound_quantity=Decimal(0),
            outbound_quantity=Decimal(0),
            adjustment_quantity=Decimal(0),
            ending_quantity=Decimal(0),
            ending_amount=Decimal(0),
            currency=currency,
            status="DRAFT",
            revision=1,
            generated_by=user.id,
            generated_by_name=user.display_name,
            generated_at=timestamp,
            confirmed_by="",
            confirmed_at="",
            locked_by="",
            locked_at="",
        )
        if existing is not None:
            closing.revision += 1
            closing.confirmed_by = closing.confirmed_at = ""
        closing.customer_name = customer_names[customer_code]
        closing.currency = currency
        closing.opening_quantity = quantity(values["opening"])
        closing.inbound_quantity = quantity(values["inbound"])
        closing.outbound_quantity = quantity(values["outbound"])
        closing.adjustment_quantity = quantity(values["adjustment"])
        closing.ending_quantity = quantity(values["ending"])
        closing.ending_amount = values["amount"].quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)
        closing.status = "DRAFT"
        closing.generated_by = user.id
        closing.generated_by_name = user.display_name
        closing.generated_at = timestamp
        if existing is None:
            db.add(closing)
        closings.append(closing)
        unit_snapshots[closing.id] = _closing_unit_quantities(
            [row for row in movements if row.customer_code == customer_code and normalize_currency(row.currency) == currency],
            closing.period,
        )
    _audit(
        db,
        user,
        factory_id,
        "CLOSING_GENERATED",
        "carton_closing_period",
        payload.period,
        {
            "closing_count": len(closings),
            "previous_snapshots": previous_snapshots,
            "closing_unit_snapshots": unit_snapshots,
            "customer_code": payload.customer_code or "",
            "currencies": sorted({closing.currency for closing in closings}),
        },
    )
    db.commit()
    return closings


def list_closings(
    db: Session,
    factory_id: str,
    *,
    period: str = "",
    customer_code: str = "",
) -> list[CartonClosing]:
    from app.services.carton_procurement import lock_transaction

    lock_transaction(db, "carton-inventory", factory_id)
    query = select(CartonClosing).where(CartonClosing.factory_id == factory_id)
    if period:
        query = query.where(CartonClosing.period == period)
    if customer_code:
        query = query.where(CartonClosing.customer_code == customer_code)
    return list(
        db.scalars(
            query.order_by(
                CartonClosing.period.desc(),
                CartonClosing.customer_name,
                CartonClosing.currency,
            )
        ).all()
    )


def unlock_closing(db: Session, closing_id: str, payload: CartonClosingUnlockRequest, user: AuthContext) -> CartonClosing:
    from app.services.carton_procurement import _audit, _lock_receipt_factory

    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    closing = db.get(CartonClosing, closing_id)
    if closing is None or closing.factory_id != factory_id:
        raise HTTPException(status_code=404, detail="月结记录不存在")
    if closing.status != "LOCKED" or closing.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="月结状态或版本已变化，请刷新后重试")
    later = db.scalar(select(CartonClosing).where(
        CartonClosing.factory_id == factory_id, CartonClosing.customer_code == closing.customer_code,
        CartonClosing.currency == closing.currency, CartonClosing.period > closing.period,
        CartonClosing.status == "LOCKED",
    ).order_by(CartonClosing.period.desc()).limit(1))
    if later:
        raise HTTPException(status_code=409, detail=f"{later.period} 已最终锁账，请先从最新月份依次解锁，避免后续账目失去核对依据")
    before = _closing_audit_snapshot(closing)
    closing.status = "DRAFT"
    closing.revision += 1
    closing.confirmed_by = closing.confirmed_at = ""
    closing.locked_by = closing.locked_at = ""
    _audit(db, user, factory_id, "CLOSING_UNLOCKED", "carton_closing", closing.id,
           {"reason": payload.reason, "before": before, "after_status": "DRAFT", "period": closing.period,
            "customer_code": closing.customer_code, "currency": closing.currency})
    db.commit()
    db.refresh(closing)
    return closing


def update_closing_status(
    db: Session,
    closing_id: str,
    payload: CartonClosingStatusRequest,
    user: AuthContext,
) -> CartonClosing:
    from app.services.carton_procurement import _audit, _lock_receipt_factory, business_now, now_text

    factory_id = require_carton_factory(payload.factory_id)
    _lock_receipt_factory(db, factory_id)
    closing = db.get(CartonClosing, closing_id)
    if closing is None or closing.factory_id != factory_id:
        raise HTTPException(status_code=404, detail="月结记录不存在")
    if closing.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="月结记录已更新，请刷新后重试")
    transitions = {"DRAFT": "PENDING", "PENDING": "CONFIRMED", "CONFIRMED": "LOCKED"}
    if transitions.get(closing.status) != payload.status:
        raise HTTPException(status_code=409, detail="月结状态必须依次经过待核对、已确认和锁账")
    if payload.status == "LOCKED" and closing.period >= business_now().strftime("%Y-%m"):
        raise HTTPException(status_code=409, detail="该月份尚未结束，只能核对确认，不能最终锁账；不影响正常收发货")
    if payload.status in {"CONFIRMED", "LOCKED"}:
        _, end = _period_bounds(closing.period)
        valuation = load_valuation(db, factory_id, before=f"{end}T")
        issues = _pricing_issues(valuation, closing.customer_code, closing.currency)
        if issues:
            summary = "；".join(f"{item['document_no']} / {item['item_no']}：{item['message']}" for item in issues[:5])
            raise HTTPException(status_code=409, detail=f"存在 {len(issues)} 项计价问题，不能确认或锁账。{summary}")
        historical_issues = _prior_locked_price_issues(db, closing)
        if historical_issues:
            raise HTTPException(status_code=409, detail=historical_issues[0].message)
        if _saved_closing_units(db, closing) is None:
            raise HTTPException(status_code=409, detail="旧月结尚未保存分单位数量，请重新生成草稿后核对")
        if _closing_snapshot_stale(db, closing, valuation):
            raise HTTPException(status_code=409, detail="核对快照的数量或金额已变化，请重新生成草稿并核对确认后再操作")
    timestamp = now_text()
    closing.status = payload.status
    closing.revision += 1
    if payload.status == "CONFIRMED":
        closing.confirmed_by = user.id
        closing.confirmed_at = timestamp
    elif payload.status == "LOCKED":
        closing.locked_by = user.id
        closing.locked_at = timestamp
    _audit(
        db,
        user,
        factory_id,
        f"CLOSING_{payload.status}",
        "carton_closing",
        closing.id,
        {
            "period": closing.period,
            "customer_code": closing.customer_code,
            "currency": closing.currency,
        },
    )
    db.commit()
    db.refresh(closing)
    return closing
