"""Collect immutable references once per factory for schedule display and withdrawal."""
from collections import defaultdict
from dataclasses import dataclass, field
import json

from sqlalchemy import select

from app.models.carton_procurement import CartonAuditEvent, CartonException, CartonOrder
from app.services.carton_schedule_display_evidence import source_kind
from app.services.carton_schedule_tracking import identity, legacy_identity, normalized, so_identity

ORDER_EVENTS = {"SCHEDULE_ORDER_LINKED", "SCHEDULE_BATCH_ORDERS_CREATED", "SCHEDULE_ORDER_ANCHORED",
                "ORDER_SUBMITTED_SUPPLIER", "HISTORY_ORDER_PLACED", "HISTORY_ORDER_IMPORTED", "OPENING_PURCHASE_CARRIED", "OPENING_PURCHASE_IMPORTED"}
WORK_EVENTS = {"SCHEDULE_ORDER_MARK_CHANGED", "SCHEDULE_CHANGE_REVIEWED"}
ASSET_EVENTS = {"CARTON_ASSET_TARGETS_V1", "CARTON_ASSET_TARGETS_V1_EXTENDED", "CARTON_ASSET_SUPPLIER_TARGETS"}
EXCEPTION_EVENTS = {"EXCEPTION_STATUS_UPDATED", "EXCEPTION_BULK_STATUS_UPDATED", "EXCEPTION_COMMENT_ADDED"}
SOURCE_EVENT = "BUSINESS_SCHEDULE_SYNCED"
MATERIAL_EVENT = "CARTON_MATERIAL_CHANGED"
MISSING_EVENT = "SCHEDULE_MISSING_REVIEWED"
PURCHASE_EVENT = "ORDER_CREATED"
PURCHASE_UPDATE_EVENT = "ORDER_UPDATED"
SPLIT_EVENT = "ORDER_SPLIT_CREATED"
DISTINCT_REVISION_EVENT = "SCHEDULE_POSSIBLE_REVISIONS_DISTINCT"


def coordinate(row, *, target=False):
    batch, sheet, number = (
        (row.get("id"), row.get("sheet"), row.get("row")) if target
        else (row.get("batch_id"), row.get("source_sheet"), row.get("source_row"))
    )
    return ((batch, sheet, number) if isinstance(batch, str) and batch
            and isinstance(sheet, str) and sheet.strip() and type(number) is int and number > 0 else None)


def aliases(row):
    keys = (row.get("schedule_identity"), identity(row), legacy_identity(row), so_identity(row))
    return {key for key in keys if isinstance(key, str) and key}


def purchase_evidence(context, row):
    if row.get("match_status") == "AMBIGUOUS" or row.get("legacy_match_stale"):
        return True
    for key in aliases(row):
        state = context.marks.get(key, {})
        if any(state.get(field) for field in ("ambiguous_order_ids", "matching_order_ids", "order_ids", "explicit_order_ids")):
            return True
    return bool(context.matching(row) or context.quantity_review(row))


