"""Live monthly reconciliation and immutable, versioned bilateral acknowledgements."""
from collections import defaultdict
import hashlib
import json
from decimal import Decimal

from fastapi import HTTPException, Request
from sqlalchemy import select

from app import db as database
from app.models.carton_price_review import CartonPriceReview
from app.models.carton_procurement import CartonAuditEvent, CartonInventoryMovement, CartonReceiptLine
from app.models.carton_special_requests import SpecialShipment, UnifiedDelivery
from app.models.carton_supplier_portal import SupplierShipment
from app.services import carton_procurement as core
from app.services import carton_source_links
from app.services import carton_supplier_portal as portal
from app.services import carton_supplier_settlement as legacy

ENTITY = "carton_monthly_settlement"
SUBMIT_EVENT = "MONTHLY_SETTLEMENT_SUBMITTED"
CONFIRM_EVENT = "MONTHLY_SETTLEMENT_SUPPLIER_CONFIRMED"
DISPUTE_EVENT = "MONTHLY_SETTLEMENT_SUPPLIER_DISPUTED"
LOCK_EVENT = "MONTHLY_SETTLEMENT_LOCKED"
UNLOCK_EVENT = "MONTHLY_SETTLEMENT_UNLOCKED"
REVIEWED = {"SUBMITTED", "CONFIRMED", "DISPUTED"}


def money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"))


def entity_id(supplier_id: str, period: str, currency: str) -> str:
    return f"{supplier_id}:{period}:{currency}"


def _events(db, factory: str, identifier: str):
    return list(db.scalars(select(CartonAuditEvent).where(
        CartonAuditEvent.factory_id == factory,
        CartonAuditEvent.entity_type == ENTITY,
        CartonAuditEvent.entity_id == identifier,
    ).order_by(CartonAuditEvent.sequence)))


def _detail(event) -> dict:
    try:
        value = json.loads(event.detail_json or "{}")
        return value if isinstance(value, dict) else {}
    except (TypeError, json.JSONDecodeError):
        return {}


def derive_state(events) -> dict:
    """Pure reducer over normalized events, so the workflow is unit-testable."""
    state = {"status": "OPEN", "fingerprint": "", "totals": {}, "submitted_at": None, "submitted_by": None,
             "confirmed_at": None, "confirmed_by": None, "disputed_reason": "",
             "locked_at": None, "locked_by": None, "unlocked_reason": ""}
    state.update(version=0, current_submission=None, latest_confirmed=None, confirmed_versions={})
    for event in events:
        kind, detail = event["type"], event["detail"]
        version = detail.get("version")
        if version and kind == SUBMIT_EVENT:
            state["version"] = version
            state["current_submission"] = dict(detail["snapshot"], version=version,
                submitted_by=event["actor"], status="SUBMITTED", disputed_reason="")
        elif version and kind in (CONFIRM_EVENT, DISPUTE_EVENT):
            pending = state["current_submission"]
            if not pending or pending["version"] != version:
                raise ValueError("月度对账审计版次不连续")
            if kind == CONFIRM_EVENT:
                signed = dict(pending, status="CONFIRMED", confirmed_at=event["at"], confirmed_by=event["actor"])
                state["confirmed_versions"][version] = state["latest_confirmed"] = signed
                state["current_submission"] = None
            else:
                state["current_submission"] = dict(pending, status="DISPUTED", disputed_reason=detail["reason"])
        if kind == SUBMIT_EVENT:
            state.update(status="SUBMITTED", fingerprint=detail.get("fingerprint") or "",
                         totals=detail.get("totals") or {}, submitted_at=event["at"],
                         submitted_by=event["actor"], confirmed_at=None, confirmed_by=None, disputed_reason="")
        elif kind == CONFIRM_EVENT:
            state.update(status="CONFIRMED", confirmed_at=event["at"], confirmed_by=event["actor"], disputed_reason="")
        elif kind == DISPUTE_EVENT:
            state.update(status="DISPUTED", disputed_reason=detail.get("reason") or "",
                         confirmed_at=None, confirmed_by=None)
        elif kind == LOCK_EVENT:
            state.update(status="LOCKED", locked_at=event["at"], locked_by=event["actor"],
                         fingerprint=state["fingerprint"] or detail.get("fingerprint") or "",
                         totals=detail.get("totals") or state["totals"])
        elif kind == UNLOCK_EVENT:
            state.update(status="OPEN", fingerprint="", totals={}, submitted_at=None, submitted_by=None,
                         confirmed_at=None, confirmed_by=None, disputed_reason="",
                         locked_at=None, locked_by=None, unlocked_reason=detail.get("reason") or "")
    return state


