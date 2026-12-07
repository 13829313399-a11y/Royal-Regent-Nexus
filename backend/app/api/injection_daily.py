from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session
from app.db import get_db
from app.schemas.injection_daily import (
    Query,
    View,
    Draft,
    DraftChanges,
    Publish,
    Execution,
    Report,
    ReportChange,
    BatchReports,
)
from app.services.injection_planning.authz import Scope, get_scope, revalidator
from app.services.injection_planning import daily, schedule
from app.services.injection_planning.daily_facts import Facts

router = APIRouter()
S = Depends(get_scope)
DB = Depends(get_db)


@router.post("/daily/query")
def daily_table(body: Query, scope: Scope = S, db: Session = DB):
    return daily.query_rows(db, scope, body)


@router.post("/daily/export")
def daily_export(body: Query, scope: Scope = S, db: Session = DB):
    data = daily.query_rows(db, scope, body, export=True)
    return Response(
        data,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="daily-plan.csv"',
            "Cache-Control": "private, no-store",
            "Vary": "Cookie",
        },
    )


@router.get("/daily/{ident}")
def daily_detail(ident: str, scope: Scope = S, db: Session = DB):
    daily.require_day(scope)
    facts = Facts(db, scope, costs=True)
    facts.project_current(db)
    row = facts.row(ident)
    machine = facts.fields(row["machine_id"])
    mold = facts.fields(row["mold_id"])
    process = facts.versions.get(row["process_version"], {}).get("fields", {})
    candidates = facts.candidates.get(ident, [])
    facts.consistent(db)
    return {
        "row": row,
        "revision": facts.revision,
        "machine": machine,
        "mold": mold,
        "process": process,
        "definition": facts.linked(mold, "definition").get("fields", {}),
        "demand": facts.demand(ident),
        "sources": [
            {
                "id": c["id"],
                "machine_id": c["machine_id"],
                "machine": facts.code(c["machine_id"]),
                "mold": facts.code(c["mold_id"]),
                "mold_id": c["mold_id"],
                "process_version": c["process_version"],
                "sheet": c["sheet"],
                "row_no": c["row_no"],
                "state": c["observed_state"],
            }
            for c in candidates
        ],
        "openings": [
            {
                "cutoff": r["cutoff"],
                "measure": r["measure"],
                "initial": r["initial"],
                "net": r["net"],
            }
            for r in facts.openings.get(ident, [])
        ],
        "events": [
            {k: e[k] for k in ("kind", "occurred_at", "reason", "revision")}
            for e in facts.events.get(ident, [])
        ],
        "reports": [
            {
                k: r[k]
                for k in (
                    "id",
                    "business_date",
                    "shift",
                    "initial",
                    "net",
                    "version",
                    "reason",
                )
            }
            for r in facts.reports.get(ident, [])
        ],
        "molds": [
            {"id": k, "code": facts.code(k)}
            for k, m in facts.masters.items()
            if m["kind"] == "mold_instance" and k in facts.current
        ]
        if scope.allows("plan_write")
        else [],
        "processes": [
            {"id": v["id"], "code": facts.code(k)}
            for k, v in facts.current.items()
            if facts.masters[k]["kind"] == "process"
        ]
        if scope.allows("plan_write")
        else [],
        "machines": [
            {"id": k, "code": facts.code(k)}
            for k, m in facts.masters.items()
            if m["kind"] == "machine" and k in facts.current
        ]
        if scope.allows("plan_write")
        else [],
    }


@router.get("/views")
def views(scope: Scope = S, db: Session = DB):
    return {"data": daily.private_views(db, scope)}


@router.post("/views")
def save_view(body: View, request: Request, scope: Scope = S, db: Session = DB):
    return daily.save_view(db, scope, body, revalidator(request, db))


@router.get("/schedule/drafts")
def drafts(scope: Scope = S, db: Session = DB):
    return schedule.plan_list(db, scope)


