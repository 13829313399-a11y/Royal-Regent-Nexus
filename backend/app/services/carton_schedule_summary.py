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
import re

from fastapi import HTTPException
from pydantic import BaseModel

from app.services.carton_schedule_business_evidence import (
    mother_from_note, order_key, parent_mentions, shipped_without_contract, template_example, unresolved_cancellation_quantity,
)
from app.services.carton_schedule_display_evidence import field_capability, field_notes, field_reason, source_kind, summary_object
from app.services.carton_schedule_decisions import (
    PLACED, changes, field_change, invalid_date_text, row_dates, valid_dates,
)
from app.services.carton_schedule_quantity_matching import packing
from app.services.carton_schedule_read import schedule_read
from app.services.carton_schedule_coverage import source_allowed
from app.services.carton_schedule_tracking import TRACKED_TYPES, demand_snapshot, identity, linked_po_matches, normalized, tracked

TERMINAL = {"CANCELLED", "SHIPPED"}
WORK_QUEUES = ("ATTENTION", "FUTURE", "ORDERED")
QUEUES = (*WORK_QUEUES, "DATA_ISSUE")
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
    fields: dict | None = None
    lost_due: dict | None = None
    fold_origin: tuple[str, str, int] | None = None

    @cached_property
    def demand(self):
        return dict(demand_snapshot(self.row), section=self.row.get("schedule_section") or "PENDING")


def _export_origins(db, factory, outputs):
    from sqlalchemy import select
    from app.models.customer_order import CustomerOrderExportAudit as Audit

    origins = defaultdict(set)
    outputs = list(set(outputs))
    for offset in range(0, len(outputs), 400):
        query = select(Audit.customer_code, Audit.output_sha256, Audit.source_schedule_sha256).where(
            Audit.factory_id == factory, Audit.output_sha256.in_(outputs[offset:offset + 400]))
        for customer, output, digest in db.execute(query):
            origins[customer, output].add(digest)
    return origins


def _lost_references(previous, rows, owner, inherited):
    """Compare one proven export to its source. Never join different lots by SKU."""
    def unique(entries):
        index = {}
        for key, row in entries:
            if not key or row.get("schedule_customer_code") != owner:
                continue
            lot = order_key(row)
            index[lot] = None if lot in index else (key, row)
        return index

    originals = unique(previous)
    lost = {}
    for lot, current in unique(rows).items():
        if not current or not originals.get(lot):
            continue
        old_key, old = originals[lot]
        key, new = current
        original_key = inherited.get(old_key, old_key)
        if (key != original_key and (old.get("source_reference") or old_key in inherited)
                and not new.get("source_reference")
                and old.get("template") == new.get("template") == "unified-item"
                and old.get("schedule_section") == new.get("schedule_section") == "PENDING"
                and point(old) == point(new) and all(point(old))
                and not old.get("split_source") and not new.get("split_source")
                and normalized(old.get("customer_po")) == normalized(new.get("customer_po"))):
            lost[key] = original_key
    return lost


class _ExportLineage:
    """Only inspect earlier files belonging to this exact factory and customer."""
    def __init__(self, read, batches):
        self.read = read
        self.batches = batches
        self.files = {}

    @cached_property
    def origins(self):
        return _export_origins(self.read.db, self.read.factory, (
            b.source_sha256 for b, _ in self.batches if b.status != "REJECTED" and getattr(b, "source_sha256", None)))

    def compare(self, batch, rows, origin, owner, customer):
        digest = getattr(batch, "source_sha256", "")
        if (origin not in {"UPLOADED", "GENERATED"} or not isinstance(customer, str) or not customer
                or not isinstance(owner, str) or not owner or not isinstance(digest, str)
                or not re.fullmatch("[0-9a-f]{64}", digest) or getattr(self.read, "db", None) is None
                or batch.factory_id != self.read.factory):
            return {}, None
        lost, parent = {}, None
        if origin == "GENERATED" and self.files and any(not r.get("source_reference") for _, r in rows):
            parents = self.origins[customer, digest]
            if len(parents) == 1 and digest not in parents:
                entry = self.files.get((owner, customer, next(iter(parents))))
                if entry:
                    parent, inherited = entry
                    previous = ((EffectiveSchedule.key(r), r) for r in self.read.projection(parent).get("rows", ())
                                if isinstance(r, dict))
                    lost = _lost_references(previous, rows, owner, inherited)
        self.files[owner, customer, digest] = batch, lost
        return lost, parent


