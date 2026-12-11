from uuid import uuid4
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select

from test_carton_inventory_valuation import db, events_for, movement, Movement, Audit
from app.models.carton_stocktake import CartonStocktake, CartonStocktakeLine
from app.schemas.carton_stocktake import StocktakeCreate, StocktakeAction
from app.schemas.carton_procurement import CartonInventoryMovementCreate, CartonInventoryRelocateRequest, CartonInventoryReversalRequest
from app.services import carton_positions as positions, carton_procurement as ledger
from app.services.carton_procurement import create_inventory_movement, relocate_inventory, inventory_balances
from app.services.carton_stocktake import create_stocktake, act_stocktake, stocktake_detail
from app.services.carton_inventory_valuation import load_valuation
from app.services.auth import AuthContext, AuthGrantContext, AuthOverrideContext
from dataclasses import replace

def actor(identifier, supervisor=False):
    permissions = frozenset({"carton_procurement:inventory_write"} | ({"carton_procurement:order_adjust"} if supervisor else set()))
    return AuthContext(id=identifier, username=identifier, display_name=identifier, roles=(), role_codes=(),
        permissions=permissions, factory_scopes=("huaxing",), department_scopes=("carton",),
        grants=(AuthGrantContext(role_id="r", role_name="岗位", factory_id="huaxing", department="carton", permissions=permissions),))

CREATOR = actor("counter")
REVIEWER = actor("supervisor", True)


@pytest.fixture
def stockdb(db):
    from app.models.carton_master import CartonMasterRecord
    from app.models.carton_procurement import CartonException
    CartonMasterRecord.__table__.create(db.get_bind())
    CartonException.__table__.create(db.get_bind())
    from app.models.carton_special_requests import SpecialReceiptLink, SpecialShipmentLine, SpecialShipment, SpecialRequest
    for model in (SpecialRequest, SpecialShipment, SpecialShipmentLine, SpecialReceiptLink):
        model.__table__.create(db.get_bind(), checkfirst=True)
    from app.services.carton_positions import create_location
    for code in ("A", "B"):
        create_location(db, "huaxing", "默认仓", code)
    CartonStocktake.__table__.create(db.get_bind())
    CartonStocktakeLine.__table__.create(db.get_bind())
    seed(db, [movement("a", "100", "2")])
    return db


def seed(db, rows):
    events = events_for(rows)
    for event in events: event.sequence = None
    db.add_all(rows + events)
    db.commit()


def create(db, refs=None):
    return create_stocktake(db, StocktakeCreate(factory_id="huaxing", reference_movement_ids=refs or ["a"]), CREATOR)


def action(db, doc, name, actual="98", user=CREATOR, **kwargs):
    values = dict(factory_id="huaxing", expected_revision=doc["revision"], action=name,
                  ledger_token=doc["ledger_token"], cutoff_acknowledged=True,
                  lines=[dict(id=line["id"], actual_quantity=actual, reason="实物盘点差异") for line in doc["lines"]])
    values.update(kwargs)
    return act_stocktake(db, doc["id"], StocktakeAction(**values), user)


def change(db, qty):
    if D(qty) < 0:
        return create_inventory_movement(db, CartonInventoryMovementCreate(request_id=uuid4().hex, factory_id="huaxing",
            reference_movement_id="a", movement_type="OUTBOUND", quantity=-D(qty), document_no="CHANGE", reason="盘点期间正常出库"), CREATOR)
    stock_position = next(row for row in positions.position_balances(db, "huaxing") if row.item_no == "I")
    incoming = movement(uuid4().hex, qty, "2", at=ledger.now_text())
    positions.post(db, incoming, location_id=stock_position.location_id)
    ledger._audit(db, CREATOR, "huaxing", "INVENTORY_MOVEMENT_CREATED", "carton_inventory_movement", incoming.id, {})
    db.commit()
    return incoming