@dataclass
class References:
    points: dict = field(default_factory=lambda: defaultdict(set))
    batches: dict = field(default_factory=lambda: defaultdict(set))
    identities: dict = field(default_factory=lambda: defaultdict(set))
    unknown: set = field(default_factory=set)
    changed_exceptions: set = field(default_factory=set)
    exceptions: dict = field(default_factory=dict)
    purchases: dict = field(default_factory=lambda: defaultdict(dict))
    promoted: set = field(default_factory=set)
    audit_version: int = 0
    distinct_revisions: set = field(default_factory=set)
    verified_orders: dict = field(default_factory=lambda: defaultdict(set))

    def verify_order_source(self, source, order_id):
        location = coordinate(source) if isinstance(source, dict) else None
        if location and isinstance(order_id, str) and order_id:
            self.verified_orders[location].add(order_id)

    def add(self, data, reason, *, target=False, key=""):
        if not isinstance(data, dict):
            self.unknown.add(reason)
            return
        batch = data.get("id" if target else "batch_id")
        point = coordinate(data, target=target)
        if point:
            self.points[point].add(reason)
        elif isinstance(batch, str) and batch:
            self.batches[batch].add(reason)
        else:
            key = data.get("identity") or data.get("schedule_identity") or key
            if isinstance(key, str) and key:
                self.identities[key].add(reason)
            else:
                self.unknown.add(reason)

    def purchase(self, customer, contract, item, po, reason):
        key = tuple(map(normalized, (customer, contract, item)))
        if key[0] and any(key[1:]):
            self.purchases[key].setdefault(normalized(po), set()).add(reason)

    def purchase_reasons(self, row):
        key = tuple(map(normalized, (row.get("schedule_customer_code"),
                                    row.get("contract_no") or row.get("reference"), row.get("item_no"))))
        variants = self.purchases.get(key, {})
        po = {normalized(row.get(field)) for field in ("source_reference", "customer_po")} - {""}
        return {reason for item, reasons in variants.items() if not po or not item or item in po for reason in reasons}

    def row_reasons(self, batch, row):
        point = coordinate({**row, "batch_id": batch})
        result = set(self.unknown) | self.batches.get(batch, set())
        if point:
            result.update(self.points.get(point, ()))
        else:
            result.add("来源坐标不明")
        for key in aliases(row):
            result.update(self.identities.get(key, ()))
        if row.get("manual_ordered") or row.get("order_id"):
            result.add("原始采购关联或人工标记")
        return result | self.purchase_reasons(row)

    def batch_reasons(self, batch, rows):
        result = set(self.unknown) | self.batches.get(batch, set())
        coordinates = set()
        for row in rows:
            if not isinstance(row, dict):
                result.add("来源明细无法核实")
                continue
            point = coordinate({**row, "batch_id": batch})
            if point is None or point in coordinates:
                result.add("来源坐标缺失或重复")
            coordinates.add(point)
            result.update(self.row_reasons(batch, row))
        # Old events can refer to a row that the current parser can no longer locate.
        for point in self.points.keys():
            if point[0] == batch:
                result.update(self.points[point])
        return result


def _details(raw):
    try:
        value = json.loads(raw or "{}")
        return value if isinstance(value, dict) else None
    except (ValueError, TypeError):
        return None


def _coverage_cases(read, references, reviews):
    cases = set()
    for batch, _ in read.ordered_entries:
        data = read.coverage_summary(batch, include_rows=batch.status != "REJECTED")
        if source_kind(data) == "UNKNOWN":
            references.batches[batch.id].add("业务同步来源无法核实")
        customer = data.get("schedule_customer")
        if "schedule_customer" in data and (not isinstance(customer, dict)
            or "customer_code" in customer and not isinstance(customer["customer_code"], str)):
            references.batches[batch.id].add("客户绑定证据无法核实")
        seen_points = set()
        for row in data.get("rows") or ():
            if not isinstance(row, dict):
                continue
            referenced = {**row, "batch_id": batch.id}
            coord = coordinate(referenced)
            if coord is not None and coord in seen_points:
                references.add(referenced, "原批次来源坐标重复")
            seen_points.add(coord)
            if row.get("manual_ordered") or row.get("order_id"):
                references.add(referenced, "原始采购关联或人工标记")
        scope = data.get("schedule_coverage", {})
        if not isinstance(scope, dict):
            references.unknown.add("范围核实证据无法读取")
            continue
        if any(key in scope and not isinstance(scope[key], (list, tuple)) for key in ("missing_rows", "excluded_rows")):
            references.batches[batch.id].add("范围核实证据无法读取")
            continue
        if "as_of_date" in scope and scope["as_of_date"] is not None and not isinstance(scope["as_of_date"], str):
            references.batches[batch.id].add("范围声明日期无法核实")
        cases_value = scope.get("missing_rows", ())
        if not isinstance(cases_value, (list, tuple)):
            references.batches[batch.id].add("范围核实证据无法读取")
            continue
        for case in cases_value:
            if not isinstance(case, dict) or not all(isinstance(case.get(key), str)
                    for key in ("id", "identity", "customer_code", "coverage_start", "coverage_end")):
                references.batches[batch.id].add("范围核实证据无法读取")
                continue
            case_id = case.get("id")
            if not isinstance(case_id, str):
                references.batches[batch.id].add("范围核实证据无法读取")
                continue
            cases.add(case_id)
            reason = "已办理缺行核实" if case_id in reviews else "被范围缺行证据引用"
            references.batches[batch.id].add(reason)
            sources = case.get("source_rows")
            if not isinstance(sources, list):
                references.unknown.add("缺行核实来源坐标无法读取")
                continue
            for source in sources:
                references.add(source, reason)
    if reviews - cases:
        references.unknown.add("旧缺行核实无法定位")