def latest_confirmation_basis(db, factory, identifier):
    event = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.factory_id == factory,
        CartonAuditEvent.entity_type == ENTITY, CartonAuditEvent.entity_id == identifier,
        CartonAuditEvent.event_type == CONFIRM_EVENT, CartonAuditEvent.id.startswith("CAE-MON-"))
        .order_by(CartonAuditEvent.sequence.desc()).limit(1))
    return _detail(event) if event else None


def workflow_state(db, factory: str, identifier: str) -> dict:
    return derive_state([{"type": event.event_type, "detail": _detail(event),
                          "at": event.created_at, "actor": event.actor_name}
                         for event in _events(db, factory, identifier)])


def is_stale(state: dict, fingerprint: str) -> bool:
    return bool(state["fingerprint"] and state["fingerprint"] != fingerprint)


def _amount(row) -> Decimal | None:
    return None if row["amount"] is None else Decimal(str(row["amount"]))


def _known_subtotal(rows) -> tuple[Decimal, int]:
    amounts = [_amount(row) for row in rows]
    return money(sum((value for value in amounts if value is not None), Decimal(0))), amounts.count(None)


def _sum(rows) -> Decimal | None:
    subtotal, pending = _known_subtotal(rows)
    return None if pending else subtotal


def blocking_issues(rows, issues, undated) -> list[str]:
    result = [str(issue) for issue in issues]
    if undated:
        result.append(f"有 {len(undated)} 张收料单未核实实际验收日期：{('、'.join(str(row.get('document_no') or '无单号') for row in undated))}")
    unpriced = [row for row in rows if row["kind"] == "RECEIPT" and row["amount"] is None]
    if unpriced:
        names = "、".join(f"{row.get('document_no') or '无单号'} {row.get('item_no') or ''}".strip() for row in unpriced[:6])
        result.append(f"{len(unpriced)} 行送货单价待核实：{names}")
    unpriced_returns = [row for row in rows if row["kind"] == "RETURN" and row["amount"] is None]
    if unpriced_returns:
        names = "、".join(str(row.get("document_no") or "无单号") for row in unpriced_returns[:6])
        result.append(f"{len(unpriced_returns)} 笔退货还没有供应商贷项价格：{names}")
    row_issues = [row for row in rows if row.get("issues")]
    for row in row_issues:
        detail = "；".join(str(issue) for issue in row["issues"])
        result.append(f"{row.get('document_no') or '无单号'} · {row.get('item_no') or '货号待补'}：{detail}")
    seen, unique = set(), []
    for issue in result:
        if issue not in seen:
            seen.add(issue)
            unique.append(issue)
    return unique


def _totals(rows):
    receipts = [row for row in rows if row["kind"] == "RECEIPT"]
    returns = [row for row in rows if row["kind"] == "RETURN"]
    refunds = [row for row in rows if row["kind"] == "RETURN_REFUND"]
    inbound, pending_receipts = _known_subtotal(receipts)
    return_amount, pending_returns = _known_subtotal(returns)
    refund_amount, pending_refunds = _known_subtotal(refunds)
    pending = pending_receipts + pending_returns + pending_refunds
    known_net = money(inbound - return_amount + refund_amount)
    return {
        "inbound": None if pending_receipts else str(inbound),
        "returns": None if pending_returns else str(return_amount),
        "refunds": None if pending_refunds else str(refund_amount),
        "net": None if pending else str(known_net),
        "verified_net": str(known_net) if len(rows) > pending else None,
        "pending_price_lines": pending,
        "documents": len({row["document_no"] for row in receipts if row.get("document_no")}),
        "receipt_lines": len(receipts), "return_lines": len(returns), "refund_lines": len(refunds),
    }