@pytest.mark.parametrize("actual", ["98", "100"])
def test_confirm_directly_posts_creator_count_once(stockdb, actual):
    doc = create(stockdb)
    posted = action(stockdb, doc, "CONFIRM", actual=actual, posting_confirmed=True)
    assert posted["status"] == "POSTED"
    assert posted["submitted_by"] == posted["reviewed_by"] == CREATOR.id
    assert inventory_balances(stockdb, "huaxing")[0].balance == D(actual)
    assert load_valuation(stockdb, "huaxing").balances.popitem()[1].amount == D(actual)*2
    event = next(e for e in posted["events"] if e["action"] == "STOCKTAKE_CONFIRM")
    assert event["detail"]["posting_confirmed"] is True
    assert D(event["detail"]["lines"][0]["actual_quantity"]) == D(actual)
    with pytest.raises(HTTPException): action(stockdb, doc, "CONFIRM", actual=actual, posting_confirmed=True)
    stockdb.rollback()
    assert len(list(stockdb.scalars(select(Movement).where(Movement.source_type == "STOCKTAKE")))) == (0 if actual == "100" else 1)
    assert posted["pending_review_count"] == (0 if actual == "100" else 1)


@pytest.mark.parametrize("actual", ["105", "95", "0"])
def test_threshold_cannot_bypass_via_confirm_and_supports_handoff(stockdb, actual):
    doc = create(stockdb)
    with pytest.raises(HTTPException) as error:
        action(stockdb, doc, "CONFIRM", actual=actual, posting_confirmed=True)
    assert error.value.status_code == 403
    stockdb.rollback()
    assert stocktake_detail(stockdb, "huaxing", doc["id"])["status"] == "DRAFT"
    submitted = action(stockdb, doc, "SUBMIT", actual=actual)
    assert submitted["review_assessment"]["requires_supervisor"]
    denied = replace(REVIEWER, overrides=(AuthOverrideContext("deny", "carton_procurement:order_adjust", "deny", "huaxing", "*"),))
    for name in ("APPROVE", "CONFIRM"):
        with pytest.raises(HTTPException) as error:
            action(stockdb, submitted, name, user=denied, posting_confirmed=True)
        assert error.value.status_code == 403
        stockdb.rollback()
    posted = action(stockdb, submitted, "CONFIRM", user=REVIEWER, posting_confirmed=True)
    assert posted["status"] == "POSTED" and posted["pending_review_count"] == 1
    assert posted["review_assessment"]["supervisor_authorized"]


@pytest.mark.parametrize("action_name,submit_first", [("CONFIRM", False), ("CONFIRM", True), ("APPROVE", True)])
def test_supervisor_can_post_own_large_difference_with_audit(stockdb, action_name, submit_first):
    supervisor_creator = actor(CREATOR.id, True)
    doc = create(stockdb)
    if submit_first:
        doc = action(stockdb, doc, "SUBMIT", actual="0", user=supervisor_creator)
    result = action(stockdb, doc, action_name, actual="0", user=supervisor_creator, posting_confirmed=True)
    assert result["status"] == "POSTED" and result["pending_review_count"] == 1
    assert result["created_by"] == result["submitted_by"] == result["reviewed_by"] == supervisor_creator.id
    event = next(row for row in result["events"] if row["action"] == f"STOCKTAKE_{action_name}")
    assert event["actor"] == supervisor_creator.display_name
    assessment = event["detail"]["review_assessment"]
    assert assessment["requires_supervisor"] and assessment["supervisor_authorized"] and assessment["same_actor_confirmation"]
    assert result["lines"][0]["movement_id"] and result["lines"][0]["reason"]


def test_posted_stocktake_can_only_be_corrected_through_a_new_stocktake(stockdb):
    posted = action(stockdb, create(stockdb), "CONFIRM", actual="98", posting_confirmed=True)
    original_id = posted["lines"][0]["movement_id"]
    with pytest.raises(HTTPException, match="重新盘点"):
        ledger.reverse_inventory_movement(stockdb, original_id,
            CartonInventoryReversalRequest(factory_id="huaxing", reason="核对后发现原盘点数量有误"), REVIEWER)
    stockdb.rollback()
    assert inventory_balances(stockdb, "huaxing")[0].balance == 98
    corrected = action(stockdb, create(stockdb, [original_id]), "CONFIRM", actual="100", posting_confirmed=True)
    assert corrected["lines"][0]["difference"] == 2
    assert inventory_balances(stockdb, "huaxing")[0].balance == 100


