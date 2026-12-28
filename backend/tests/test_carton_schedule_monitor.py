"""Simulated receipts only. Never point the worker at a configured database."""
import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def local():
    from app.services import carton_schedule_monitor as monitor
    engine = create_engine("sqlite:///:memory:")
    monitor.Event.__table__.create(engine)
    try:
        yield monitor, sessionmaker(engine)
    finally:
        engine.dispose()


def daily_counts(m, missing):
    return dict(counts={k: missing if k == "MISSING" else 0 for k in m.CATEGORIES}, items=["PRIVATE"])


def test_daily_failures_retry_and_are_private(local, monkeypatch):
    m, sessions = local
    day = datetime(2026, 12, 28, 9)
    calls = []
    def compare(db, factory, *, limit):
        calls.append(factory)
        assert limit == 0
        if factory == "huadeng" and calls.count(factory) == 1:
            raise ValueError("PRIVATE")
        return daily_counts(m, len(calls))
    monkeypatch.setattr(m, "handoff_check", compare)
    from app.services.carton_warehouse_audit import get_audit_event, audit_query_options
    for site in sorted(m.CARTON_SITES):
        m.check_factory(sessions, site, day)
    with sessions() as db:
        assert m.last_check(db, "huadeng")["status"] == "FAILED"
        assert m.last_check(db, "huaxing")["status"] == "SUCCESS"
    for _ in range(2):
        for site in sorted(m.CARTON_SITES):
            m.check_factory(sessions, site, day)
    assert len(calls) == 5
    with sessions() as db:
        assert m.last_check(db, "huadeng")["counts"]["MISSING"] == 5
        entries = list(db.scalars(select(m.Event)))
        assert len(entries) == 5
        assert all("PRIVATE" not in e.detail_json for e in entries)
        assert m.CHECKED not in str(audit_query_options(db, "huadeng"))
        with pytest.raises(HTTPException) as denied:
            get_audit_event(db, entries[0].factory_id, entries[0].id)
        assert denied.value.status_code == 404
    m.check_factory(sessions, "huadeng", day + timedelta(days=1))
    assert len(calls) == 6
    with pytest.raises(ValueError):
        m.check_factory(sessions, "not-carton", day)


def test_daily_cap_survives_restarts_and_next_day_retries(local, monkeypatch):
    m, sessions = local
    def fail(*args, **kwargs):
        raise RuntimeError("PRIVATE")
    monkeypatch.setattr(m, "handoff_check", fail)
    for hour in [9, 10, 11, 12, 13]:
        m.check_factory(sessions, "huakang-a", datetime(2026, 12, 28, hour))
    with sessions() as db:
        assert len(list(db.scalars(select(m.Event)))) == 3
    monkeypatch.setattr(m, "handoff_check", lambda *a, **k: daily_counts(m, 0))
    m.check_factory(sessions, "huakang-a", datetime(2026, 12, 29, 9))
    with sessions() as db:
        assert m.last_check(db, "huakang-a")["status"] == "SUCCESS"


@pytest.mark.parametrize("factory", ["huakang-a", "huakang-b", "huadeng", "huaxing"])
def test_same_intent_after_uncertain_ack(local, monkeypatch, factory):
    m, sessions = local
    from app.services import customer_order_carton_schedule as bridge, auth
    monkeypatch.setattr(m, "DELAYS", (0, 0))
    calls, received = [], set()
    user = SimpleNamespace(id="user")
    request = SimpleNamespace(state=SimpleNamespace(auth_session_id="session"))
    monkeypatch.setattr(auth, "get_current_user", lambda *args: user)

    async def send(db, actor, site, code, name, filename, content, kind, **kw):
        assert kw["refresh_actor"]() is user
        calls.append(kw["retry"])
        received.add((kw["received_at"], site, kind, filename, content))
        if len(calls) == 1:
            raise TimeoutError("PRIVATE")
        return {"batch_id": "original", "duplicate": True}

    monkeypatch.setattr(bridge, "synchronize", send)
    with sessions() as db:
        result = asyncio.run(bridge.sync_report(db, user, request, dict(factory_id=factory, customer_code="dickie"),
                                                 "mock.xlsx", b"PRIVATE", "GENERATED"))
        assert result["status"] == "SUCCESS" and result["duplicate"]
        assert calls == [False, True] and len(received) == 1
        failure, = list(db.scalars(select(m.Event)))
        assert failure.factory_id == factory and "PRIVATE" not in failure.detail_json


