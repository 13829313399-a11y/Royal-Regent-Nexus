"""Link schedule sources to current orders and manage manual order marks."""
from __future__ import annotations

from app.services.carton_sites import CARTON_SITES
import hashlib
import json
from collections import Counter, defaultdict

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.carton_procurement import CartonAuditEvent, CartonImportBatch, CartonOrder
from app.schemas.carton_procurement import CartonOrderCreate
from app.services.auth import AuthContext
from app.services.carton_import_batches import _previous_schedule_by_customer
from app.services.carton_procurement_customers import list_customers
from app.services.carton_procurement_shared import require_carton_factory
from app.services.carton_schedule_tracking import (
    customer_key, demand_snapshot, effective_po, identity, legacy_identity, mark_changes,
    mark_for_row, material_identity, operation_identity, so_identity, tracked,
)


class _ScheduleEventSourceIndex:
    """Index immutable source evidence once per referenced batch during audit replay."""

    def __init__(self, rows, customer_code, *, rejected=False):
        self.rejected = rejected
        self.by_coordinate = defaultdict(list)
        self.unindexed = []
        self.customer_code = customer_code
        self.identities = Counter()
        self.pending_identities = Counter()
        self.legacy_identities = Counter()
        self.prior_identities = Counter()
        for row in rows:
            coordinate = (row.get("source_sheet"), row.get("source_row"))
            try:
                self.by_coordinate[coordinate].append(row)
            except TypeError:
                # Retain equality lookup for unusual coordinates in old JSON.
                self.unindexed.append((coordinate, row))
            if row.get('schedule_section') in (None, '', 'PENDING'):
                self.pending_identities[self._pending_identity(row)] += 1
            if tracked(row):
                self.identities[identity(row)] += 1
                self.legacy_identities[legacy_identity(row)] += 1
                self.prior_identities[so_identity(row)] += 1

    def _pending_identity(self, row):
        return material_identity({**row, 'customer_code': row.get('schedule_customer_code') or self.customer_code})

    def pending_source_is_unique(self, row):
        return self.pending_identities[self._pending_identity(row)] == 1

    def source_at(self, detail):
        coordinate = (detail.get("source_sheet"), detail.get("source_row"))
        try:
            matches = self.by_coordinate.get(coordinate, [])
        except TypeError:
            matches = [row for key, row in self.unindexed if key == coordinate]
        return matches[0] if len(matches) == 1 else None


