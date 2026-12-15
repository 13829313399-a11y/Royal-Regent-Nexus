"""Date-only changes on placed Huakang A purchases, through the normal warehouse endpoints."""
import pytest

from test_carton_item_schedule import source_row, workbook
from test_carton_procurement_api import _order_payload
from test_carton_schedule_quantity_matching_acceptance import isolated_client

ROOT = "/api/carton-procurement"
FACTORY = {"factory_id": "huakang-a"}


def ok(response):
    assert response.is_success, response.text
    return response.json()


def test_huakang_inspection_history_and_reminders(monkeypatch, tmp_path):
    with isolated_client(monkeypatch, tmp_path) as client:
        from test_molding_sample_api import login_as
        login_as(client, "admin")
        ok(client.post(f"{ROOT}/customers", json=dict(FACTORY, customer_code="DICKIE", customer_name="Dickie")))
        row = source_row(contract="R-INSPECT", qty=360)

        def upload(label, inspection):
            row[9] = inspection
            row[6] = label
            return ok(client.post(f"{ROOT}/weekly-imports", params=FACTORY, data={"customer_code": "DICKIE"},
                                  files={"file": (label + ".xlsx", workbook([row]))}))

        base = upload("base", "2026-09-10")
        schedule_source = dict(batch_id=base["id"], source_sheet="子弹枪ITEM表", source_row=4)
        doc = dict(_order_payload(), **FACTORY, contract_no=row[1], item_no=row[5], customer_po=row[3],
                   product_order_quantity=360, due_date="2026-09-08", plan_date_manual=True,
                   schedule_source=schedule_source)
        order = ok(client.post(f"{ROOT}/orders", json=doc))
        order_url = f"{ROOT}/orders/{order['order_no']}"
        placed = ok(client.post(order_url + "/submit-supplier", json=dict(FACTORY, expected_revision=order["revision"])))
        key = base["parse_summary"]["rows"][0]["schedule_identity"]

        def decision():
            return ok(client.get(f"{ROOT}/schedule-order-marks", params=FACTORY))[key]["decision"]

        from app.db import SessionLocal
        from app.models.carton_procurement import CartonPurchaseOrderIssue, CartonException, CartonOrder
        from sqlalchemy import select
        import json

        def issued_documents():
            with SessionLocal() as db:
                return [(d.document_type, d.snapshot_json) for d in db.scalars(select(CartonPurchaseOrderIssue)
                        .where(CartonPurchaseOrderIssue.order_id == order["id"]).order_by(CartonPurchaseOrderIssue.issue_sequence))]

        initial = issued_documents()
        assert len(initial) == 1 and initial[0][0] == "INITIAL"
        later = upload("later", "2026-09-12")
        assert decision()["changes"] == []
        earlier = upload("earlier", "2026-09-05")
        repeated = upload("repeated", "2026-09-05")
        review = decision()["inspection_review"]
        assert review["direction"] == "EARLIER" and review["previous_inspection"] == "2026-09-12"
        assert review["planned_arrival"] == "2026-09-08" and review["late_days"] > 0
        assert {ln["unit"] for ln in review["remaining_lines"]} == {"张", "个"}
        summary = ok(client.get(f"{ROOT}/schedule-summary", params=dict(FACTORY, search="R-INSPECT")))
        [current] = summary["items"]
        assert summary["counts"]["ATTENTION"] == 1 and summary["counts"]["ALL"] == 1
        assert current["batch_id"] == repeated["id"] and current["schedule_identity"] == key
        assert current["can_review"] and not current["can_order"]
        assert current["review_decision"]["inspection_review"] == review
        assert current["review_decision"]["review_fingerprint"] == decision()["review_fingerprint"]
        history_url = order_url + "/schedule-changes"
        history = ok(client.get(history_url, params=FACTORY))["items"]
        assert [(e["batch_id"], e["changes"][0]["before"], e["changes"][0]["after"]) for e in history if e["changes"]] == [
            (earlier["id"], "2026-09-12", "2026-09-05"), (later["id"], "2026-09-10", "2026-09-12")]
        assert [(e["batch_id"], e["source_sheet"], e["source_row"]) for e in history if not e["changes"]] == [
            (base["id"], schedule_source["source_sheet"], schedule_source["source_row"])]
        assert client.get(history_url, params={"factory_id": "huaxing"}).status_code == 404
        request = dict(FACTORY, **dict(schedule_source, batch_id=repeated["id"]))
        action = dict(order_no=order["order_no"], expected_revision=placed["revision"], mark_rush=True, expected_fingerprint=review["fingerprint"],
                      planned_arrival="2026-09-02")
        review_url = f"{ROOT}/schedule-change-review"
        request_legacy = client.post(review_url, json=request)
        assert request_legacy.status_code == 409 and "确认已核对" in request_legacy.text
        with SessionLocal() as db:
            derived = db.scalars(select(CartonException).where(
                CartonException.source_id == earlier["id"],
                CartonException.title == "下单后业务排期交期或装箱变更")).one()
            source_id = derived.id
            clone = {c.name: getattr(derived, c.name) for c in CartonException.__table__.columns}
            db.add(CartonException(**dict(clone, id="independent", exception_no="SHIP-X",
                title="业务走货期与纸箱订单客户交期不一致")))
            db.commit()

        change_exception = dict(FACTORY, status="RESOLVED", expected_revision=1, resolution_note="已核实走货期")
        single = client.patch(f"{ROOT}/exceptions/{source_id}", json=change_exception)
        assert single.status_code == 409 and "确认已核对" in single.text
        mixed = dict(change_exception, items=[{"id": i, "expected_revision": 1} for i in ("independent", source_id)])
        bulk = client.post(f"{ROOT}/exceptions/bulk-update", json=mixed)
        assert bulk.status_code == 409 and "确认已核对" in bulk.text
        with SessionLocal() as db:
            for ex_id in (source_id, "independent"):
                ex = db.get(CartonException, ex_id)
                assert (ex.status, ex.revision) == ("OPEN", 1)
        ok(client.patch(f"{ROOT}/exceptions/independent", json=change_exception))
        assert decision()["inspection_review"] == review and issued_documents() == initial
        assert client.post(review_url, json=dict(request, inspection_action=dict(action, expected_revision=99))).status_code == 409
        assert client.post(review_url, json=dict(request, inspection_action=dict(action, expected_fingerprint="0" * 64))).status_code == 409
        assert decision()["changes"] == ["验货日期"]

        # A failure after the date edit must roll back both the supplier revision
        # and the review; the same pending source can then be retried.
        from fastapi import HTTPException
        from app.services import carton_procurement
        def reject_rush(*args, **kwargs):
            raise HTTPException(409, "模拟办理中冲突")
        with monkeypatch.context() as patch:
            patch.setattr(carton_procurement, "set_order_rush", reject_rush)
            assert client.post(review_url, json=dict(request, inspection_action=action)).status_code == 409
        assert decision()["inspection_review"] == review
        bulk_review = dict(batch_id=current["batch_id"], source_sheet=current["source_sheet"], source_row=current["source_row"],
                           expected_fingerprint=current["review_decision"]["review_fingerprint"], inspection_action=action)
        assert ok(client.post(review_url + "/bulk", json=dict(FACTORY, rows=[bulk_review])))["reviewed_count"] == 1
        [resolved] = ok(client.get(f"{ROOT}/schedule-summary", params=dict(FACTORY, search="R-INSPECT")))["items"]
        assert resolved["batch_id"] == repeated["id"] and not resolved["can_review"] and resolved["queue"] == "ORDERED"
        assert decision()["changes"] == [] and ok(client.get(history_url, params=FACTORY))["items"] == history
        assert client.post(review_url, json=dict(request, inspection_action=action)).status_code == 409

        issued = issued_documents()
        assert [kind for kind, _ in issued] == ["INITIAL", "ADJUSTMENT"] and issued[0] == initial[0]
        assert json.loads(issued[0][1])["order"]["due_date"] == "2026-09-08"
        assert json.loads(issued[1][1])["order"]["due_date"] == "2026-09-02"
        # Explicit "keep plan" on the next advance records only the warehouse review.
        advance = upload("advance-again", "2026-09-04")
        keep_review = decision()["inspection_review"]
        keep = dict(order_no=order["order_no"], expected_revision=keep_review["order_revision"],
                    expected_fingerprint=keep_review["fingerprint"])
        ok(client.post(review_url, json=dict(request, batch_id=advance["id"], inspection_action=keep)))
        assert decision()["changes"] == [] and issued_documents() == issued
        with SessionLocal() as db:
            stored = db.get(CartonOrder, order["id"])
            assert stored.rush and stored.due_date == "2026-09-02"
            stored.status = "COMPLETED"
            db.commit()
        completed = upload("completed-date", "2026-09-03")
        assert decision()["changes"] == []
        # Date mismatch was also used for a separate, genuine discrepancy between
        # the order's customer due date and the schedule's shipping date.
        with SessionLocal() as db:
            original = db.scalars(select(CartonException).where(
                CartonException.source_id == earlier["id"],
                CartonException.title == "下单后业务排期交期或装箱变更")).one()
            clone = {c.name: getattr(original, c.name) for c in CartonException.__table__.columns}
            for kind, title in (("quiet", original.title), ("shipping", "业务走货期与纸箱订单客户交期不一致")):
                db.add(CartonException(**dict(clone, id=kind, exception_no=kind, title=title, source_id=completed["id"])))
            db.commit()
        exceptions = ok(client.get(f"{ROOT}/exceptions", params=dict(FACTORY, status_filter="OPEN")))
        visible = {ex["id"] for ex in exceptions["items"]}
        assert "shipping" in visible and "quiet" not in visible
        row[7] = 300
        upload("completed-quantity", "2026-09-03")
        assert "数量" in decision()["changes"]

        # Clearing an inspection date is evidence in history, not a new delivery deadline.
        row[7] = 300
        cleared = upload("inspection-cleared", "")
        history = ok(client.get(history_url, params=FACTORY))["items"]
        assert history[0]["batch_id"] == cleared["id"]
        assert history[0]["changes"] == [{"field": "验货日期", "before": "2026-09-03", "after": None}]



