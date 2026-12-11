"""Legacy Jakks SO references must not turn exact PO retries into new orders."""
from copy import deepcopy
from decimal import Decimal

from fastapi import HTTPException
import pytest
from sqlalchemy import select

from app.schemas.customer_order_ledger import AmendIn
from app.services import customer_order_ledger as ledger
from test_customer_order_ledger import db, engine, ship_body


PO_NAME = "Example Jakks contract.pdf"
PO_CONTENT = b"synthetic Jakks PO: stable original bytes"


def detail(source_line=None, **changes):
    row = {
        "id": f"jakks-{source_line or 1}",
        "row_role": "detail",
        "reference_no": "00800",
        "contract_no": "CN-000492",
        "po_no": "PO-002903",
        "product_no": "00927-A",
        "customer_name": "Example Retailer",
        "received_date": "2026-11-18",
        "requested_ship_date": "2027-02-19",
        "quantity": "120",
        "units_per_carton": "6",
        "carton_count": "20",
        "unit_price_usd": "3.1255",
        "amount_usd": "375.06",
        "packaging": "Use approved label",
        "source_po_file_name": PO_NAME,
        "issues": [],
        "lineage": {"reference_no": "PO"},
    }
    if source_line is not None:
        row.update(
            reference_no=f"00800-{source_line}",
            confirmation_no="00800",
            source_line_no=str(source_line),
            received_date="2026-12-11",
            order_type="正单",
        )
        row["lineage"]["source_line_no"] = f"PO Line#: {source_line}"
    return {**row, **changes}


def save(db, *rows, files=None, kind="formal", factory="huadeng", customer="jakks", controls=None):
    if files is None:
        files = [(PO_NAME, PO_CONTENT, kind)]
    result = ledger.import_preview(
        db,
        preview={"factory_id": factory, "customer_code": customer, "rows": list(rows)},
        files=files,
        source_kind=kind,
        actor="test",
        reason="本地核对订单",
        controls=controls or {},
    )
    db.commit()
    return result


def own_line(db, result):
    item, = result["items"]
    return ledger.get_line(db, item["factory_id"], item["id"])


def test_original_jakks_batch_reuses_early_bare_so_and_preserves_shipments(db):
    old = detail()
    control = detail(
        2, reference_no="00900-2", confirmation_no="00900",
        contract_no="CN-000493", po_no="PO-002904", product_no="00928-B",
    )
    first = save(db, old, control)
    assert first["created_count"] == 2
    old_id, control_id = (item["id"] for item in first["items"])
    line = ledger.get_line(db, "huadeng", old_id)
    ledger.publish(db, line, ["pmc"], "test")
    ledger.ship(db, line, ship_body(line, qty="6"), "test")
    db.commit()
    expected_data = deepcopy(line.data)
    expected_revision = line.revision

    for rows in ((detail(1), control), (detail(1),)):
        retry = save(db, *rows)
        assert retry["created_count"] == 0
        assert retry["existing_count"] == len(rows)
        assert {item["id"] for item in retry["items"]} == (
            {old_id, control_id} if len(rows) == 2 else {old_id}
        )

    assert save(db, old)["items"][0]["id"] == old_id
    assert line.reference_no == "00800"
    assert line.data == expected_data
    assert (line.version, line.revision, line.shipped_quantity) == (1, expected_revision, Decimal("6"))
    assert len(db.scalars(select(ledger.Version).where(ledger.Version.line_id == old_id)).all()) == 1
    assert len(db.scalars(select(ledger.Dispatch).where(ledger.Dispatch.line_id == old_id)).all()) == 1
    shipment, = db.scalars(select(ledger.Shipment).where(ledger.Shipment.line_id == old_id)).all()
    assert shipment.quantity == Decimal("6")
    assert len(db.scalars(select(ledger.Line)).all()) == 2


