"""Factory-scoped scheduling. No legacy scheduling permissions or endpoints."""

import json
from collections import Counter
from contextlib import contextmanager
from datetime import date
from typing import Annotated
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from openpyxl.utils.exceptions import InvalidFileException
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.injection_center import Change, Draft, Master
from app.services.auth import AuthContext, add_auth_audit, get_current_user
from app.services.injection_center import (
    capacity,
    catalog,
    catalog_excel,
    changeover,
    delivery,
    excel,
    planning,
    shift_sheet,
)
from app.services.injection_center import service as svc
from app.services.injection_center.core_pull import OPTIONS, master_view
from app.services.injection_center.engine import (
    PLANTS,
    current,
    fit,
    last_shift,
    require,
    trial,
)
from app.services.injection_center.schedule_reset import CLEAR
from app.services.injection_center.access import allowed, can_view

router = APIRouter(prefix="/api/injection-center/{factory}", tags=["注塑排产"])


def check_access(factory: str, response: Response, db: Session, user: AuthContext, *, view: bool):
    require(factory in PLANTS, "此厂区没有注塑部", 403)
    check = can_view if view else allowed
    if not check(user, factory, managed=db.get_bind().dialect.name != "sqlite"):
        add_auth_audit(
            db, "permission_denied", username=user.username, user_id=user.id,
            detail=f"无注塑排产中枢权限：{factory}/production",
        )
        db.commit()
        raise HTTPException(403, "无本厂注塑排产中枢权限", headers={"Cache-Control": "private, no-store"})
    response.headers["Cache-Control"] = "private, no-store"
    return user


def viewer(
    factory: str,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthContext, Depends(get_current_user)],
):
    return check_access(factory, response, db, user, view=True)


def actor(
    factory: str,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthContext, Depends(get_current_user)],
):
    return check_access(factory, response, db, user, view=False)


def schedule_db(request: Request, primary: Annotated[Session, Depends(get_db)]):
    # Login, factory authorization and denial audits always use the main database.
    engine = getattr(request.app.state, "injection_center_engine", None)
    if engine is None:
        yield primary
        return
    with Session(engine, autoflush=False, expire_on_commit=False) as db:
        try:
            db.connection()
        except (DBAPIError, OSError) as exc:
            raise HTTPException(
                503, "本地排产库无法打开或结构不兼容，请检查 .local-dev/injection-trial.db。"
            ) from exc
        yield db


ScheduleSession = Annotated[Session, Depends(schedule_db)]


@contextmanager
def validate():
    try:
        yield
    except (
        KeyError,
        ValueError,
        AttributeError,
        IndexError,
        TypeError,
        OverflowError,
        BadZipFile,
        ParseError,
        InvalidFileException,
        StopIteration,
    ):
        raise HTTPException(422, "请核对模板、字段类型、日期及数量；本次没有写入。")


@router.get("/revision")
def revision(
    factory: str,
    user: Annotated[AuthContext, Depends(viewer)],
    db: ScheduleSession,
):
    return {
        "version": db.scalar(select(Draft.version).where(Draft.factory == factory))
        or 0,
        "catalogVersion": catalog.revision(db),
        "shift": last_shift(current()),
    }


@router.get("/board")
def board(
    factory: str,
    user: Annotated[AuthContext, Depends(viewer)],
    db: ScheduleSession,
):
    return {
        **svc.board(db, factory, actor_id=user.id),
        "labels": excel.LABELS,
        "actor": user.id,
        "factory": factory,
    }


@router.get("/floor")
def floor(
    factory: str,
    user: Annotated[AuthContext, Depends(viewer)],
    db: ScheduleSession,
):
    return svc.board(db, factory, True)


