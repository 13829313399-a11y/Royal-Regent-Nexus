"""Month-start carry-in never recreates a pre-cutoff receipt or supplier purchase document."""
from decimal import Decimal
from io import BytesIO
from uuid import uuid4

from openpyxl import load_workbook
from sqlalchemy import func, select

from test_carton_procurement_api import _ensure_dickie_customer
from test_molding_sample_api import login_as, make_client


BASE = "/api/carton-procurement/opening-purchases"
FACTORY = "huaxing"
RECEIVE = "/api/carton-unified-deliveries/warehouse-receive"


def workbook(client):
    response = client.get(BASE + "/template", params={"factory_id": FACTORY})
    assert response.status_code == 200
    book = load_workbook(BytesIO(response.content))
    book.active.append(["2026-07-01", "00057", "DICKIE", "CT001", "00102", None, "2026-06-20",
                        "2026-07-16", "外箱", "A33", "20*16*10", "cm", "个", 100, 40, 2, "CNY"])
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def upload(client, content, fingerprint=None, factory=FACTORY):
    data = {"factory_id": factory}
    if fingerprint is not None:
        data["expected_fingerprint"] = fingerprint
    return client.post(BASE + ("/confirm" if fingerprint is not None else "/preview"),
                       data=data, files={"file": ("opening.xlsx", content)})


def test_opening_continues_once_through_normal_warehouse_receipt(monkeypatch, tmp_path):
    import test_molding_sample_api
    monkeypatch.setattr(test_molding_sample_api, "TEST_TMP_DIR", tmp_path)
    with make_client(monkeypatch) as client:
        login_as(client, "warehouse_keeper")
        _ensure_dickie_customer(client)
        content = workbook(client)
        preview = upload(client, content)
        assert preview.status_code == 200, preview.text
        result = preview.json()
        assert not result["errors"], result
        assert result["rows"][0]["remaining_quantity"] == "60"
        assert upload(client, content, "a" * 64).status_code == 409
        loaded = upload(client, content, result["fingerprint"])
        assert loaded.status_code == 200, loaded.text
        assert loaded.json()["imported_count"] == 1
        retry = upload(client, content, result["fingerprint"])
        assert retry.status_code == 200 and retry.json()["imported_count"] == 0
        assert upload(client, content, factory="huadeng").status_code == 403

        from app.db import SessionLocal
        from app.models.carton_positions import CartonLocation
        from app.models.carton_procurement import (CartonInventoryMovement, CartonReceipt,
            CartonPurchaseOrderIssue, CartonAuditEvent)
        from app.models.carton_supplier_portal import SupplierShipment
        from app.services.carton_procurement import get_order_by_no, order_out
        from app.services.carton_supplier_settlement import sources
        with SessionLocal() as db:
            order = get_order_by_no(db, FACTORY, "00057")
            supplier = order.supplier_id
            location_id = db.scalar(select(CartonLocation.id).where(CartonLocation.factory_id == FACTORY, CartonLocation.bin_code == "A-01"))
            assert order.status == "PARTIALLY_RECEIVED"
            paper = order_out(db, order).lines[0]
            assert (paper.received_quantity, paper.remaining_quantity) == (40, 60)
            revision = order.revision
            for model in (CartonInventoryMovement, CartonReceipt, SupplierShipment):
                assert db.scalar(select(func.count()).select_from(model)) == 0
            assert list(db.scalars(select(CartonPurchaseOrderIssue.document_type))) == ["LEGACY_BASELINE"]
            assert not db.scalar(select(CartonAuditEvent.id).where(
                CartonAuditEvent.event_type.in_(["PURCHASE_ORDER_ISSUED", "ORDER_SUBMITTED_SUPPLIER"])))
            assert sources(db, FACTORY, supplier, "2026-07", "CNY")[0] == []

        def receipt(qty, *, day="2026-07-03", note="OPEN-DN-01"):
            return {"factory_id": FACTORY, "request_id": uuid4().hex, "delivery_note_no": note,
                "delivery_date": day, "acceptance_date": day, "order_revisions": {"00057": revision},
                "formal_lines": [{"order_line_id": paper.id, "delivered_quantity": qty,
                                  "received_quantity": qty, "unit_price": "2",
                                  "location_allocations": [{"location_id": location_id, "quantity": qty}]}]}

        assert client.post(RECEIVE, json=receipt(61)).status_code == 409
        early = client.post(RECEIVE, json=receipt(15, day="2026-06-30"))
        assert early.status_code == 409 and "切账前" in early.text, early.text
        body = receipt(15)
        posted = client.post(RECEIVE, json=body)
        assert posted.status_code == 200, posted.text
        assert client.post(RECEIVE, json=body).json() == posted.json()
        receipt_line = posted.json()["receipts"][0]["lines"][0]["id"]
        with SessionLocal() as db:
            order = get_order_by_no(db, FACTORY, "00057")
            paper = order_out(db, order).lines[0]
            assert (paper.received_quantity, paper.remaining_quantity) == (55, 45)
            movements = list(db.scalars(select(CartonInventoryMovement)))
            assert len(movements) == 1
            assert (movements[0].quantity, movements[0].unit_price) == (15, 2)
            rows = sources(db, FACTORY, supplier, "2026-07", "CNY")[0]
            assert [(r["source_key"], Decimal(r["quantity"])) for r in rows] == [("RECEIPT:" + receipt_line, 15)]
            assert rows[0]["amount"] is None  # Warehouse entry still needs the supplier's price evidence.
            assert movements[0].quantity * movements[0].unit_price == 30
            assert not list(db.scalars(select(CartonPurchaseOrderIssue.id).where(
                CartonPurchaseOrderIssue.document_type != "LEGACY_BASELINE")))