class EffectiveSchedule:
    def __init__(self, read):
        self.missing_reviews = {}
        self.jp_holds = {}
        self.good = {}
        self.conflicts = {}
        self.review_barriers = {}
        self.unidentified = []
        self.split_mentions = defaultdict(set)
        self.other_types = {}
        self.accepted = set()
        self.archived_b_keys = set()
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
        exports = _ExportLineage(read, batches)
        damaged_copies = {}
        for batch, sequence in reversed(batches):
            pg_version = read.versions.get(batch.id)
            self.versions.append((batch.id, batch.status, sequence, pg_version))
            if batch.status == "REJECTED":
                continue
            data = read.projection(batch)
            # A declared full file can put an existing demand on hold. Ordinary
            # incremental imports never create a hold merely by omitting a row.
            if summary_object(data, "schedule_coverage").get("missing_rows"):
                self.missing_reviews = read.reviews
            business = summary_object(data, "business_source")
            owner = summary_object(data, "schedule_customer").get("customer_code")
            fingerprint = business.get("semantic_sha256")
            if isinstance(owner, str) and owner and isinstance(fingerprint, str) and fingerprint:
                replay = (owner, fingerprint)
                if replay in fingerprints:
                    continue
                fingerprints.add(replay)
            day = summary_object(data, "schedule_coverage").get("as_of_date")
            version = Version(day if isinstance(day, str) else None, sync_time(business.get("received_at")))
            if data.get("huakang_b_format") and batch.factory_id == "huakang-b" and owner:
                for key, reason in data.get("jp_holds", {}).items():
                    prior = self.good.get(key)
                    if (prior and self.customer_code(prior.row) == owner and
                            not (key in watermarks and version.predates(watermarks[key]))):
                        self.jp_holds[key] = reason
                        watermarks[key] = version
                for row in data.get("huakang_b_terminal_rows", ()):
                    key = identity({**row, "schedule_customer_code": owner})
                    watermark = watermarks.get(key)
                    if not key or watermark and version.predates(watermark):
                        continue
                    if key in self.conflicts or key in self.other_types:
                        continue
                    self.jp_holds.pop(key, None)
                    self.archived_b_keys.add(key)
                    prior = self.good.get(key)
                    if prior and prior.row.get("schedule_section") == "PENDING":
                        self.good.pop(key)
                        self.conflicts.pop(key, None)
                        self.other_types.pop(key, None)
                    watermarks[key] = watermark.including(version) if watermark else version
            rows = [(self.key(row), row) for row in data.get("rows", ()) if isinstance(row, dict)]
            self.processed_rows += len(rows)
            counts = Counter(key for key, row in rows if key and not template_example(row))
            customer = business.get("customer_code")
            origin = source_kind(data)
            lost, parent = exports.compare(batch, rows, origin, owner, customer)
            lot_counts = None
            for key, row in rows:
                if template_example(row):
                    continue
                if not key:
                    self.unidentified.append(Source(batch, row, "未绑定客户" if not self.customer_code(row) else "缺少订单身份",
                                                    fields=field_capability(data, row)))
                    continue
                original_key = lost.get(key)
                # A damaged generated order is a conflict against the original,
                # never a fresh demand under the PO fallback. Keep raw fields intact.
                lost_so = bool(original_key and tracked(row))
                if lost_so:
                    key = original_key
                prior = self.good.get(key)
                conflict = self.conflicts.get(key)
                watermark = watermarks.get(key)
                if watermark and version.predates(watermark):
                    continue
                mentions = parent_mentions(row)
                if mentions:
                    self.split_mentions[order_key(row)].update(mentions)
                order_type = str(row.get("order_type") or "").strip()
                cancellation = row.get("schedule_section") == "CANCELLED"
                copy = damaged_copies.get(key)
                if (copy and counts[key] == 1 and order_type and not lost_so
                        and self.conflicts.get(copy[0]) is copy[1] and not version.predates(watermarks[copy[0]])):
                    # Only retire the precise unresolved copy. A separate newer
                    # blank-SO lot, or a rejected/older correction, must survive.
                    self.conflicts.pop(copy[0])
                    damaged_copies.pop(key)
                if order_type and not tracked(row) and not cancellation and counts[key] == 1:
                    watermarks[key] = watermark.including(version) if watermark else version
                    self.conflicts.pop(key, None)
                    self.other_types[key] = Source(batch, row, "订单类型待核实", fields=field_capability(data, row))
                    continue
                watermarks[key] = watermark.including(version) if watermark else version
                if lost_so:
                    problem = "生成排期缺少原 SO，待核实"
                elif counts[key] > 1:
                    problem = "同批业务订单重号"
                elif not cancellation and not tracked(row):
                    problem = "缺少订单类型" if not str(row.get("order_type") or "").strip() else "订单类型待核实"
                elif row.get("schedule_section") not in TERMINAL and not valid_quantity(row):
                    problem = "缺少有效订单数量"
                else:
                    problem = ""
                source = Source(batch, row, problem, fields=field_capability(data, row))
                if (problem == "缺少订单类型" and source.fields["order_type"] == "EMPTY"
                        and origin in {"UPLOADED", "GENERATED"} and owner == self.customer_code(row)
                        and isinstance(customer, str) and customer and row.get("schedule_section") == "PENDING"):
                    # An ambiguous lot stays separate even if a newer file later supersedes a sibling.
                    if lot_counts is None:
                        lot_counts = Counter(order_key(r) for _, r in rows if r.get("schedule_customer_code") == owner)
                    if all(order_key(row)) and lot_counts[order_key(row)] == 1:
                        source.fold_origin = (origin, customer, len(self.versions))
                if problem:
                    self.other_types.pop(key, None)
                    self.review_barriers[key] = max(self.review_barriers.get(key, 0), sequence or 0)
                    if not conflict or conflict[0].batch.id != batch.id:
                        self.conflicts[key] = [source]
                    else:
                        conflict.append(source)
                    if original_key and source.fold_origin:
                        originals = self.conflicts.get(original_key, ())
                        if (len(originals) == 1 and originals[0].batch.id == parent.id
                                and originals[0].fold_origin and _export_pair(originals[0], source)):
                            damaged_copies[original_key] = (key, self.conflicts[key])
                    continue
                if prior:
                    before, after = prior.demand, source.demand
                    if after["section"] != "CANCELLED" and invalid_date_text(after.get("customer_due_date")):
                        old_due = before.get("customer_due_date")
                        if not valid_dates(old_due):
                            old_due = (prior.lost_due or {}).get("before")
                        if old_due:
                            source.lost_due = dict(field="客户交期", before=old_due, after=after["customer_due_date"])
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
                self.jp_holds.pop(key, None)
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

    def is_archived(self, row, batch_id):
        key = self.key(row)
        if key not in self.archived_b_keys or row.get("schedule_section") != "PENDING":
            return False
        current = self.good.get(key)
        return current is None or current.batch.id != batch_id or point(current.row) != point(row)

    def contains(self, row, batch_id):
        return not self.is_archived(row, batch_id) and not template_example(row) and (
            not self.customer_code(row) or (batch_id, self.key(row), point(row)) in self.accepted)

    def resolve(self, batch_id, sheet, number):
        source = self.by_point.get((batch_id, sheet, number))
        if not source:
            raise HTTPException(409, "来源排期已更新或已撤销，请刷新汇总后操作")
        self.guard(source.row, batch_id)
        row = dict(source.row)
        if row.get("schedule_change") == "REVIEW_REQUIRED":
            row["schedule_change"] = "BASELINE"
        return dict(row=row, filename=source.batch.original_filename)

    def blocked(self, key):
        return key in self.conflicts or key in self.other_types

    def missing_hold(self, row, batch_id, *, display=False):
        if self.key(row) in self.jp_holds:
            return True
        if not self.missing_reviews:
            return False
        review = self.missing_reviews.get(identity(row))
        # Reappearing non-orders and terminal rows retain their own classification.
        if display and review and review["status"] == "RETURNED":
            return False
        return bool(review and not source_allowed(review, row, batch_id))

    def guard(self, row, batch_id):
        if self.missing_hold(row, batch_id):
            raise HTTPException(409, self.jp_holds.get(self.key(row)) or "最新全量排期缺失此来源，需核实后再下单或标记")
        key = self.key(row)
        current = self.good.get(key)
        if not current or self.blocked(key):
            raise HTTPException(409, "来源排期缺少有效身份或存在未核实冲突，暂不能下单或标记")
        if current.batch.id != batch_id or point(current.row) != point(row):
            raise HTTPException(409, "来源排期已更新，请打开汇总中的最新行后操作")


