"""Isolated service transactions: never open configured data or use HTTP sockets."""
import json
from decimal import Decimal as D
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, event, select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import Base
from app.models.carton_procurement import CartonSupplier, CartonReceipt, CartonReceiptLine, CartonInventoryMovement as Movement, CartonAuditEvent as Audit, CartonClosing
from app.models.carton_positions import CartonPositionEntry
from app.models.carton_price_review import CartonPriceReview
from app.models.carton_special_requests import SpecialRequest, SpecialLine, SpecialShipment, SpecialShipmentLine, SpecialReceiptLink, SpecialVersion
from app.schemas.carton_procurement import CartonReceiptReverseRequest, CartonInventoryReversalRequest
from app.services import carton_special_requests as special, carton_special_stock as stock, carton_procurement as core, carton_positions as positions
from app.services.auth import AuthContext

FACTORY = "huaxing"
NOW = "2026-10-21T12:00:00+08:00"
USER = AuthContext(
    id="operator", username="operator", display_name="测试操作员", roles=(), role_codes=(),
    permissions=frozenset(f"carton_procurement:{action}" for action in (
        "read", "order_write", "inventory_write", "receipt_write", "order_adjust", "closing_manage",
    )),
    factory_scopes=(FACTORY,), department_scopes=("pmc-warehouse",),
)
REAL_DETAIL = special.detail


@pytest.fixture
def db(monkeypatch):
    engine = create_engine("sqlite://")
    @event.listens_for(engine, "connect")
    def foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")
    Base.metadata.create_all(engine)
    def locked_actor(db, user, factory):
        core._lock_receipt_factory(db, factory)
        return user  # IAM identity is synthetic; factory serialization/refresh is real.
    monkeypatch.setattr(special, "locked_actor", locked_actor)
    def allowed(user, factory, key):
        return factory == FACTORY and f"carton_procurement:{key}" in user.permissions

    monkeypatch.setattr(special, "allowed", allowed)
    monkeypatch.setattr(special, "notify", lambda *args, **kwargs: None)
    monkeypatch.setattr(core, "now_text", lambda: NOW)
    monkeypatch.setattr(core, "ensure_receipt_operation", lambda *args: None)
    monkeypatch.setattr(special.portal, "supplier_access", lambda db, user, factory: db.get(CartonSupplier, "supplier"))
    monkeypatch.setattr(special.portal, "supplier_permission", lambda user, permission, factory: factory in {FACTORY, "*"})
    from app.services import auth
    monkeypatch.setattr(auth, "authorization_decision", lambda *args: (True, "test-fixture"))
    from app.services import carton_customer_assignment
    monkeypatch.setattr(carton_customer_assignment, "authorization_decision", lambda user, permission, factory, department: (
        factory == FACTORY and permission in user.permissions, "test-fixture", (), "",
    ))
    monkeypatch.setattr(carton_customer_assignment, "allowed", allowed)
    def detail(db, user, factory, identifier, **kwargs):
        if kwargs.get("receiving"):
            return REAL_DETAIL(db, user, factory, identifier, mark_assets_by_order={}, **kwargs)
        row = db.get(SpecialRequest, identifier)
        return {key: getattr(row, key) for key in ("id", "request_no", "revision", "status")}

    monkeypatch.setattr(special, "detail", detail)
    with Session(engine, autoflush=False, expire_on_commit=False) as session:
        session.add(CartonSupplier(id="supplier", factory_id=FACTORY, supplier_code="HEYUAN-DONGKANG",
            supplier_name="测试供应商", status="ACTIVE", created_at=NOW, updated_at=NOW))
        session.commit()
        yield session
    engine.dispose()


def paper_input(**extra):
    return {"item_no": "TEST", "packaging_type": "外箱", "paper_quality": "A33", "specification": "20*10*8",
        "dimension_unit": "cm", "quantity": "100", "unit": "个", "mark_mode": "NONE", **extra}