def _return_id(row):
    return row.get("return_movement_id") or (row["source_key"].removeprefix("RETURN:") if row["kind"] == "RETURN" else "")


def _delivery_links(db, factory, supplier_id, receipts):
    if not receipts:
        return {}
    linked = carton_source_links.line_sources(db, factory, list(receipts))
    links = {key: value["delivery_id"] for key, value in linked.items()}
    remaining = {receipt_id for key, receipt_id in receipts.items() if key not in links}
    if remaining:
        groups = carton_source_links.delivery_ids(db, factory)
        direct = defaultdict(set)
        for shipment in db.scalars(select(SupplierShipment).where(SupplierShipment.factory_id == factory,
                SupplierShipment.supplier_id == supplier_id, SupplierShipment.receipt_id.in_(remaining))):
            direct[shipment.receipt_id].add(groups.get(shipment.id, "FORMAL:" + shipment.id))
        links.update({key: next(iter(direct[receipt_id])) for key, receipt_id in receipts.items()
                      if key not in links and len(direct[receipt_id]) == 1})

    # Only offer supplier-owned links. The original detail endpoint rechecks authorization.
    permitted = set()
    for model, prefix in ((UnifiedDelivery, ""), (SupplierShipment, "FORMAL:"), (SpecialShipment, "SPECIAL:")):
        ids = {identifier.removeprefix(prefix) for identifier in links.values()
               if (identifier.startswith(prefix) if prefix else ":" not in identifier)}
        if ids:
            permitted.update(prefix + identifier for identifier in db.scalars(select(model.id).where(
                model.factory_id == factory, model.supplier_id == supplier_id, model.id.in_(ids))))
    return {key: identifier for key, identifier in links.items() if identifier in permitted}


def _customer(code, name):
    return (f"code:{code}" if code else f"name:{name}" if name else "unassigned", name or code or "未填写客户")


def _reconciliation_details(db, factory, supplier_id, rows):
    receipts = {row["source_key"].removeprefix("RECEIPT:"): row["receipt_id"] for row in rows if row["kind"] == "RECEIPT"}
    receipt_codes = dict(db.execute(select(CartonReceiptLine.id, CartonReceiptLine.customer_code).where(
        CartonReceiptLine.factory_id == factory, CartonReceiptLine.id.in_(receipts))).all()) if receipts else {}
    reviews = dict(db.execute(select(CartonPriceReview.receipt_line_id, CartonPriceReview.original_unit_price).where(
        CartonPriceReview.factory_id == factory, CartonPriceReview.supplier_id == supplier_id,
        CartonPriceReview.receipt_line_id.in_(receipts))).all()) if receipts else {}
    return_ids = {_return_id(row) for row in rows} - {""}
    return_codes = dict(db.execute(select(CartonInventoryMovement.id, CartonInventoryMovement.customer_code).where(
        CartonInventoryMovement.factory_id == factory, CartonInventoryMovement.id.in_(return_ids))).all()) if return_ids else {}
    delivery_links = _delivery_links(db, factory, supplier_id, receipts)
    customer_rows = defaultdict(list)
    names = {}
    for row in rows:
        if row["kind"] == "RECEIPT":
            line_id = row["source_key"].removeprefix("RECEIPT:")
            code = receipt_codes.get(line_id)
            original_delivery = row.get("supplier_delivery") or {}
            has_delivery_price = original_delivery.get("currency") == row["currency"] and "original_unit_price" in original_delivery
            if line_id in reviews or has_delivery_price:
                raw_price = reviews[line_id] if line_id in reviews else original_delivery["original_unit_price"]
                original_price = None if raw_price is None else Decimal(raw_price)
                row["supplier_original_price"] = {
                    "unit_price": None if original_price is None else str(original_price),
                    "reference_amount": None if original_price is None else str(legacy.money(Decimal(row["quantity"]) * original_price)),
                }
            row["reference"] = {"kind": "RECEIPT", "id": row["receipt_id"]}
            if line_id in delivery_links:
                row["supplier_reference"] = {"kind": "DELIVERY", "id": delivery_links[line_id]}
        else:
            movement_id = _return_id(row)
            code = return_codes.get(movement_id)
            if movement_id in return_codes:
                row["reference"] = {"kind": "RETURN", "id": movement_id}
                if row["kind"] == "RETURN_REFUND":
                    row["reference"]["refund_id"] = row["refund_evidence"]["id"]
                # An anomalous historical refund can survive a change in source ownership.
                if row["kind"] == "RETURN" or not row["issues"]:
                    row["supplier_reference"] = row["reference"]
        key, label = _customer(code, row.get("customer_name"))
        row["customer_key"] = key
        names.setdefault(key, label)
        customer_rows[key].append(row)
    return [{"key": key, "name": names[key], "totals": _totals(customer_rows[key])}
            for key in sorted(customer_rows, key=lambda key: (names[key], key))]