def order_sources(read, points):
    from app.services.carton_dashboard import read_context
    from app.services.carton_schedule_business_evidence import has_split_note

    effective = for_read(read)
    sources = [effective.resolve(*point) for point in points]
    split_rows = [source["row"] for source in sources if has_split_note(source["row"])]
    if split_rows:
        context, _ = read_context(read.db, read.factory)
        for row, hint in zip(split_rows, mother_hints(split_rows, effective, context)):
            if hint:
                row["mother_hint"] = hint
    return sources


def for_read(read):
    if "effective_summary" not in read.__dict__:
        read.effective_summary = EffectiveSchedule(read)
    return read.effective_summary


def guard_source(db, factory, row, batch_id, *, resolved_customer=""):
    # Historical imports without a bound customer still use their existing
    # legacy association checks. They cannot overwrite a bound summary row.
    if template_example(row):
        raise HTTPException(409, "模板示例只可查阅原始来源")
    if not EffectiveSchedule.customer_code(row):
        if row.get("schedule_identity_duplicate"):
            raise HTTPException(409, "同批业务订单重号，请核实后操作")
        if resolved_customer:
            # The previous unbound row may use the source name as customer key.
            # A uniquely resolved customer still observes a newer bound hold.
            rebound = {**row, "schedule_customer_code": resolved_customer}
            with schedule_read(db, factory) as read:
                effective = for_read(read)
                if effective.blocked(identity(rebound)) or effective.missing_hold(rebound, batch_id):
                    raise HTTPException(409, "同一排期存在待核实的新版，暂不能下单或标记")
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


