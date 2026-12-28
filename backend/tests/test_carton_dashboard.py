"""Dashboard semantics and bounded responses using synthetic data only."""
import importlib
import json
import pkgutil
import time
from datetime import date

from fastapi import HTTPException
import pytest
from sqlalchemy import create_engine, insert
from sqlalchemy.orm import Session

from app.services.carton_dashboard import Context, SourceIndex, alert_page, build_alerts, reminder
from app.services.carton_schedule_tracking import demand_snapshot
from app.services.auth import AuthContext, AuthGrantContext


@pytest.fixture
def reader():
    permissions = frozenset({"carton_procurement:read"})
    grant = AuthGrantContext(role_id="reviewer", role_name="测试", factory_id="huakang-b",
                             department="carton", permissions=permissions)
    return AuthContext("reader", "reader", "测试", (), ("reviewer",), permissions,
                       ("huakang-b",), ("carton",), grants=(grant,))


def row(index=0, **changes):
    return dict(contract_no=f"SC{index}", item_no=f"ITEM{index}", customer_code="TEST", customer_name="TEST", schedule_customer_code="TEST", schedule_customer_name="TEST",
                quantity=100, source_sheet="ITEM", source_row=index+2, source_reference=f"SO{index}", schedule_identity=f"KEY{index}",
                schedule_section="PENDING", customer_due_date="2026-10-10", match_status="MISSING_ORDER", **changes)


def batch(rows, identifier="B", **changes):
    return dict(id=identifier, factory_id="huakang-b", status="REQUIRES_REVIEW", original_filename="synthetic.xlsx", imported_by_name="TEST", created_at="2026-10-01", parse_summary={"rows": rows}, **changes)


def exception(r, identifier="E", category="MISSING_ORDER", batch_id="B", **changes):
    return dict(id=identifier, factory_id="huakang-b", source_type="WEEKLY_SCHEDULE", source_id=batch_id, exception_no=identifier,
        category=category, contract_no=r["contract_no"], item_no=r["item_no"], customer_name="TEST", customer_code="TEST", description="Review",
        status="OPEN", created_at="2026-10-01", **changes)


def context(orders=(), marks=None, rules=None, today=date(2026, 10, 2)):
    return Context("huakang-b", orders, [dict(factory_id="huakang-b", customer_code="TEST", customer_name="TEST", status="ACTIVE")], marks or {}, rules or {}, today)


def order(r, **changes):
    result = dict(id="O", factory_id="huakang-b", order_no="CT1", customer_code="TEST", customer_name="TEST", contract_no=r["contract_no"], item_no=r["item_no"], customer_po=r["source_reference"], status="CONFIRMED", product_order_quantity=100, product_name="TEST", split_records=[])
    result.update(changes)
    return result


@pytest.mark.parametrize("status", ["OPEN", "RESOLVED"])
def test_current_hold_and_reinstatement_supersede_prior_exceptions(status):
    from types import SimpleNamespace
    from app.services.carton_schedule_summary import EffectiveSchedule, Source
    r = row(template="unified-item", huakang_b=True, order_type="正单")
    current = batch([r])
    current["parse_summary"]["business_source"] = dict(system="CUSTOMER_ORDER_CENTER", source_kind="GENERATED")
    key = r["schedule_identity"]
    effective = EffectiveSchedule.__new__(EffectiveSchedule)
    effective.archived_b_keys = set()
    effective.good = {key: Source(SimpleNamespace(**current), r)}
    effective.jp_holds = {key: "新排期未找到原单"}
    old = dict(exception(r, category="QUANTITY_MISMATCH"), status=status)
    alerts = build_alerts(context([order(r, product_order_quantity=60)]), [current], [old], effective=effective)
    assert [a["kind"] for a in alert_page(alerts, kind="ACTIONABLE")["items"]] == ["SCHEDULE_HOLD"]
    if status == "RESOLVED":
        assert alert_page(alerts, kind="QUANTITY_INCREASE", status="ALL")["total"] == 1

    effective.jp_holds = {}
    if status == "RESOLVED":
        released = batch([r], "AFTER")
        released["parse_summary"]["business_source"] = current["parse_summary"]["business_source"]
        effective.good[key] = Source(SimpleNamespace(**released), r)
        restored = build_alerts(context(), [released, current], [old], effective=effective)
        assert alert_page(restored, kind="TIMING")["total"] == 1
        assert alert_page(restored, kind="ACTIONABLE")["total"] == 1
    cancelled = batch([dict(r, schedule_section="CANCELLED")], "OLD")
    previous = dict(old, source_id="OLD", category="SCHEDULE_CANCELLED")
    alerts = build_alerts(context(), [current, cancelled], [previous], effective=effective)
    assert [a["kind"] for a in alert_page(alerts, kind="ACTIONABLE")["items"]] == ["MISSING_ORDER"]


