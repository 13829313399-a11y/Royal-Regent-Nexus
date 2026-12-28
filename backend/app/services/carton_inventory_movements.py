"""Stock movements, balances, order returns and inventory corrections."""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.carton_procurement import (
    CartonAuditEvent, CartonInventoryMovement, CartonOrder, CartonOrderLine, CartonReceipt,
)
from app.schemas.carton_procurement import (
    CartonInventoryBalanceOut, CartonInventoryBulkCreate, CartonInventoryFlowSummaryOut,
    CartonInventoryMovementCreate, CartonInventoryMovementOut, CartonInventoryRelocateRequest,
    CartonInventoryReversalRequest, CartonOrderStockReturnRequest, CartonWorkshopReturnRequest,
)
from app.services import carton_master as master_data, carton_positions as positions
from app.services.auth import AuthContext, can
from app.services.carton_dimensions import dimension_unit_for_display
from app.services.carton_inventory_valuation import cost_key, load_valuation
from app.services.carton_ledger_time import ledger_time, ordered_ledger_rows
from app.services.carton_opening_evidence import latest_inbound_dates
from app.services.carton_order_entry import _order_lines, get_order_by_no
from app.services.carton_procurement_shared import (
    CARTON_DEPARTMENTS, QUANTITY_QUANTUM, paper_item_no, quantity, require_carton_factory,
)


def _movement_key(movement: CartonInventoryMovement) -> str:
    return positions.inventory_key(movement)


def _inventory_balance_for_key(
    db: Session,
    factory_id: str,
    movement_key: str,
) -> Decimal:
    return sum(
        (
            row.quantity
            for row in db.scalars(
                select(CartonInventoryMovement).where(
                    CartonInventoryMovement.factory_id == factory_id
                )
            ).all()
            if _movement_key(row) == movement_key
        ),
        Decimal(0),
    )


def _movement_out(movement: CartonInventoryMovement, balance: Decimal, *, return_dates=None, units=None) -> CartonInventoryMovementOut:
    from app.services.carton_return_dates import info
    return CartonInventoryMovementOut(
        **{
            column: getattr(movement, column)
            for column in CartonInventoryMovementOut.model_fields
            if column not in {"dimension_unit", "balance", "cost_status", "cost_currency", "cost_amount", "cost_unit_price", "return_date", "return_date_basis", "return_posting_date"}
        },
        **info(movement, return_dates or {}),
        dimension_unit=(units or {}).get(movement.order_line_id) or None,
        balance=quantity(balance),
    )


def list_movements(
    db: Session,
    factory_id: str,
    *,
    customer_code: str = "",
    search: str = "",
    limit: int = 100,
    offset: int = 0,
) -> tuple[int, list[CartonInventoryMovementOut]]:
    all_rows = ordered_ledger_rows(db, factory_id)
    from app.services.carton_dimensions import stock_line_units
    units = stock_line_units(db, factory_id, all_rows)
    from app.services.carton_return_dates import dates
    return_dates = dates(db, factory_id)
    balances: dict[str, Decimal] = defaultdict(Decimal)
    with_balances: list[CartonInventoryMovementOut] = []
    normalized_search = search.lower()
    for row in all_rows:
        key = _movement_key(row)
        balances[key] += row.quantity
        if customer_code and row.customer_code != customer_code:
            continue
        if normalized_search and normalized_search not in " ".join(
            (
                row.document_no,
                row.customer_name,
                row.contract_no,
                row.item_no,
                row.packaging_type,
                row.paper_quality,
                row.specification,
                row.location,
            )
        ).lower():
            continue
        with_balances.append(_movement_out(row, balances[key], return_dates=return_dates, units=units))
    with_balances.reverse()
    return len(with_balances), with_balances[offset : offset + limit]


