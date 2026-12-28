"""Placement, import and review semantics exercised through the warehouse API."""
import pytest

from test_carton_item_schedule import _prepare_schedule_customer, source_row
from test_carton_procurement_api import _order_payload, _submit_order
from test_carton_schedule_demand_review import upload, source
from test_molding_sample_api import make_client, login_as


def test_huakang_a_summary_and_detail_agree_through_restored_dates_and_retry(monkeypatch, tmp_path):
    from test_carton_item_schedule import workbook
    from test_carton_schedule_quantity_matching_acceptance import isolated_client

    root = "/api/carton-procurement"
    factory = {"factory_id": "huakang-a"}

    def ok(response):
        assert response.is_success, response.text
        return response.json()

    with isolated_client(monkeypatch, tmp_path) as client:
        login_as(client, "admin")
        ok(client.post(root + "/customers", json=dict(factory, customer_code="DICKIE", customer_name="Dickie")))
        rows = [source_row(contract=f"COMPARE-{n}", qty=q) for n, q in [(7, 2272), (8, 3228), (9, 360)]]
        for i, row in enumerate(rows):
            row[3] = f"PO-{i}"
            row[10] = ["2027-02-16", "2027-02-28", "2027-02-18"][i]

        def send_schedule(label, inspection):
            for row in rows:
                row[6] = label
                row[9] = inspection
            return ok(client.post(root + "/weekly-imports", params=factory, data={"customer_code": "DICKIE"},
                                  files={"file": (label + ".xlsx", workbook(rows))}))

        def summary():
            result = ok(client.get(root + "/schedule-summary", params=factory))
            assert result["counts"]["ALL"] == 3
            return {r["contract_no"]: r for r in result["items"]}

        send_schedule("first", "2027-02-09")
        send_schedule("gap", None)
        restored = send_schedule("restored", "2027-02-09")
        ids = []
        for i, row in enumerate(rows):
            payload = dict(_order_payload(), **factory, contract_no=row[1], item_no=row[5], customer_po=row[3],
                           product_order_quantity=row[7], request_id=f"schedule-compare-hka-{i}",
                           customer_due_date=["2027-01-21", "2027-01-29", row[10]][i], due_date="2027-01-15",
                           schedule_source=dict(batch_id=restored["id"], source_sheet="子弹枪ITEM表", source_row=4+i))
            ids.append(ok(client.post(root + "/orders", json=payload))["id"])

        def details():
            return ok(client.post("/api/carton-unified-orders/schedule-differences",
                                  json=dict(factory, order_ids=ids, responsibility_scope="ALL", include_details=True)))

        send_schedule("same", "2027-02-09")
        items, result = summary(), details()
        for n, delta in [(7, -26), (8, -30)]:
            item = items[f"COMPARE-{n}"]
            assert item["label"] == "与排期有差异" and not item["after_order_change"]
            assert not item["supplier_send_candidate"] and not item["changes"]
            field, = result[ids[n-7]]["groups"][0]["fields"]
            assert field["delta"] == delta and field["timing"] == ["at_creation"]
        assert ids[2] not in result and items["COMPARE-9"]["supplier_send_candidate"]
        send_schedule("earlier", "2027-02-04")
        send_schedule("retry", "2027-02-04")
        items, result = summary(), details()
        assert items["COMPARE-9"]["after_order_change"] and not items["COMPARE-9"]["supplier_send_candidate"]
        assert result[ids[2]]["groups"][0]["changes"] == ["验货日期"]
        assert result[ids[0]]["groups"][0]["changes"] == ["验货日期"]
        assert result[ids[0]]["groups"][0]["fields"][0]["timing"] == ["at_creation"]


