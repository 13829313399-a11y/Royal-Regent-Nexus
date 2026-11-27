"""P5 local readiness, evidence, immutable receipts and fixed-denominator regressions."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from app.api.injection_readiness import Review, Selection
from app.services.injection_planning import readiness
from app.services.injection_planning.optimizer_engine import priority_exceptions
from app.services.injection_planning.shadow import occupied_seconds, universe
from app.services.injection_planning.ledger import revision
from app.services.injection_planning.solver_worker import claim
from app.services.auth import AuthGrantContext


def test_empty_factory_is_pending_not_ready_and_other_plants_stay_closed(db, scope):
    result = readiness.page(db, scope, "", "", "", "", 0, 50)
    assert {r["domain"] for r in result["items"]} == set(readiness.DOMAINS)
    assert all(row["status"] == "pending" for row in result["items"])
    assert result["field_status"] == "awaiting_verified_source_and_cutoff"
    with pytest.raises(HTTPException):
        readiness.page(db, replace(scope, factory="huakang-a"), "", "", "", "", 0, 50)


def test_plan_reader_only_projects_own_domains(db, scope):
    perms = frozenset({"injection_planning:plan_read"})
    user = replace(
        scope.user,
        permissions=perms,
        grants=(AuthGrantContext("p", "p", "huaxing", "production", perms),),
    )
    limited = replace(scope, user=user)
    page = readiness.page(db, limited, "", "", "", "", 0, 10)
    assert {d["id"] for d in page["domains"]} == {"orders"}
    with pytest.raises(HTTPException):
        readiness.selected(db, limited, ["source/no-batch"])
    with pytest.raises(ValidationError):
        Selection(ids=["orders/empty-demand", "orders/empty-demand"])


def test_review_pins_original_reasons_version_and_does_not_confirm(db, scope):
    keys = ["machine/empty-machine", "source/no-batch"]
    proof = readiness.selected(db, scope, keys)

    def make(**kw):
        return Review(
            **(
                dict(
                    ids=keys,
                    signature=proof["signature"],
                    operation_id="SYN-field-note",
                    reason="合成核对凭据",
                    expected_revision=proof["revision"],
                )
                | kw
            )
        )

    with pytest.raises(HTTPException) as stale:
        readiness.log_review(db, scope, make(signature="0" * 64), None)
    assert stale.value.status_code == 409
    receipt = readiness.log_review(db, scope, make(), None)
    assert readiness.log_review(db, scope, make(), None) == receipt
    assert revision(db, scope.factory) == proof["revision"] + 1
    assert all(
        row["status"] == "pending"
        for row in readiness.selected(db, scope, keys)["items"]
    )


def test_empty_worker_does_not_create_work(engine):
    assert claim(engine) is None


def test_shadow_denominator_resource_window_and_spray_decision():
    snap = SimpleNamespace(
        demands=["unplanned", "in-scope"], by_id={"outside": {}, "in-scope": {}}
    )
    assert universe(snap) == ["in-scope", "outside", "unplanned"]
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    hour = timedelta(hours=1)
    assert (
        occupied_seconds(
            [
                (start - hour, start + hour),
                (start, start + hour * 2),
                (start + hour * 4, start + hour * 6),
            ],
            (start, start + hour * 5),
        )
        == 10800
    )
    jobs = [
        dict(demand_id=d, machine_id="M", sequence=i)
        for i, d in enumerate(["urgent", "spray", "other"], 1)
    ]
    facts = SimpleNamespace(
        fields=lambda d: {
            "part_family": "X" if d != "other" else "Y",
            "requires_spray": d != "urgent",
        },
        status=lambda d: {"material": True},
        code=lambda d: d,
    )
    conflict = priority_exceptions(facts, jobs, ["urgent"], ["spray"])
    assert [(p["urgent_id"], p["spray_id"]) for p in conflict] == [("urgent", "spray")]
    assert priority_exceptions(facts, jobs, ["urgent"], ["other"]) == []
    facts.status = lambda d: {"material": d != "spray"}
    assert not priority_exceptions(facts, jobs, ["urgent"], ["urgent"])
