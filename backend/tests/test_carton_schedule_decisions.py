"""Placement, import and review semantics exercised through the warehouse API."""
import pytest

from test_carton_item_schedule import _prepare_schedule_customer, source_row
from test_carton_procurement_api import _order_payload, _submit_order
from test_carton_schedule_demand_review import upload, source
from test_molding_sample_api import make_client, login_as


def test_draft_then_placement_then_repeated_new_demand_and_review(monkeypatch):
    with make_client(monkeypatch) as client:
        _prepare_schedule_customer(client)
        login_as(client, "admin")
        row = source_row(contract="WS-CLARITY-1", qty=360)
        first = upload(client, "first.xlsx", [row])
        request = dict(_order_payload(), contract_no=row[1], item_no=row[5], customer_po=row[3],
                       product_order_quantity=396, customer_due_date="2026-09-17", schedule_source=source(first))
        created = client.post("/api/carton-procurement/orders", json=request)
        assert created.status_code == 201, created.text
        row[7] = 372
        draft = upload(client, "before-confirmation.xlsx", [row])
        placed = _submit_order(client, created.json())
        key = draft["parse_summary"]["rows"][0]["schedule_identity"]
        factory = {"factory_id": "huaxing"}

        def decision():
            result = client.get("/api/carton-procurement/schedule-order-marks", params=factory)
            assert result.status_code == 200, result.text
            return result.json()[key]["decision"]

        def labels():
            result = client.post("/api/carton-unified-orders/schedule-differences",
                                 json=dict(factory, order_ids=[placed["id"]], responsibility_scope="ALL"))
            assert result.status_code == 200, result.text
            return result.json()

        def filtered():
            result = client.get("/api/carton-unified-orders", params=dict(factory, responsibility_scope="ALL",
                                schedule_difference=1, search=row[1], limit=1))
            assert result.status_code == 200, result.text
            assert result.json()["total"] == 1
            return result.json()["items"][0]["schedule_difference"]

        assert decision()["changes"] == []
        assert labels()[placed["id"]] == filtered() == "与排期有差异（下单已确认）"
        row[7] = 408
        changed = upload(client, "first-change.xlsx", [row])
        row[6] = "same demand in a later source"
        duplicate = upload(client, "same-demand.xlsx", [row])
        assert decision()["changes"] == ["数量"]
        assert decision()["change_batch_id"] == changed["id"]
        assert labels()[placed["id"]] == filtered() == "排期有新变动待核"
        assert client.post("/api/carton-procurement/schedule-change-review",
                           json=dict(factory, **source(changed))).status_code == 409
        done = client.post("/api/carton-procurement/schedule-change-review", json=dict(factory, **source(duplicate)))
        assert done.status_code == 200, done.text
        assert decision()["changes"] == []
        assert labels()[placed["id"]] == filtered() == "与排期有差异（下单已确认）"
        row[0] = ""
        upload(client, "cancelled.xlsx", [["取消单"], row])
        assert decision()["changes"] == ["退单"]
        assert labels()[placed["id"]] == "排期有新变动待核"


def test_frozen_evidence_date_and_quantity_boundaries():
    from app.services.carton_schedule_decisions import changes, row_dates
    before = dict(quantity="360", carton_rule="12", customer_due_date="2026-12-25", inspection_window="TBD")
    assert not changes(before, dict(before, inspection_window=""), manual=True)
    assert not changes(before, dict(before, inspection_window="2026-12-19"), manual=True)
    assert changes(before, dict(before, customer_due_date="2026-12-20"), manual=True) == ["客户交期"]
    assert row_dates({"source_inspection_window": "2026-02-31 至 2026-03-02"}, "inspection_window") == ["2026-03-02"]


@pytest.mark.parametrize("legacy_event, legacy_first_match", [(False, False), (True, False), (True, True)])
def test_placed_purchase_without_po_first_matches_on_a_later_import_and_keeps_its_change_notice(monkeypatch, tmp_path, legacy_event, legacy_first_match):
    from test_carton_schedule_quantity_matching_acceptance import isolated_client, manual_order, import_schedule, row

    with isolated_client(monkeypatch, tmp_path) as client:
        order = manual_order(client)
        import_schedule(client, [row(quantity=352)], "before-placement.xlsx")
        placed = _submit_order(client, order)
        if legacy_event:
            import json
            from sqlalchemy import select
            from app.db import SessionLocal
            from app.models.carton_procurement import CartonAuditEvent
            with SessionLocal() as db:
                event = db.scalars(select(CartonAuditEvent).where(CartonAuditEvent.entity_id == placed["id"],
                    CartonAuditEvent.event_type == "ORDER_SUBMITTED_SUPPLIER")).one()
                previous = json.loads(event.detail_json)
                assert previous.pop("schedule_snapshots") == []
                event.detail_json = json.dumps(previous)
                db.commit()
        first_match = import_schedule(client, [row(quantity=360)], "first-exact-match.xlsx")
        key = first_match["parse_summary"]["rows"][0]["schedule_identity"]
        factory = {"factory_id": "huaxing"}

        def decision():
            response = client.get("/api/carton-procurement/schedule-order-marks", params=factory)
            assert response.status_code == 200, response.text
            return response.json()[key]["decision"]

        assert decision()["confirmed"] and decision()["changes"] == []
        if legacy_first_match:
            # A pre-cutover import stored its actual order and status in the
            # immutable row, before the dedicated first-link event existed.
            with SessionLocal() as db:
                event = db.scalars(select(CartonAuditEvent).where(CartonAuditEvent.entity_id == placed["id"],
                    CartonAuditEvent.event_type == "SCHEDULE_ORDER_ANCHORED")).one()
                db.delete(event)
                db.commit()
        amended = import_schedule(client, [row(quantity=408)], "supplier-quantity-change.xlsx")
        assert decision()["order_id"] == placed["id"] and decision()["changes"] == ["数量"]
        query = dict(factory, responsibility_scope="ALL", order_ids=[placed["id"]])
        labels = client.post("/api/carton-unified-orders/schedule-differences", json=query)
        assert labels.status_code == 200 and labels.json() == {placed["id"]: "排期有新变动待核"}
        reviewed = client.post("/api/carton-procurement/schedule-change-review", json=dict(factory, **source(amended)))
        assert reviewed.status_code == 200, reviewed.text
        assert decision()["changes"] == []
        assert client.post("/api/carton-unified-orders/schedule-differences", json=query).json() == {
            placed["id"]: "与排期有差异（下单已确认）"}