def _inventory_locations(db: Session, factory_id: str) -> dict[str, tuple[str, int]]:
    locations: dict[str, tuple[str, int]] = {}
    for event in db.scalars(
        select(CartonAuditEvent).where(
            CartonAuditEvent.factory_id == factory_id,
            CartonAuditEvent.event_type == "INVENTORY_LOCATION_CHANGED",
        ).order_by(CartonAuditEvent.sequence)
    ):
        detail = json.loads(event.detail_json)
        reference = db.get(CartonInventoryMovement, detail.get("reference_movement_id", ""))
        key = _movement_key(reference) if reference is not None and reference.factory_id == factory_id else detail.get("inventory_key")
        if key:
            locations[key] = (detail["to_location"], event.sequence)
    return locations


def inventory_balances(
    db: Session,
    factory_id: str,
    *,
    customer_code: str = "",
) -> list[CartonInventoryBalanceOut]:
    rows = ordered_ledger_rows(db, factory_id)
    totals: dict[str, Decimal] = defaultdict(Decimal)
    latest: dict[str, CartonInventoryMovement] = {}
    latest_inbound = latest_inbound_dates(db, factory_id, rows)
    locations = _inventory_locations(db, factory_id)
    physical_locations = defaultdict(list)
    for position in positions.position_balances(db, factory_id):
        if position.balance > 0:
            physical_locations[position.inventory_key].append(position.latest_location)
    for key, labels in physical_locations.items():
        summary = labels[0] if len(labels) == 1 else f"{len(labels)} 个仓位（详见分仓明细）"
        locations[key] = (summary, locations.get(key, ("", 0))[1])
    for row in rows:
        if customer_code and row.customer_code != customer_code:
            continue
        key = _movement_key(row)
        totals[key] += row.quantity
        latest[key] = row
    from app.services.carton_dimensions import stock_line_units
    units = stock_line_units(db, factory_id, latest.values())
    return [
        CartonInventoryBalanceOut(
            dimension_unit=units.get(row.order_line_id) or None,
            inventory_key=key,
            factory_id=row.factory_id,
            customer_code=row.customer_code,
            customer_name=row.customer_name,
            contract_no=row.contract_no,
            item_no=row.item_no,
            order_line_id=row.order_line_id,
            packaging_type=row.packaging_type,
            paper_quality=row.paper_quality,
            specification=row.specification,
            unit=row.unit,
            balance=quantity(totals[key]),
            latest_location=locations.get(key, (row.location, 0))[0],
            location_revision=locations.get(key, (row.location, 0))[1],
            latest_movement_id=row.id,
            latest_document_no=row.document_no,
            latest_movement_at=row.occurred_at,
            latest_inbound_at=latest_inbound.get(key),
        )
        for key, row in latest.items()
    ]


def relocate_inventory(db: Session, payload: CartonInventoryRelocateRequest, user: AuthContext) -> CartonInventoryBalanceOut:
    # Compatibility for older clients: only an unambiguous whole-position move.
    from app.services.carton_procurement import _lock_receipt_factory, uuid4
    from app.schemas.carton_positions import PositionTransfer
    _lock_receipt_factory(db, payload.factory_id)
    reference = db.get(CartonInventoryMovement, payload.reference_movement_id)
    if reference is None or reference.factory_id != payload.factory_id:
        raise HTTPException(404, "库存结存记录不存在")
    positions.seed_unallocated(db, payload.factory_id)
    matches = [row for row in positions.position_balances(db, payload.factory_id)
               if row.inventory_key == _movement_key(reference) and row.balance > 0]
    if len(matches) != 1:
        raise HTTPException(409, "该库存已分仓，请刷新页面后按具体仓位调仓")
    source = matches[0]
    legacy_revision = _inventory_locations(db, payload.factory_id).get(source.inventory_key, ("", 0))[1]
    if legacy_revision != payload.expected_location_revision:
        raise HTTPException(409, "仓位已更新，请刷新后操作")
    from app.models.carton_positions import CartonLocation
    target = db.scalar(select(CartonLocation).where(CartonLocation.factory_id == payload.factory_id,
        CartonLocation.warehouse == "默认仓", CartonLocation.bin_code == payload.location.strip().upper()))
    if target is None:
        master_data.require_manage(db, user, payload.factory_id, "默认仓")
        target = positions.create_location(db, payload.factory_id, "默认仓", payload.location)
    positions.transfer(db, PositionTransfer(factory_id=payload.factory_id, request_id=uuid4().hex,
        position_key=source.position_key, expected_position_revision=source.position_revision,
        location_id=target.id, quantity=source.balance, note=payload.note), user)
    # Transfer commits its own transaction. Read the resulting balance and cost
    # together under the same lock used by the normal balance endpoint.
    from app.services.carton_inventory_money import annotate_balances
    _lock_receipt_factory(db, payload.factory_id)
    balances = annotate_balances(db, payload.factory_id, inventory_balances(db, payload.factory_id))
    return next(row for row in balances if row.inventory_key == source.inventory_key)


