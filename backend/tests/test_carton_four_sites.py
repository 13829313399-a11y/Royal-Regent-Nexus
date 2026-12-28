"""Four sites, no shared demands, immutable imports and reviewed corrections."""
from uuid import uuid4

from test_carton_item_schedule import workbook, source_row
from test_customer_order_carton_schedule import upload
from test_carton_schedule_final_closure import persist
from test_molding_sample_api import make_client, login_as

BASE = "/api/carton-procurement"
SITES = ("huaxing", "huakang-a", "huadeng", "huakang-b")


def test_four_site_boundary(monkeypatch, tmp_path):
    import test_molding_sample_api
    monkeypatch.setattr(test_molding_sample_api, "TEST_TMP_DIR", tmp_path)
    monkeypatch.setenv("ONLINE_DOCUMENTS_ENABLED", "false")
    with make_client(monkeypatch) as client:
        login_as(client, "admin")

        def summary():
            resp = client.get(BASE + "/schedule-summary", params=params)
            assert resp.status_code == 200, resp.text[:300]
            return {r["contract_no"]: r for r in resp.json()["items"]}

        def warehouse(lines):
            r = client.post(BASE + "/weekly-imports", params=params, data={"customer_code": "DICKIE"},
                            files={"file": ("warehouse.xlsx", workbook(lines))})
            assert r.status_code == 201, r.text[:400]
            return r.json()

        def action(row, verb="REQUEST", status=200, token=None, **extra):
            point = {k: row[k] for k in ("batch_id", "source_sheet", "source_row")}
            payload = dict(params, **point, action=verb, request_id=token or (row["correction"] or {}).get("request_id", uuid4().hex),
                           reason="核对误录数量", **extra)
            r = client.post(BASE + "/schedule-corrections", json=payload)
            assert r.status_code == status, r.text[:350]
            return r.json()

        for i, factory in enumerate(SITES):
            params = {"factory_id": factory}
            result = client.post(BASE + "/customers", json=dict(params, customer_code="DICKIE", customer_name="Dickie"))
            assert result.status_code == 201, result.text[:200]
            first = warehouse([source_row(contract="KEEP", qty=30+i), source_row(contract="EDIT", qty=50+i)])
            rows = summary()
            assert rows["KEEP"]["quantity"] == 30+i and rows["EDIT"]["correction"] == {}
            token = uuid4().hex
            receipt = action(rows["EDIT"], quantity=81, token=token)
            assert action(rows["EDIT"], quantity=81, token=token) == receipt
            action(rows["EDIT"], quantity=83, token=token, status=409)
            pending = summary()
            assert pending["EDIT"]["label"] == "纠错待审核" and not pending["EDIT"]["can_order"]
            assert pending["KEEP"]["can_order"]
            action(pending["EDIT"], "APPROVE", 403)
            if not i:
                login_as(client, "warehouse_schedule_supervisor")
                assert client.get(BASE + "/imports/" + first["id"] + "/undo-preview", params=params).status_code == 403
                assert summary()["EDIT"]["correction"]["can_review"]
                action(pending["EDIT"], "REJECT")
                login_as(client, "admin")
                action(rows["EDIT"], quantity=81, token=token, status=409)
                action(rows["EDIT"], quantity=81)
                current = summary()["EDIT"]
                assert current["correction"]["can_withdraw"]
                login_as(client, "warehouse_schedule_supervisor")
                action(pending["EDIT"], "APPROVE", 409)
                action(current, "APPROVE")
                login_as(client, "admin")
                assert summary()["EDIT"]["quantity"] == 81
            else:
                action(pending["EDIT"], "WITHDRAW")
                assert summary()["EDIT"]["quantity"] == 50+i
            if not i:
                login_as(client, "carton_supervisor")
                action(summary()["EDIT"], quantity=82)
                mine = summary()["EDIT"]
                assert mine["correction"]["can_withdraw"] and mine["correction"]["can_review"]
                action(mine, "APPROVE")
                assert summary()["EDIT"]["quantity"] == 82
                login_as(client, "admin")
            assert summary()["KEEP"]["batch_id"] == first["id"]
            if factory == "huaxing":
                up = upload(client, workbook([source_row(contract="KEEP", qty=120)]))
                assert up.status_code == 200, up.text[:400]
            else:
                # Use an already-synced batch where the customer is not in the
                # sales department's own factory-specific import catalogue.
                official = dict(first["parse_summary"]["rows"][0], quantity=120)
                persist(client, [official], factory=factory, schedule_customer={"customer_code": "DICKIE"})
            business = summary()["KEEP"]
            assert business["quantity"] == 120 and business["correction"] is None
            action(business, status=409, quantity=150)
            assert client.get(BASE + "/imports/" + business["batch_id"] + "/undo-preview", params=params).status_code == 403
            duplicate = warehouse([source_row(contract="KEEP", qty=120)])
            assert "相同" in duplicate["parse_summary"]["supplement_report"][0]["reason"]
            mixed = warehouse([source_row(contract="KEEP", qty=150), source_row(contract="NEW", qty=66)])
            assert "数量" in mixed["parse_summary"]["supplement_report"][0]["reason"]
            final = summary()
            assert final["NEW"]["quantity"] == 66
            assert final["KEEP"]["quantity"] == 120 and final["KEEP"]["batch_id"] == business["batch_id"]

            terminated = dict(first["parse_summary"]["rows"][0], quantity=0, schedule_section="CANCELLED")
            persist(client, [terminated], factory=factory, schedule_customer={"customer_code": "DICKIE"},
                    business_source={"system": "CUSTOMER_ORDER_CENTER", "source_kind": "UPLOADED",
                                     "received_at": "2030-01-20T08:00:00"})
            replay = warehouse([source_row(contract="KEEP", qty=151)])
            assert "排期状态" in replay["parse_summary"]["supplement_report"][0]["reason"]
            result = summary()
            assert "KEEP" not in result or not result["KEEP"]["can_order"]