def test_first_manual_mark_in_withdrawn_batch_preserves_action_and_later_unmark(monkeypatch):
    from test_carton_schedule_coverage_integrated import undo
    from test_carton_schedule_demand_review import mark_payload
    with make_client(monkeypatch) as client:
        _prepare_schedule_customer(client)
        login_as(client, "admin")
        data = source_row(contract="WS-WITHDRAWN-MARK", qty=360)
        original = upload(client, "original-360.xlsx", [data])
        key = original["parse_summary"]["rows"][0]["schedule_identity"]
        url = "/api/carton-procurement/schedule-order-marks"

        def state():
            response = client.get(url, params={"factory_id": "huaxing"})
            assert response.status_code == 200, response.text
            return response.json()[key]

        data[7] = 720
        withdrawn = upload(client, "withdrawn-720.xlsx", [data])
        assert client.post(url, json=mark_payload(withdrawn)).status_code == 200
        undo(client, withdrawn)
        restored = state()
        assert restored["marked"] and restored["demand_snapshot"]["quantity"] == "720"
        assert restored["decision"]["changes"] == [] and restored["decision"]["previous_quantity"] == "360"
        assert not restored["decision"]["confirmed"]

        data[7] = 408
        later = upload(client, "new-408.xlsx", [data])
        assert state()["decision"]["changes"] == ["数量"]
        assert client.post(url, json=mark_payload(later, marked=False)).status_code == 200
        undo(client, later)
        assert not state()["marked"] and "decision" not in state()


def test_reconstructing_withdrawn_mark_does_not_cross_duplicate_business_identity(monkeypatch):
    from test_carton_schedule_coverage_integrated import undo
    from test_carton_schedule_demand_review import mark_payload
    with make_client(monkeypatch) as client:
        _prepare_schedule_customer(client)
        login_as(client, "admin")

        def version(name, *quantities):
            rows = [source_row(contract="WS-DUPLICATE-BASIS", qty=q) for q in quantities]
            return upload(client, name + ".xlsx", rows)

        key = version("older", 300)["parse_summary"]["rows"][0]["schedule_identity"]
        repeated = version("ambiguous", 360, 408)
        assert all(row["schedule_identity_duplicate"] for row in repeated["parse_summary"]["rows"])
        bridge = version("bridge", 700)
        acknowledged = version("acknowledged", 720)
        url = "/api/carton-procurement/schedule-order-marks"
        assert client.post(url, json=mark_payload(acknowledged)).status_code == 200

        def mark():
            response = client.get(url, params={"factory_id": "huaxing"})
            assert response.status_code == 200, response.text
            return response.json()[key]

        undo(client, acknowledged)
        undo(client, bridge)
        assert mark()["effective_snapshot"] is None
        version("unique-again", 408)
        state = mark()
        assert state["marked"] and state["demand_snapshot"]["quantity"] == "720"
        assert state["decision"]["changes"] == [] and state["decision"]["previous_quantity"] == "408"
        version("subsequent-change", 480)
        assert mark()["decision"]["changes"] == ["数量"]



def test_already_cancelled_purchase_still_requires_weekly_cancellation_acknowledgement(monkeypatch):
    with make_client(monkeypatch) as client:
        _prepare_schedule_customer(client)
        login_as(client, "admin")
        row = source_row(contract="WS-CANCEL-AFTER-PO", qty=360)
        original = upload(client, "initial.xlsx", [row])
        data = dict(_order_payload(), contract_no=row[1], item_no=row[5], customer_po=row[3],
                    product_order_quantity=360, customer_due_date="2026-09-17", schedule_source=source(original))
        created = client.post("/api/carton-procurement/orders", json=data)
        assert created.status_code == 201, created.text
        placed = _submit_order(client, created.json())
        factory = {"factory_id": "huaxing"}
        cancel_po = client.post(f"/api/carton-procurement/orders/{placed['order_no']}/cancel",
            json=dict(factory, expected_revision=placed["revision"], reason="客户正式通知取消该合同"))
        assert cancel_po.status_code == 200, cancel_po.text
        row[0] = "备料单"
        row[7] = 0
        latest = upload(client, "cancelled.xlsx", [["取消单"], row])

        def summary():
            response = client.get("/api/carton-procurement/schedule-summary", params=factory)
            assert response.status_code == 200, response.text
            return response.json()["items"][0]

        before = summary()
        assert (before["queue"], before["label"], before["can_review"], before["can_order"]) == (
            "ATTENTION", "退单待核对", True, False)
        assert before["batch_id"] == latest["id"]
        body = dict(factory, **{key: before[key] for key in ("batch_id", "source_sheet", "source_row")},
                    expected_fingerprint=before["review_fingerprint"])
        for _ in range(2):
            done = client.post("/api/carton-procurement/schedule-change-review", json=body)
            assert done.status_code == 200, done.text
        after = summary()
        assert (after["queue"], after["label"], after["can_order"]) == ("ORDERED", "退单历史", False)