def classify(context, source, *, blocked, decision, marked, proven_shipped=False, date_lost=False):
    row = source.row
    section = row.get("schedule_section")
    order_type = str(row.get("order_type") or "").strip()
    formal = order_type in TRACKED_TYPES
    if source.problem:
        if source.problem == "缺少订单身份" and shipped_without_contract(source.batch.factory_id, row):
            return "ORDERED", "原表已走货 · 缺少合同号", [], False, False
        if proven_shipped:
            return "ORDERED", "已全数走货 · 缺少合同号", [], False, False
        if not formal:
            return "DATA_ISSUE", source.problem, [], False, True
        if section in TERMINAL or marked or (decision or {}).get("order_id"):
            return "ATTENTION", source.problem, [], False, True
        timing = context.timing_reminder(row)
        state = timing["state"]
        label = f"{timing['label']} · {source.problem}" if state in {"DATE_REVIEW", "RULE_REVIEW"} else source.problem
        return ("FUTURE" if state == "WAIT" else "ATTENTION"), label, [], False, True
    orders = context.matching(row)
    if decision and decision.get("order_id") in context.orders and all(o["id"] != decision["order_id"] for o in orders):
        orders = [*orders, context.orders[decision["order_id"]]]
    # Imported REVIEW_REQUIRED may refer only to a duplicate in the preceding
    # document. This row has passed replay; live associations still decide ambiguity.
    current = dict(row, schedule_change="BASELINE") if row.get("schedule_change") == "REVIEW_REQUIRED" else row
    reminder = context.reminder(current, matches=orders)
    placed = marked or any(order["status"] in PLACED for order in orders)
    orderable = section == "PENDING" and not orders and not marked and bool(reminder) and reminder["state"] not in {"REVIEW", "CHANGE_REVIEW"}
    if blocked:
        # A pending source frozen by a later version is not proof of purchase.
        queue = "ATTENTION" if section == "PENDING" and not placed else "ORDERED"
        return queue, "前版有效行 · 等待核实冲突", orders, False, True
    if date_lost:
        return "ATTENTION", "有效交期丢失待核", orders, False, True
    if section == "SHIPPED":
        if source.difference and (placed or source.before and source.before["section"] == "SHIPPED") and (
                not decision or decision["changes"]):
            return "ATTENTION", "已走货排期有变动待核", orders, False, True
        return "ORDERED", "已走货", orders, False, False
    if section == "CANCELLED":
        if len(orders) > 1 or context.marks.get(row.get("schedule_identity"), {}).get("ambiguous_order_ids"):
            return "ATTENTION", "取消关联待核对", orders, False, True
        if placed or (decision or {}).get("cancellation_placement"):
            pending = not decision or bool(decision["changes"])
            return ("ATTENTION", "退单待核对", orders, False, True) if pending else ("ORDERED", "退单历史", orders, False, False)
        if context.split_candidates(row):
            return "ATTENTION", "取消涉及拆单，先核对原采购", orders, False, True
        if row.get("huakang_b"):
            return "DATA_ISSUE", "取消单未找到已下单凭据，留原表人工核对", orders, False, True
        if unresolved_cancellation_quantity(row):
            queue = "ATTENTION" if formal or source.before or orders else "DATA_ISSUE"
            return queue, "取消数量待核", orders, False, True
        if order_type and not formal and not source.before and not orders:
            return "DATA_ISSUE", "非正单退单记录", [], False, False
        return "ORDERED", "退单历史", orders, False, False
    if not orders and not marked and context.split_candidates(row):
        return "ATTENTION", "系统拆单记录待核对", orders, False, True
    if reminder and reminder["state"] == "CHANGE_REVIEW":
        return "ATTENTION", reminder["label"], orders, False, True
    if len(orders) > 1 or row.get("legacy_match_stale") or (reminder and reminder["state"] == "REVIEW"):
        return "ATTENTION", reminder["label"] if reminder and reminder["state"] == "REVIEW" else "订单关联待核对", orders, False, True
    parent = context.confirmed_split(row)
    if not marked and parent and len(orders) == 1 and orders[0]["id"] == parent["id"]:
        return "ORDERED", "母单已覆盖，无需再下", orders, False, False
    if source.difference and (not placed or source.before and source.before["section"] in TERMINAL
                              and not (decision or {}).get("manual_reviewed")
                              or not decision and quantity_changed(orders, row)):
        queue = "FUTURE" if not placed and not orders and reminder and reminder["state"] == "WAIT" else "ATTENTION"
        return queue, "排期有新变动待核", orders, orderable, not orderable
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
    folded: tuple = ()
    fold_protected: bool = False
    review_fingerprint: str | None = None
    review_fields: tuple = ()
    mother_hint: dict | None = None
    date_lost: bool = False
    review_decision: dict | None = None
    manual_mark_action: str | None = None
    candidate_orders: list | None = None

    @property
    def changes(self):
        if self.review_fields:
            return self.review_fields
        if self.date_lost and self.source.lost_due:
            return self.source.difference + (self.source.lost_due,)
        return self.source.difference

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
            row.get("source_customer_name"), row.get("schedule_customer_name"), row.get("note"),
            row.get("source_item_no") if row.get("huakang_b") else "",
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
            return self.label
        if not self.can_order or row.get("manual_ordered") or row.get("order_no") or row.get("schedule_section") != "PENDING":
            section_reason = field_reason("schedule_section", (self.source.fields or {}).get("schedule_section"))
            return section_reason if not row.get("schedule_section") and section_reason else self.label or "已下单或当前来源不可下单"
        if self.review or row.get("schedule_identity_duplicate") or row.get("legacy_match_stale") or row.get("date_review_required") or row.get("match_status") == "AMBIGUOUS":
            return "来源资料需要先核对"
        sheet, number = point(row)
        if not row.get("contract_no") or not sheet or not isinstance(number, int) or number <= 0:
            return "缺少合同或来源资料"
        if not complete_iso_date(row.get("customer_due_date")):
            return field_reason("customer_due_date", (self.source.fields or {}).get("customer_due_date")) or "缺少完整客户交期"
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
        if self.source.problem or self.queue == "DATA_ISSUE":
            return "PROBLEM"
        if self.source.row.get("schedule_section") == "CANCELLED" and self.queue == "ATTENTION":
            return "CANCELLED"
        if self.changes:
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

    @property
    def supplier_send_candidate(self):
        # Only an unambiguous, pending demand can offer the existing confirmation dialog.
        row = self.source.row
        return (row.get("schedule_section") == "PENDING" and self.queue == "ATTENTION"
                and not (self.needs_attention or self.review or self.review_decision or self.candidate_orders or self.marked or self.source.problem)
                and len(self.orders) == 1 and self.orders[0]["status"] == "CONFIRMED"
                and self.orders[0]["customer_code"] == EffectiveSchedule.customer_code(row))

    def response(self, batch_count=0):
        source, row = self.source, self.source.row
        return dict(factory_id=source.batch.factory_id, batch_id=source.batch.id, source_sheet=point(row)[0],
                    source_row=point(row)[1], filename=source.batch.original_filename,
                    customer_code=EffectiveSchedule.customer_code(row), customer_name=self.customer_label,
                    contract_no=row.get("contract_no"), item_no=row.get("item_no"), product_name=row.get("product_name"),
                    source_reference=row.get("source_reference"), customer_po=row.get("customer_po"),
                    quantity=row.get("quantity"), carton_rule=row.get("carton_rule"),
                    note=row.get("note"), paused="暂停" in str(row.get("note") or ""), mother_hint=self.mother_hint, date_lost=self.date_lost,
                    customer_due_date=row.get("customer_due_date") or row.get("source_customer_due_date"),
                    queue=self.queue, label=self.label, changes=list(self.changes), can_order=self.can_order,
                    order_type=row.get("order_type") or "", schedule_section=row.get("schedule_section") or "",
                    can_review=self.review or bool(self.review_decision),
                    manual_ordered=self.marked, review_fingerprint=self.review_fingerprint,
                    schedule_identity=row.get("schedule_identity") if self.review_decision else None,
                    review_decision=self.review_decision, manual_mark_action=self.manual_mark_action,
                    candidate_orders=self.candidate_orders,
                    supplier_send_candidate=self.supplier_send_candidate,
                    batch_orderable=not self.batch_exclusion,
                    same_item_batch_count=batch_count,
                    has_inner_box=self.batch_group[2] if self.batch_group else None,
                    previous_source=source.previous_source,
                    field_capability=source.fields or {}, field_notes=field_notes(source.fields or {}),
                    folded_old_batches=len({member.source.batch.id for member in self.folded}),
                    orders=[dict(order_no=o["order_no"], status=o["status"]) for o in self.orders])


