"""Optimistic cutoff counts; review posts fixed differences, never overwrites stock."""
import hashlib
import json
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.models.carton_procurement import CartonAuditEvent, CartonInventoryMovement, CartonSupplier, CartonException
from app.models.carton_stocktake import CartonStocktake, CartonStocktakeLine
from app.schemas.carton_stocktake import PostedStocktakeReview, StocktakeAction, StocktakeCreate
from app.services import carton_procurement as ledger
from app.services import carton_positions as positions
from app.services.carton_inventory_valuation import cost_key, load_valuation
from app.services.carton_inventory_identity import aliases_for, resolve_key
from app.services import carton_stocktake_policy as review_policy
from app.services import carton_stocktake_control as control
from app.services.carton_ledger_time import ledger_time


def _fail(message: str, status: int = 409):
    raise HTTPException(status_code=status, detail=message)


def _lock(db: Session, factory: str):
    ledger.require_carton_factory(factory)
    ledger.lock_transaction(db, "carton-inventory", factory)
    result = db.execute(update(CartonSupplier).where(CartonSupplier.factory_id == factory)
                        .values(updated_at=CartonSupplier.updated_at))
    if not result.rowcount:
        _fail("当前厂区尚未初始化库存服务")
    db.expire_all()


def _get(db: Session, factory: str, identifier: str):
    doc = db.get(CartonStocktake, identifier)
    if not doc or doc.factory_id != factory:
        _fail("盘点单不存在", 404)
    lines = list(db.scalars(select(CartonStocktakeLine).where(
        CartonStocktakeLine.stocktake_id == doc.id,
        CartonStocktakeLine.factory_id == factory).order_by(CartonStocktakeLine.id)))
    return doc, lines


def _legacy_state(db: Session, doc, lines):
    keys = {line.inventory_key for line in lines}
    all_rows = list(db.scalars(select(CartonInventoryMovement).where(CartonInventoryMovement.factory_id == doc.factory_id)))
    aliases = aliases_for(all_rows)
    canonical = {key: resolve_key(key, aliases) for key in keys}
    rows = [row for row in all_rows if ledger._movement_key(row) in set(canonical.values())]
    locations = {}
    for row in sorted(rows, key=lambda row: (row.occurred_at, row.id)):
        locations[ledger._movement_key(row)] = (row.location, 0)
    locations.update(ledger._inventory_locations(db, doc.factory_id))
    quantities = {key: sum((row.quantity for row in rows if ledger._movement_key(row) == canonical[key]), Decimal(0)) for key in keys}
    locations = {key: locations.get(canonical[key], ("", 0)) for key in keys}
    # Include every immutable movement, not net quantities: an issue then receipt must invalidate the cutoff.
    data = [doc.factory_id, doc.id, doc.revision,
            sorted((line.id, line.inventory_key) for line in lines),
            sorted(row.id for row in rows), sorted((key, locations.get(key, ("", 0))) for key in keys)]
    token = hashlib.sha256(json.dumps(data, ensure_ascii=False).encode()).hexdigest()
    basis = hashlib.sha256(json.dumps(data[:2] + data[3:], ensure_ascii=False).encode()).hexdigest()
    return quantities, locations, token, rows, basis


def _base_key(key):
    return json.loads(key)[0] if key.startswith("[") else key


def _canonical_count_key(line, aliases):
    raw = line.inventory_key
    if raw.startswith("["):
        base, location = json.loads(raw)
        return positions.position_key(resolve_key(base, aliases), location)
    return resolve_key(raw, aliases)


def _state(db, doc, lines):
    if any(not line.inventory_key.startswith("[") for line in lines):
        return _legacy_state(db, doc, lines)
    all_rows = list(db.scalars(select(CartonInventoryMovement).where(
        CartonInventoryMovement.factory_id == doc.factory_id)))
    aliases = aliases_for(all_rows)
    canonical = {line.inventory_key: _canonical_count_key(line, aliases) for line in lines}
    keys = set(canonical)
    bases = {_base_key(key) for key in canonical.values()}
    rows = [row for row in all_rows if ledger._movement_key(row) in bases]
    totals, revisions, transfers = positions.state(db, doc.factory_id)
    location_map = {row.position_key: (row.latest_location, row.location_revision)
                    for row in positions.position_balances(db, doc.factory_id)}
    quantities = {key: totals.get(canonical[key], Decimal(0)) for key in keys}
    # Preserve old persisted keys in cutoff tokens and line responses.
    location_map = {key: location_map.get(canonical[key], ("", 0)) for key in keys}
    data = [doc.factory_id, doc.id, doc.revision,
            sorted((line.id, line.inventory_key) for line in lines), sorted(row.id for row in rows),
            sorted((key, revisions.get(canonical[key], 0), location_map.get(key, ("", 0))) for key in keys)]
    token = hashlib.sha256(json.dumps(data, ensure_ascii=False).encode()).hexdigest()
    basis = hashlib.sha256(json.dumps(data[:2] + data[3:], ensure_ascii=False).encode()).hexdigest()
    return quantities, location_map, token, rows, basis


