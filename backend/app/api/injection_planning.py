from fastapi import APIRouter, Depends, Response, Query, HTTPException, Request
from sqlalchemy.orm import Session
from datetime import timezone
from pydantic import AwareDatetime
from app.db import get_db
from app.schemas.injection_planning import MasterCommand, Kind
from app.services.injection_planning import master_data
from app.services.injection_planning.ledger import revision, receipt, receipt_result
from app.services.injection_planning.authz import revalidator
from fastapi.responses import FileResponse
from typing import Literal
import sqlalchemy as sa
from app.models.injection_planning import tables as T
from app.schemas.injection_planning import (
    BatchVersion,
    Command,
    Decisions,
    ProfileCommand,
)
from app.services.injection_planning import importing, review
from app.services.injection_planning import preview
from app.schemas.injection_planning import Freeze, ProfileUse
from app.schemas.injection_planning import Confirm, Correction
from app.services.injection_planning import takeover
from app.services.injection_planning.ledger import find
from app.services.injection_planning.authz import Scope, get_scope
from app.services.injection_planning.catalog import ACTIONS


from app.api.injection_readiness import SITE_TEMPLATES, router as readiness_router
from app.api.injection_daily import router as daily_router
from app.api.injection_assist import router as assist_router
from app.api.injection_optimizer import router as optimizer_router


def private_response(response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Vary"] = "Cookie"


router = APIRouter(
    prefix="/api/injection-planning",
    tags=["注塑接管"],
    dependencies=[Depends(private_response)],
)


router.include_router(readiness_router)
router.include_router(daily_router)
router.include_router(assist_router)
router.include_router(optimizer_router)


@router.get("/access")
def access(response: Response, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    actions = [a for a in ACTIONS if scope.enabled_for(a) and scope.allows(a)]
    readiness_enabled = any(a in actions for a in ("read", "plan_read", "plan_write", "plan_publish", "import_preview"))
    return {
        "factory_id": scope.factory,
        "enabled": scope.enabled or bool(actions),
        "authorization_version": scope.user.authorization_version,
        "readiness_enabled": readiness_enabled,
        "readiness_template_available": readiness_enabled and scope.factory in SITE_TEMPLATES,
        "optimizer_enabled": (
            scope.enabled and any(scope.allows(a) for a in ("plan_read","plan_write","plan_publish"))
            and all(sa.inspect(db.get_bind()).has_table(T[name].name) for name in ("solver_jobs","solver_images"))
        ),
        "actions": actions,
    }


@router.get("/master/{kind}")
def masters(
    kind: Kind,
    scope: Scope = Depends(get_scope),
    db: Session = Depends(get_db),
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    q: str = Query("", max_length=120),
    as_of: AwareDatetime | None = None,
    ident: str = Query("", max_length=96),
):
    data = master_data.list_masters(
        db,
        scope,
        kind,
        offset,
        limit,
        q,
        as_of.astimezone(timezone.utc).isoformat() if as_of else None,
        ident=ident,
    )
    return {
        "meta": {
            "factory_id": scope.factory,
            "factory_revision": revision(db, scope.factory),
        },
        "data": data,
        "pagination": {"offset": offset, "limit": limit},
    }


@router.post("/master/{kind}/commands")
def save_master(
    kind: Kind,
    body: MasterCommand,
    request: Request,
    scope: Scope = Depends(get_scope),
    db: Session = Depends(get_db),
):
    return master_data.save(db, scope, kind, body, revalidator(request, db))


@router.get("/master/{kind}/{ident}/versions")
def master_versions(
    kind: Kind,
    ident: str,
    scope: Scope = Depends(get_scope),
    db: Session = Depends(get_db),
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
):
    return {
        "data": master_data.history(db, scope, kind, ident, offset, limit),
        "meta": {
            "factory_id": scope.factory,
            "factory_revision": revision(db, scope.factory),
        },
    }


@router.get("/commands/{operation_id}")
def get_receipt(
    operation_id: str, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)
):
    if not scope.enabled:
        raise HTTPException(503, "本厂尚未启用")
    item = receipt(db, scope, operation_id)
    if not item:
        raise HTTPException(404, "本厂无此回执")
    return receipt_result(scope, item)


@router.post("/imports/sources", status_code=202)
async def upload_source(
    request: Request,
    mode: Literal["initial", "incremental", "history"],
    scope: Scope = Depends(get_scope),
    db: Session = Depends(get_db),
):
    return await importing.upload(request, db, scope, mode, revalidator(request, db))


@router.get("/imports")
def batches(
    scope: Scope = Depends(get_scope),
    db: Session = Depends(get_db),
    offset: int = Query(0, ge=0),
):
    importing.review_scope(scope, template=True)
    t = T["batches"]
    query = sa.select(t.c.id, t.c.mode, t.c.state, t.c.version, t.c.updated_at).where(
        t.c.factory_id == scope.factory
    )
    return {
        "meta": {
            "factory_id": scope.factory,
            "factory_revision": revision(db, scope.factory),
        },
        "data": db.execute(
            query.order_by(t.c.updated_at.desc()).offset(offset).limit(50)
        )
        .mappings()
        .all(),
    }


@router.get("/imports/{ident}")
def batch(ident: str, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    return importing.batch_info(db, scope, ident)


@router.get("/imports/{ident}/rows")
def import_rows(
    ident: str,
    category: str = Query("", max_length=32),
    issue: str = Query("", max_length=64),
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=150),
    q: str = Query("", max_length=120),
    resolution: Literal["", "pending", "blocking", "verified", "ignore"] = "",
    row_id: str | None = Query(None, max_length=96),
    scope: Scope = Depends(get_scope),
    db: Session = Depends(get_db),
):
    return {
        "data": importing.rows_page(
            db, scope, ident, category, issue, offset, limit, q, resolution,row_id=row_id
        )
    }


@router.get("/imports/{ident}/source")
def download_source(
    ident: str, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)
):
    scope.require("source_download", "cost_read")
    batch = importing.intake_batch(db, scope.factory, ident)
    path = importing.original(scope.factory, batch["source_digest"])
    if not path.is_file():
        raise HTTPException(409, "原件待恢复")
    return FileResponse(
        path, filename="接管原件.xlsx", headers={"Cache-Control": "private, no-store"}
    )


