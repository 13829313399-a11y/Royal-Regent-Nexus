"""Factory view reuse must not change the answers of the live readers."""
from datetime import datetime
import json

from fastapi import HTTPException
import pytest
from sqlalchemy import select, update

from test_carton_dashboard import db
from test_carton_schedule_summary import row
from app.models.carton_procurement import CartonAuditEvent, CartonImportBatch
from app.services import carton_dashboard as board, carton_schedule_view as view
from app.services.carton_schedule_tracking import identity, demand_snapshot

F = "huadeng"


def batch(key, rows, factory=F):
    return CartonImportBatch(id=key, factory_id=factory, import_type="WEEKLY_SCHEDULE",
        original_filename="fixture.xlsx", source_sha256=f"unchanged-{key}", source_size_bytes=1,
        content_type="application/xlsx", status="CONFIRMED", imported_by="TEST", created_at="2026-10-01",
        parse_summary_json=json.dumps({"parser_version": "schedule-item-source-customer-po-v8",
                                      "schedule_customer": {"customer_code": "C1"}, "rows": rows}))


@pytest.fixture
def builds(monkeypatch):
    original = view._build
    calls = []

    def count(*args):
        calls.append(args[1])
        return original(*args)

    monkeypatch.setattr(view, "_build", count)
    monkeypatch.setattr(board.core, "business_now", lambda: datetime(2026, 12, 26))
    return calls


def test_reuse_across_queues_pages_locations_dashboard_and_users(db, builds, monkeypatch):
    from app.services import carton_order_queries, carton_positions

    db.add(batch("B", [row(i, customer_due_date="2026-12-20") for i in range(1, 106)]))
    db.commit()
    live_calls = []
    monkeypatch.setattr(carton_order_queries, "follow_up_count", lambda db, user, *a, **kw: user)
    monkeypatch.setattr(carton_positions, "position_balances", lambda *_: live_calls.append(1) or [])
    first = view.schedule_page(db, F, queue="ATTENTION")
    assert first["counts"]["ATTENTION"] == 105
    second = view.schedule_page(db, F, offset=50, expected_version=first["version"])
    assert not {item["source_row"] for item in first["items"]} & {item["source_row"] for item in second["items"]}
    assert not view.schedule_page(db, F, search="not-present")["items"]
    assert view.schedule_location(db, F, "B", "ITEM", 56)["location"]["offset"] == 50
    first["items"][0]["field_capability"]["mutated"] = True
    assert "mutated" not in view.schedule_page(db, F)["items"][0]["field_capability"]
    home = view.workspace(db, F, 12)
    assert home["weekly_attention_count"] == 105 and home["pending_order_count"] == 12
    home["items"][0]["reminder"]["label"] = "mutated"
    other = view.workspace(db, F, 7, kind="ACTIONABLE")
    assert other["items"][0]["reminder"]["label"] != "mutated"
    assert other["pending_order_count"] == 7 and live_calls == [1, 1]
    assert not view.schedule_page(db, "huakang-b")["items"]
    assert not view.schedule_page(db, "huakang-b")["items"]
    assert builds == [F, "huakang-b"]


