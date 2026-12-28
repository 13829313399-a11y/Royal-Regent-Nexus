from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D
from uuid import uuid4

from test_molding_sample_api import make_client, login_as
from test_carton_procurement_api import _freeze_carton_time
from test_carton_transaction_guards_api import BASE, order, draft, confirm, ledger, outbound


def test_partial_workshop_returns_preserve_cost_position_and_original(monkeypatch, tmp_path):
    import test_molding_sample_api
    monkeypatch.setattr(test_molding_sample_api, "TEST_TMP_DIR", tmp_path)
    with make_client(monkeypatch) as client:
        login_as(client, "admin")
        _freeze_carton_time(monkeypatch)
        import test_carton_transaction_guards_api as fixtures
        payload = fixtures._order_payload()
        payload["lines"][0]["dimension_unit"] = "in"
        monkeypatch.setattr(fixtures, "_order_payload", lambda: payload)
        row = order(client)
        login_as(client, "admin")
        factory = {"factory_id": "huaxing"}
        loc = client.post(BASE + "/inventory/locations", json={**factory, "warehouse": "纸箱仓", "bin_code": "A1"}).json()
        login_as(client, "warehouse_keeper")
        moves = BASE + "/inventory/movements"

        def receive(qty, price):
            lines = [{"order_line_id": row["lines"][0]["id"], "delivered_quantity": qty, "received_quantity": qty,
                      "unit_price": str(price), "location_allocations": [{"location_id": loc["id"], "quantity": qty}]}]
            doc = draft(client, row, qty, lines=lines)
            assert doc.status_code == 201, doc.text
            result = confirm(client, doc.json())
            assert result.status_code == 200, result.text

        def history(**params):
            r = client.get(BASE + "/inventory/movement-history", params={**factory, **params})
            assert r.status_code == 200, r.text
            return r.json()["items"]

        def reverse(identifier):
            return client.post(f"{moves}/{identifier}/reverse", json={**factory, "reason": "模拟纠错"})

        receive(6, 2)
        issued = client.post(moves, json=outbound(row, 6, location_id=loc["id"], issue_kind="USAGE", reason="生产领用"))
        assert issued.status_code == 201, issued.text
        original = issued.json()
        assert D(history(limit=1)[0]["returnable_quantity"]) == 6
        target = f"{moves}/{original['id']}/workshop-return"
        body = {**factory, "request_id": uuid4().hex, "quantity": "2", "expected_remaining": "6", "reason": "多领退回"}
        assert client.post(target, json={**body, "factory_id": "huadeng"}).status_code == 403
        for bad in [{"quantity": 0}, {"quantity": "0.00001"}, {"reason": "  "}, {"unit_price": 99}]:
            assert client.post(target, json={**body, **bad}).status_code == 422
        assert client.post(target, json={**body, "quantity": 7}).status_code == 409
        receive(4, 5)
        with ThreadPoolExecutor(max_workers=2) as pool:
            posted = list(pool.map(lambda _: client.post(target, json=body), range(2)))
        assert [r.status_code for r in posted] == [201, 201], [r.text for r in posted]
        assert posted[0].json() == posted[1].json()
        returned = posted[0].json()
        assert D(returned["balance"]) == 6
        assert returned["source_id"] == original["id"] and returned["location"] == original["location"]
        assert returned["issue_kind"] == "USAGE" and not returned["return_date"]
        assert client.post(target, json={**body, "quantity": 1}).status_code == 409
        assert client.post(target, json={**body, "request_id": uuid4().hex}).status_code == 409
        assert client.post(f"{moves}/{returned['id']}/workshop-return", json={**body, "request_id": uuid4().hex}).status_code == 409
        assert reverse(original["id"]).status_code == 409
        assert len(ledger(client)) == 4
        entry, = history(movement_type="WORKSHOP_RETURN", search=original["document_no"])
        assert entry["original_issue_document"] == original["document_no"]
        assert D(entry["cost_amount"]) == 4  # original 2 each, not the new 5
        issue, = history(movement_type="OUTBOUND")
        assert D(issue["quantity"]) == -6 and D(issue["returned_quantity"]) == 2 and D(issue["returnable_quantity"]) == 4
        positions = client.get(BASE + "/inventory/positions", params=factory).json()
        assert issue["dimension_unit"] == entry["dimension_unit"] == positions[0]["dimension_unit"] == "in"
        assert client.get(BASE + "/inventory/balances", params=factory).json()[0]["dimension_unit"] == "in"
        assert D(positions[0]["balance"]) == 6 and D(positions[0]["cost_amount"]) == 24
        report = client.get(BASE + "/inventory/report", params=factory).json()["rows"][0]
        assert D(report["inbound_quantity"]) == 10 and D(report["outbound_quantity"]) == 4 and D(report["ending_quantity"]) == 6
        second = {**body, "request_id": uuid4().hex, "quantity": 4, "expected_remaining": 4}
        with ThreadPoolExecutor(max_workers=2) as pool:
            race = list(pool.map(lambda _: client.post(target, json={**second, "request_id": uuid4().hex}), range(2)))
        assert sorted(r.status_code for r in race) == [201, 409], [r.text for r in race]
        assert D(history(movement_type="OUTBOUND")[0]["returnable_quantity"]) == 0
        assert reverse(returned["id"]).status_code == 201
        assert D(history(movement_type="OUTBOUND")[0]["returnable_quantity"]) == 2
        assert reverse(original["id"]).status_code == 409
        assert reverse(next(r.json()["id"] for r in race if r.status_code == 201)).status_code == 201
        assert reverse(original["id"]).status_code == 201
        assert client.post(target, json={**body, "request_id": uuid4().hex}).status_code == 409
        assert history(movement_type="OUTBOUND")[0]["returnable_quantity"] is None
        assert D(client.get(BASE + "/inventory/positions", params=factory).json()[0]["balance"]) == 10
        loss = client.post(moves, json=outbound(row, 1, location_id=loc["id"], issue_kind="LOSS"))
        assert loss.status_code == 201, loss.text
        assert client.post(f"{moves}/{loss.json()['id']}/workshop-return", json=second).status_code == 409
        shipment = client.post(moves, json=outbound(row, 1, location_id=loc["id"], issue_kind="USAGE"))
        assert shipment.status_code == 201, shipment.text
        assert client.post(f"{moves}/{shipment.json()['id']}/workshop-return", json=second).status_code == 409
        login_as(client, "qc_inspector")
        assert client.post(target, json=body).status_code == 403


def test_workshop_return_exact_cost_and_unpriced_dependency():
    from test_carton_inventory_valuation import movement, events_for, value_movements, cost_key
    for price in ["1", "0"]:
        rows = [movement("a", 2, price), movement("b", 1, "2"),
                movement("issue", -3, "1.333333", issue_kind="USAGE", reason="生产领用"),
                movement("later", 1, "7")]
        for index in range(3):
            rows.append(movement(f"return{index}", 1, "1.333333", movement_type="OUTBOUND",
                                 issue_kind="USAGE", source_type="WORKSHOP_RETURN", source_id="issue"))
        result = value_movements(rows, events_for(rows))
        assert not result.errors
        assert result.balances[cost_key(rows[0])].amount == 7 + 2 * D(price) + 2
        assert ("return2" in result.unpriced_movements) == (price == "0")
        assert result.amounts["return0"] != 7
