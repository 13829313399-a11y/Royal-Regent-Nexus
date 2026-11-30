"""Mixed notes preserve source identity, authorization, material versions and atomicity."""
from uuid import uuid4
from decimal import Decimal
import pytest
from test_molding_sample_api import make_client, login_as
from test_carton_special_requests import command, create_body, created, setup, ok, accept, BASE, SUP, FACTORY, isolated_database_directory
from test_carton_supplier_portal import supplier_login, accept_all, grant_supplier_permissions

INTERNAL = "/api/carton-unified-deliveries"
EXTERNAL = "/api/carton-supplier/unified-deliveries"


def test_unified_dispatch_requires_explicit_vendor_price_for_special_lines():
    from pydantic import ValidationError
    from app.schemas.carton_unified_deliveries import Dispatch
    payload = command(delivery_note_no="MIX-MISSING-PRICE", delivery_date="2026-10-18", special_requests=[
        {"id": "request-1", "expected_revision": 1, "version_id": "version-1",
         "lines": [{"line_id": "line-1", "quantity": "2"}]}])
    with pytest.raises(ValidationError, match="不能留空"):
        Dispatch.model_validate(payload)
    payload["special_requests"][0]["lines"][0]["unit_price"] = "0"
    assert Dispatch.model_validate(payload).special_requests[0].lines[0].unit_price == 0


def test_pre_upgrade_special_retry_preserves_identity_without_ignoring_new_choices():
    import hashlib
    from types import SimpleNamespace
    from fastapi import HTTPException
    from app.schemas.carton_special_requests import Ship
    from app.services import carton_special_requests as service

    original = command(expected_revision=2, version_id="version-before-upgrade", delivery_note_no="OLD-1",
        delivery_date="2026-10-18", lines=[{"line_id": "line-1", "quantity": "2", "unit_price": "1"}])
    current = Ship.model_validate(original)
    legacy = current.model_dump(mode="json")
    legacy["lines"][0].pop("free_confirmed")
    digest = hashlib.sha256(service.pack({"action": "SHIP", "id": "request-1", "payload": legacy,
        "extra": None}).encode()).hexdigest()
    event = SimpleNamespace(detail_json=service.pack({"fingerprint": digest, "response": {"id": "saved-response"}}))
    db = SimpleNamespace(scalar=lambda statement: event)
    user = SimpleNamespace(id="supplier-1")
    assert service.replay(db, user, current, "SHIP", "request-1")[1] == {"id": "saved-response"}
    original["lines"][0]["free_confirmed"] = True
    with pytest.raises(HTTPException) as error:
        service.replay(db, user, Ship.model_validate(original), "SHIP", "request-1")
    assert error.value.status_code == 409


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    import test_molding_sample_api
    monkeypatch.setattr(test_molding_sample_api, "TEST_TMP_DIR", tmp_path)


def dispatch_body(row, formal=None):
    return command(delivery_note_no="MIX-" + uuid4().hex[:12], delivery_date="2026-10-18",
        formal_lines=[{"order_line_id": line["id"], "issue_id": formal["issue_id"], "quantity": "2", "unit_price": "2"}
                      for line in formal["lines"]] if formal else [],
        special_requests=[{"id": row["id"], "expected_revision": row["revision"], "version_id": row["current_version_id"],
            "lines": [{"line_id": row["lines"][0]["id"], "quantity": "10", "unit_price": "0", "free_confirmed": True}]}])


def receive_body(group, place, quantity="4"):
    detail = group["special"][0]
    shipment = detail["shipments"][0]
    return command(acceptance_date="2026-10-18", formal={"expected_revision": group["formal"]["revision"],
        "remaining_action": "WAIT", "lines": [{"shipment_line_id": line["id"], "received_quantity": "2", "unit_price": "2",
            "location_allocations": [{"location_id": place["id"], "quantity": "2"}]} for line in group["formal"]["lines"]]} if group["formal"] else None,
        special=[{"request_id": detail["id"], "shipment_id": shipment["id"], "expected_revision": detail["revision"],
            "lines": [{"shipment_line_id": shipment["lines"][0]["id"], "received_quantity": quantity,
                "location_allocations": [{"location_id": place["id"], "quantity": quantity}]}]}])