def test_legacy_adjustment_request_can_be_replayed_and_original_can_be_reversed(stockdb):
    payload = CartonInventoryMovementCreate(request_id=uuid4().hex, factory_id="huaxing",
        reference_movement_id="a", movement_type="ADJUSTMENT", quantity="1", document_no="LEGACY-ADJ", reason="历史库存调整")
    event_id, fingerprint, _ = ledger._inventory_request(stockdb, payload, CREATOR, "single")
    positions.seed_unallocated(stockdb, "huaxing")
    stock_position = positions.position_balances(stockdb, "huaxing")[0]
    historical = movement("legacy-adjustment", "1", "2", movement_type="ADJUSTMENT", at=ledger.now_text())
    positions.post(stockdb, historical, location_id=stock_position.location_id)
    event = ledger._audit(stockdb, CREATOR, "huaxing", "INVENTORY_MOVEMENT_CREATED", "carton_inventory_movement", historical.id, {})
    expected = ledger._movement_out(historical, D("101"))
    ledger._record_inventory_request(event, event_id, fingerprint, [expected])
    stockdb.commit()

    assert create_inventory_movement(stockdb, payload, CREATOR) == expected
    with pytest.raises(HTTPException, match="不同的库存操作"):
        create_inventory_movement(stockdb, payload.model_copy(update={"quantity": D("2")}), CREATOR)
    stockdb.rollback()
    assert inventory_balances(stockdb, "huaxing")[0].balance == 101
    reversal = ledger.reverse_inventory_movement(stockdb, historical.id,
        CartonInventoryReversalRequest(factory_id="huaxing", reason="冲销历史调整原单"), CREATOR)
    assert reversal.reversal_of_movement_id == historical.id
    assert reversal.balance == 100


def test_amount_threshold_sums_absolute_amounts_without_netting(stockdb):
    from app.services.carton_stocktake_policy import assess
    from app.services.carton_inventory_valuation import cost_key
    a, b = movement("a1", "10000", "25"), movement("b1", "10000", "25", item_no="other")
    lines = [SimpleNamespace(id="a", difference=D("10"), count_book_quantity=D("10000"), reference_movement_id="a1"),
             SimpleNamespace(id="b", difference=D("-10"), count_book_quantity=D("10000"), reference_movement_id="b1")]
    valuation = SimpleNamespace(balances={cost_key(row): SimpleNamespace(amount=D("250000"), quantity=D("10000")) for row in (a, b)}, unpriced_pools=set(), errors=[])
    rules = {"amount_threshold": "500", "ratio_threshold": "0.05", "revision": 0}
    result = assess(lines, {"a1": a, "b1": b}, valuation, rules)
    assert result["absolute_amount_cny"] == "500" and result["requires_supervisor"]
    assert not assess(lines, {"a1": a, "b1": b}, valuation, {**rules, "amount_threshold": "501"})["requires_supervisor"]
    valuation.unpriced_pools.add(cost_key(a))
    assert "差异成本尚未确定" in assess(lines, {"a1": a, "b1": b}, valuation, rules)["triggers"]


@pytest.mark.parametrize("override", [{"posting_confirmed": False}, {"cutoff_acknowledged": False},
    {"actual": None}, {"lines": []}, {"ledger_token": "stale"}, {"expected_revision": 99}])
def test_direct_confirmation_requires_explicit_valid_current_count(stockdb, override):
    doc = create(stockdb)
    with pytest.raises(HTTPException):
        action(stockdb, doc, "CONFIRM", **{"posting_confirmed": True, **override})
    stockdb.rollback()
    assert stocktake_detail(stockdb, "huaxing", doc["id"])["status"] == "DRAFT"
    assert inventory_balances(stockdb, "huaxing")[0].balance == 100