def _prepare_inventory_movement(
    db: Session,
    payload: CartonInventoryMovementCreate,
    user: AuthContext,
) -> tuple[CartonInventoryMovement, Decimal, CartonAuditEvent]:
    from app.services.carton_procurement import _audit, _ensure_period_open, now_text, uuid4

    factory_id = require_carton_factory(payload.factory_id)
    if payload.movement_type == "ADJUSTMENT":
        raise HTTPException(409, "库存账实差异请从“库存管理 → 库存盘点”按仓位登记实盘数量。")
    from app.services.carton_order_split import PREFIX, target_origin
    if payload.order_line_id and payload.order_line_id.startswith(PREFIX):
        if not target_origin(db, factory_id, payload.order_line_id):
            raise HTTPException(404, "拆分库存不属于当前厂区")
        reference = db.scalar(select(CartonInventoryMovement).where(CartonInventoryMovement.factory_id == factory_id,
            CartonInventoryMovement.order_line_id == payload.order_line_id).order_by(CartonInventoryMovement.occurred_at.desc(), CartonInventoryMovement.id.desc()))
        if not reference:
            raise HTTPException(404, "拆分库存尚未由仓库确认")
        payload = payload.model_copy(update={"order_line_id": None, "reference_movement_id": reference.id})
    order_line: CartonOrderLine | None = None
    reference: CartonInventoryMovement | None = None
    if payload.order_line_id:
        order_line = db.get(CartonOrderLine, payload.order_line_id)
        if order_line is None or order_line.factory_id != factory_id:
            raise HTTPException(status_code=404, detail="纸箱订单明细不存在")
        order = db.get(CartonOrder, order_line.order_id)
        if order is None:
            raise HTTPException(status_code=409, detail="纸箱订单主记录不存在")
        movement_key = order_line.id
        customer_code = order.customer_code
        customer_name = order.customer_name
        contract_no = order.contract_no
        item_no = paper_item_no(order, order_line)
        packaging_type = order_line.packaging_type
        paper_quality = order_line.paper_quality
        specification = order_line.specification
        unit = order_line.unit
        unit_price = order_line.unit_price
        currency = order_line.currency
    else:
        reference = db.get(CartonInventoryMovement, payload.reference_movement_id)
        if reference is None or reference.factory_id != factory_id:
            raise HTTPException(status_code=404, detail="库存结存引用流水不存在")
        movement_key = _movement_key(reference)
        customer_code = reference.customer_code
        customer_name = reference.customer_name
        contract_no = reference.contract_no
        item_no = reference.item_no
        packaging_type = reference.packaging_type
        paper_quality = reference.paper_quality
        specification = reference.specification
        unit = reference.unit
        unit_price = reference.unit_price
        currency = reference.currency
    timestamp = now_text()
    _ensure_period_open(db, factory_id, customer_code, timestamp)
    current = _inventory_balance_for_key(db, factory_id, movement_key)
    current_location = _inventory_locations(db, factory_id).get(movement_key)
    signed_quantity = -payload.quantity
    if current < payload.quantity:
        raise HTTPException(status_code=409, detail="库存不足，不能出库")
    movement_id = f"CIM-{uuid4().hex}"
    movement = CartonInventoryMovement(
        id=movement_id,
        factory_id=factory_id,
        order_line_id=order_line.id if order_line is not None else reference.order_line_id,
        customer_code=customer_code,
        customer_name=customer_name,
        contract_no=contract_no,
        item_no=item_no,
        packaging_type=packaging_type,
        paper_quality=paper_quality,
        specification=specification,
        movement_type=payload.movement_type,
        quantity=quantity(signed_quantity),
        unit=unit,
        unit_price=unit_price,
        currency=currency,
        location=current_location[0] if current_location else payload.location or (reference.location if reference is not None else ""),
        document_no=payload.document_no,
        source_type="MANUAL",
        source_id=movement_id,
        source_line_id=movement_id,
        reversal_of_movement_id=None,
        reason=payload.reason,
        issue_kind=payload.issue_kind,
        workshop_id=payload.workshop_id,
        workshop_name=master_data.workshop_snapshot(db, factory_id, payload.workshop_id),
        actor_user_id=user.id,
        actor_name=user.display_name,
        occurred_at=timestamp,
    )
    movement.unit_price = _issue_cost_price(db, movement)
    from app.services.carton_supplier_settlement import movement_guard, return_supplier
    if movement.issue_kind == "RETURN" and not movement.order_line_id:
        from app.services.carton_opening_evidence import prepare_return
        prepare_return(db, movement, payload, user)
    if movement.issue_kind == "RETURN" and not return_supplier(db, movement):
        raise HTTPException(status_code=409, detail="该库存无法确定供应商，暂不能登记退供应商；请先核实原收料来源。库存尚未扣减。")
    from app.services import carton_return_dates
    return_day = carton_return_dates.require_date(payload.return_date) if carton_return_dates.is_return(movement) else None
    movement_guard(db, movement, return_date=return_day)
    positions.post(db, movement, location_id=payload.location_id, legacy_location=movement.location)
    if return_day:
        carton_return_dates.record(db, user, movement, return_day, reason=payload.reason)
        from app.services.carton_return_collaboration import open_return
        open_return(db, user, movement)
    event = _audit(db, user, factory_id, "INVENTORY_MOVEMENT_CREATED", "carton_inventory_movement", movement.id, {"movement_type": movement.movement_type, "quantity": movement.quantity})
    return movement, quantity(current + signed_quantity), event