def issued_sample(client, kind="SAMPLE", *, paper_count=1, accepted=True, customer_code=""):
    from test_carton_order_kind import draft
    login_as(client, "admin")
    body = draft(kind)
    body.update(customer_code=customer_code, order_date="2026-10-01", due_date="2026-10-20", lines=[dict(line, required_quantity=100) for line in body["lines"][:paper_count]])
    order = ok(client.post("/api/carton-procurement/orders", json=body), 201)
    ok(client.post(f"/api/carton-procurement/orders/{order['order_no']}/submit-supplier",
                   json=dict(factory_id=FACTORY, expected_revision=order["revision"])))
    supplier_login(client)
    workspace = ok(client.get("/api/carton-supplier/workspace", params=dict(factory_id=FACTORY)))
    record = next(row for row in workspace["orders"] if row["order_no"] == order["order_no"])
    if accepted:
        ok(client.put("/api/carton-supplier/commitments/batch", json=dict(factory_id=FACTORY, lines=[
            dict(issue_id=record["issue_id"], order_line_id=line["id"], expected_revision=0, promised_date="2026-10-18") for line in record["lines"]])))
    return record


def native_dispatch(*orders):
    return command(delivery_note_no="MIX-" + uuid4().hex[:12], delivery_date="2026-10-18", formal_lines=[
        dict(order_line_id=line["id"], issue_id=order["issue_id"], quantity="2" if order.get("order_kind", "REGULAR") == "REGULAR" else "10",
             unit_price="2") for order in orders for line in order["lines"]])


def native_acceptance(group, place, sample_quantity):
    def acceptance(line):
        qty = sample_quantity if line["business_kind"] != "REGULAR" else line["remaining_quantity"]
        return dict(shipment_line_id=line["id"], received_quantity=qty, unit_price="2",
            difference_reason="部分到货，余数待送",
            location_allocations=[dict(location_id=place["id"], quantity=qty)] if Decimal(qty) > 0 else [])
    return command(acceptance_date="2026-10-18", formal=dict(expected_revision=group["formal"]["revision"],
        remaining_action="WAIT", lines=[acceptance(line) for line in group["lines"]]))


def test_mixed_dispatch_and_partial_receipt_are_one_atomic_operation(monkeypatch):
    with make_client(monkeypatch) as client:
        place = setup(client)
        supplier_login(client)
        formal = accept_all(client)
        row = issued_sample(client)
        payload = native_dispatch(formal, row)
        group = ok(client.post(EXTERNAL, json=payload), 201)
        assert group["formal"] and not group["special"]
        assert {line["source_kind"] for line in group["lines"]} == {"FORMAL"}
        formal_lines = [line for line in group["lines"] if line["source_kind"] == "FORMAL"]
        assert all(Decimal(line["delivery_unit_price"]) == 2 for line in formal_lines)
        assert all("unit_price" not in line and line["free_confirmed"] is False for line in formal_lines)
        assert all(Decimal(line["delivery_unit_price"]) == 2 for line in group["formal"]["lines"])
        assert group["formal"]["delivery_note_no"] == payload["delivery_note_no"]
        documents = ok(client.get("/api/carton-supplier/documents", params={"factory_id": FACTORY}))
        delivery = next(item for item in documents if item["kind"] == "DELIVERY")
        assert delivery["id"] in {group["id"], group["formal"]["id"]} and len(delivery["lines"]) == len(group["lines"])
        assert {line["order_kind"] for line in delivery["lines"]} == {"REGULAR", "SAMPLE"}
        assert {order["order_kind"] for order in delivery["orders"]} == {"REGULAR", "SAMPLE"}
        purchase = next(item for item in documents if item["kind"] == "PURCHASE"
                        and any(order['order_no'] == formal['order_no'] for order in item['orders']))
        assert all(line["order_kind"] == "REGULAR" for line in purchase["lines"])
        from io import BytesIO
        from openpyxl import load_workbook
        exported = client.post("/api/carton-supplier/documents/export.xlsx", json={"documents": [
            {"factory_id": FACTORY, "kind": "DELIVERY", "id": delivery["id"]}]})
        assert exported.status_code == 200
        book = load_workbook(BytesIO(exported.content)); assert book["送货单"].max_row == len(group["lines"]) + 1; book.close()
        assert ok(client.post(EXTERNAL, json=payload), 201)["id"] == group["id"]
        collision = dict(payload, delivery_note_no="OTHER-NOTE")
        assert client.post(EXTERNAL, json=collision).status_code == 409
        login_as(client, "admin")
        pending = ok(client.get("/api/carton-supplier/internal/shipments/pending", params={"factory_id": FACTORY}))
        assert pending["total"] == 1 and pending["items"][0]["id"] == group["formal"]["id"]
        body = native_acceptance(group, place, "4")
        result = ok(client.post(INTERNAL + f"/{group['id']}/receive", json=body))
        assert result["status"] == "SENT"
        assert result["formal"]["status"] == "SENT"
        assert any(line["business_kind"] == "SAMPLE" and Decimal(line["remaining_quantity"]) == 6 for line in result["lines"])
        assert ok(client.post(INTERNAL + f"/{group['id']}/receive", json=body)) == result
        body2 = native_acceptance(result, place, "6")
        done = ok(client.post(INTERNAL + f"/{group['id']}/receive", json=body2))
        assert done["status"] == "RECEIVED"
        assert ok(client.get("/api/carton-supplier/internal/shipments/pending", params={"factory_id": FACTORY}))["total"] == 0
        from sqlalchemy import select, func
        from app.db import SessionLocal
        from app.models.carton_special_requests import SpecialReceiptLink
        with SessionLocal() as db:
            assert db.scalar(select(func.count()).select_from(SpecialReceiptLink)) == 0


