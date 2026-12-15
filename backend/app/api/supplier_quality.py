"""Same-origin Supplier Quality workspace, authenticated by the group session."""
import hashlib
import json
import re
import sqlite3
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.qc_inspection import _ensure_permission
from app.core.time import business_today
from app.db import get_db
from app.models.auth import AuthSession
from app.services.auth import AuthContext, can, get_current_user, has_permission_in_scope, parse_time
from app.services.identity_catalog import FACTORIES
from app.services.iqc import business, intake
from app.services.iqc.repository import Repository
from app.services.iqc.mobile_read import Mobile
from app.services.iqc.storage import archive

router = APIRouter(prefix="/api/supplier-quality", tags=["supplier-quality"])
ROOT = Path(intake.__file__).parent
HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
           "Referrer-Policy": "no-referrer", "Content-Security-Policy": "frame-ancestors 'self'; object-src 'none'"}
ASSETS = {view: {p.relative_to(ROOT / view).as_posix() for p in (ROOT / view).rglob("*")
                 if p.is_file() and p.suffix in {".html", ".css", ".js", ".json"}}
          for view in ("web", "mobile")}
KEY = intake.KEY
MEDIA = re.compile(rf"media/({KEY})/({KEY})(/thumb)?")
MOBILE_WRITE = ("order_write", "result_write")


def require(db, user, permission, factory):
    code = "qc_inspection:" + permission
    _ensure_permission(db, user, code, factory)
    if not can(user, code, factory, "qc"):
        raise HTTPException(403, "该厂区没有有效操作权限")


def context(factory_id: str, request: Request, db: Session = Depends(get_db),
            user: AuthContext = Depends(get_current_user)):
    factory = factory_id
    if factory not in FACTORIES:
        raise HTTPException(422, "厂区标识无效")
    require(db, user, "read", factory)
    session = db.get(AuthSession, request.state.auth_session_id)
    space = hashlib.sha256(f"{user.id}:{factory}".encode()).hexdigest()[:32]
    actor = hashlib.sha256(f"{space}:{session.id}:{user.authorization_version}".encode()).hexdigest()[:32]
    return {"factory": factory, "user": user, "actor": actor, "space": space,
            "expires": int(parse_time(session.expires_at).timestamp())}


def check_archive(factory):
    try:
        with archive(factory):
            pass
    except business.Problem as exc:
        raise HTTPException(exc.status, str(exc)) from None
    except (OSError, sqlite3.Error):
        raise HTTPException(503, "供应商档案存储不可用") from None


@router.get("/{factory_id}/entry")
def entry(ctx=Depends(context)):
    check_archive(ctx["factory"])
    return JSONResponse({"base": f"/api/supplier-quality/{ctx['factory']}/{ctx['actor']}/"}, headers=HEADERS)


@router.get("/mobile-factories")
def mobile_factories(user: AuthContext = Depends(get_current_user)):
    # Use the same scope and canonical decisions as require(), without opening
    # six business archives or recording denied attempts when listing choices.
    codes = tuple("qc_inspection:" + p for p in ("read", *MOBILE_WRITE))
    factories = [factory for factory in FACTORIES if all(
        has_permission_in_scope(user, code, factory, "qc") and can(user, code, factory, "qc")
        for code in codes
    )]
    return JSONResponse({"factories": factories}, headers=HEADERS)


def web_read(repo, path):
    if path == "overview":
        return repo.overview()
    if path == "suppliers":
        return repo.suppliers()
    if path == "search":
        return repo.search()
    if path == "issues":
        return repo.records("issues")
    if match := re.fullmatch(r"suppliers/([1-9]\d{0,17})", path):
        return repo.supplier(int(match[1]))
    if match := re.fullmatch(rf"(issues|arrivals)/({KEY})", path):
        return repo.detail(match[2], arrival=match[1] == "arrivals")
    if match := re.fullmatch(rf"evaluations/({KEY})/(rating|performance|assessment)", path):
        return repo.detail(match[1], match[2])
    if match := MEDIA.fullmatch(path):
        mime, content = repo.media(match[1], match[2], bool(match[3]))
        return Response(content, media_type=mime, headers=HEADERS)
    raise HTTPException(404)


def mobile_read(db, folder, actor, path):
    if path == "suppliers":
        return [dict(row) for row in db.execute("""SELECT s.id,s.name,s.scope,MAX(a.used) AS used
            FROM suppliers s JOIN supplier_arrivals a ON a.supplier_id=s.id GROUP BY s.id ORDER BY used DESC""")]
    if path == "drafts":
        return [{"draft": json.loads(body), "rev": rev} for body, rev in db.execute("""
            SELECT d.body,d.rev FROM drafts d JOIN owners o ON d.id=o.id
            WHERE o.actor=? AND d.body IS NOT NULL""", (actor,))]
    if path in ("archive", "records"):
        sql = """SELECT r.body,r.rev,a.supplier_id,o.actor FROM records r
            JOIN supplier_arrivals a ON a.record_id=r.id JOIN owners o ON r.id=o.id"""
        own = path == "records"
        rows = db.execute(sql + (" WHERE o.actor=?" if own else "") + " ORDER BY r.updated DESC",
                          (actor,) if own else ())
        return [{"record": json.loads(body), "rev": rev, "supplierId": sid, "editable": owner == actor}
                for body, rev, sid, owner in rows]
    if match := MEDIA.fullmatch(path):
        row = db.execute("""SELECT digest,mime FROM media m JOIN owners o ON o.id=m.record_id
            WHERE o.actor=? AND m.record_id=? AND m.id=?""", (actor, match[1], match[2])).fetchone()
        if row:
            return FileResponse(folder / (row[0] + (".thumb" if match[3] else ".hd")),
                                media_type="image/jpeg" if match[3] else row[1], headers=HEADERS)
        repo = Repository(db, [FACTORIES[folder.name]], {}, folder)
        mime, content = repo.media(match[1], match[2], bool(match[3]))
        return Response(content, media_type=mime, headers=HEADERS)
    raise HTTPException(404)


