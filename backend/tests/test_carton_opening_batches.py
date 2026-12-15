import json
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from test_carton_inventory_valuation import db, movement, Movement, Audit, closing
from app.models.carton_stocktake import CartonStocktake, CartonStocktakeLine
from app.models.carton_positions import CartonPositionEntry
from app.services import carton_opening_batches as batches, carton_positions as positions, carton_procurement as ledger
from app.services.carton_inventory_valuation import load_valuation
from app.services.carton_inventory_identity import inventory_key
from app.services.carton_ledger_time import ledger_rows
from app.schemas.carton_procurement import CartonInventoryReversalRequest

USER = SimpleNamespace(id="reviewer", display_name="核对员")
BATCH = "CHI2-test-batch"


@pytest.fixture
def opening_db(db):
    CartonStocktake.__table__.create(db.get_bind())
    CartonStocktakeLine.__table__.create(db.get_bind())
    location = positions.create_location(db, "huaxing", "A", "A1")
    rows = [movement("open-a", "10", "2", at="2026-07-31T09:00:00+08:00"),
            movement("open-b", "20", "3", at="2026-08-01T09:00:00+08:00")]
    for row in rows:
        row.movement_type = "ADJUSTMENT"; row.source_type = "HISTORY_INVENTORY"; row.source_id = BATCH
        positions.post(db, row, location_id=location.id)
    ledger._audit(db, USER, "huaxing", "HISTORY_INVENTORY_IMPORTED", "carton_inventory_import", BATCH,
                  {"filename": "期初原表.xlsx", "row_count": 2, "rows": [{"movement_id": row.id} for row in rows]})
    db.commit()
    return db


def request(preview, **changes):
    values = dict(factory_id="huaxing", request_id=str(uuid4()), expected_fingerprint=preview["source_fingerprint"], reason="期初导错，整批撤销")
    values.update(changes)
    return batches.OpeningBatchReversal(**values)


def test_cancel_two_unpriced_openings_then_reimport_and_confirm(opening_db):
    from test_carton_inventory_valuation import advance
    db = opening_db
    originals = list(db.scalars(select(Movement)))
    for row in originals:
        row.occurred_at = "2026-09-01T09:00:00+08:00"
        row.unit_price = 0
    db.commit()
    assert len(load_valuation(db, "huaxing").missing) == 2
    preview = batches.preview_batch_reversal(db, "huaxing", BATCH)
    batches.reverse_batch(db, BATCH, request(preview), USER)
    assert not load_valuation(db, "huaxing").missing
    for old in originals:
        row = movement("new-" + old.id, old.quantity, "2" if old.quantity == 10 else "3",
                       source_type="HISTORY_INVENTORY", movement_type="ADJUSTMENT",
                       source_id="corrected-batch", at="2026-09-02T09:00:00+08:00")
        db.add(row)
    db.commit()
    for period in ("2026-09", "2026-10"):
        current = closing(db, period)
        assert (current.ending_quantity, current.ending_amount) == (30, 80)
        advance(db, advance(db, current, "PENDING"), "CONFIRMED")


@pytest.mark.parametrize("order", [("open-a", "open-b"), ("open-b", "open-a")])
@pytest.mark.parametrize("first_price", [2, 0])
def test_individual_opening_reversals_leave_no_phantom_price_issue(opening_db, order, first_price):
    from test_carton_inventory_valuation import advance
    db = opening_db
    for identifier, price in (("open-a", first_price), ("open-b", 0)):
        row = db.get(Movement, identifier)
        row.occurred_at = "2026-09-01T09:00:00+08:00"
        row.unit_price = price
    db.commit()
    payload = CartonInventoryReversalRequest(factory_id="huaxing", reason="期初录入有误")
    ledger.reverse_inventory_movement(db, order[0], payload, USER)
    remaining = db.get(Movement, order[1])
    interim = load_valuation(db, "huaxing")
    assert [r.id for r in interim.missing] == ([remaining.id] if remaining.unit_price == 0 else [])
    assert sum(interim.amounts.values()) == remaining.quantity * remaining.unit_price
    ledger.reverse_inventory_movement(db, order[1], payload, USER)
    final = load_valuation(db, "huaxing")
    assert not final.missing and not final.errors and not final.unpriced_pools
    for period in ("2026-09", "2026-10"):
        current = closing(db, period)
        assert (current.ending_quantity, current.ending_amount) == (0, 0)
        advance(db, advance(db, current, "PENDING"), "CONFIRMED")


