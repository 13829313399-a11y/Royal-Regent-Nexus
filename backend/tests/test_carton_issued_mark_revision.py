"""An approved artwork revision must not change an issued purchase in flight."""
from io import BytesIO
import json
from uuid import uuid4

from pypdf import PdfWriter
import pytest

from test_carton_asset_quick import BASE, F, action, enable, ok
from test_carton_mark_manual_review import INTERNAL
from test_carton_supplier_asset_collaboration import make_additional_order
from test_carton_supplier_portal import accept_all, grant_supplier_permissions, setup_portal, supplier_login
from test_molding_sample_api import login_as, make_client


@pytest.mark.parametrize("batch_upload", [False, True], ids=["quick-upload", "asset-details"])
def test_issued_open_purchase_keeps_approved_original_across_revision(monkeypatch, batch_upload):
    with make_client(monkeypatch) as client:
        enable(monkeypatch)
        old_order = setup_portal(client)
        grant_supplier_permissions(permissions=("carton_asset:read", "carton_asset:manage"))
        login_as(client, "admin")

        def candidate(order):
            rows = ok(client.get(BASE + "/candidates", params={**F, "owner_department": "pmc-warehouse",
                                                                "target_scope": "ORDERS"}))["items"]
            return next(row for row in rows if row["id"] == order["id"])

        def target(row):
            return {key: row[key] for key in ("id", "kind", "sheet", "row", "fingerprint")}

        def upload(width, row=None, previous=None):
            writer = PdfWriter()
            writer.add_blank_page(width=width, height=100)
            stream = BytesIO()
            writer.write(stream)
            content = stream.getvalue()
            body = dict(request_id=uuid4().hex, owner_department="pmc-warehouse", target_scope="ORDERS")
            if row:
                body.update(association="MANUAL", targets=[target(row)], sharing_mode="SUPPLIER")
            if previous and batch_upload:
                options = dict(status="PENDING", owner_department="pmc-warehouse", request_id=uuid4().hex,
                               previous_asset_id=previous["id"], previous_revision=previous["revision"])
                result = ok(client.post("/api/carton-mark/assets/batch",
                    data={**F, "options_json": json.dumps([options])},
                    files=[("files", (f"art-{width}.pdf", content, "application/pdf"))]))[0]
                assert result["status"] == "created", result
                return result["asset"], content
            if previous:
                body.update(association="NONE", previous_asset_id=previous["id"],
                            previous_revision=previous["revision"])
            asset = ok(client.post(BASE, params=F, data={"metadata": json.dumps(body)},
                                   files={"file": (f"art-{width}.pdf", content, "application/pdf")}))
            return asset, content

        def release(asset, row):
            review = ok(client.post(INTERNAL, json=dict(**F, order_id=row["id"], issue_id=row["issue_id"],
                assets=[{"id": asset["id"], "revision": asset["revision"]}], approve=True)))
            assert review["manual_released"] and review["qc_ready"]

        def assert_documents(row, expected, expected_content, excluded, supplier=False):
            query = {**F, "context": json.dumps(dict(source="MAIN", kind=row["kind"], id=row["id"],
                                                     issue_id=row["issue_id"]))}
            if supplier:
                query["owner_department"] = "supplier"
            items = ok(client.get(BASE, params=query))["items"]
            assert [item["id"] for item in items] == [expected["id"]]
            if expected["id"] == first["id"]:
                assert items[0]["linked_document_no"]
            if supplier:
                query["supplier_view"] = True
            original = client.get(f"{BASE}/{expected['id']}/document", params=query)
            assert original.status_code == 200 and original.content == expected_content
            assert client.get(f"{BASE}/{excluded['id']}/document", params=query).status_code == 404

        old = candidate(old_order)
        first, first_content = upload(100, row=old)
        first = ok(action(client, first, "READY"))
        release(first, old)
        second, second_content = upload(200, previous=first)
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonOrder
        from app.services.carton_asset_context import issued_originals
        with SessionLocal() as db:
            proof = issued_originals(db, db.get(CartonOrder, old["id"]))
            assert proof[second["id"], old["issue_id"]]["sha256"] == first["sha256"]
        release(second, old)
        second = ok(action(client, second, "READY"))
        assert first_content != second_content
        assert_documents(old, first, first_content, second)
        old_context = json.dumps(dict(source="MAIN", kind=old["kind"], id=old["id"], issue_id=old["issue_id"]))
        original = ok(client.get(BASE + f"/{first['id']}", params={**F, "context": old_context}))
        assert original["issued_original"]
        assert original["latest_reviewed_revision"] == {"id": second["id"], "file_name": second["file_name"], "version": 2}
        assert ok(client.get(BASE + f"/{second['id']}", params=F))["targets"] == []
        supplier_login(client)
        assert_documents(old, first, first_content, second, supplier=True)
        supplier_sources = ok(client.get("/api/carton-supplier/carton-mark/assets", params=F))
        assert [row["id"] for row in supplier_sources if any(order["id"] == old["id"] for order in row["orders"])] == [first["id"]]
        accept_all(client)  # Only a published supplier document can be opened historically.

        login_as(client, "admin")
        order_url = "/api/carton-procurement/orders/" + old_order["order_no"]
        ok(client.post(order_url + "/append", json=dict(**F, expected_revision=candidate(old_order)["revision"],
            additional_quantity=120, reason="合成验收明确重发采购版本", issue_to_supplier=True)))
        reissued = candidate(old_order)
        assert reissued["issue_id"] != old["issue_id"]
        new = candidate(make_additional_order(client))
        revision = ok(client.post(f"{BASE}/{second['id']}/associations", params=F, json=dict(
            revision=second["revision"], request_id=uuid4().hex, targets=[target(new), target(reissued)])))
        release(revision, new)
        assert_documents(old, first, first_content, second)
        assert_documents(new, second, second_content, first)
        assert_documents(reissued, second, second_content, first)
        supplier_login(client)
        assert_documents(old, first, first_content, second, supplier=True)
        assert_documents(new, second, second_content, first, supplier=True)
        assert_documents(reissued, second, second_content, first, supplier=True)

        login_as(client, "admin")
        second = ok(client.get(BASE + f"/{second['id']}", params=F))
        ok(client.post(BASE + f"/{second['id']}/audience", params=F,
            json=dict(revision=second["revision"], request_id=uuid4().hex, sharing_mode="INTERNAL")))
        supplier_login(client)
        old_supplier = ok(client.get(BASE + f"/{first['id']}", params={**F, "supplier_view": True, "context": old_context}))
        assert "latest_reviewed_revision" not in old_supplier
        assert client.get(BASE + f"/{second['id']}/document", params={**F, "supplier_view": True}).status_code in {403, 404}
