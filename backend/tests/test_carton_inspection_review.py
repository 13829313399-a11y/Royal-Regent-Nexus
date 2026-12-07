"""Date-only changes on placed Huakang A purchases, through the normal warehouse endpoints."""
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
        history_url = order_url + "/schedule-changes"
        history = ok(client.get(history_url, params=FACTORY))["items"]
        assert [(e["batch_id"], e["changes"][0]["before"], e["changes"][0]["after"]) for e in history] == [
            (earlier["id"], "2026-09-12", "2026-09-05"), (later["id"], "2026-09-10", "2026-09-12")]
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
        ok(client.post(review_url, json=dict(request, inspection_action=action)))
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