@router.get("/history/{line}")
def history(
    factory: str,
    line: str,
    user: Annotated[AuthContext, Depends(viewer)],
    db: ScheduleSession,
):
    version, data = svc.read(db, factory)
    require(line in data["orders"], "无此明细", 404)
    logs = [
        {
            "kind": e.kind,
            "actor": e.actor,
            "stamp": e.stamp,
            "version": e.version,
            "details": {
                k: v
                for k, v in e.details.items()
                if k not in {"paceRestore", "jointRestore"}
            },
        }
        for e in db.scalars(
            select(Change)
            .where(Change.factory == factory, Change.kind != CLEAR)
            .order_by(Change.version.desc())
        )
        if line in e.details.get("ids", [])
    ]
    verify_draft_revision(db, factory, version)
    return {
        "logs": logs[:100],
        "candidates": [
            {"machine": key, **fit(data, data["orders"][line], m)}
            for key, m in data["machines"].items()
        ],
    }


@router.get("/master")
def master(
    factory: str,
    q: str,
    user: Annotated[AuthContext, Depends(viewer)],
    db: ScheduleSession,
    core: str = "",
):
    require(not core or core in OPTIONS, "抽芯要求筛选值无效")
    query = (
        select(Master)
        .where(
            Master.factory == factory,
            Master.mold.contains(q.strip().upper(), autoescape=True),
        )
        .order_by(Master.mold)
    )
    results = []
    for m in db.scalars(
        query.execution_options(yield_per=250) if core else query.limit(100)
    ):
        info = master_view(m.data)
        if not core or info["coreRequirement"] == core:
            results.append(dict(mold=m.mold, **info))
            if len(results) == 100:
                break
    return results


@router.get("/catalog")
def standards(
    factory: str,
    user: Annotated[AuthContext, Depends(actor)],
    db: ScheduleSession,
    mode: str = "library",
    bill: str = "",
    q: str = "",
    offset: int = 0,
):
    require(mode in {"library", "pending"} and offset >= 0, "请选择有效的资料范围")
    epoch = catalog.revision(db)
    v, data = svc.read(db, factory)
    term = catalog.code(q)
    pending = catalog.pending(db, factory, data)
    if bill:
        ids = {r["id"] for r in data["orders"].values() if r["bill"] == bill}
        pending = [r for r in pending if ids.intersection(r["ids"])]
    if mode == "library":
        items = [{"values": r} for r in catalog.library(db, q)]
    else:
        items = [
            r
            for r in pending
            if term in r["values"]["mold"]
            or term in catalog.code(r["values"].get("name"))
        ]
    verify_preview_revision(db, factory, v, {"catalogVersion": epoch})
    return {
        "catalogVersion": epoch,
        "version": v,
        "items": items[offset : offset + 100],
        "total": len(items),
        "pending": len(pending),
        "fields": catalog.FIELDS,
        "required": catalog.REQUIRED_FIELDS,
    }


def check_catalog(db, p):
    require(
        p.get("catalogVersion", 0) == catalog.revision(db),
        "共享工模资料已更新，请刷新核对",
        409,
    )


@router.post("/simulate")
def simulate(
    factory: str,
    p: dict,
    user: Annotated[AuthContext, Depends(actor)],
    db: ScheduleSession,
):
    with validate():
        v, data = svc.read(db, factory)
        require(v == p["version"], svc.CONFLICT, 409)
        check_catalog(db, p)
        data, _, totals, _ = svc.planning_state(db, factory, data)
        # Check immediately after loading the ledger, before a newer report
        # can make the old proposal appear to violate production rules.
        verify_preview_revision(db, factory, v, p)
        if p.get("recommendFor"):
            return planning.recommend(
                data, totals, svc.base_time(data), p.get("moves", []), p["recommendFor"]
            )
        return trial(
            data,
            totals,
            svc.base_time(data),
            p["ids"],
            p.get("machine", ""),
            p.get("before", ""),
            p.get("moves", []),
            suggestions=p.get("suggestions", True),
        )


