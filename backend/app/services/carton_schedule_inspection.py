"""Delivery implications of a change to a placed carton purchase's inspection date."""
from app.services.carton_sites import CARTON_SITES
from collections import defaultdict
from datetime import date, timedelta
from functools import cached_property
import hashlib
import json

from sqlalchemy import select

from app.models.carton_master import CartonMasterRecord
from app.models.carton_procurement import CartonOrderLine
from app.services.carton_replenishment import fulfilled_by_line


PLACED_DATE_EXCEPTION_TITLE = "下单后业务排期交期或装箱变更"


class InspectionContext:
    def __init__(self, db, factory, orders):
        self.db = db
        self.factory = factory
        self.orders = orders

    @cached_property
    def remaining(self):
        ids = [order.id for order in self.orders.values() if order.status != "COMPLETED"]
        rows = list(self.db.scalars(select(CartonOrderLine).where(
            CartonOrderLine.factory_id == self.factory, CartonOrderLine.order_id.in_(ids)
        ).order_by(CartonOrderLine.order_id, CartonOrderLine.line_no)))
        received = fulfilled_by_line(self.db, [line.id for line in rows])
        by_order = defaultdict(list)
        for line in rows:
            items = by_order[line.order_id]
            pending = line.required_quantity - received.get(line.id, 0)
            if pending > 0:
                items.append(dict(packaging_type=line.packaging_type, unit=line.unit,
                                  remaining_quantity=format(pending.normalize(), "f")))
        return by_order

    @cached_property
    def lead_days(self):
        result = {"": 3}
        for record in self.db.scalars(select(CartonMasterRecord).where(
                CartonMasterRecord.factory_id == self.factory, CartonMasterRecord.kind == "RULE",
                CartonMasterRecord.status == "ACTIVE")):
            lead = json.loads(record.data_json).get("lead_days")
            if lead is not None:
                result[record.customer_code] = lead
        return result

    def review(self, order, before, current, row):
        from app.services.carton_schedule_decisions import row_dates, valid_dates
        if order.status == "COMPLETED":
            return None
        old = valid_dates(before.get("inspection_window"))
        new = valid_dates(current.get("inspection_window"))
        if not new or old and new[0] >= old[0]:
            return None
        lines = self.remaining.get(order.id)
        if lines == []:
            return None
        first_day = min(row_dates(row, "inspection_window") + row_dates(row, "customer_due_date"))
        lead = self.lead_days.get(order.customer_code, self.lead_days[""])
        required = date.fromisoformat(first_day) - timedelta(days=lead)
        planned = valid_dates(order.due_date)
        if not old and planned and date.fromisoformat(planned[0]) <= required:
            return None
        review = dict(direction="EARLIER" if old else "FILLED", previous_inspection=old[0] if old else None,
                    inspection=new[0], required_arrival=required.isoformat(), planned_arrival=planned[0] if planned else None,
                    late_days=max(0, (date.fromisoformat(planned[0]) - required).days) if planned else None,
                    remaining_lines=lines or [], order_no=order.order_no, order_revision=order.revision, rush=order.rush)
        evidence = json.dumps(review, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        review["fingerprint"] = hashlib.sha256(evidence.encode("utf-8")).hexdigest()
        return review


def validate_inspection_action(action, state):
    from fastapi import HTTPException
    review = state.get("inspection_review")
    if (not review or review["order_no"] != action.order_no or review["order_revision"] != action.expected_revision
            or review["fingerprint"] != action.expected_fingerprint):
        raise HTTPException(409, "排期、到货进度或订单版本已变，请刷新后重新核对")
    if action.mark_rush and (not review["remaining_lines"] or not review["late_days"]):
        raise HTTPException(409, "请先核实待收纸品及计划到仓延误，再标为急单")
    return review


def apply_inspection_action(db, user, factory, action, state):
    from app.schemas.carton_procurement import CartonOrderDatesRequest, CartonOrderRushRequest
    from app.services import carton_procurement as core
    review = validate_inspection_action(action, state)
    if action.planned_arrival and action.planned_arrival != review["planned_arrival"]:
        core.update_order_dates(db, action.order_no, CartonOrderDatesRequest(
            factory_id=factory, expected_revision=action.expected_revision,
            due_date=action.planned_arrival, plan_date_manual=True, issue_to_supplier=True, reason="核对排期验货期"), user, commit=False)
    if action.mark_rush and not review["rush"]:
        core.set_order_rush(db, action.order_no, CartonOrderRushRequest(
            factory_id=factory, rush=True, reason="排期验货期调整，计划到仓晚于需到仓日"), user, commit=False)


def quiet_exception_ids(db, factory, exception=None):
    """Apply the same current decision to stored, still-open inspection questions."""
    from app.models.carton_procurement import CartonException
    from app.schemas.carton_procurement import CartonExceptionOut
    from app.services.carton_dashboard import SourceIndex
    from app.services.carton_procurement import schedule_order_marks
    from app.services.carton_schedule_decisions import decision_map
    from app.services.carton_schedule_read import schedule_read

    if factory not in CARTON_SITES:
        return set()
    query = select(CartonException).where(
        CartonException.factory_id == factory, CartonException.source_type == "WEEKLY_SCHEDULE",
        CartonException.category == "SCHEDULE_DATE_MISMATCH", CartonException.title == PLACED_DATE_EXCEPTION_TITLE,
        CartonException.status.in_(("OPEN", "IN_PROGRESS")))
    if exception is not None:
        query = query.where(CartonException.id == exception.id)
    records = list(db.scalars(query))
    if not records:
        return set()
    grouped = defaultdict(list)
    for record in records:
        grouped[record.source_id].append(record)
    quiet = set()
    with schedule_read(db, factory) as read:
        states = decision_map(read, schedule_order_marks(db, factory))
        for batch_id, records in grouped.items():
            batch = read.batch(batch_id)
            if not batch or batch.status == "REJECTED":
                continue
            index = SourceIndex(read.projection(batch).get("rows", []))
            for record in records:
                row = index.find(CartonExceptionOut.model_validate(record).model_dump())
                state = states.get((row or {}).get("schedule_identity"))
                if state and (not state["changes"] or state["change_batch_id"] != batch_id):
                    quiet.add(record.id)
    return quiet