def source(db, *, kind="SAMPLE", allocations=True, quantity="100", price="2", suffix="", at=NOW, supplier_id="supplier"):
    # Reconstruct a pre-cutover receipt. Historical rows are fixtures, not new
    # documents submitted to the current application.
    def historical(model, **data):
        db.execute(model.__table__.insert().values(**data))
        return db.get(model, data["id"])

    version_id = "version" + suffix
    row = historical(SpecialRequest, id="parent"+suffix, factory_id=FACTORY, supplier_id=supplier_id, request_no="SP-PARENT"+suffix,
        kind=kind, title="测试需求", requester_name="测试人", purpose="", required_date="2026-10-20", status="COMPLETED",
        revision=2, current_version_id=version_id, quote_version_id="", pricing_kind="FREE" if kind == "SUPPLIER_GIFT" else "CHARGEABLE", promised_date="2026-10-20",
        created_by=USER.id, created_at=at, updated_at=at, origin="SUPPLIER_EXTRA" if kind == "SUPPLIER_GIFT" else "INTERNAL")
    paper = historical(SpecialLine, id="paper"+suffix, factory_id=FACTORY, request_id=row.id, line_no=1,
        **{key: value for key, value in paper_input(quantity=D(quantity)).items() if key != "mark_mode"}, unit_price=D(price), mark_mode="NONE")
    historical(SpecialVersion, id=version_id, factory_id=FACTORY, request_id=row.id, revision=2, action="SEND",
        actor_id=USER.id, actor_name=USER.display_name, created_at=at,
        snapshot_json=special.pack({**special.snapshot(db, row), "supplier_document_after_acceptance": True}))
    shipment = historical(SpecialShipment, id="shipment"+suffix, factory_id=FACTORY, supplier_id=supplier_id, request_id=row.id,
        version_id=version_id, delivery_note_no="NOTE"+suffix, delivery_date="2026-10-20", created_by=USER.id, created_at=at)
    shipped = historical(SpecialShipmentLine, id="shipped"+suffix, factory_id=FACTORY, shipment_id=shipment.id, request_line_id=paper.id,
        quantity=D(quantity), snapshot_json=special.pack(special.line_out(paper) | {"kind": kind, "pricing_kind": row.pricing_kind,
            "customer_code": "", "customer_name": "", "request_no": row.request_no}))
    receipt = CartonReceipt(id="receipt"+suffix, factory_id=FACTORY, receipt_no="R1"+suffix, delivery_note_no="NOTE#SP"+suffix, delivery_date="2026-10-20",
        acceptance_date="2026-10-20", supplier_id=supplier_id, supplier_name_snapshot="测试供应商", status="POSTED", revision=2,
        created_by=USER.id, created_by_name=USER.display_name, confirmed_by=USER.id, confirmed_by_name=USER.display_name,
        created_at=at, updated_at=at, confirmed_at=at)
    db.add(receipt); db.flush()
    loc = positions.create_location(db, FACTORY, "测试仓", "A")
    marker = {"SAMPLE": "__SAMPLE__", "WORKSHOP_MISC": "__WORKSHOP_MISC__", "SUPPLIER_GIFT": "__SUPPLIER_GIFT__"}[kind]
    receipt_paper = CartonReceiptLine(id="receipt-paper"+suffix, factory_id=FACTORY, receipt_id=receipt.id, line_no=1, source_type="AD_HOC", order_line_id=None,
        customer_code=marker, customer_name="测试需求", contract_no="", item_no=paper.item_no, packaging_type=paper.packaging_type,
        paper_quality=paper.paper_quality, specification=core._unordered_specification(paper.specification, "cm"),
        delivered_quantity=D(quantity), received_quantity=D(quantity), damaged_quantity=0, rejected_quantity=0, unusable_quantity=0,
        effective_quantity=D(quantity), unit="个", unit_price=D(price), currency="CNY", location="",
        location_allocations_json=special.pack([{"location_id": loc.id, "quantity": quantity}]) if allocations else "[]")
    db.add(receipt_paper); db.flush()
    historical(SpecialReceiptLink, id="link"+suffix, factory_id=FACTORY, shipment_line_id=shipped.id, receipt_line_id=receipt_paper.id)
    movement = Movement(id="incoming"+suffix, **{key: getattr(receipt_paper, key) for key in ("factory_id", "order_line_id", "customer_code", "customer_name", "contract_no", "item_no", "packaging_type", "paper_quality", "specification", "unit", "unit_price", "currency")},
        movement_type="INBOUND", quantity=D(quantity), location="", document_no="NOTE"+suffix, source_type="RECEIPT", source_id=receipt.id,
        source_line_id=receipt_paper.id, actor_user_id=USER.id, actor_name=USER.display_name, occurred_at=at)
    positions.post(db, movement, allocations=[{"location_id": loc.id, "quantity": quantity}] if allocations else None)
    core._audit(db, USER, FACTORY, "RECEIPT_CONFIRMED", "carton_receipt", receipt.id)
    db.commit()
    db.expire_all()  # A browser GET reads persisted Numeric scales, as production does.
    return row, paper, receipt, receipt_paper, movement, loc


def archive_fixture(name):
    import gzip
    from pathlib import Path
    path = Path(__file__).parent / "fixtures" / "carton_archive_stock_0197.json.gz"
    return json.loads(gzip.decompress(path.read_bytes()))[name]