@router.post("/schedule/drafts")
def new_draft(body: Draft, request: Request, scope: Scope = S, db: Session = DB):
    return schedule.make_draft(db, scope, body, revalidator(request, db))


@router.get("/schedule/drafts/{ident}")
def draft_detail(ident: str, scope: Scope = S, db: Session = DB):
    return schedule.inspect(db, scope, ident)


@router.post("/schedule/drafts/{ident}/commands")
def edit_draft(
    ident: str, body: DraftChanges, request: Request, scope: Scope = S, db: Session = DB
):
    return schedule.changes(db, scope, ident, body, revalidator(request, db))


@router.post("/schedule/drafts/{ident}/publish")
def publish(
    ident: str, body: Publish, request: Request, scope: Scope = S, db: Session = DB
):
    return schedule.publish(db, scope, ident, body, revalidator(request, db))


@router.post("/execution/{ident}")
def record_event(
    ident: str, body: Execution, request: Request, scope: Scope = S, db: Session = DB
):
    from app.services.injection_planning.execution import act

    return act(db, scope, ident, body, revalidator(request, db))


@router.post("/shift-reports/batch")
def batch_shifts(
    body: BatchReports, request: Request, scope: Scope = S, db: Session = DB
):
    from app.services.injection_planning.execution import report_batch

    return report_batch(db, scope, body, revalidator(request, db))


@router.post("/reports/{ident}")
def record_shift(
    ident: str, body: Report, request: Request, scope: Scope = S, db: Session = DB
):
    from app.services.injection_planning.execution import report

    return report(db, scope, ident, body, revalidator(request, db))


@router.post("/reports/{ident}/corrections")
def correct_shift(
    ident: str, body: ReportChange, request: Request, scope: Scope = S, db: Session = DB
):
    from app.services.injection_planning.execution import correct

    return correct(db, scope, ident, body, revalidator(request, db))


@router.get("/board")
def board(scope: Scope = S, db: Session = DB):
    from app.services.injection_planning.projections import board as get_board

    return get_board(db, scope)


from datetime import date
from fastapi import Query as Param


@router.get("/history")
def history(
    q: str = Param("", max_length=180),
    offset: int = Param(0, ge=0),
    limit: int = Param(50, ge=1, le=200),
    business_date: date | None = None,
    scope: Scope = S,
    db: Session = DB,
):
    from app.services.injection_planning.projections import history as get_history

    return get_history(db, scope, q, offset, limit, business_date)


@router.get("/daily/{ident}/source/{candidate_id}")
def source_cells(ident: str, candidate_id: str, scope: Scope = S, db: Session = DB):
    from app.services.injection_planning.ledger import find
    from app.services.injection_planning.importing import rows_page

    daily.require_day(scope)
    scope.require("import_preview")
    candidate = find(db, "candidates", scope.factory, candidate_id)
    if candidate["demand_id"] != ident:
        raise HTTPException(404, "本需求无此来源")
    row = find(db, "rows", scope.factory, candidate["source_row"])
    result = rows_page(db, scope, row["batch_id"], "", "", 0, 1, row_id=row["id"])[0]
    return {
        "sheet": row["sheet"],
        "row_no": row["row_no"],
        "mapped": result["mapped"],
        "cells": result["cells"],
    }


@router.get("/history/sources")
def historical_sources(
    offset: int = Param(0, ge=0), scope: Scope = S, db: Session = DB
):
    import sqlalchemy as sa
    from app.models.injection_planning import tables as T

    scope.require("history_read", "import_preview")
    t = T["batches"]
    q = sa.select(t.c.id, t.c.state, t.c.updated_at).where(
        t.c.factory_id == scope.factory, t.c.mode == "history"
    )
    return {
        "data": db.execute(q.order_by(t.c.updated_at.desc()).offset(offset).limit(50))
        .mappings()
        .all()
    }
