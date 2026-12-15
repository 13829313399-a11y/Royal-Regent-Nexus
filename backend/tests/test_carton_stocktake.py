import json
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


@pytest.mark.parametrize("command", ["CONFIRM", "AUTO_SUBMIT"])
@pytest.mark.parametrize("actual", ["98", "100"])
def test_confirm_directly_posts_creator_count_once(stockdb, actual, command):
    doc = create(stockdb)
    posted = action(stockdb, doc, command, actual=actual, posting_confirmed=True)
    assert posted["status"] == "POSTED"
    assert posted["submitted_by"] == posted["reviewed_by"] == CREATOR.id
    assert inventory_balances(stockdb, "huaxing")[0].balance == D(actual)
    assert load_valuation(stockdb, "huaxing").balances.popitem()[1].amount == D(actual)*2
    event = next(e for e in posted["events"] if e["action"] == "STOCKTAKE_CONFIRM")
    assert event["detail"]["posting_confirmed"] is True
    assert D(event["detail"]["lines"][0]["actual_quantity"]) == D(actual)
    with pytest.raises(HTTPException): action(stockdb, doc, command, actual=actual, posting_confirmed=True)
    stockdb.rollback()
    assert len(list(stockdb.scalars(select(Movement).where(Movement.source_type == "STOCKTAKE")))) == (0 if actual == "100" else 1)
    assert posted["pending_review_count"] == (0 if actual == "100" else 1)


def test_auto_submit_routes_current_count_once_and_review_preserves_intervening_issue(stockdb):
    draft = action(stockdb, create(stockdb), "SAVE", actual="98")
    pending = action(stockdb, draft, "AUTO_SUBMIT", actual="95", posting_confirmed=True)
    assert pending["status"] == "SUBMITTED" and not pending["reviewed_by"]
    assert pending["lines"][0]["current_quantity"] == 100 and not pending["lines"][0]["movement_id"]
    assert not pending["pending_review_count"]
    event = pending["events"][-1]
    assert event["action"] == "STOCKTAKE_SUBMIT" and not event["detail"]["posting_confirmed"]
    assert event["detail"]["review_assessment"]["requires_supervisor"]
    for target, user in [(draft, CREATOR), (pending, REVIEWER)]:
        with pytest.raises(HTTPException):
            action(stockdb, target, "AUTO_SUBMIT", user=user, posting_confirmed=True)
        stockdb.rollback()
    change(stockdb, "-1")
    fresh = stocktake_detail(stockdb, "huaxing", draft["id"])
    posted = action(stockdb, fresh, "CONFIRM", user=REVIEWER, posting_confirmed=True)
    assert posted["lines"][0]["current_quantity"] == 94 and posted["status"] == "POSTED"
    assert load_valuation(stockdb, "huaxing").balances.popitem()[1].amount == 188
    assert list(stockdb.scalars(select(Movement.quantity).where(Movement.source_type == "STOCKTAKE"))) == [-5]


@pytest.mark.parametrize("price,actual,trigger", [
    ("250", "98", "差异绝对金额合计达到门槛"),
    ("0", "99", "差异成本尚未确定"),
])
def test_auto_submit_routes_whole_document_by_cost(stockdb, price, actual, trigger):
    seed(stockdb, [movement("b", "100", price, item_no="OTHER")])
    doc = create(stockdb, ["a", "b"])
    lines = [dict(id=line["id"], actual_quantity=actual if line["item_no"] == "OTHER" else "101", reason="已复点")
             for line in doc["lines"]]
    result = action(stockdb, doc, "AUTO_SUBMIT", lines=lines, posting_confirmed=True)
    assert result["status"] == "SUBMITTED" and trigger in result["review_assessment"]["triggers"]
    assert all(not line["movement_id"] and line["current_quantity"] == 100 for line in result["lines"])


def test_auto_submit_checks_lock_even_when_review_needed(stockdb, monkeypatch):
    doc = create(stockdb)
    def locked(*args):
        raise HTTPException(409, "月份已锁账")
    monkeypatch.setattr(ledger, "_ensure_period_open", locked)
    with pytest.raises(HTTPException, match="月份已锁账"):
        action(stockdb, doc, "AUTO_SUBMIT", actual="0", posting_confirmed=True)
    stockdb.rollback()
    assert stocktake_detail(stockdb, "huaxing", doc["id"])["status"] == "DRAFT"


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