def archived_stock(db, name):
    """Load synthetic pre-0198 transactions captured from a65713d7, then install the cutover guards."""
    from app.models.carton_special_requests import archive_guard_statements
    tables = archive_fixture(name)
    conn = db.connection()
    assert not db.scalar(select(func.count()).select_from(SpecialRequest))
    for table in Base.metadata.sorted_tables:
        if table.name not in tables:
            continue
        columns, rows = tables[table.name]["columns"], tables[table.name]["rows"]
        assert set(columns) <= set(table.columns.keys())
        names = ", ".join(f'"{column}"' for column in columns)
        placeholders = ", ".join("?" for _ in columns)
        conn.exec_driver_sql(f'INSERT INTO "{table.name}" ({names}) VALUES ({placeholders})', [tuple(row) for row in rows])
    for statement in archive_guard_statements(conn.dialect.name):
        conn.exec_driver_sql(statement)
    assert not conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
    db.commit()
    return db.get(SpecialRequest, "parent")


def child_of(db, parent):
    return next(row for row in db.scalars(select(SpecialRequest).where(SpecialRequest.origin == stock.ORIGIN))
                if stock.replacement(db, row)["parent_request_id"] == parent.id)


def child_inbound(db, child):
    link = next(event for event in db.scalars(select(Audit).where(Audit.event_type == stock.LINK_EVENT))
                if json.loads(event.detail_json)["child_request_id"] == child.id)
    return db.scalars(select(Movement).where(Movement.source_type == "RECEIPT", Movement.source_line_id == link.entity_id)).one()


def test_internal_misc_workshop_is_optional_but_provided_invalid_id_rejected(db):
    from app.services import carton_master as carton_master_data
    assert carton_master_data.workshop_snapshot(db, FACTORY, "") == ""
    with pytest.raises(HTTPException):
        carton_master_data.workshop_snapshot(db, FACTORY, "wrong-factory-workshop")
    assert not db.scalar(select(SpecialRequest.id))


@pytest.mark.parametrize("kind", ["SAMPLE", "WORKSHOP_MISC"])
def test_archived_append_keeps_receipt_and_versions(db, kind):
    row = archived_stock(db, "append" if kind == "SAMPLE" else "append_misc")
    assert row.status == "PARTIALLY_RECEIVED" and db.get(CartonReceipt, "receipt").status == "POSTED"
    assert special.state_counts(db, row)[3]["paper"] == 100
    versions = list(db.scalars(select(SpecialVersion).where(SpecialVersion.request_id == row.id)))
    assert len(versions) >= 2 and sum(v.action == "ADJUSTED" for v in versions) == 1
    assert not special.flags(db, USER, row, False)["can_adjust"]
    assert db.scalar(select(func.count()).select_from(SpecialVersion)) == len(versions)


@pytest.mark.parametrize("kind", ["SAMPLE", "WORKSHOP_MISC"])
def test_archived_order_exposes_only_resource_permission(db, kind):
    row, *_ = source(db, kind=kind)
    flags = special.flags(db, USER, row, False)
    assert {key for key, enabled in flags.items() if enabled} == {"can_view_order_resources"}


def test_archived_replacement_debit_preserves_parent_demand(db):
    row = archived_stock(db, "open")
    child = child_of(db, row)
    debit = db.scalars(select(Movement).where(Movement.source_type == "SPECIAL_REPLENISHMENT")).one()
    assert child.origin == stock.ORIGIN and child.current_version_id and child.status == "SENT"
    assert debit.quantity == -20 and debit.order_line_id is None
    assert db.get(SpecialLine, "paper").quantity == 100 and special.state_counts(db, row)[3]["paper"] == 100
    assert stock.replacement_out(db, child)["parent_request_no"] == row.request_no
    assert not special.flags(db, USER, child, False)["can_undo_replenish"]
    assert db.scalar(select(func.count()).select_from(Movement)) == 2


def test_return_real_stock_and_exact_supplier_evidence_without_cancelling_demand(db):
    from app.services.carton_supplier_settlement import return_supplier, sources
    from app.services.carton_return_dates import dates
    row = archived_stock(db, "returned")
    paper = db.get(SpecialLine, "paper")
    movement = db.scalar(select(Movement).where(Movement.source_type == "SPECIAL_RETURN"))
    assert movement.source_type == "SPECIAL_RETURN" and movement.issue_kind == "RETURN"
    assert return_supplier(db, movement) == "supplier" and dates(db, FACTORY)[movement.id] == "2026-10-21"
    assert row.status == "COMPLETED" and paper.quantity == 100
    assert db.scalar(select(Audit.id).where(Audit.event_type == "RETURN_COLLABORATION_OPENED", Audit.entity_id == movement.id))


def test_unknown_cost_or_changed_parent_material_is_blocked(db):
    from app.models.carton_legacy_guards import continuation_guard_statements

    row, paper, *_ = source(db)
    for statement in continuation_guard_statements("sqlite"):
        db.connection().exec_driver_sql(statement)
    paper.specification = "99*99*99"
    with pytest.raises(IntegrityError, match="read only"):
        db.commit()
    db.rollback()
    assert not special.flags(db, USER, row, False)["can_return_stock"]