def test_bad_special_line_rolls_back_formal_dispatch_and_receipt(monkeypatch):
    with make_client(monkeypatch) as client:
        place = setup(client)
        supplier_login(client); formal = accept_all(client)
        row = issued_sample(client)
        payload = native_dispatch(formal, row)
        payload["formal_lines"][-1]["quantity"] = "101"
        assert client.post(EXTERNAL, json=payload).status_code == 409
        assert ok(client.get(EXTERNAL, params={"factory_id": FACTORY}))["items"] == []
        payload["formal_lines"][-1]["quantity"] = "10"
        group = ok(client.post(EXTERNAL, json=payload), 201)
        login_as(client, "admin")
        bad = native_acceptance(group, place, "11")
        failed = client.post(INTERNAL + f"/{group['id']}/receive", json=bad)
        assert failed.status_code == 422 and "超过本送货单剩余待收数量" in failed.text
        unchanged = ok(client.get(INTERNAL + f"/{group['id']}", params={"factory_id": FACTORY}))
        assert unchanged["formal"]["status"] == "SENT"
        assert not unchanged["receipts"]
        assert all(Decimal(line["received_quantity"]) == 0 for line in unchanged["lines"])


def test_marks_pending_never_gate_accepted_dispatch_and_file_evidence_is_frozen(monkeypatch):
    from test_carton_mark_asset_images import photo_bytes
    from test_carton_mark_association_api import target
    from app.models.carton_supplier_portal import SupplierShipmentLine
    from sqlalchemy import select
    with make_client(monkeypatch) as client:
        setup(client)
        row = issued_sample(client, accepted=False)
        assert client.post(EXTERNAL, json=native_dispatch(row)).status_code == 409
        f = {"factory_id": FACTORY}
        assets = "/api/carton-supplier/carton-mark"
        choice = next(x for x in ok(client.get(assets + "/binding-targets", params=f)) if x["order_id"] == row["id"])
        import json
        original = photo_bytes()
        docs = ok(client.post(assets + "/assets/upload", data={**f, "targets_json":json.dumps([target(choice)]),
            "request_id":uuid4().hex}, files=[("files", ("mark.png", original, "image/png"))]), 201)
        asset = docs[0]["asset"]
        assert asset["workflow"]["status"] == "PENDING"
        ok(client.put("/api/carton-supplier/commitments/batch", json={**f, "lines":[dict(issue_id=row["issue_id"],
            order_line_id=p["id"], expected_revision=0, promised_date="2026-10-18") for p in row["lines"]]}))
        group = ok(client.post(EXTERNAL, json=native_dispatch(row)), 201)
        from app.db import SessionLocal
        with SessionLocal() as db:
            frozen = db.scalars(select(SupplierShipmentLine.snapshot_json).where(
                SupplierShipmentLine.order_line_id == row["lines"][0]["id"])).one()
        entry, = json.loads(frozen)["file_manifest"]
        from hashlib import sha256
        assert entry["asset_id"] == asset["id"] and entry["sha256"] == sha256(original).hexdigest()
        ok(client.put(assets + f"/assets/{asset['id']}/associations", params=f,
            json=dict(revision=asset["revision"], request_id=uuid4().hex, targets=[])))
        with SessionLocal() as db:
            assert db.scalars(select(SupplierShipmentLine.snapshot_json).where(
                SupplierShipmentLine.order_line_id == row["lines"][0]["id"])).one() == frozen
        assert client.get(assets + f"/assets/{asset['id']}/document", params=f).content == original
        assert group["lines"][0]["order_no"] == row["order_no"]


