from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4
import sqlalchemy as sa
import pytest
from fastapi import HTTPException
from app.models.injection_planning import tables as T
from app.schemas.injection_daily import (
    Draft,
    DraftChanges,
    Publish,
    Execution,
    BatchReports,
    ReportChange,
)
from app.services.injection_planning import schedule, execution, projections
from app.services.injection_planning.daily_facts import Facts
from app.services.injection_planning.forecast import refs, working_time
from app.services.injection_planning.ledger import insert, revision
from app.services.injection_planning.preview import SHANGHAI
from test_master_data import make


def quantity(value, unit):
    return {
        "state": "confirmed",
        "value": value,
        "unit": unit,
        "evidence": "合成金样核定",
    }


@pytest.fixture
def flow(db, scope):
    return seed_schedule(db, scope)


def seed_schedule(db, scope):
    stamp = datetime(2020, 1, 1, tzinfo=timezone.utc)

    def master(kind, code, **fields):
        return make(db, scope, kind, code, fields, effective_from=stamp)

    workshop = master("workshop", "SYN-车间")
    machine = master(
        "machine",
        "SYN-机",
        references={"workshop": workshop["version_id"]},
        machine_state="available",
        materials=["SYN-ABS"],
        robot_arm="单臂",
        special_capabilities=[],
        setup_origin="empty",
        quantities={
            k: quantity(n, u)
            for k, n, u in (
                ("machine_a", 14, "A"),
                ("max_width", 300, "mm"),
                ("effective_injection", 80, "g"),
                ("target", 3600, "啤/24h"),
            )
        },
    )
    definition = master(
        "mold_definition",
        "SYN-模定义",
        setup_spec="14A",
        robot_arm="单臂",
        quantities={"minimum_a": quantity(14, "A"), "width": quantity(250, "mm")},
    )
    mold = master(
        "mold_instance",
        "SYN-实物",
        references={"definition": definition["version_id"]},
        machine_state="available",
        asset_id="SYN-PHYSICAL",
    )
    proc = master(
        "process",
        "SYN-工程",
        references={
            "definition": definition["version_id"],
            "instance": mold["version_id"],
        },
        outputs=[{"code": "SYN-1", "per_shot": 2, "per_set": 1}],
        process_mode="standard",
        material="SYN-ABS",
        color="合成白",
        pigment="SYN-白",
        special_requirements=[],
        runner_ratio="0.10",
        quantities={
            "required_injection": quantity(55, "g"),
            "net_weight": quantity("172.19", "g"),
        },
    )
    shift = master(
        "shift",
        "SYN-班界",
        shift_windows=[
            {"label": "白班", "start": "08:00", "end": "20:00"},
            {"label": "夜班", "start": "20:00", "end": "08:00"},
        ],
    )
    cal = master("calendar", "SYN-厂历", timezone="Asia/Shanghai", closed_days=[])
    master(
        "settings",
        "SYN-试验规则",
        references={"shift": shift["version_id"], "calendar": cal["version_id"]},
        quality_release="合成审批准则",
    )
    dem = master(
        "demand",
        "SYN-001",
        source_identity="SYN-001",
        references={"process": proc["version_id"]},
        sample_required=False,
        trial_required=False,
        due="2026-12-31",
        quantities={"required_shots": quantity(138, "啤")},
    )
    f = scope.factory
    source = insert(db, "sources", f, digest="0" * 64, size=1)
    batch = insert(
        db,
        "batches",
        f,
        source_id=source,
        owner="tester",
        epoch=1,
        mode="initial",
        state="confirmed",
        version=1,
        lease="",
        updated_at=stamp.isoformat(),
        coverage={},
        failure="",
    )
    row = insert(
        db,
        "rows",
        f,
        batch_id=batch,
        sheet="合成",
        row_no=42,
        category="detail",
        machine="SYN",
        cells={},
        shifts=[],
        issues=[],
        decision={},
        version=1,
    )
    preview = insert(
        db,
        "previews",
        f,
        batch_id=batch,
        fingerprint="1" * 64,
        payload={},
        state="confirmed",
        actor="tester",
        base_revision=0,
    )
    ident = insert(
        db,
        "candidates",
        f,
        demand_id=dem["id"],
        machine_id=machine["id"],
        mold_id=mold["id"],
        process_version=proc["version_id"],
        source_row=row,
        preview_id=preview,
        sequence=42,
        observed_state="waiting",
    )
    opening = insert(
        db,
        "openings",
        f,
        demand_id=dem["id"],
        measure="shots",
        cutoff="2020-03-01T00:00:00+00:00",
        unit="啤",
        initial=2,
        net=2,
        version=1,
        preview_id=preview,
    )
    insert(
        db, "allocations", f, opening_id=opening, candidate_id=ident, initial=2, net=2
    )
    db.commit()

    def cmd(cls, **data):
        return cls(
            operation_id=uuid4().hex,
            expected_revision=revision(db, f),
            reason="合成归档凭据",
            **data,
        )

    return dem["id"], cmd