def test_parent_receipt_and_generic_replacement_debit_reversals_protected(db):
    row = archived_stock(db, "open")
    receipt = db.get(CartonReceipt, "receipt")
    debit_id = db.scalar(select(Movement.id).where(Movement.source_type == "SPECIAL_REPLENISHMENT"))
    with pytest.raises(HTTPException) as err:
        core.reverse_receipt(db, receipt.id, CartonReceiptReverseRequest(factory_id=FACTORY, expected_revision=receipt.revision, reason="核实原单收料冲销"), USER)
    assert err.value.status_code == 409
    with pytest.raises(HTTPException) as err:
        core.reverse_inventory_movement(db, debit_id, CartonInventoryReversalRequest(factory_id=FACTORY, reason="核实原单库存冲销"), USER)
    assert err.value.status_code == 409


def test_archived_reversal_retains_its_exact_debit(db):
    parent = archived_stock(db, "undone")
    child = child_of(db, parent)
    debit = db.scalars(select(Movement).where(Movement.source_type == "SPECIAL_REPLENISHMENT")).one()
    reversal = db.scalars(select(Movement).where(Movement.reversal_of_movement_id == debit.id)).one()
    assert child.status == "CANCELLED" and reversal.quantity == -debit.quantity == 20
    assert not stock.replacement_out(db, child)["can_undo"]
    assert db.scalar(select(func.count()).select_from(Movement)) == 3


@pytest.mark.parametrize("responsibility,price", [("SUPPLIER", None), ("OWN", "3")])
def test_real_child_receiving_restores_cost_or_payable_with_exact_link(db, responsibility, price):
    from app.services.carton_inventory_valuation import load_valuation
    from app.services.carton_supplier_settlement import sources
    row = archived_stock(db, "manual" if responsibility == "SUPPLIER" else "own")
    child = child_of(db, row)
    event = db.scalar(select(Audit).where(Audit.event_type == stock.LINK_EVENT))
    assert event and json.loads(event.detail_json)["child_request_id"] == child.id
    linked_line = db.get(CartonReceiptLine, event.entity_id)
    rendered = core.receipt_out(db, db.get(CartonReceipt, linked_line.receipt_id)).model_dump(mode="json")
    displayed = next(item for item in rendered["lines"] if item["id"] == linked_line.id)
    assert displayed["child_request_id"] == child.id and displayed["parent_request_id"] == row.id
    assert displayed["replenishment_issue_id"] is None  # Never fabricate a formal issue.
    assert D(displayed["settlement_unit_price"]) == (0 if responsibility == "SUPPLIER" else 3)
    valuation = load_valuation(db, FACTORY)
    inbound = db.scalar(select(Movement).where(Movement.source_line_id == linked_line.id))
    assert not valuation.errors and valuation.amounts[inbound.id] == (40 if responsibility == "SUPPLIER" else 60)
    review = db.scalar(select(CartonPriceReview).where(CartonPriceReview.receipt_line_id == linked_line.id))
    payable, *_ = sources(db, FACTORY, "supplier", "2026-10", "CNY")
    child_payable = [item for item in payable if item.get("source_key") == "RECEIPT:" + linked_line.id]
    assert (not review and not child_payable) if responsibility == "SUPPLIER" else (review and len(child_payable) == 1)
    if responsibility == "SUPPLIER":
        from app.services.carton_price_correction import source as correction_source
        correction = correction_source(db, FACTORY, linked_line.id)
        assert correction["payable"] == 0 and correction["original_supplier_price"] is None
        assert correction["invalid"]
        from app.services.carton_settlement_collaboration import build
        projection = build(db, FACTORY, "supplier", "2026-10", "CNY", payable, "test")
        entry = next(item for item in projection["unsettled_shipments"] if item["document_no"] == "FREE-MANUAL")
        assert entry["reason"] == "供应商责任补单，恢复库存成本，不计应结"
        assert entry["original_unit_price"] is None
    assert not stock.replacement_out(db, child)["can_undo"]


def test_repeated_partial_returns_keep_distinct_debit_identity(db):
    parent = archived_stock(db, "returned")
    returns = list(db.scalars(select(Movement).where(Movement.source_type == "SPECIAL_RETURN")))
    assert len({movement.source_line_id for movement in returns}) == 2
    assert sorted(m.quantity for m in returns) == [-15, -10]
    assert sum(m.quantity for m in db.scalars(select(Movement))) == 75


def test_one_return_can_debit_two_original_bins_without_source_collision(db):
    parent = archived_stock(db, "bins")
    debits = list(db.scalars(select(Movement).where(Movement.source_type == "SPECIAL_RETURN")))
    assert len({m.source_line_id for m in debits}) == 2
    entries = list(db.scalars(select(CartonPositionEntry).where(CartonPositionEntry.movement_id.in_([m.id for m in debits]))))
    assert len({entry.location_id for entry in entries}) == 2
    assert sum(m.quantity for m in debits) == -20