def test_resolved_exception_is_not_placed_order_and_latest_identity_wins():
    r = row()
    e = exception(r); e["status"] = "RESOLVED"
    old = {**r, "quantity": 900}
    alerts = build_alerts(context(), [batch([r]), batch([old], "OLD")], [e])
    assert len(alerts) == 1 and alerts[0]["status"] == "OPEN" and alerts[0]["scheduleQuantity"] == 100
    assert alerts[0]["reminder"]["state"] == "OVERDUE"
    assert not build_alerts(context(marks={r["schedule_identity"]: {"marked": True, "demand_snapshot": demand_snapshot(r)}}), [batch([r])], [e])
    withdrawn = batch([r]); withdrawn["status"] = "REJECTED"
    assert not build_alerts(context(), [withdrawn], [e])
    other = batch([r]); other["factory_id"] = "huaxing"
    assert not build_alerts(context(), [other], [e])


def test_ambiguity_and_cancelled_source_coordinates_remain_authoritative():
    r = row(); second = {**r, "source_row": 3, "source_reference": "SO2", "schedule_section": "CANCELLED"}
    lookup = SourceIndex([r, second])
    assert lookup.find(exception(r)) is None
    assert lookup.find(exception(r, category="SCHEDULE_CANCELLED")) is second
    e = exception(r); e["description"] = "review\n来源：ITEM · 第 2 行 · SO：SO0"
    assert lookup.find(e) is r
    e["description"] = "review\n来源：ITEM · 第 2 行 · SO：wrong"
    assert lookup.find(e) is None
    duplicate = {**r, "schedule_identity_duplicate": True}
    assert not build_alerts(context(), [batch([duplicate])], [])
    assert not build_alerts(context([order(r), order(r, id="O2")]), [batch([r])], [])


def test_placed_order_keeps_quantity_and_cancellation_but_draft_keeps_deadline():
    r = row()
    draft = build_alerts(context([order(r)]), [batch([r])], [])
    assert draft[0]["reminder"]["label"].endswith("待确认下单")
    placed = order(r, status="PENDING_SUPPLIER")
    assert not build_alerts(context([placed]), [batch([r])], [])
    increased = {**r, "quantity": 160}
    alerts = build_alerts(context([placed]), [batch([increased])], [exception(increased, category="QUANTITY_MISMATCH")])
    assert len(alerts) == 1 and alerts[0]["differenceQuantity"] == 60
    cancelled = {**r, "schedule_section": "CANCELLED"}
    alerts = build_alerts(context([placed], marks={r["schedule_identity"]: {"marked": True}}), [batch([cancelled])], [exception(cancelled, category="SCHEDULE_CANCELLED_AFTER_ORDER")])
    assert len(alerts) == 1 and alerts[0]["kind"] == "CANCELLED_AFTER_ORDER"