def classified(effective, context):
    names = {c["customer_code"]: c["customer_name"] for c in context.customers}
    fully_shipped = set()
    if any(source.problem == "缺少订单身份" and not shipped_without_contract(source.batch.factory_id, source.row)
           for source in effective.unidentified):
        # The same shipment cannot authorize two distinct effective demands.
        sources = (*effective.unidentified, *effective.good.values(), *effective.other_types.values(),
                   *(source for group in effective.conflicts.values() for source in group))
        fully_shipped = context.full_shipment_rows(source.row for source in sources)

    def item(source, blocked=False):
        row = source.row
        missing_hold = effective.missing_hold(row, source.batch.id, display=True)
        blocked = blocked or missing_hold
        decision = context.decision(row)
        manual_review = ((decision or {}).get("cancellation_review_fingerprint")
                         or (decision or {}).get("manual_review_fingerprint")
                         or (decision or {}).get("huakang_b_review_fingerprint"))
        review = bool(not blocked and not source.problem and decision and decision.get("changes")
                      and not decision.get("inspection_review") and (decision.get("order_id") or manual_review))
        marked = context.marked(row)
        date_lost = False
        fields = ()
        if not source.problem and not blocked:
            if decision and decision["batch_id"] == source.batch.id:
                date_lost = bool(decision.get("date_lost"))
                if date_lost:
                    fields = tuple(decision.get("review_fields") or decision.get("lost_date_fields", ()))
            elif not decision and source.lost_due:
                parent = context.confirmed_split(row)
                date_lost = marked or any(
                    order["status"] in PLACED and (not parent or order["id"] != parent["id"])
                    for order in context.matching(row)
                )
        queue, label, orders, can_order, needs_attention = classify(
            context, source, blocked=blocked, decision=decision, marked=marked,
            proven_shipped=id(row) in fully_shipped, date_lost=date_lost)
        if source.problem == "缺少订单类型":
            state = (source.fields or {}).get("order_type")
            label = field_reason("order_type", state) or label
        mark = context.marks.get(row.get("schedule_identity"), {})
        explicit = mark.get("explicit_order_ids", ())
        linked = orders
        if explicit or len(orders) > 1:
            by_id = {order["id"]: order for order in orders}
            by_id.update((identifier, context.orders[identifier]) for identifier in explicit if identifier in context.orders)
            linked = list(by_id.values())
        if can_order and linked:
            queue, label, needs_attention = "ATTENTION", "原采购单关联待核对", True
        if missing_hold:
            reason = effective.jp_holds.get(effective.key(row))
            queue, label, can_order, needs_attention = "ATTENTION", reason or "全量排期缺行，暂停下单", False, True
        if (decision or {}).get("cancellation_placement") and not linked:
            previous = context.archived_orders.get(decision.get("order_id"))
            if previous:
                linked = [previous]
        if not linked and label in {"系统拆单记录待核对", "取消涉及拆单，先核对原采购"}:
            split_parents = {parent["id"]: parent for parent, _, _ in context.split_candidates(row)}
            linked = list(split_parents.values())
        review_decision = manual_mark_action = candidate_orders = None
        allowed_source = not blocked and not source.problem and queue != "DATA_ISSUE"
        if source.batch.factory_id == "huakang-a":
            if (allowed_source and decision and decision["batch_id"] == source.batch.id and decision.get("changes")
                    and decision.get("review_fingerprint") and decision.get("review_fields")):
                review_decision = {
                    key: decision[key] for key in ("batch_id", "order_id", "changes", "confirmed", "review_fields",
                                                    "review_fingerprint", "inspection_review") if key in decision
                }
        ambiguous_ids = mark.get("ambiguous_order_ids", ())
        quantity_candidates = context.quantity_review(row) if queue == "ATTENTION" and not orders else []
        if (ambiguous_ids or quantity_candidates or len(linked) > 1 or row.get("legacy_match_stale")
                or row.get("schedule_identity_duplicate") or (not orders and row.get("match_status") == "AMBIGUOUS")):
            candidates = {order["id"]: order for order in [*linked, *quantity_candidates]}
            candidates.update((key, context.orders[key]) for key in ambiguous_ids if key in context.orders)
            customer = EffectiveSchedule.customer_code(row)
            if row.get("schedule_identity_duplicate") and customer:
                candidates.update((order["id"], order) for order in context.index.get(
                    (customer, normalized(row.get("contract_no")), normalized(row.get("item_no"))), ())
                                  if linked_po_matches(row, order.get("customer_po")))
            candidate_orders = [
                dict(
                    {key: order.get(key) for key in ("id", "customer_code", "order_no", "contract_no", "item_no", "customer_po")},
                    product_order_quantity=str(order["product_order_quantity"]) if order.get("product_order_quantity") is not None else None,
                    customer_due_date=str(order["customer_due_date"]) if order.get("customer_due_date") else None,
                )
                for order in candidates.values() if order["customer_code"] == customer and order["status"] != "CANCELLED"
            ]
        if allowed_source and marked and not linked and row.get("schedule_section") == "PENDING":
            manual_mark_action = "CORRECT" if review and manual_review and candidate_orders is None else "REVOKE"
        if queue == "DATA_ISSUE":
            review, candidate_orders = False, None
        return Item(source, queue, label, linked, can_order and not linked, review,
                    needs_attention, marked, names.get(EffectiveSchedule.customer_code(row), ""),
                    review_fingerprint=manual_review if review else None,
                    review_fields=fields or (tuple(decision.get("review_fields", ())) if review and manual_review else ()),
                    date_lost=date_lost, review_decision=review_decision,
                    manual_mark_action=manual_mark_action, candidate_orders=candidate_orders)

    items = [item(source, effective.blocked(key)) for key, source in effective.good.items()]
    items.extend(item(source) for group in effective.conflicts.values() for source in group)
    items.extend(item(source) for source in effective.unidentified)
    items.extend(item(source) for source in effective.other_types.values())
    candidates = [entry for entry in items if entry.queue in {"ATTENTION", "FUTURE"}
                  and not entry.source.problem and not entry.orders and not entry.marked]
    for entry, hint in zip(candidates, mother_hints((entry.source.row for entry in candidates), effective, context)):
        if hint:
            entry.mother_hint = hint
            if entry.queue == "FUTURE" and not entry.source.difference:
                entry.label = "待核实母单后下单"
    return items


