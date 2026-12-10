"""Full shipment classification uses only a verified customer and posted evidence."""

from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.carton_master import CartonMasterRecord
from app.models.carton_procurement import CartonCustomer
from app.models.customer_order_ledger import OrderLedgerLine, OrderLedgerShipment, OrderLedgerShipmentReversal
from app.services.carton_schedule_shipments import full_shipment_rows


FACTORY = "huakang-a"
BUSINESS = "customer-center"
WAREHOUSE = "warehouse-master"


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    for model in (CartonCustomer, CartonMasterRecord, OrderLedgerLine, OrderLedgerShipment, OrderLedgerShipmentReversal):
        model.__table__.create(engine)
    with Session(engine) as session:
        session.add(CartonCustomer(
            id="warehouse-id", factory_id=FACTORY, customer_code=WAREHOUSE, customer_name="Customer",
            status="ACTIVE", created_by="test", created_at="2026-12-01",
            updated_by="test", updated_at="2026-12-01",
        ))
        bind(session)
        session.flush()
        yield session
    engine.dispose()


def bind(db, *, business=BUSINESS, warehouse=WAREHOUSE, owner="warehouse-id"):
    db.add(CartonMasterRecord(
        id=f"binding-{business}", factory_id=FACTORY, kind="BUSINESS_CUSTOMER",
        identity=f"binding-{business}", code=business, customer_code=warehouse, status="ACTIVE",
        data_json='{"customer_id": "' + owner + '"}', updated_at="2026-12-01",
    ))


def source(**fields):
    return {
        "schedule_customer_code": WAREHOUSE, "schedule_section": "PENDING",
        "contract_no": "", "customer_po": " ＰＯ-001 ", "item_no": " sku-01 ", "quantity": Decimal("100"),
    } | fields


def order(db, identifier="line", *, code=BUSINESS, factory=FACTORY, sku="SKU-01",
          po="PO-001", reference="another typed reference", amount=100, cached=0, status="active"):
    obj = OrderLedgerLine(
        id=identifier, factory_id=factory, customer_code=code, customer_name="Customer",
        identity_key=identifier, reference_no=reference, product_no=sku,
        quantity=amount, shipped_quantity=cached, status=status,
        data={"po_no": po}, created_at="2026-12-01", updated_at="2026-12-01",
    )
    db.add(obj)
    return obj


def ship(db, identifier, owner, amount, *, factory=FACTORY, reversed=False):
    db.add(OrderLedgerShipment(
        id=identifier, line_id=owner.id, factory_id=factory, idempotency_key=identifier, request_hash="synthetic",
        quantity=amount, ship_date="2026-12-01", document_no=identifier, note="", actor="test",
        created_at="2026-12-01",
    ))
    if reversed:
        db.add(OrderLedgerShipmentReversal(shipment_id=identifier, reason="test", actor="test", created_at="2026-12-01"))


def test_exact_bound_customer_po_and_sku_use_posted_events_excluding_reversal(db):
    line = order(db)
    ship(db, "one", line, 40)
    ship(db, "two", line, 60)
    ship(db, "reversed", line, 100, reversed=True)
    duplicate_in_other_factory = order(db, "elsewhere", factory="huakang-b")
    ship(db, "elsewhere", duplicate_in_other_factory, 100, factory="huakang-b")
    candidate = source()
    assert full_shipment_rows(db, FACTORY, [candidate]) == {id(candidate)}


@pytest.mark.parametrize("case", ["cache only", "partial", "reversed", "wrong factory event", "excess", "wrong order qty"])
def test_only_unreversed_full_quantity_is_evidence(db, case):
    line = order(db, cached=100, amount=101 if case == "wrong order qty" else 100)
    if case != "cache only":
        ship(db, "shipment", line, 50 if case == "partial" else 101 if case == "excess" else 100,
             factory="huakang-b" if case == "wrong factory event" else FACTORY, reversed=case == "reversed")
    assert full_shipment_rows(db, FACTORY, [source()]) == set()


@pytest.mark.parametrize("case", ["wrong customer", "wrong SKU", "only reference", "ambiguous", "cancelled", "duplicate source", "identified collision",
                                  "ambiguous binding", "unbound", "no PO", "has contract", "cancelled schedule"])
def test_uncertain_matches_stay_unproved(db, case):
    line = order(db, code="different" if case == "wrong customer" else BUSINESS,
                 sku="SKU-02" if case == "wrong SKU" else "SKU-01", po=None if case == "only reference" else "PO-001",
                 reference="PO-001", status="cancelled" if case == "cancelled" else "active")
    ship(db, "shipment", line, 100)
    rows = [source()]
    if case == "ambiguous":
        order(db, "also-same-order")
    if case == "duplicate source":
        rows.append(source())
    if case == "identified collision":
        rows.append(source(contract_no="known contract"))
    if case == "ambiguous binding":
        bind(db, business="other-customer")
    overrides = {
        "unbound": {"schedule_customer_code": ""},
        "no PO": {"customer_po": "", "source_reference": "PO-001"},
        "has contract": {"contract_no": "CONTRACT"},
        "cancelled schedule": {"schedule_section": "CANCELLED"},
    }
    rows[0].update(overrides.get(case, {}))
    assert full_shipment_rows(db, FACTORY, rows) == set()
