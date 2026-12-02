"""P4 domain regressions over the same isolated P2/P3 scheduling fixtures."""

from datetime import datetime, timedelta, timezone
import json
from dataclasses import replace
import pytest
import sqlalchemy as sa
from fastapi import HTTPException
from pydantic import ValidationError

from app.models.injection_planning import tables as T
from app.schemas.injection_daily import Execution
from app.schemas.injection_optimizer import Accept, Choice, Solve
from app.services.injection_planning import (
    execution,
    optimizer_engine as engine,
    optimizer_image as image,
    optimizer_jobs as jobs,
)
from app.services.injection_planning.daily_facts import stamp
from app.services.injection_planning.ledger import insert, now, revision
from app.services.injection_planning.optimizer_snapshot import Snapshot
from test_assisted_planning import SLOT, queues
from test_manual_schedule import flow, quantity
from test_master_data import make


def launch_input(db, scope, q, **kwargs):
    data = dict(
        start=SLOT - timedelta(hours=1),
        end=SLOT + timedelta(days=3),
        machine_ids=[q.a, q.b],
        demand_ids=[q.d],
        expected_revision=revision(db, scope.factory),
        operation_id="synthetic-solve",
        mode="global",
    )
    return Solve(**(data | kwargs))


@pytest.fixture
def additions(db, scope, queues):
    q = queues
    first = Snapshot(db, scope, launch_input(db, scope, q), stamp(SLOT))
    src = first.facts.candidates[q.d][0]
    new = []
    for i in range(2):
        code = f"SYN-P4-NEW-{i}"
        ident = make(
            db,
            scope,
            "demand",
            code,
            dict(
                source_identity=code,
                references={"process": src["process_version"]},
                sample_required=False,
                trial_required=False,
                requires_spray=i == 0,
                part_family="SYN-P4",
                due="2025-11-30",
                quantities={"required_shots": quantity(40, "啤")},
            ),
            effective_from=datetime(2020, 1, 1, tzinfo=timezone.utc),
        )["id"]
        insert(
            db,
            "openings",
            scope.factory,
            demand_id=ident,
            measure="shots",
            cutoff="2020-03-01T00:00:00+00:00",
            unit="啤",
            initial=0,
            net=0,
            version=1,
            preview_id=src["preview_id"],
        )
        db.commit()
        execution.act(
            db, scope, ident, q.cmd(Execution, event="material_ready", at=SLOT)
        )
        new.append(ident)
    return q, new


def test_snapshot_replay_preserves_choices_after_current_state_changes(
    db, scope, additions
):
    q, new = additions
    request = launch_input(
        db, scope, q, mode="incremental", demand_ids=new, machine_ids=[q.a]
    )
    base = Snapshot(db, scope, request, stamp(SLOT))
    moves, omitted = engine.build(base, "stable", lambda *_: None)
    assert {m["demand_id"] for m in moves} == set(new)
    assert not omitted
    before = engine.verify(base, moves)[0]
    assert before["applicable"] and before["metrics"]["unknown"] == 0
    sid = image.keep(db, scope.factory, image.encode(base))
    db.commit()
    execution.act(db, scope, new[0], q.cmd(Execution, event="hold", at=SLOT))
    with pytest.raises(HTTPException) as exc:
        Snapshot(db, scope, request, stamp(SLOT))
    assert exc.value.status_code == 409
    replay = Snapshot(
        db, scope, request, stamp(SLOT), frozen=image.read(db, scope.factory, sid, None)
    )
    again, _ = engine.build(replay, "stable", lambda *_: None)
    assert again == moves
    assert engine.verify(replay, again)[0] == before
    assert image.encode(replay)[0] == sid
    with pytest.raises(HTTPException):
        image.read(db, "huakang-a", sid, None)