@pytest.mark.parametrize("change", [
    "other bytes", "other filename", "unlinked source", "other kind", "other factory",
    "other customer", "other contract", "other customer PO", "other SKU", "other quantity",
    "other price", "other ship date", "manual packaging", "saved manual edit",
])
def test_legacy_match_cannot_consume_different_order_or_overwrite_old_facts(db, change):
    old_files = [] if change == "unlinked source" else None
    previous = own_line(db, save(db, detail(), files=old_files))
    if change == "saved manual edit":
        ledger.amend(db, previous, AmendIn(
            expected_revision=previous.revision, quantity="120",
            requested_ship_date="2027-02-19", note="人工保留的出货备注", reason="来自已核对的邮件",
        ), "test")
        db.commit()
    before = deepcopy(previous.data)
    revision = previous.revision
    version = previous.version

    changes = {
        "other filename": {"source_po_file_name": "Renamed contract.pdf"},
        "other contract": {"contract_no": "CN-000499"},
        "other customer PO": {"po_no": "PO-002999"},
        "other SKU": {"product_no": "00927-B"},
        "other quantity": {"quantity": "126", "carton_count": "21", "amount_usd": "393.813"},
        "other price": {"unit_price_usd": "3.1256", "amount_usd": "375.072"},
        "other ship date": {"requested_ship_date": "2027-02-20"},
        "manual packaging": {"packaging": "人工修改的包装"},
    }
    current = detail(1, **changes.get(change, {}))
    kind = "supplementary" if change == "other kind" else "formal"
    incoming = [(current["source_po_file_name"], b"changed PO bytes" if change == "other bytes" else PO_CONTENT, kind)]
    controls = {"manual_overrides": [{"field": "packaging", "value": current["packaging"]}]} if change == "manual packaging" else None
    result = save(
        db, current, files=incoming, kind=kind, controls=controls,
        factory="huaxing" if change == "other factory" else "huadeng",
        customer="goliath" if change == "other customer" else "jakks",
    )
    assert result["created_count"] == 1
    assert result["items"][0]["id"] != previous.id
    assert previous.data == before
    assert (previous.version, previous.revision) == (version, revision)


def assert_ambiguous_po_requires_review(db, *rows):
    with pytest.raises(HTTPException) as exc:
        save(db, *rows)
    assert exc.value.status_code == 409
    db.rollback()


def test_two_separate_po_line_retries_never_share_one_bare_so(db):
    previous = own_line(db, save(db, detail()))
    first = save(db, detail(1))
    assert first["created_count"] == 0
    assert first["items"][0]["id"] == previous.id

    assert_ambiguous_po_requires_review(db, detail(2))
    for _ in range(2):
        retry = save(db, detail(1))
        assert retry["created_count"] == 0
        assert retry["items"][0]["id"] == previous.id
    assert len(db.scalars(select(ledger.Line)).all()) == 1


def test_two_identical_physical_lines_in_one_batch_do_not_guess_old_so(db):
    previous = own_line(db, save(db, detail()))
    before = deepcopy(previous.data)

    assert_ambiguous_po_requires_review(db, detail(1), detail(2))
    assert previous.data == before
    assert len(db.scalars(select(ledger.Line)).all()) == 1


def test_existing_legacy_line_and_distinct_sibling_both_survive_import(db):
    previous = own_line(db, save(db, detail()))
    different_sibling = detail(2, quantity="126", carton_count="21", amount_usd="393.813")
    result = save(db, detail(1), different_sibling)
    assert result["created_count"] == 1
    assert result["existing_count"] == 1
    assert result["items"][0]["id"] == previous.id
    assert result["items"][1]["id"] != previous.id
    assert {line.quantity for line in db.scalars(select(ledger.Line))} == {Decimal("120"), Decimal("126")}


def test_direct_current_identity_wins_if_legacy_row_already_coexists(db):
    current = detail(1)
    current_line = own_line(db, save(db, current))
    legacy_line = own_line(db, save(db, detail()))

    result = save(db, current)
    assert result["created_count"] == 0
    assert result["items"][0]["id"] == current_line.id
    assert save(db, detail())["items"][0]["id"] == legacy_line.id
    assert len(db.scalars(select(ledger.Line)).all()) == 2


@pytest.mark.parametrize("correct_legacy_conversion", [True, False])
def test_old_hkd_only_price_is_reused_only_when_original_usd_proves_conversion(db, correct_legacy_conversion):
    old = detail(unit_price_hkd=16.6625, amount_hkd=1999.50 if correct_legacy_conversion else 1999.51)
    del old["unit_price_usd"], old["amount_usd"]
    previous = own_line(db, save(db, old))
    saved_prices = {field: previous.data.get(field) for field in ("unit_price_hkd", "amount_hkd", "unit_price_usd")}
    current = detail(
        1, _huadeng_source_currency="USD", unit_price_usd="2.15", amount_usd="258",
        unit_price_hkd="16.8775", amount_hkd="2025.30",
    )
    current["lineage"]["unit_price_hkd"] = "原单USD单价 · 按接单表P1汇率换算，保留单价精度"

    replay = save(db, current)
    assert replay["created_count"] == (0 if correct_legacy_conversion else 1)
    assert (replay["items"][0]["id"] == previous.id) == correct_legacy_conversion
    assert {field: previous.data.get(field) for field in saved_prices} == saved_prices
    assert previous.version == 1