def _issue_cost_price(db: Session, movement: CartonInventoryMovement) -> Decimal:
    valuation = load_valuation(db, movement.factory_id)
    key = cost_key(movement)
    balance = valuation.balances.get(key)
    if not balance or balance.quantity < abs(movement.quantity):
        raise HTTPException(status_code=409, detail="当前物料、单位和币种的计价库存不足")
    if any(cost_key(row) == key for row, _ in valuation.errors):
        raise HTTPException(status_code=409, detail="该物料历史计价异常，请先核对后再出库或调整")
    return (balance.amount / balance.quantity).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)


def _inventory_request(
    db: Session,
    payload: CartonInventoryMovementCreate | CartonInventoryBulkCreate | CartonOrderStockReturnRequest | CartonWorkshopReturnRequest,
    user: AuthContext,
    kind: str,
) -> tuple[str, str, list[CartonInventoryMovementOut] | None]:
    from app.services.carton_procurement import _lock_receipt_factory

    factory_id = require_carton_factory(payload.factory_id)
    # Serialize lookup and write together, including retries after timeout/restart.
    _lock_receipt_factory(db, factory_id)
    scope = json.dumps([factory_id, user.id, payload.request_id], separators=(",", ":"))
    event_id = f"CAE-REQ-{hashlib.sha256(scope.encode()).hexdigest()}"

    def canonical(value):
        if isinstance(value, Decimal):
            return format(value.quantize(QUANTITY_QUANTUM), "f")
        if isinstance(value, dict):
            return {key: canonical(item) for key, item in value.items()}
        if isinstance(value, list):
            return [canonical(item) for item in value]
        return value

    body = canonical(payload.model_dump(exclude={"request_id"}))
    for item in [body, *body.get("items", [])]:
        for field in ("original_supplier", "original_document_no"):
            if not item.get(field):
                item.pop(field, None)
    if body.get("return_date") is None:
        body.pop("return_date", None)  # Preserve successful pre-date request fingerprints.
    fingerprint = hashlib.sha256(json.dumps([kind, body], sort_keys=True, separators=(",", ":"),
                                            ensure_ascii=False).encode()).hexdigest()
    previous = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.id == event_id))
    if previous is None:
        return event_id, fingerprint, None
    evidence = json.loads(previous.detail_json).get("request", {})
    if evidence.get("fingerprint") != fingerprint:
        raise HTTPException(status_code=409, detail="本次提交标识已用于不同的库存操作，请核对原操作结果")
    return event_id, fingerprint, [CartonInventoryMovementOut.model_validate(row) for row in evidence["result"]]