def test_unchanged_metadata_edit_withdrawal_mark_midnight_and_old_version(db, builds, monkeypatch):
    original = row(1, customer_due_date="2026-12-20")
    db.add(batch("B", [original]))
    db.commit()
    initial = view.schedule_page(db, F)
    assert initial["counts"]["ATTENTION"] == 1
    db.add(CartonAuditEvent(id="mark", factory_id=F, event_type="SCHEDULE_ORDER_MARK_CHANGED",
        entity_type="schedule_order_mark", entity_id=identity(original), actor_user_id="test",
        created_at="2026-12-26", detail_json=json.dumps(dict(batch_id="B", source_sheet="ITEM",
        source_row=5, marked=True, demand_snapshot=demand_snapshot(original)))))
    db.commit()
    marked = view.schedule_page(db, F)
    assert marked["items"][0]["manual_ordered"] and marked["counts"]["ORDERED"] == 1
    with pytest.raises(HTTPException) as err:
        view.schedule_page(db, F, offset=50, expected_version=initial["version"])
    assert err.value.status_code == 409
    db.delete(db.scalar(select(CartonAuditEvent)))
    db.commit()
    assert not view.schedule_page(db, F)["items"][0]["manual_ordered"]
    replacement = batch("B", [row(1, quantity=777, customer_due_date="2027-01-31")])
    db.execute(update(CartonImportBatch).values(parse_summary_json=replacement.parse_summary_json))
    db.commit()
    assert view.schedule_page(db, F)["items"][0]["quantity"] == 777
    assert view.schedule_page(db, F)["counts"]["FUTURE"] == 1
    monkeypatch.setattr(board.core, "business_now", lambda: datetime(2027, 2, 1))
    assert view.schedule_page(db, F)["counts"]["ATTENTION"] == 1
    db.execute(update(CartonImportBatch).values(status="REJECTED"))
    db.commit()
    assert view.schedule_page(db, F)["counts"]["ALL"] == 0
    assert view.schedule_location(db, F, "B", "ITEM", 5) == {"status": "WITHDRAWN"}
    assert len(builds) == 6


def test_no_uncommitted_reuse_or_publish_and_no_stale_on_error(db, builds, monkeypatch):
    db.add(batch("B", [row(1)]))
    db.commit()
    first = view.schedule_page(db, F)
    db.execute(update(CartonImportBatch).values(status="REJECTED"))
    assert not view.schedule_page(db, F)["items"]
    assert builds == [F]
    db.rollback()
    assert view.schedule_page(db, F) == first
    db.execute(update(CartonImportBatch).values(status="REJECTED"))
    db.commit()
    with monkeypatch.context() as patch:
        def failed(*args):
            raise RuntimeError("rebuild requested")
        patch.setattr(view, "_build", failed)
        with pytest.raises(RuntimeError, match="rebuild requested"):
            view.schedule_page(db, F)
    assert not view.schedule_page(db, F)["items"]


def test_change_during_build_and_during_hit_never_serves_earlier_counts(db, builds, monkeypatch):
    db.add(batch("B", [row(1)]))
    db.commit()
    actual = view._rebuild

    def race(*args):
        result = actual(*args)
        if len(builds) == 1:
            db.add(batch("C", [row(2)]))
            db.commit()
        return result

    monkeypatch.setattr(view, "_rebuild", race)
    assert view.schedule_page(db, F)["counts"]["ALL"] == 2
    assert len(builds) == 2
    render = view.summary.page_from_items

    def remove(*args, **kwargs):
        result = render(*args, **kwargs)
        if len(builds) == 2:
            db.execute(update(CartonImportBatch).where(CartonImportBatch.id == "C").values(status="REJECTED"))
            db.commit()
        return result

    monkeypatch.setattr(view.summary, "page_from_items", remove)
    assert view.schedule_page(db, F)["counts"]["ALL"] == 1
    assert len(builds) == 3


def test_busy_source_requires_refresh_never_returns_stale(db, monkeypatch):
    db.add(batch("B", [row(1)]))
    db.commit()
    seq = iter(range(50))
    monkeypatch.setattr(view, "_stamp", lambda *_: (board.core.business_now().date(), next(seq)))
    with pytest.raises(HTTPException) as err:
        view.schedule_page(db, F)
    assert err.value.status_code == 409


