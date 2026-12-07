"""Factory-wide receiving keeps mixed originals intact and order ownership separate."""
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select, func

from test_molding_sample_api import make_client, login_as, ensure_test_user
from test_carton_customer_packaging import customer, assign
from test_carton_procurement_api import _order_payload, _submit_order
from test_carton_supplier_portal import supplier_login
from test_carton_special_requests import setup, command, ok, FACTORY
from test_carton_unified_deliveries import issued_sample, native_dispatch, native_acceptance, INTERNAL, EXTERNAL

CORE = "/api/carton-procurement"
SCOPE = {"factory_id": FACTORY}


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    import test_molding_sample_api
    monkeypatch.setattr(test_molding_sample_api, "TEST_TMP_DIR", tmp_path)


def mixed_note(client):
    """Three sources, two customers owned by others, one original supplier note."""
    place = setup(client)
    other = customer(client, "OTHER", "另一客户")
    second = ok(client.post(CORE + "/orders", json={**_order_payload(),
        "customer_code": "OTHER", "contract_no": "FACTORY-RECEIVE-OTHER"}), 201)
    _submit_order(client, second)
    special = issued_sample(client, customer_code="OTHER")
    portal = ok(client.get("/api/carton-supplier/workspace", params=SCOPE))
    for order in portal["orders"]:
        if order["order_kind"] != "REGULAR":
            continue
        for line in order["lines"]:
            ok(client.put(f"/api/carton-supplier/papers/{line['id']}/commitment", json={**SCOPE,
                "issue_id": order["issue_id"], "expected_revision": 0, "promised_date": "2026-10-20"}))
    payload = native_dispatch(*portal["orders"])
    payload["delivery_note_no"] = "QA-MULTI-CUSTOMER-" + uuid4().hex[:8]
    group = ok(client.post(EXTERNAL, json=payload), 201)
    login_as(client, "admin")
    ensure_test_user("warehouse_keeper"); ensure_test_user("carton_warehouse"); ensure_test_user("carton_supervisor")
    from app.db import SessionLocal
    from app.models.auth import AuthUser
    with SessionLocal() as db:
        ids = dict(db.execute(select(AuthUser.username, AuthUser.id)).all())
    customers = ok(client.get(CORE + "/customers", params=SCOPE))["items"]
    for row in customers:
        if row["customer_code"] in {"DICKIE", "OTHER"}:
            assign(client, row, [ids["carton_warehouse" if row["customer_code"] == "DICKIE" else "carton_supervisor"]])
    login_as(client, "warehouse_keeper")
    return group, place, portal["orders"], special


def test_mixed_customers_partial_receive_retry_and_order_scope(monkeypatch):
    with make_client(monkeypatch) as client:
        group, place, orders, special = mixed_note(client)
        scope = ok(client.get(CORE + "/customer-responsibilities", params={**SCOPE, "summary": True}))
        assert set(scope["blocked_customer_codes"]) == {"DICKIE", "OTHER"}
        assert not scope["unrestricted"]
        assert ok(client.get(CORE + "/orders", params=SCOPE))["total"] == 0
        assert client.post(CORE + "/orders", json=_order_payload()).status_code == 403
        visible = ok(client.get(CORE + "/orders", params={**SCOPE, "order_kind": "SAMPLE", "responsibility_scope": "ALL", "receiving": True}))
        assert [row["order_no"] for row in visible["items"]] == [special["order_no"]]
        assert client.post(CORE + f"/orders/{special['order_no']}/cancel", json=dict(**SCOPE,
            expected_revision=special["revision"], reason="验证客户归属隔离")).status_code == 403
        assert ok(client.get("/api/carton-unified-orders", params={**SCOPE, "kind": "SAMPLE", "responsibility_scope":"ALL"}))["total"] == 0
        assert client.post("/api/carton-unified-orders/selected", json={**SCOPE,
            "items": [{"id": special["order_no"], "kind": "SAMPLE"}]}).status_code == 403
        workspace = ok(client.get(INTERNAL, params=SCOPE))
        assert workspace["total"] == 1
        assert workspace["items"][0]["id"] == group["id"] and workspace["items"][0]["can_operate"]
        assert len(workspace["items"][0]["lines"]) == len(group["lines"])
        internal = ok(client.get("/api/carton-supplier/internal/workspace", params=SCOPE))
        assert len(internal["orders"]) == 3 and internal["shipments"][0]["can_operate"]
        assert ok(client.get("/api/carton-supplier/internal/shipments/pending", params=SCOPE))["total"] == 1
        body = native_acceptance(group, place, "4")
        received = ok(client.post(INTERNAL + f"/{group['id']}/receive", json=body))
        assert received["status"] == "SENT"
        assert ok(client.post(INTERNAL + f"/{group['id']}/receive", json=body)) == received
        stale = {**body, "request_id": uuid4().hex}
        assert client.post(INTERNAL + f"/{group['id']}/receive", json=stale).status_code == 409
        continuation = native_acceptance(received, place, "6")
        final = ok(client.post(INTERNAL + f"/{group['id']}/receive", json=continuation))
        assert final["status"] == "RECEIVED"
        assert ok(client.get("/api/carton-supplier/internal/shipments/pending", params=SCOPE))["total"] == 0
        history = ok(client.get(CORE + "/receipt-history", params=SCOPE))
        assert history["total"] == 2
        for receipt in history["items"]:
            assert client.get(CORE + f"/receipts/{receipt['id']}", params=SCOPE).status_code == 200
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonReceipt, CartonReceiptLine, CartonInventoryMovement
        with SessionLocal() as db:
            assert db.scalar(select(func.count()).select_from(CartonReceipt)) == 2
            expected = sum(Decimal(line["quantity"]) for line in group["lines"])
            assert db.scalar(select(func.sum(CartonReceiptLine.effective_quantity))) == expected
            assert db.scalar(select(func.sum(CartonInventoryMovement.quantity))) == expected
        # Receipt scope must not turn into permanent order/customer delegation.
        assert ok(client.get(CORE + "/customer-responsibilities", params={**SCOPE, "summary": True})) == scope
        assert client.post(CORE + "/orders", json=_order_payload()).status_code == 403