@pytest.mark.parametrize("action_name,submit_first", [("CONFIRM", False), ("CONFIRM", True), ("APPROVE", True), ("AUTO_SUBMIT", False)])
def test_supervisor_can_post_own_large_difference_with_audit(stockdb, action_name, submit_first):
    supervisor_creator = actor(CREATOR.id, True)
    doc = create(stockdb)
    if submit_first:
        doc = action(stockdb, doc, "SUBMIT", actual="0", user=supervisor_creator)
    result = action(stockdb, doc, action_name, actual="0", user=supervisor_creator, posting_confirmed=True)
    assert result["status"] == "POSTED" and result["pending_review_count"] == 1
    assert result["created_by"] == result["submitted_by"] == result["reviewed_by"] == supervisor_creator.id
    recorded = "CONFIRM" if action_name == "AUTO_SUBMIT" else action_name
    event = next(row for row in result["events"] if row["action"] == f"STOCKTAKE_{recorded}")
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
@pytest.mark.parametrize("command", ["CONFIRM", "AUTO_SUBMIT"])
def test_direct_confirmation_requires_explicit_valid_current_count(stockdb, override, command):
    doc = create(stockdb)
    with pytest.raises(HTTPException):
        action(stockdb, doc, command, **{"posting_confirmed": True, **override})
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
    valid = {"id": doc["lines"][0]["id"], "actual_quantity": 98, "reason": ""}
    for lines in ([], [{"id": "other", "actual_quantity": 0}], [valid, valid]):
        with pytest.raises(HTTPException): action(stockdb, doc, "SUBMIT", lines=lines)
        stockdb.rollback()
    with pytest.raises(HTTPException, match="差异原因"):
        action(stockdb, doc, "SUBMIT", lines=[valid])
    stockdb.rollback()
    submitted = action(stockdb, doc, "SUBMIT", lines=[dict(valid, reason="破损")])
    assert submitted["status"] == "SUBMITTED"
    assert D(submitted["lines"][0]["difference"]) == -2
    assert submitted["lines"][0]["reason"] == "破损"


@pytest.mark.parametrize("actual", ["0", "102"])
def test_missing_reason_only_allowed_on_draft_or_zero_difference(stockdb, actual):
    doc = create(stockdb)
    counts = [dict(id=doc["lines"][0]["id"], actual_quantity=actual, reason="   ")]
    saved = action(stockdb, doc, "SAVE", lines=counts)
    assert saved["status"] == "DRAFT"
    with pytest.raises(HTTPException, match="差异原因"):
        action(stockdb, saved, "AUTO_SUBMIT", lines=counts, posting_confirmed=True)
    stockdb.rollback()
    counts[0]["actual_quantity"] = "100"
    assert action(stockdb, saved, "AUTO_SUBMIT", lines=counts, posting_confirmed=True)["status"] == "POSTED"


def test_takeover_preserves_creator_and_blocks_old_writer(stockdb):
    doc = action(stockdb, create(stockdb), "SAVE")
    with pytest.raises(HTTPException) as denied:
        action(stockdb, doc, "TRANSFER", assignee_id=REVIEWER.id)
    assert denied.value.status_code == 403
    stockdb.rollback()
    taken = action(stockdb, doc, "TRANSFER", user=REVIEWER, assignee_id=REVIEWER.id)
    assert taken["assignee_id"] == REVIEWER.id and taken["created_by"] == CREATOR.id
    assert taken["events"][-1]["detail"]["previous_id"] == CREATOR.id
    assert taken["lines"][0]["actual_quantity"] == 98
    for stale, code in [(doc, 409), (taken, 403)]:
        with pytest.raises(HTTPException) as blocked:
            action(stockdb, stale, "SAVE")
        assert blocked.value.status_code == code
        stockdb.rollback()
    assert action(stockdb, taken, "SAVE", user=REVIEWER)["assignee_id"] == REVIEWER.id


def test_count_date_bounds_and_actual_approval_time(stockdb, monkeypatch):
    doc = create(stockdb)
    for date in ("2026-09-06", "2026-09-08"):
        with pytest.raises(HTTPException, match="入账日期"):
            action(stockdb, doc, "SUBMIT", posting_date=date)
        stockdb.rollback()
    submitted = action(stockdb, doc, "SUBMIT", posting_date="2026-09-07")
    monkeypatch.setattr(ledger, "now_text", lambda: "2026-09-08T07:05:00+08:00")
    with pytest.raises(HTTPException, match="不能直接修改"):
        action(stockdb, submitted, "APPROVE", user=REVIEWER, posting_date="2026-09-08")
    stockdb.rollback()
    posted = action(stockdb, submitted, "APPROVE", user=REVIEWER)
    flow = stockdb.get(Movement, posted["lines"][0]["movement_id"])
    assert flow.occurred_at.startswith("2026-09-07") and posted["reviewed_at"].startswith("2026-09-08")
    assert posted["posting_date"] == "2026-09-07"