def mother_hints(rows, effective, context):
    mothers = [mother_from_note(row, effective.split_mentions, context.index) for row in rows]
    parents = {parent["id"]: parent for parent in mothers if parent}
    stock = context.mother_stock(parents.values())
    initial = context.mother_initial_quantities(parents)
    return [dict(contract_no=parent["contract_no"], order_no=parent["order_no"],
                 initial_product_quantity=initial.get(parent["id"]),
                 product_order_quantity=str(parent["product_order_quantity"]) if parent.get("product_order_quantity") is not None else None,
                 stock=stock.get(parent["id"], [])) if parent else None for parent in mothers]


FOLD_FIELDS = (
    "contract_no", "source_reference", "customer_po", "production_no", "source_customer_name",
    "source_item_no", "item_no", "shipping_item_no", "split_source", "product_name", "quantity",
    "carton_rule", "carton_count", "order_type", "inspection_window", "customer_due_date",
    "source_inspection_window", "source_customer_due_date", "note", "schedule_section", "reference", "po_numbers",
)


def _export_pair(first, second):
    """Only an unchanged ITEM position with a lost contract echo can be a display duplicate."""
    old_kind, code, old_position = first.fold_origin
    new_kind, new_code, new_position = second.fold_origin
    old, new = first.row, second.row
    if (old_kind != "UPLOADED" or new_kind != "GENERATED" or code != new_code or old_position >= new_position
            or point(old) != point(new) or first.fields != second.fields
            or old.get("template") != "unified-item" or new.get("template") != "unified-item"
            or old.get("source_reference") != old.get("contract_no") or new.get("source_reference")
            or old.get("customer_po") or new.get("customer_po") or old.get("split_source") or new.get("split_source")
            or not complete_iso_date(old.get("customer_due_date")) or not valid_quantity(old)):
        return False
    for field in FOLD_FIELDS:
        if field in {"source_reference", "split_source"} or (field in {"quantity", "carton_count"} and new.get(field) in ("", None)):
            continue
        if old.get(field) != new.get(field):
            return False
    return True


