"""Daily scheduling and append-only production facts introduced by revision 0207."""

import sqlalchemy as sa

P = "injection_planning_"


def add_schedule(md):
    def text(name, size=96, nullable=False):
        return sa.Column(name, sa.String(size), nullable=nullable)

    def integer(name):
        return sa.Column(name, sa.Integer, nullable=False)

    def data(name):
        return sa.Column(name, sa.JSON, nullable=False)

    def ref(local, target):
        return sa.ForeignKeyConstraint(
            ["factory_id", local], [P + target + ".factory_id", P + target + ".id"]
        )

    def table(name, *fields):
        return sa.Table(
            P + name,
            md,
            text("factory_id", 32),
            text("id"),
            *fields,
            sa.PrimaryKeyConstraint("factory_id", "id"),
            sa.ForeignKeyConstraint(["factory_id"], [P + "factories.id"]),
        )

    plans = table(
        "plans",
        text("status", 16),
        text("base_plan", nullable=True),
        integer("base_revision"),
        integer("version"),
        text("anchor", 40),
        text("actor"),
        text("created_at", 40),
        text("published_at", 40, True),
        text("publisher", nullable=True),
        text("reason", 600),
        ref("base_plan", "plans"),
        sa.CheckConstraint("status IN ('draft','published','superseded','discarded')"),
    )
    active = table(
        "published",
        text("plan_id"),
        ref("plan_id", "plans"),
        sa.CheckConstraint("id = 'current'"),
    )
    tasks = table(
        "tasks",
        text("plan_id"),
        text("demand_id"),
        text("candidate_id", nullable=True),
        text("machine_id"),
        text("mold_id"),
        text("process_version"),
        integer("sequence"),
        sa.Column("locked", sa.Boolean, nullable=False),
        data("snapshot"),
        ref("plan_id", "plans"),
        ref("demand_id", "masters"),
        ref("candidate_id", "candidates"),
        ref("machine_id", "masters"),
        ref("mold_id", "physical_molds"),
        ref("process_version", "versions"),
        sa.UniqueConstraint("factory_id", "plan_id", "demand_id"),
        sa.CheckConstraint("sequence > 0"),
    )
    events = table(
        "events",
        text("demand_id"),
        text("task_id", nullable=True),
        text("kind", 32),
        text("occurred_at", 40),
        text("actor"),
        text("reason", 600),
        integer("revision"),
        data("detail"),
        ref("demand_id", "masters"),
        ref("task_id", "tasks"),
    )
    reports = table(
        "reports",
        text("task_id"),
        text("demand_id"),
        text("machine_id"),
        text("mold_id"),
        text("shift_version"),
        text("business_date", 10),
        text("shift", 8),
        text("start_at", 40),
        text("end_at", 40),
        integer("initial"),
        integer("net"),
        integer("version"),
        text("actor"),
        text("recorded_at", 40),
        text("reason", 600),
        ref("task_id", "tasks"),
        ref("demand_id", "masters"),
        ref("machine_id", "masters"),
        ref("mold_id", "physical_molds"),
        ref("shift_version", "versions"),
        sa.UniqueConstraint(
            "factory_id", "demand_id", "machine_id", "business_date", "shift"
        ),
        sa.CheckConstraint("initial >= 0 AND net >= 0 AND version > 0"),
    )
    corrections = table(
        "report_changes",
        text("report_id"),
        integer("delta"),
        integer("after_version"),
        text("actor"),
        text("recorded_at", 40),
        text("reason", 600),
        ref("report_id", "reports"),
        sa.UniqueConstraint("factory_id", "report_id", "after_version"),
        sa.CheckConstraint("delta <> 0"),
    )
    views = table(
        "views",
        text("actor"),
        integer("epoch"),
        text("name", 60),
        data("config"),
        integer("version"),
        sa.UniqueConstraint("factory_id", "actor", "epoch", "name"),
    )
    sa.Index(
        "ix_injp_plan_queue",
        tasks.c.factory_id,
        tasks.c.plan_id,
        tasks.c.machine_id,
        tasks.c.sequence,
    )
    sa.Index(
        "ix_injp_event_trail",
        events.c.factory_id,
        events.c.demand_id,
        events.c.revision,
    )
    sa.Index(
        "ix_injp_report_total",
        reports.c.factory_id,
        reports.c.demand_id,
        reports.c.business_date,
    )
    return {
        t.name[len(P) :]: t
        for t in (plans, active, tasks, events, reports, corrections, views)
    }