@pytest.mark.parametrize("case", ["real_issue", "wrong_quantity", "wrong_audit"])
def test_consumption_or_unverified_reversal_preserves_opening_price_issue(opening_db, case):
    db = opening_db
    db.get(Movement, "open-b").unit_price = 0
    if case == "real_issue":
        db.add(movement("additional", "10", "2", at="2026-08-02T09:00:00+08:00"))
        db.add(movement("issued", "-5", "0", at="2026-08-03T09:00:00+08:00"))
    for identifier, quantity, day in (("open-a", -9 if case == "wrong_quantity" else -10, 4), ("open-b", -20, 5)):
        undo = movement("undo-" + identifier, quantity, "0", at=f"2026-08-0{day}T09:00:00+08:00",
                        source_type="REVERSAL", movement_type="REVERSAL", source_id=identifier,
                        reversal_of_movement_id=identifier)
        db.add(undo)
        audit_source = "other" if case == "wrong_audit" and identifier == "open-a" else identifier
        ledger._audit(db, USER, "huaxing", "INVENTORY_MOVEMENT_REVERSED", "carton_inventory_movement",
                      audit_source, {"reversal_id": undo.id})
    db.commit()
    assert [row.id for row in load_valuation(db, "huaxing").missing] == ["open-b"]


def consumed_opening(db, *, issued=6, price=3, same_time=False):
    original = db.get(Movement, "open-a")
    original.unit_price = 0
    original.occurred_at = db.get(Movement, "open-b").occurred_at = "2026-09-01T09:00:00+08:00"
    db.get(Movement, "open-b").unit_price = price
    for part in db.scalars(select(CartonPositionEntry)):
        part.occurred_at = original.occurred_at
    issue = movement("out", -issued, 2, at=original.occurred_at if same_time else "2026-09-05T09:00:00+08:00")
    positions.post(db, issue, location_id=db.scalar(select(CartonPositionEntry.location_id)))
    ledger._audit(db, USER, "huaxing", "INVENTORY_MOVEMENT_CREATED", "carton_inventory_movement", issue.id, {})
    db.commit()
    return original


def correct_opening(db):
    return ledger.reverse_inventory_movement(db, "open-a", CartonInventoryReversalRequest(
        factory_id="huaxing", reason="期初重复导入"), USER)


@pytest.mark.parametrize("same_time", [False, True])
def test_replay_consumed_opening_rebuilds_unlocked_months(opening_db, monkeypatch, same_time):
    from test_carton_inventory_valuation import advance
    db = opening_db
    source = consumed_opening(db, same_time=same_time)
    september = advance(db, closing(db), "PENDING")
    october = closing(db, "2026-10")
    revisions = (september.revision, october.revision)
    assert september.ending_amount == 48
    now = "2026-10-15T09:00:00+08:00"
    monkeypatch.setattr(ledger, "now_text", lambda: now)
    reversal = correct_opening(db)
    assert reversal.occurred_at == source.occurred_at
    event = db.scalar(select(Audit).where(Audit.event_type == "INVENTORY_MOVEMENT_REVERSED"))
    assert event.created_at == now and event.actor_user_id == USER.id
    assert json.loads(event.detail_json)["reason"] == "期初重复导入"
    value = load_valuation(db, "huaxing")
    assert not value.missing and not value.errors and not value.unpriced_pools
    assert value.amounts["out"] == -18 and db.get(Movement, "out").unit_price == 2
    assert (september.adjustment_quantity, september.outbound_quantity, october.opening_quantity) == (20, 6, 14)
    assert october.adjustment_quantity == 0
    for current, revision, view in zip([september, october], revisions, ledger.closing_outputs(db, [september, october])):
        assert current.status == "DRAFT" and current.revision == revision + 1
        assert (current.ending_quantity, current.ending_amount) == (14, 42)
        assert not view.pricing_issues and not view.snapshot_stale
        assert view.quantities_by_unit[0].ending_quantity == 14
        advance(db, advance(db, current, "PENDING"), "CONFIRMED")
    with pytest.raises(HTTPException, match="已经冲销"):
        correct_opening(db)