@pytest.mark.parametrize("status", [401, 403, 409, 413, 422, 499, 504])
def test_nonretryable_never_replays(local, status):
    m, sessions = local
    calls = []
    async def send(retry):
        calls.append(retry)
        raise HTTPException(status, "PRIVATE")
    with sessions() as db, pytest.raises(HTTPException) as error:
        asyncio.run(m.deliver(db, "huadeng", "mock", send, lambda: None))
    assert error.value.status_code == status and calls == [False]


def test_permission_loss_stops_retry(local, monkeypatch):
    m, sessions = local
    monkeypatch.setattr(m, "DELAYS", (0, 0))
    calls = []
    async def send(retry):
        calls.append(retry)
        raise HTTPException(503, "busy")
    def revoke():
        raise HTTPException(403, "revoked")
    with sessions() as db, pytest.raises(HTTPException) as error:
        asyncio.run(m.deliver(db, "huadeng", "mock", send, revoke))
    assert error.value.status_code == 403 and calls == [False]


@pytest.mark.parametrize("case, expected", [
    ("bound", "WAREHOUSE"), ("decimal", "WAREHOUSE"), ("conflict", "CHECK"), ("other_site", "MISSING"),
    ("inactive", "CHECK"), ("no_so", "OK"), ("archive", "HISTORY"), ("jp_local", "OK"), ("jp_edit", "OK"),
])
def test_receipts_use_factory_bindings_and_preserve_huakang_b_evidence(local, case, expected):
    import json
    from app.models.carton_master import CartonMasterRecord as Record
    from app.models.carton_procurement import CartonCustomer
    from app.services.carton_schedule_handoff import bound_clients, compare
    from test_carton_schedule_summary import row, batch, effective

    _, sessions = local
    jp = case in {"no_so", "archive", "jp_local", "jp_edit"}
    factory = "huakang-b" if jp else "huadeng"
    code = "BIZ-1"
    source = row(1, customer=code, source_reference="" if case == "no_so" else "SO-1")
    receipt = batch("test", [source], factory=factory, owner=code)
    if jp:
        receipt.data.update(huakang_b_format=True, business_source={"system": "CUSTOMER_ORDER_CENTER",
                                                                    "source_kind": "GENERATED"})
    if case == "jp_edit":
        receipt.data["business_source"]["customer_code"] = code
    if case == "archive":
        receipt.data.update(rows=[], huakang_b_terminal_rows=[dict(source, schedule_customer_code="")])
    with sessions() as db:
        for table in (Record, CartonCustomer):
            table.__table__.create(db.get_bind())
        site = "huaxing" if case == "other_site" else factory
        db.add(CartonCustomer(id="cust", factory_id=site, customer_name="Mock", customer_code=code,
                              created_by="user", updated_by="user", created_at="now", updated_at="now"))
        for client in (["mock", "wrong"] if case == "conflict" else ["mock"]):
            db.add(Record(id=client, factory_id=site, code=client, customer_code=code, identity=client,
                          kind="BUSINESS_CUSTOMER", status="INACTIVE" if case == "inactive" else "ACTIVE",
                          data_json=json.dumps(dict(customer_id="cust"))))
        db.commit()
        read = SimpleNamespace(ordered_entries=[(receipt, 1)], projection=lambda b: b.data,
                               effective_summary=effective(receipt, factory=factory), db=db, factory=factory)
        line = dict(source, customer_code=code if jp else "mock",
                    source_reference="CT-1" if case == "no_so" else "SO-1")
        if case == "decimal":
            from decimal import Decimal
            source["quantity"] = 1.1
            line["quantity"] = Decimal("1.1000")
        result = compare(read, [line], bindings=bound_clients(read), status="ALL")
        assert result["items"][0]["status"] == expected, result["items"][0]["reason"]
        assert not (db.dirty or db.new or db.deleted)


def test_worker_waits_for_nine_and_isolates_failure(local, monkeypatch):
    m, sessions = local
    from app import db
    monkeypatch.setattr(db, "SessionLocal", sessions)
    clock = [datetime(2026, 12, 28, 8, 54)]
    monkeypatch.setattr(m, "business_now", lambda: clock[0])
    seen = []

    async def scan(fn, factory_sessions, site, now):
        assert fn is m.check_factory and factory_sessions is sessions
        seen.append((site, now.hour))
        if site == "huakang-a":
            raise ConnectionError("temporary")

    async def advance(seconds):
        assert seconds == 600
        if clock[0].hour == 9:
            raise asyncio.CancelledError
        clock[0] += timedelta(seconds=seconds)

    monkeypatch.setattr(m, "asyncio", SimpleNamespace(sleep=advance, to_thread=scan))
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(m.worker())
    assert seen == [(site, 9) for site in sorted(m.CARTON_SITES)]
