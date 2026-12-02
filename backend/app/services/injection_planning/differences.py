"""Compare the intake scope to the last confirmed initial snapshot of the same layout."""

import sqlalchemy as sa
from fastapi import HTTPException

from app.models.injection_planning import tables as T

from .ledger import find
from .workbook_layout import plan_sheet


def report(db, scope, ident, offset, limit):
    scope.require("import_preview")
    f = scope.factory
    batch = find(db, "batches", f, ident)
    if batch["mode"] != "incremental":
        raise HTTPException(422, "此项适用于增量需求")
    rows, batches = T["rows"], T["batches"]
    previous = db.execute(
        sa.select(batches.c.id)
        .where(
            batches.c.factory_id == f,
            batches.c.state == "confirmed",
            batches.c.mode == "initial",
            batches.c.id != ident,
            batches.c.coverage["signature"].as_string()
            == batch["coverage"].get("signature"),
        )
        .order_by(batches.c.updated_at.desc(), batches.c.id)
        .limit(1)
    ).scalar()

    def scope_rows(batch_id):
        ids = set()
        pending = 0
        for row in db.execute(
            sa.select(rows.c.decision, rows.c.category, rows.c.row_no).where(
                rows.c.factory_id == f,
                rows.c.batch_id == batch_id,
                rows.c.sheet == plan_sheet(batch["coverage"]),
                rows.c.category.in_(("detail", "inspect")),
            )
        ).mappings():
            if batch_id == ident and (
                not batch["region_end"] or row["row_no"] > batch["region_end"]
            ):
                continue
            decision = row["decision"]
            if not decision.get("resolution"):
                pending += 1
            if decision.get("resolution") == "verified":
                ids.update(a["demand_id"] for a in decision["allocations"])
        return ids, pending

    current, pending = scope_rows(ident)
    baseline, _ = scope_rows(previous) if previous else (set(), 0)
    missing = (
        sorted(baseline - current)
        if previous and not pending and batch["region_end"]
        else []
    )
    m = T["masters"]
    data = (
        db.execute(
            sa.select(m.c.id, m.c.code)
            .where(m.c.factory_id == f, m.c.id.in_(missing[offset : offset + limit]))
            .order_by(m.c.code, m.c.id)
        )
        .mappings()
        .all()
        if missing
        else []
    )
    return {
        "base_batch": previous,
        "scope_complete": bool(batch["region_end"]) and not pending,
        "unresolved": pending,
        "missing_count": len(missing),
        "missing": data,
        "mapped_count": len(current),
    }