@router.get("/imports/{ident}/differences")
def differences(
    ident: str,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=150),
    scope: Scope = Depends(get_scope),
    db: Session = Depends(get_db),
):
    from app.services.injection_planning.differences import report

    return report(db, scope, ident, offset, limit)


@router.get("/imports/{ident}/choices")
def import_choices(
    ident: str,
    kind: Literal["machine", "mold_instance", "process", "demand", "shift"],
    at: AwareDatetime,
    q: str = Query("", max_length=120),
    scope: Scope = Depends(get_scope),
    db: Session = Depends(get_db),
):
    scope.require("import_preview")
    importing.intake_batch(db, scope.factory, ident)
    m, v = T["masters"], T["versions"]
    stamp = at.astimezone(timezone.utc).isoformat()
    newer = v.alias()
    last = (
        sa.select(sa.func.max(newer.c.version))
        .where(
            newer.c.factory_id == m.c.factory_id,
            newer.c.master_id == m.c.id,
            newer.c.status.in_(("confirmed", "inactive")),
            newer.c.effective_from <= stamp,
        )
        .correlate(m)
        .scalar_subquery()
    )
    code = v.c.fields["archive_code"].as_string()
    query = (
        sa.select(m.c.id, code.label("code"), v.c.id.label("version_id"), v.c.version)
        .join_from(
            m,
            v,
            (v.c.factory_id == m.c.factory_id)
            & (v.c.master_id == m.c.id)
            & (v.c.version == last),
        )
        .where(
            m.c.factory_id == scope.factory,
            m.c.kind == kind,
            v.c.status == "confirmed",
            (v.c.effective_until.is_(None)) | (v.c.effective_until > stamp),
            code.contains(q, autoescape=True),
        )
    )
    return {
        "data": db.execute(query.order_by(code, m.c.id).limit(100)).mappings().all()
    }


@router.post("/imports/{ident}/cancel")
def cancel(
    ident: str,
    body: BatchVersion,
    request: Request,
    scope: Scope = Depends(get_scope),
    db: Session = Depends(get_db),
):
    return importing.transition(
        db, scope, ident, body.version, "cancelled", revalidator(request, db)
    )


@router.post("/imports/{ident}/retry")
def retry(
    ident: str,
    body: BatchVersion,
    request: Request,
    scope: Scope = Depends(get_scope),
    db: Session = Depends(get_db),
):
    return importing.transition(
        db, scope, ident, body.version, "queued", revalidator(request, db)
    )


@router.post("/import-profiles/approve")
def approve(
    body: ProfileCommand,
    request: Request,
    scope: Scope = Depends(get_scope),
    db: Session = Depends(get_db),
):
    return review.approve(db, scope, body, revalidator(request, db))


@router.post("/import-profiles/{ident}/retire")
def retire(
    ident: str,
    body: Command,
    request: Request,
    scope: Scope = Depends(get_scope),
    db: Session = Depends(get_db),
):
    return review.retire(db, scope, ident, body, revalidator(request, db))


@router.get("/imports/{ident}/profiles")
def templates(
    ident: str, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)
):
    return {"data": review.templates(db, scope, ident)}