def test_opening_mark_rebind_uses_the_exact_original_and_preserves_other_links(monkeypatch, tmp_path):
    from hashlib import sha256
    import json

    from pypdf import PdfWriter

    import test_molding_sample_api
    from test_carton_asset_quick import action, enable, grant, ok
    from test_carton_procurement_api import _order_payload
    from test_carton_supplier_asset_collaboration import make_additional_order
    from test_carton_supplier_portal import grant_supplier_permissions, setup_portal, supplier_login

    monkeypatch.setattr(test_molding_sample_api, "TEST_TMP_DIR", tmp_path)
    with make_client(monkeypatch) as client:
        old_order = setup_portal(client)
        enable(monkeypatch)
        grant("warehouse_keeper", "pmc-warehouse", confirm=True)
        grant_supplier_permissions(permissions=("carton_asset:read", "carton_asset:manage"))
        login_as(client, "admin")
        overlay_order = make_additional_order(client)
        ok(client.post('/api/carton-procurement/customers',
                       json=dict(factory_id='huakang-a', customer_code='DICKIE', customer_name='Dickie')))
        other_factory = _order_payload()
        other_factory.update(factory_id='huakang-a', contract_no='CUTOVER-SHARED-FACTORY')
        other = ok(client.post('/api/carton-procurement/orders', json=other_factory))
        other = ok(client.post(f"/api/carton-procurement/orders/{other['order_no']}/submit-supplier",
                               json=dict(factory_id='huakang-a', expected_revision=other['revision'])))
        issue = client.post(f"/api/carton-procurement/orders/{other['order_no']}/purchase-order-issues.xlsx",
                            json=dict(factory_id='huakang-a', expected_revision=other['revision']))
        assert issue.status_code == 200, issue.text
        login_as(client, "warehouse_keeper")
        factory = {"factory_id": FACTORY}
        base = "/api/carton-mark/assets/quick"

        def options(scope, asset_id=""):
            return ok(client.get(base + "/candidates", params={
                **factory, "owner_department": "pmc-warehouse", "target_scope": scope, "asset_id": asset_id,
            }))["items"]

        def target(row):
            return {key: row[key] for key in ("kind", "id", "sheet", "row", "fingerprint")}

        def upload_mark(size, previous=None):
            writer = PdfWriter()
            writer.add_blank_page(width=size, height=100)
            stream = BytesIO()
            writer.write(stream)
            content = stream.getvalue()
            metadata = dict(request_id=uuid4().hex, owner_department="pmc-warehouse",
                            association="MANUAL", target_scope="ORDERS", sharing_mode="SUPPLIER")
            if previous:
                metadata.update(association="NONE", previous_asset_id=previous["id"], previous_revision=previous["revision"])
            else:
                metadata["targets"] = [target(next(row for row in options("ORDERS") if row["id"] == old_order["id"]))]
            asset = ok(client.post(base, params=factory, data={"metadata": json.dumps(metadata)},
                                   files={"file": ("same-name.pdf", content)}))
            return asset, content

        first, original = upload_mark(100)
        supplier_login(client)
        supplier_options = ok(client.get(base + "/candidates", params={
            **factory, "owner_department": "supplier", "asset_id": first["id"],
        }))["items"]
        overlay = next(row for row in supplier_options if row["id"] == overlay_order["id"])
        url = f"{base}/{first['id']}"
        overlaid = ok(client.post(url + "/associations", params=factory, json={
            "revision": first["revision"], "request_id": uuid4().hex, "targets": [target(overlay)],
        }))
        ok(client.post(url + "/sharing", params=factory, json={
            "revision": overlaid["revision"], "request_id": uuid4().hex, "shared_factory_ids": ["huakang-a"],
        }))
        login_as(client, "warehouse_keeper")
        first = ok(client.get(url, params=factory))
        assert first["can_rebind_opening"]

        content = workbook(client)
        preview = ok(upload(client, content))
        ok(upload(client, content, preview["fingerprint"]))
        carried = options("OPENING_PURCHASES", first["id"])
        assert [row["order_no"] for row in carried] == ["00057"]
        order = carried[0]
        context = json.dumps(dict(source="MAIN", kind="REGULAR", id=order["id"], issue_id=order["issue_id"]))
        order_context = {**factory, "context": context}
        assert ok(client.get(base, params=order_context))["items"] == []
        url = f"{base}/{first['id']}/associations"
        request = dict(revision=first["revision"], request_id=uuid4().hex,
                       target_scope="OPENING_PURCHASES", targets=[target(order)])
        supplier_login(client)
        assert client.post(url, params=factory, json=request).status_code == 403
        login_as(client, "warehouse_keeper")
        hooked = ok(client.post(url, params=factory, json=request))
        assert ok(client.post(url, params=factory, json=request))["revision"] == hooked["revision"]
        assert {row["id"] for row in hooked["targets"]} == {order["id"], overlay_order["id"]}
        assert set(hooked["shared_factory_ids"]) == {"huaxing", "huakang-a"}
        from app.db import SessionLocal
        from app.models.carton_mark import CartonMarkAsset
        from app.services import carton_asset_targets
        with SessionLocal() as db:
            asset = db.get(CartonMarkAsset, first["id"])
            assert {row.order_id for row in asset.order_bindings} == {old_order["id"]}
            assert {row["id"] for row in carton_asset_targets.current(db, asset)} == {order["id"], old_order["id"]}

            # Simulate the narrow write used by a regular-order split before
            # rolling back the fixture branch. The carried link stays separate.
            from app.models.auth import AuthUser
            from app.models.carton_procurement import CartonOrder
            from app.services.auth import build_auth_context
            from app.services.carton_order_division import _inherit_materials

            actor = db.scalar(select(AuthUser).where(AuthUser.username == "warehouse_keeper"))
            original_order = db.get(CartonOrder, old_order["id"])
            split_child = db.get(CartonOrder, overlay_order["id"])
            _inherit_materials(db, build_auth_context(db, actor), original_order, [split_child],
                               [(asset, [original_order])])
            assert carton_asset_targets.opening_purchase_order_ids(db, asset) == {order["id"]}
            base_targets = carton_asset_targets.current(db, asset, include_opening=False)
            assert {row["id"] for row in base_targets} == {old_order["id"], overlay_order["id"]}
            db.rollback()

        assert hooked["workflow"]["version"] == 1 and hooked["sha256"] == sha256(original).hexdigest()
        assert hooked["sharing_mode"] == first["sharing_mode"] == "SUPPLIER"

        # A later artwork revision cannot silently inherit the verified order.
        second, _ = upload_mark(200, hooked)
        ok(action(client, second, "READY"))
        saved = ok(client.get(f"{base}/{first['id']}", params=factory))
        assert saved["workflow"]["version"] == 1 and saved["workflow"]["status"] == "HISTORY"

        for supplier in (False, True):
            if supplier:
                supplier_login(client)
            query = {**order_context, "supplier_view": supplier}
            items = ok(client.get(base, params={**query, **({"owner_department": "supplier"} if supplier else {})}))["items"]
            assert [asset["id"] for asset in items] == [first["id"]]
            response = client.get(f"{base}/{first['id']}/document", params=query)
            assert response.status_code == 200 and response.content == original
            assert client.get(f"{base}/{second['id']}/document", params=query).status_code == 404