@pytest.mark.parametrize("factory_id", ["huakang-a", "huaxing"])
def test_summary_manual_mark_corrects_with_reason_then_revokes_only_current_source(monkeypatch, tmp_path, factory_id):
    factory = {"factory_id": factory_id}
    from test_molding_sample_api import login_as
    from app.models.carton_procurement import CartonAuditEvent
    from sqlalchemy import select
    import json

    with isolated_client(monkeypatch, tmp_path) as client:
        login_as(client, "admin")
        customers = ok(client.get(f"{ROOT}/customers", params=factory))["items"]
        if not any(customer["customer_code"] == "DICKIE" for customer in customers):
            ok(client.post(f"{ROOT}/customers", json=dict(factory, customer_code="DICKIE", customer_name="Dickie")))

        def upload(label, quantity):
            document = ok(client.post(f"{ROOT}/weekly-imports", params=factory, data={"customer_code": "DICKIE"},
                                      files={"file": (label + ".xlsx", workbook([source_row(contract="MANUAL", qty=quantity)]))}))
            return dict(batch_id=document["id"], source_sheet="子弹枪ITEM表", source_row=4)

        def current_row():
            [row] = ok(client.get(f"{ROOT}/schedule-summary", params=dict(factory, search="MANUAL")))["items"]
            return row

        endpoint = f"{ROOT}/schedule-order-marks/bulk"
        first = upload("original", 100)
        ok(client.post(endpoint, json=dict(factory, rows=[first], marked=True, reason="原采购记录")))
        current = upload("changed", 120)
        correction = current_row()
        assert correction["manual_ordered"] and correction["manual_mark_action"] == "CORRECT"
        assert correction["quantity"] == 120

        def original_row():
            batch = ok(client.get(f"{ROOT}/schedule-history/{first['batch_id']}", params=factory))
            return next(row for row in batch["parse_summary"]["rows"] if row.get("contract_no") == "MANUAL")

        def locate(point):
            return ok(client.get(f"{ROOT}/schedule-summary/location", params=dict(factory, **point)))

        def alerts():
            workspace = ok(client.get(f"{ROOT}/dashboard/workspace", params=dict(factory, search="MANUAL")))
            return [alert for alert in workspace["items"] if alert["contractNo"] == "MANUAL"]

        def assert_current(location, row):
            assert location["target"] == current
            listed = ok(client.get(f"{ROOT}/schedule-summary", params=dict(
                factory, queue=location["queue"], offset=location["offset"], expected_version=location["version"])))
            target = next(item for item in listed["items"] if all(item[k] == v for k, v in current.items()))
            for field in ("quantity", "queue", "can_order", "manual_mark_action", "review_fingerprint"):
                assert target[field] == row[field]

        assert original_row()["quantity"] == 100
        historical = locate(first)
        assert historical["status"] == "SUPERSEDED"
        assert_current(historical["location"], correction)
        reminder = next(alert for alert in alerts() if (alert["reminder"] or {}).get("state") == "CHANGE_REVIEW")
        reminder_point = dict(batch_id=reminder["batchId"], source_sheet=reminder["sourceRow"]["source_sheet"],
                              source_row=reminder["sourceRow"]["source_row"])
        assert_current(locate(reminder_point)["location"], correction)
        assert client.post(endpoint, json=dict(factory, rows=[first], marked=False)).status_code == 409
        ok(client.post(f"{ROOT}/schedule-change-review", json=dict(
            factory, **current, expected_fingerprint=correction["review_fingerprint"], reason="供应商已确认")))
        after = current_row()
        assert after["manual_ordered"] and after["manual_mark_action"] == "REVOKE"
        assert original_row()["quantity"] == 100
        assert_current(locate(first)["location"], after)
        assert_current(locate(reminder_point)["location"], after)
        assert not any((alert["reminder"] or {}).get("state") == "CHANGE_REVIEW" for alert in alerts())
        ok(client.post(endpoint, json=dict(factory, rows=[current], marked=False, reason="撤销原人工标记")))
        assert not current_row()["manual_ordered"]
        from app.db import SessionLocal
        with SessionLocal() as db:
            events = db.scalars(select(CartonAuditEvent).where(
                CartonAuditEvent.factory_id == factory_id,
                CartonAuditEvent.event_type.in_(("SCHEDULE_ORDER_MARK_CHANGED", "SCHEDULE_CHANGE_REVIEWED")),
            ).order_by(CartonAuditEvent.sequence)).all()
            assert [json.loads(event.detail_json).get("reason") for event in events] == [
                "原采购记录", "供应商已确认", "撤销原人工标记"]


