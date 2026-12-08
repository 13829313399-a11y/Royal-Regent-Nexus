"""Current effective weekly schedule and work queues for a factory."""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from functools import cached_property
import hashlib
import json

from fastapi import HTTPException

from app.services.carton_schedule_decisions import PLACED, changes, field_change
from app.services.carton_schedule_read import schedule_read
from app.services.carton_schedule_tracking import demand_snapshot, identity, normalized, tracked

TERMINAL = {"CANCELLED", "SHIPPED"}
QUEUES = ("ATTENTION", "FUTURE", "ORDERED")
UNBOUND = "__UNBOUND__"


def point(row):
    return row.get("source_sheet"), row.get("source_row")


def sync_time(value):
    try:
        stamp = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return stamp.astimezone(timezone.utc) if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


@dataclass(frozen=True)
class Version:
    day: str | None
    received: datetime | None

    def predates(self, prior):
        return bool((self.day and prior.day and self.day < prior.day)
                    or (self.received and prior.received and self.received < prior.received))

    def including(self, new):
        return Version(new.day or self.day, new.received or self.received)


@dataclass
class Source:
    batch: object
    row: dict
    problem: str = ""
    before: dict | None = None
    difference: tuple = ()
    previous_source: dict | None = None

    @cached_property
    def demand(self):
        return dict(demand_snapshot(self.row), section=self.row.get("schedule_section") or "PENDING")


class EffectiveSchedule:
    def __init__(self, read):
        self.good = {}
        self.conflicts = {}
        self.review_barriers = {}
        self.unidentified = []
        self.other_types = {}
        self.accepted = set()
        self.by_point = {}
        self.processed_rows = 0
        seen_batches = set()
        batches = []
        for batch, sequence in read.ordered_entries:
            if batch.id not in seen_batches:
                seen_batches.add(batch.id)
                batches.append((batch, sequence))
        self.versions = []
        fingerprints = set()
        watermarks = {}
        for batch, sequence in reversed(batches):
            pg_version = read.versions.get(batch.id)
            self.versions.append((batch.id, batch.status, sequence, pg_version))
            if batch.status == "REJECTED":
                continue
            data = read.projection(batch)
            business = data.get("business_source") or {}
            owner = (data.get("schedule_customer") or {}).get("customer_code")
            fingerprint = business.get("semantic_sha256")
            if owner and fingerprint:
                replay = (owner, fingerprint)
                if replay in fingerprints:
                    continue
                fingerprints.add(replay)
            version = Version((data.get("schedule_coverage") or {}).get("as_of_date"),
                              sync_time(business.get("received_at")))
            rows = [(self.key(row), row) for row in data.get("rows", ()) if isinstance(row, dict)]
            self.processed_rows += len(rows)
            counts = Counter(key for key, _ in rows if key)
            for key, row in rows:
                if not key:
                    self.unidentified.append(Source(batch, row, "未绑定客户" if not self.customer_code(row) else "缺少订单身份"))
                    continue
                prior = self.good.get(key)
                conflict = self.conflicts.get(key)
                watermark = watermarks.get(key)
                if watermark and version.predates(watermark):
                    continue
                order_type = str(row.get("order_type") or "").strip()
                if order_type and not tracked(row) and counts[key] == 1:
                    self.other_types[key] = Source(batch, row, "订单类型待核实")
                    continue
                watermarks[key] = watermark.including(version) if watermark else version
                if counts[key] > 1:
                    problem = "同批业务订单重号"
                elif not tracked(row):
                    problem = "缺少订单类型" if not str(row.get("order_type") or "").strip() else "订单类型待核实"
                elif row.get("schedule_section") not in TERMINAL and not valid_quantity(row):
                    problem = "缺少有效订单数量"
                else:
                    problem = ""
                source = Source(batch, row, problem)
                if problem:
                    self.review_barriers[key] = max(self.review_barriers.get(key, 0), sequence or 0)
                    if not conflict or conflict[0].batch.id != batch.id:
                        self.conflicts[key] = [source]
                    else:
                        conflict.append(source)
                    continue
                if prior:
                    before, after = prior.demand, source.demand
                    labels = changes(before, after)
                    if before["section"] in TERMINAL and after["section"] == "PENDING":
                        source.before = before
                        source.difference = (dict(field="排期分区", before="已走货" if before["section"] == "SHIPPED" else "退单",
                                                  after="待下单"),)
                    if labels:
                        source.before = before
                        source.difference += tuple(field_change(label, before, after) for label in labels)
                    if after["section"] == "PENDING" and normalized(prior.row.get("customer_po")) != normalized(row.get("customer_po")):
                        source.before = before
                        source.difference += (dict(field="客户 PO", before=prior.row.get("customer_po"), after=row.get("customer_po")),)
                    if source.difference:
                        source.previous_source = dict(batch_id=prior.batch.id, source_sheet=point(prior.row)[0],
                                                      source_row=point(prior.row)[1])
                    elif before["section"] == after["section"]:
                        source.before, source.difference, source.previous_source = prior.before, prior.difference, prior.previous_source
                self.accepted.add((batch.id, key, point(row)))
                self.good[key] = source
                self.conflicts.pop(key, None)
                self.other_types.pop(key, None)
        self.by_point = {(source.batch.id, *point(source.row)): source for source in self.good.values()}

    @staticmethod
    def customer_code(row):
        return str(row.get("schedule_customer_code") or "")

    @classmethod
    def key(cls, row):
        if not cls.customer_code(row):
            return ""
        return row.get("schedule_identity") if row.get("schedule_identity") and not row.get("schedule_identity_duplicate") else identity(row)

    def contains(self, row, batch_id):
        return not self.customer_code(row) or (batch_id, self.key(row), point(row)) in self.accepted

    def resolve(self, batch_id, sheet, number):
        source = self.by_point.get((batch_id, sheet, number))
        if not source:
            raise HTTPException(409, "来源排期已更新或已撤销，请刷新汇总后操作")
        self.guard(source.row, batch_id)
        row = dict(source.row)
        if row.get("schedule_change") == "REVIEW_REQUIRED":
            row["schedule_change"] = "BASELINE"
        return dict(row=row, filename=source.batch.original_filename)

    def guard(self, row, batch_id):
        key = self.key(row)
        current = self.good.get(key)
        if not current or key in self.conflicts:
            raise HTTPException(409, "来源排期缺少有效身份或存在未核实冲突，暂不能下单或标记")
        if current.batch.id != batch_id or point(current.row) != point(row):
            raise HTTPException(409, "来源排期已更新，请打开汇总中的最新行后操作")