def supplier_line(row):
    keys = ("source_key", "kind", "document_no", "acceptance_date", "date_basis", "customer_key", "customer_name", "contract_no",
            "item_no", "packaging_type", "paper_quality", "specification", "unit", "quantity", "unit_price", "amount", "currency")
    safe = {key: row.get(key) for key in keys}
    safe["issues"] = []
    if row["kind"] == "RECEIPT":
        if row["amount"] is None:
            safe["issues"].append("送货单价待核实")
        if not row["acceptance_date"]:
            safe["issues"].append("实际验收日期待核实")
        if row["issues"] and not safe["issues"]:
            safe["issues"].append("原送货与验收资料有差异，请与仓库核对")
    elif row["kind"] == "RETURN":
        if row["issues"]:
            safe["issues"].append("退货签收、日期或贷项待核对")
        elif row["amount"] is None:
            safe["issues"].append("退货贷项金额待核实")
    elif row["issues"]:
        safe["issues"].append("退款与原退货的关联待核实")
    if (original := row.get("supplier_original_price")) is not None:
        safe["supplier_original_price"] = {key: original[key] for key in ("unit_price", "reference_amount")}
    safe["reference"] = row.get("supplier_reference")
    return safe


def workspace(db, factory: str, period: str, currency: str) -> dict:
    factory = core.require_carton_factory(factory)
    core._lock_receipt_factory(db, factory)
    return _build_workspace(db, factory, period, currency)


def read_workspace(factory: str, period: str, currency: str, *, confirmed=False, version=None) -> dict:
    """Read reconciliation in one transaction-scoped snapshot."""
    factory = core.require_carton_factory(factory)
    with database.SessionLocal() as snapshot:
        connection = snapshot.connection()
        if connection.dialect.name == "postgresql":
            connection.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        elif connection.dialect.name == "sqlite":
            connection.exec_driver_sql("BEGIN")
        else:
            raise RuntimeError("Monthly reconciliation snapshots require PostgreSQL or SQLite")
        if confirmed:
            supplier = portal.fixed_supplier(snapshot, factory)
            state = workflow_state(snapshot, factory, entity_id(supplier.id, period, core.normalize_currency(currency)))
            signed = state["latest_confirmed"] if version is None else state["confirmed_versions"].get(version)
            if not signed:
                raise HTTPException(404, "未找到本月指定的已确认原版")
            return signed
        return _build_workspace(snapshot, factory, period, currency)


def snapshot_fingerprint(factory, identifier, settlement_fingerprint, rows, customers):
    # Customer assignments and original quotes are visible on the ledger; technical download routes are not its basis.
    extra = [(row["source_key"], row.get("customer_key"), row.get("supplier_original_price")) for row in rows]
    return hashlib.sha256(legacy.dump([factory, identifier, settlement_fingerprint, extra, customers]).encode()).hexdigest()