@pytest.mark.parametrize("factory", ["huakang-a", "invalid-factory"])
def test_archived_source_is_scoped_to_factory(db, factory):
    row, *_ = source(db)
    with pytest.raises(HTTPException) as error: special.access(db, USER, factory, row.id)
    assert error.value.status_code in {403, 404, 422}


def lock_inventory(db, customer="__SAMPLE__"):
    db.add(CartonClosing(id="closing", factory_id=FACTORY, period="2026-10", customer_code=customer, customer_name="测试需求",
        opening_quantity=0, inbound_quantity=100, outbound_quantity=0, adjustment_quantity=0, ending_quantity=100,
        ending_amount=200, currency="CNY", status="LOCKED", revision=1, generated_by=USER.id,
        generated_by_name=USER.display_name, generated_at=NOW))
    db.commit()


def confirm_supplier_month(db):
    from app.models.carton_supplier_settlement import CartonSupplierSettlement
    db.add(CartonSupplierSettlement(id="settlement", factory_id=FACTORY, supplier_id="supplier", period="2026-10", currency="CNY",
        version=1, revision=1, status="CONFIRMED", source_fingerprint="test", created_at=NOW, updated_at=NOW, created_by=USER.id))
    db.commit()


@pytest.mark.parametrize("lock", [lock_inventory, confirm_supplier_month])
def test_month_lock_is_visible_and_blocks_dedicated_undo(db, lock):
    row = archived_stock(db, "open")
    child = child_of(db, row)
    lock(db)
    evidence = stock.replacement_out(db, child)
    assert evidence["blockers"] and not evidence["can_undo"]
    assert child.status == "SENT"


@pytest.mark.parametrize("correction_before_receipt", [False, True])
def test_real_receipt_links_propagate_later_exact_cost_correction_once(db, correction_before_receipt):
    from app.services.carton_inventory_valuation import load_valuation
    row = archived_stock(db, "before" if correction_before_receipt else "after")
    replacement_inbound = child_inbound(db, child_of(db, row))
    valuation = load_valuation(db, FACTORY)
    assert not valuation.errors and valuation.amounts[replacement_inbound.id] == 80
    assert db.scalar(select(func.count()).select_from(CartonPriceReview).where(CartonPriceReview.receipt_line_id == replacement_inbound.source_line_id)) == 0
    from app.services.carton_supplier_settlement import sources
    assert all(item.get("source_key") != "RECEIPT:" + replacement_inbound.source_line_id for item in sources(db, FACTORY, "supplier", "2026-10", "CNY")[0])


def test_real_multi_generation_supplier_replacement_restores_cost_recursively(db):
    from app.services.carton_inventory_valuation import load_valuation
    row = archived_stock(db, "chain")
    child = child_of(db, row)
    grandchild = child_of(db, child)
    new_inbound = child_inbound(db, grandchild)
    result = load_valuation(db, FACTORY)
    assert not result.errors and result.amounts[new_inbound.id] == 30
    assert stock.replacement(db, grandchild)["parent_request_id"] == child.id


def test_completed_append_preserves_existing_workshop_identity(db):
    row = archived_stock(db, "workshop")
    assert row.workshop_id == "legacy-workshop" and not special.flags(db, USER, row, False)["can_adjust"]


def test_receipt_reversal_and_exact_original_note_reentry_keep_replacement_cost(db):
    from app.services.carton_inventory_valuation import load_valuation
    row = archived_stock(db, "reentry")
    child = child_of(db, row)
    valuation = load_valuation(db, FACTORY)
    assert not valuation.errors and child.status == "COMPLETED"
    assert len(list(db.scalars(select(Audit).where(Audit.event_type == stock.LINK_EVENT)))) == 2
    assert sum(valuation.amounts.values()) == 200


def test_optional_legacy_own_link_price_remains_unknown_in_public_history():
    from app.services.carton_replenishment_receipts import public_link
    value = public_link({"responsibility": "OWN", "child_request_id": "child"})
    assert value["settlement_unit_price"] is None and value["child_request_id"] == "child"