def test_old_pending_count_creator_confirms_fixed_difference_after_refresh(stockdb):
    doc = action(stockdb, create(stockdb), "SUBMIT")
    change(stockdb, "-10")
    with pytest.raises(HTTPException): action(stockdb, doc, "CONFIRM", posting_confirmed=True)
    stockdb.rollback()
    fresh = stocktake_detail(stockdb, "huaxing", doc["id"])
    posted = action(stockdb, fresh, "CONFIRM", posting_confirmed=True, actual="999")
    assert posted["status"] == "POSTED" and posted["submitted_at"] == doc["submitted_at"]
    assert posted["lines"][0]["actual_quantity"] == 98
    assert posted["lines"][0]["current_quantity"] == 88


@pytest.mark.parametrize("actual", ["0", "100"])
def test_direct_confirmation_period_failure_rolls_back_all_lines(stockdb, monkeypatch, actual):
    seed(stockdb, [movement("b", "100", "3", item_no="OTHER", at="2026-09-02T09:00:00+08:00")])
    doc = create(stockdb, ["a", "b"])
    needs_supervisor = actual == "0"
    if needs_supervisor:
        doc = action(stockdb, doc, "SUBMIT", actual=actual)
    checked=[]
    def guard(*args):
        checked.append(args)
        if len(checked) == 2: raise HTTPException(409, "月份已锁账")
    monkeypatch.setattr("app.services.carton_procurement._ensure_period_open", guard)
    with pytest.raises(HTTPException):
        action(stockdb, doc, "CONFIRM", actual=actual, posting_confirmed=True, user=REVIEWER if needs_supervisor else CREATOR)
    stockdb.rollback()
    assert len(checked) == 2
    fresh = stocktake_detail(stockdb, "huaxing", doc["id"])
    assert fresh["status"] == doc["status"] and fresh["submitted_at"] == doc["submitted_at"]
    assert [line["actual_quantity"] for line in fresh["lines"]] == [line["actual_quantity"] for line in doc["lines"]]
    assert not list(stockdb.scalars(select(Movement).where(Movement.source_type == "STOCKTAKE")))


@pytest.mark.parametrize("intervening,expected", [("-10", "88"), ("20", "118")])
def test_fixed_difference_preserves_post_submission_movements(stockdb, intervening, expected):
    doc = action(stockdb, create(stockdb), "SUBMIT")
    change(stockdb, intervening)
    posted = action(stockdb, doc, "APPROVE", user=REVIEWER)
    assert posted["status"] == "POSTED"
    assert posted["lines"][0]["difference"] == -2
    assert inventory_balances(stockdb, "huaxing")[0].balance == D(expected)
    row = stockdb.get(Movement, posted["lines"][0]["movement_id"])
    assert row.source_type == "STOCKTAKE" and row.quantity == -2 and row.unit_price == 2
    assert load_valuation(stockdb, "huaxing").balances.popitem()[1].amount == D(expected) * 2
    with pytest.raises(HTTPException): action(stockdb, posted, "APPROVE", user=REVIEWER)
    stockdb.rollback()
    assert len(list(stockdb.scalars(select(Movement).where(Movement.source_type == "STOCKTAKE")))) == 1


def test_draft_blank_zero_and_zero_difference_evidence(stockdb):
    doc = create(stockdb)
    saved = action(stockdb, doc, "SAVE", actual=None)
    assert saved["lines"][0]["actual_quantity"] is None
    with pytest.raises(HTTPException): action(stockdb, saved, "SUBMIT", actual=None)
    stockdb.rollback()
    with pytest.raises(HTTPException): action(stockdb, saved, "SUBMIT", cutoff_acknowledged=False)
    stockdb.rollback()
    submitted = action(stockdb, saved, "SUBMIT", actual="100")
    posted = action(stockdb, submitted, "APPROVE", user=REVIEWER)
    assert posted["lines"][0]["difference"] == 0
    assert posted["lines"][0]["movement_id"] == ""
    assert len(list(stockdb.scalars(select(Movement)))) == 1
    nextdoc = create(stockdb)
    submitted = action(stockdb, nextdoc, "SUBMIT", actual="0")
    action(stockdb, submitted, "APPROVE", user=REVIEWER)
    assert inventory_balances(stockdb, "huaxing")[0].balance == 0