@router.post("/imports/{ident}/profile")
def apply_profile(
    ident: str,
    body: ProfileUse,
    request: Request,
    scope: Scope = Depends(get_scope),
    db: Session = Depends(get_db),
):
    return review.use_template(db, scope, ident, body, revalidator(request, db))


@router.post("/imports/{ident}/decisions")
def decide(
    ident: str,
    body: Decisions,
    request: Request,
    scope: Scope = Depends(get_scope),
    db: Session = Depends(get_db),
):
    return review.decide(db, scope, ident, body, revalidator(request, db))


@router.post("/imports/{ident}/preview")
def freeze(
    ident: str,
    body: Freeze,
    request: Request,
    scope: Scope = Depends(get_scope),
    db: Session = Depends(get_db),
):
    return preview.freeze(db, scope, ident, body, revalidator(request, db))


@router.get("/imports/{ident}/previews")
def previews(
    ident: str, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)
):
    return {"data": preview.frozen_previews(db, scope, ident)}


@router.post("/imports/{ident}/confirm")
def confirm_takeover(
    ident: str,
    body: Confirm,
    request: Request,
    scope: Scope = Depends(get_scope),
    db: Session = Depends(get_db),
):
    return takeover.confirm(db, scope, ident, body, revalidator(request, db))


@router.post("/opening-balances/{ident}/corrections")
def correct_opening(
    ident: str,
    body: Correction,
    request: Request,
    scope: Scope = Depends(get_scope),
    db: Session = Depends(get_db),
):
    return takeover.correct(db, scope, ident, body, revalidator(request, db))


@router.get("/opening-balances")
def openings(
    offset: int = Query(0, ge=0),
    scope: Scope = Depends(get_scope),
    db: Session = Depends(get_db),
):
    if scope.allows("opening_correct"):
        scope.require("opening_correct")
    else:
        scope.require("read")
    t = T["openings"]
    demand = T["masters"]
    return {
        "meta": {
            "factory_id": scope.factory,
            "factory_revision": revision(db, scope.factory),
        },
        "data": db.execute(
            sa.select(t, demand.c.code.label("demand_code"))
            .join_from(
                t,
                demand,
                (demand.c.factory_id == t.c.factory_id)
                & (demand.c.id == t.c.demand_id),
            )
            .where(t.c.factory_id == scope.factory)
            .order_by(demand.c.code, t.c.id)
            .offset(offset)
            .limit(50)
        )
        .mappings()
        .all(),
    }


@router.get("/takeover-candidates")
def candidates(
    offset: int = Query(0, ge=0),
    scope: Scope = Depends(get_scope),
    db: Session = Depends(get_db),
):
    scope.require("read")
    t = T["candidates"]
    demand = T["masters"].alias("demand")
    machine = T["masters"].alias("machine")
    source = T["rows"]
    return {
        "meta": {
            "factory_id": scope.factory,
            "factory_revision": revision(db, scope.factory),
        },
        "data": db.execute(
            sa.select(
                t,
                demand.c.code.label("demand_code"),
                machine.c.code.label("machine_code"),
                source.c.sheet,
                source.c.row_no,
            )
            .join_from(
                t,
                demand,
                (demand.c.factory_id == t.c.factory_id)
                & (demand.c.id == t.c.demand_id),
            )
            .join_from(
                t,
                machine,
                (machine.c.factory_id == t.c.factory_id)
                & (machine.c.id == t.c.machine_id),
            )
            .join_from(
                t,
                source,
                (source.c.factory_id == t.c.factory_id)
                & (source.c.id == t.c.source_row),
            )
            .where(t.c.factory_id == scope.factory)
            .order_by(machine.c.code, t.c.sequence, t.c.id)
            .offset(offset)
            .limit(50)
        )
        .mappings()
        .all(),
    }


@router.get("/opening-balances/{ident}/allocations")
def opening_allocations(
    ident: str, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)
):
    if scope.allows("opening_correct"):
        scope.require("opening_correct")
    else:
        scope.require("read")
    find(db, "openings", scope.factory, ident)
    t = T["allocations"]
    c, r, m = T["candidates"], T["rows"], T["masters"]
    q = (
        sa.select(t, r.c.sheet, r.c.row_no, m.c.code.label("machine_code"))
        .join_from(
            t, c, (c.c.factory_id == t.c.factory_id) & (c.c.id == t.c.candidate_id)
        )
        .join(r, (r.c.factory_id == c.c.factory_id) & (r.c.id == c.c.source_row))
        .join(m, (m.c.factory_id == c.c.factory_id) & (m.c.id == c.c.machine_id))
    )
    return {
        "data": db.execute(
            q.where(t.c.factory_id == scope.factory, t.c.opening_id == ident).order_by(
                r.c.row_no, t.c.id
            )
        )
        .mappings()
        .all()
    }