@pytest.mark.parametrize("manual", [True, False])
def test_external_special_feedback_and_unified_note_show_free_settlement_not_stock_cost(db, monkeypatch, manual):
    from app.services import carton_unified_deliveries
    from app.services.carton_price_correction import source as correction_source
    row = archived_stock(db, "manual" if manual else "supplier")
    child = child_of(db, row)
    inbound = child_inbound(db, child)
    # Run the production special detail and unified note projections, bypassing
    # only unrelated mark-library discovery in this isolated stock fixture.
    def actual_detail(db, user, factory, identifier, **kwargs):
        return REAL_DETAIL(db, user, factory, identifier, mark_assets_by_order={}, **kwargs)
    monkeypatch.setattr(special, "detail", actual_detail)
    external = special.detail(db, USER, FACTORY, child.id, external=True)
    internal = special.detail(db, USER, FACTORY, child.id)
    supplier_paper = external["shipments"][0]["receipts"][0]["lines"][0]
    internal_paper = internal["shipments"][0]["receipts"][0]["lines"][0]
    assert D(supplier_paper["unit_price"]) == 0
    assert D(internal_paper["unit_price"]) == 2 and inbound.unit_price == 2
    projected = carton_unified_deliveries.project(db, USER, FACTORY,
        "SPECIAL:" + external["shipments"][0]["id"], external=True)
    assert D(projected["receipts"][0]["lines"][0]["unit_price"]) == 0
    assert projected["lines"][0]["delivery_unit_price"] is None if manual else D(projected["lines"][0]["delivery_unit_price"]) == 0
    by_line, evidence = special.settlement_evidence(db, FACTORY, child.supplier_id, "2026-10")
    assert by_line[inbound.source_line_id]["unit_price"] == "0"
    assert by_line[inbound.source_line_id]["original_unit_price"] is None if manual else D(by_line[inbound.source_line_id]["original_unit_price"]) == 0
    current = correction_source(db, FACTORY, inbound.source_line_id)
    assert current["payable"] == 0
    assert current["original_supplier_price"] is None if manual else D(current["original_supplier_price"]) == 0
    frozen = db.scalar(select(SpecialShipmentLine).join(SpecialShipment, SpecialShipment.id == SpecialShipmentLine.shipment_id)
        .where(SpecialShipment.request_id == child.id))
    assert D(json.loads(frozen.snapshot_json)["unit_price"]) == 0  # Carrying cost was never copied into vendor evidence.


def issue_from_pool(db, source_movement, location, quantity, reason="测试领用"):
    from app.schemas.carton_procurement import CartonInventoryMovementCreate

    return core.create_inventory_movement(db, CartonInventoryMovementCreate(
        factory_id=FACTORY, request_id=uuid4().hex, reference_movement_id=source_movement.id,
        movement_type="OUTBOUND", issue_kind="USAGE", quantity=quantity, location_id=location.id,
        document_no="WORKSHOP-ISSUE", reason=reason,
    ), USER)


def add_legacy_receipt_to_pool(db, incoming, loc):
    fields = ("factory_id", "order_line_id", "customer_code", "customer_name", "contract_no", "item_no",
              "packaging_type", "paper_quality", "specification", "unit", "unit_price", "currency")
    legacy = Movement(id="legacy-in", **{key: getattr(incoming, key) for key in fields},
        movement_type="INBOUND", quantity=D(10), location="", document_no="LEGACY-ONLY",
        source_type="RECEIPT", source_id="legacy-receipt", source_line_id="legacy-line",
        actor_user_id=USER.id, actor_name=USER.display_name, occurred_at="2026-10-21T13:00:00+08:00")
    positions.post(db, legacy, location_id=loc.id)
    db.commit()


@pytest.mark.parametrize("returned_at", ["13:00:00", "13:10:00"])
def test_misc_workshop_return_keeps_original_order(db, monkeypatch, returned_at):
    from app.services.carton_inventory_report import inventory_report
    from app.services.carton_workshop_returns import return_to_stock
    from app.schemas.carton_procurement import CartonWorkshopReturnRequest

    row, _, _, _, incoming, loc = source(db, kind="WORKSHOP_MISC")
    monkeypatch.setattr(core, "now_text", lambda: "2026-10-22T13:00:00+08:00")
    issue = issue_from_pool(db, incoming, loc, "15", reason="生产领用")
    monkeypatch.setattr(core, "now_text", lambda: f"2026-10-22T{returned_at}+08:00")
    entry = return_to_stock(db, issue.id, CartonWorkshopReturnRequest(
        factory_id=FACTORY, request_id=uuid4().hex, expected_remaining=15, quantity=5, reason="车间余料"), USER)
    report = inventory_report(db, FACTORY, search="SP-PARENT", date_from="2026-10-22", date_to="2026-10-22")
    summary, = report.order_rows
    assert (summary.opening_quantity, summary.outbound_quantity, summary.ending_quantity,
            summary.current_usage_quantity) == (100, 10, 90, 10)
    assert not summary.balance_unconfirmed and not summary.positions_shared
    assert [D(part["quantity"]) for part in summary.current_positions] == [90]
    assert {m.id for m in report.movements if m.source_request.id == row.id} == {issue.id, entry.id}