def _line_state(db, doc, lines, rows, locations, quantities):
    aliases = aliases_for(rows)
    canonical = {line.inventory_key: _canonical_count_key(line, aliases) for line in lines}
    return control.cutoffs(db, doc, lines, canonical, rows, locations, quantities)


def _header(doc):
    return {name: getattr(doc, name) for name in (
        "id", "factory_id", "status", "revision", "created_by", "created_by_name", "created_at",
        "submitted_by", "submitted_by_name", "submitted_at", "reviewed_by", "reviewed_by_name", "reviewed_at", "note")}


def list_stocktakes(db: Session, factory: str, limit=100, offset=0, status="", date_from="", date_to="", sort="DESC"):
    from app.services.carton_query import date_bounds
    first, after = date_bounds(date_from, date_to)
    query = select(CartonStocktake).where(CartonStocktake.factory_id == factory)
    if status:
        query = query.where(CartonStocktake.status == status)
    if first:
        query = query.where(CartonStocktake.created_at >= first)
    if after:
        query = query.where(CartonStocktake.created_at < after)
    documents = list(db.scalars(query.order_by(CartonStocktake.created_at.asc() if sort == "ASC" else CartonStocktake.created_at.desc(), CartonStocktake.id)
        .limit(limit).offset(offset)))
    meta = control.metadata(db, factory, documents)
    return [{**_header(doc), **meta[doc.id]} for doc in documents]


def pending_stocktake_reviews(db: Session, factory: str, period: str = ""):
    pending_counts = (
        select(CartonException.source_id.label("id"), func.count().label("count"))
        .where(CartonException.factory_id == factory, CartonException.source_type == "STOCKTAKE",
               CartonException.category == "STOCKTAKE_REVIEW", CartonException.status.in_(["OPEN", "IN_PROGRESS"]))
        .group_by(CartonException.source_id)
        .subquery()
    )
    query = (select(CartonStocktake, pending_counts.c.count)
             .join(pending_counts, pending_counts.c.id == CartonStocktake.id)
             .where(CartonStocktake.factory_id == factory, CartonStocktake.status == "POSTED")
             .order_by(CartonStocktake.reviewed_at.desc(), CartonStocktake.id))
    documents = list(db.execute(query))
    meta = control.metadata(db, factory, [doc for doc, _ in documents])
    return [
        {"id": document.id, "date": day, "pending_count": count}
        for document, count in documents
        if (day := meta[document.id]["posting_date"] or control.day(document.reviewed_at or document.created_at)).startswith(period)
    ]