def test_snapshot_execution_batch_and_signed_corrections(db, scope, flow):
    ident, cmd = flow
    at = datetime(2025, 5, 30, 9, tzinfo=SHANGHAI)

    def act(kind, when=at):
        return execution.act(db, scope, ident, cmd(Execution, event=kind, at=when))

    act("material_ready")
    plan = schedule.make_draft(db, scope, cmd(Draft, anchor=at))["id"]
    schedule.changes(
        db,
        scope,
        plan,
        cmd(
            DraftChanges,
            expected_version=1,
            edits=[{"demand_id": ident, "sequence": 1}],
        ),
    )
    assert projections.board(db, scope)["groups"] == []
    proposal = schedule.inspect(db, scope, plan)
    assert proposal["issues"] == []
    forecast = proposal["tasks"][0]["forecast"]
    assert Decimal(forecast["setup_minutes"]) == Decimal("122.4")
    row = Facts(db, scope).row(ident)
    assert (
        row["material_kg"] == Decimal("23.6520184")
        and row["candidate_id"]
        and row["sequence"] == 1
    )
    pub = cmd(Publish, expected_version=2)
    assert schedule.publish(db, scope, plan, pub) == schedule.publish(
        db, scope, plan, pub
    )
    act("start", at + timedelta(minutes=1))
    act("hold", at + timedelta(minutes=4))
    act("release_hold", at + timedelta(hours=13))
    item = dict(
        demand_id=ident,
        business_date=at.date(),
        shift="夜班",
        effective_shots=3,
        shortfall_reasons=["机坏", "无料"],
    )
    bad = cmd(BatchReports, entries=[item, item])
    rev = revision(db, scope.factory)
    with pytest.raises(HTTPException, match="第 2 行"):
        execution.report_batch(db, scope, bad)
    assert (
        revision(db, scope.factory) == rev
        and db.scalar(sa.select(sa.func.count()).select_from(T["reports"])) == 0
    )
    good = cmd(BatchReports, entries=[item])
    result = execution.report_batch(db, scope, good)
    assert result == execution.report_batch(db, scope, good)
    assert Facts(db, scope).row(ident)["completed"] == 5
    hist = projections.history(db, scope, "", 0, 50, at.date())
    night = next(s for s in hist["shifts"] if s["shift"] == "夜班")
    assert night["below_target"] == 1 and night["reasons"] == {"机坏": 1, "无料": 1}
    rid = result["reports"][0]["id"]
    with pytest.raises(HTTPException):
        execution.correct(
            db, scope, rid, cmd(ReportChange, delta=-4, expected_version=1)
        )
    fix = cmd(ReportChange, delta=-3, expected_version=1)
    assert execution.correct(db, scope, rid, fix) == execution.correct(
        db, scope, rid, fix
    )
    assert Facts(db, scope).row(ident)["completed"] == 2
    assert schedule.inspect(db, scope, plan)["tasks"][0]["forecast"] == forecast
    act("downtime", at + timedelta(hours=14))
    assert projections.board(db, scope)["groups"][0]["queue"][0]["end"] is None


