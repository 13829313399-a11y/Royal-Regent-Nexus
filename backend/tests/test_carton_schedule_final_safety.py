"""Exercise final schedule guards and review through the application API."""
from copy import deepcopy

import pytest

from test_carton_procurement_api import _submit_order
from test_carton_schedule_batch import BASE, URL, isolated, orders, setup
from test_carton_schedule_coverage_integrated import mark, order_body, row, source, upload
from test_molding_sample_api import make_client


def isolated_client(monkeypatch, tmp_path):
    client = make_client(monkeypatch)
    from app.services import carton_file_jobs

    monkeypatch.setattr(carton_file_jobs, "LOCK_ROOT", tmp_path)
    return client


def summary(client):
    response = client.get(BASE + "/schedule-summary", params={"factory_id": "huaxing"})
    assert response.status_code == 200, response.text
    return response.json()["items"]


def test_new_nontrackable_row_holds_all_purchase_and_mark_routes(monkeypatch, tmp_path):
    with isolated_client(monkeypatch, tmp_path) as client:
        first, bulk = setup(client, monkeypatch)
        changed = row("53607", quantity=4843, due="2026-12-01")
        changed[0] = "备料单"
        changed[5] = "57520"
        upload(client, "needs-review.xlsx", [changed])
        ordinary = order_body(first, "53607")
        ordinary.update(order_date="2026-11-04", due_date="2026-11-20",
                        lines=[{**bulk["lines"][0], "usage_quantity": "6"}])
        response = client.post(BASE + "/orders", json=ordinary)
        assert response.status_code == 409 and "暂不能下单或标记" in response.json()["detail"]
        response = client.post(URL, json=bulk)
        assert response.status_code == 409 and "暂不能下单或标记" in response.json()["detail"]
        mark(client, first, "53607", expected=409)
        marks = client.post(BASE + "/schedule-order-marks/bulk", json={
            "factory_id": "huaxing", "marked": True, "rows": bulk["sources"],
        })
        assert marks.status_code == 409 and "暂不能下单或标记" in marks.json()["detail"]
        assert not orders(client)
        mark(client, first, "53608")

        corrected = deepcopy(changed)
        corrected[0] = "正单"
        corrected[8] = 6
        current = upload(client, "corrected.xlsx", [corrected])
        mark(client, current, "53607")
        assert not orders(client)


@pytest.mark.parametrize("manual", [True, False])
def test_lost_date_can_be_reviewed_without_rewriting_purchase(monkeypatch, tmp_path, manual):
    with isolated_client(monkeypatch, tmp_path) as client:
        first, bulk = setup(client, monkeypatch)
        if manual:
            mark(client, first, "53607")
        else:
            ordinary = order_body(first, "53607")
            ordinary.update(order_date="2026-11-04", due_date="2026-11-20",
                            lines=[{**bulk["lines"][0], "usage_quantity": "6"}])
            response = client.post(BASE + "/orders", json=ordinary)
            assert response.status_code == 201, response.text
            _submit_order(client, response.json())
        before = orders(client)
        changed = row("53607", quantity=4843, due="下月中")
        changed[5], changed[8] = "57520", 6
        latest = upload(client, "date-lost.xlsx", [changed])
        item = next(item for item in summary(client) if item["contract_no"] == "53607")
        assert item["date_lost"] and item["can_review"] and not item["can_order"]
        assert {"field": "客户交期", "before": "2026-12-01", "after": "下月中"} in item["changes"]
        if manual:
            assert item["review_fingerprint"]
        reviewed = client.post(BASE + "/schedule-change-review", json={
            "factory_id": "huaxing", **source(latest, "53607"),
            **({"expected_fingerprint": item["review_fingerprint"]} if manual else {}),
        })
        assert reviewed.status_code == 200, reviewed.text
        current = next(item for item in summary(client) if item["contract_no"] == "53607")
        assert current["queue"] == "ORDERED" and not current["date_lost"]
        assert orders(client) == before


@pytest.mark.parametrize("bound", [True, False])
def test_legacy_order_cannot_bypass_newer_hold(monkeypatch, tmp_path, bound):
    with isolated_client(monkeypatch, tmp_path) as client:
        first, bulk = setup(client, monkeypatch)
        changed = row("53607", quantity=4843, due="2026-12-01")
        changed[0] = "备料单"
        changed[5] = "57520"
        latest = upload(client, "needs-review-legacy.xlsx", [changed])
        import json

        from app.db import SessionLocal
        from app.models.carton_procurement import CartonImportBatch
        from app.services.carton_schedule_tracking import identity

        with SessionLocal() as db:
            old_batch = db.get(CartonImportBatch, first["id"])
            data = json.loads(old_batch.parse_summary_json)
            previous = next(item for item in data["rows"] if item["contract_no"] == "53607")
            previous.pop("schedule_customer_code")
            previous["schedule_identity"] = identity(previous)
            old_batch.parse_summary_json = json.dumps(data)
            if not bound:
                # Preserve both newest rows in the legacy import. A tracked row
                # identical to the older one cannot hide its untracked duplicate.
                latest_batch = db.get(CartonImportBatch, latest["id"])
                mixed = json.loads(latest_batch.parse_summary_json)
                preparation = mixed["rows"][0]
                preparation.pop("schedule_customer_code")
                preparation["schedule_identity"] = identity(preparation)
                mixed["rows"].append(dict(previous, source_row=preparation["source_row"] + 1))
                latest_batch.parse_summary_json = json.dumps(mixed)
            db.commit()

        ordinary = order_body(first, "53607")
        ordinary.update(order_date="2026-11-04", due_date="2026-11-20",
                        lines=[{**bulk["lines"][0], "usage_quantity": "6"}])
        response = client.post(BASE + "/orders", json=ordinary)
        assert response.status_code == 409, response.text
        expected = "待核实的新版" if bound else "最新排期"
        assert expected in response.json()["detail"]
        mark(client, first, "53607", expected=409)
        assert not orders(client)