def stocktake_detail(db: Session, factory: str, identifier: str):
    doc, lines = _get(db, factory, identifier)
    reconciliation_error = ""
    try:
        quantities, locations, token, rows, basis = _state(db, doc, lines)
    except HTTPException as error:
        if not str(error.detail).startswith("旧库存身份"):
            raise
        reconciliation_error = str(error.detail)
        quantities, locations, token, basis = {line.inventory_key: None for line in lines}, {}, "", "unresolved"
    events = list(db.scalars(select(CartonAuditEvent).where(
        CartonAuditEvent.factory_id == factory, CartonAuditEvent.entity_id == doc.id).order_by(CartonAuditEvent.sequence)))
    assessment = next((json.loads(event.detail_json).get("review_assessment") for event in reversed(events)
                       if json.loads(event.detail_json).get("review_assessment")), None) if doc.status == "POSTED" else None
    if doc.status != "POSTED" and not reconciliation_error:
        assessment = review_policy.assess(lines, {row.id: row for row in rows}, load_valuation(db, factory), review_policy.policy(db, factory))
    reviews = list(db.scalars(select(CartonException).where(CartonException.factory_id == factory,
        CartonException.source_type == "STOCKTAKE", CartonException.source_id == doc.id,
        CartonException.category == "STOCKTAKE_REVIEW").order_by(CartonException.created_at, CartonException.id)))
    old_notes = [{"id": row.id, "at": row.resolved_at, "actor": row.resolved_by_name, "conclusion": row.resolution_note}
                 for row in reviews if row.status in {"RESOLVED", "CLOSED"} and row.resolution_note]
    earliest, states = (control.day(doc.created_at), {}) if reconciliation_error else _line_state(db, doc, lines, rows, locations, quantities)
    meta = control.metadata(db, factory, [doc])[doc.id]
    if doc.status == "POSTED" and not meta["posting_date"]:
        meta["posting_date"] = control.day(doc.reviewed_at or doc.created_at)
    return {**_header(doc), **meta, "earliest_date": earliest, "business_today": control.day(ledger.now_text()),
            "ledger_token": token, "basis_changed": basis != doc.basis_token,
            "review_assessment": assessment, "pending_review_count": sum(row.status in {"OPEN", "IN_PROGRESS"} for row in reviews),
            "review_conclusions": old_notes,
            "reconciliation_error": reconciliation_error,
            "cutoff_at": ledger.now_text(), "lines": [
        {"id": line.id, **json.loads(line.snapshot_json),
         **states.get(line.id, {}),
         "initial_quantity": line.initial_quantity, "count_book_quantity": line.count_book_quantity,
         "current_quantity": quantities[line.inventory_key], "actual_quantity": line.actual_quantity,
         "difference": line.difference, "reason": line.reason, "movement_id": line.movement_id,
         "location_changed": locations.get(line.inventory_key, ("", 0)) !=
             (json.loads(line.snapshot_json)["latest_location"], line.location_revision)}
        for line in lines], "events": [
            {"action": event.event_type, "actor": event.actor_name, "at": event.created_at,
             "detail": json.loads(event.detail_json)}
            for event in events]}


def review_posted_stocktake(db: Session, identifier: str, payload: PostedStocktakeReview, user, refresh_user):
    from app.services.carton_warehouse_audit import update_exception
    from app.schemas.carton_procurement import CartonExceptionUpdate
    from app.services.identity_policy import lock_mutation

    factory = ledger.require_carton_factory(payload.factory_id)
    lock_mutation(db)
    ledger._lock_receipt_factory(db, factory)
    user = refresh_user()
    for permission in ("read", "exception_manage", "order_adjust"):
        review_policy.require(user, f"carton_procurement:{permission}", factory)
    doc, _ = _get(db, factory, identifier)
    if doc.status != "POSTED" or doc.revision != payload.expected_revision:
        _fail("盘点单状态或版本已变化，请重新读取")
    reviews = list(db.scalars(select(CartonException).where(
        CartonException.factory_id == factory, CartonException.source_type == "STOCKTAKE",
        CartonException.source_id == identifier, CartonException.category == "STOCKTAKE_REVIEW",
        CartonException.status.in_(["OPEN", "IN_PROGRESS"])).order_by(CartonException.id)))
    if not reviews:
        _fail("本单差异已复核，请重新读取")
    for review in reviews:
        update_exception(db, review.id, CartonExceptionUpdate(factory_id=factory, expected_revision=review.revision,
            status="RESOLVED", resolution_note=payload.conclusion), user, commit=False)
    doc.revision += 1
    ledger._audit(db, user, factory, "STOCKTAKE_DIFFERENCES_REVIEWED", "carton_stocktake", identifier,
                  {"reason": payload.conclusion, "reviewed_count": len(reviews)})
    db.commit()
    return stocktake_detail(db, factory, identifier)