def test_inventory_report_finds_received_misc_request_by_actual_number(db, monkeypatch):
    from app.services.carton_inventory_report import inventory_report
    from app.services.carton_order_timeline import order_timeline

    row, _, _, _, incoming, loc = source(db, kind="WORKSHOP_MISC")
    before = inventory_report(db, FACTORY, search="sp-parent")
    assert len(before.order_rows) == 1
    assert before.order_rows[0].source_request.request_no == row.request_no
    assert before.order_rows[0].source_request.kind == "WORKSHOP_MISC"
    assert (before.order_rows[0].inbound_quantity, before.order_rows[0].outbound_quantity,
            before.order_rows[0].ending_quantity) == (100, 0, 100)

    monkeypatch.setattr(core, "now_text", lambda: "2026-10-22T13:00:00+08:00")
    issue = issue_from_pool(db, incoming, loc, "15")
    report = inventory_report(db, FACTORY, search="SP-PARENT", date_from="2026-10-22", date_to="2026-10-22")
    assert len(report.order_rows) == 1
    summary = report.order_rows[0]
    assert (summary.opening_quantity, summary.inbound_quantity, summary.outbound_quantity,
            summary.ending_quantity, summary.current_usage_quantity) == (100, 0, 15, 85, 15)
    assert not summary.balance_unconfirmed and not summary.positions_shared
    assert [D(part["quantity"]) for part in summary.current_positions] == [85]
    assert [(move.id, move.source_request.id) for move in report.movements] == [(issue.id, row.id)]
    timeline = order_timeline(db, FACTORY, inventory_key=summary.key).events
    assert [(event.event_type, D(event.quantity_change)) for event in timeline if event.quantity_change] == [
        ("INBOUND", 100), ("OUTBOUND", -15)]
    assert not inventory_report(db, "huadeng", search="SP-PARENT").order_rows


def test_inventory_report_keeps_mixed_request_stock_and_unattributed_issues_separate(db, monkeypatch):
    from app.services.assistant.cartons import inventory_out, totals
    from app.services.carton_inventory_report import inventory_report
    from app.services.carton_order_timeline import order_timeline

    parent = archived_stock(db, "mixed")
    child = child_of(db, parent)
    child_receipt = child_inbound(db, child)
    issue = db.scalars(select(Movement).where(Movement.source_type == "MANUAL")).one()
    complete = inventory_report(db, FACTORY, search="TEST")
    summaries = {item.source_request.id if item.source_request else item.unattributed: item for item in complete.order_rows}
    assert set(summaries) == {parent.id, child.id, True, False}
    assert (summaries[parent.id].inbound_quantity, summaries[parent.id].outbound_quantity) == (100, 20)
    assert (summaries[child.id].inbound_quantity, summaries[child.id].outbound_quantity) == (20, 0)
    assert (summaries[False].inbound_quantity, summaries[True].outbound_quantity) == (10, 7)
    assert len(complete.movements) == 5
    assert sum(item.ending_quantity for item in complete.order_rows) == 103
    assert all(item.positions_shared and not item.current_positions for item in summaries.values())
    assert summaries[parent.id].balance_unconfirmed and summaries[child.id].balance_unconfirmed

    earlier = inventory_report(db, FACTORY, search=parent.request_no, date_to="2026-10-21")
    assert earlier.order_rows[0].ending_quantity == 80 and not earlier.order_rows[0].balance_unconfirmed
    later = inventory_report(db, FACTORY, search=parent.request_no, date_from="2026-10-23")
    assert later.order_rows[0].opening_unconfirmed and later.order_rows[0].balance_unconfirmed
    selected = inventory_report(db, FACTORY, search=child.request_no)
    assert [row.source_request.id for row in selected.order_rows] == [child.id]
    assert [row.id for row in selected.movements] == [child_receipt.id]
    assert {event.id for event in order_timeline(db, FACTORY, inventory_key=summaries[True].key).events} == {
        f"movement:{issue.id}"}
    assistant = inventory_out(selected.order_rows[0])
    assert assistant["source_request_no"] == child.request_no
    assert assistant["ending_quantity"] is None and assistant["available_quantity"] is None
    assert totals([assistant], "inventory", {})["ending_quantity[个]"]["status"] == "unknown"


def test_inventory_report_reverses_special_debits_with_the_original_request(db, monkeypatch):
    from app.services.carton_inventory_report import inventory_report

    parent = archived_stock(db, "undone")
    debit = db.scalars(select(Movement).where(Movement.source_type == "SPECIAL_REPLENISHMENT")).one()
    report = inventory_report(db, FACTORY, search=parent.request_no, date_from="2026-10-22")
    assert len(report.order_rows) == 1
    row = report.order_rows[0]
    assert (row.opening_quantity, row.inbound_quantity, row.outbound_quantity, row.ending_quantity) == (80, 0, -20, 100)
    assert not row.balance_unconfirmed
    movement = report.movements[0]
    assert movement.source_request.id == parent.id and movement.flow_category == "OUTBOUND"
    assert movement.reversal_of_movement_id == debit.id