def test_existing_library_selection_checks_scope_revision_and_freezes_original(monkeypatch):
    from test_carton_mark_asset_images import photo_bytes
    from test_carton_mark_association_api import target
    from test_carton_mark_sharing import upload
    with make_client(monkeypatch) as client:
        setup(client)
        row = issued_sample(client)
        login_as(client, "admin")
        f = {"factory_id": FACTORY}
        assets = "/api/carton-mark/assets"
        selected = next(x for x in ok(client.get(assets + "/binding-targets", params=f)) if x["order_id"] == row["id"])
        asset = upload(client)["asset"]
        url = assets + f"/{asset['id']}/associations"
        body = dict(revision=asset["revision"], request_id=uuid4().hex, targets=[target(selected)])
        assert client.put(url, params={"factory_id":"huakang-a"}, json=body).status_code in (403,404)
        assert client.put(url, params=f, json=dict(body, revision=asset["revision"]+1)).status_code == 409
        updated = ok(client.put(url, params=f, json=body))
        assert updated["revision"] == asset["revision"] + 1 and updated["associations"][0]["order_id"] == row["id"]
        supplier_login(client)
        note = ok(client.post(EXTERNAL, json=native_dispatch(row)), 201)
        assert note["lines"][0]["order_no"] == row["order_no"]
        assert client.get("/api/carton-supplier/carton-mark/assets/" + asset["id"] + "/document", params=f).content == photo_bytes()


def test_same_note_accepts_multiple_special_requests_without_duplicate_creation(monkeypatch):
    with make_client(monkeypatch) as client:
        setup(client)
        first = issued_sample(client)
        second = issued_sample(client, "WORKSHOP_MISC")
        payload = native_dispatch(first, second)
        group = ok(client.post(EXTERNAL, json=payload), 201)
        assert not group["special"] and len(group["lines"]) == 2
        assert {line["order_no"] for line in group["lines"]} == {first["order_no"], second["order_no"]}
        assert ok(client.get(EXTERNAL, params={"factory_id": FACTORY}))["total"] == 1
        duplicate = native_dispatch(first)
        duplicate["delivery_note_no"] = payload["delivery_note_no"]
        assert client.post(EXTERNAL, json=duplicate).status_code == 409


