"""Authenticated, local opt-in pilot. No legacy scheduling permissions or endpoints."""

import json
from collections import Counter
from contextlib import contextmanager
from datetime import date
from typing import Annotated
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from openpyxl.utils.exceptions import InvalidFileException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.injection_center import Change, Draft, Master
from app.services.auth import AuthContext, ensure_factory_scope, get_current_user
from app.services.injection_center import excel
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

router = APIRouter(prefix="/api/injection-center/{factory}", tags=["注塑排产"])


def actor(
    factory: str,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[AuthContext, Depends(get_current_user)],
):
    require(factory in PLANTS, "此厂区没有注塑部", 403)
    ensure_factory_scope(db, user, factory)
    response.headers["Cache-Control"] = "private, no-store"
    return user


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
    user: Annotated[AuthContext, Depends(actor)],
    db: Annotated[Session, Depends(get_db)],
):
    return {
        "version": db.scalar(select(Draft.version).where(Draft.factory == factory)) or 0
    }


@router.get("/board")
def board(
    factory: str,
    user: Annotated[AuthContext, Depends(actor)],
    db: Annotated[Session, Depends(get_db)],
):
    return {
        **svc.board(db, factory),
        "shift": last_shift(current()),
        "labels": excel.LABELS,
        "actor": user.id,
        "factory": factory,
    }


@router.get("/floor")
def floor(
    factory: str,
    user: Annotated[AuthContext, Depends(actor)],
    db: Annotated[Session, Depends(get_db)],
):
    return svc.board(db, factory, True)


@router.get("/history/{line}")
def history(
    factory: str,
    line: str,
    user: Annotated[AuthContext, Depends(actor)],
    db: Annotated[Session, Depends(get_db)],
):
    _, data = svc.read(db, factory)
    require(line in data["orders"], "无此明细", 404)
    logs = [
        {
            "kind": e.kind,
            "actor": e.actor,
            "stamp": e.stamp,
            "version": e.version,
            "details": e.details,
        }
        for e in db.scalars(
            select(Change)
            .where(Change.factory == factory)
            .order_by(Change.version.desc())
        )
        if line in e.details.get("ids", [])
    ]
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
    user: Annotated[AuthContext, Depends(actor)],
    db: Annotated[Session, Depends(get_db)],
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


@router.post("/simulate")
def simulate(
    factory: str,
    p: dict,
    user: Annotated[AuthContext, Depends(actor)],
    db: Annotated[Session, Depends(get_db)],
):
    with validate():
        v, data = svc.read(db, factory)
        require(v == p["version"], svc.CONFLICT, 409)
        _, totals = svc.journal(db, data)
        return trial(
            data,
            totals,
            svc.base_time(data),
            p["ids"],
            p.get("machine", ""),
            p.get("before", ""),
        )


@router.post("/progress-preview")
def progress_preview(
    factory: str,
    p: dict,
    user: Annotated[AuthContext, Depends(actor)],
    db: Annotated[Session, Depends(get_db)],
):
    with validate():
        return svc.preview_progress(db, factory, p)


@router.post("/actions")
def actions(
    factory: str,
    p: dict,
    user: Annotated[AuthContext, Depends(actor)],
    db: Annotated[Session, Depends(get_db)],
):
    with validate():
        require(p["kind"] != "import", "请从导入入口上传原件")
        return svc.execute(db, factory, user, p)


@router.post("/import")
def intake(
    factory: str,
    file: Annotated[UploadFile, File()],
    options: Annotated[str, Form()],
    user: Annotated[AuthContext, Depends(actor)],
    db: Annotated[Session, Depends(get_db)],
):
    with validate():
        p = json.loads(options)
        raw = file.file.read(8_000_001)
        require(
            len(raw) <= 8_000_000 and file.filename.lower().endswith(".xlsx"),
            "仅支持 8 MB 以内的 xlsx",
        )
        if p.get("confirm"):
            return svc.execute(db, factory, user, {**p, "kind": "import"}, raw)
        v, data = svc.read(db, factory)
        require(p["version"] == v, svc.CONFLICT, 409)
        if p.get("type") == "standard":
            return excel.preview_standard(data, raw, factory, v)
        return excel.preview_warehouse(db, factory, data, raw)


@router.post("/export")
def export(
    factory: str,
    p: dict,
    user: Annotated[AuthContext, Depends(actor)],
    db: Annotated[Session, Depends(get_db)],
):
    with validate():
        v, data = svc.read(db, factory)
        require(v == p["version"], svc.CONFLICT, 409)
        shots, totals = svc.journal(db, data)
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
        return Response(
            binary, media_type=excel.MIME, headers={"Cache-Control": "no-store"}
        )