@pytest.mark.parametrize("block", ["locked", "short", "posted", "submitted"])
def test_replay_consumed_opening_checks_history_before_posting(opening_db, monkeypatch, block):
    db = opening_db
    source = consumed_opening(db, issued=25 if block == "short" else 6)
    if block == "locked":
        doc = closing(db)
        doc.status = "LOCKED"
    elif block == "short":
        positions.post(db, movement("later", 10, 4, at="2026-09-10T09:00:00+08:00"),
                       location_id=db.scalar(select(CartonPositionEntry.location_id)))
    else:
        doc = CartonStocktake(id="count", factory_id="huaxing", status=block.upper(), created_by="u",
                              created_by_name="User", created_at="2026-09-08", reviewed_at="2026-09-09")
        db.add(doc)
        db.flush()
        db.add(CartonStocktakeLine(id="count-line", stocktake_id=doc.id, factory_id="huaxing",
            inventory_key=inventory_key(source), reference_movement_id="out", snapshot_json="{}",
            initial_quantity=24, count_book_quantity=24, actual_quantity=24, difference=0))
    db.commit()
    monkeypatch.setattr(ledger, "now_text", lambda: "2026-10-15T09:00:00+08:00")
    with pytest.raises(HTTPException, match={"locked": "锁账", "short": "库存不足"}.get(block, "盘点")):
        correct_opening(db)
    assert not db.scalar(select(Movement).where(Movement.reversal_of_movement_id == source.id))
    assert not db.scalar(select(Audit).where(Audit.event_type == "INVENTORY_MOVEMENT_REVERSED"))


def test_replay_consumed_opening_does_not_clear_other_missing_price(opening_db):
    db = opening_db
    consumed_opening(db, price=0)
    correct_opening(db)
    assert [row.id for row in load_valuation(db, "huaxing").missing] == ["open-b"]


@pytest.mark.parametrize("transfer_first", [False, True])
def test_replay_consumed_opening_cannot_reuse_an_earlier_cancellation_for_same_second_issue(opening_db, transfer_first):
    db = opening_db
    first = consumed_opening(db, price=0, same_time=not transfer_first)
    origin = db.scalar(select(CartonPositionEntry.location_id).where(CartonPositionEntry.movement_id == first.id))
    other = positions.create_location(db, "huaxing", "B", "B1")
    positions.post(db, movement("other", 10, 3, at="2026-08-31T09:00:00+08:00"), location_id=other.id)
    # If the issue was in the same second it preceded this transfer in the journal.
    for location, delta in ((other.id, -6), (origin, 6)):
        db.add(CartonPositionEntry(factory_id="huaxing", inventory_key=inventory_key(first),
            location_id=location, movement_id=None, transfer_id="move", quantity=delta, occurred_at=first.occurred_at))
    db.commit()
    correct_opening(db)
    payload = CartonInventoryReversalRequest(factory_id="huaxing", reason="第二笔重复录入")
    if transfer_first:
        ledger.reverse_inventory_movement(db, "open-b", payload, USER)
        month = closing(db)
        assert (month.ending_quantity, month.ending_amount) == (4, 12)
    else:
        with pytest.raises(HTTPException, match="库存不足"):
            ledger.reverse_inventory_movement(db, "open-b", payload, USER)
        assert not db.scalar(select(Movement).where(Movement.reversal_of_movement_id == "open-b"))