def create_stocktake(db: Session, payload: StocktakeCreate, user):
    _lock(db, payload.factory_id)
    positions.seed_unallocated(db, payload.factory_id)
    all_balances = positions.position_balances(db, payload.factory_id)
    balances = {row.position_key: row for row in all_balances}
    refs = payload.position_keys
    if not refs:
        refs = []
        for ref in payload.reference_movement_ids:
            matches = [row.position_key for row in all_balances if row.latest_movement_id == ref]
            if len(matches) != 1:
                _fail("请按具体仓位重新选择盘点库存", 422)
            refs.append(matches[0])
    if not refs or len(set(refs)) != len(refs):
        _fail("请选择库存仓位，不能重复", 422)
    if any(ref not in balances for ref in refs):
        _fail("仓位库存已更新或不属于当前厂区，请刷新后重新选择")
    movements = list(db.scalars(select(CartonInventoryMovement).where(CartonInventoryMovement.factory_id == payload.factory_id)))
    keys = set(refs)
    active = db.scalars(select(CartonStocktakeLine).join(CartonStocktake,
        CartonStocktake.id == CartonStocktakeLine.stocktake_id).where(
            CartonStocktake.factory_id == payload.factory_id, CartonStocktake.status.in_(["DRAFT", "SUBMITTED"])))
    aliases = aliases_for(movements)
    for line in active:
        active_key = _canonical_count_key(line, aliases)
        if active_key in keys or (not active_key.startswith("[") and active_key in {_base_key(key) for key in keys}):
            _fail("所选库存已有进行中的盘点单，请先完成或取消原单")
    for key in keys:
        if len({cost_key(row) for row in movements if ledger._movement_key(row) == _base_key(key)}) != 1:
            _fail("所选库存包含不同单位或币种，需先核对计价归属再盘点")
    doc = CartonStocktake(id=f"PD-{uuid4().hex}", factory_id=payload.factory_id, status="DRAFT", revision=1,
                         created_by=user.id, created_by_name=user.display_name, created_at=ledger.now_text())
    db.add(doc)
    db.flush()
    for ref in refs:
        balance = balances[ref]
        if balance.balance < 0:
            _fail("库存账面异常，请先核对")
        snapshot = balance.model_dump(mode="json")
        db.add(CartonStocktakeLine(id=f"PDL-{uuid4().hex}", stocktake_id=doc.id, factory_id=doc.factory_id,
            inventory_key=ref, reference_movement_id=balance.latest_movement_id,
            snapshot_json=json.dumps(snapshot, ensure_ascii=False), initial_quantity=balance.balance,
            count_book_quantity=balance.balance, location_revision=balance.location_revision))
    ledger._audit(db, user, doc.factory_id, "STOCKTAKE_CREATED", "carton_stocktake", doc.id, {"line_count": len(refs)})
    db.flush()
    _, lines = _get(db, doc.factory_id, doc.id)
    doc.basis_token = _state(db, doc, lines)[4]
    db.commit()
    return stocktake_detail(db, doc.factory_id, doc.id)