def _fold_export_copies(items, context, refs, coordinates, matched_points):
    """Use export receipts as proof, never infer shared identity from contract and SKU alone."""
    if getattr(context, "db", None) is None:
        return set()
    groups = {order_key(i.source.row): [] for i in items if i.source.fold_origin}
    if not groups:
        return set()
    from app.services.carton_schedule_references import purchase_evidence

    for index, item in enumerate(items):
        if not isinstance(item.source.row.get("schedule_customer_code"), str):
            continue
        key = order_key(item.source.row)
        if key in groups and item.source.batch.factory_id == context.factory:
            groups[key].append(index)
    candidates = []
    for group in groups.values():
        if len(group) != 2 or any(not items[k].source.fold_origin for k in group):
            continue
        left, right = sorted(group, key=lambda k: items[k].source.fold_origin[2])
        before, after = items[left], items[right]
        if not _export_pair(before.source, after.source):
            continue
        if any(
            i.queue != "DATA_ISSUE" or i.orders or i.marked or i.can_order or i.review or i.candidate_orders is not None
            or not coordinates[k] or matched_points[coordinates[k]] != 1 or i.source.row.get("schedule_identity_duplicate")
            # Legacy sync events can omit source_kind. For display only, the
            # uploaded snapshot plus the exact export audit below prove lineage.
            or (refs.row_reasons(i.source.batch.id, i.source.row) - ({"历史同步来源无法核实"} if k == left else set()))
            or purchase_evidence(context, i.source.row)
            for k, i in ((left, before), (right, after))
        ):
            continue
        digest = getattr(before.source.batch, "source_sha256", "")
        output = getattr(after.source.batch, "source_sha256", "")
        if digest != output and all(isinstance(d, str) and re.fullmatch("[0-9a-f]{64}", d) for d in (digest, output)):
            candidates.append((left, right, before.source.fold_origin[1], digest, output))
    origins = _export_origins(context.db, context.factory, (output for _, _, _, _, output in candidates))
    hidden = set()
    for left, right, customer, digest, output in candidates:
        if origins[customer, output] == {digest}:
            representative = items[right]
            representative.folded = (items[left],)
            lost = "SO 和数量" if not valid_quantity(representative.source.row) else "SO"
            representative.label += f" · 新版缺 {lost}，见折叠原表"
            hidden.add(left)
    return hidden