def test_replay_consumed_opening_reprices_later_receipts_and_issues(opening_db, monkeypatch):
    db = opening_db
    consumed_opening(db)
    location = db.scalar(select(CartonPositionEntry.location_id))
    positions.post(db, movement("later", 10, 5, at="2026-09-10T09:00:00+08:00"), location_id=location)
    positions.post(db, movement("next-out", -12, 0, at="2026-09-12T09:00:00+08:00"), location_id=location)
    db.commit()
    monkeypatch.setattr(ledger, "now_text", lambda: "2026-10-15T09:00:00+08:00")
    correct_opening(db)
    value = load_valuation(db, "huaxing")
    # 20 × 3 - 6 × 3 + 10 × 5 = 92. Half of the 24 remaining boxes are issued.
    assert (value.amounts["out"], value.amounts["next-out"]) == (-18, -46)
    assert not value.missing and not value.errors
    month = closing(db)
    assert (month.ending_quantity, month.ending_amount) == (12, 46)


@pytest.mark.parametrize("consumed", [True, False])
def test_replay_consumed_opening_keeps_non_consumed_or_priced_reversals_current(opening_db, monkeypatch, consumed):
    db = opening_db
    if consumed:
        consumed_opening(db).unit_price = 3
    else:
        db.get(Movement, "open-a").unit_price = 0
    db.commit()
    september = closing(db)
    revision = september.revision
    now = "2026-10-15T09:00:00+08:00"
    monkeypatch.setattr(ledger, "now_text", lambda: now)
    assert correct_opening(db).occurred_at == now
    assert september.revision == revision


def test_preview_whole_batch_atomic_reversal_and_actor_bound_replay(opening_db):
    db = opening_db
    listed = batches.list_batches(db, "huaxing")
    assert listed["total"] == 1 and listed["items"][0]["filename"] == "期初原表.xlsx"
    checked = batches.preview_batch_reversal(db, "huaxing", BATCH)
    assert checked["errors"] == [] and checked["row_count"] == 2, checked
    assert checked["totals"] == [{"unit": "个", "quantity": "30.0000"}]
    assert len(list(db.scalars(select(Movement)))) == 2
    payload = request(checked)
    result = batches.reverse_batch(db, BATCH, payload, USER)
    assert result["reversed_count"] == 2 and not result["duplicate"]
    assert all(row.balance == 0 for row in positions.position_balances(db, "huaxing"))
    originals = {row.id: row for row in db.scalars(select(Movement)) if row.source_type == "HISTORY_INVENTORY"}
    reversals = [row for row in db.scalars(select(Movement)) if row.movement_type == "REVERSAL"]
    assert len(reversals) == 2
    assert all(row.occurred_at == originals[row.reversal_of_movement_id].occurred_at for row in reversals)
    assert all(row.quantity == -originals[row.reversal_of_movement_id].quantity for row in reversals)
    assert all(row.quantity in (10, 20) for row in originals.values())
    assert all(balance.quantity == 0 and balance.amount == 0 for balance in load_valuation(db, "huaxing").balances.values())
    assert sum(row.quantity for row in ledger_rows(db, "huaxing", before="2026-08-01T")) == 0
    assert batches.reverse_batch(db, BATCH, payload, USER)["duplicate"]
    assert len(list(db.scalars(select(Movement)))) == 4
    changed = payload.model_copy(update={"reason": "不同内容"})
    with pytest.raises(HTTPException, match="提交标识"):
        batches.reverse_batch(db, BATCH, changed, USER)
    assert batches.list_batches(db, "huaxing")["items"][0]["status"] == "REVERSED"
    assert batches.preview_batch_reversal(db, "huaxing", BATCH)["errors"]
    with pytest.raises(HTTPException):
        batches.preview_batch_reversal(db, "huakang-b", BATCH)