def test_deadline_zero_override_incomplete_date_and_business_midnight():
    r = row(); r["inspection_window"] = "2026-10-03"
    ctx = context(rules={"": {"lead_days": 3, "production_days": 7}, "TEST": {"lead_days": 0, "production_days": 0}})
    assert ctx.reminder(r)["deadline"] == "2026-10-03"
    assert ctx.reminder(r)["state"] == "DUE_SOON"
    assert context(rules=ctx.rules, today=date(2026, 10, 3)).reminder(r)["state"] == "DUE_TODAY"
    assert context(rules=ctx.rules, today=date(2026, 10, 4)).reminder(r)["state"] == "OVERDUE"
    assert ctx.reminder({**r, "customer_due_date": "2026-09-31"})["deadline"] == "2026-10-03"
    assert ctx.reminder({**r, "inspection_window": "TBD", "customer_due_date": "2026-09-31"})["state"] == "DATE_REVIEW"


def test_split_target_stops_timing_and_does_not_cross_customer_or_factory():
    r = row(carton_rule="10")
    target = dict(contract_no=r["contract_no"], customer_po=r["source_reference"], product_quantity=100,
                  lines=[dict(packaging_type="外箱", unit="箱", pending_quantity=10)])
    parent = order(r, contract_no="PARENT", status="PENDING_SUPPLIER",
                   split_records=[dict(status="ACTIVE", item_no=r["item_no"], targets=[target])])
    assert context([parent]).matching(r) == [parent]
    assert not build_alerts(context([parent]), [batch([r])], [])
    assert not context([{**parent, "factory_id": "huaxing"}]).matching(r)
    assert not context([{**parent, "customer_code": "OTHER"}]).matching(r)


def test_5000_rows_keep_counts_and_paging_without_cubic_matching():
    rows = [row(i) for i in range(5000)]
    start = time.monotonic()
    alerts = build_alerts(context(), [batch(rows)], [exception(r, f"E{i}") for i, r in enumerate(rows)])
    assert len(alerts) == 5000
    page = alert_page(alerts, offset=8, limit=8)
    assert page["total"] == page["summary"]["total"] == 5000
    assert len(page["items"]) == 8 and len(page["reminders"]) == 3
    assert page["items"][0]["contractNo"] == "SC8"
    assert alert_page(alerts, search="SC4999")["total"] == 1
    assert alert_page(alerts, customer="OTHER")["total"] == 0
    assert time.monotonic() - start < 8  # A generous guard against restoring the 62-million-scan path.


@pytest.fixture
def classified_alerts():
    rows = [row(i) for i in range(11)]
    rows[1].update(schedule_change="NEW", customer_due_date="2026-12-20")
    rows[2]["schedule_change"] = "NEW"
    for index in (3, 10):
        rows[index]["quantity"] = 160
    for index in (4, 8):
        rows[index]["quantity"] = 40
    for index in (5, 6):
        rows[index]["schedule_section"] = "CANCELLED"
    for index in (9, 10):
        rows[index].update(customer_code="OTHER", customer_name="OTHER", schedule_customer_code="OTHER", schedule_customer_name="OTHER")
    orders = [order(rows[i], id=f"O{i}", status="PENDING_SUPPLIER", customer_code=rows[i]["customer_code"], customer_name=rows[i]["customer_name"])
              for i in (3, 4, 5, 6, 7, 8, 10)]
    exceptions = [exception(rows[i], f"E{i}", category="SCHEDULE_CANCELLED" if i == 5 else "SCHEDULE_CANCELLED_AFTER_ORDER" if i == 6 else "QUANTITY_MISMATCH")
                  for i in (3, 4, 5, 6, 7, 8, 10)]
    for e in exceptions:
        e.update(customer_code=rows[int(e["id"][1:])]["customer_code"], customer_name=rows[int(e["id"][1:])]["customer_name"])
    next(e for e in exceptions if e["id"] == "E4")["status"] = "IN_PROGRESS"
    next(e for e in exceptions if e["id"] == "E8")["status"] = "RESOLVED"
    ctx = Context("huakang-b", orders, [dict(factory_id="huakang-b", customer_code=name, customer_name=name, status="ACTIVE")
                                     for name in ("TEST", "OTHER")], {}, {}, date(2026, 10, 2))
    return build_alerts(ctx, [batch(rows)], exceptions)