def for_read(read):
    if "effective_summary" not in read.__dict__:
        read.effective_summary = EffectiveSchedule(read)
    return read.effective_summary


def guard_source(db, factory, row, batch_id):
    # Historical imports without a bound customer still use their existing
    # legacy association checks. They cannot overwrite a bound summary row.
    if not EffectiveSchedule.customer_code(row):
        if row.get("schedule_identity_duplicate"):
            raise HTTPException(409, "同批业务订单重号，请核实后操作")
        return False
    with schedule_read(db, factory) as read:
        for_read(read).guard(row, batch_id)
    return True


def valid_quantity(row):
    value = row.get("quantity")
    return isinstance(value, (int, float, Decimal)) and not isinstance(value, bool) and value > 0


def quantity_changed(orders, row):
    try:
        return any(order.get("product_order_quantity") is not None
                   and Decimal(str(order["product_order_quantity"])) != Decimal(str(row.get("quantity")))
                   for order in orders if order["status"] in PLACED)
    except (InvalidOperation, ValueError):
        return False


def classify(context, source, *, blocked=False):
    row = source.row
    if source.problem:
        return "ATTENTION", source.problem, [], False
    orders = context.matching(row)
    decision = context.decision(row)
    if decision and decision.get("order_id") in context.orders and all(o["id"] != decision["order_id"] for o in orders):
        orders = [*orders, context.orders[decision["order_id"]]]
    # Imported REVIEW_REQUIRED may refer only to a duplicate in the preceding
    # document. This row has passed replay; live associations still decide ambiguity.
    current = dict(row, schedule_change="BASELINE") if row.get("schedule_change") == "REVIEW_REQUIRED" else row
    reminder = context.reminder(current, matches=orders)
    section = row.get("schedule_section")
    placed = context.marked(row) or any(order["status"] in PLACED for order in orders)
    orderable = section == "PENDING" and not orders and not context.marked(row) and bool(reminder) and reminder["state"] not in {"REVIEW", "CHANGE_REVIEW"}
    if blocked:
        return "ORDERED", "前版有效行 · 等待核实冲突", orders, False
    if section == "SHIPPED":
        if source.difference and (placed or source.before and source.before["section"] == "SHIPPED") and (
                not decision or decision["changes"]):
            return "ATTENTION", "已走货排期有变动待核", orders, False
        return "ORDERED", "已走货", orders, False
    if section == "CANCELLED":
        changed = not decision and source.difference and (orders or placed or source.before and source.before["section"] == "SHIPPED")
        return ("ATTENTION", "退单待核对", orders, False) if changed or reminder and reminder["state"] == "CHANGE_REVIEW" else ("ORDERED", "退单历史", orders, False)
    if reminder and reminder["state"] == "CHANGE_REVIEW":
        return "ATTENTION", reminder["label"], orders, False
    if len(orders) > 1 or row.get("legacy_match_stale") or (reminder and reminder["state"] == "REVIEW"):
        return "ATTENTION", reminder["label"] if reminder and reminder["state"] == "REVIEW" else "订单关联待核对", orders, False
    if source.difference and (not placed or source.before and source.before["section"] in TERMINAL
                              or not decision and quantity_changed(orders, row)):
        return "ATTENTION", "排期有新变动待核", orders, orderable
    if placed:
        return "ORDERED", reminder["label"] if reminder else "已下单", orders, False
    if orders:
        return "ATTENTION", "待核对并确认下单", orders, False
    if reminder and reminder["state"] == "WAIT":
        return "FUTURE", reminder["label"], orders, orderable
    return "ATTENTION", reminder["label"] if reminder else "待核对排期", orders, orderable