@pytest.mark.parametrize("kind", ["outbound", "transfer", "count", "locked", "partial"])
def test_affected_downstream_state_blocks_entire_batch(opening_db, kind):
    db = opening_db
    original = db.get(Movement, "open-a")
    if kind == "outbound":
        row = movement("later", "-1", "2")
        positions.post(db, row, location_id=db.scalar(select(CartonPositionEntry.location_id)))
    elif kind == "transfer":
        location = positions.create_location(db, "huaxing", "A", "A2")
        first = db.scalar(select(CartonPositionEntry.location_id))
        for target, quantity in ((first, -1), (location.id, 1)):
            db.add(CartonPositionEntry(factory_id="huaxing", inventory_key=inventory_key(original),
                location_id=target, movement_id=None, transfer_id="transfer-test", quantity=quantity,
                occurred_at="2026-09-01T09:00:00+08:00"))
    elif kind == "count":
        db.add(CartonStocktake(id="count", factory_id="huaxing", created_by="u", created_by_name="User", created_at="2026-09-01"))
        db.flush()
        db.add(CartonStocktakeLine(id="count-line", stocktake_id="count", factory_id="huaxing",
            inventory_key=inventory_key(original), reference_movement_id=original.id, snapshot_json="{}",
            initial_quantity=30, count_book_quantity=30))
    elif kind == "locked":
        doc = closing(db, "2026-08")
        doc.status = "LOCKED"
    else:
        ledger.reverse_inventory_movement(db, original.id, CartonInventoryReversalRequest(factory_id="huaxing", reason="单独冲销"), USER)
    db.commit()
    checked = batches.preview_batch_reversal(db, "huaxing", BATCH)
    assert checked["errors"], checked
    before = len(list(db.scalars(select(Movement))))
    with pytest.raises(HTTPException):
        batches.reverse_batch(db, BATCH, request(checked), USER)
    assert len(list(db.scalars(select(Movement)))) == before
    assert not db.scalar(select(Audit).where(Audit.event_type == batches.REVERSED_EVENT))


def test_stale_preview_and_failure_mid_batch_leave_every_original_unchanged(opening_db, monkeypatch):
    db = opening_db
    checked = batches.preview_batch_reversal(db, "huaxing", BATCH)
    ledger._audit(db, USER, "huaxing", "TEST_SOURCE_CHANGED", "test", "test", {})
    db.commit()
    with pytest.raises(HTTPException, match="已变化"):
        batches.reverse_batch(db, BATCH, request(checked), USER)
    checked = batches.preview_batch_reversal(db, "huaxing", BATCH)
    real_post = positions.post
    calls = 0
    def fail_second(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise HTTPException(409, "simulated second-row failure")
        return real_post(*args, **kwargs)
    monkeypatch.setattr(positions, "post", fail_second)
    with pytest.raises(HTTPException, match="second-row"):
        batches.reverse_batch(db, BATCH, request(checked), USER)
    assert len(list(db.scalars(select(Movement)))) == 2
    assert sum(row.balance for row in positions.position_balances(db, "huaxing")) == 30
    assert not db.scalar(select(Audit).where(Audit.event_type == "INVENTORY_MOVEMENT_REVERSED"))


@pytest.mark.parametrize("price", ["0", "2.5"])
def test_missing_and_known_prices_remain_balanced_on_reversal(opening_db, price):
    db = opening_db
    db.get(Movement, "open-a").unit_price = Decimal(price)
    db.commit()
    checked = batches.preview_batch_reversal(db, "huaxing", BATCH)
    assert checked["errors"] == [], checked
    batches.reverse_batch(db, BATCH, request(checked), USER)
    valuation = load_valuation(db, "huaxing")
    assert not valuation.errors
    assert not valuation.unpriced_pools


def test_legacy_batch_without_complete_row_evidence_remains_readable_but_cannot_reverse(opening_db):
    db = opening_db
    event = db.scalar(select(Audit).where(Audit.event_type == "HISTORY_INVENTORY_IMPORTED"))
    evidence = json.loads(event.detail_json); evidence.pop("rows")
    event.detail_json = json.dumps(evidence)
    db.commit()
    assert batches.list_batches(db, "huaxing")["total"] == 1
    checked = batches.preview_batch_reversal(db, "huaxing", BATCH)
    assert any("逐行入账依据" in error for error in checked["errors"])
    with pytest.raises(HTTPException):
        batches.reverse_batch(db, BATCH, request(checked), USER)