def test_alert_categories_cover_urgent_timing_and_all_reduction_kinds(classified_alerts):
    full = alert_page(classified_alerts, limit=20)
    assert full["category_summary"] == full["summary"] == dict(total=9, missing=3, increase=2, decrease=3)
    assert full["total"] == 10  # The future waiting row remains available, without urgent attention.
    timing = alert_page(classified_alerts, kind="TIMING", limit=20)
    assert {a["contractNo"] for a in timing["items"]} == {"SC0", "SC2", "SC9"}
    assert {a["kind"] for a in timing["items"]} == {"MISSING_ORDER", "NEW_ORDER"}
    assert timing["total"] == timing["summary"]["missing"] == 3
    reduction = alert_page(classified_alerts, kind="REDUCTION", limit=20)
    assert {a["kind"] for a in reduction["items"]} == {"QUANTITY_DECREASE", "SCHEDULE_CANCELLED", "CANCELLED_AFTER_ORDER"}
    assert reduction["total"] == reduction["summary"]["decrease"] == 3
    assert reduction["summary"]["total"] == 3
    assert timing["category_summary"] == reduction["category_summary"] == full["category_summary"]


@pytest.mark.parametrize("status", ["OPEN", "ALL"])
def test_actionable_alert_kind_agrees_with_total_card_and_excludes_waiting_history(classified_alerts, status):
    page = alert_page(classified_alerts, kind="ACTIONABLE", status=status, limit=20)
    assert page["total"] == page["summary"]["total"] == page["category_summary"]["total"] == 9
    assert {a["contractNo"] for a in page["items"]} == {"SC0", "SC2", "SC3", "SC4", "SC5", "SC6", "SC7", "SC9", "SC10"}
    assert {a["status"] for a in page["items"]} == {"OPEN", "IN_PROGRESS"}
    assert all(not a["reminder"] or a["reminder"]["attention"] for a in page["items"])
    filtered = alert_page(classified_alerts, kind="ACTIONABLE", status=status, customer="TEST", search="SC4")
    assert filtered["total"] == filtered["category_summary"]["total"] == 1
    assert filtered["items"][0]["status"] == "IN_PROGRESS"
    legacy = alert_page(classified_alerts, kind="ALL", status=status, limit=20)
    assert legacy["total"] == (10 if status == "OPEN" else 11)
    assert any(a["contractNo"] == "SC1" and a["reminder"]["state"] == "WAIT" for a in legacy["items"])
    assert any(a["status"] == "RESOLVED" for a in legacy["items"]) == (status == "ALL")


def test_alert_category_counts_share_customer_keyword_and_status_scope(classified_alerts):
    expected = dict(total=7, missing=2, increase=1, decrease=3)
    page = alert_page(classified_alerts, customer="TEST", kind="QUANTITY_INCREASE", limit=20)
    assert page["category_summary"] == expected
    assert page["summary"] == dict(total=1, missing=0, increase=1, decrease=0)
    assert [a["contractNo"] for a in page["items"]] == ["SC3"]
    keyword = alert_page(classified_alerts, customer="TEST", search=" sc4 ", kind="REDUCTION")
    assert keyword["category_summary"] == keyword["summary"] == dict(total=1, missing=0, increase=0, decrease=1)
    assert keyword["items"][0]["status"] == "IN_PROGRESS"
    other = alert_page(classified_alerts, search="other", kind="TIMING")
    assert other["category_summary"] == dict(total=2, missing=1, increase=1, decrease=0)
    assert [a["contractNo"] for a in other["items"]] == ["SC9"]
    all_statuses = alert_page(classified_alerts, customer="TEST", status="ALL", kind="REDUCTION", limit=20)
    assert all_statuses["total"] == 4 and all_statuses["category_summary"] == expected
    assert all_statuses["summary"] == dict(total=3, missing=0, increase=0, decrease=3)
    assert not any(a["status"] == "RESOLVED" for a in all_statuses["reminders"])
    resolved_search = alert_page(classified_alerts, status="ALL", search="SC8", kind="REDUCTION")
    assert resolved_search["total"] == 1
    assert resolved_search["summary"] == resolved_search["category_summary"] == dict(total=0, missing=0, increase=0, decrease=0)


