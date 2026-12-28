"""Purchase views must reuse frozen special versions without changing history."""
from io import BytesIO
from openpyxl import load_workbook
import pytest
from test_carton_special_requests import make_client, setup, ok, login_as, supplier_login, FACTORY
from test_carton_order_kind import draft, BASE


@pytest.fixture(autouse=True)
def isolated_database_directory(monkeypatch, tmp_path):
    import test_molding_sample_api
    monkeypatch.setattr(test_molding_sample_api, "TEST_TMP_DIR", tmp_path)


@pytest.mark.parametrize("kind", ["SAMPLE", "WORKSHOP_MISC"])
def test_frozen_versions_shared_export_supplier_access_and_history(monkeypatch, kind):
    scope = dict(factory_id=FACTORY)
    with make_client(monkeypatch) as client:
        setup(client)
        login_as(client, "admin")
        body = draft(kind)
        body["lines"] = [dict(body["lines"][0], required_quantity=100, item_no="0008-A")]
        row = ok(client.post(BASE, json=body), 201)
        url = BASE + "/" + row["order_no"]
        context_url = url + "/purchase-order-context"

        def history():
            return ok(client.get(context_url, params=scope))["issues"]

        def workbook(issue):
            response = client.get(url + "/purchase-order-issues/" + issue["id"] + ".xlsx", params=scope)
            assert response.status_code == 200, response.text
            return load_workbook(BytesIO(response.content), read_only=True).active

        def supplier_docs():
            rows = ok(client.get("/api/carton-supplier/documents", params=scope))
            return {doc["id"]: doc for doc in rows if doc["kind"] == "PURCHASE"}

        def accept_current():
            workspace = ok(client.get("/api/carton-supplier/workspace", params=scope))
            order = next(item for item in workspace["orders"] if item["id"] == row["id"])
            ok(client.put("/api/carton-supplier/commitments/batch", json={**scope, "lines": [
                dict(issue_id=order["issue_id"], order_line_id=line["id"],
                     expected_revision=line["commitment_revision"], promised_date="2026-12-09")
                for line in order["lines"]]}))

        assert history() == []
        sent = ok(client.post(url + "/submit-supplier", json={**scope, "expected_revision": row["revision"]}))
        initial, = history()
        sheet = workbook(initial)
        assert [sheet[f"{col}10"].value for col in "FGH"] == [0, 100, 100]
        assert sheet["F5"].value == ("样板单" if kind == "SAMPLE" else "杂单")
        supplier_login(client)
        assert initial["id"] not in supplier_docs()
        accept_current()
        assert initial["id"] in supplier_docs()
        login_as(client, "admin")
        appended = ok(client.post(url + "/append", json={**scope, "expected_revision": sent["revision"],
            "reason": "客户追加二十个", "issue_to_supplier": True,
            "line_quantities": [dict(order_line_id=row["lines"][0]["id"], required_quantity=120)]}))
        latest, old = history()
        assert latest["document_type"] == "APPEND" and old["id"] == initial["id"]
        assert [workbook(latest)[f"{c}10"].value for c in "FGH"] == [100, 20, 120]
        assert [workbook(old)[f"{c}10"].value for c in "FGH"] == [0, 100, 100]
        supplier_login(client)
        assert initial["id"] in supplier_docs() and latest["id"] not in supplier_docs()
        accept_current()
        documents = supplier_docs()
        assert {initial["id"], latest["id"]} <= documents.keys()
        selected = dict(documents=[dict(factory_id=FACTORY, kind="PURCHASE", id=latest["id"])])
        exported = client.post("/api/carton-supplier/documents/export.xlsx", json=selected)
        assert exported.status_code == 200 and exported.content.startswith(b"PK")
        table = list(load_workbook(BytesIO(exported.content), read_only=True)["采购单"].values)
        assert table[1][table[0].index("纸品子货号")] == "0008-A"
        assert table[1][14:17] == (100, 20, 120)
        assert supplier_docs()[latest["id"]]["export_count"] == documents[latest["id"]]["export_count"] + 1
        assert client.post("/api/carton-supplier/documents/order-import.xlsx", json=selected).status_code == 422
        other = dict(documents=[dict(factory_id="huakang-b", kind="PURCHASE", id=latest["id"])])
        assert client.post("/api/carton-supplier/documents/export.xlsx", json=other).status_code in (403, 404)
        login_as(client, "admin")
        cancelled = ok(client.post(url + "/cancel", json={**scope, "expected_revision": appended["revision"],
                                                          "reason": "客户取消本次需求"}))
        assert cancelled["status"] == "CANCELLED"
        assert {old["id"], latest["id"]} <= {i["id"] for i in history()}
        assert workbook(initial)["H10"].value == 100
        assert workbook(initial)["K10"].value == "0008-A"
        from test_molding_sample_api import ensure_test_user
        from test_carton_supplier_portal import grant_supplier_permissions
        ensure_test_user("engineer_peer")
        grant_supplier_permissions("user-engineer-peer", permissions=("carton_procurement:special_request_submit",))
        login_as(client, "engineer_peer")
        assert client.get(context_url, params=scope).status_code == 403
        assert client.get(url + "/purchase-order-issues/" + old["id"] + ".xlsx", params=scope).status_code == 403