def business_request(ctx, view, path, params, method, headers, raw):
    try:
        with archive(ctx["factory"]) as (db, folder):
            factory = FACTORIES[ctx["factory"]]
            if method == "GET":
                db.execute("BEGIN")
                if view == "web":
                    repo = Repository(db, [factory], params, folder, directory_query=path == "suppliers")
                    result = web_read(repo, path)
                elif path.startswith("v2/"):
                    result = Mobile(db, folder, ctx["user"].id, ctx["actor"], params).read(path[3:])
                else:
                    result = mobile_read(db, folder, ctx["user"].id, path)
            else:
                service = intake.Intake(folder, headers, ctx["user"].id, ctx["factory"])
                if method == "DELETE":
                    if view != "mobile" or not (match := re.fullmatch(rf"drafts/({KEY})", path)):
                        raise HTTPException(405)
                    result = service.discard_draft(db, match[1])
                elif match := re.fullmatch(rf"media/({KEY})/({KEY})", path):
                    result = service.upload(db, match[1], match[2], raw)
                elif match := re.fullmatch(rf"(drafts|records)/({KEY})", path):
                    save = service.save_draft if match[1] == "drafts" else service.save_record
                    result = save(db, match[2], json.loads(raw))
                else:
                    raise HTTPException(404)
            return result if isinstance(result, Response) else JSONResponse(result, headers=HEADERS)
    except business.Problem as exc:
        return JSONResponse({"error": str(exc)}, status_code=exc.status, headers=HEADERS)
    except intake.Problem as exc:
        return JSONResponse({"error": exc.message, **exc.details}, status_code=exc.status, headers=HEADERS)
    except (TypeError, KeyError, ValueError, AttributeError, IndexError):
        raise HTTPException(400, "数据格式无效") from None
    except (OSError, sqlite3.Error):
        raise HTTPException(503, "供应商档案存储不可用") from None


@router.api_route("/{factory_id}/{actor}/{view}/{path:path}", methods=["GET", "PUT", "DELETE"])
async def workspace(actor: str, view: Literal["mobile", "web"], path: str, request: Request,
                    ctx=Depends(context), db: Session = Depends(get_db)):
    if actor != ctx["actor"]:
        raise HTTPException(403, "账号或权限已改变，请重新打开模块")
    factory = ctx["factory"]
    if view == "mobile":
        for permission in MOBILE_WRITE:
            require(db, ctx["user"], permission, factory)
    if not path.startswith("api/"):
        if request.method == "DELETE":
            raise HTTPException(405)
        name = path or "index.html"
        if request.method != "GET" or name not in ASSETS[view]:
            raise HTTPException(404)
        return FileResponse(ROOT / view / name, headers=HEADERS)
    path = path[4:]
    if request.method == "DELETE" and (view != "mobile" or not re.fullmatch(rf"drafts/{KEY}", path)):
        raise HTTPException(405)
    if path == "session" and request.method == "GET":
        await run_in_threadpool(check_archive, factory)
        return JSONResponse({"workspace": ctx["space"], "factory": FACTORIES[factory],
                             "factories": [FACTORIES[factory]], "expires": ctx["expires"],
                             "environment": "live", "defaultMonth": business_today()[:7]},
                            headers=HEADERS)
    params = request.query_params
    if any(len(params.getlist(key)) != 1 for key in params):
        raise HTTPException(400, "查询参数重复")
    scopes = [v for v in (request.headers.get("X-IQC-Workspace"), params.get("space")) if v is not None]
    if not scopes or any(v != ctx["space"] for v in scopes):
        raise HTTPException(403, "厂区或账号已切换")
    if any(k in params for k in ("factoryId", "factory_id")) or params.get("factory", FACTORIES[factory]) != FACTORIES[factory]:
        raise HTTPException(403, "厂区不匹配")
    if path == "report-permission" and request.method == "GET":
        try:
            require(db, ctx["user"], "report_export", factory)
        except HTTPException as exc:
            if exc.status_code != 403:
                raise
            return JSONResponse({"error": "本厂未授权报告导出", "code": "export_denied"}, status_code=403, headers=HEADERS)
        return JSONResponse({"allowed": True}, headers=HEADERS)
    raw = bytearray()
    if request.method in ("PUT", "DELETE"):
        if view != "mobile":
            raise HTTPException(405)
        if request.headers.get("sec-fetch-site") == "cross-site" or "X-IQC-Workspace" not in request.headers:
            raise HTTPException(403)
    if request.method == "PUT":
        limit = intake.PHOTO_BYTE_LIMIT - 1 if path.startswith("media/") else 2 * 1024 * 1024
        async for chunk in request.stream():
            if len(raw) + len(chunk) > limit:
                raise HTTPException(413, "文件超过大小限制")
            raw.extend(chunk)
        if not raw:
            raise HTTPException(400, "数据为空")
    return await run_in_threadpool(business_request, ctx, view, path, params, request.method, request.headers, raw)