@pytest.mark.parametrize("kind, contracts", [
    ("MISSING_ORDER", {"SC0", "SC9"}),
    ("NEW_ORDER", {"SC1", "SC2"}),
    ("QUANTITY_INCREASE", {"SC3", "SC10"}),
    ("QUANTITY_DECREASE", {"SC4"}),
    ("QUANTITY_REVIEW", {"SC7"}),
    ("SCHEDULE_CANCELLED", {"SC5"}),
    ("CANCELLED_AFTER_ORDER", {"SC6"}),
])
def test_individual_alert_kinds_keep_existing_meaning(classified_alerts, kind, contracts):
    page = alert_page(classified_alerts, kind=kind, limit=20)
    assert {a["contractNo"] for a in page["items"]} == contracts
    assert page["total"] == len(contracts)
    assert page["category_summary"] == dict(total=9, missing=3, increase=2, decrease=3)
    if kind == "NEW_ORDER":
        assert page["summary"] == dict(total=1, missing=1, increase=0, decrease=0)


def test_alert_categories_filter_before_paging_and_keep_full_counts(classified_alerts):
    full = alert_page(classified_alerts, customer="TEST", kind="REDUCTION", limit=20)
    second = alert_page(classified_alerts, customer="TEST", kind="REDUCTION", offset=1, limit=1)
    assert second["items"] == full["items"][1:2]
    assert second["total"] == full["total"] == 3
    assert second["summary"] == full["summary"]
    assert second["category_summary"] == full["category_summary"]
    assert second["reminders"] == full["reminders"]
    assert (second["offset"], second["limit"]) == (1, 1)
    empty = alert_page(classified_alerts, customer="UNKNOWN", kind="TIMING")
    assert empty["items"] == empty["reminders"] == [] and empty["total"] == 0
    assert empty["summary"] == empty["category_summary"] == dict(total=0, missing=0, increase=0, decrease=0)


def test_workspace_categories_reuse_one_factory_alert_snapshot(classified_alerts, monkeypatch, reader):
    from app.services import carton_dashboard
    seen = []
    ctx = context()

    def read_alerts(db, factory, *, include_weekly=False):
        assert include_weekly
        seen.append(factory)
        return ctx, [], [], classified_alerts

    monkeypatch.setattr(carton_dashboard, "read_alerts", read_alerts)
    monkeypatch.setattr(carton_dashboard, "weekly_attention", lambda *args: 0)
    monkeypatch.setattr("app.services.carton_positions.position_balances", lambda *args: [])
    monkeypatch.setattr("app.services.carton_order_queries.follow_up_count", lambda *args, **kwargs: 0)
    result = carton_dashboard.workspace(None, "huakang-b", reader, customer="TEST", kind="TIMING", limit=1)
    assert seen == ["huakang-b"]
    assert result["total"] == 2 and len(result["items"]) == 1
    assert result["summary"] == dict(total=2, missing=2, increase=0, decrease=0)
    assert result["category_summary"] == dict(total=7, missing=2, increase=1, decrease=3)