@pytest.mark.parametrize("shop", ["huakang-a", "huaxing"])
def test_summary_projects_candidate_evidence_without_claiming_the_purchase(shop):
    from datetime import date
    from decimal import Decimal
    from app.services.carton_dashboard import Context
    from app.services.carton_schedule_summary import page
    from app.services.carton_schedule_tracking import identity
    from test_carton_schedule_summary import batch, effective, row

    source = row(1, match_status="AMBIGUOUS")
    source["schedule_identity"] = identity(source)
    schedule = effective(batch("needs-review", [source], factory=shop), factory=shop)
    order = dict(id="local", factory_id=shop, order_no="PO-A", customer_code="C1", status="CONFIRMED",
                 contract_no="CT-1", item_no="I-1", customer_po="PO", product_order_quantity=Decimal("100"),
                 customer_due_date=date(2027, 1, 20))
    other = dict(order, id="other-customer", customer_code="C2", order_no="PO-B")
    customer = dict(factory_id=shop, customer_code="C1", customer_name="客户", status="ACTIVE")
    mark = dict(matching_order_ids=[], ambiguous_order_ids=["local", "other-customer"])
    context = Context(shop, [order, other], [customer], {source["schedule_identity"]: mark}, {}, date(2026, 12, 7))
    response = page(schedule, context)
    [current] = response["items"]
    assert response["counts"]["ATTENTION"] == response["counts"]["ALL"] == 1
    assert not current["orders"] and not current["can_order"]
    assert [(candidate["order_no"], candidate["product_order_quantity"]) for candidate in current["candidate_orders"]] == [("PO-A", "100")]