def test_receipt_does_not_admit_changed_source_for_previously_matched_line(db):
    previous = own_line(db, save(db, detail()))
    proved = save(db, detail(1))
    assert proved["created_count"] == 0
    changed = save(db, detail(1), files=[(PO_NAME, b"new PO bytes", "formal")])
    assert changed["created_count"] == 1
    assert changed["items"][0]["id"] != previous.id
    proved_again = save(db, detail(1))
    assert proved_again["created_count"] == 0
    assert proved_again["items"][0]["id"] == previous.id


def test_original_old_row_is_reused_after_a_different_modern_row_is_saved(db):
    previous = own_line(db, save(db, detail()))
    edited = detail(1, packaging="Updated label for another delivery")
    controls = {"manual_overrides": [{
        "row_id": edited["id"], "issue_key": "packaging-edit", "field": "packaging", "value": edited["packaging"],
    }]}
    modern = own_line(db, save(db, edited, controls=controls))

    for _ in range(2):
        replay = save(db, detail(1))
        assert (replay["created_count"], replay["existing_count"]) == (0, 1)
        assert replay["items"][0]["id"] == previous.id
    assert save(db, edited, controls=controls)["items"][0]["id"] == modern.id
    assert previous.data["packaging"] == detail()["packaging"]
    assert modern.data["packaging"] == edited["packaging"]
    assert len(db.scalars(select(ledger.Line)).all()) == 2


def test_matching_modern_source_variant_takes_precedence_over_legacy_row(db):
    previous = own_line(db, save(db, detail()))
    modern = own_line(db, save(db, detail(1, packaging="Separate delivery label")))
    original = detail(1)
    controls = {"manual_overrides": [{
        "row_id": original["id"], "issue_key": "packaging-edit", "field": "packaging", "value": original["packaging"],
    }]}
    variant = own_line(db, save(db, original, controls=controls))

    replay = save(db, original)
    assert replay["created_count"] == 0
    assert replay["items"][0]["id"] == variant.id
    assert {previous.id, modern.id, variant.id} == set(db.scalars(select(ledger.Line.id)).all())


@pytest.mark.parametrize("manual_side", ["historical", "current", "both"])
def test_batch_manual_override_does_not_block_another_proven_legacy_row(db, manual_side):
    old_edited = detail(id="old-1")
    old_untouched = detail(id="old-2", product_no="00928-B")
    historical_controls = {"manual_overrides": [{
        "row_id": old_edited["id"], "issue_key": "old-packaging",
        "field": "packaging", "value": old_edited["packaging"],
    }]} if manual_side in {"historical", "both"} else None
    saved = save(db, old_edited, old_untouched, controls=historical_controls)
    edited_id, untouched_id = (item["id"] for item in saved["items"])
    old_untouched_data = deepcopy(ledger.get_line(db, "huadeng", untouched_id).data)

    current_edited = detail(1)
    current_untouched = detail(2, product_no="00928-B")
    current_controls = {"manual_overrides": [{
        "row_id": current_edited["id"], "issue_key": "current-packaging",
        "field": "packaging", "value": current_edited["packaging"],
    }]} if manual_side in {"current", "both"} else None
    replay = save(db, current_edited, current_untouched, controls=current_controls)
    assert (replay["created_count"], replay["existing_count"]) == (1, 1)
    assert replay["items"][0]["id"] != edited_id
    assert replay["items"][1]["id"] == untouched_id
    assert ledger.get_line(db, "huadeng", untouched_id).data == old_untouched_data


@pytest.mark.parametrize("bad_id", [None, 2, " ", " old-line "])
def test_legacy_override_with_unproved_row_identity_cannot_reuse_order(db, bad_id):
    old = detail(id=bad_id)
    previous = own_line(db, save(db, old, controls={"manual_overrides": [{
        "row_id": "other-row", "issue_key": "old-override",
        "field": "packaging", "value": old["packaging"],
    }]}))

    replay = save(db, detail(1))
    assert replay["created_count"] == 1
    assert replay["items"][0]["id"] != previous.id
