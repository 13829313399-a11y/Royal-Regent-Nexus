"""Repeated unpublished-to-supplier changes must not invent an agreed baseline."""
from test_molding_sample_api import make_client, login_as
from test_carton_supplier_portal import setup_portal, supplier_login
from test_carton_special_requests import created, create_body, command, ok, BASE
import pytest
from uuid import uuid4


@pytest.fixture(autouse=True)
def isolated_database(monkeypatch, tmp_path):
    import test_molding_sample_api
    monkeypatch.setattr(test_molding_sample_api, "TEST_TMP_DIR", tmp_path)


def test_two_unaccepted_regular_and_special_changes_keep_truthful_readonly_history(monkeypatch):
    with make_client(monkeypatch) as client:
        regular = setup_portal(client)
        login_as(client, "admin")
        for _ in range(2):
            regular = ok(client.post(f"/api/carton-procurement/orders/{regular['order_no']}/append", json={
                "factory_id": "huaxing", "expected_revision": regular["revision"], "additional_quantity": 120,
                "reason": "连续追加尚未取得供应商同意", "issue_to_supplier": True}))
        from test_carton_order_kind import draft, BASE as ORDERS
        body = draft()
        body["lines"] = [dict(body["lines"][0], item_no="QA-LINE", required_quantity=100)]
        special = ok(client.post(ORDERS, json=body), 201)
        url = ORDERS + "/" + special["order_no"]
        special = ok(client.post(url + "/submit-supplier", json=dict(factory_id="huaxing", expected_revision=special["revision"])))
        for quantity in (110, 120):
            special = ok(client.post(url + "/append", json=dict(factory_id="huaxing",
                expected_revision=special["revision"], reason="连续样板调整尚未接单", issue_to_supplier=True,
                line_quantities=[dict(order_line_id=special["lines"][0]["id"], required_quantity=quantity)])))
        supplier_login(client)
        tasks = ok(client.get("/api/carton-supplier/changes", params={"factory_id": "huaxing"}))["items"]
        for kind, identifier in (("REGULAR", regular["id"]), ("SAMPLE", special["id"])):
            task = next(row for row in tasks if row["order_kind"] == kind and row["order_id"] == identifier)
            assert task["status"] == "PENDING"
            assert isinstance(task["publication_version"], int)
            if kind == "REGULAR":
                assert {key: task[key] for key in ("customer_name", "contract_no", "customer_po")} == {
                    key: regular[key] for key in ("customer_name", "contract_no", "customer_po")}
                assert task["item_nos"] == [regular["item_no"]]
            else:
                assert task["customer_name"] == special["customer_name"]
                assert task["item_nos"] == list(dict.fromkeys(line["item_no"] for line in special["lines"] if line["item_no"]))
                assert task["lines"][0]["before_material"]["unit"] == task["lines"][0]["unit"] == "个"
            history = task["publication_history"]
            assert len(history) == 3
            assert [row["superseded"] for row in history] == [True, True, False]
            assert all(row["status"] == "PENDING" for row in history)
            assert len({str(row["lines"][0]["quantity"]) for row in history}) == 3
            rejected = client.post("/api/carton-supplier/changes/respond", json={
                "factory_id": "huaxing", "source_kind": task["source_kind"], "source_id": history[0]["source_id"],
                "expected_revision": task["expected_revision"], "action": "ACCEPT", "promised_date": "2026-10-25",
                "request_id": uuid4().hex})
            assert rejected.status_code == 409, rejected.text