def test_duplicate_source_excludes_unrelated_purchase_with_same_contract_and_item():
    from datetime import date
    from app.services.carton_dashboard import Context
    from app.services.carton_schedule_summary import page
    from test_carton_schedule_summary import batch, effective, row

    factory = "huakang-a"
    source = row(1, schedule_identity_duplicate=True, customer_po="P1", source_reference="S1")
    schedule = effective(batch("duplicate", [source, {**source, "source_row": 7}], factory=factory), factory=factory)
    order = dict(id="local", factory_id=factory, order_no="ORG", customer_code="C1", status="CONFIRMED",
                 contract_no="CT-1", item_no="I-1", customer_po="P1", product_order_quantity=100)
    unrelated = dict(order, id="other", order_no="OTHER", customer_po="P2")
    context = Context(factory, [order, unrelated], [], {}, {}, date(2026, 12, 7))
    items = page(schedule, context)["items"]
    assert items
    for current in items:
        assert [candidate["order_no"] for candidate in current["candidate_orders"]] == ["ORG"]


def test_inspection_timing_uses_real_remaining_lines_and_earliest_business_date():
    from types import SimpleNamespace
    from app.services.carton_schedule_inspection import InspectionContext

    context = InspectionContext(None, "huakang-a", {})
    order = SimpleNamespace(id="a", order_no="C1", customer_code="360", due_date="2026-12-12",
                            status="PARTIALLY_RECEIVED", revision=2, rush=False)
    context.lead_days = {"": 10}
    context.remaining = {order.id: [{"packaging_type": "外箱", "unit": "个", "remaining_quantity": "18"}]}

    def result(old, new, ship):
        current = {"inspection_window": new, "customer_due_date": ship}
        return context.review(order, {"inspection_window": old}, current, current)

    assert result("", "2027-01-01", "2027-01-08") is None
    overdue = result("", "2027-01-01", "2026-12-20")
    assert overdue["direction"] == "FILLED" and overdue["late_days"] == 2
    assert overdue["required_arrival"] == "2026-12-10"
    order.due_date = ""
    assert result("", "2027-01-01", "2026-12-20")["late_days"] is None
    order.due_date = "2026-12-01"
    assert result("2027-01-02", "2027-01-01", "2027-01-08")["late_days"] == 0
    context.remaining = {order.id: []}
    assert result("2027-01-02", "2027-01-01", "2026-12-20") is None
