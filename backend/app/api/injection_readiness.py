"""Factory field verification, scoped evidence and immutable review receipts."""

from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import Field, field_validator
from sqlalchemy.orm import Session

from app.db import get_db
from app.schemas.injection_planning import Command, Strict
from app.services.injection_planning import importing, master_data, readiness
from app.services.injection_planning.authz import Scope, get_scope, revalidator

router = APIRouter(prefix="/readiness")
SITE_TEMPLATES = {"huaxing": ("huaxing-site-intake.xlsx", "华兴现场资料核对模板.xlsx")}
ScopeDependency = Depends(get_scope)
DbDependency = Depends(get_db)
RowKey = Annotated[str, Field(min_length=3, max_length=200)]
Keys = Annotated[list[RowKey], Field(min_length=1, max_length=100)]


class Selection(Strict):
    ids: Keys

    @field_validator("ids")
    @classmethod
    def distinct(cls, ids):
        if len(ids) != len(set(ids)):
            raise ValueError("重复选择了核对项")
        return ids


class Review(Selection, Command):
    signature: str = Field(pattern=r"^[0-9a-f]{64}$")


@router.get("")
def issues(
    domain: str = Query("", max_length=20),
    impact: str = Query("", max_length=20),
    status: Literal["", "pending", "checked"] = "",
    q: str = Query("", max_length=120),
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    scope: Scope = ScopeDependency,
    db: Session = DbDependency,
):
    return readiness.page(db, scope, domain, impact, status, q, offset, limit)


@router.post("/recheck")
def recheck(
    body: Selection, scope: Scope = ScopeDependency, db: Session = DbDependency
):
    return readiness.selected(db, scope, body.ids)


@router.post("/reviews")
def review(
    body: Review,
    request: Request,
    scope: Scope = ScopeDependency,
    db: Session = DbDependency,
):
    readiness.permissions(scope)
    return readiness.log_review(db, scope, body, revalidator(request, db))


@router.get("/evidence")
def evidence(key: RowKey, scope: Scope = ScopeDependency, db: Session = DbDependency):
    row = readiness.selected(db, scope, [key])["items"][0]
    source = row["source"]
    data = {"item": row}
    if source["kind"] == "imports" and source.get("row"):
        data["rows"] = importing.rows_page(
            db, scope, source["batch"], "", "", 0, 1, row_id=source["row"]
        )
    elif source["kind"] == "master" and source.get("id"):
        versions = master_data.history(db, scope, source["type"], source["id"], 0, 10)
        data["versions"] = [
            {
                k: v[k]
                for k in ("version", "status", "effective_from", "effective_until")
            }
            for v in versions
        ]
    return data


@router.get("/template")
def template(scope: Scope = ScopeDependency):
    readiness.permissions(scope)
    if scope.factory not in SITE_TEMPLATES:
        raise HTTPException(404, "本厂暂无已核实的现场资料模板")
    asset, filename = SITE_TEMPLATES[scope.factory]
    path = Path(__file__).resolve().parents[1] / "assets" / "injection" / asset
    return FileResponse(
        path,
        filename=filename,
        headers={"Cache-Control": "private, no-store"},
    )