def verify_draft_revision(db, factory, version):
    latest = db.scalar(select(Draft.version).where(Draft.factory == factory)) or 0
    require(latest == version, svc.CONFLICT, 409)


def verify_preview_revision(db, factory, version, p):
    verify_draft_revision(db, factory, version)
    check_catalog(db, p)


@router.post("/capacity-preview")
def capacity_preview(
    factory: str,
    p: dict,
    user: Annotated[AuthContext, Depends(actor)],
    db: ScheduleSession,
):
    with validate():
        v, data = svc.read(db, factory)
        require(v == p["version"], svc.CONFLICT, 409)
        check_catalog(db, p)
        actual, shots, _, pub = svc.planning_state(db, factory, data)
        shift = last_shift(actual["_asOf"])
        result = capacity.report(db, factory, actual, shots, pub, shift)
        verify_preview_revision(db, factory, v, p)
        require(shift == last_shift(svc.current()), "已换班，请刷新产能对照", 409)
        return result


@router.post("/tool-preview")
def tool_preview(
    factory: str,
    p: dict,
    user: Annotated[AuthContext, Depends(actor)],
    db: ScheduleSession,
):
    with validate():
        result = svc.tool_preview(db, factory, user.id, p)
        verify_preview_revision(db, factory, p["version"], p)
        return result


@router.post("/joint-preview")
def joint_preview(
    factory: str,
    p: dict,
    user: Annotated[AuthContext, Depends(actor)],
    db: ScheduleSession,
):
    with validate():
        check_catalog(db, p)
        result = svc.joint_preview(db, factory, user.id, p)
        verify_preview_revision(db, factory, p["version"], p)
        return result


@router.post("/delivery-preview")
def delivery_preview(
    factory: str,
    p: dict,
    user: Annotated[AuthContext, Depends(actor)],
    db: ScheduleSession,
):
    with validate():
        v, data = svc.read(db, factory)
        require(v == p["version"], svc.CONFLICT, 409)
        check_catalog(db, p)
        data, _, totals, _ = svc.planning_state(db, factory, data)
        result = delivery.compare(
            data, totals, svc.base_time(data), p["ids"], p.get("moves", [])
        )
        verify_preview_revision(db, factory, v, p)
        return result


@router.post("/changeover-preview")
def changeover_preview(
    factory: str,
    p: dict,
    user: Annotated[AuthContext, Depends(actor)],
    db: ScheduleSession,
):
    with validate():
        v, data = svc.read(db, factory)
        require(v == p["version"], svc.CONFLICT, 409)
        check_catalog(db, p)
        data, _, totals, _ = svc.planning_state(db, factory, data)
        result = changeover.suggest(
            data, totals, svc.base_time(data), p.get("ids"), p.get("moves", [])
        )
        verify_preview_revision(db, factory, v, p)
        return result


@router.post("/progress-preview")
def progress_preview(
    factory: str,
    p: dict,
    user: Annotated[AuthContext, Depends(actor)],
    db: ScheduleSession,
):
    with validate():
        check_catalog(db, p)
        result = svc.preview_progress(db, factory, p)
        verify_preview_revision(db, factory, p["version"], p)
        return result


@router.post("/actions")
def actions(
    factory: str,
    p: dict,
    user: Annotated[AuthContext, Depends(actor)],
    db: ScheduleSession,
):
    with validate():
        require(
            p["kind"] != "import" and p.get("type") != "shift", "请从导入入口上传原件"
        )
        return svc.execute(db, factory, user, p)