def test_token_catches_net_zero_and_location_roundtrip(stockdb):
    doc = create(stockdb)
    change(stockdb, "-10"); change(stockdb, "10")
    with pytest.raises(HTTPException) as error: action(stockdb, doc, "SUBMIT")
    assert "重新核对" in error.value.detail
    stockdb.rollback()
    doc = stocktake_detail(stockdb, "huaxing", doc["id"])
    for location in ("B", "A"):
        balance = inventory_balances(stockdb, "huaxing")[0]
        relocate_inventory(stockdb, CartonInventoryRelocateRequest(factory_id="huaxing", reference_movement_id=balance.latest_movement_id,
            expected_location_revision=balance.location_revision, location=location), CREATOR)
    with pytest.raises(HTTPException): action(stockdb, doc, "SUBMIT")


def test_location_change_after_submit_requires_return(stockdb):
    doc = action(stockdb, create(stockdb), "SUBMIT")
    relocate_inventory(stockdb, CartonInventoryRelocateRequest(factory_id="huaxing", reference_movement_id="a", expected_location_revision=0, location="B"), CREATOR)
    with pytest.raises(HTTPException): action(stockdb, doc, "APPROVE", user=REVIEWER)
    stockdb.rollback()
    returned = action(stockdb, doc, "RETURN", user=REVIEWER, reason="仓位变化重新盘点")
    submitted = action(stockdb, returned, "SUBMIT", actual="0")
    # A count stays attached to its original physical position after goods move.
    assert submitted["lines"][0]["latest_location"] == "待核仓位"
    assert submitted["lines"][0]["difference"] == 0
    assert action(stockdb, submitted, "APPROVE", user=REVIEWER)["status"] == "POSTED"


def test_overlap_factory_revision_and_self_review(stockdb):
    doc = create(stockdb)
    with pytest.raises(HTTPException): create(stockdb)
    stockdb.rollback()
    with pytest.raises(HTTPException) as e: stocktake_detail(stockdb, "huadeng", doc["id"])
    assert e.value.status_code == 404
    with pytest.raises(HTTPException): action(stockdb, doc, "SUBMIT", expected_revision=22)
    stockdb.rollback()
    with pytest.raises(HTTPException): action(stockdb, doc, "SAVE", user=REVIEWER)
    stockdb.rollback()
    submitted = action(stockdb, doc, "SUBMIT")
    with pytest.raises(HTTPException) as e: action(stockdb, submitted, "APPROVE")
    assert e.value.status_code == 403
    stockdb.rollback()
    cancelled = action(stockdb, submitted, "CANCEL", reason="取消重盘")
    assert cancelled["status"] == "CANCELLED"
    assert create(stockdb)["status"] == "DRAFT"


def test_invalid_inputs_and_line_injection(stockdb):
    for value in ("-1", "1.00001", "NaN", "Infinity"):
        with pytest.raises(ValidationError):
            StocktakeAction(factory_id="huaxing", expected_revision=1, action="SAVE", lines=[{"id": "x", "actual_quantity": value}])
    doc = create(stockdb)
    for lines in ([], [{"id": "other", "actual_quantity": 0}], [{"id": doc["lines"][0]["id"], "actual_quantity": 98, "reason": ""}]):
        with pytest.raises(HTTPException): action(stockdb, doc, "SUBMIT", lines=lines)
        stockdb.rollback()


def test_atomic_negative_balance_rollback(stockdb):
    seed(stockdb, [movement("b", "10", "3", item_no="OTHER", at="2026-09-02T09:00:00+08:00")])
    doc = create(stockdb, ["a", "b"])
    submitted = action(stockdb, doc, "SUBMIT", actual="0")
    change(stockdb, "-1")
    with pytest.raises(HTTPException): action(stockdb, submitted, "APPROVE", user=REVIEWER)
    stockdb.rollback()
    assert stocktake_detail(stockdb, "huaxing", doc["id"])["status"] == "SUBMITTED"
    assert not list(stockdb.scalars(select(Movement).where(Movement.source_type == "STOCKTAKE")))


