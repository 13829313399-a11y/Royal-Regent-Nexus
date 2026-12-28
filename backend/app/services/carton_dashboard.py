"""Read-only dashboard projection. No business decisions or writes are cached here.

Source matching is indexed once per request; filtering and counts precede paging.
Full immutable import evidence and order details stay behind the context endpoint.
"""
from __future__ import annotations

import json
import re
import unicodedata
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select

from app.models.carton_procurement import CartonOrder, CartonCustomer, CartonImportBatch, CartonException, CartonPurchaseOrderIssue
from app.models.carton_master import CartonMasterRecord
from app.schemas.carton_procurement import CartonExceptionOut
from app.services import carton_procurement as core, carton_order_split
from app.services.carton_import_batches import trial_schedule_ids
from app.services.carton_schedule_decisions import PLACED, row_dates
from app.services.carton_schedule_business_evidence import (
    confirmed_split, mother_stock, order_key, split_candidates, template_example,
)
from app.services.carton_schedule_tracking import TRACKED_TYPES


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def norm(value):
    return unicodedata.normalize("NFKC", str(value or "")).strip().lower()


def business_identity(value):
    return re.sub(r"[\s\-_/\\.]", "", str(value or "").strip().lower())


class SourceIndex:
    def __init__(self, rows):
        self.rows = rows
        self.entries = []
        self.indexes = [defaultdict(list) for _ in range(4)]
        self.cache = {}
        for row in rows:
            values = (business_identity(row.get("contract_no") if row.get("contract_no") is not None else row.get("reference")),
                      business_identity(row.get("item_no")), business_identity(row.get("customer_name")),
                      (row.get("source_sheet"), row.get("source_row"), row.get("source_reference") or "未填"))
            entry = (row, values)
            self.entries.append(entry)
            for index, value in zip(self.indexes, values):
                index[value].append(entry)

    def find(self, exception):
        location = re.search(r"\n来源：(.+) · 第 (\d+) 行 · SO：(.*)$", exception.get("description", ""))
        keys = (business_identity(exception.get("contract_no")) or None,
                business_identity(exception.get("item_no")) or None,
                business_identity(exception.get("customer_name")) if exception.get("customer_name") else None,
                (location[1], int(location[2]), location[3]) if location else None)
        cancelled = exception.get("category") in ("SCHEDULE_CANCELLED", "SCHEDULE_CANCELLED_AFTER_ORDER")
        key = (*keys, cancelled)
        if key in self.cache:
            return self.cache[key]
        candidates = min([self.entries] + [index.get(value, []) for index, value in zip(self.indexes, keys) if value is not None], key=len)
        found = None
        for row, values in candidates:
            if any(k is not None and k != v for k, v in zip(keys, values)) or (cancelled and row.get("schedule_section") != "CANCELLED"):
                continue
            if found is not None:
                self.cache[key] = None
                return None
            found = row
        self.cache[key] = found
        return found


