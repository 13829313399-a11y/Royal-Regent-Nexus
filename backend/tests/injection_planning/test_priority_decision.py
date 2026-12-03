"""A confirmed same-family spray exception requires an explicit, audited operator decision."""

import pytest
from fastapi import HTTPException
from app.schemas.injection_optimizer import Accept, Choice
from app.services.injection_planning import optimizer_engine, optimizer_jobs
from app.services.injection_planning.daily_facts import stamp
from app.services.injection_planning.ledger import insert, now, receipt
from app.services.injection_planning.optimizer_snapshot import Snapshot
from test_assisted_planning import SLOT, queues
from test_manual_schedule import flow
from test_optimizer import additions, launch_input


def test_urgent_before_ready_spray_requires_audited_decision(db, scope, additions):
    q, (spray, urgent) = additions
    req = launch_input(
        db,
        scope,
        q,
        mode="urgent",
        demand_ids=[spray, urgent],
        urgent_ids=[urgent],
        machine_ids=[q.a],
    )
    snap = Snapshot(db, scope, req, stamp(SLOT))

    def move(demand, before):
        choices, _ = optimizer_engine.options(snap, demand, lambda: None)
        j = choices[0][0]
        return {
            k: j[k]
            for k in (
                "demand_id",
                "machine_id",
                "mold_id",
                "process_version",
                "candidate_id",
            )
        } | {"before_id": before}

    moves = [move(spray, None), move(urgent, spray)]
    checked = optimizer_engine.verify(snap, moves)[0]
    assert (
        checked["applicable"] and checked["priority_conflicts"][0]["spray_id"] == spray
    )
    job = insert(
        db,
        "solver_jobs",
        scope.factory,
        actor=scope.user.id,
        epoch=1,
        operation_id="priority-check",
        request_hash="0" * 64,
        request={
            "auth": optimizer_jobs.identity(scope),
            "input": req.model_dump(mode="json"),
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
                {"id": "delivery", "feasible": True, "applicable": True, "moves": moves}
            ],
        },
    )
    db.commit()
    choice = Choice(variant="delivery")
    token = optimizer_jobs.recalculate(db, scope, job, choice)[0]["token"]
    base = q.cmd(Accept, choice=choice, token=token)
    with pytest.raises(HTTPException) as missing:
        optimizer_jobs.accept(db, scope, job, base, None)
    assert missing.value.status_code == 422
    approved = base.model_copy(
        update={
            "priority_decision": "urgent_before_spray",
            "reason": "合成排期员按急单截止签认一次例外",
        }
    )
    draft = optimizer_jobs.accept(db, scope, job, approved, None)
    assert draft["status"] == "draft" and draft["priority_conflict_count"] == 1
    assert optimizer_jobs.accept(db, scope, job, approved, None) == draft
    audit = receipt(db, scope, approved.operation_id)["result"]["audit"]["proposal"][
        "priority_decision"
    ]
    assert (
        audit["decision"] == "urgent_before_spray"
        and audit["reason"] == approved.reason
    )
    assert audit["affected"][0]["urgent_id"] == urgent