def test_draft_then_placement_then_repeated_new_demand_and_review(monkeypatch):
    with make_client(monkeypatch) as client:
        _prepare_schedule_customer(client)
        login_as(client, "admin")
        row = source_row(contract="WS-CLARITY-1", qty=360)
        first = upload(client, "first.xlsx", [row])
        request = dict(_order_payload(), contract_no=row[1], item_no=row[5], customer_po=row[3],
                       request_id="quantity-test-0001", product_order_quantity=396,
                       customer_due_date="2026-09-17", schedule_source=source(first))
        created = client.post("/api/carton-procurement/orders", json=request)
        assert created.status_code == 201, created.text
        def details():
            response = client.post("/api/carton-unified-orders/schedule-differences", json=dict(
                factory_id="huaxing", order_ids=[created.json()["id"]], responsibility_scope="ALL", include_details=True))
            assert response.status_code == 200, response.text
            return response.json()[created.json()["id"]]["groups"][0]

        initial = details()
        assert initial["fields"][0]["timing"] == ["at_creation"]
        assert float(initial["fields"][0]["delta"]) == 36
        assert len(initial["fields"]) == 1
        row[7] = 372
        draft = upload(client, "before-confirmation.xlsx", [row])
        path = "/api/carton-procurement/orders/" + created.json()["order_no"]
        attempt = client.post(path + "/submit-supplier", json=dict(
            factory_id="huaxing", expected_revision=created.json()["revision"]))
        assert attempt.status_code == 409 and "草稿" in attempt.text
        # On review, the buyer intentionally keeps 396 rather than the updated demand of 372.
        edit = {k: v for k, v in request.items() if k not in ("status", "schedule_source", "request_id")}
        edit.update(expected_revision=created.json()["revision"], reason="核对排期数量变化",
                    note="已核对排期 372，保留采购 396")
        saved = client.patch(path, json=edit)
        assert saved.status_code == 200, saved.text
        assert float(saved.json()["product_order_quantity"]) == 396
        placed = _submit_order(client, saved.json())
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
        revised = details()
        assert revised["changes"] == ["数量"]
        assert revised["fields"][0]["timing"] == ["at_creation", "schedule_changed"]
        assert float(revised["fields"][0]["delta"]) == -12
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


def test_detail_compares_customer_due_not_planned_or_inspection_date(monkeypatch):
    from datetime import datetime
    with make_client(monkeypatch) as client:
        _prepare_schedule_customer(client)
        login_as(client, "admin")
        row = source_row(contract="DATE-COMPARE", qty=2272)
        row[9:11] = [datetime(2027, 2, 9), datetime(2027, 2, 16)]
        first = upload(client, "delivery.xlsx", [row])
        request = dict(_order_payload(), contract_no=row[1], item_no=row[5], customer_po=row[3],
                       request_id="delivery-test-0001", product_order_quantity=2272, customer_due_date="2027-01-21", due_date="2027-01-15",
                       schedule_source=source(first))
        created = client.post("/api/carton-procurement/orders", json=request)
        assert created.status_code == 201, created.text
        identifier = created.json()["id"]
        url = "/api/carton-unified-orders/schedule-differences"
        query = dict(factory_id="huaxing", order_ids=[identifier], responsibility_scope="ALL", include_details=True)
        def fields():
            return client.post(url, json=query).json()[identifier]["groups"][0]["fields"]
        assert fields() == [dict(field="customer_due_date", schedule="2027-02-16", order="2027-01-21",
                                 delta=-26, timing=["at_creation"])]
        assert client.post(url, json=dict(query, factory_id="huakang-a")).json() == {}
        row[6] = "unchanged date"
        upload(client, "repeat.xlsx", [row])
        assert fields()[0]["timing"] == ["at_creation"]
        row[9:11] = [datetime(2027, 1, 6), datetime(2027, 1, 16)]
        upload(client, "earlier.xlsx", [row])
        assert fields()[0]["delta"] == 5
        assert fields()[0]["timing"] == ["at_creation", "schedule_changed"]


def test_detail_requires_a_provable_original_source_and_keeps_both_causes():
    from decimal import Decimal
    from types import SimpleNamespace
    from app.services.carton_schedule_decisions import purchase_identity
    from app.services.carton_schedule_comparison import comparison
    original = dict(id="A", customer_code="C", contract_no="CT", item_no="X", customer_po="PO",
                    product_order_quantity="100", customer_due_date="2027-01-21")
    order = SimpleNamespace(product_order_quantity=Decimal("105"), customer_due_date="2027-01-21")
    row = dict(original, schedule_customer_code="C", quantity=100, source_reference="SO-1")
    latest = dict(row, quantity=110, customer_due_date="2027-02-16 / 2027-02-18")
    batch = SimpleNamespace(created_at="2026-12-26")
    data = SimpleNamespace(history={"one": [(batch, 3, latest), (batch, 1, row)],
                                    "two": [(batch, 1, dict(row, source_reference="SO-2"))]},
                           source_claims={purchase_identity(original): {"one", "two"}}, links_at={})
    def fields():
        return comparison(order, data, "one", (2, original), None)["fields"]
    assert fields()[0]["timing"] == []
    data.links_at["one", "A"] = 2
    qty, due = fields()
    assert qty["timing"] == ["schedule_changed", "order_changed"]
    assert qty["delta"] == "-5"
    assert due["delta"] is None and due["timing"] == []
    latest["customer_due_date"] = "2027-02-16"
    assert fields()[1]["timing"] == ["schedule_changed"]
    latest["source_customer_due_date"] = "2027-01-21"
    assert len(fields()) == 1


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