def test_gain_uses_average_not_latest_price_and_rejects_mixed_currency(stockdb):
    seed(stockdb, [movement("b", "100", "4", at="2026-09-02T09:00:00+08:00")])
    doc = action(stockdb, create(stockdb, ["b"]), "SUBMIT", actual="210")
    posted = action(stockdb, doc, "APPROVE", user=REVIEWER)
    assert stockdb.get(Movement, posted["lines"][0]["movement_id"]).unit_price == 3
    seed(stockdb, [movement("c", "1", "1", currency="USD", at="2026-09-03T09:00:00+08:00")])
    reference = inventory_balances(stockdb, "huaxing")[0].latest_movement_id
    with pytest.raises(HTTPException): create(stockdb, [reference])


def test_unreviewed_save_keeps_stale_basis_even_for_net_zero(stockdb):
    doc = action(stockdb, create(stockdb), "SAVE")
    change(stockdb, "-10"); change(stockdb, "10")
    reopened = stocktake_detail(stockdb, "huaxing", doc["id"])
    assert reopened["basis_changed"] is True
    saved = action(stockdb, reopened, "SAVE", cutoff_acknowledged=False)
    assert saved["basis_changed"] is True
    assert saved["lines"][0]["count_book_quantity"] == 100
    verified = action(stockdb, saved, "SUBMIT")
    assert verified["basis_changed"] is False


def test_receipt_into_other_position_does_not_reassign_original_count(stockdb):
    from app.services import carton_positions as positions
    doc = action(stockdb, create(stockdb), "SUBMIT")
    target = positions.create_location(stockdb, "huaxing", "默认仓", "B")
    new = movement("b", "5", "2", at="2026-09-07T09:00:00+08:00")
    positions.post(stockdb, new, location_id=target.id)
    event = events_for([new])[0]; event.sequence = None
    stockdb.add(event); stockdb.commit()
    detail = stocktake_detail(stockdb, "huaxing", doc["id"])
    assert detail["lines"][0]["location_changed"] is False
    posted = action(stockdb, doc, "APPROVE", user=REVIEWER)
    assert posted["status"] == "POSTED"
    totals = {r.latest_location: r.balance for r in positions.position_balances(stockdb, "huaxing")}
    assert totals == {"待核仓位": D(98), "B": D(5)}


def test_return_and_recount_preserves_original_submission_evidence(stockdb):
    first = action(stockdb, create(stockdb), "SUBMIT")
    returned = action(stockdb, first, "RETURN", user=REVIEWER, reason="请重新点数")
    second = action(stockdb, returned, "SUBMIT", actual="99")
    evidence = [event["detail"] for event in second["events"] if event["action"] == "STOCKTAKE_SUBMIT"]
    assert [D(event["lines"][0]["actual_quantity"]) for event in evidence] == [98, 99]
    assert [D(event["lines"][0]["difference"]) for event in evidence] == [-2, -1]


def test_locked_month_blocks_entire_stocktake(stockdb, monkeypatch):
    from test_carton_inventory_valuation import closing, advance
    from datetime import datetime
    from zoneinfo import ZoneInfo
    # Final locking is only available after the month has ended.
    monkeypatch.setattr("app.services.carton_procurement.business_now",
                        lambda: datetime(2026, 10, 1, tzinfo=ZoneInfo("Asia/Shanghai")))
    doc = action(stockdb, create(stockdb), "SUBMIT")
    month = closing(stockdb)
    for status in ("PENDING", "CONFIRMED", "LOCKED"):
        month = advance(stockdb, month, status)
    with pytest.raises(HTTPException): action(stockdb, doc, "APPROVE", user=REVIEWER)
    stockdb.rollback()
    assert stocktake_detail(stockdb, "huaxing", doc["id"])["status"] == "SUBMITTED"


