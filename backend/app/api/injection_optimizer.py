from typing import Literal
import sqlalchemy as sa
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db import get_db
from app.schemas.injection_optimizer import Accept, Choice, Solve
from app.schemas.injection_assist import Resource
from app.schemas.injection_planning import Strict
from app.services.injection_planning import optimizer_jobs as service
from app.services.injection_planning.authz import Scope, get_scope, revalidator
from app.services.injection_planning.ledger import epoch

router = APIRouter(prefix="/optimizer")
DB = Depends(get_db)
S = Depends(get_scope)


@router.get("/scope")
def scope_options(
    plan_id: str | None = None,
    search: str = Query("", max_length=180),
    pool: Literal["all", "new", "fixed"] = "all",
    offset: int = Query(0, ge=0),
    limit: int = Query(40, ge=1, le=150),
    scope: Scope = S,
    db: Session = DB,
):
    return service.scope_data(db, scope, plan_id, search, pool, offset, limit)


@router.post("/scope/preview")
def scope_preview(
    body: Solve,
    offset: int = Query(0, ge=0),
    limit: int = Query(30, ge=1, le=100),
    scope: Scope = S,
    db: Session = DB,
):
    from app.services.injection_planning.ledger import now
    from app.services.injection_planning.daily_facts import stamp
    from app.services.injection_planning.optimizer_snapshot import Snapshot

    observation = stamp(body.as_of) if body.as_of else now()
    snap = Snapshot(db, scope, body, observation)
    fixed = sum(bool(snap.reason(d)) for d in snap.demands)
    records = []
    for d in snap.demands[offset : offset + limit]:
        j = snap.by_id.get(d)
        records.append(
            dict(
                id=d,
                code=snap.facts.code(d),
                machine=snap.facts.code(j["machine_id"]) if j else None,
                sequence=j["sequence"] if j else None,
                reason=snap.reason(d),
            )
        )
    return dict(
        total=len(snap.demands),
        fixed=fixed,
        eligible=len(snap.demands) - fixed,
        orders=records,
        revision=snap.facts.revision,
        basis=snap.identity,
    )


@router.get("/jobs")
def history(
    scope: Scope = S,
    db: Session = DB,
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=80),
):
    scope.require("plan_write")
    t = service.jobs
    rows = db.execute(
        sa.select(t.c.id, t.c.state, t.c.stage, t.c.created_at, t.c.request)
        .where(
            t.c.factory_id == scope.factory,
            t.c.actor == scope.user.id,
            t.c.epoch == epoch(scope),
        )
        .order_by(t.c.created_at.desc(), t.c.id)
        .offset(offset)
        .limit(limit)
    ).mappings()
    records = []
    for row in rows:
        entry = {k: row[k] for k in ("id", "state", "stage", "created_at")}
        req = row["request"]["input"]
        entry.update(
            mode=req["mode"],
            machines=len(req["machine_ids"]),
            orders=None if req["all_in_range"] else len(req["demand_ids"]),
            revision=req["expected_revision"],
            start=req["start"],
            end=req["end"],
        )
        records.append(entry)
    return {"data": records}


@router.post("/jobs", status_code=202)
def submit(
    body: Solve,
    request: Request,
    background: BackgroundTasks,
    scope: Scope = S,
    db: Session = DB,
):
    ident, created = service.create(db, scope, body, revalidator(request, db), session_id=request.state.auth_session_id)
    if created and settings.injection_optimizer_dispatch == "inline":
        background.add_task(
            service.run, db.get_bind(), scope, ident, request.state.auth_session_id
        )
    return {"id": ident}


class Replay(Strict):
    operation_id: Resource


@router.post("/jobs/{ident}/replay", status_code=202)
def replay(
    ident: str,
    body: Replay,
    request: Request,
    background: BackgroundTasks,
    scope: Scope = S,
    db: Session = DB,
):
    prior = service.private_job(db, scope, ident)
    result = prior["result"] or {}
    if (
        not result.get("snapshot_id")
        or result.get("algorithm") != service.ALGORITHM
        or result.get("rules") != service.RULES
        or prior["state"] == "discarded"
    ):
        raise HTTPException(409, "缺少匹配规则和算法的已存快照")
    if prior["request"]["auth"] != service.identity(scope):
        raise HTTPException(403, "原快照的任职或权限已变更")
    source = {
        "id": result["snapshot_id"],
        "as_of": result["observation"],
        "source_job": ident,
    }
    input = Solve.model_validate(
        prior["request"]["input"] | {"operation_id": body.operation_id}
    )
    new, created = service.create(db, scope, input, revalidator(request, db), source, session_id=request.state.auth_session_id)
    if created and settings.injection_optimizer_dispatch == "inline":
        background.add_task(
            service.run, db.get_bind(), scope, new, request.state.auth_session_id
        )
    return {"id": new}


@router.get("/jobs/{ident}")
def status(ident: str, scope: Scope = S, db: Session = DB):
    return service.current_summary(db, scope, ident)


@router.post("/jobs/{ident}/cancel")
def cancel(ident: str, request: Request, scope: Scope = S, db: Session = DB):
    return service.stop(db, scope, ident, verify_access=revalidator(request, db))


@router.post("/jobs/{ident}/discard")
def discard(ident: str, request: Request, scope: Scope = S, db: Session = DB):
    return service.stop(
        db, scope, ident, discard=True, verify_access=revalidator(request, db)
    )


@router.get("/jobs/{ident}/variants/{variant}")
def variant_detail(
    ident: str,
    variant: Literal["stable", "delivery"],
    offset: int = Query(0, ge=0),
    limit: int = Query(40, ge=1, le=100),
    scope: Scope = S,
    db: Session = DB,
):
    return service.read_variant(db, scope, ident, variant, offset, limit)


@router.post("/jobs/{ident}/compare")
def partial(
    ident: str,
    body: Choice,
    offset: int = Query(0, ge=0),
    limit: int = Query(40, ge=1, le=100),
    scope: Scope = S,
    db: Session = DB,
):
    checked, *_ = service.recalculate(db, scope, ident, body)
    return (
        {k: checked[k] for k in ("token", "applicable", "changed", "metrics", "basis")}
        | {"priority_conflicts": checked["priority_conflicts"][offset:offset + limit], "priority_conflicts_count": len(checked["priority_conflicts"])}
        | {k: checked[k][offset : offset + limit] for k in ("differences", "blockers")}
        | {k + "_count": len(checked[k]) for k in ("differences", "blockers")}
    )


@router.post("/jobs/{ident}/accept")
def accept(
    ident: str, body: Accept, request: Request, scope: Scope = S, db: Session = DB
):
    return service.accept(db, scope, ident, body, revalidator(request, db))