@pytest.fixture
def db():
    import app.models
    from app.db import Base
    for module in pkgutil.iter_modules(app.models.__path__):
        importlib.import_module("app.models." + module.name)
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def test_workspace_reads_all_effective_batches_excludes_deleted_and_limits_payload(db, reader):
    from app.models.carton_procurement import CartonCustomer, CartonOrder, CartonImportBatch
    from app.services.carton_dashboard import workspace, alert_context
    audit = dict(created_by="TEST", updated_by="TEST", created_at="2026-10-01", updated_at="2026-10-01")
    db.add(CartonCustomer(id="C", factory_id="huakang-b", customer_code="TEST", customer_name="TEST", status="ACTIVE", **audit))
    for i in range(55):
        db.add(CartonImportBatch(id=f"B{i}", factory_id="huakang-b", import_type="WEEKLY_SCHEDULE", original_filename="test.xlsx", source_sha256=str(i), import_profile="", content_type="application/xlsx", source_size_bytes=1,
            status="REQUIRES_REVIEW", imported_by="TEST", imported_by_name="TEST", created_at=f"2026-09-{(i % 28)+1:02d}", parse_summary_json=json.dumps({"rows": [row(i)]})))
    for i, deleted in enumerate([None, "2026-10-01"]):
        db.add(CartonOrder(id=f"O{i}", factory_id="huakang-b", order_no=f"CT{i}", customer_code="TEST", customer_name="TEST", supplier_id="S", supplier_name_snapshot="S",
            contract_no="OTHER", item_no="OTHER", order_date="2026-10-01", due_date="2026-10-12", product_order_quantity=100, status="CONFIRMED", deleted_at=deleted, **audit))
    db.commit()
    result = workspace(db, "huakang-b", reader, limit=8)
    assert result["total"] == 55 and result["pending_order_count"] == 1
    assert len(result["items"]) == 8 and "parse_summary" not in json.dumps(result, default=str)
    assert len(result["recent_orders"]) == 1 and not db.dirty
    detail = alert_context(db, "huakang-b", result["items"][0]["id"])
    assert len(detail["batch"]["parse_summary"]["rows"]) == 1
    with pytest.raises(HTTPException):
        alert_context(db, "huaxing", result["items"][0]["id"])


def test_schedule_audit_replays_many_events_with_one_source_index_per_reader(db, monkeypatch):
    from app.models.carton_procurement import CartonAuditEvent, CartonImportBatch, CartonOrder
    from app.services import carton_schedule_order_actions as core
    from app.services.carton_schedule_tracking import identity, legacy_identity

    factory = "huakang-b"
    now = "2026-10-01"
    rows = [dict(row(i), order_type="正单", customer_po=f"PO{i}") for i in range(200)]
    db.add(CartonImportBatch(id="B", factory_id=factory, import_type="WEEKLY_SCHEDULE", original_filename="test.xlsx",
        source_sha256="synthetic", source_size_bytes=1, content_type="application/xlsx", status="REQUIRES_REVIEW",
        imported_by="TEST", imported_by_name="TEST", created_at=now, parse_summary_json=json.dumps({"rows": rows})))
    def add_event(event_id, source, entity_type, event_type, **extra):
        detail = dict(batch_id="B", source_sheet=source["source_sheet"], source_row=source["source_row"], **extra)
        db.add(CartonAuditEvent(id=event_id, factory_id=factory, event_type=event_type, entity_type=entity_type,
            entity_id=legacy_identity(source), actor_user_id="TEST", actor_name="TEST", created_at=now,
            detail_json=json.dumps(detail)))

    expected_marks, expected_links = {}, {}
    for i, source in enumerate(rows[:40]):
        add_event(f"M{i}", source, "schedule_order_mark", "SCHEDULE_ORDER_MARK_CHANGED", marked=True)
        expected_marks[identity(source)] = demand_snapshot(source)
    for i, source in enumerate(rows[40:80], start=40):
        order_id = f"O{i}"
        # A matching audit/order pair still fails validation when its original source PO differs.
        customer_po = "STALE" if i == 40 else source["customer_po"]
        db.add(CartonOrder(id=order_id, factory_id=factory, order_no=order_id, customer_code="TEST", customer_name="TEST",
            supplier_id="S", supplier_name_snapshot="S", contract_no=source["contract_no"], item_no=source["item_no"],
            customer_po=customer_po, order_date=now, due_date=now, product_order_quantity=100, status="CONFIRMED",
            created_by="TEST", updated_by="TEST", created_at=now, updated_at=now))
        add_event(f"L{i}", source, "schedule_order_link", "SCHEDULE_ORDER_LINKED", order_id=order_id,
            customer_po=customer_po, contract_no=source["contract_no"], item_no=source["item_no"], po_semantics="SOURCE_PO")
        if i != 40:
            expected_links[identity(source)] = [order_id]
    db.commit()

    calls = []
    def counting(function):
        def count(source):
            calls.append(function.__name__)
            return function(source)
        return count

    for name in ("identity", "legacy_identity", "so_identity"):
        monkeypatch.setattr(core, name, counting(getattr(core, name)))
    marks = core.schedule_order_marks(db, factory)
    assert {key: value["demand_snapshot"] for key, value in marks.items() if value["marked"]} == expected_marks
    assert core._schedule_order_links(db, factory) == expected_links
    assert len(calls) <= 6 * len(rows) + 3 * 80
    assert not db.dirty