def test_partial_accept_rechecks_and_inserts_only_selected_jobs(db, scope, additions):
    q, new = additions
    request = launch_input(
        db, scope, q, mode="incremental", demand_ids=new, machine_ids=[q.a]
    )
    snap = Snapshot(db, scope, request, stamp(SLOT))
    moves, _ = engine.build(snap, "stable", lambda *_: None)
    full = engine.verify(snap, moves)[0]
    key = insert(
        db,
        "solver_jobs",
        scope.factory,
        actor=scope.user.id,
        epoch=1,
        operation_id="test-submit",
        request_hash="0" * 64,
        request={
            "auth": jobs.identity(scope),
            "input": request.model_dump(mode="json"),
        },
        state="completed",
        stage="done",
        progress=100,
        created_at=stamp(SLOT),
        updated_at=now(),
        expires_at=now(),
        slot=None,
        result={
            "basis": snap.identity,
            "variants": [
                {"id": "stable", "feasible": True, "applicable": True, "moves": moves}
            ],
        },
    )
    db.commit()
    choice = Choice(variant="stable", selected=[new[0]])
    checked = jobs.recalculate(db, scope, key, choice)[0]
    assert checked["token"] != full["token"] and checked["applicable"]
    assert {d["demand_id"] for d in checked["differences"] if d["direct"]} == {new[0]}
    with pytest.raises(HTTPException) as bad:
        jobs.accept(
            db, scope, key, q.cmd(Accept, choice=choice, token=full["token"]), None
        )
    assert bad.value.status_code == 409
    command = q.cmd(Accept, choice=choice, token=checked["token"])
    result = jobs.accept(db, scope, key, command, None)
    assert jobs.accept(db, scope, key, command, None) == result
    tasks = (
        db.execute(
            sa.select(T["tasks"].c.demand_id).where(
                T["tasks"].c.plan_id == result["id"]
            )
        )
        .scalars()
        .all()
    )
    assert new[0] in tasks and new[1] not in tasks
    assert (
        db.scalar(
            sa.select(T["published"].c.plan_id).where(
                T["published"].c.factory_id == scope.factory
            )
        )
        == q.plan
    )


def test_missing_colour_only_allows_confirmed_continuity(db, scope, additions):
    q, new = additions
    deny = Snapshot(
        db,
        scope,
        launch_input(
            db, scope, q, mode="incremental", demand_ids=new, machine_ids=[q.b]
        ),
        stamp(SLOT),
    )
    moves, reasons = engine.build(deny, "stable", lambda *_: None)
    assert moves == [] and all("颜色级别待核" in item["reason"] for item in reasons)
    same = Snapshot(
        db,
        scope,
        launch_input(
            db, scope, q, mode="incremental", demand_ids=new, machine_ids=[q.a]
        ),
        stamp(SLOT),
    )
    moves, reasons = engine.build(same, "stable", lambda *_: None)
    assert len(moves) == 2 and not reasons
    assert engine.sorted_demands(same)[0] == new[0]


def test_solver_slot_scope_idempotency_and_separate_business_revision(
    db, scope, queues
):
    req = launch_input(db, scope, queues)
    ident, first = jobs.create(db, scope, req, None)
    assert first and jobs.create(db, scope, req, None) == (ident, False)
    replacement = req.model_copy(update={"operation_id": "second"})
    with pytest.raises(HTTPException) as busy:
        jobs.create(db, scope, replacement, None)
    assert busy.value.status_code == 429
    assert revision(db, scope.factory) == req.expected_revision
    with pytest.raises(HTTPException) as altered:
        jobs.create(db, scope, req.model_copy(update={"seed": 7}), None)
    assert altered.value.status_code == 409
    with pytest.raises(HTTPException):
        jobs.private_job(db, replace(scope, factory="huakang-b"), ident)
    assert jobs.stop(db, scope, ident)["state"] == "cancelling"


def test_search_bounds_are_explicit_and_factory_local(db, scope, queues):
    for invalid in (
        {"machine_ids": []},
        {"all_in_range": True},
        {"mode": "urgent"},
        {"mode": "breakdown", "failed_machine_id": "other"},
        {"fault": {"start": SLOT, "end": SLOT + timedelta(hours=1)}},
    ):
        with pytest.raises(ValidationError):
            launch_input(db, scope, queues, **invalid)
    with pytest.raises(HTTPException) as other:
        Snapshot(
            db,
            scope,
            launch_input(db, scope, queues, machine_ids=["other-factory-machine"]),
            stamp(SLOT),
        )
    assert other.value.status_code == 404