def _record_inventory_request(
    event: CartonAuditEvent,
    event_id: str,
    fingerprint: str,
    result: list[CartonInventoryMovementOut],
) -> None:
    # Add retry evidence to the existing business audit, atomically with its movements.
    # The audit's unique ID is the durable request receipt; no extra visible log entry.
    event.id = event_id
    detail = json.loads(event.detail_json)
    detail["request"] = {"fingerprint": fingerprint, "result": [row.model_dump(mode="json") for row in result]}
    event.detail_json = json.dumps(detail, ensure_ascii=False, sort_keys=True)


def create_inventory_movement(
    db: Session,
    payload: CartonInventoryMovementCreate,
    user: AuthContext,
) -> CartonInventoryMovementOut:
    event_id, fingerprint, replay = _inventory_request(db, payload, user, "single")
    if replay is not None:
        db.commit()
        return replay[0]
    movement, balance, event = _prepare_inventory_movement(db, payload, user)
    from app.services.carton_return_dates import dates
    result = _movement_out(movement, balance, return_dates=dates(db, payload.factory_id))
    _record_inventory_request(event, event_id, fingerprint, [result])
    db.commit()
    return result


def create_inventory_movements_bulk(
    db: Session,
    payload: CartonInventoryBulkCreate,
    user: AuthContext,
) -> list[CartonInventoryMovementOut]:
    event_id, fingerprint, replay = _inventory_request(db, payload, user, "bulk")
    if replay is not None:
        db.commit()
        return replay
    return _post_inventory_movements_bulk(db, payload, user, event_id, fingerprint)


def _post_inventory_movements_bulk(
    db: Session,
    payload: CartonInventoryBulkCreate,
    user: AuthContext,
    event_id: str,
    fingerprint: str,
) -> list[CartonInventoryMovementOut]:
    from app.services.carton_procurement import _audit

    factory_id = require_carton_factory(payload.factory_id)
    prepared: list[tuple[CartonInventoryMovement, Decimal, CartonAuditEvent]] = []
    for item in payload.items:
        prepared.append(
            _prepare_inventory_movement(
                db,
                CartonInventoryMovementCreate(
                    request_id=payload.request_id,
                    factory_id=factory_id,
                    order_line_id=item.order_line_id,
                    reference_movement_id=item.reference_movement_id,
                    original_supplier=item.original_supplier, original_document_no=item.original_document_no,
                    movement_type="OUTBOUND",
                    quantity=item.quantity,
                    location=item.location,
                    location_id=item.location_id,
                    issue_kind=payload.issue_kind,
                    return_date=payload.return_date,
                    workshop_id=item.workshop_id or payload.workshop_id,
                    document_no=payload.document_no,
                    reason=payload.reason,
                ),
                user,
            )
        )
        db.flush()
    event = _audit(
        db,
        user,
        factory_id,
        "INVENTORY_BULK_OUTBOUND_CREATED",
        "carton_inventory_batch",
        payload.document_no,
        {
            "reason": payload.reason,
            "movement_ids": [movement.id for movement, _, _ in prepared],
            "line_count": len(prepared),
        },
    )
    from app.services.carton_return_dates import dates
    return_dates = dates(db, factory_id)
    result = [_movement_out(movement, balance, return_dates=return_dates) for movement, balance, _ in prepared]
    _record_inventory_request(event, event_id, fingerprint, result)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="批量出库流水冲突，请刷新库存后重试") from exc
    return result