def test_next_day_issue_requires_return_for_new_date(stockdb, monkeypatch):
    doc = action(stockdb, create(stockdb), "SUBMIT")
    monkeypatch.setattr(ledger, "now_text", lambda: "2026-09-08T10:00:00+08:00")
    change(stockdb, "-10")
    with pytest.raises(HTTPException, match="入账日期"):
        action(stockdb, doc, "APPROVE", user=REVIEWER)
    stockdb.rollback()
    assert stocktake_detail(stockdb, "huaxing", doc["id"])["status"] == "SUBMITTED"
    returned = action(stockdb, doc, "RETURN", user=REVIEWER, reason="核对日期")
    assert returned["lines"][0]["fixed_count"]
    repost = action(stockdb, returned, "CONFIRM", posting_date="2026-09-08", posting_confirmed=True)
    assert repost["lines"][0]["current_quantity"] == 88


@pytest.mark.parametrize("during_draft", [False, True])
def test_fixed_loss_that_would_go_negative_can_be_recounted(stockdb, monkeypatch, during_draft):
    submitted = action(stockdb, create(stockdb), "AUTO_SUBMIT", actual="95", posting_confirmed=True)
    monkeypatch.setattr(ledger, "now_text", lambda: "2026-09-08T10:00:00+08:00")
    change(stockdb, "-1" if during_draft else "-96")
    draft = action(stockdb, submitted, "RETURN", user=REVIEWER, reason="日期已变动")
    if during_draft:
        assert draft["lines"][0]["fixed_count"]
        change(stockdb, "-95")
        draft = stocktake_detail(stockdb, "huaxing", draft["id"])
        assert draft["lines"][0]["shortage"] and draft["lines"][0]["needs_return"]
    else:
        assert not draft["lines"][0]["fixed_count"]
    posted = action(stockdb, draft, "AUTO_SUBMIT", actual="4", posting_confirmed=True, posting_date="2026-09-08")
    assert posted["status"] == "POSTED" and posted["lines"][0]["current_quantity"] == 4


def test_returned_fixed_lines_cannot_be_submitted_to_a_locked_month(stockdb, monkeypatch):
    from test_carton_inventory_valuation import closing, advance
    from datetime import datetime
    from zoneinfo import ZoneInfo
    doc = action(stockdb, create(stockdb), "SUBMIT")
    monkeypatch.setattr(ledger, "now_text", lambda: "2026-09-08T10:00:00+08:00")
    change(stockdb, "-10")
    draft = action(stockdb, doc, "RETURN", user=REVIEWER, reason="核对业务日期")
    assert draft["lines"][0]["fixed_count"]
    monkeypatch.setattr(ledger, "business_now", lambda: datetime(2026, 10, 1, tzinfo=ZoneInfo("Asia/Shanghai")))
    monkeypatch.setattr(ledger, "now_text", lambda: "2026-10-01T10:00:00+08:00")
    month = closing(stockdb)
    for status in ("PENDING", "CONFIRMED", "LOCKED"):
        month = advance(stockdb, month, status)
    for command in ("SUBMIT", "AUTO_SUBMIT"):
        with pytest.raises(HTTPException, match="锁账"):
            action(stockdb, draft, command, posting_confirmed=True, posting_date="2026-09-08")
        stockdb.rollback()
    assert stocktake_detail(stockdb, "huaxing", doc["id"])["status"] == "DRAFT"


def test_transfer_recount_is_limited_to_changed_position(stockdb):
    seed(stockdb, [movement("b", "100", "3", item_no="OTHER")])
    doc = create(stockdb, ["a", "b"])
    change(stockdb, "-10")
    doc = stocktake_detail(stockdb, "huaxing", doc["id"])
    assert [line["item_no"] for line in doc["lines"] if line["changed"]] == ["I"]
    submitted = action(stockdb, doc, "SUBMIT", actual="88")
    balance = next(r for r in inventory_balances(stockdb, "huaxing") if r.item_no == "OTHER")
    relocate_inventory(stockdb, CartonInventoryRelocateRequest(factory_id="huaxing", reference_movement_id="b",
        expected_location_revision=balance.location_revision, location="B"), CREATOR)
    change(stockdb, "-10")
    returned = action(stockdb, submitted, "RETURN", user=REVIEWER, reason="调仓")
    fixed, recount = sorted(returned["lines"], key=lambda r: r["item_no"])
    assert fixed["fixed_count"] and fixed["difference"] == -2 and fixed["current_quantity"] == 80
    assert recount["actual_quantity"] is None and recount["needs_return"]
    counts = [dict(id=fixed["id"], actual_quantity="88", reason=fixed["reason"]),
              dict(id=recount["id"], actual_quantity="0", reason="")]
    posted = action(stockdb, returned, "CONFIRM", user=CREATOR, lines=counts, posting_confirmed=True)
    assert next(r for r in posted["lines"] if r["id"] == fixed["id"])["current_quantity"] == 78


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


