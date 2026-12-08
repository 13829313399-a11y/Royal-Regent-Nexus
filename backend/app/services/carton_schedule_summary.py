"""Current effective weekly schedule and work queues for a factory."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from functools import cached_property
from heapq import nsmallest
from typing import Literal
import hashlib
import json

from fastapi import HTTPException
from pydantic import BaseModel

from app.services.carton_schedule_decisions import PLACED, changes, field_change, row_dates
from app.services.carton_schedule_quantity_matching import packing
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


def classify(context, source, *, blocked, decision, marked):
    row = source.row
    if source.problem:
        return "ATTENTION", source.problem, [], False, True
    orders = context.matching(row)
    if decision and decision.get("order_id") in context.orders and all(o["id"] != decision["order_id"] for o in orders):
        orders = [*orders, context.orders[decision["order_id"]]]
    # Imported REVIEW_REQUIRED may refer only to a duplicate in the preceding
    # document. This row has passed replay; live associations still decide ambiguity.
    current = dict(row, schedule_change="BASELINE") if row.get("schedule_change") == "REVIEW_REQUIRED" else row
    reminder = context.reminder(current, matches=orders)
    section = row.get("schedule_section")
    placed = marked or any(order["status"] in PLACED for order in orders)
    orderable = section == "PENDING" and not orders and not marked and bool(reminder) and reminder["state"] not in {"REVIEW", "CHANGE_REVIEW"}
    if blocked:
        return "ORDERED", "前版有效行 · 等待核实冲突", orders, False, True
    if section == "SHIPPED":
        if source.difference and (placed or source.before and source.before["section"] == "SHIPPED") and (
                not decision or decision["changes"]):
            return "ATTENTION", "已走货排期有变动待核", orders, False, True
        return "ORDERED", "已走货", orders, False, False
    if section == "CANCELLED":
        changed = not decision and source.difference and (orders or placed or source.before and source.before["section"] == "SHIPPED")
        return ("ATTENTION", "退单待核对", orders, False, True) if changed or reminder and reminder["state"] == "CHANGE_REVIEW" else ("ORDERED", "退单历史", orders, False, False)
    if reminder and reminder["state"] == "CHANGE_REVIEW":
        return "ATTENTION", reminder["label"], orders, False, True
    if len(orders) > 1 or row.get("legacy_match_stale") or (reminder and reminder["state"] == "REVIEW"):
        return "ATTENTION", reminder["label"] if reminder and reminder["state"] == "REVIEW" else "订单关联待核对", orders, False, True
    if source.difference and (not placed or source.before and source.before["section"] in TERMINAL
                              or not decision and quantity_changed(orders, row)):
        return "ATTENTION", "排期有新变动待核", orders, orderable, not orderable
    if placed:
        return "ORDERED", reminder["label"] if reminder else "已下单", orders, False, False
    if orders:
        return "ATTENTION", "待核对并确认下单", orders, False, False
    if reminder and reminder["state"] == "WAIT":
        return "FUTURE", reminder["label"], orders, orderable, False
    return "ATTENTION", reminder["label"] if reminder else "待核对排期", orders, orderable, bool(
        reminder and reminder["state"] in {"DATE_REVIEW", "RULE_REVIEW"})



class ScheduleSummaryFilters(BaseModel):
    order_status: Literal["ALL", "UNPLACED", "REVIEW", "ORDERED"] = "ALL"
    change_type: Literal["ALL", "NEW", "MODIFIED", "CANCELLED", "PROBLEM"] = "ALL"
    order_type: Literal["ALL", "FORMAL", "ADDITION", "REVISION", "MISSING"] = "ALL"
    schedule_section: Literal["ALL", "PENDING", "SHIPPED", "CANCELLED"] = "ALL"
    date_field: Literal["CUSTOMER_DUE", "INSPECTION"] = "CUSTOMER_DUE"
    date_from: date | None = None
    date_to: date | None = None
    sort: Literal["PRIORITY", "DUE_ASC", "DUE_DESC"] = "PRIORITY"

    def validate_range(self):
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise HTTPException(422, "结束日期不能早于开始日期")


DEFAULT_FILTERS = ScheduleSummaryFilters()
TYPES = {"FORMAL": {"正单", "正式PO"}, "ADDITION": {"加单"}, "REVISION": {"改单"}, "MISSING": {""}}


def schedule_item_group(row):
    amounts = packing(row.get("carton_rule"))
    customer = EffectiveSchedule.customer_code(row)
    item = normalized(row.get("item_no"))
    return (customer, item, amounts[0] > 0) if customer and item and amounts else None


def complete_iso_date(value):
    try:
        return bool(value and date.fromisoformat(value).isoformat() == value)
    except (TypeError, ValueError):
        return False

@dataclass
class Item:
    source: Source
    queue: str
    label: str
    orders: list
    can_order: bool
    review: bool = False
    needs_attention: bool = False
    marked: bool = False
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
            not name or name == self.customer_label) and (not keyword or all(word in self.search_text for word in keyword))

    @cached_property
    def batch_group(self):
        return schedule_item_group(self.source.row)

    @cached_property
    def batch_exclusion(self):
        row = self.source.row
        if self.source.problem:
            return self.source.problem
        if not self.can_order or row.get("manual_ordered") or row.get("order_no") or row.get("schedule_section") != "PENDING":
            return self.label or "已下单或当前来源不可下单"
        if self.review or row.get("schedule_identity_duplicate") or row.get("legacy_match_stale") or row.get("date_review_required") or row.get("match_status") == "AMBIGUOUS":
            return "来源资料需要先核对"
        sheet, number = point(row)
        if not row.get("contract_no") or not sheet or not isinstance(number, int) or number <= 0:
            return "缺少合同或来源资料"
        if not complete_iso_date(row.get("customer_due_date")):
            return "缺少完整客户交期"
        if not valid_quantity(row) or not self.batch_group:
            return "数量或内外箱装箱数需要先核对"
        return ""

    @property
    def order_status(self):
        if self.needs_attention or self.review:
            return "REVIEW"
        if self.orders or self.marked:
            return "ORDERED"
        return "UNPLACED" if self.can_order else ""

    @property
    def change_type(self):
        if self.source.problem:
            return "PROBLEM"
        if self.source.row.get("schedule_section") == "CANCELLED" and self.queue == "ATTENTION":
            return "CANCELLED"
        if self.source.difference:
            return "MODIFIED"
        if self.source.row.get("schedule_change") == "NEW" or "漏单" in self.label:
            return "NEW"
        return "PROBLEM" if self.order_status == "REVIEW" else ""

    def filter_date(self, filters):
        field = "inspection_window" if filters.date_field == "INSPECTION" else "customer_due_date"
        start = filters.date_from.isoformat() if filters.date_from else ""
        end = filters.date_to.isoformat() if filters.date_to else "9999-12-31"
        return next((value for value in row_dates(self.source.row, field) if start <= value <= end), "")

    def matches_filters(self, filters):
        row = self.source.row
        return (
            (filters.order_status == "ALL" or self.order_status == filters.order_status)
            and (filters.change_type == "ALL" or self.change_type == filters.change_type)
            and (filters.order_type == "ALL" or str(row.get("order_type") or "").strip() in TYPES[filters.order_type])
            and (filters.schedule_section == "ALL" or row.get("schedule_section") == filters.schedule_section)
            and (not (filters.date_from or filters.date_to) or bool(self.filter_date(filters)))
        )

    def response(self, batch_count=0):
        source, row = self.source, self.source.row
        return dict(factory_id=source.batch.factory_id, batch_id=source.batch.id, source_sheet=point(row)[0],
                    source_row=point(row)[1], filename=source.batch.original_filename,
                    customer_code=EffectiveSchedule.customer_code(row), customer_name=self.customer_label,
                    contract_no=row.get("contract_no"), item_no=row.get("item_no"), product_name=row.get("product_name"),
                    source_reference=row.get("source_reference"), customer_po=row.get("customer_po"),
                    quantity=row.get("quantity"), carton_rule=row.get("carton_rule"),
                    customer_due_date=row.get("customer_due_date") or row.get("source_customer_due_date"),
                    queue=self.queue, label=self.label, changes=list(source.difference), can_order=self.can_order, can_review=self.review,
                    batch_orderable=not self.batch_exclusion,
                    same_item_batch_count=batch_count,
                    has_inner_box=self.batch_group[2] if self.batch_group else None,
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
        marked = context.marked(row)
        queue, label, orders, can_order, needs_attention = classify(
            context, source, blocked=blocked, decision=decision, marked=marked)
        explicit = context.marks.get(row.get("schedule_identity"), {}).get("explicit_order_ids", ())
        linked = orders
        if explicit or len(orders) > 1:
            by_id = {order["id"]: order for order in orders}
            by_id.update((identifier, context.orders[identifier]) for identifier in explicit if identifier in context.orders)
            linked = list(by_id.values())
        if can_order and linked:
            queue, label, needs_attention = "ATTENTION", "原采购单关联待核对", True
        return Item(source, queue, label, linked, can_order and not linked, review,
                    needs_attention, marked, names.get(EffectiveSchedule.customer_code(row), ""))

    items = [item(source, key in effective.conflicts) for key, source in effective.good.items()]
    items.extend(item(source) for group in effective.conflicts.values() for source in group)
    items.extend(item(source) for source in effective.unidentified)
    items.extend(item(source) for source in effective.other_types.values())
    return items


def summary_version(effective, context, items):
    version = hashlib.sha256(json.dumps([effective.versions, str(context.today)], default=str).encode())
    # Bound the temporary records while avoiding one JSON encoder per row.
    for start in range(0, len(items), 512):
        rows = [
            (item.source.batch.id, point(item.source.row), item.queue, item.label, item.can_order,
             item.review, item.marked, item.needs_attention, item.customer_label,
             tuple((order["order_no"], order["status"]) for order in item.orders) if item.orders else ())
            for item in items[start:start + 512]
        ]
        version.update(json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode())
    return version.hexdigest()


def priority_key(item):
    return (QUEUES.index(item.queue), not bool(item.source.difference),
            str(item.source.row.get("customer_due_date") or ""))


def check_version(version, expected_version, *, require=False):
    if (expected_version and expected_version != version) or (require and not expected_version):
        raise HTTPException(409, "排期汇总已变化，请刷新后从第一页核对")


def page(effective, context, *, customer_code="", queue="ALL", search="", offset=0, limit=50,
         expected_version="", filters=DEFAULT_FILTERS):
    filters.validate_range()
    items = classified(effective, context)
    version = summary_version(effective, context, items)
    check_version(version, expected_version, require=bool(offset))
    counts = dict.fromkeys((*QUEUES, "ALL"), 0)
    customers = {c["customer_code"]: c["customer_name"] for c in context.customers}
    keyword = search.casefold().split()
    selection = []
    has_filters = filters != DEFAULT_FILTERS
    for item in items:
        code = EffectiveSchedule.customer_code(item.source.row) or UNBOUND
        if code not in customers:
            customers[code] = item.customer_label
        if (not customer_code or customer_code == code) and item.matches("", "", keyword) and (not has_filters or item.matches_filters(filters)):
            counts[item.queue] += 1
            if queue == "ALL" or item.queue == queue:
                selection.append(item)
    counts["ALL"] = sum(counts.values())
    if filters.sort == "PRIORITY":
        # Keep stable replay ties and use bounded selection only for the first page.
        shown = (nsmallest(limit, selection, key=priority_key) if not offset
                 else sorted(selection, key=priority_key)[offset:offset + limit])
    else:
        dated = [(item.filter_date(filters), item) for item in selection]
        ordered = sorted((entry for entry in dated if entry[0]), key=lambda entry: entry[0],
                         reverse=filters.sort == "DUE_DESC")
        selection = [item for _, item in ordered] + [item for day, item in dated if not day]
        shown = selection[offset:offset + limit]
    wanted = defaultdict(set)
    for item in shown:
        if not item.batch_exclusion:
            code, item_no, _ = item.batch_group
            wanted[code].add(item_no)
    groups = Counter()
    if wanted:
        for item in items:
            if not item.can_order:
                continue
            row = item.source.row
            item_numbers = wanted.get(EffectiveSchedule.customer_code(row))
            if item_numbers and normalized(row.get("item_no")) in item_numbers and not item.batch_exclusion:
                groups[item.batch_group] += 1
    return dict(items=[item.response(groups[item.batch_group] if not item.batch_exclusion else 0) for item in shown],
                counts=counts, version=version, offset=offset, limit=limit, processed_rows=effective.processed_rows,
                customers=[dict(code=k, name=v) for k, v in sorted(customers.items(), key=lambda c: (c[1], c[0]))])


def item_group(effective, context, *, customer_code, item_no, has_inner_box, queue="ALL", search="",
               expected_version="", filters=DEFAULT_FILTERS):
    filters.validate_range()
    items = classified(effective, context)
    version = summary_version(effective, context, items)
    check_version(version, expected_version)
    excluded = Counter()
    rows = []
    keyword = search.casefold().split()
    wanted_item = normalized(item_no)
    for item in items:
        source = item.source
        row = source.row
        if EffectiveSchedule.customer_code(row) != customer_code or normalized(row.get("item_no")) != wanted_item:
            continue
        if item.batch_group and item.batch_group[2] != has_inner_box:
            excluded["装箱结构不同需单独办理"] += 1
        elif item.batch_exclusion:
            excluded[item.batch_exclusion] += 1
        else:
            sheet, number = point(row)
            rows.append({
                "batch_id": source.batch.id, "source_sheet": sheet, "source_row": number,
                **{key: row.get(key) for key in ("contract_no", "customer_po", "source_reference", "order_type",
                                                "quantity", "carton_rule", "inspection_window", "customer_due_date")},
                "inside_filters": (queue == "ALL" or queue == item.queue)
                and item.matches(customer_code, "", keyword) and item.matches_filters(filters),
            })
    return dict(rows=rows, excluded=dict(excluded), version=version)