def act_stocktake(db: Session, identifier: str, payload: StocktakeAction, user, *, refresh_user=None):
    if refresh_user:
        from app.services.identity_policy import lock_mutation
        lock_mutation(db)
    _lock(db, payload.factory_id)
    if refresh_user:
        user = refresh_user()
    review_policy.require(user, "carton_procurement:inventory_write", payload.factory_id)
    doc, lines = _get(db, payload.factory_id, identifier)
    meta = control.metadata(db, doc.factory_id, [doc])[doc.id]
    if payload.action in ("APPROVE", "RETURN") or (payload.action == "CANCEL" and meta["assignee_id"] != user.id):
        review_policy.require(user, "carton_procurement:order_adjust", payload.factory_id)
    if doc.revision != payload.expected_revision:
        _fail("盘点单已更新，请刷新后操作")
    if doc.status in ("POSTED", "CANCELLED"):
        _fail("盘点单已结束，不能重复操作")
    action = payload.action
    if action == "TRANSFER":
        handoff = control.transfer(db, doc, user, meta, payload.assignee_id)
        doc.revision += 1
        ledger._audit(db, user, doc.factory_id, "STOCKTAKE_TRANSFER", "carton_stocktake", doc.id,
                      {**handoff, "revision": doc.revision, "status": doc.status})
        db.commit()
        return stocktake_detail(db, doc.factory_id, doc.id)
    # Only a new draft submission may be routed to review. Never reinterpret
    # a confirmation of an existing submitted count or retry a rejected write.
    auto_submit = action == "AUTO_SUBMIT"
    if auto_submit:
        if doc.status != "DRAFT":
            _fail("只能提交草稿盘点单，请刷新核对当前状态")
        action = "CONFIRM"
    if action == "CONFIRM" and not payload.posting_confirmed:
        _fail("请核对盘点结果并确认提交入账", 422)
    if action != "CANCEL":
        quantities, locations, token, rows, basis = _state(db, doc, lines)
        earliest, states = _line_state(db, doc, lines, rows, locations, quantities)
    if action != "CANCEL" and any(not line.inventory_key.startswith("[") for line in lines):
        _fail("该盘点单按旧整笔库存建立，请保留原证据并取消后按仓位重新盘点")
    now = ledger.now_text()
    posting_date = meta["posting_date"] or control.day(now)
    if payload.posting_date and action in ("SAVE", "SUBMIT", "CONFIRM", "APPROVE"):
        selected = payload.posting_date.isoformat()
        if doc.status == "SUBMITTED" and selected != posting_date:
            _fail("已送审的入账日期不能直接修改，请退回重盘后核对日期")
        posting_date = selected
    if action in ("SUBMIT", "CONFIRM", "APPROVE"):
        posting_at = control.posting_time(posting_date, earliest, now)
        if doc.status == "SUBMITTED" and any(state["needs_return"] for state in states.values()):
            _fail("提交后发生调仓、冲销或差额会导致负库存，请退回并重盘标记的明细")
    if action == "CONFIRM" and token != payload.ledger_token:
        _fail("库存已变化，请刷新并重新核对盘点差额后确认入账")
    if action in ("SAVE", "SUBMIT") or (action == "CONFIRM" and doc.status == "DRAFT"):
        if doc.status != "DRAFT" or meta["assignee_id"] != user.id:
            _fail("只有当前负责人可以填写草稿盘点单", 403)
        if token != payload.ledger_token:
            _fail("盘点期间发生收发货或调仓，请刷新账面并重新核对实盘数量后提交")
        counts = {count.id: count for count in payload.lines}
        if len(counts) != len(payload.lines) or set(counts) != {line.id for line in lines}:
            _fail("请完整填写本单明细，不能重复或包含其他盘点单明细", 422)
        if action in ("SUBMIT", "CONFIRM") and not payload.cutoff_acknowledged:
            _fail("请确认实盘数量已按页面账面截止时间核对", 422)
        accept_basis = basis == doc.basis_token or (action != "SAVE" and payload.cutoff_acknowledged)
        for line in lines:
            count = counts[line.id]
            snapshot = json.loads(line.snapshot_json)
            state = states[line.id]
            if action == "SUBMIT":
                ledger._ensure_period_open(db, doc.factory_id, snapshot.get("customer_code", ""), posting_at)
            if snapshot.get("fixed_count") and not state["needs_return"]:
                if count.actual_quantity != line.actual_quantity or count.reason != line.reason:
                    _fail("未受影响的明细已固定，不可覆盖已核对的差额")
                continue
            book = quantities[line.inventory_key] if accept_basis else line.count_book_quantity
            diff = None if count.actual_quantity is None else ledger.quantity(count.actual_quantity - book)
            if action in ("SUBMIT", "CONFIRM") and diff is None:
                _fail("实盘数量不可留空", 422)
            if action in ("SUBMIT", "CONFIRM") and diff and not count.reason.strip():
                _fail(f"{snapshot.get('item_no', '')} {snapshot.get('latest_location', '')} 有盘盈或盘亏，请填写差异原因", 422)
            if snapshot.pop("fixed_count", None):
                line.snapshot_json = json.dumps(snapshot, ensure_ascii=False)
            line.actual_quantity, line.difference, line.reason = count.actual_quantity, diff, count.reason
            line.count_book_quantity = book
            if accept_basis:
                line.location_revision = locations.get(line.inventory_key, ("", 0))[1]
            if accept_basis and line.inventory_key in locations:
                snapshot["latest_location"] = locations[line.inventory_key][0]
                snapshot["position_revision"] = state["current_revision"]
                line.snapshot_json = json.dumps(snapshot, ensure_ascii=False)
        if action in ("SUBMIT", "CONFIRM"):
            doc.status = "SUBMITTED"
            doc.submitted_by, doc.submitted_by_name, doc.submitted_at = user.id, user.display_name, ledger.now_text()
        if accept_basis:
            doc.basis_token = basis
    assessment = None
    if action in ("APPROVE", "CONFIRM"):
        if doc.status != "SUBMITTED":
            _fail("只能复核已提交的盘点单")
        valuation = load_valuation(db, doc.factory_id)
        references = {row.id: row for row in rows}
        assessment = review_policy.assess(lines, references, valuation, review_policy.policy(db, doc.factory_id))
        authorized = review_policy.allowed(user, "carton_procurement:order_adjust", doc.factory_id)
        if auto_submit and assessment["requires_supervisor"] and not authorized:
            action = "SUBMIT"
        elif assessment["requires_supervisor"]:
            review_policy.require(user, "carton_procurement:order_adjust", doc.factory_id)
        assessment["same_actor_confirmation"] = action != "SUBMIT" and user.id in (doc.created_by, doc.submitted_by)
        assessment["supervisor_authorized"] = authorized
        for line in lines:
            if line.difference and not (line.reason or "").strip():
                _fail("盘盈或盘亏明细缺少差异原因，请退回补充", 422)
            if locations.get(line.inventory_key, ("", 0)) != (json.loads(line.snapshot_json)["latest_location"], line.location_revision):
                _fail("提交后仓位发生变化，请退回并重新盘点")
            if line.difference is None or quantities[line.inventory_key] + line.difference < 0:
                _fail("盘点差额会导致负库存，请退回核对")
            reference = references[line.reference_movement_id]
            key = cost_key(reference)
            if len({cost_key(row) for row in rows if ledger._movement_key(row) == ledger._movement_key(reference)}) != 1:
                _fail("盘点库存计价归属发生变化，请退回核对")
            if any(cost_key(row) == key for row, _ in valuation.errors):
                _fail("盘点库存存在历史计价异常，请先核对")
            # Validate every line's period, including zero differences, before accepting the document.
            ledger._ensure_period_open(db, doc.factory_id, reference.customer_code, posting_at)
            if action == "SUBMIT" or line.difference == 0:
                continue
            carrying = valuation.balances.get(key)
            price = carrying.stocktake_price() if carrying else Decimal(0)
            fields = {name: getattr(reference, name) for name in (
                "order_line_id", "customer_code", "customer_name", "contract_no", "item_no",
                "packaging_type", "paper_quality", "specification", "unit", "currency")}
            movement = CartonInventoryMovement(id=f"CIM-{uuid4().hex}", factory_id=doc.factory_id, **fields,
                movement_type="ADJUSTMENT", quantity=line.difference, unit_price=price,
                location=json.loads(line.snapshot_json)["latest_location"], document_no=doc.id,
                source_type="STOCKTAKE", source_id=doc.id, source_line_id=line.id, reason=line.reason,
                actor_user_id=user.id, actor_name=user.display_name, occurred_at=posting_at)
            positions.post(db, movement, location_id=json.loads(line.snapshot_json)["location_id"])
            line.movement_id = movement.id
            ledger._audit(db, user, doc.factory_id, "INVENTORY_MOVEMENT_CREATED", "carton_inventory_movement", movement.id,
                          {"stocktake_id": doc.id, "quantity": line.difference, "movement_type": "ADJUSTMENT"})
        if action != "SUBMIT":
            doc.status = "POSTED"
            doc.reviewed_by, doc.reviewed_by_name, doc.reviewed_at = user.id, user.display_name, now
            review_policy.flag_differences(db, doc, lines, user, assessment)
    elif action in ("RETURN", "CANCEL"):
        if action == "RETURN" and doc.status != "SUBMITTED":
            _fail("只能退回待复核的盘点单")
        if not payload.reason:
            _fail("请填写退回或取消原因", 422)
        doc.status = "DRAFT" if action == "RETURN" else "CANCELLED"
        doc.note = payload.reason
        if action == "RETURN":
            partial = posting_date < earliest or any(state["needs_return"] for state in states.values())
            for line in lines:
                snapshot = json.loads(line.snapshot_json)
                snapshot["fixed_count"] = (partial and not states[line.id]["needs_return"]
                                           and (not line.difference or bool((line.reason or "").strip())))
                if partial and not snapshot["fixed_count"]:
                    line.actual_quantity = line.difference = None
                    line.reason = ""
                line.snapshot_json = json.dumps(snapshot, ensure_ascii=False)
            doc.submitted_by = doc.submitted_by_name = doc.submitted_at = ""
    doc.revision += 1
    evidence = {"reason": payload.reason, "revision": doc.revision, "status": doc.status}
    if action not in ("RETURN", "CANCEL"):
        evidence["posting_date"] = posting_date
    if auto_submit:
        evidence["requested_action"] = payload.action
    if assessment is not None:
        evidence["review_assessment"] = assessment
    if action in ("SAVE", "SUBMIT", "CONFIRM"):
        evidence.update({"posting_confirmed": action == "CONFIRM" and payload.posting_confirmed, "cutoff_at": doc.submitted_at, "lines": [
            {"id": line.id, "book_quantity": str(line.count_book_quantity),
             "actual_quantity": str(line.actual_quantity), "difference": str(line.difference),
             "reason": line.reason, "location": json.loads(line.snapshot_json)["latest_location"],
             "location_revision": line.location_revision} for line in lines]})
    ledger._audit(db, user, doc.factory_id, f"STOCKTAKE_{action}", "carton_stocktake", doc.id,
                  evidence)
    db.commit()
    return stocktake_detail(db, doc.factory_id, doc.id)
