"""P3 regression goldens use only the isolated, explicitly synthetic P2 fixture."""

from collections import defaultdict
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.models.injection_planning import tables as T
from app.schemas.injection_assist import (
    ApplyProposal,
    Proposal,
    Recommendation,
    Timeline,
)
from app.schemas.injection_daily import Draft, DraftChanges, Execution, Publish
from app.services.injection_planning import (
    execution,
    local_plan,
    recommendations,
    schedule,
    timeline,
)
from app.services.injection_planning.daily_facts import Facts
from app.services.injection_planning.forecast import (
    overlapping_reservations,
    through_outage,
)
from app.services.injection_planning.ledger import insert, revision
from app.services.injection_planning.preview import SHANGHAI
from test_manual_schedule import flow, quantity
from test_master_data import make

SLOT = datetime(2025, 11, 27, 20, tzinfo=SHANGHAI)


@pytest.fixture
def queues(db, scope, flow, monkeypatch):
    monkeypatch.setattr(
        "app.services.injection_planning.daily_facts.now",
        lambda: SLOT.astimezone(timezone.utc).isoformat(timespec="microseconds"),
    )
    demand, cmd = flow
    # This test starts at a signed zero balance; the original P2 fixture has two real shots.
    for table in ("openings", "allocations"):
        db.execute(T[table].update().values(initial=0, net=0))
    db.commit()
    facts = Facts(db, scope)
    source = facts.candidates[demand][0]["machine_id"]
    original = dict(facts.fields(source))
    original.pop("archive_code", None)

    def machine(code, fields):
        return make(
            db,
            scope,
            "machine",
            code,
            fields,
            effective_from=datetime(2020, 1, 1, tzinfo=timezone.utc),
        )["id"]

    target = machine("SYN-另一台", dict(original, robot_arm="双臂"))
    q = dict(original["quantities"])
    q.pop("effective_injection")
    pending = machine("SYN-缺胶量", dict(original, quantities=q))
    weak = machine(
        "SYN-宽度不足",
        dict(
            original,
            quantities=original["quantities"] | {"max_width": quantity(80, "mm")},
        ),
    )
    execution.act(db, scope, demand, cmd(Execution, event="material_ready", at=SLOT))
    plan = schedule.make_draft(db, scope, cmd(Draft, anchor=SLOT))["id"]
    schedule.changes(
        db,
        scope,
        plan,
        cmd(
            DraftChanges, expected_version=1, edits=[dict(demand_id=demand, sequence=1)]
        ),
    )
    schedule.publish(db, scope, plan, cmd(Publish, expected_version=2))
    return SimpleNamespace(
        d=demand, cmd=cmd, a=source, b=target, pending=pending, weak=weak, plan=plan
    )


def request(q, **changes):
    args = dict(
        plan_id=q.plan,
        as_of=SLOT,
        start=SLOT - timedelta(hours=1),
        end=SLOT + timedelta(days=2),
        mode="manual",
        machine_ids=[q.a, q.b],
        movable_ids=[q.d],
        moves=[dict(demand_id=q.d, machine_id=q.b)],
    )
    return Proposal(**(args | changes))


def test_three_way_resource_evidence_agrees_with_the_publish_validator(
    db, scope, queues
):
    q = queues
    start = revision(db, scope.factory)
    rows = recommendations.recommend(db, scope, Recommendation(demand_id=q.d))["data"]
    matches = {m["resource_id"]: m for m in rows}
    assert matches[q.b]["status"] == "compatible"
    assert any(
        c["rule"] == "H06" and c["status"] == "pass" for c in matches[q.b]["checks"]
    )
    assert matches[q.pending]["status"] == "unknown"
    assert matches[q.weak]["status"] == "incompatible"
    for target, rule in [(q.pending, "H05"), (q.weak, "H03")]:
        response = local_plan.preview(
            db,
            scope,
            request(
                q,
                machine_ids=[q.a, target],
                moves=[dict(demand_id=q.d, machine_id=target)],
            ),
        )
        assert not response["applicable"] and rule in {
            i["rule"] for i in response["blockers"]
        }
    assert revision(db, scope.factory) == start


def test_bounded_preview_apply_replay_and_actual_protection(db, scope, queues):
    q = queues
    start = revision(db, scope.factory)
    body = request(q)
    preview = local_plan.preview(db, scope, body)
    assert preview == local_plan.preview(db, scope, body)
    assert preview["applicable"] and preview["changed"] == 1
    assert revision(db, scope.factory) == start
    apply = q.cmd(ApplyProposal, token=preview["token"], proposal=body)
    receipt = local_plan.apply_proposal(db, scope, apply)
    assert local_plan.apply_proposal(db, scope, apply) == receipt
    assert receipt["id"] != q.plan and receipt["status"] == "draft"
    assert Facts(db, scope).published_tasks[q.d]["machine_id"] == q.a
    proposal = local_plan.preview(db, scope, body)
    stale = q.cmd(ApplyProposal, token=proposal["token"], proposal=body)
    execution.act(db, scope, q.d, q.cmd(Execution, event="setup", at=SLOT))
    with pytest.raises(HTTPException) as exc:
        local_plan.apply_proposal(db, scope, stale)
    assert exc.value.status_code == 409
    blocked = local_plan.preview(db, scope, body)
    assert not blocked["applicable"] and any(
        i["rule"] == "范围" for i in blocked["blockers"]
    )
    assert Facts(db, scope).status(q.d)["state"] == "setup"