def test_wrong_two_rows_of_five_hundred(monkeypatch, tmp_path):
    from test_carton_bulk_schedule_review import prepare, upload as send, source, FACTORY
    from test_carton_schedule_quantity_matching_acceptance import isolated_client

    with isolated_client(monkeypatch, tmp_path) as client:
        prepare(client)
        lines = [source_row(contract=f"LOT-{i:03}", qty=360) for i in range(500)]
        batch = send(client, lines, "500-row-warehouse")
        for number in (4, 503):
            r = client.post(BASE + "/schedule-corrections", json=dict(FACTORY, **source(batch, number),
                action="REQUEST", request_id=uuid4().hex, reason="核对仓库补导", quantity=420))
            assert r.status_code == 200, r.text[:300]
        facts = {}
        version = ""
        for offset in range(0, 500, 100):
            r = client.get(BASE + "/schedule-summary", params=dict(FACTORY, limit=100, offset=offset,
                                                                    expected_version=version))
            assert r.status_code == 200, r.text[:300]
            version = r.json()["version"]
            assert r.json()["counts"]["ALL"] == 500
            facts.update({line["contract_no"]: line for line in r.json()["items"]})
        assert len(facts) == 500
        assert sum(line["can_order"] for line in facts.values()) == 498
        assert {k for k, v in facts.items() if v["label"] == "纠错待审核"} == {"LOT-000", "LOT-499"}
        for number, status in ((4, 409), (5, 200)):
            result = client.post(BASE + "/schedule-order-marks/bulk",
                json=dict(FACTORY, batch_id=batch["id"], marked=True,
                          rows=[dict(source_sheet="子弹枪ITEM表", source_row=number)]))
            assert result.status_code == status, result.text[:300]


def test_pending_and_approved_changes_block_stale_supplier_send(monkeypatch, tmp_path):
    from test_carton_procurement_api import _order_payload
    from test_carton_bulk_schedule_review import source
    import test_molding_sample_api
    monkeypatch.setattr(test_molding_sample_api, "TEST_TMP_DIR", tmp_path)
    monkeypatch.setenv("ONLINE_DOCUMENTS_ENABLED", "false")

    with make_client(monkeypatch) as client:
        login_as(client, "admin")
        params = {"factory_id": "huaxing"}
        client.post(BASE + "/customers", json=dict(params, customer_code="DICKIE", customer_name="Dickie")).raise_for_status()
        rows = [source_row(contract=code, qty=360) for code in ("ADJUST", "DROP", "SAME")]
        result = client.post(BASE + "/weekly-imports", params=params, data={"customer_code": "DICKIE"},
                             files={"file": ("initial.xlsx", workbook(rows))})
        result.raise_for_status()
        batch = result.json()
        orders = []

        def send(order):
            return client.post(f"{BASE}/orders/{order['order_no']}/submit-supplier",
                               json=dict(params, expected_revision=order["revision"]))

        requests = []
        for number, row in enumerate(rows, 4):
            point = source(batch, number)
            payload = dict(_order_payload(), contract_no=row[1], item_no=row[5], customer_po=row[3],
                           product_order_quantity=360, due_date="2026-09-08", plan_date_manual=True, schedule_source=point)
            made = client.post(BASE + "/orders", json=payload)
            assert made.status_code == 201, made.text[:300]
            orders.append(made.json())
            if row[1] == "SAME":
                continue
            patch = dict(quantity=420) if number == 4 else dict(cancel=True)
            p = dict(params, **point, action="REQUEST", request_id=uuid4().hex, reason="原表需要核对", **patch)
            response = client.post(BASE + "/schedule-corrections", json=p)
            assert response.status_code == 200, response.text[:300]
            requests.append(dict(params, **point, action="APPROVE", request_id=response.json()["request_id"], reason="已核实原单"))
            held = send(orders[-1])
            assert held.status_code == 409 and "纠错" in held.text, held.text[:250]
        login_as(client, "warehouse_schedule_supervisor")
        for request in requests:
            response = client.post(BASE + "/schedule-corrections", json=request)
            assert response.status_code == 200, response.text[:300]
        login_as(client, "admin")
        for order, reason in zip(orders, ("草稿", "撤掉")):
            held = send(order)
            assert held.status_code == 409 and reason in held.text, held.text[:250]
        same = upload(client, workbook([rows[-1]]))
        assert same.status_code == 200, same.text[:300]
        latest = client.get(BASE + "/schedule-summary", params=params).json()["items"]
        line = next(r for r in latest if r["contract_no"] == "SAME")
        assert not line["can_order"] and line["batch_id"] == same.json()["batch_id"]
        success = send(orders[-1])
        assert success.status_code == 200, success.text[:300]