def test_receiving_still_requires_factory_job_and_current_explicit_grants(monkeypatch):
    with make_client(monkeypatch) as client:
        group, place, _, special = mixed_note(client)
        body = native_acceptance(group, place, "4")
        login_as(client, "a_warehouse_keeper")
        assert client.get(INTERNAL, params=SCOPE).status_code == 403
        assert client.get("/api/carton-supplier/internal/workspace", params=SCOPE).status_code == 403
        assert client.post(INTERNAL + f"/{group['id']}/receive", json=body).status_code == 403
        supplier_login(client)
        assert client.get("/api/carton-supplier/internal/workspace", params=SCOPE).status_code == 403
        assert client.post(INTERNAL + f"/{group['id']}/receive", json=body).status_code == 403
        assert client.get("/api/carton-supplier/internal/workspace", params=SCOPE).status_code == 403
        login_as(client, "warehouse_keeper")
        from app.db import SessionLocal
        from app.models.auth import AuthUser, AuthPermission, AuthUserPermissionOverride
        with SessionLocal() as db:
            actor = db.scalar(select(AuthUser).where(AuthUser.username == "warehouse_keeper"))
            permission = db.scalar(select(AuthPermission).where(AuthPermission.code == "carton_procurement:receipt_write"))
            db.add(AuthUserPermissionOverride(id="deny-factory-receipt", user_id=actor.id,
                permission_id=permission.id, effect="deny", factory_id=FACTORY, department="*", status="active", reason="测试收料撤权"))
            db.commit()
        assert client.post(INTERNAL + f"/{group['id']}/receive", json=body).status_code == 403
        login_as(client, "admin")
        unchanged = ok(client.get(INTERNAL + f"/{group['id']}", params=SCOPE))
        assert not unchanged["receipts"]
        assert all(Decimal(line.get("received_quantity", "0")) == 0 for line in unchanged["lines"])


def test_manual_receive_other_customer_keeps_order_actions_restricted(monkeypatch):
    with make_client(monkeypatch) as client:
        from app.db import SessionLocal
        from app.models.auth import AuthUser
        from app.models.carton_customer_assignment import CartonCustomerAssignment
        place = setup(client)
        other = customer(client, "OTHER", "另一客户")
        special = issued_sample(client, customer_code="OTHER")
        login_as(client, "admin")
        ensure_test_user("warehouse_keeper")
        with SessionLocal() as db:
            admin_id = db.scalar(select(AuthUser.id).where(AuthUser.username == "admin"))
        assign(client, other, [admin_id])
        def assignment_ids():
            with SessionLocal() as db:
                return set(db.scalars(select(CartonCustomerAssignment.user_id).where(
                    CartonCustomerAssignment.factory_id == FACTORY,
                    CartonCustomerAssignment.customer_id == other['id'])))
        before = assignment_ids()
        assert before == {admin_id}
        login_as(client, "warehouse_keeper")
        payload = command(delivery_note_no="MANUAL-MIX", delivery_date="2026-10-18", acceptance_date="2026-10-18",
            order_revisions={special["order_no"]: special["revision"]}, formal_lines=[dict(source_type="FORMAL_ORDER",
                order_line_id=special["lines"][0]["id"], delivered_quantity="4", received_quantity="4", unit_price="2",
                location_allocations=[dict(location_id=place["id"], quantity="4")])])
        endpoint = INTERNAL + "/warehouse-receive"
        result = ok(client.post(endpoint, json=payload))
        assert assignment_ids() == before == {admin_id}
        assert ok(client.post(endpoint, json=payload)) == result
        assert client.post(endpoint, json={**payload, "request_id": uuid4().hex}).status_code == 409
        assert client.post(CORE + f"/orders/{special['order_no']}/cancel", json=dict(**SCOPE,
            expected_revision=special["revision"], reason="验证收货权不能取消订单")).status_code == 403
        login_as(client, "admin")
        from app.models.carton_procurement import CartonReceiptLine
        with SessionLocal() as db:
            line_id = db.scalar(select(CartonReceiptLine.id).where(CartonReceiptLine.customer_code == "OTHER"))
        source = ok(client.get(CORE + f"/price-corrections/{line_id}", params=SCOPE))
        login_as(client, "warehouse_keeper")
        correction = dict(factory_id=FACTORY, request_id=uuid4().hex, expected_revision=source["revision"],
            source_fingerprint=source["source_fingerprint"], action="PROPOSE", reason="测试非负责客户不得改价",
            proposed_unit_price="3", document_no="UNAUTHORIZED", document_date="2026-10-18")
        assert client.post(CORE + f"/price-corrections/{source['receipt_line_id']}/actions", json=correction).status_code == 403