def _material_targets(data, references):
    state = data.get("state")
    action = data.get("action")
    if not isinstance(state, dict):
        references.unknown.add("历史资料绑定无法核实")
        return
    targets = [state.get("target")] if "target" in state else []
    if action in {"BIND_ORDER", "BIND_ORDER_MANUAL"} and not targets:
        references.unknown.add("历史资料绑定无法核实")
    assignments = state.get("assignments")
    if isinstance(assignments, dict):
        for entries in assignments.values():
            if not isinstance(entries, list):
                references.unknown.add("历史资料映射无法核实")
                continue
            for entry in entries:
                targets.append(entry.get("target") if isinstance(entry, dict) else None)
    elif action == "MAP_ORDER":
        references.unknown.add("历史资料映射无法核实")
    for target in targets:
        if not isinstance(target, dict):
            if action in {"BIND_ORDER", "BIND_ORDER_MANUAL", "MAP_ORDER"}:
                references.unknown.add("历史资料目标无法核实")
        elif target.get("kind") == "SCHEDULE":
            references.add(target, "箱唛或资料历史绑定", target=True)


def load(read):
    references = References()
    reviews = set()
    kinds = ORDER_EVENTS | WORK_EVENTS | ASSET_EVENTS | EXCEPTION_EVENTS | {
        SOURCE_EVENT, MATERIAL_EVENT, MISSING_EVENT, PURCHASE_EVENT, PURCHASE_UPDATE_EVENT, SPLIT_EVENT, DISTINCT_REVISION_EVENT, "SCHEDULE_IMPORT_UNDONE",
    }
    query = select(CartonAuditEvent.sequence, CartonAuditEvent.event_type, CartonAuditEvent.entity_id,
                   CartonAuditEvent.detail_json).where(
        CartonAuditEvent.factory_id == read.factory, CartonAuditEvent.event_type.in_(kinds)
    )
    regular_orders = select(CartonOrder.id).where(CartonOrder.factory_id == read.factory, CartonOrder.order_kind == "REGULAR")
    query = query.where((CartonAuditEvent.event_type != PURCHASE_UPDATE_EVENT) | CartonAuditEvent.entity_id.in_(regular_orders))
    for sequence, kind, entity, raw in read.db.execute(query):
        references.audit_version = max(references.audit_version, sequence)
        data = _details(raw)
        if kind in EXCEPTION_EVENTS:
            references.changed_exceptions.add(entity)
            if data and isinstance(data.get("exception_ids"), list):
                references.changed_exceptions.update(value for value in data["exception_ids"] if isinstance(value, str))
            continue
        if kind == MISSING_EVENT:
            reviews.add(entity)
            continue
        if kind == "SCHEDULE_IMPORT_UNDONE":
            continue
        if data is None:
            references.unknown.add("旧操作记录无法核实")
            continue
        if kind == DISTINCT_REVISION_EVENT:
            sources = data.get("sources")
            if isinstance(sources, list) and len(sources) == 2 and all(isinstance(row, dict) for row in sources):
                points = [coordinate(row) for row in sources]
                if all(points) and points[0] != points[1]:
                    references.distinct_revisions.add(frozenset(points))
                    for row in sources:
                        references.add(row, "已确认是两笔独立需求")
        elif kind in {PURCHASE_EVENT, "OPENING_PURCHASE_IMPORTED"}:
            if data.get("order_kind") in (None, "REGULAR"):
                references.purchase(data.get("customer_code"), data.get("contract_no"), data.get("item_no"),
                                    data.get("customer_po"), "历史采购单留痕")
        elif kind == PURCHASE_UPDATE_EVENT:
            for change in ("before", "after"):
                snapshot = data.get(change)
                if isinstance(snapshot, dict):
                    references.purchase(snapshot.get("customer_code"), snapshot.get("contract_no"), snapshot.get("item_no"),
                                        snapshot.get("customer_po"), "采购单历史修订留痕")
                else:
                    references.unknown.add("历史采购修订无法读取")
        elif kind == SPLIT_EVENT:
            plan = data.get("plan")
            if not isinstance(plan, dict) or not isinstance(plan.get("targets"), list):
                references.unknown.add("旧拆单证据无法读取")
                continue
            for target in plan["targets"]:
                if isinstance(target, dict):
                    references.purchase(plan.get("customer_code"), target.get("contract_no"), plan.get("item_no"),
                                        target.get("customer_po"), "旧拆单目标留痕")
                else:
                    references.unknown.add("旧拆单目标无法读取")
        elif kind == SOURCE_EVENT:
            event_source_kind = data.get("source_kind")
            if event_source_kind == "GENERATED":
                references.promoted.add(entity)
                references.batches[entity].add("已被正式定稿复用")
            elif event_source_kind != "UPLOADED":
                references.batches[entity].add("历史同步来源无法核实")
        elif kind == MATERIAL_EVENT:
            _material_targets(data, references)
        elif kind in ASSET_EVENTS:
            targets = data.get("targets")
            if not isinstance(targets, list):
                references.unknown.add("历史资料绑定无法核实")
                continue
            for target in targets:
                if not isinstance(target, dict):
                    references.unknown.add("历史资料绑定无法核实")
                elif target.get("kind") == "SCHEDULE":
                    references.add(target, "箱唛或资料历史绑定", target=True)
        elif kind == "SCHEDULE_BATCH_ORDERS_CREATED":
            sources = data.get("sources")
            if not isinstance(sources, list):
                references.unknown.add("历史批量下单来源无法核实")
                continue
            for source in sources:
                references.add(source, "历史批量下单")
        elif kind in {"SCHEDULE_ORDER_LINKED", "SCHEDULE_ORDER_MARK_CHANGED"}:
            references.add(data, "采购单或人工标记留痕", key=entity)
            if kind == "SCHEDULE_ORDER_LINKED":
                references.verify_order_source(data, data.get("order_id"))
        elif kind == "SCHEDULE_ORDER_ANCHORED":
            snapshot = data.get("schedule_snapshot")
            references.add(snapshot, "旧版下单依据")
            references.verify_order_source(snapshot, entity)
        elif kind == "SCHEDULE_CHANGE_REVIEWED":
            snapshot = data.get("schedule_snapshot")
            references.add(snapshot, "变更核对", key=entity)
            references.verify_order_source(snapshot, data.get("order_id"))
            if isinstance(snapshot, dict) and "manual_return_source" in snapshot:
                references.add(snapshot["manual_return_source"], "人工标记变更核对的前版依据")
        else:
            # Ordinary historical purchase events may not contain any schedule snapshots.
            snapshots = data.get("schedule_snapshots")
            if isinstance(snapshots, list):
                for snapshot in snapshots:
                    references.add(snapshot, "采购单下发依据")
                    if kind == "ORDER_SUBMITTED_SUPPLIER":
                        references.verify_order_source(snapshot, entity)
            elif snapshots is not None:
                references.unknown.add("采购单下发依据无法核实")
    archived = select(CartonOrder.customer_code, CartonOrder.contract_no, CartonOrder.item_no, CartonOrder.customer_po)
    archived = archived.where(CartonOrder.factory_id == read.factory, CartonOrder.order_kind == "REGULAR",
                              (CartonOrder.status == "CANCELLED") | CartonOrder.deleted_at.is_not(None))
    for row in read.db.execute(archived):
        references.purchase(*row, "已取消或软删采购单留痕")
    _coverage_cases(read, references, reviews)
    active = {batch.id: batch for batch, _ in read.ordered_entries if batch.status != "REJECTED"}
    references.exceptions = exceptions_for_batches(read.db, read.factory, active)
    for batch_id, exceptions in references.exceptions.items():
        if any(not automatic_exception(item, references, active[batch_id]) for item in exceptions):
            references.batches[batch_id].add("存在人工办理或证据不明的异常")
    return references


AUTO_CATEGORIES = {
    "SCHEDULE_NEW_ORDER", "SCHEDULE_CANCELLED", "SCHEDULE_CANCELLED_AFTER_ORDER",
    "QUANTITY_MISMATCH", "SCHEDULE_DATE_MISMATCH", "MISSING_ORDER", "AMBIGUOUS_MATCH",
    "SCHEDULE_REVIEW_REQUIRED",
}


def exceptions_for_batches(db, factory, batches):
    result = defaultdict(list)
    if batches:
        query = select(CartonException).where(CartonException.factory_id == factory,
            CartonException.source_type == "WEEKLY_SCHEDULE", CartonException.source_id.in_(batches))
        for item in db.scalars(query):
            result[item.source_id].append(item)
    return result


def automatic_exception(item, refs, batch):
    return (item.id not in refs.changed_exceptions and item.category in AUTO_CATEGORIES
            and item.revision == 1 and item.status == "OPEN" and not item.resolved_by
            and not item.resolved_at and not item.resolution_note
            and item.created_by == batch.imported_by and item.updated_by == item.created_by
            and item.updated_at == item.created_at)