def test_formal_only_group_honors_current_factory_explicit_receipt_deny(monkeypatch):
    with make_client(monkeypatch) as client:
        place = setup(client); supplier_login(client); formal = accept_all(client)
        group = ok(client.post(EXTERNAL, json=command(delivery_note_no="DENY-NOTE", delivery_date="2026-10-18",
            formal_lines=[{"order_line_id": line["id"], "issue_id": formal["issue_id"], "quantity": "2", "unit_price": "2"}
                          for line in formal["lines"]])), 201)
        from test_molding_sample_api import ensure_test_user
        from test_carton_supplier_portal import grant_supplier_permissions
        ensure_test_user("engineer")
        grant_supplier_permissions("user-engineer", permissions=("carton_procurement:read", "carton_procurement:receipt_write", "carton_procurement:inventory_write"))
        login_as(client, "engineer")
        assert client.get(INTERNAL, params={"factory_id": FACTORY}).status_code == 200
        from app.db import SessionLocal
        from app.models.auth import AuthPermission, AuthUserPermissionOverride
        from sqlalchemy import select
        with SessionLocal() as db:
            permission = db.scalar(select(AuthPermission).where(AuthPermission.code == "carton_procurement:receipt_write"))
            db.add(AuthUserPermissionOverride(id="unified-receipt-deny", user_id="user-engineer", permission_id=permission.id,
                effect="deny", factory_id=FACTORY, department="*", status="active", reason="测试本厂显式拒绝"))
            db.commit()
        login_as(client, "engineer")
        assert client.get(INTERNAL, params={"factory_id": FACTORY}).status_code == 403
        body = command(acceptance_date="2026-10-18", formal={"expected_revision": group["formal"]["revision"],
            "lines": [{"shipment_line_id": line["id"], "received_quantity": "2", "unit_price": "2",
                "location_allocations": [{"location_id": place["id"], "quantity": "2"}]} for line in group["formal"]["lines"]]})
        assert client.post(INTERNAL + f"/{group['id']}/receive", json=body).status_code == 403


@pytest.mark.parametrize("received_kind", ["SAMPLE", "WORKSHOP_MISC", "SUPPLIER_GIFT"])
def test_extra_goods_require_warehouse_classification_and_price_zero_confirmation(monkeypatch, received_kind):
    with make_client(monkeypatch) as client:
        place = setup(client); supplier_login(client)
        payload = command(delivery_note_no="EXTRA-1", delivery_date="2026-10-18", extra_lines=[dict(
            create_body()["lines"][0], unit_price="0", purpose="周转使用", free_confirmed=False)])
        assert client.post(EXTERNAL, json=payload).status_code == 422
        payload["extra_lines"][0]["free_confirmed"] = True
        group = ok(client.post(EXTERNAL, json=payload), 201)
        assert not group["special"] and group["id"].startswith("FORMAL:")
        assert group["formal"]["lines"][0]["source_type"] == "AD_HOC_REVIEW"
        documents = ok(client.get("/api/carton-supplier/documents", params={"factory_id": FACTORY}))
        extra_document = next(item for item in documents if item["document_no"] == "EXTRA-1")
        assert {line["order_kind"] for line in extra_document["lines"]} == {"UNKNOWN"}
        login_as(client, "admin")
        paper = group["formal"]["lines"][0]
        receipt_line = dict(shipment_line_id=paper["id"], received_quantity=paper["quantity"], unit_price="0",
            paper_quality=paper["paper_quality"], specification=paper["specification"], unit=paper["unit"],
            zero_price_kind="FREE", price_action="FREE", price_reason="已确认免费",
            location_allocations=[dict(location_id=place["id"], quantity=paper["quantity"])])
        body = command(acceptance_date="2026-10-18", formal=dict(expected_revision=group["formal"]["revision"], lines=[receipt_line]))
        assert client.post(INTERNAL + f"/{group['id']}/receive", json=body).status_code == 422
        receipt_line.update(no_order_decision={"SAMPLE": "SAMPLE", "WORKSHOP_MISC": "MISC", "SUPPLIER_GIFT": "GIFT"}[received_kind], sample_purpose="周转用途")
        received = ok(client.post(INTERNAL + f"/{group['id']}/receive", json=body))
        assert received["receipts"] and not received["special"]
        history = ok(client.get("/api/carton-procurement/receipt-history", params=dict(factory_id=FACTORY, business_kind=received_kind)))
        assert history["total"] == 1 and received_kind in history["items"][0]["business_kinds"]
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonReceiptLine
        from sqlalchemy import select
        with SessionLocal() as db:
            assert db.scalar(select(CartonReceiptLine.customer_code)) == f"__{received_kind}__"
        supplier_login(client)
        documents = ok(client.get("/api/carton-supplier/documents", params={"factory_id": FACTORY}))
        extra_document = next(item for item in documents if item["document_no"] == "EXTRA-1")
        assert {line["order_kind"] for line in extra_document["lines"]} == {{"SAMPLE": "SAMPLE", "WORKSHOP_MISC": "MISC", "SUPPLIER_GIFT": "UNKNOWN"}[received_kind]}