@router.post("/import")
def intake(
    factory: str,
    file: Annotated[UploadFile, File()],
    options: Annotated[str, Form()],
    user: Annotated[AuthContext, Depends(actor)],
    db: ScheduleSession,
):
    with validate():
        p = json.loads(options)
        raw = file.file.read(8_000_001)
        require(
            len(raw) <= 8_000_000 and file.filename.lower().endswith(".xlsx"),
            "仅支持 8 MB 以内的 xlsx",
        )
        if p.get("type") == "shift" and p.get("confirm"):
            return svc.execute(db, factory, user, {**p, "kind": "progress"}, raw)
        if p.get("confirm"):
            return svc.execute(db, factory, user, {**p, "kind": "import"}, raw)
        v, data = svc.read(db, factory)
        require(p["version"] == v, svc.CONFLICT, 409)
        check_catalog(db, p)
        if p.get("type") == "shift":
            actual, shots, _, _ = svc.planning_state(db, factory, data)
            result = svc.review_shift_sheet(db, factory, actual, shots, raw, user.id)
            verify_preview_revision(db, factory, v, p)
            return result
        if p.get("type") in catalog_excel.HEADS:
            result = catalog_excel.preview(db, factory, data, raw, p["type"])
            verify_preview_revision(db, factory, v, p)
            if p.get("corrections"):
                return Response(
                    catalog_excel.corrections(p["type"], factory, result["rows"]),
                    media_type=excel.MIME,
                    headers={"Cache-Control": "no-store"},
                )
            return result
        require(p.get("type") in {"warehouse", "standard"}, "请选择正确的工作簿类型")
        if p.get("type") == "standard":
            result = excel.preview_standard(data, raw, factory, v)
            verify_preview_revision(db, factory, v, p)
            return result
        result = svc.warehouse_preview(db, factory, data, raw)
        verify_preview_revision(db, factory, v, p)
        return result


@router.post("/export")
def export(
    factory: str,
    p: dict,
    user: Annotated[AuthContext, Depends(actor)],
    db: ScheduleSession,
):
    with validate():
        v, data = svc.read(db, factory)
        require(v == p["version"], svc.CONFLICT, 409)
        check_catalog(db, p)
        if p.get("template"):
            kind = p["template"]
            if kind == "shift":
                actual, shots, _, _ = svc.planning_state(db, factory, data)
                rows = svc.select_rows(actual, p["ids"])
                binary = shift_sheet.workbook(
                    factory, actual, rows, shots, p["day"], p["crew"]
                )
                verify_preview_revision(db, factory, v, p)
                return Response(
                    binary, media_type=excel.MIME, headers={"Cache-Control": "no-store"}
                )
            if kind == "machines":
                items = [
                    {"values": catalog_excel.machine_record(m)}
                    for m in data["machines"].values()
                ]
            elif p.get("scope") == "missing":
                ids = p.get("ids")
                if ids is not None:
                    svc.select_rows(data, ids)
                items = catalog.pending(db, factory, data)
                if ids is not None:
                    chosen = set(ids)
                    items = [r for r in items if chosen.intersection(r["ids"])]
                require(items, "当前没有待补工模")
            elif p.get("scope") == "all":
                items = [{"values": r} for r in catalog.library(db)]
            else:
                items = []
            binary = catalog_excel.workbook(kind, factory, items)
            verify_preview_revision(db, factory, v, p)
            return Response(
                binary,
                media_type=excel.MIME,
                headers={"Cache-Control": "no-store"},
            )
        data, shots, totals, _ = svc.planning_state(db, factory, data)
        at = svc.base_time(data)
        if p.get("standard"):
            binary = excel.export_standard(
                factory, v, data, shots, totals, at, svc.receipts(db, factory)
            )
        else:
            start = date.fromisoformat(p["start"]).isoformat()
            end = date.fromisoformat(p["end"]).isoformat()
            require(start <= end, "日期范围无效")
            period = Counter()
            for x in shots:
                if start <= x.day <= end:
                    period[x.line, x.shift] += x.qty
            binary = excel.customized(
                data,
                totals,
                period,
                at,
                p["ids"],
                p["fields"],
                PLANTS[factory] + " · " + start + " 至 " + end,
            )
        verify_preview_revision(db, factory, v, p)
        return Response(
            binary, media_type=excel.MIME, headers={"Cache-Control": "no-store"}
        )
