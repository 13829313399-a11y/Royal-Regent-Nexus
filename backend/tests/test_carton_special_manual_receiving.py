"""Warehouse acceptance of native sample/miscellaneous orders through the common receipt."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import func, select

from test_molding_sample_api import make_client, login_as
from test_carton_special_requests import setup, command, ok, FACTORY, isolated_database_directory
from test_carton_order_kind import draft, BASE as ORDERS
from test_carton_unified_deliveries import issued_sample, native_dispatch, EXTERNAL
from test_carton_supplier_portal import supplier_login

RECEIVE = "/api/carton-unified-deliveries/warehouse-receive"
SCOPE = {"factory_id": FACTORY}


def current(client, record):
    rows = ok(client.get(ORDERS, params={**SCOPE, "order_kind": "ALL"}))["items"]
    return next(row for row in rows if row["id"] == record["id"])


def manual_body(row, place, quantity="10", price=None, note=None, paper=0):
    return command(delivery_note_no=note or "MANUAL-" + uuid4().hex[:12],
        delivery_date="2026-10-18", acceptance_date="2026-10-18",
        order_revisions={row["order_no"]: row["revision"]},
        formal_lines=[dict(order_line_id=row["lines"][paper]["id"], received_quantity=quantity,
            delivered_quantity=quantity, unit_price=price,
            location_allocations=[dict(location_id=place["id"], quantity=quantity)])])


def test_manual_receipt_checks_only_the_selected_special_request_paper(monkeypatch):
    with make_client(monkeypatch) as client:
        place = setup(client)
        row = issued_sample(client, paper_count=2)
        dispatch = native_dispatch(row)
        dispatch["formal_lines"] = dispatch["formal_lines"][:1]
        ok(client.post(EXTERNAL, json=dispatch), 201)
        login_as(client, "admin")
        row = current(client, row)
        blocked = client.post(RECEIVE, json=manual_body(row, place))
        assert blocked.status_code == 409 and "已有待收" in blocked.text
        for total in (10, 20):
            result = ok(client.post(RECEIVE, json=manual_body(row, place, paper=1)))
            assert len(result["receipts"]) == 1
            row = current(client, row)
            assert [Decimal(line["received_quantity"]) for line in row["lines"]] == [0, total]


def test_manual_note_posts_once_with_unknown_vendor_prices_and_supplier_confirmation(monkeypatch):
    from app.models.carton_price_review import CartonPriceReview
    from app.models.carton_procurement import CartonInventoryMovement, CartonOrder
    from app.models.carton_special_requests import SpecialShipment, SpecialReceiptLink
    from app.services.carton_supplier_settlement import sources
    with make_client(monkeypatch) as client:
        place = setup(client)
        row = issued_sample(client)
        login_as(client, "admin")
        payload = manual_body(row, place)
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: client.post(RECEIVE, json=payload), range(2)))
        first = ok(responses[0])
        assert ok(responses[1]) == first == ok(client.post(RECEIVE, json=payload))
        assert client.post(RECEIVE, json=dict(payload, acceptance_date="2026-10-19")).status_code == 409
        assert client.post(RECEIVE, json=dict(payload, request_id=uuid4().hex)).status_code == 409
        for price in ("0", "2.5"):
            row = current(client, row)
            extra = manual_body(row, place, price=price)
            if price == "0":
                extra["formal_lines"][0]["zero_price_kind"] = "FREE"
            ok(client.post(RECEIVE, json=extra))
        from app.db import SessionLocal
        with SessionLocal() as db:
            reviews = list(db.scalars(select(CartonPriceReview)))
            assert len(reviews) == 3 and all(r.original_unit_price is None for r in reviews)
            assert sorted(r.status for r in reviews) == ["PENDING", "PROPOSED", "PROPOSED"]
            assert db.scalar(select(func.count()).select_from(SpecialShipment)) == 0
            assert db.scalar(select(func.count()).select_from(SpecialReceiptLink)) == 0
            assert db.scalar(select(func.sum(CartonInventoryMovement.quantity)).where(
                CartonInventoryMovement.movement_type == "INBOUND")) == 30
            payable = sources(db, FACTORY, db.get(CartonOrder, row["id"]).supplier_id, "2026-10", "CNY")[0]
            assert len(payable) == 3 and all(value["amount"] is None for value in payable)


def test_locked_adjustment_and_pending_original_note_block_parallel_receipts(monkeypatch):
    with make_client(monkeypatch) as client:
        place = setup(client)
        row = ok(client.post(ORDERS, json=draft()), 201)
        assert client.post(RECEIVE, json=manual_body(row, place)).status_code == 409
        row = issued_sample(client)
        ok(client.post(EXTERNAL, json=native_dispatch(row)), 201)
        login_as(client, "admin")
        received = current(client, row)
        assert client.post(RECEIVE, json=manual_body(received, place)).status_code == 409
        edit = dict(draft(), expected_revision=received["revision"], reason="修改已锁定订单")
        assert client.patch(ORDERS + "/" + row["order_no"], json=edit).status_code == 409


def test_manual_receipt_accepts_pending_marks_but_rejects_scope_overreceipt_and_reversed_original(monkeypatch):
    with make_client(monkeypatch) as client:
        place = setup(client)
        row = issued_sample(client)
        payload = manual_body(row, place)
        assert client.post(RECEIVE, json=payload).status_code == 403
        login_as(client, "admin")
        assert client.post(RECEIVE, json=manual_body(row, place, quantity="101")).status_code == 409
        assert client.post(RECEIVE, json={**payload, "factory_id": "huakang-b"}).status_code in (403, 404)
        result = ok(client.post(RECEIVE, json=payload))
        receipt = result["receipts"][0]
        ok(client.post(f"/api/carton-procurement/receipts/{receipt['id']}/reverse",
            json={**SCOPE, "expected_revision": receipt["revision"], "reason": "核实原单重新收料"}))
        refreshed = current(client, row)
        response = client.post(RECEIVE, json=manual_body(refreshed, place, note=payload["delivery_note_no"]))
        assert response.status_code == 409
        archived = ok(client.get("/api/carton-unified-deliveries/" + result["delivery_id"], params=SCOPE))
        assert archived["requires_correction"]


def test_warehouse_can_reject_unconfirmed_miscellaneous_goods_without_stock(monkeypatch):
    from app.models.carton_procurement import CartonInventoryMovement
    with make_client(monkeypatch) as client:
        place = setup(client)
        row = issued_sample(client, "WORKSHOP_MISC", accepted=False)
        login_as(client, "admin")
        payload = manual_body(row, place)
        payload["formal_lines"][0].update(rejected_quantity="10", location_allocations=[])
        result = ok(client.post(RECEIVE, json=payload))
        line = result["receipts"][0]["lines"][0]
        assert Decimal(line["rejected_quantity"]) == 10 and Decimal(line["effective_quantity"]) == 0
        from app.db import SessionLocal
        with SessionLocal() as db:
            assert db.scalar(select(func.count()).select_from(CartonInventoryMovement)) == 0


def test_manual_receipt_requires_inventory_and_does_not_grant_customer_order_access(monkeypatch):
    monkeypatch.setenv("AUTHZ_MODE", "enforce")
    with make_client(monkeypatch) as client:
        place = setup(client)
        row = issued_sample(client, customer_code="DICKIE")
        payload = manual_body(row, place)
        from app.db import SessionLocal
        from app.models.carton_procurement import CartonCustomer
        from app.models.carton_customer_assignment import CartonCustomerAssignment
        from app.models.auth import AuthUser
        from test_carton_supplier_portal import grant_supplier_permissions, PASSWORD
        with SessionLocal() as db:
            customer = db.scalar(select(CartonCustomer).where(CartonCustomer.factory_id == FACTORY, CartonCustomer.customer_code == "DICKIE"))
            admin_id = db.scalar(select(AuthUser.id).where(AuthUser.username == "admin"))
            db.add(CartonCustomerAssignment(factory_id=FACTORY, customer_id=customer.id, user_id=admin_id))
            db.commit()
        grant_supplier_permissions(permissions=("carton_procurement:read", "carton_procurement:receipt_write"))
        ok(client.post("/api/auth/login", json={"username": "supplier-test", "password": PASSWORD}))
        assert client.post(RECEIVE, json=payload).status_code == 403
        grant_supplier_permissions(permissions=("carton_procurement:inventory_write",))
        ok(client.post("/api/auth/login", json={"username": "supplier-test", "password": PASSWORD}))
        result = ok(client.post(RECEIVE, json=payload))
        assert result["receipts"][0]["status"] == "POSTED"
        assert ok(client.post(RECEIVE, json=payload)) == result
        assert client.post(ORDERS + "/" + row["order_no"] + "/cancel", json={**SCOPE,
            "expected_revision":row["revision"], "reason":"收料不授予订单更改权"}).status_code == 403
        for scope in ("OWN", "ALL"):
            ledger = ok(client.get("/api/carton-unified-orders", params={**SCOPE, "responsibility_scope":scope}))
            assert all(item["order"]["id"] != row["id"] for item in ledger["items"] if item.get("order"))