def test_gain_without_carrying_cost_stays_unpriced(stockdb):
    change(stockdb, "-100")
    ref = inventory_balances(stockdb, "huaxing")[0].latest_movement_id
    doc = action(stockdb, create(stockdb, [ref]), "SUBMIT", actual="3")
    posted = action(stockdb, doc, "APPROVE", user=REVIEWER)
    identifier = posted["lines"][0]["movement_id"]
    assert stockdb.get(Movement, identifier).unit_price == 0
    assert identifier in {row.id for row in load_valuation(stockdb, "huaxing").missing}


def test_status_filter_precedes_pagination_and_retains_factory_scope(stockdb):
    from app.services.carton_stocktake import list_stocktakes
    for identifier, factory, status, at in [
        ("FILTER-NEW", "huaxing", "DRAFT", "2026-09-08"),
        ("FILTER-1", "huaxing", "POSTED", "2026-09-07"),
        ("FILTER-2", "huaxing", "POSTED", "2026-09-06"),
        ("FILTER-OTHER", "huakang", "POSTED", "2026-09-09"),
    ]:
        stockdb.add(CartonStocktake(id=identifier, factory_id=factory, status=status,
            created_by="counter", created_by_name="盘点员", created_at=at))
    stockdb.commit()
    assert [row["id"] for row in list_stocktakes(stockdb, "huaxing", 1, 0, "POSTED")] == ["FILTER-1"]
    assert [row["id"] for row in list_stocktakes(stockdb, "huaxing", 1, 1, "POSTED")] == ["FILTER-2"]
    assert len(list_stocktakes(stockdb, "huaxing")) == 3


def test_original_stocktake_saves_conclusion_and_clears_only_pending_review(stockdb):
    from app.models.auth import AuthIamState
    from app.schemas.carton_stocktake import PostedStocktakeReview
    from app.services.carton_stocktake import pending_stocktake_reviews, review_posted_stocktake
    from app.services.identity_policy import LOCK_KEY

    AuthIamState.__table__.create(stockdb.get_bind())
    stockdb.add(AuthIamState(key=LOCK_KEY, updated_at="2026-09-07"))
    stockdb.commit()
    doc = create(stockdb)
    submitted = action(stockdb, doc, "SUBMIT", actual="95")
    assert pending_stocktake_reviews(stockdb, "huaxing", "2026-09") == []
    assert pending_stocktake_reviews(stockdb, "huadeng") == []
    posted = action(stockdb, submitted, "CONFIRM", user=REVIEWER, posting_confirmed=True)
    pending = pending_stocktake_reviews(stockdb, "huaxing", "2026-09")
    assert [(row["id"], row["pending_count"]) for row in pending] == [(doc["id"], 1)]
    assert pending_stocktake_reviews(stockdb, "huaxing", "2026-08") == []
    fields = dict(factory_id="huaxing", expected_revision=posted["revision"], conclusion="已核对原仓位及五个差异")
    payload = PostedStocktakeReview(**fields)
    with pytest.raises(HTTPException) as denied:
        review_posted_stocktake(stockdb, doc["id"], payload, REVIEWER, lambda: REVIEWER)
    assert denied.value.status_code == 403
    stockdb.rollback()
    permissions = REVIEWER.permissions | {"carton_procurement:read", "carton_procurement:exception_manage"}
    reviewer = replace(REVIEWER, permissions=permissions, grants=(replace(REVIEWER.grants[0], permissions=permissions),))
    result = review_posted_stocktake(stockdb, doc["id"], payload, reviewer, lambda: reviewer)
    assert result["status"] == "POSTED" and result["pending_review_count"] == 0
    assert result["events"][-1]["action"] == "STOCKTAKE_DIFFERENCES_REVIEWED"
    assert result["events"][-1]["detail"]["reason"] == fields["conclusion"]
    assert pending_stocktake_reviews(stockdb, "huaxing") == []
    assert inventory_balances(stockdb, "huaxing")[0].balance == 95
    with pytest.raises(HTTPException) as stale:
        review_posted_stocktake(stockdb, doc["id"], payload, reviewer, lambda: reviewer)
    assert stale.value.status_code == 409
    stockdb.rollback()
    assert len(list(stockdb.scalars(select(Movement).where(Movement.source_type == "STOCKTAKE")))) == 1
