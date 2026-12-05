"""Read-only projections for the shop floor and production history."""

from collections import defaultdict
from fastapi import HTTPException
from decimal import Decimal
import sqlalchemy as sa
from app.models.injection_planning import tables as T
from .daily_facts import Facts
from .execution import shift_window


def board(db, scope):
    scope.require("board_read")
    facts = Facts(db, scope)
    facts.project_current(db)
    groups = defaultdict(list)
    for task in sorted(
        facts.published_tasks.values(),
        key=lambda t: (facts.code(t["machine_id"]) or "", t["sequence"]),
    ):
        row = facts.row(task["demand_id"], task=task)
        groups[task["machine_id"]].append(
            {
                key: row[key]
                for key in (
                    "sequence",
                    "mold",
                    "name",
                    "order_no",
                    "actual",
                    "required",
                    "completed",
                    "balance",
                    "start",
                    "end",
                    "locked",
                    "ready",
                )
            }
            | {
                "next_setup": facts.rolling.get(task["demand_id"], {}).get(
                    "setup_start"
                )
                if Decimal(
                    str(
                        facts.rolling.get(task["demand_id"], {}).get("setup_minutes")
                        or 0
                    )
                )
                > 0
                else None
            }
        )
    facts.consistent(db)
    return {
        "factory_id": scope.factory,
        "revision": facts.revision,
        "as_of": facts.at,
        "published": facts.published,
        "groups": [
            {
                "machine": facts.code(k),
                "workshop": facts.linked(facts.fields(k), "workshop")
                .get("fields", {})
                .get("name"),
                "queue": items,
            }
            for k, items in groups.items()
        ],
    }


def history(db, scope, q, offset, limit, day=None):
    scope.require("history_read")
    f = scope.factory
    facts = Facts(db, scope)
    t, e, r, c, m = (
        T[n] for n in ("plans", "events", "reports", "report_changes", "masters")
    )

    def join(a, b, col):
        return (a.c.factory_id == b.c.factory_id) & (a.c[col] == b.c.id)

    empty = sa.literal(None, sa.String)
    no_event_revision = sa.literal(None, sa.Integer)
    queries = [
        sa.select(
            t.c.id,
            t.c.status.label("kind"),
            t.c.published_at.label("at"),
            t.c.publisher.label("actor"),
            t.c.reason,
            empty.label("demand"),
            empty.label("amount"),
            no_event_revision.label("event_revision"),
        ).where(t.c.factory_id == f, t.c.published_at.is_not(None)),
        sa.select(
            e.c.id,
            e.c.kind,
            e.c.occurred_at,
            e.c.actor,
            e.c.reason,
            m.c.code,
            empty,
            e.c.revision,
        )
        .join_from(e, m, join(e, m, "demand_id"))
        .where(e.c.factory_id == f, e.c.kind != "shift_summary"),
        sa.select(
            r.c.id,
            sa.literal("report"),
            r.c.recorded_at,
            r.c.actor,
            r.c.reason,
            m.c.code,
            sa.cast(r.c.initial, sa.String),
            no_event_revision,
        )
        .join_from(r, m, join(r, m, "demand_id"))
        .where(r.c.factory_id == f),
        sa.select(
            c.c.id,
            sa.literal("correction"),
            c.c.recorded_at,
            c.c.actor,
            c.c.reason,
            m.c.code,
            sa.cast(c.c.delta, sa.String),
            no_event_revision,
        )
        .join_from(c, r, join(c, r, "report_id"))
        .join(m, join(r, m, "demand_id"))
        .where(c.c.factory_id == f),
    ]
    union = sa.union_all(*queries).subquery()
    stmt = sa.select(union)
    if q:
        stmt = stmt.where(
            sa.or_(union.c.demand.contains(q, autoescape=True), union.c.kind == q)
        )
    data = (
        db.execute(
            stmt.order_by(
                union.c.at.desc(),
                union.c.event_revision.desc().nulls_last(),
                union.c.id,
            )
            .offset(offset)
            .limit(limit)
        )
        .mappings()
        .all()
    )
    business = day or facts.today
    sets = defaultdict(set)
    try:
        windows = [
            shift_window(db, facts, business, label)[:2] for label in ("白班", "夜班")
        ]
    except HTTPException:
        windows = []
    for events in facts.events.values():
        for event in events:
            k = event["kind"]
            if k in ("setup", "color_change", "downtime") and any(
                a <= event["occurred_at"] < b for a, b in windows
            ):
                sets[k].add(event["detail"]["machine_id"])
    stats = {
        k: len(sets[k]) if windows else None
        for k in ("setup", "color_change", "downtime")
    }
    stats["changed_machines"] = (
        len(sets["setup"] | sets["color_change"]) if windows else None
    )
    shift_machines = defaultdict(list)
    for reports in facts.reports.values():
        for report in reports:
            if report["business_date"] == str(business):
                shift_machines[(report["shift"], report["machine_id"])].append(report)
    summary = []
    for label in ("白班", "夜班"):
        reasons = defaultdict(set)
        short = set()
        unknown = set()
        for (shift, machine), reports in shift_machines.items():
            if shift != label:
                continue
            meta = [facts.shift_metadata.get(r["id"], {}) for r in reports]
            targets = {m.get("target") for m in meta}
            if (
                len(targets) != 1
                or None in targets
                or any(r["end_at"] > facts.at for r in reports)
            ):
                unknown.add(machine)
                continue
            if sum(r["net"] for r in reports) < Decimal(next(iter(targets))):
                short.add(machine)
                for reason in {s for m in meta for s in m.get("reasons", [])} or {
                    "原因待补"
                }:
                    reasons[reason].add(machine)
        summary.append(
            {
                "shift": label,
                "below_target": len(short),
                "pending": len(unknown),
                "reported_machines": len([m for s, m in shift_machines if s == label]),
                "reasons": {k: len(v) for k, v in reasons.items()},
            }
        )
    facts.consistent(db)
    return {
        "data": data,
        "revision": facts.revision,
        "business_date": business,
        "offset": offset,
        "limit": limit,
        "stats": stats,
        "shifts": summary,
    }