def test_dashboard_routes_require_factory_permission(monkeypatch):
    from test_molding_sample_api import make_client, login_as
    with make_client(monkeypatch) as client:
        assert client.get('/api/carton-procurement/dashboard/workspace', params={'factory_id': 'huaxing'}).status_code == 401
        assert client.get('/api/carton-procurement/dashboard/alert-context', params={'factory_id': 'huaxing', 'alert_id': 'SYNTHETIC'}).status_code == 401
        login_as(client, 'warehouse_keeper')
        for endpoint in ('workspace', 'alert-context'):
            assert client.get(f'/api/carton-procurement/dashboard/{endpoint}', params={'factory_id': 'huakang-b', 'alert_id': 'SYNTHETIC'}).status_code == 403
        response = client.get('/api/carton-procurement/dashboard/workspace', params={'factory_id': 'huaxing'})
        assert response.status_code == 200, response.text
        for kind in ('TIMING', 'REDUCTION', 'ACTIONABLE'):
            response = client.get('/api/carton-procurement/dashboard/workspace', params={'factory_id': 'huaxing', 'kind': kind})
            assert response.status_code == 200, response.text
            assert set(response.json()['category_summary']) == {'total', 'missing', 'increase', 'decrease'}
            assert client.get('/api/carton-procurement/dashboard/workspace', params={'factory_id': 'huakang-b', 'kind': kind}).status_code == 403
        assert client.get('/api/carton-procurement/dashboard/workspace', params={'factory_id': 'group'}).status_code in (400, 403, 422)
        assert client.get('/api/carton-procurement/dashboard/workspace', params={'factory_id': 'huaxing', 'limit': 5000}).status_code == 422


def test_search_keeps_contiguous_case_insensitive_text():
    from app.services.carton_dashboard import text_matches
    assert text_matches(["SO-123", "Customer name"], "  customer NAME ")
    assert not text_matches(["SO-123", "Customer name"], "SO name")
    assert not text_matches(["SO-123", "Customer name"], "name Customer")


def test_workspace_inventory_keeps_units_precision_and_filters(db, monkeypatch, reader):
    from decimal import Decimal
    from types import SimpleNamespace
    from app.services.carton_dashboard import workspace
    def balance(customer, unit, quantity):
        return SimpleNamespace(customer_name=customer, unit=unit, balance=Decimal(quantity), latest_movement_at="2026-10-01T12:00:00",
            latest_document_no="IN-1", contract_no="SC-1", item_no="ITEM", packaging_type="外箱", paper_quality="A", specification="", latest_location="")
    seen = []
    def balances(session, factory):
        seen.append(factory)
        return [balance("TEST", "个", "100.0001"), balance("TEST", "张", "90"), balance("OTHER", "个", "165"), balance("TEST", "个", "-2")]
    monkeypatch.setattr("app.services.carton_positions.position_balances", balances)
    result = workspace(db, "huakang-b", reader)
    assert {i["unit"]: i["quantity"] for i in result["inventory_by_unit"]} == {"个": "265.0001", "张": "90"}
    result = workspace(db, "huakang-b", reader, customer="TEST", search="外箱 A")
    assert {i["unit"]: i["quantity"] for i in result["inventory_by_unit"]} == {"个": "100.0001", "张": "90"}
    assert workspace(db, "huakang-b", reader, search="not present")["inventory_by_unit"] == []
    assert seen == ["huakang-b"] * 3