def _schedule_event_source(
    db: Session, factory_id: str, event_key: str, detail: dict[str, object],
    cache: dict[str, _ScheduleEventSourceIndex],
) -> tuple[str, dict[str, object] | None, str]:
    batch_id = str(detail.get("batch_id") or "")
    if not batch_id:
        return event_key, None, ""
    if batch_id not in cache:
        from app.services.carton_schedule_read import current_read
        scope = current_read(db, factory_id)
        batch = scope.batch(batch_id) if scope else db.get(CartonImportBatch, batch_id)
        try:
            summary = (scope.summary(batch) if scope else json.loads(batch.parse_summary_json or "{}")) if batch and batch.factory_id == factory_id else {}
        except (TypeError, json.JSONDecodeError):
            summary = {}
        customer_code = (summary.get('schedule_customer') or {}).get('customer_code', '')
        cache[batch_id] = _ScheduleEventSourceIndex(
            (row for row in summary.get("rows", []) if isinstance(row, dict)), customer_code,
            rejected=getattr(batch, "status", None) == "REJECTED")
    sources = cache[batch_id]
    row = sources.source_at(detail)
    if row is None:
        return event_key, None, ""
    old_key = legacy_identity(row)
    prior_key = so_identity(row)
    group_key = identity(row)
    operation_key = operation_identity(row, batch_id, sources.identities[group_key] > 1)
    if (event_key == old_key and sources.legacy_identities[old_key] != 1
            or event_key == prior_key and sources.prior_identities[prior_key] != 1):
        # Legacy evidence cannot be assigned to one SO row.
        return event_key, row, operation_key
    prior_duplicate = sources.prior_identities[prior_key] > 1
    prior_operation = hashlib.sha256(json.dumps([prior_key, batch_id, row.get("source_sheet"), row.get("source_row")],
        ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest() if prior_duplicate else prior_key
    key = operation_key if event_key in {old_key, prior_key, prior_operation, group_key, operation_key} else event_key
    return key, row, operation_key


def schedule_order_marks(db: Session, factory_id: str) -> dict[str, dict[str, object]]:
    """Latest manual decision for each business order, scoped to one factory."""
    factory_id = require_carton_factory(factory_id)
    events = db.scalars(select(CartonAuditEvent).where(
        CartonAuditEvent.factory_id == factory_id,
        CartonAuditEvent.entity_type == "schedule_order_mark",
        CartonAuditEvent.event_type == "SCHEDULE_ORDER_MARK_CHANGED",
    ).order_by(CartonAuditEvent.sequence)).all()
    marks: dict[str, dict[str, object]] = {}
    from app.services.carton_schedule_read import current_read
    scope = current_read(db, factory_id)
    cache = scope.source_indexes if scope else {}
    decisions = []
    destinations: dict[str, set[str]] = defaultdict(set)
    for event in events:
        try:
            detail = json.loads(event.detail_json or "{}")
        except (TypeError, json.JSONDecodeError):
            continue
        if not isinstance(detail, dict):
            continue
        key, source, operation_key = _schedule_event_source(db, factory_id, event.entity_id, detail, cache)
        decisions.append((event, detail, key, source, operation_key))
        destinations[event.entity_id].add(key)
    for event, detail, projected_key, source, operation_key in decisions:
        # One legacy key could have been toggled from several different SO rows.
        # Its historical final decision cannot safely be assigned to any one SO.
        key = projected_key if len(destinations[event.entity_id]) == 1 else event.entity_id
        frozen = detail.get("demand_snapshot")
        if not isinstance(frozen, dict) and source is not None and key == operation_key:
            frozen = demand_snapshot(source)
        previous = marks.get(key, {})
        marks[key] = {
            "marked": detail.get("marked") is True,
            "actor": event.actor_name,
            "updated_at": event.created_at,
            "demand_snapshot": frozen, "decision_sequence": event.sequence,
            "batch_id": detail.get("batch_id"),
        }
        index = cache.get(str(detail.get("batch_id") or ""))
        if marks[key]["marked"] and index and index.rejected:
            # Preserve what the operator actually acknowledged. A withdrawn
            # row is no longer a business version against which to raise alerts.
            prior = previous if previous.get("marked") else {}
            marks[key].update(
                effective_snapshot=prior.get("effective_snapshot", prior.get("demand_snapshot")),
                effective_batch_id=prior.get("effective_batch_id", prior.get("batch_id")),
                effective_sequence=prior.get("effective_sequence", prior.get("decision_sequence")),
            )
    missing = [(key, mark) for key, mark in marks.items() if "effective_snapshot" in mark and not mark["effective_snapshot"]]
    if missing:
        from app.services.carton_schedule_read import schedule_read
        with schedule_read(db, factory_id) as read:
            for key, mark in missing:
                basis = read.decisions.manual_reconstruction_basis(key, mark["decision_sequence"])
                if basis:
                    batch, sequence, row = basis
                    # The manual placement still stands. Only later effective
                    # changes relative to a verifiable business source are actionable.
                    mark.update(effective_snapshot=demand_snapshot(row), effective_batch_id=batch.id,
                                effective_sequence=sequence, effective_section=row.get("schedule_section") or "PENDING",
                                reconstructed_basis=True)
    return marks


def _schedule_order_link_evidence(db: Session, factory_id: str):
    """Read current orders with their validated, immutable schedule evidence."""
    events = db.scalars(select(CartonAuditEvent).where(
        CartonAuditEvent.factory_id == factory_id,
        CartonAuditEvent.entity_type == "schedule_order_link",
        CartonAuditEvent.event_type == "SCHEDULE_ORDER_LINKED",
    ).order_by(CartonAuditEvent.sequence)).all()
    if not events:
        return
    orders = {order.id: order for order in db.scalars(select(CartonOrder).where(
        CartonOrder.order_kind == "REGULAR", CartonOrder.factory_id == factory_id, CartonOrder.status != "CANCELLED", CartonOrder.deleted_at.is_(None),
    )).all()}
    from app.services.carton_schedule_read import current_read
    scope = current_read(db, factory_id)
    cache = scope.source_indexes if scope else {}
    for event in events:
        try:
            detail = json.loads(event.detail_json or "{}")
        except (TypeError, json.JSONDecodeError):
            continue
        if not isinstance(detail, dict):
            continue
        order = orders.get(detail.get("order_id"))
        if order is None:
            continue
        if any(str(detail.get(field) or "").strip().casefold() != getattr(order, field).strip().casefold()
               for field in ("contract_no", "item_no")):
            continue
        key, original, operation_key = _schedule_event_source(db, factory_id, event.entity_id, detail, cache)
        from app.services.carton_schedule_tracking import linked_po_matches, normalized
        source_row = original if original is not None else detail
        uses_source_po = detail.get("po_semantics") == "SOURCE_PO"
        if uses_source_po:
            valid_po = normalized(detail.get("customer_po")) == normalized(order.customer_po) == normalized(source_row.get("customer_po"))
        else:
            valid_po = linked_po_matches(source_row, order.customer_po)
        if not valid_po or (detail.get("customer_code") and normalized(detail["customer_code"]) != normalized(order.customer_code)):
            continue
        # An ambiguous historical alias still appears in order state, but does
        # not establish an exact source for projecting a file onto that order.
        evidence = None
        if original is not None and key == operation_key:
            index = cache[str(detail.get('batch_id') or '')]
            evidence = (original, index.pending_source_is_unique(original))
        yield key, order, evidence, detail


def _schedule_order_links(db: Session, factory_id: str) -> dict[str, list[str]]:
    """Retain explicit source-to-order evidence, excluding deleted/cancelled orders."""
    from app.services.carton_procurement import _schedule_order_link_evidence

    links: dict[str, list[str]] = {}
    for key, order, _, _ in _schedule_order_link_evidence(db, factory_id):
        ids = links.setdefault(key, [])
        if order.id not in ids:
            ids.append(order.id)
    return links


def schedule_order_state(db: Session, factory_id: str, *, decisions=False) -> dict[str, dict[str, object]]:
    from app.services.carton_procurement import _schedule_order_links

    factory_id = require_carton_factory(factory_id)
    from app.services.carton_schedule_read import current_read
    scope = current_read(db, factory_id)
    state = schedule_order_marks(db, factory_id)
    links = scope.links if scope else _schedule_order_links(db, factory_id)
    for key, order_ids in links.items():
        state.setdefault(key, {"marked": False, "actor": "", "updated_at": ""}).update(
            order_ids=list(order_ids), explicit_order_ids=order_ids)
    from app.services.carton_schedule_order_matching import read_matches
    current = scope.po_matches if scope else read_matches(db, factory_id)
    for row in current["rows"]:
        key = str(row.get("schedule_identity") or identity(row))
        entry = state.setdefault(key, {"marked": False, "actor": "", "updated_at": ""})
        entry.update(matching_order_ids=current["matches"].get(key, []),
                     ambiguous_order_ids=current["ambiguous"].get(key, []))
    from app.services.carton_order_split import live_plans
    for plan in scope.plans if scope else live_plans(db, factory_id):
        for target in plan["targets"]:
            key = identity({"schedule_customer_code": plan["customer_code"], "contract_no": target["contract_no"], "item_no": plan["item_no"], "customer_po": target.get("customer_po")})
            entry = state.setdefault(key, {"marked": False, "actor": "", "updated_at": ""})
            ids = entry.setdefault("order_ids", [])
            if plan["order_id"] not in ids:
                ids.append(plan["order_id"])
            entry.setdefault("split_ids", []).append(plan["id"])
    if decisions:
        from app.services.carton_schedule_read import schedule_read
        from app.services.carton_schedule_decisions import decision_map
        with schedule_read(db, factory_id) as read:
            for key, decision in decision_map(read, state).items():
                state.setdefault(key, {"marked": False, "actor": "", "updated_at": ""})["decision"] = decision
    return state


def _legacy_schedule_orders(db: Session, factory_id: str, row, customer_code: str):
    if row.get("schedule_customer_code") or row.get("schedule_identity_duplicate") or not customer_code:
        return []
    from app.services.carton_schedule_tracking import normalized
    current_orders = db.scalars(select(CartonOrder).where(CartonOrder.order_kind == "REGULAR", CartonOrder.factory_id == factory_id,
        CartonOrder.customer_code == customer_code, CartonOrder.status != "CANCELLED", CartonOrder.deleted_at.is_(None)))
    return [order for order in current_orders if normalized(order.contract_no) == normalized(row.get("contract_no"))
            and normalized(order.item_no) == normalized(row.get("item_no"))
            and (not effective_po(row) or normalized(order.customer_po) in {
                normalized(row.get("customer_po")), effective_po(row)})]


def _schedule_source_for_order(db: Session, factory_id: str, payload: CartonOrderCreate) -> dict[str, object] | None:
    source = payload.schedule_source
    if source is None:
        return None
    from app.services.carton_schedule_read import schedule_read
    with schedule_read(db, factory_id) as read:
        return _valid_schedule_purchase_source(db, read, factory_id, payload, source)


def _valid_schedule_purchase_source(db, read, factory_id, payload, source):
    from app.services.carton_procurement import _schedule_order_links
    from app.services.carton_schedule_summary import guard_source
    batch = read.batch(source.batch_id)
    if batch is None or batch.import_type != "WEEKLY_SCHEDULE" or batch.status == "REJECTED":
        raise HTTPException(404, "有效的业务排期批次不存在")
    row = read.row_at(batch, source.source_sheet, source.source_row)
    if row is None:
        raise HTTPException(404, "排期明细不存在")
    resolved_customer = "" if row.get("schedule_customer_code") else schedule_source_customer(db, factory_id, row)
    bound = guard_source(db, factory_id, row, batch.id, resolved_customer=resolved_customer)
    key = identity(row)
    if row.get("schedule_customer_code") and row["schedule_customer_code"] != payload.customer_code:
        raise HTTPException(422, "新订单客户必须与导入排期时选择的基础客户一致")
    if not key or not tracked(row) or row.get("schedule_section") != "PENDING":
        raise HTTPException(422, "只能使用待下单区的正单、加单、改单、补充合同、已核实的恢复单或正式 PO 新建订单")
    if row.get("schedule_change") == "REVIEW_REQUIRED" and not row.get("schedule_identity_duplicate") and not bound:
        raise HTTPException(409, "业务订单身份不唯一，请先核对排期")
    if not isinstance(row.get("quantity"), (int, float)) or row["quantity"] <= 0:
        raise HTTPException(422, "来源排期数量无效，请先核对")
    if any(str(row.get(field) or "").strip().casefold() != getattr(payload, field).strip().casefold()
           for field in ("contract_no", "item_no")):
        raise HTTPException(422, "来源排期的合同和货号与新订单不一致，请重新核对")
    from app.services.carton_schedule_tracking import normalized
    if normalized(row.get("customer_po")) != normalized(payload.customer_po):
        raise HTTPException(422, "来源排期的客户 PO 与新订单不一致，请核对原表 P/O#；SO 不能代替客户 PO")
    if not bound:
        customer = customer_key(row)
        history = _previous_schedule_by_customer(db, factory_id, {customer}, include_untracked=True)
        latest = [item for item in history.get(customer, ()) if identity(item) == key]
        if not latest or (len(latest) != 1 and not row.get("schedule_identity_duplicate")) or any(
            not tracked(item) or item.get("schedule_section") != "PENDING" for item in latest
        ):
            raise HTTPException(409, "最新排期已退单、走货或身份不唯一，请刷新后核对")
        if row.get("schedule_identity_duplicate") and any(item.get("_batch_id") != batch.id for item in latest):
            raise HTTPException(409, "该重复 SO 来源不是最新有效批次，请在最新排期中核对后操作")
        if any(normalized(item.get("customer_po")) != normalized(row.get("customer_po")) for item in latest):
            raise HTTPException(409, "最新排期的客户 PO 已变化，请刷新最新来源后重新核对")
        if not row.get("schedule_identity_duplicate") and any(demand_snapshot(item) != demand_snapshot(row) for item in latest):
            raise HTTPException(409, "最新排期的数量、装箱或交期已变化，请刷新最新来源后重新核对")
    operation_key = str(row["schedule_identity"])
    source_mark = mark_for_row(row, schedule_order_marks(db, factory_id))
    if source_mark.get("marked") or source_mark.get("review_required") or _schedule_order_links(db, factory_id).get(operation_key):
        raise HTTPException(409, "该业务排期已标记下单或已建订单，请查看原订单，勿重复下单")
    from app.services.carton_order_split import schedule_matches
    if not row.get("schedule_identity_duplicate") and schedule_matches(db, factory_id, row):
        raise HTTPException(409, "该业务排期已关联拆分采购，请查看原订单拆单记录，勿重复下单")
    from app.services.carton_schedule_quantity_matching import read_matches, proof_matches, BASIS
    if any(proof_matches(row, proof) for proofs in read_matches(db, factory_id).values() for proof in proofs):
        raise HTTPException(409, "该排期已有数量及装箱一致的手动订单或待核对候选，请查看原订单，勿重复下单")
    from app.services.carton_schedule_order_matching import read_matches as read_po_matches
    current = read_po_matches(db, factory_id)
    if current["matches"].get(operation_key) or current["ambiguous"].get(operation_key):
        raise HTTPException(409, "该业务排期已有客户 PO / SO 匹配订单或待核对候选，请查看原订单，勿重复下单")
    if _legacy_schedule_orders(db, factory_id, row, payload.customer_code):
        raise HTTPException(409, "该旧排期已有客户 PO / SO 匹配订单，请核对原订单，勿重复下单")
    existing = db.get(CartonOrder, row.get("order_id")) if row.get("order_id") and row.get("match_basis") != BASIS else None
    if existing and existing.factory_id == factory_id and existing.status != "CANCELLED" and existing.deleted_at is None:
        raise HTTPException(409, "该业务排期已关联订单，请查看原订单，勿重复下单")
    return row


def _schedule_mark_order_conflict(db, factory_id, selected):
    """Use live association evidence before recording an external order mark."""
    from app.services.carton_procurement import _schedule_order_links
    from app.services.carton_order_split import annotate_schedule, live_plans, schedule_matches
    from app.services.carton_schedule_order_matching import read_matches as read_po_matches
    from app.services.carton_schedule_quantity_matching import proof_matches, read_matches as read_quantity_matches

    links = _schedule_order_links(db, factory_id)
    current = read_po_matches(db, factory_id)
    splits = live_plans(db, factory_id)
    remaining = []
    for key, row, customer_code in selected:
        matched = current["matches"].get(key, [])
        if any(order_id in links.get(key, []) for order_id in matched):
            return row
        candidates = [] if row.get("schedule_identity_duplicate") else schedule_matches(db, factory_id, row, splits)
        if candidates:
            if len(candidates) == 1 and not (matched or current["ambiguous"].get(key)):
                projected = dict(row, split_id=None)
                annotate_schedule(db, factory_id, projected, [candidates[0][0]])
                if projected["split_id"]:
                    return row
            continue
        if matched or len(_legacy_schedule_orders(db, factory_id, row, customer_code)) == 1:
            return row
        remaining.append((key, row))
    if not remaining:
        return None
    quantity = defaultdict(list)
    for proofs in read_quantity_matches(db, factory_id).values():
        for proof in proofs:
            if proof.get("ambiguous") is False:
                quantity[proof["schedule_identity"]].append(proof)
    return next((row for key, row in remaining if any(proof_matches(row, proof) for proof in quantity[key])), None)


def set_schedule_order_mark(
    db: Session, factory_id: str, batch_id: str, source_sheet: str,
    source_row: int, marked: bool, user: AuthContext, *, reason: str = "",
) -> dict[str, object]:
    result = set_schedule_order_marks(db, factory_id, batch_id, [(source_sheet, source_row)], marked, user, reason=reason)
    return result["items"][0]


def schedule_source_customer(db, factory, row):
    code = str(row.get("schedule_customer_code") or "")
    if code:
        return code
    name = " ".join(str(row.get("source_customer_name") or row.get("customer_name") or "").split()).casefold()
    matches = [customer for customer in list_customers(db, factory)
               if " ".join(customer.customer_name.split()).casefold() == name]
    return matches[0].customer_code if len(matches) == 1 else ""


def set_schedule_order_marks(
    db: Session, factory_id: str, batch_id: str, sources: list[tuple[str, int]],
    marked: bool, user: AuthContext, *, reason: str = "", bulk_registration: bool = False,
) -> dict[str, object]:
    """Validate the entire selection before recording one atomic manual decision."""
    factory_id = require_carton_factory(factory_id)
    from app.services.carton_schedule_read import schedule_read
    with schedule_read(db, factory_id) as read:
        points = [(batch_id, source_sheet, source_row) for source_sheet, source_row in sources]
        return _set_schedule_order_marks(db, factory_id, points, marked, user, reason=reason,
                                         bulk_registration=bulk_registration, read=read)


def set_effective_schedule_order_marks(db, factory_id, sources, marked, user, *, reason="", same_batch_review=False):
    factory_id = require_carton_factory(factory_id)
    from app.services.carton_schedule_read import schedule_read
    with schedule_read(db, factory_id) as read:
        try:
            return _set_schedule_order_marks(db, factory_id, sources, marked, user, reason=reason,
                                             bulk_registration=True, read=read, require_current=True, same_batch_review=same_batch_review)
        except Exception:
            db.rollback()
            raise


def _set_schedule_order_marks(db, factory_id, sources, marked, user, *, reason, bulk_registration, read,
                              require_current=False, same_batch_review=False):
    from app.services.carton_procurement import (
        _audit, _lock_receipt_factory, ensure_customer_operation, uuid4,
    )

    from app.services.carton_schedule_summary import for_read
    if not sources or len(sources) > 100 or len(set(sources)) != len(sources):
        raise HTTPException(422, "每次请选择 1 至 100 条不同的业务排期记录")
    if factory_id in CARTON_SITES and not marked and len(sources) > 1:
        raise HTTPException(422, "请逐条撤销人工已下单标记")
    _lock_receipt_factory(db, factory_id)
    marks = schedule_order_marks(db, factory_id)
    strict_positive = factory_id in CARTON_SITES and marked
    selected: list[tuple[str, dict[str, object], str]] = []
    selected_batches: list[str] = []
    selected_identities: set[str] = set()
    for batch_id, source_sheet, source_row in sources:
        batch = read.batch(batch_id)
        if batch is None or batch.import_type != "WEEKLY_SCHEDULE" or batch.status == "REJECTED":
            raise HTTPException(404, "有效的业务排期批次不存在")
        row = read.row_at(batch, source_sheet, source_row)
        if row is None:
            raise HTTPException(404, "排期明细不存在，所选记录均未修改")
        key = str(row.get("schedule_identity") or "")
        if key in for_read(read).pending:
            raise HTTPException(409, "该行纠错待审核，暂不能调整标记")
        if not key or not tracked(row) or row.get("schedule_section") != "PENDING":
            raise HTTPException(422, "只有身份完整且位于待下单区的正单、加单、改单、补充合同、已核实的恢复单或正式 PO 可标记已下单")
        if row.get("schedule_change") == "REVIEW_REQUIRED" and not row.get("schedule_identity_duplicate") and not row.get("schedule_customer_code"):
            raise HTTPException(409, "本批次业务订单身份不唯一，请先人工核对，所选记录均未修改")
        if not isinstance(row.get("quantity"), (int, float)) or row["quantity"] <= 0:
            raise HTTPException(422, "来源排期数量无效，所选记录均未修改")
        code = schedule_source_customer(db, factory_id, row)
        if strict_positive and not code:
            raise HTTPException(409, "排期来源缺少可核实的客户，请先核实原表")
        ensure_customer_operation(db, user, factory_id, code)
        if marked or require_current:
            from app.services.carton_schedule_summary import guard_source
            if not guard_source(db, factory_id, row, batch.id, resolved_customer=code):
                if require_current:
                    raise HTTPException(409, "来源排期未绑定有效客户，所选记录均未修改")
                customer = customer_key(row)
                history = _previous_schedule_by_customer(db, factory_id, {customer}, include_untracked=True)
                latest = [item for item in history.get(customer, ()) if identity(item) == identity(row)]
                if (len(latest) != 1 or not tracked(latest[0]) or latest[0].get("schedule_section") != "PENDING"
                        or demand_snapshot(latest[0]) != demand_snapshot(row)):
                    raise HTTPException(409, "最新排期的状态或需求已变化，请在最新排期中核对后标记")
        if require_current:
            # A same-batch correction may include rows already in the requested state.
            # Keep every selected coordinate in the permission, version and order checks.
            unchanged = bool(mark_for_row(row, marks).get("marked")) == marked
            if key in selected_identities or (unchanged and not same_batch_review):
                raise HTTPException(409, "所选排期已有相同标记或来源重复，请刷新后重新选择")
            selected_identities.add(key)
        selected.append((key, row, code))
        selected_batches.append(batch_id)
    if strict_positive:
        from app.services.carton_schedule_read import schedule_read
        with schedule_read(db, factory_id) as read:
            decisions = read.decisions
            for (key, row, code), batch_id in zip(selected, selected_batches):
                mark = mark_for_row(row, marks)
                if mark.get("review_required") or bulk_registration and mark.get("marked"):
                    raise HTTPException(409, "排期已有下单标记或下单依据待核实，请重新选择")
                if key not in decisions.rows or decisions.latest(key)["batch_id"] != batch_id:
                    raise HTTPException(409, "排期批次已更新，请刷新后重新选择")
                if not decisions.bulk_source_allowed(key, incremental=bool(row.get("schedule_customer_code"))):
                    raise HTTPException(409, "来源或候选订单待核实，请先核对原单，再办理下单标记")
                if read.links.get(key) or decisions.matches.get(key) or _legacy_schedule_orders(db, factory_id, row, code):
                    raise HTTPException(409, "已有正式采购单或候选订单，请先核实原单")
    else:
        conflict = _schedule_mark_order_conflict(db, factory_id, selected)
        if conflict is not None:
            raise HTTPException(409, f"排期 {conflict.get('contract_no')} {conflict.get('item_no')} 已关联正式订单，请查看原订单。本次标记未保存。")
    operation_id = f"SM-{uuid4().hex}"
    changed_count = 0
    for (key, row, _), batch_id in zip(selected, selected_batches):
        current = marks.get(key, {}).get("marked") is True
        if current != marked or mark_for_row(row, marks).get("review_required") or (marked and mark_changes(row, mark_for_row(row, marks))):
            _audit(db, user, factory_id, "SCHEDULE_ORDER_MARK_CHANGED", "schedule_order_mark", key, {
                "marked": marked, "batch_id": batch_id, "source_sheet": row["source_sheet"],
                "source_row": row["source_row"], "customer": row.get("source_customer_name") or row.get("customer_name"),
                "contract_no": row.get("contract_no"), "customer_po": row.get("customer_po"),
                "item_no": row.get("item_no"), "source_reference": row.get("source_reference"),
                "operation_id": operation_id,
                "demand_snapshot": demand_snapshot(row), "reason": reason.strip(),
            })
            changed_count += 1
    db.commit()
    return {"items": [{"identity": key, "marked": marked, "demand_snapshot": demand_snapshot(row)} for key, row, _ in selected], "changed_count": changed_count}