def _require_order_stock_return_permissions(user: AuthContext, factory_id: str) -> None:
    if not all(any(can(user, f"carton_procurement:{permission}", factory_id, department)
                   for department in CARTON_DEPARTMENTS) for permission in ("read", "order_write", "inventory_write")):
        raise HTTPException(403, "订单退货须具备本厂订单和库存操作权限")


def _stock_return_order(db: Session, user: AuthContext, factory_id: str, order_no: str) -> CartonOrder:
    from app.services.carton_procurement import ensure_customer_operation

    _require_order_stock_return_permissions(user, factory_id)
    order = get_order_by_no(db, factory_id, order_no)
    ensure_customer_operation(db, user, factory_id, order.customer_code)
    return order


def _order_stock_return_preview(db: Session, order: CartonOrder) -> dict:
    from app.services.carton_supplier_settlement import return_supplier

    blockers: list[str] = []
    lines: list[dict] = []
    evidence = []
    if order.status not in {"PARTIALLY_RECEIVED", "COMPLETED"}:
        blockers.append("只有已发生入库的订单可退货")
    else:
        papers = {line.id: line for line in _order_lines(db, order.id)}
        supplier_check: dict[str, bool] = {}
        balances = [row for row in positions.position_balances(db, order.factory_id, order.customer_code)
                    if row.inventory_key in papers and row.balance > 0]
        balances.sort(key=lambda row: (papers[row.inventory_key].line_no, row.latest_location, row.location_id))
        for position in balances:
            paper = papers[position.inventory_key]
            if paper.id not in supplier_check:
                movement = db.get(CartonInventoryMovement, position.latest_movement_id)
                supplier_check[paper.id] = bool(movement and return_supplier(db, movement))
            line_blockers = [] if supplier_check[paper.id] else ["供应商来源未核实，请先核对原收料"]
            line = {
                "order_line_id": paper.id,
                "location_id": position.location_id,
                "location_label": position.latest_location,
                "packaging_type": paper.packaging_type,
                "paper_quality": paper.paper_quality,
                "specification": paper.specification,
                "dimension_unit": dimension_unit_for_display(paper.dimension_unit, paper.specification),
                "unit": paper.unit,
                "safe_quantity": format(quantity(0 if line_blockers else position.balance), "f"),
                "blockers": line_blockers,
            }
            lines.append(line)
            evidence.append([line, position.position_revision])
        if not lines:
            blockers.append("本单暂无可退库存，请核对已确认入库数量及仓位")
    fingerprint = hashlib.sha256(json.dumps([order.id, order.revision, evidence],
                                            ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return {
        "order_no": order.order_no, "revision": order.revision, "status": order.status,
        "source_fingerprint": fingerprint, "blockers": blockers, "lines": lines,
    }


def preview_order_stock_return(db: Session, factory_id: str, order_no: str, user: AuthContext) -> dict:
    factory_id = require_carton_factory(factory_id)
    return _order_stock_return_preview(db, _stock_return_order(db, user, factory_id, order_no))


def submit_order_stock_return(
    db: Session, order_no: str, payload: CartonOrderStockReturnRequest, user: AuthContext, *, refresh_actor,
) -> list[CartonInventoryMovementOut]:
    from app.services.carton_procurement import _lock_receipt_factory
    from app.services.identity_policy import lock_mutation
    from app.services.carton_return_dates import require_date

    factory_id = require_carton_factory(payload.factory_id)
    _require_order_stock_return_permissions(user, factory_id)
    lock_mutation(db)
    _lock_receipt_factory(db, factory_id)
    user = refresh_actor()
    order = _stock_return_order(db, user, factory_id, order_no)
    event_id, fingerprint, replay = _inventory_request(db, payload, user, f"order-stock-return:{order.id}")
    if replay is not None:
        db.commit()
        return replay

    preview = _order_stock_return_preview(db, order)
    if order.revision != payload.expected_revision or preview["source_fingerprint"] != payload.source_fingerprint:
        raise HTTPException(409, "订单或仓位库存已变化，请重新核对，本次未扣减库存")
    positions_by_key = {(line["order_line_id"], line["location_id"]): Decimal(line["safe_quantity"])
                        for line in preview["lines"]}
    if any(line.quantity > positions_by_key.get((line.order_line_id, line.location_id), Decimal(0))
           for line in payload.lines):
        raise HTTPException(409, "所选纸品或仓位的可退库存不足，请重新核对")

    batch = CartonInventoryBulkCreate(
        factory_id=factory_id, request_id=payload.request_id, document_no=f"RET-{order.order_no}-{event_id[-20:]}",
        reason=payload.reason, issue_kind="RETURN", return_date=require_date(payload.return_date),
        items=payload.model_dump()["lines"],
    )
    return _post_inventory_movements_bulk(db, batch, user, event_id, fingerprint)


def list_inventory_flow_summary(
    db: Session,
    factory_id: str,
    *,
    customer_code: str = "",
    date_from: str = "",
    date_to: str = "",
) -> list[CartonInventoryFlowSummaryOut]:
    reversed_receipts = set(db.scalars(select(CartonReceipt.id).where(
        CartonReceipt.factory_id == factory_id, CartonReceipt.status == "REVERSED")))
    groups = {}
    rows = ordered_ledger_rows(db, factory_id)
    usage = {m.id for m in rows if m.movement_type == "OUTBOUND" and m.issue_kind == "USAGE"}
    for row in rows:
        day = ledger_time(row.occurred_at).date().isoformat()
        kind = "OUTBOUND" if row.reversal_of_movement_id in usage else row.movement_type
        if kind not in {"INBOUND", "OUTBOUND"}:
            continue
        if row.source_type == "RECEIPT" and row.source_id in reversed_receipts:
            continue
        if (customer_code and row.customer_code != customer_code) or (date_from and day < date_from) or (date_to and day > date_to):
            continue
        key = (day, row.customer_code, row.customer_name, kind)
        group = groups.setdefault(key, {"documents": set(), "lines": 0, "quantity": Decimal(0)})
        group["documents"].add(row.document_no)
        group["lines"] += 1
        group["quantity"] += row.quantity
    return [CartonInventoryFlowSummaryOut(business_date=key[0], customer_code=key[1], customer_name=key[2],
        movement_type=key[3], document_count=len(value["documents"]), line_count=value["lines"],
        quantity=quantity(-value["quantity"] if key[3] == "OUTBOUND" else value["quantity"]))
        for key, value in sorted(groups.items(), key=lambda pair: (-date.fromisoformat(pair[0][0]).toordinal(), pair[0][2], pair[0][3]))]


def reverse_inventory_movement(
    db: Session,
    movement_id: str,
    payload: CartonInventoryReversalRequest,
    user: AuthContext,
) -> CartonInventoryMovementOut:
    from app.services.carton_procurement import (
        _audit, _ensure_period_open, lock_transaction, now_text, uuid4,
    )

    factory_id = require_carton_factory(payload.factory_id)
    lock_transaction(db, "carton-inventory", factory_id)
    original = db.get(CartonInventoryMovement, movement_id)
    if original is None or original.factory_id != factory_id:
        raise HTTPException(status_code=404, detail="库存流水不存在")
    from app.services.carton_workshop_returns import is_issue, returned_quantity
    if is_issue(original) and returned_quantity(db, original):
        raise HTTPException(409, "原领用已有退回，请先核对并冲销对应退回记录")
    if original.source_type in {"ORDER_REPLENISHMENT", "SPECIAL_REPLENISHMENT"}:
        raise HTTPException(409, "补单出库已关联供应商补单，不能通过普通库存冲销取消")
    if original.source_type in {"ORDER_SPLIT", "SPLIT_REVERSAL"}:
        raise HTTPException(409, "拆单归属调整须整组撤销，不能单独冲销一侧库存")
    if original.source_type == "STOCKTAKE":
        raise HTTPException(409, "盘点差异已入账，请按实际库存重新盘点。")
    from app.services.carton_return_collaboration import reversal_guard
    reversal_guard(db, original)
    from app.services.carton_supplier_settlement import movement_guard
    movement_guard(db, original)
    if original.movement_type in {"INBOUND", "REVERSAL"}:
        raise HTTPException(status_code=409, detail="收料入库须通过收料冲销流程处理，当前流水不能直接冲销")
    if db.scalar(
        select(CartonInventoryMovement.id).where(
            CartonInventoryMovement.reversal_of_movement_id == original.id
        )
    ):
        raise HTTPException(status_code=409, detail="该库存流水已经冲销")
    timestamp = now_text()
    _ensure_period_open(db, factory_id, original.customer_code, timestamp)
    current = _inventory_balance_for_key(db, factory_id, _movement_key(original))
    if current - original.quantity < 0:
        raise HTTPException(status_code=409, detail="冲销后库存将小于 0，请先核对后续出库，或按实际库存办理盘点")
    affected = None
    if (original.source_type == "HISTORY_INVENTORY" and original.movement_type == "ADJUSTMENT"
            and original.quantity > 0 and original.unit_price == 0):
        from app.services.carton_opening_batches import replay_closings
        affected = replay_closings(db, original)
    reversal_id = f"CIM-{uuid4().hex}"
    reversal = CartonInventoryMovement(
        id=reversal_id,
        factory_id=factory_id,
        order_line_id=original.order_line_id,
        customer_code=original.customer_code,
        customer_name=original.customer_name,
        contract_no=original.contract_no,
        item_no=original.item_no,
        packaging_type=original.packaging_type,
        paper_quality=original.paper_quality,
        specification=original.specification,
        movement_type="REVERSAL",
        quantity=-original.quantity,
        unit=original.unit,
        unit_price=original.unit_price,
        currency=original.currency,
        location=original.location,
        document_no=f"REV-{original.document_no}",
        source_type="REVERSAL",
        source_id=original.id,
        source_line_id=reversal_id,
        reversal_of_movement_id=original.id,
        reason=payload.reason,
        actor_user_id=user.id,
        actor_name=user.display_name,
        occurred_at=original.occurred_at if affected is not None else timestamp,
    )
    reversal.workshop_id = original.workshop_id
    reversal.workshop_name = original.workshop_name
    reversal.issue_kind = original.issue_kind
    positions.post(db, reversal, reverse=original)
    detail = {"reversal_id": reversal_id, "reason": payload.reason}
    if affected is not None:
        detail.update(opening_replay=True, effective_at=original.occurred_at)
    event = _audit(db, user, factory_id, "INVENTORY_MOVEMENT_REVERSED", "carton_inventory_movement", original.id, detail)
    db.flush()
    valuation = load_valuation(db, factory_id)
    for row, message in valuation.errors:
        if row.id == reversal.id:
            raise HTTPException(status_code=409, detail=f"冲销后库存金额无法对平。{message}")
    if any(cost_key(row) == cost_key(reversal) for row, _ in valuation.errors):
        raise HTTPException(status_code=409, detail="冲销后库存金额无法对平，请先核对或冲销后续出库记录")
    if affected is not None:
        if any(source.id == original.id for source in valuation.missing):
            raise HTTPException(409, "期初冲销后仍存在未核实的领用成本，请核对原单")
        from app.services.carton_inventory_closing import _refresh_unlocked_closings
        _refresh_unlocked_closings(db, factory_id, affected, event, user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="该库存流水已经冲销") from exc
    db.refresh(reversal)
    from app.services.carton_return_dates import dates
    return _movement_out(reversal, current - original.quantity, return_dates=dates(db, factory_id))