def _build_workspace(db, factory: str, period: str, currency: str) -> dict:
    as_of = core.business_now().isoformat(timespec="minutes")
    supplier = portal.fixed_supplier(db, factory)
    try:
        core._period_bounds(period)
    except (ValueError, OverflowError):
        raise HTTPException(422, "账期月份无效")
    currency = core.normalize_currency(currency)
    rows, fingerprint, issues, undated = legacy.sources(db, factory, supplier.id, period, currency, monthly_undated=True)
    totals = _totals(rows)
    customers = _reconciliation_details(db, factory, supplier.id, rows)
    legacy_fingerprint = fingerprint
    identifier = entity_id(supplier.id, period, currency)
    fingerprint = snapshot_fingerprint(factory, identifier, legacy_fingerprint, rows, customers)
    receipt_groups = defaultdict(list)
    for row in rows:
        if row["kind"] == "RECEIPT":
            receipt_groups[row.get("packaging_type") or "纸品类型待补"].append(row)
    packaging = [{"name": name, "amount": None if (amount := _sum(group)) is None else str(amount)}
                 for name, group in receipt_groups.items()]
    state = workflow_state(db, factory, identifier)
    signed, pending = state["latest_confirmed"], state["current_submission"]
    active = pending or signed
    stale = active["source_fingerprint"] != fingerprint if active else is_stale(state, legacy_fingerprint)
    changed = bool(signed and signed["source_fingerprint"] != fingerprint)
    diff = money(Decimal(totals["net"]) - Decimal(signed["totals"]["net"])) if signed and totals["net"] is not None else None
    status = "STALE" if stale and state["status"] in REVIEWED else state["status"]
    blockers = blocking_issues(rows, issues, undated)
    if totals["net"] is None:
        blockers = blockers or ["本月金额仍有未核实价格，不能提交核对"]
    return {
        "factory_id": factory, "supplier_id": supplier.id, "supplier_name": supplier.supplier_name,
        "period": period, "currency": currency, "source_fingerprint": fingerprint,
        "read_only": True, "as_of": as_of,
        "version": state["version"], "latest_confirmed": version_summary(signed),
        "current_submission": version_summary(pending), "confirmed_versions": list(state["confirmed_versions"]),
        "confirmed_totals": signed["totals"] if signed else None, "snapshot_net_diff": str(diff) if diff is not None else None,
        "detail_changed": changed,
        "status": status,
        "stale": stale,
        "submitted_at": state["submitted_at"], "submitted_by": state["submitted_by"],
        "supplier_confirmed_at": state["confirmed_at"], "supplier_confirmed_by": state["confirmed_by"],
        "disputed_reason": state["disputed_reason"], "unlocked_reason": state["unlocked_reason"],
        "locked_at": state["locked_at"], "locked_by": state["locked_by"],
        "locked_totals": state["totals"] if status == "LOCKED" else None,
        "can_submit": False,
        "can_lock": False,
        "totals": totals,
        "customers": customers,
        "packaging": packaging,
        "global_issues": blocking_issues([], issues, undated),
        "supplier_global_issues": blocking_issues([], [], undated) + (["有凭证的日期或归属待核实，请与仓库核对。"] if issues else []),
        "blockers": blockers,
        "lines": rows,
    }


def require_monthly_read(db, user, factory: str) -> None:
    core.require_carton_factory(factory)
    from app.api.carton_procurement_access import _ensure_permission
    from app.services.carton_special_requests import allowed
    _ensure_permission(db, user, "carton_procurement:read", factory)
    # The legacy role check can grant read despite an explicit factory IAM denial.
    if not allowed(user, factory, "read"):
        raise HTTPException(403, "当前账号没有本厂纸箱读取权限")


def _permissions(db, user, factory: str) -> None:
    from app.api.carton_procurement_access import _ensure_permission
    require_monthly_read(db, user, factory)
    _ensure_permission(db, user, "carton_procurement:closing_manage", factory)
    _ensure_permission(db, user, "carton_procurement:order_adjust", factory)


def version_summary(snapshot):
    if snapshot is None:
        return None
    return {key: snapshot[key] for key in ("version", "as_of", "status", "source_fingerprint", "totals",
            "submitted_by", "confirmed_by", "confirmed_at", "disputed_reason") if key in snapshot}


def can_submit(user, factory):
    from app.services.auth import has_permission_in_scope
    # Role hints on a successful read must not record a denied write in the audit log.
    return all(any(has_permission_in_scope(user, permission, factory, department)
                   for department in core.CARTON_DEPARTMENTS)
               for permission in ("carton_procurement:closing_manage", "carton_procurement:order_adjust"))