@dataclass
class Item:
    source: Source
    queue: str
    label: str
    orders: list
    can_order: bool
    review: bool = False
    current_customer_name: str = ""

    @cached_property
    def customer_label(self):
        row = self.source.row
        if self.current_customer_name:
            return self.current_customer_name
        return (row.get("schedule_customer_name") or row.get("customer_name") or EffectiveSchedule.customer_code(row)
                if EffectiveSchedule.customer_code(row) else "未绑定客户")

    @cached_property
    def search_text(self):
        row = self.source.row
        return " ".join(str(v or "") for v in (
            self.customer_label, row.get("contract_no"), row.get("reference"), row.get("item_no"),
            row.get("product_name"), row.get("source_reference"), row.get("customer_po"), self.label,
            row.get("source_customer_name"), row.get("schedule_customer_name"),
        )).casefold()

    def matches(self, code, name, keyword):
        return (not code or code == (EffectiveSchedule.customer_code(self.source.row) or UNBOUND)) and (
            not name or name == self.customer_label) and all(word in self.search_text for word in keyword)

    def response(self):
        source, row = self.source, self.source.row
        return dict(factory_id=source.batch.factory_id, batch_id=source.batch.id, source_sheet=point(row)[0],
                    source_row=point(row)[1], filename=source.batch.original_filename,
                    customer_code=EffectiveSchedule.customer_code(row), customer_name=self.customer_label,
                    contract_no=row.get("contract_no"), item_no=row.get("item_no"), product_name=row.get("product_name"),
                    source_reference=row.get("source_reference"), customer_po=row.get("customer_po"),
                    quantity=row.get("quantity"), carton_rule=row.get("carton_rule"),
                    customer_due_date=row.get("customer_due_date") or row.get("source_customer_due_date"),
                    queue=self.queue, label=self.label, changes=list(source.difference), can_order=self.can_order, can_review=self.review,
                    previous_source=source.previous_source,
                    orders=[dict(order_no=o["order_no"], status=o["status"]) for o in self.orders])


def classified(effective, context):
    names = {c["customer_code"]: c["customer_name"] for c in context.customers}

    def item(source, blocked=False):
        row = source.row
        decision = context.decision(row)
        review = bool(not blocked and not source.problem and decision and decision.get("changes")
                      and not decision.get("inspection_review") and (decision.get("order_id")
                           or row.get("schedule_section") == "CANCELLED"))
        queue, label, orders, can_order = classify(context, source, blocked=blocked)
        explicit = context.marks.get(row.get("schedule_identity"), {}).get("explicit_order_ids", ())
        linked = {order["id"]: order for order in orders}
        for identifier in explicit:
            if identifier in context.orders:
                linked[identifier] = context.orders[identifier]
        if can_order and linked:
            queue, label = "ATTENTION", "原采购单关联待核对"
        return Item(source, queue, label, list(linked.values()), can_order and not linked, review,
                    names.get(EffectiveSchedule.customer_code(row), ""))

    items = [item(source, key in effective.conflicts) for key, source in effective.good.items()]
    items.extend(item(source) for group in effective.conflicts.values() for source in group)
    items.extend(item(source) for source in effective.unidentified)
    items.extend(item(source) for source in effective.other_types.values())
    return items


def page(effective, context, *, customer_code="", queue="ALL", search="", offset=0, limit=50, expected_version=""):
    items = classified(effective, context)
    counts = dict.fromkeys((*QUEUES, "ALL"), 0)
    customers = {c["customer_code"]: c["customer_name"] for c in context.customers}
    keyword = search.casefold().split()
    selection = []
    version = hashlib.sha256(json.dumps([effective.versions, str(context.today)], default=str).encode())
    for item in items:
        code = EffectiveSchedule.customer_code(item.source.row) or UNBOUND
        customers.setdefault(code, item.customer_label)
        version.update(json.dumps((item.source.batch.id, point(item.source.row), item.queue, item.label,
            item.can_order, item.review, item.customer_label, [(o["order_no"], o["status"]) for o in item.orders]), ensure_ascii=False).encode())
        if item.matches(customer_code, "", keyword):
            counts[item.queue] += 1
            if queue == "ALL" or item.queue == queue:
                selection.append(item)
    version = version.hexdigest()
    if (expected_version and expected_version != version) or (offset and not expected_version):
        raise HTTPException(409, "排期汇总已变化，请刷新后从第一页核对")
    counts["ALL"] = sum(counts.values())
    # Canonical replay order is stable for equal sort keys; source coordinates
    # also distinguish dirty rows when they share a business identity.
    selection.sort(key=lambda item: (QUEUES.index(item.queue), not bool(item.source.difference),
                                     str(item.source.row.get("customer_due_date") or "")))
    return dict(items=[item.response() for item in selection[offset:offset + limit]], counts=counts, version=version,
                offset=offset, limit=limit, processed_rows=effective.processed_rows,
                customers=[dict(code=k, name=v) for k, v in sorted(customers.items(), key=lambda c: (c[1], c[0]))])