def fold(items, context, refs):
    if refs is None:
        return items
    from app.services.carton_schedule_references import coordinate, purchase_evidence

    slots = Counter()
    groups = defaultdict(list)
    coordinates = [coordinate(dict(batch_id=item.source.batch.id, source_sheet=point(item.source.row)[0],
                                  source_row=point(item.source.row)[1])) for item in items]
    matched_points = Counter(coordinates)
    hidden = _fold_export_copies(items, context, refs, coordinates, matched_points)
    for index, item in enumerate(items):
        source = item.source
        row = source.row
        owner = EffectiveSchedule.customer_code(row)
        if item.queue == "ORDERED" or source.problem != "缺少订单身份" or not owner:
            continue
        try:
            key = (source.batch.factory_id, owner, json.dumps(
                ([(field, row[field]) for field in FOLD_FIELDS if field in row], source.fields),
                sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"),
            ))
        except (ValueError, TypeError):
            item.fold_protected = True
            continue
        slot = slots[source.batch.id, key]
        slots[source.batch.id, key] += 1
        coord = coordinates[index]
        item.fold_protected = bool(
            coord is None or matched_points[coord] != 1 or item.marked or item.orders
            or row.get("schedule_identity_duplicate") or refs.row_reasons(source.batch.id, row)
            or purchase_evidence(context, row)
        )
        if not item.fold_protected:
            groups[key, slot].append(index)
    for indices in groups.values():
        if len(indices) > 1:
            *older, representative = indices
            items[representative].folded = tuple(items[index] for index in reversed(older))
            hidden.update(older)
    return [item for index, item in enumerate(items) if index not in hidden]


def displayed(effective, context, refs):
    return fold(classified(effective, context), context, refs)


def folded_members(effective, context, refs, batch_id, sheet, row_number, version):
    items = displayed(effective, context, refs)
    check_version(summary_version(effective, context, items), version, require=True)
    for item in items:
        if item.source.batch.id == batch_id and point(item.source.row) == (sheet, row_number):
            return [dict(batch_id=member.source.batch.id, source_sheet=point(member.source.row)[0],
                         source_row=point(member.source.row)[1], filename=member.source.batch.original_filename,
                         created_at=member.source.batch.created_at)
                    for member in item.folded]
    raise HTTPException(409, "排期已变化，请刷新后展开来源")


def summary_version(effective, context, items):
    version = hashlib.sha256(json.dumps([effective.versions, str(context.today)], default=str).encode())
    # Bound the temporary records while avoiding one JSON encoder per row.
    for start in range(0, len(items), 512):
        rows = [
            (item.source.batch.id, point(item.source.row), item.queue, item.label, item.can_order,
             item.review, item.review_fingerprint, item.marked, item.needs_attention, item.supplier_send_candidate, item.customer_label,
             tuple((order["order_no"], order["status"]) for order in item.orders) if item.orders else (),
             item.source.fields, item.fold_protected, item.review_fields, item.mother_hint,
             item.review_decision, item.manual_mark_action, item.candidate_orders,
             tuple((member.source.batch.id, point(member.source.row)) for member in item.folded))
            for item in items[start:start + 512]
        ]
        version.update(json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode())
    return version.hexdigest()


def priority_key(item):
    return (QUEUES.index(item.queue), not bool(item.changes),
            str(item.source.row.get("customer_due_date") or ""))


def check_version(version, expected_version, *, require=False):
    if (expected_version and expected_version != version) or (require and not expected_version):
        raise HTTPException(409, "排期汇总已变化，请刷新后从第一页核对")


def page(effective, context, *, customer_code="", queue="ALL", search="", offset=0, limit=50,
         expected_version="", filters=DEFAULT_FILTERS, refs=None):
    filters.validate_range()
    items = displayed(effective, context, refs)
    version = summary_version(effective, context, items)
    check_version(version, expected_version, require=bool(offset))
    counts = dict.fromkeys((*WORK_QUEUES, "ALL"), 0)
    source_count = 0
    customers = {c["customer_code"]: c["customer_name"] for c in context.customers}
    keyword = search.casefold().split()
    selection = []
    has_filters = filters != DEFAULT_FILTERS
    for item in items:
        code = EffectiveSchedule.customer_code(item.source.row) or UNBOUND
        if code not in customers:
            customers[code] = item.customer_label
        if (not customer_code or customer_code == code) and item.matches("", "", keyword) and (not has_filters or item.matches_filters(filters)):
            if item.queue == "DATA_ISSUE":
                # This separate read-only view never adds demand to the purchasing totals.
                source_count += 1
                if queue == "DATA_ISSUE":
                    selection.append(item)
                continue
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
                counts=counts, source_count=source_count, version=version, offset=offset, limit=limit, processed_rows=effective.processed_rows,
                customers=[dict(code=k, name=v) for k, v in sorted(customers.items(), key=lambda c: (c[1], c[0]))])


def item_group(effective, context, *, customer_code, item_no, has_inner_box, queue="ALL", search="",
               expected_version="", filters=DEFAULT_FILTERS, refs=None):
    filters.validate_range()
    items = classified(effective, context)
    version = summary_version(effective, context, fold(items, context, refs))
    check_version(version, expected_version)
    excluded = Counter()
    rows = []
    keyword = search.casefold().split()
    wanted_item = normalized(item_no)
    for item in items:
        if item.queue not in WORK_QUEUES:
            continue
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