def test_template_samples_are_not_actionable_alerts_and_keep_the_exception_read_only():
    example = {**row(), "template": "unified-item", "order_type": "正单",
               "contract_no": "CTR-2608-001", "note": "模拟数据：首单"}
    real = {**row(1), "template": "unified-item", "order_type": "正单", "note": "模拟数据：首单"}
    persisted = exception(example, "EXAMPLE")
    ctx = context()
    alerts = build_alerts(ctx, [batch([example, real])], [persisted])
    assert [alert["contractNo"] for alert in alerts] == [real["contract_no"]]
    assert ctx.quiet_exceptions == {"EXAMPLE"}
    assert persisted["status"] == "OPEN"


def test_weekly_and_alerts_share_only_unchanged_source_matches(db, monkeypatch, reader):
    from collections import Counter
    from app.models.carton_procurement import CartonImportBatch
    from app.services import carton_dashboard as dashboard

    # Same contract/item, two POs without SO. A third source has a historical
    # conflict cleared for weekly classification only, not for raw reminders.
    rows = [dict(row(i), source_reference='', customer_po=f'P{i}', contract_no='K', item_no='I',
                 template='unified-item', order_type='正单',
                 schedule_change='REVIEW_REQUIRED' if i == 3 else 'BASELINE') for i in (1, 2, 3)]
    db.add(CartonImportBatch(id='sample', factory_id='huakang-b', import_type='WEEKLY_SCHEDULE',
        original_filename='test.xlsx', source_sha256='fake', source_size_bytes=1, content_type='application/xlsx',
        status='CONFIRMED', imported_by='TEST', created_at='2026-10-01',
        parse_summary_json=json.dumps({'parser_version': 'schedule-item-source-customer-po-v8', 'rows': rows})))
    db.commit()
    calls = Counter()
    original = Context.matching

    def count(self, source):
        calls[source['customer_po']] += 1
        return original(self, source)

    monkeypatch.setattr(Context, 'matching', count)
    for _ in range(2):
        calls.clear()
        ctx, _, _, alerts = dashboard.read_alerts(db, 'huakang-b', include_weekly=True)
        assert [entry.source.row['customer_po'] for entry in ctx.schedule_queue] == ['P1', 'P2', 'P3']
        assert {a['sourceRow']['customer_po'] for a in alerts} == {'P1', 'P2'}
        assert calls == {'P1': 1, 'P2': 1, 'P3': 2}
    _, _, _, direct = dashboard.read_alerts(db, 'huakang-b')
    assert alerts == direct


def test_weekly_extra_decision_order_is_not_reused_as_a_live_alert_match():
    from types import SimpleNamespace
    from app.services.carton_schedule_summary import Source, classify

    r = row(template='unified-item', order_type='正单')
    placed = order(r, status='PENDING_SUPPLIER')
    decision = {'order_id': placed['id'], 'changes': ['数量']}
    state = {'matching_order_ids': [], 'decision': decision}
    ctx = context([placed], marks={r['schedule_identity']: state})
    source = Source(SimpleNamespace(id='B', factory_id='huakang-b'), r)
    evidence = {}
    result = classify(ctx, source, blocked=False, decision=decision, marked=False, weekly_evidence=evidence)
    assert result[2] == [placed]
    assert not evidence
    alert, = build_alerts(ctx, [batch([r])], [], weekly_evidence=evidence)
    assert alert['order'] is None and alert['reminder']['state'] == 'CHANGE_REVIEW'