def public_workspace(data, *, external, authorized):
    pending = data["current_submission"]
    matches = bool(pending and pending["status"] == "SUBMITTED"
                   and pending["source_fingerprint"] == data["source_fingerprint"])
    actions = dict(read_only=not authorized, can_export=True,
        can_submit=not external and authorized and not data["blockers"] and data["status"] != "LOCKED"
                   and not matches and not (not pending and data["latest_confirmed"] and not data["detail_changed"]),
        can_confirm=external and authorized and matches, can_dispute=external and authorized and matches)
    if not external:
        return dict(data, **actions)
    keys = ("factory_id", "supplier_name", "period", "currency", "as_of", "version", "status", "stale",
            "source_fingerprint", "latest_confirmed", "current_submission", "confirmed_versions",
            "detail_changed", "confirmed_totals", "snapshot_net_diff", "submitted_at", "supplier_confirmed_at",
            "disputed_reason", "locked_at", "totals", "customers", "packaging")
    return {key: data[key] for key in keys} | actions | dict(
        global_issues=data["supplier_global_issues"],
        lines=[supplier_line(row) for row in data["lines"]])


def whole_month_request(request: Request):
    if request.query_params:
        raise HTTPException(422, "确认对象为全厂整月，请清空筛选")


def snapshot_action(db, user, payload, kind):
    from app.services.carton_special_requests import locked_actor
    factory = core.require_carton_factory(payload.factory_id)
    user = locked_actor(db, user, factory)
    if kind == SUBMIT_EVENT:
        _permissions(db, user, factory)
        supplier = portal.fixed_supplier(db, factory)
    else:
        supplier = portal.supplier_access(db, user, factory, "carton_supplier:approve", require_sources=False)
    currency = core.normalize_currency(payload.currency)
    identifier = entity_id(supplier.id, payload.period, currency)
    event_id = "CAE-MON-" + hashlib.sha256(legacy.dump([factory, user.id, payload.request_id]).encode()).hexdigest()
    command = dict(action=kind, **payload.model_dump())
    previous = db.scalar(select(CartonAuditEvent).where(CartonAuditEvent.id == event_id))
    if previous:
        detail = _detail(previous)
        if detail.get("command") != command:
            raise HTTPException(409, "提交标识已用于其他月度对账内容")
        return detail["result"]
    data = _build_workspace(db, factory, payload.period, currency)
    pending = data["current_submission"]
    version = data["version"]
    if version != payload.expected_version or data["source_fingerprint"] != payload.source_fingerprint:
        raise HTTPException(409, "版次或全月来源已变化，请刷新核对")
    if data["status"] == "LOCKED":
        raise HTTPException(409, "历史锁定记录须沿原流程办理")
    reason = payload.reason.strip()
    detail = dict(command=command, fingerprint=data["source_fingerprint"], totals=data["totals"])
    if kind == SUBMIT_EVENT:
        if data["blockers"]:
            raise HTTPException(422, "本月还有待处理事项：" + "；".join(data["blockers"][:6]))
        if pending and pending["status"] == "SUBMITTED" and pending["source_fingerprint"] == payload.source_fingerprint:
            raise HTTPException(409, "此版已经提交，请等待东康核对")
        if data["latest_confirmed"] and not pending and not data["detail_changed"]:
            raise HTTPException(409, "当前全月依据已经确认")
        version += 1
        detail["snapshot"] = {key: data[key] for key in ("factory_id", "supplier_id", "supplier_name", "period",
            "currency", "as_of", "source_fingerprint", "totals", "customers", "packaging", "lines")}
        detail["snapshot"]["supplier_lines"] = [supplier_line(row) for row in data["lines"]]
    else:
        if not pending or pending["status"] != "SUBMITTED" or pending["source_fingerprint"] != payload.source_fingerprint:
            raise HTTPException(409, "待核对版或其来源已变化，请仓库重新提交")
        if kind == DISPUTE_EVENT:
            if len(reason) < 4:
                raise HTTPException(422, "请填写至少四字的异议原因")
            detail["reason"] = reason
    result = dict(version=version, status={SUBMIT_EVENT: "SUBMITTED", CONFIRM_EVENT: "CONFIRMED",
                  DISPUTE_EVENT: "DISPUTED"}[kind], source_fingerprint=data["source_fingerprint"])
    event = core._audit(db, user, factory, kind, ENTITY, identifier, dict(detail, version=version, result=result))
    event.id = event_id
    db.commit()
    return result