def posted_gain_without_stock(stockdb):
    change(stockdb, "-100")
    ref = inventory_balances(stockdb, "huaxing")[0].latest_movement_id
    doc = action(stockdb, create(stockdb, [ref]), "SUBMIT", actual="3")
    posted = action(stockdb, doc, "APPROVE", user=REVIEWER)
    identifier = posted["lines"][0]["movement_id"]
    assert stockdb.get(Movement, identifier).unit_price == 0
    assert identifier in {row.id for row in load_valuation(stockdb, "huaxing").missing}
    return identifier


def test_zero_stock_gain_price_refreshes_closings_after_full_use(stockdb):
    from test_carton_inventory_valuation import advance, closing
    from app.schemas.carton_procurement import CartonInventoryPriceConfirmRequest
    identifier = posted_gain_without_stock(stockdb)
    change(stockdb, "-3")
    current = advance(stockdb, closing(stockdb), "PENDING")
    following = closing(stockdb, "2026-10")
    issue = ledger.closing_out(stockdb, current).pricing_issues[0]
    assert issue.source_type == "STOCKTAKE" and issue.can_price
    assert issue.gain_quantity == 3 and issue.location
    assert (issue.contract_no, issue.specification, issue.paper_quality) == ("C", "1x1x1", "A33")
    with pytest.raises(HTTPException, match="计价问题"):
        advance(stockdb, current, "CONFIRMED")
    request = CartonInventoryPriceConfirmRequest(factory_id="huaxing", unit_price=3,
                                                 zero_price_confirmed=True, reason="盘盈成本核实")
    ledger.confirm_inventory_price(stockdb, identifier, request, REVIEWER)
    evidence = stockdb.scalar(select(Audit.detail_json).where(
        Audit.entity_id == identifier, Audit.event_type == "INVENTORY_PRICE_CONFIRMED"))
    assert json.loads(evidence)["zero_price_confirmed"] is False
    assert stockdb.get(Movement, identifier).unit_price == 0
    valuation = load_valuation(stockdb, "huaxing")
    assert valuation.amounts[identifier] == 9 and not valuation.missing
    for month in (current, following):
        assert month.status == "DRAFT" and month.ending_amount == 0
        advance(stockdb, advance(stockdb, month, "PENDING"), "CONFIRMED")
    with pytest.raises(HTTPException, match="已核实"):
        ledger.confirm_inventory_price(stockdb, identifier, request, REVIEWER)


def test_zero_stock_gain_price_requires_matching_posted_line_and_open_period(stockdb):
    from test_carton_inventory_valuation import closing
    from app.schemas.carton_procurement import CartonInventoryPriceConfirmRequest
    identifier = posted_gain_without_stock(stockdb)
    request = CartonInventoryPriceConfirmRequest(factory_id="huaxing", unit_price=3)
    line = stockdb.scalar(select(CartonStocktakeLine).where(CartonStocktakeLine.movement_id == identifier))
    line.movement_id = "other"
    stockdb.flush()
    with pytest.raises(HTTPException, match="盘盈"):
        ledger.confirm_inventory_price(stockdb, identifier, request, REVIEWER)
    stockdb.rollback()
    current = closing(stockdb)
    current.status = "LOCKED"
    stockdb.commit()
    with pytest.raises(HTTPException, match="锁账"):
        ledger.confirm_inventory_price(stockdb, identifier, request, REVIEWER)


def test_gain_with_unpriced_stock_cannot_override_original_source(stockdb):
    from app.schemas.carton_procurement import CartonInventoryPriceConfirmRequest
    stockdb.get(Movement, "a").unit_price = 0
    stockdb.commit()
    doc = action(stockdb, create(stockdb), "SUBMIT", actual="103")
    posted = action(stockdb, doc, "APPROVE", user=REVIEWER)
    identifier = posted["lines"][0]["movement_id"]
    request = CartonInventoryPriceConfirmRequest(factory_id="huaxing", unit_price=3)
    with pytest.raises(HTTPException, match="原库存"):
        ledger.confirm_inventory_price(stockdb, identifier, request, REVIEWER)
    assert [m.id for m in load_valuation(stockdb, "huaxing").missing] == ["a"]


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