def test_intake_queue_position_is_never_presented_as_a_published_assignment(
    db, scope, flow
):
    demand, _ = flow
    item = timeline.timeline(
        db, scope, Timeline(start=SLOT, end=SLOT + timedelta(days=1), focus_id=demand)
    )["focused"]
    assert not item["planned"] and item["queue_kind"] == "candidate"
    assert item["sequence"] == 1 and item["start"] is None
    assert "尚无已排时段" in item["reasons"]


def test_unscheduled_urgent_order_uses_confirmed_source_and_enters_a_new_draft(
    db, scope, queues
):
    q = queues
    source = Facts(db, scope).candidates[q.d][0]
    urgent = make(
        db,
        scope,
        "demand",
        "SYN-unplanned",
        {
            "source_identity": "SYN-unplanned",
            "references": {"process": source["process_version"]},
            "sample_required": False,
            "trial_required": False,
            "requires_spray": True,
            "part_family": "SYN-family",
            "due": "2025-11-29",
            "quantities": {"required_shots": quantity(70, "啤")},
        },
        effective_from=datetime(2020, 1, 1, tzinfo=timezone.utc),
    )["id"]
    insert(
        db,
        "openings",
        scope.factory,
        demand_id=urgent,
        measure="shots",
        cutoff="2020-03-01T00:00:00+00:00",
        unit="啤",
        initial=0,
        net=0,
        version=1,
        preview_id=source["preview_id"],
    )
    db.commit()
    item = timeline.timeline(
        db, scope, Timeline(start=SLOT, end=SLOT + timedelta(days=2), focus_id=urgent)
    )["focused"]
    assert not item["planned"] and item["start"] is None
    body = request(
        q,
        mode="urgent",
        movable_ids=[urgent],
        moves=[
            dict(
                demand_id=urgent,
                machine_id=q.a,
                before_id=q.d,
                mold_id=source["mold_id"],
                process_version=source["process_version"],
            )
        ],
    )
    assert not local_plan.preview(db, scope, body)["applicable"]
    execution.act(db, scope, urgent, q.cmd(Execution, event="material_ready", at=SLOT))
    preview = local_plan.preview(db, scope, body)
    assert preview["applicable"]
    change = next(x for x in preview["differences"] if x["demand_id"] == urgent)
    assert change["before"] is None and change["after"]["sequence"] == 1
    assert any(x["outside"] and x["code"] == "SYN-001" for x in preview["differences"])
    signed = local_plan.apply_proposal(
        db, scope, q.cmd(ApplyProposal, proposal=body, token=preview["token"])
    )
    inspection = schedule.inspect(db, scope, signed["id"])
    assert not inspection["issues"]
    assert urgent not in Facts(db, scope).published_tasks


def test_axes_version_permissions_risk_scope_and_outage_are_read_only(
    db, scope, queues
):
    q = queues
    saved = revision(db, scope.factory)
    args = dict(
        start=SLOT - timedelta(days=1),
        end=SLOT + timedelta(days=4),
        focus_id=q.d,
        compare_published=True,
    )
    machines = timeline.timeline(db, scope, Timeline(axis="machine", **args))
    molds = timeline.timeline(db, scope, Timeline(axis="mold", **args))
    assert machines["focused"]["demand_id"] == q.d
    assert all(
        b["sequence"] == 1 and b["machine"]
        for b in machines["bars"]
        if b["layer"] == "published"
    )
    assert {b["kind"] for b in machines["bars"] if b["layer"] == "plan"} == {
        "mold",
        "color",
        "production",
    }
    assert (
        {b["demand_id"] for b in machines["bars"]}
        == {b["demand_id"] for b in molds["bars"]}
        == {q.d}
    )
    assert all(b["lane"] == b["mold_id"] for b in molds["bars"])
    outage = local_plan.preview(
        db, scope, request(q, mode="breakdown", moves=[], failed_machine_id=q.a)
    )
    assert not outage["applicable"] and not outage["differences"]
    assert outage["fault"][0]["expected_end"] > outage["fault"][0]["end"]
    assert Facts(db, scope).events[q.d][-1]["kind"] == "material_ready"
    with pytest.raises(HTTPException) as foreign:
        timeline.timeline(
            db, scope, Timeline(axis="machine", resource_id="out-of-factory", **args)
        )
    assert foreign.value.status_code == 404
    unauthorized = replace(scope, user=replace(scope.user, grants=()))
    with pytest.raises(HTTPException) as e:
        recommendations.recommend(db, unauthorized, Recommendation(demand_id=q.d))
    assert e.value.status_code == 403 and revision(db, scope.factory) == saved