def test_old_source_maps_to_new_coordinate_then_withdrawal_restores_it(db, builds):
    db.add_all([batch("a", [row(1)]), batch("b", [row(1, physical=42)])])
    for key in ("a", "b"):
        db.add(CartonAuditEvent(id="create-" + key, factory_id=F, event_type="IMPORT_BATCH_CREATED",
            entity_type="carton_import_batch", entity_id=key, actor_user_id="test", created_at="2026-12-26"))
    db.commit()
    result = view.schedule_location(db, F, "a", "ITEM", 5)
    assert result["status"] == "SUPERSEDED" and result["location"]["target"]["source_row"] == 42
    assert result["location"]["version"] == view.schedule_page(db, F)["version"]
    db.execute(update(CartonImportBatch).where(CartonImportBatch.id == "b").values(status="REJECTED"))
    db.commit()
    assert view.schedule_location(db, F, "a", "ITEM", 5)["status"] == "CURRENT"
    assert len(builds) == 2


def test_only_surviving_rows_need_display_fields_but_keep_source_headers(db, builds, monkeypatch):
    older = batch("a", [row(1), row(2, inspection_window="2026-12-21")])
    current = batch("b", [row(1, physical=19, quantity=150)])
    original = view.summary.field_capability
    calls = []

    def count(data, item):
        calls.append((data["tag"], item["source_row"]))
        return original(data, item)

    for part in (older, current):
        content = json.loads(part.parse_summary_json)
        content["tag"] = part.id
        part.parse_summary_json = json.dumps(content)
        db.add(part)
        db.add(CartonAuditEvent(id="create-" + part.id, factory_id=F, event_type="IMPORT_BATCH_CREATED",
            entity_type="carton_import_batch", entity_id=part.id, actor_user_id="test", created_at="2026-12-26"))
    db.commit()
    monkeypatch.setattr(view.summary, "field_capability", count)
    result = view.schedule_page(db, F)
    assert result["processed_rows"] == 3 and result["counts"]["ALL"] == 2
    assert sorted(calls) == [("a", 6), ("b", 19)]


def test_replay_conversions_are_exact_and_do_not_share_mutable_demands():
    from app.services.carton_schedule_tracking import legacy_identity, reuse_source_values, so_identity

    samples = [
        row(1), row(1, customer_po="PO-1", source_reference=""),
        row(1, customer_po="PO-2", source_reference=""),
        row(1, quantity=12.50, carton_rule=" 04 / 8.0 ", huakang_b=True, packaging_version="v2"),
        row(1, quantity="12.50", carton_rule=" 04 / 8.0 ", huakang_b=True, packaging_version="v3"),
        row(1, quantity=-0.0, inspection_window=None, source_inspection_window="2026-12-27"),
        row(1, quantity=0, customer_due_date=None, source_customer_due_date="2026-12-28"),
        row(1, quantity=None, carton_rule=["bad"]), row(1, quantity="None"),
    ]

    def result(item):
        return identity(item), legacy_identity(item), so_identity(item), demand_snapshot(item)

    expected = [result(item) for item in samples]
    with reuse_source_values():
        for _ in range(3):
            assert [result(item) for item in samples] == expected
            demand_snapshot(samples[0])["quantity"] = "changed"


def test_each_factory_reuses_its_own_results_and_checks_revision_without_rebuilding(db, builds):
    from types import SimpleNamespace
    from app.services.auth import ALLOWED_FACTORY_IDS

    factories = sorted(ALLOWED_FACTORY_IDS)
    viewer = SimpleNamespace(id="a", authorization_version=1)
    for n, factory in enumerate(factories, 1):
        db.add(batch(f"f{n}", [row(i) for i in range(1, n+1)], factory))
    db.commit()
    revisions = set()
    for n, factory in enumerate(factories, 1):
        page = view.schedule_page(db, factory, viewer=viewer)
        assert page["counts"]["ALL"] == n
        assert all(item["factory_id"] == factory for item in page["items"])
        assert page["live_revision"] == view.revision(db, factory, viewer)
        revisions.add(page["live_revision"])
    for factory in factories:
        view.schedule_page(db, factory)
    assert builds == factories and len(revisions) == len(factories)
    saved = view.revision(db, F, viewer)
    viewer.authorization_version += 1
    assert saved != view.revision(db, F, viewer)
    assert builds == factories