def test_inventory_report_timeline_keeps_single_source_and_mixed_pool_relocations(db, monkeypatch):
    from app.schemas.carton_positions import PositionTransfer
    from app.services.carton_inventory_report import inventory_report
    from app.services.carton_order_timeline import order_timeline

    parent, _, _, _, incoming, loc = source(db, kind="WORKSHOP_MISC")
    target = positions.create_location(db, FACTORY, "测试仓", "B")

    def move(at, note):
        monkeypatch.setattr(core, "now_text", lambda: at)
        current = next(row for row in positions.position_balances(db, FACTORY) if row.location_id == loc.id)
        positions.transfer(db, PositionTransfer(factory_id=FACTORY, request_id=uuid4().hex,
            position_key=current.position_key, expected_position_revision=current.position_revision,
            location_id=target.id, quantity=D(5), note=note), USER)

    move("2026-10-21T12:30:00+08:00", "单一来源调仓")
    add_legacy_receipt_to_pool(db, incoming, loc)
    move("2026-10-21T14:00:00+08:00", "混存后调仓")

    row = inventory_report(db, FACTORY, search=parent.request_no).order_rows[0]
    assert (row.inbound_quantity, row.outbound_quantity, row.ending_quantity) == (100, 0, 100)
    factory_moves = [event for event in order_timeline(db, FACTORY).events
                     if event.event_type == "INVENTORY_LOCATION_CHANGED"]
    assert [event.reason for event in factory_moves] == ["单一来源调仓", "混存后调仓"]
    assert all(event.quantity_change is None for event in factory_moves)
    assert factory_moves[0].inventory_key == row.key
    assert factory_moves[1].inventory_key.endswith('"UNATTRIBUTED"]')
    assert "调仓归属待核对" in factory_moves[1].description
    order_moves = [event for event in order_timeline(db, FACTORY, inventory_key=row.key).events
                   if event.event_type == "INVENTORY_LOCATION_CHANGED"]
    assert [event.reason for event in order_moves] == ["单一来源调仓"]


def test_inventory_report_starts_new_attribution_after_mixed_pool_is_emptied(db, monkeypatch):
    from app.services.carton_inventory_report import inventory_report
    from app.services.carton_order_timeline import order_timeline

    first, _, _, _, incoming, loc = source(db, kind="WORKSHOP_MISC", quantity="10")
    source(db, kind="WORKSHOP_MISC", quantity="10", suffix="-B", at="2026-10-21T13:00:00+08:00")
    monkeypatch.setattr(core, "now_text", lambda: "2026-10-22T09:00:00+08:00")
    ambiguous = issue_from_pool(db, incoming, loc, "20")
    resumed, _, _, _, resumed_in, _ = source(
        db, kind="WORKSHOP_MISC", quantity="10", suffix="-C", at="2026-10-23T09:00:00+08:00")
    monkeypatch.setattr(core, "now_text", lambda: "2026-10-24T09:00:00+08:00")
    certain = issue_from_pool(db, resumed_in, loc, "3")

    report = inventory_report(db, FACTORY, search=resumed.request_no, date_from="2026-10-24")
    summary = report.order_rows[0]
    assert (summary.opening_quantity, summary.outbound_quantity, summary.ending_quantity) == (10, 3, 7)
    assert not summary.opening_unconfirmed and not summary.balance_unconfirmed
    assert summary.current_usage_quantity == 3 and summary.current_usage_status == "PARTIAL"
    assert not summary.positions_shared and [D(item["quantity"]) for item in summary.current_positions] == [7]
    assert [move.id for move in report.movements] == [certain.id]
    timeline = order_timeline(db, FACTORY, inventory_key=summary.key)
    assert [(D(event.quantity_before), D(event.quantity_after)) for event in timeline.events if event.quantity_change] == [
        (0, 10), (10, 7)]
    assert inventory_report(db, FACTORY, search=first.request_no).order_rows[0].balance_unconfirmed
    assert next(item for item in inventory_report(db, FACTORY).movements if item.id == ambiguous.id).unattributed


@pytest.mark.parametrize("external", [False, True])
def test_archived_delivery_list_batches_distinct_requests_and_matches_single_notes(db, monkeypatch, external):
    from app.services import carton_unified_deliveries as deliveries
    from app.services.carton_source_links import delivery_ids

    archived_stock(db, "chain")
    monkeypatch.setattr(special, "detail", REAL_DETAIL)
    notes = list(db.scalars(select(SpecialShipment.id)))
    assert len(notes) == 3
    groups = delivery_ids(db, FACTORY)
    assert any(note in groups for note in notes)
    identifiers = {groups.get(note, "SPECIAL:" + note) for note in notes}
    expected = {key: deliveries.project(db, USER, FACTORY, key, external=external) for key in identifiers}
    db.expunge_all()
    statements = []

    def count_selects(connection, cursor, statement, parameters, context, many):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    event.listen(db.bind, "before_cursor_execute", count_selects)
    try:
        result = deliveries.workspace(db, USER, FACTORY, external=external)
    finally:
        event.remove(db.bind, "before_cursor_execute", count_selects)
    assert {row["id"]: row for row in result["items"]} == expected
    assert len(statements) <= 35