def test_spray_and_confirmed_colour_only_sort_equal_eligible_family_slots():
    fields = {
        "r": {"part_family": "X", "requires_spray": False},
        "u": {"part_family": "X"},
        "d": {"part_family": "X", "requires_spray": True},
        "l": {"part_family": "X", "requires_spray": True},
        "fixed": {"part_family": "Y"},
    }
    process = lambda rank: {
        "fields": {
            "quantities": {"color_rank": quantity(rank, "级")},
            "material": "ABS",
            "process_mode": "standard",
        }
    }
    facts = SimpleNamespace(
        fields=fields.get,
        versions={d: process(grade) for d, grade in zip(fields, [2, 3, 5, 1, 0])},
    )
    queue = [
        dict(demand_id=d, process_version=d) for d in ("r", "fixed", "u", "d", "l")
    ]
    forecasts = defaultdict(
        dict, {d: {"due": "2026-12-01", "slack": "1"} for d in fields}
    )
    local_plan.preferential(
        facts, {"machine": queue}, set(fields) - {"fixed"}, forecasts
    )
    assert [j["demand_id"] for j in queue] == ["l", "fixed", "u", "d", "r"]


def test_live_remaining_clock_carries_into_the_unpublished_p2_draft(
    db, scope, queues, monkeypatch
):
    q = queues
    facts = Facts(db, scope)
    template = facts.candidates[q.d][0]
    ids = []
    for code in ("SYN-clock-2", "SYN-clock-3"):
        d = make(
            db,
            scope,
            "demand",
            code,
            {
                "source_identity": code,
                "references": {"process": template["process_version"]},
                "sample_required": False,
                "trial_required": False,
                "due": "2026-12-31",
                "quantities": {"required_shots": quantity(150, "啤")},
            },
            effective_from=datetime(2020, 1, 1, tzinfo=timezone.utc),
        )["id"]
        insert(
            db,
            "openings",
            scope.factory,
            demand_id=d,
            measure="shots",
            cutoff="2020-03-01T00:00:00+00:00",
            unit="啤",
            initial=0,
            net=0,
            version=1,
            preview_id=template["preview_id"],
        )
        db.commit()
        execution.act(db, scope, d, q.cmd(Execution, event="material_ready", at=SLOT))
        ids.append(d)
    draft = schedule.make_draft(db, scope, q.cmd(Draft, anchor=SLOT))["id"]
    edits = [
        dict(
            demand_id=d,
            machine_id=q.a,
            mold_id=template["mold_id"],
            process_version=template["process_version"],
            sequence=i,
        )
        for i, d in enumerate(ids, 2)
    ]
    schedule.changes(
        db, scope, draft, q.cmd(DraftChanges, expected_version=1, edits=edits)
    )
    schedule.publish(db, scope, draft, q.cmd(Publish, expected_version=2))
    execution.act(db, scope, q.d, q.cmd(Execution, event="setup", at=SLOT))
    as_of = SLOT + timedelta(hours=36)
    instant = as_of.astimezone(timezone.utc).isoformat(timespec="microseconds")
    monkeypatch.setattr(
        "app.services.injection_planning.daily_facts.now", lambda: instant
    )
    body = request(
        q,
        plan_id=draft,
        as_of=as_of,
        start=as_of,
        end=as_of + timedelta(days=2),
        movable_ids=[ids[1]],
        moves=[dict(demand_id=ids[1], machine_id=q.a, before_id=ids[0])],
    )
    real = Facts(db, scope)
    real.project_current(db)
    report = local_plan.preview(db, scope, body)
    assert report["applicable"]
    change = next(x for x in report["differences"] if x["demand_id"] == ids[1])
    assert change["before"]["start"] == real.rolling[ids[1]]["start"]
    assert change["after"]["start"] >= instant
    receipt = local_plan.apply_proposal(
        db, scope, q.cmd(ApplyProposal, proposal=body, token=report["token"])
    )
    inspection = schedule.inspect(db, scope, receipt["id"])
    checked = {j["demand_id"]: j["forecast"] for j in inspection["tasks"]}
    assert checked[ids[1]]["end"] == change["after"]["end"]
    assert checked[q.d]["start"] == instant
    assert not inspection["issues"]
    assert Facts(db, scope).published == draft


def test_long_reservation_lists_every_same_mold_conflict_and_excludes_touching_edges():
    periods = [(0, 3, "previous"), (3, 4, "short-1"), (4, 6, "short-2"), (6, 9, "next")]
    assert list(overlapping_reservations(periods, 3, 6)) == ["short-1", "short-2"]
    assert list(overlapping_reservations(periods, 9, 12)) == []


def test_hypothetical_failure_accumulates_only_staffed_seconds_across_new_year():
    start = datetime(2026, 12, 31, 11, tzinfo=SHANGHAI)
    stop = start + timedelta(minutes=30)
    release = datetime(2027, 1, 1, 9, tzinfo=SHANGHAI)
    ranges = [(8 * 3600, 12 * 3600), (13 * 3600, 17 * 3600)]
    # Jan 1st is an explicitly confirmed holiday in this synthetic plant calendar.
    assert through_outage(
        start, 7200, {"2027-01-01"}, ranges, (stop, release)
    ) == datetime(2027, 1, 2, 9, 30, tzinfo=SHANGHAI)