def test_history_orders_same_minute_quality_events_by_signed_revision(db, scope, flow):
    demand, _ = flow
    states = ["sample_pass", "trial_fail", "trial_pass"]
    at = "2026-11-25T06:00:00.000000+00:00"
    for n, kind in enumerate(states, 1):
        insert(
            db,
            "events",
            scope.factory,
            id=f"SYN-QC-{n}",
            demand_id=demand,
            task_id=None,
            kind=kind,
            occurred_at=at,
            actor="tester",
            reason="合成同刻复检",
            revision=n,
            detail={},
        )
    db.commit()
    latest = projections.history(db, scope, "", 0, 2)["data"]
    older = projections.history(db, scope, "", 2, 2)["data"]
    assert [(row["kind"], row["event_revision"]) for row in [*latest, *older]] == [
        ("trial_pass", 3),
        ("trial_fail", 2),
        ("sample_pass", 1),
    ]


def test_pricing_uses_the_rating_signed_in_the_intake(db, scope, flow):
    ident, _ = flow
    facts = Facts(db, scope, costs=True)
    candidate = facts.candidates[ident][0]
    machine = facts.current[candidate["machine_id"]]
    amount = {"amount": "3.125", "currency": "CNY", "evidence": "合成核价"}
    assert facts.row(ident)["price"] is None
    db.execute(
        T["previews"]
        .update()
        .where(T["previews"].c.id == candidate["preview_id"])
        .values(
            state="committed",
            payload={
                "entries": [
                    {
                        "row_id": candidate["source_row"],
                        "machine_version": machine["id"],
                        "decision": {
                            "process_version": candidate["process_version"],
                            "price": amount,
                        },
                    }
                ]
            },
        )
    )
    db.commit()
    priced = Facts(db, scope, costs=True).row(ident)
    assert priced["price"] == "3.125" and priced["remaining_amount"] == Decimal("425")
    fields = {k: value for k, value in machine["fields"].items() if k != "archive_code"}
    fields["quantities"] = {**fields["quantities"], "machine_a": quantity(18, "A")}
    make(
        db,
        scope,
        "machine",
        facts.code(candidate["machine_id"]),
        fields,
        id=candidate["machine_id"],
        expected_version=machine["version"],
    )
    revised = Facts(db, scope, costs=True).row(ident)
    assert revised["price"] is None and revised["remaining_amount"] is None


def test_calendar_across_weekends_year_and_unknown_setup():
    start = datetime(2027, 12, 31, 12, tzinfo=SHANGHAI)
    assert working_time(start, 48 * 3600, set()) == start + timedelta(hours=48)
    assert working_time(start, 48 * 3600, {"2028-01-01"}) == start + timedelta(hours=72)
    for spec in ("10A", "14A压力大", None):
        assert refs(
            {"setup_spec": spec, "quantities": {"minimum_a": quantity(14, "A")}}
        ) == [None, None]


def test_confirmed_gap_is_excluded_from_setup_and_runtime():
    from app.services.injection_planning.forecast import staffed_time, shift_ranges

    ranges = shift_ranges(
        [{"start": "08:00", "end": "17:00"}, {"start": "20:00", "end": "05:00"}]
    )
    anchor = datetime(2026, 11, 25, 17, 30, tzinfo=SHANGHAI)
    assert staffed_time(anchor, 0, set(), ranges) == anchor.replace(hour=20, minute=0)
    assert staffed_time(anchor, 9 * 3600 + 3600, set(), ranges) == datetime(
        2026, 11, 26, 9, tzinfo=SHANGHAI
    )