def complete_date(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def reminder_status(state, label, tone, detail):
    return dict(state=state, label=label, tone=tone, detail=detail, attention=state not in ("WAIT", "ORDERED"), deadline="", arrivalDate="", days=None)


def timing_reminder(source, *, today, lead_days, production_days, created=False):
    dates = [day for key in ("inspection_window", "customer_due_date") for day in row_dates(source, key)]
    if not dates:
        return reminder_status("DATE_REVIEW", "交期待确认", "amber", "验货期和走货期均缺少完整有效日期。")
    if any(not isinstance(n, int) or isinstance(n, bool) or n < 0 for n in (lead_days, production_days)):
        return reminder_status("RULE_REVIEW", "交期规则待确认", "amber", "请先加载或设置供应商生产送货周期和安全提前量。")
    arrival = date.fromisoformat(min(dates)) - timedelta(days=lead_days)
    deadline = arrival - timedelta(days=production_days)
    days = (deadline - today).days
    state = "OVERDUE" if days < 0 else "DUE_TODAY" if days == 0 else "DUE_SOON" if days <= 3 else "WAIT"
    label = f"疑似漏单 · 超时 {-days} 天" if days < 0 else "今天必须下单" if days == 0 else f"即将到期 · 剩 {days} 天" if days <= 3 else "待下单"
    return dict(state=state, label=label + (" · 待确认下单" if created else ""), tone="red" if days <= 0 else "amber" if days <= 3 else "blue",
                attention=state != "WAIT", deadline=str(deadline), arrivalDate=str(arrival), days=days,
                detail=f"最迟下单 {deadline}；纸箱需到仓 {arrival}（验货/走货较早日期 {min(dates)}－安全提前 {lead_days} 天）；生产送货 {production_days} 天。" + ("已建单但未确认锁定，仍需完成下单。" if created else ""))


def reminder(source, *, today, lead_days, production_days, marked=False, orders=(), review_changes=()):
    status = orders[0]["status"] if orders else ""
    substantive = [change for change in review_changes if change != "原下单依据待核实"]
    if substantive:
        return reminder_status("CHANGE_REVIEW", "退单待核对" if "退单" in substantive else "排期有新变动待核", "amber", "、".join(substantive) + "在下单后有变化，请按最新排期核对。")
    if marked or len(orders) == 1 and status in PLACED:
        return reminder_status("ORDERED", "人工已下单" if marked else "已完单" if status == "COMPLETED" else "已下单", "green", "下单时已确认的差异留在历史，业务新变动另行核对。")
    if source.get("schedule_section") and source["schedule_section"] != "PENDING":
        return None
    if source.get("template") == "unified-item" and (source.get("order_type") or "").strip() not in TRACKED_TYPES:
        return None
    if len(orders) > 1 or source.get("match_status") == "AMBIGUOUS":
        return reminder_status("REVIEW", "待人工确认", "amber", "订单身份或关联不唯一，请核实后判断是否已下单。")
    if not (source.get("item_no") or "").strip() or not (source.get("contract_no") or source.get("reference") or "").strip() or float(source.get("quantity") or 0) <= 0:
        return reminder_status("REVIEW", "待人工确认", "amber", "合同、货号或数量不完整，请核实后计算下单时限。")
    if source.get("schedule_identity_duplicate"):
        return reminder_status("REVIEW", "待人工确认", "amber", "合同、货号和 SO#/Reference 相同，请核实是否重复或分批；核实前暂停下单和标记。")
    if source.get("schedule_change") == "REVIEW_REQUIRED":
        return reminder_status("REVIEW", "待人工确认", "amber", "订单身份或关联不唯一，请核实后判断是否已下单。")
    return timing_reminder(source, today=today, lead_days=lead_days, production_days=production_days,
                           created=status in ("DRAFT", "CONFIRMED"))


class Context:
    def __init__(self, factory, orders, customers, marks, rules, today, *, db=None):
        self.db = db
        self.factory, self.marks, self.rules, self.today = factory, marks, rules, today
        self.schedule_queue = []
        self.draft_basis = None
        self.quiet_exceptions = set()
        self.archived_orders = {o["id"]: o for o in orders if o["factory_id"] == factory and o["status"] == "CANCELLED"}
        self.orders = {o["id"]: o for o in orders if o["factory_id"] == factory and o["status"] != "CANCELLED"}
        self.customers = [c for c in customers if c["factory_id"] == factory and c["status"] == "ACTIVE"]
        self.by_code, self.by_name = defaultdict(list), defaultdict(list)
        for customer in self.customers:
            self.by_code[customer["customer_code"]].append(customer)
            self.by_name[norm(customer["customer_name"])].append(customer)
        self.index, self.splits = defaultdict(list), defaultdict(list)
        self.quantity_index = defaultdict(list)
        for o in self.orders.values():
            self.index[(o["customer_code"], norm(o["contract_no"]), norm(o["item_no"]))].append(o)
            for proof in o.get("schedule_quantity_matches", []):
                self.quantity_index[proof["schedule_identity"]].append(o)
            for plan in o.get("split_records", []):
                if plan["status"] == "CANCELLED":
                    continue
                for target in plan["targets"]:
                    self.splits[(o["customer_code"], norm(plan["item_no"]), norm(target["contract_no"]))].append((o, plan, target))

    def customer(self, row):
        code = row.get("schedule_customer_code") or row.get("customer_code")
        matches = self.by_code.get(code, []) if code else self.by_name.get(norm(row.get("customer_name") or row.get("source_customer_name")), [])
        return matches[0] if len(matches) == 1 else None

    def full_shipment_rows(self, rows):
        if self.db is None:
            return set()
        from app.services.carton_schedule_shipments import full_shipment_rows

        return full_shipment_rows(self.db, self.factory, rows)

    def marked(self, row):
        return bool(self.marks.get(row.get("schedule_identity"), {}).get("marked", row.get("manual_ordered", False))) if row.get("schedule_identity") else False

    def mark_changes(self, row):
        from app.services.carton_schedule_tracking import mark_changes, mark_for_row
        return mark_changes(row, mark_for_row(row, self.marks))

    def split_candidates(self, row):
        customer, contract, item = order_key(row)
        return split_candidates(row, self.splits.get((customer, item, contract), ()))

    def confirmed_split(self, row):
        return confirmed_split(row, self.split_candidates(row))

    def mother_stock(self, parents):
        return mother_stock(self.db, self.factory, parents) if self.db is not None else {}

    def mother_initial_quantities(self, parent_ids):
        if self.db is None or not parent_ids:
            return {}
        issue = CartonPurchaseOrderIssue
        query = select(issue.order_id, func.max(issue.after_product_quantity)).where(
            issue.factory_id == self.factory, issue.order_id.in_(list(parent_ids)),
            issue.document_type == "INITIAL",
        ).group_by(issue.order_id).having(func.count() == 1)
        return {order_id: str(value) for order_id, value in self.db.execute(query) if value is not None}

    def matching(self, row):
        from app.services.carton_schedule_quantity_matching import BASIS, candidates
        state = self.marks.get(row.get('schedule_identity'), {})
        if row.get('template') == 'unified-item' and row.get('schedule_customer_code') and 'matching_order_ids' in state:
            if state['matching_order_ids'] or state.get('ambiguous_order_ids'):
                return [self.orders[identifier] for identifier in state['matching_order_ids'] if identifier in self.orders]
            if row.get('schedule_identity_duplicate'):
                return []
            parent = self.confirmed_split(row)
            return [parent] if parent else candidates(row, self.quantity_index.get(row.get('schedule_identity'), []))
        linked_ids = list(dict.fromkeys(self.marks.get(row.get("schedule_identity"), {}).get("order_ids", []) + (
            [row["order_id"]] if row.get("order_id") and row.get("match_basis") != BASIS else [])))
        linked = [self.orders[i] for i in linked_ids if i in self.orders and (not row.get("schedule_customer_code") or self.orders[i]["customer_code"] == row["schedule_customer_code"])
                  and norm(self.orders[i]["contract_no"]) == norm(row.get("contract_no") or row.get("reference")) and norm(self.orders[i]["item_no"]) == norm(row.get("item_no"))
                  and (not (row.get("source_reference") or row.get("customer_po")) or norm(self.orders[i].get("customer_po")) == norm(row.get("source_reference") or row.get("customer_po")))]
        if linked:
            return linked
        if row.get("schedule_identity_duplicate"):
            return []
        po = row.get("source_reference") or row.get("customer_po")
        customer = self.customer(row)
        if not customer:
            return []
        exact = [o for o in self.index.get((customer["customer_code"], norm(row.get("contract_no") or row.get("reference")), norm(row.get("item_no"))), []) if not po or norm(o.get("customer_po")) == norm(po)]
        parent = self.confirmed_split(row)
        return exact or ([parent] if parent else candidates(row, self.quantity_index.get(row.get("schedule_identity"), [])))

    def quantity_review(self, row):
        from app.services.carton_schedule_quantity_matching import candidates
        return candidates(row, self.quantity_index.get(row.get("schedule_identity"), []), ambiguous=True)

    def decision(self, row):
        decision = self.marks.get(row.get("schedule_identity"), {}).get("decision")
        if decision and row.get("schedule_batch_id") and decision["batch_id"] != row["schedule_batch_id"]:
            return {**decision, "changes": []}
        return decision

    def _schedule_rules(self, row):
        customer = row.get("schedule_customer_code") or (self.customer(row) or {}).get("customer_code", "")
        rules = {"lead_days": 3, "production_days": 7}
        for code in dict.fromkeys(["", customer]):
            rules.update({k: v for k, v in self.rules.get(code, {}).items() if k in rules and v is not None})
        return rules

    def timing_reminder(self, row):
        return timing_reminder(row, today=self.today, **self._schedule_rules(row))

    def reminder(self, row, *, matches=None):
        return self.alert_evidence(row, matches=matches)[0]

    def alert_evidence(self, row, *, matches=None):
        rules = self._schedule_rules(row)
        if matches is None:
            matches = self.matching(row)
        po_review = bool(self.marks.get(row.get('schedule_identity'), {}).get('ambiguous_order_ids'))
        review = not matches and self.quantity_review(row)
        from app.services.carton_schedule_quantity_matching import BASIS
        current = dict(row, match_status="MATCHED" if matches else "MISSING_ORDER") if row.get("match_basis") == BASIS else row
        decision = self.decision(row)
        result = reminder(dict(current, match_status="AMBIGUOUS") if review or po_review else current,
            today=self.today, **rules, marked=self.marked(row) or bool(decision and decision["order_id"]), orders=matches, review_changes=decision["changes"] if decision else self.mark_changes(row))
        if result and result["state"] == "ORDERED" and decision and decision["order_id"] and not self.marked(row):
            result["label"] = "已完单" if self.orders.get(decision["order_id"], {}).get("status") == "COMPLETED" else "已下单"
        if result and review:
            result.update(label="订单匹配待核对", detail="客户 PO、来源或数量装箱存在多个候选或待核实；请核对原订单，勿重复下单。")
        return result, matches, bool(review)


def source_key(row):
    return row.get("schedule_identity") or compact([row.get("schedule_customer_code") or row.get("customer_code") or norm(row.get("customer_name")),
        norm(row.get("contract_no") or row.get("reference")), norm(row.get("item_no")), norm(row.get("source_reference") or row.get("customer_po"))])


SCHEDULE_ALERT_CATEGORIES = ("SCHEDULE_DATE_MISMATCH", "MISSING_ORDER", "SCHEDULE_NEW_ORDER", "QUANTITY_MISMATCH", "SCHEDULE_CANCELLED", "SCHEDULE_CANCELLED_AFTER_ORDER")


def jp_hold_reminder(reason):
    # The effective schedule determines the hold. Only the display caption depends
    # on the recorded wording, including for older batches.
    label = "排期待核对"
    if " · 货号或包装待核对 · " in reason:
        label = "货号或包装待核对"
    elif " · 新排期未找到原单" in reason:
        label = "缺行待核对"
    return reminder_status("REVIEW", label, "amber", reason)


def build_alerts(context, batches, exceptions, *, effective=None, weekly_evidence=None):
    from app.services.carton_schedule_summary import point
    from app.services.carton_schedule_tracking import tracked
    from app.services.carton_schedule_display_evidence import source_kind

    holds = effective.jp_holds if effective and context.factory == "huakang-b" else {}
    by_batch = defaultdict(list)
    for e in exceptions:
        if e["factory_id"] == context.factory and e["source_type"] == "WEEKLY_SCHEDULE" and e["category"] in SCHEDULE_ALERT_CATEGORIES:
            by_batch[e["source_id"]].append(e)
    changes, timing, seen, reopened = {}, {}, set(), set()
    for batch in batches:
        if batch["status"] == "REJECTED" or batch["factory_id"] != context.factory:
            continue
        rows = batch["parse_summary"].get("rows", [])
        batch_exceptions = by_batch.get(batch["id"], ())
        timing_exceptions = {}
        if batch_exceptions:
            lookup = SourceIndex(rows)
        for e in batch_exceptions:
            row = lookup.find(e)
            if row is not None and (template_example(row) or effective and effective.is_archived(row, batch['id'])):
                if e["status"] in ("OPEN", "IN_PROGRESS"):
                    context.quiet_exceptions.add(e["id"])
                continue
            if (row and source_key(row) in reopened and e["category"] in ("SCHEDULE_CANCELLED", "SCHEDULE_CANCELLED_AFTER_ORDER")
                    and e["status"] in ("OPEN", "IN_PROGRESS")):
                context.quiet_exceptions.add(e["id"])
                continue
            # A held demand is not an instruction to increase or reduce a purchase.
            # Keep resolved evidence in history without suppressing the live hold.
            if row and holds and effective.key(row) in holds and e["status"] in ("OPEN", "IN_PROGRESS"):
                context.quiet_exceptions.add(e["id"])
                continue
            decision = context.marks.get((row or {}).get("schedule_identity"), {}).get("decision")
            if decision and decision.get("change_batch_id") != batch["id"]:
                if e["status"] in ("OPEN", "IN_PROGRESS"):
                    context.quiet_exceptions.add(e["id"])
                    continue
            if decision and not decision["changes"] and e["status"] in ("OPEN", "IN_PROGRESS"):
                context.quiet_exceptions.add(e["id"])
                continue
            if decision and decision["changes"] and row and e["status"] in ("OPEN", "IN_PROGRESS"):
                timing_exceptions.setdefault(id(row), e)
            if e["category"] in ("MISSING_ORDER", "SCHEDULE_NEW_ORDER"):
                if row is not None:
                    timing_exceptions.setdefault(id(row), e)
                continue
            if e["category"] not in ("SCHEDULE_DATE_MISMATCH", "QUANTITY_MISMATCH", "SCHEDULE_CANCELLED", "SCHEDULE_CANCELLED_AFTER_ORDER"):
                continue
            if row and row.get("legacy_match_stale") and e["category"] == "QUANTITY_MISMATCH":
                continue
            merged = dict(row or {})
            for key in ("contract_no", "item_no", "customer_code", "customer_name"):
                merged[key] = e.get(key) or merged.get(key) or (merged.get("reference") if key == "contract_no" else None)
            orders = context.matching(merged)
            order = orders[0] if len(orders) == 1 else None
            qty, oqty = float((row or {}).get("quantity") or 0), float((order or {}).get("product_order_quantity") or 0)
            kind = "CANCELLED_AFTER_ORDER" if e["category"] == "SCHEDULE_CANCELLED_AFTER_ORDER" else "SCHEDULE_CANCELLED" if e["category"] == "SCHEDULE_CANCELLED" else "QUANTITY_REVIEW" if row is None else "QUANTITY_INCREASE" if qty > oqty else "QUANTITY_DECREASE" if qty < oqty else "QUANTITY_REVIEW"
            key = source_key(row) if row else compact([e.get("customer_code") or e.get("customer_name"), e.get("contract_no"), e.get("item_no")])
            change_reminder = None
            if decision and decision["changes"]:
                if "退单" in decision["changes"]:
                    kind = "CANCELLED_AFTER_ORDER"
                previous = decision.get("previous_quantity")
                if previous is not None:
                    oqty = float(previous or 0)
                    if kind != "CANCELLED_AFTER_ORDER":
                        kind = "QUANTITY_INCREASE" if qty > oqty else "QUANTITY_DECREASE" if qty < oqty else "QUANTITY_REVIEW"
                change_reminder = reminder(row, today=context.today, lead_days=0, production_days=0,
                                           review_changes=decision["changes"])
            if key not in changes:
                changes[key] = dict(id=e["id"], alertNo=e["exception_no"], kind=kind,
                    customerCode=e.get("customer_code") or (row or {}).get("schedule_customer_code") or (order or {}).get("customer_code", ""),
                    customerName=(row or {}).get("schedule_customer_name") or e.get("customer_name") or (order or {}).get("customer_name") or "待识别客户",
                    contractNo=e.get("contract_no") or (row or {}).get("contract_no") or (row or {}).get("reference") or "",
                    itemNo=e.get("item_no") or (row or {}).get("item_no") or "", productName=(row or {}).get("product_name") or (order or {}).get("product_name") or "",
                    scheduleQuantity=qty, orderQuantity=oqty, differenceQuantity=qty-oqty, orderNo=(order or {}).get("order_no") or (row or {}).get("order_no") or "",
                    orderStatus=(order or {}).get("status", ""), sourceFilename=batch["original_filename"], sourceOperatorName=batch.get("imported_by_name") or "业务接单员",
                    sourceCreatedAt=batch["created_at"], suggestion=(row or {}).get("suggestion") or e["description"], exception=e,
                    batchId=batch["id"], status=e["status"], reminder=change_reminder, sourceRow=row, order=order)
        for row in rows:
            if template_example(row) or effective and effective.is_archived(row, batch['id']):
                continue
            key = source_key(row)
            if key in seen:
                continue
            if (row.get("schedule_section") == "PENDING" and row.get("schedule_identity")
                    and not row.get("schedule_identity_duplicate") and tracked(row)
                    and (source_kind(batch["parse_summary"]) in {"GENERATED", "UPLOADED"}
                         or (row.get("ledger_link") or {}).get("line_id"))):
                reopened.add(key)
            identity_key = effective.key(row) if holds else None
            hold = holds.get(identity_key)
            if hold:
                # Older uploads may have the same identity. Link the reminder
                # to the precise row still shown in the weekly schedule.
                source = effective.good.get(identity_key)
                if not source or source.batch.id != batch["id"] or point(source.row) != point(row):
                    continue
                seen.add(key)
                r = jp_hold_reminder(hold)
                quantity_review = False
                orders = context.matching(row)
            else:
                seen.add(key)
                evidence = weekly_evidence.pop(id(row), None) if weekly_evidence is not None else None
                r, orders, quantity_review = evidence or context.alert_evidence(row)
                if not r or r["state"] == "ORDERED" or r["state"] == "REVIEW" and not quantity_review:
                    continue
            e = timing_exceptions.get(id(row))
            order = orders[0] if len(orders) == 1 else None
            is_review = r["state"] == "CHANGE_REVIEW"
            if is_review and key in changes and changes[key]["status"] in ("OPEN", "IN_PROGRESS"):
                continue
            frozen = context.marks.get(row.get("schedule_identity"), {}).get("demand_snapshot") or {}
            previous_quantity = float(frozen.get("quantity") or 0) if is_review else float((order or {}).get("product_order_quantity") or 0)
            difference = float(row.get("quantity") or 0) - previous_quantity if is_review and frozen.get("quantity") else 0
            if hold:
                kind = "SCHEDULE_HOLD"
            elif is_review and "退单" in (context.decision(row) or {}).get("changes", []):
                kind = "CANCELLED_AFTER_ORDER"
            elif quantity_review:
                kind = "QUANTITY_REVIEW"
            elif is_review:
                kind = "QUANTITY_INCREASE" if difference > 0 else "QUANTITY_DECREASE" if difference < 0 else "QUANTITY_REVIEW"
            else:
                kind = "NEW_ORDER" if row.get("schedule_change") == "NEW" else "MISSING_ORDER"
            timing[key] = dict(id=f"TIMING:{batch['id']}:{key}", alertNo=e["exception_no"] if e else f"排期-{row.get('source_sheet') or 'ITEM'}-{row.get('source_row') or 1}",
                kind=kind,
                customerCode=row.get("schedule_customer_code") or row.get("customer_code") or "", customerName=row.get("schedule_customer_name") or row.get("customer_name") or "未绑定客户",
                contractNo=row.get("contract_no") or row.get("reference") or "", itemNo=row.get("item_no") or "", productName=row.get("product_name") or "",
                scheduleQuantity=float(row.get("quantity") or 0), orderQuantity=previous_quantity, differenceQuantity=difference,
                orderNo=(order or {}).get("order_no", ""), orderStatus=(order or {}).get("status", ""), sourceFilename=batch["original_filename"],
                sourceOperatorName=batch.get("imported_by_name") or "业务接单员", sourceCreatedAt=batch["created_at"], suggestion=r["detail"],
                exception=e, batchId=batch["id"], status="OPEN", reminder=r, sourceRow=row, order=order)
    def rank(a):
        return (0 if a["kind"] == "CANCELLED_AFTER_ORDER" else {"OVERDUE": 1, "DUE_TODAY": 2, "DUE_SOON": 3, "WAIT": 6}.get((a["reminder"] or {}).get("state"), 4), (a["reminder"] or {}).get("deadline", ""))
    def show_current(key, alert):
        prior = changes.get(key)
        if not prior:
            return True
        return (prior["status"] not in ("OPEN", "IN_PROGRESS")
                and (alert["kind"] == "SCHEDULE_HOLD" or prior["batchId"] != alert["batchId"]))

    return sorted([*changes.values(), *(a for k, a in timing.items() if show_current(k, a))], key=rank)


ORDER_FIELDS = ("id", "factory_id", "order_no", "customer_code", "customer_name", "contract_no", "customer_po", "item_no", "status", "product_order_quantity", "product_name", "customer_due_date", "due_date", "order_date")


def read_context(db, factory):
    from app.services.carton_schedule_read import current_read
    from app.services.carton_schedule_quantity_matching import read_matches

    read = current_read(db, factory)
    fields = [getattr(CartonOrder, k) for k in ORDER_FIELDS]
    orders = [dict(row) for row in db.execute(select(*fields).where(CartonOrder.factory_id == factory,
        CartonOrder.order_kind == "REGULAR", CartonOrder.deleted_at.is_(None))).mappings()]
    splits = defaultdict(list)
    for plan in read.order_plans if read else carton_order_split.plans(db, factory):
        splits[plan["order_id"]].append(plan)
    for o in orders:
        o["split_records"] = splits[o["id"]]
    quantity_matches = read.quantity_matches if read else read_matches(db, factory)
    for o in orders:
        o["schedule_quantity_matches"] = quantity_matches.get(o["id"], [])
    customers = [dict(row) for row in db.execute(select(CartonCustomer.factory_id, CartonCustomer.customer_code, CartonCustomer.customer_name, CartonCustomer.status).where(CartonCustomer.factory_id == factory)).mappings()]
    rules = {row.customer_code: json.loads(row.data_json) for row in db.scalars(select(CartonMasterRecord).where(CartonMasterRecord.factory_id == factory, CartonMasterRecord.kind == "RULE", CartonMasterRecord.status == "ACTIVE"))}
    state = read.order_state if read else core.schedule_order_state(db, factory, decisions=True)
    context = Context(factory, orders, customers, state, rules, core.business_now().date(), db=db)
    if read:
        context.draft_basis = read.decisions.draft_basis
    return context, orders


def active_batches(read, trial_ids):
    # The first audit row per batch has the maximum import sequence.
    seen = set()
    for batch, _ in read.ordered_entries:
        if batch.status == "REJECTED" or batch.id in seen or batch.id in trial_ids:
            continue
        seen.add(batch.id)
        yield dict(id=batch.id, factory_id=batch.factory_id, status=batch.status,
                   original_filename=batch.original_filename, imported_by_name=batch.imported_by_name,
                   created_at=batch.created_at, parse_summary=read.projection(batch))


def read_alerts(db, factory, *, include_weekly=False):
    from app.services.carton_schedule_read import schedule_read
    from app.services.carton_schedule_summary import displayed, for_read

    with schedule_read(db, factory) as read:
        context, orders = read_context(db, factory)
        trial_ids = trial_schedule_ids(db, factory)
        # Resolved schedule exceptions still belong in the historical alert view.
        # Other exception kinds only contribute to the open count and previews.
        query = select(*(getattr(CartonException, key) for key in CartonExceptionOut.model_fields)).where(
            CartonException.factory_id == factory, core._visible_exception(trial_ids),
            or_(CartonException.status.in_(("OPEN", "IN_PROGRESS")),
                and_(CartonException.source_type == "WEEKLY_SCHEDULE", CartonException.category.in_(SCHEDULE_ALERT_CATEGORIES))),
        ).order_by(CartonException.created_at.desc(), CartonException.id.desc())
        exceptions = [dict(row) for row in db.execute(query).mappings()]

        effective = for_read(read) if include_weekly or factory == "huakang-b" else None
        # Both projections share the same immutable row objects in this read.
        # Never reuse by business key: a different batch can have different facts.
        weekly_evidence = {} if include_weekly else None
        if include_weekly:
            context.schedule_queue = displayed(effective, context, read.references, weekly_evidence=weekly_evidence)
        alerts = build_alerts(context, active_batches(read, trial_ids), exceptions,
                              effective=effective, weekly_evidence=weekly_evidence)
        return context, orders, exceptions, alerts


def text_matches(values, search):
    value = " ".join(str(v or "") for v in values).lower()
    return search.strip().lower() in value


REDUCTION_KINDS = ("QUANTITY_DECREASE", "SCHEDULE_CANCELLED", "CANCELLED_AFTER_ORDER")


def alert_summary(actionable):
    return dict(total=len(actionable), missing=sum(alert_kind_matches(a, "TIMING") for a in actionable),
                increase=sum(a["kind"] == "QUANTITY_INCREASE" for a in actionable),
                decrease=sum(a["kind"] in REDUCTION_KINDS for a in actionable))


def alert_kind_matches(alert, kind):
    if kind == "ACTIONABLE":
        return alert["status"] in ("OPEN", "IN_PROGRESS") and (not alert["reminder"] or bool(alert["reminder"]["attention"]))
    if kind == "TIMING":
        return bool(alert["reminder"] and alert["reminder"]["attention"] and alert["reminder"]["state"] not in ("CHANGE_REVIEW", "REVIEW"))
    if kind == "REDUCTION":
        return alert["kind"] in REDUCTION_KINDS
    return kind == "ALL" or alert["kind"] == kind


def alert_page(alerts, *, customer="", search="", status="OPEN", kind="ALL", offset=0, limit=8):
    scoped = [a for a in alerts if (not customer or a["customerName"] == customer)
        and (status == "ALL" or a["status"] in ("OPEN", "IN_PROGRESS"))
        and text_matches([a[k] for k in ("alertNo", "customerName", "contractNo", "itemNo", "productName", "orderNo", "sourceFilename", "sourceOperatorName")], search)]
    actionable = [a for a in scoped if a["status"] in ("OPEN", "IN_PROGRESS") and (not a["reminder"] or a["reminder"]["attention"])]
    items = [a for a in scoped if alert_kind_matches(a, kind)]
    selected_actionable = [a for a in actionable if alert_kind_matches(a, kind)]
    return dict(items=items[offset:offset+limit], total=len(items), summary=alert_summary(selected_actionable),
                category_summary=alert_summary(actionable), reminders=selected_actionable[:3], offset=offset, limit=limit)


def alert_context(db, factory, identifier):
    context, _, _, alerts = read_alerts(db, factory)
    alert = next((a for a in alerts if a["id"] == identifier), None)
    if not alert:
        raise HTTPException(409, "提醒已变化，请刷新看板后重新核对")
    batch = db.get(CartonImportBatch, alert["batchId"])
    if not batch or batch.factory_id != factory or batch.status == "REJECTED":
        raise HTTPException(409, "来源排期已撤销，请刷新看板")
    # Only one action's source evidence and full current orders; nothing is written.
    row = alert["sourceRow"]
    matches = context.matching(row) if row else ([alert["order"]] if alert["order"] else [])
    if row and not matches:
        matches = context.quantity_review(row)
    from app.services.carton_order_projection import order_page_out
    models = list(db.scalars(select(CartonOrder).where(CartonOrder.factory_id == factory, CartonOrder.deleted_at.is_(None), CartonOrder.id.in_([o["id"] for o in matches])))) if len(matches) == 1 else []
    batch_out = core.import_batch_out(batch).model_dump(mode="json")
    batch_out["parse_summary"] = {"rows": [row] if row else []}
    identity = (row or {}).get("schedule_identity")
    return dict(alert=alert, batch=batch_out, orders=[o.model_dump(mode="json") for o in order_page_out(db, models)], matching_orders=matches[:2],
                marks={identity: context.marks[identity]} if identity in context.marks else {})


def weekly_attention(context, customer, search):
    """Count actionable warehouse rows from the same projection as the summary cards."""
    keyword = search.casefold().split()
    return sum(item.queue == "ATTENTION" and item.matches("", customer, keyword) for item in context.schedule_queue)


def workspace(db, factory, user, *, prepared=None, customer="", search="", responsibility_scope="OWN", status="OPEN", kind="ALL", offset=0, limit=8):
    from app.services.carton_order_queries import follow_up_count
    context, orders, exceptions, alerts = prepared or read_alerts(db, factory, include_weekly=True)
    page = alert_page(alerts, customer=customer, search=search, status=status, kind=kind, offset=offset, limit=limit)
    # An alert preview must not embed the entire split/order document.
    for key in ("items", "reminders"):
        page[key] = [{**a, "order": {k: a["order"].get(k) for k in ORDER_FIELDS} if a["order"] else None} for a in page[key]]
    order_rows = [o for o in orders if (not customer or o["customer_name"] == customer) and text_matches([o[k] for k in ("order_no", "contract_no", "item_no", "customer_name")], search)]
    pending = follow_up_count(db, user, factory, responsibility_scope=responsibility_scope, customer=customer, search=search)
    recent = sorted(order_rows, key=lambda o: (o["order_date"], o["order_no"]), reverse=True)[:3]
    open_exceptions = [e for e in exceptions if e["status"] in ("OPEN", "IN_PROGRESS") and e["id"] not in context.quiet_exceptions and (not customer or e["customer_name"] == customer)
                       and text_matches([e[k] for k in ("exception_no", "customer_name", "category", "title", "description")], search)]
    # Reuse authoritative location/identity/reversal semantics; transmit only totals grouped by unit.
    from app.services.carton_positions import position_balances
    inventory = defaultdict(Decimal)
    for b in position_balances(db, factory):
        if b.balance <= 0 or (customer and b.customer_name != customer):
            continue
        if not text_matches([b.latest_movement_at.replace("T", " ")[:16], b.latest_document_no, b.customer_name, b.contract_no, b.item_no, b.packaging_type, b.paper_quality, b.specification, b.latest_location], search):
            continue
        inventory[(b.unit or "").strip() or "单位未注明"] += b.balance
    pending_splits = [o for o in order_rows if any(p["status"] == "PENDING_WAREHOUSE" for p in o.get("split_records", []))]
    return dict(factory_id=factory, business_date=str(context.today), generated_at=core.now_text(), **page,
        pending_order_count=pending, open_exception_count=len(open_exceptions), weekly_attention_count=weekly_attention(context, customer, search), inventory_by_unit=[dict(unit=k, quantity=str(v)) for k, v in inventory.items()],
        recent_orders=[{k: o[k] for k in ORDER_FIELDS} for o in recent], priority_exceptions=open_exceptions[:3],
        pending_splits=[{k: o[k] for k in ORDER_FIELDS} for o in pending_splits[:3]], pending_split_count=len(pending_splits))
