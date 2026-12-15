"""Role-scoped phone grants backed by the issuing Nexus session."""
import asyncio
import base64
import hashlib
import io
import json
import re
import secrets
import socket
import sqlite3
import time
from contextlib import contextmanager
from errno import EADDRINUSE
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db import get_db
from app.models.auth import AuthSession
from app.services.auth import get_current_user, authenticated_session_user
from app.api.qc_inspection import _ensure_permission
from app.api.qc_department import COMPANIES, ASSETS, NO_CACHE, inspection_sheet_request, upstream
from app.services import qc_inspection_sheet

router = APIRouter(prefix="/api/qc-mobile", tags=["qc-mobile"])
COOKIE = "qc_mobile_session"
TTL = 8 * 60 * 60
TOKEN = re.compile(r"^[A-Za-z0-9_-]{43}$")
HEADERS = {**NO_CACHE, "Referrer-Policy": "no-referrer"}
SHARED_ASSETS = frozenset({"button-motion.css", "qc-photo-shapes.js", "qc-photo-annotation.js", "qc-photo-text.css", "qc-glass-guide.js", "qc-glass-guide.css", "qc-layer-back.js", "photo-swipe.js"})
MOBILE_ASSETS = frozenset({"index.html", "app.js", "app.css", "icon.svg", "remote.js", "photo-gallery.js", "inspector.js"}) | SHARED_ASSETS
MOBILE_READY = {"service": "qc-mobile", "ready": True}
DNS_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"


def production():
    return settings.qc_mobile_require_https or settings.app_env.strip().lower() in {"production", "prod"}


def configured_origin():
    origin = settings.qc_mobile_public_origin.strip().rstrip("/")
    if not origin and not production() and settings.qc_mobile_lan_interface:
        if settings._qc_mobile_lan_bind_errno == EADDRINUSE:
            raise HTTPException(503, "手机入口端口被占用，请释放端口后重新扫码")
        if settings._qc_mobile_lan_bind_errno is not None:
            raise HTTPException(503, "手机入口无法启动，请检查监听端口")
        raise HTTPException(503, "手机入口正在等待 Wi-Fi，请在电脑连上 Wi-Fi 后重新生成二维码")
    try:
        parsed = urlsplit(origin)
        port = parsed.port
    except ValueError as exc:
        raise HTTPException(503, "移动验货访问地址配置不正确") from exc
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.path
            or any(sign in origin for sign in "?#") or parsed.username is not None or port == 0):
        raise HTTPException(503, "移动验货访问地址尚未配置或不正确")
    if production():
        host = parsed.hostname
        try:
            address = ip_address(host)
        except ValueError:
            valid_host = (len(host) <= 253 and re.fullmatch(rf"(?:{DNS_LABEL}\.)+{DNS_LABEL}", host)
                          and not host.rsplit(".", 1)[1].isdigit() and not host.endswith((".local", ".localhost")))
        else:
            valid_host = address.version == 4 and address.is_global and not address.is_multicast and not address.is_reserved
        if parsed.scheme != "https" or port not in (None, 443) or not valid_host:
            raise HTTPException(503, "正式移动验货需要配置 HTTPS 域名或固定公网 IPv4，请联系管理员")
        origin = f"https://{host}"
    return origin, parsed


def production_request_origin(request):
    origin, parsed = configured_origin()
    # The outer gateway terminates TLS. Match its preserved Host to the
    # configured authority, without trusting client-supplied forwarding headers.
    if request.headers.get("host", "").lower() not in {parsed.hostname, f"{parsed.hostname}:443"}:
        raise HTTPException(503, "请从公司正式 HTTPS 地址打开验货台并重新扫码")
    return origin


def ready_assets():
    if not all(mobile_asset_path(name).is_file() for name in MOBILE_ASSETS):
        raise HTTPException(503, "移动验货页面资源不完整，请联系管理员")


async def production_dependencies_ready(factory=None):
    ready_assets()
    required = {COMPANIES[factory]} if factory else set(COMPANIES.values())
    try:
        # /api/health is public on the private sidecar and cannot detect
        # mismatched gateway credentials. Companies is protected and read-only.
        result = await asyncio.wait_for(upstream("GET", "api/companies", [], b""), timeout=2)
        if result.status_code == 200:
            companies = result.json().get("companies")
            if isinstance(companies, list):
                available = {item["id"] for item in companies if isinstance(item, dict) and isinstance(item.get("id"), str)}
                if required <= available:
                    return
    except (HTTPException, TimeoutError, ValueError, AttributeError):
        pass
    raise HTTPException(503, "QC 验货服务暂时不可用，请稍后重试")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


@contextmanager
def store():
    folder = Path(settings.qc_department_data_dir) / "_mobile"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "pairings.sqlite3"
    with sqlite3.connect(path, timeout=10) as conn:
        path.chmod(0o600)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("CREATE TABLE IF NOT EXISTS grants (id TEXT PRIMARY KEY, ticket_hash TEXT UNIQUE, session_hash TEXT UNIQUE, parent_session TEXT NOT NULL, actor TEXT NOT NULL, auth_version INTEGER NOT NULL, factory TEXT NOT NULL, ticket_expires REAL NOT NULL, session_expires REAL NOT NULL DEFAULT 0, claimed INTEGER NOT NULL DEFAULT 0)")
        conn.execute("""CREATE TABLE IF NOT EXISTS pairing_roles (
            grant_id TEXT PRIMARY KEY REFERENCES grants(id) ON DELETE CASCADE,
            mode TEXT NOT NULL, revoked INTEGER NOT NULL DEFAULT 0)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS inspector_devices (
            session_hash TEXT PRIMARY KEY, grant_id TEXT NOT NULL REFERENCES grants(id) ON DELETE CASCADE,
            expires REAL NOT NULL)""")
        conn.execute("DELETE FROM grants WHERE ticket_expires < ? AND session_expires < ?", (time.time(), time.time()))
        conn.commit()
        yield conn


async def body(request, limit=4096):
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "不接受跨站写入")
    origin = request.headers.get("origin")
    expected = production_request_origin(request) if production() else str(request.base_url).rstrip("/")
    if origin and origin != expected:
        raise HTTPException(403, "请求来源不匹配")
    if request.headers.get("content-type", "").split(";")[0].lower() != "application/json":
        raise HTTPException(415, "请使用 JSON 提交")
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > limit:
            raise HTTPException(413, "提交内容过大")
    request._body = bytes(raw)
    try:
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError()
        return result
    except (ValueError, UnicodeError):
        raise HTTPException(400, "无效 JSON") from None


async def pairing_body(request: Request):
    return await body(request)


def ensure_pairing_access(db, user, factory):
    _ensure_permission(db, user, "qc_inspection:read", factory)
    _ensure_permission(db, user, "qc_inspection:result_write", factory)


def validate(grant, db, request):
    parent = db.get(AuthSession, grant["parent_session"])
    user = authenticated_session_user(db, parent, method=request.method, path=request.url.path)
    if user.id != grant["actor"] or user.authorization_version != grant["auth_version"]:
        raise HTTPException(401, "账号权限已变化，请重新扫码")
    ensure_pairing_access(db, user, grant["factory"])
    return user


def phone(request: Request, db: Session = Depends(get_db)):
    token = request.cookies.get(COOKIE, "")
    if not TOKEN.fullmatch(token):
        raise HTTPException(401, "请从验货台重新扫码")
    with store() as conn:
        grant = conn.execute("SELECT * FROM grants WHERE session_hash=? AND session_expires>?", (digest(token), time.time())).fetchone()
        if grant:
            grant = {**dict(grant), "mode": "clerk"}
        else:
            device = conn.execute("""SELECT g.*, d.expires AS device_expires FROM inspector_devices d
                JOIN grants g ON g.id=d.grant_id WHERE d.session_hash=? AND d.expires>?""",
                (digest(token), time.time())).fetchone()
            if device:
                grant = {**dict(device), "mode": "inspector", "session_expires": device["device_expires"]}
    if not grant:
        raise HTTPException(401, "移动验货已过期，请重新扫码")
    return dict(grant), validate(grant, db, request)


async def check_lan_entry(parsed, port):
    """Check only the dedicated HTTP listener on a locally assigned private IP."""
    host = parsed.hostname
    if host == "localhost" or host.endswith(".localhost"):
        raise HTTPException(503, "手机不能访问电脑的本机地址，请配置当前局域网地址")
    try:
        address = ip_address(host)
    except ValueError:
        # Named addresses are not the optional local-listener configuration.
        return
    if address.is_loopback or address.is_unspecified:
        raise HTTPException(503, "手机不能访问电脑的本机地址，请配置当前局域网地址")
    if parsed.scheme != "http" or not address.is_private:
        return
    family = socket.AF_INET6 if address.version == 6 else socket.AF_INET
    try:
        with socket.socket(family) as probe:
            probe.bind((host, 0))
    except OSError as exc:
        if settings.qc_department_managed and settings.qc_mobile_lan_interface:
            raise HTTPException(503, "电脑正在切换 Wi-Fi，请稍后重新生成二维码") from exc
        raise HTTPException(503, "移动验货地址已不在这台电脑上，请更新 Wi-Fi 地址后重启") from exc
    authority = f"[{address}]" if address.version == 6 else str(address)
    try:
        async with httpx.AsyncClient(timeout=1.5, trust_env=False, follow_redirects=False) as client:
            response = await client.get(f"http://{authority}:{port or 80}/api/qc-mobile/ready")
            response.raise_for_status()
            if response.json() == MOBILE_READY:
                return
    except (httpx.HTTPError, ValueError):
        pass
    raise HTTPException(503, "手机专用服务未就绪，请确认移动验货服务已启动")


async def pairing_origin(factory):
    if production():
        origin, _ = configured_origin()
        await production_dependencies_ready(factory)
        return origin

    following_wifi = settings.qc_department_managed and settings.qc_mobile_lan_interface
    deadline = time.monotonic() + 3
    while True:
        try:
            origin, parsed = configured_origin()
            await check_lan_entry(parsed, parsed.port)
            if following_wifi and origin != settings.qc_mobile_public_origin:
                raise HTTPException(503, "电脑正在切换 Wi-Fi，请稍后重新生成二维码")
            return origin
        except HTTPException:
            if not following_wifi or time.monotonic() >= deadline:
                raise
            await asyncio.sleep(0.25)


@router.post("/pairings")
async def create_pairing(request: Request, db: Session = Depends(get_db), user=Depends(get_current_user)):
    data = await body(request)
    mode = data.get("mode", "clerk")
    if set(data) - {"factory","mode"} or not isinstance(data.get("factory"),str) or data["factory"] not in COMPANIES or mode not in ("inspector","clerk"):
        raise HTTPException(422, "请选择有效厂区")
    factory = data["factory"]
    ensure_pairing_access(db, user, factory)
    origin = await pairing_origin(factory)
    # Re-read the desktop session and authorization after waiting for the network.
    db.expire_all()
    user = get_current_user(request, db)
    ensure_pairing_access(db, user, factory)
    import qrcode
    token, pairing_id = secrets.token_urlsafe(32), secrets.token_hex(16)
    expires = time.time() + (3600 if mode == "inspector" else 300)
    with store() as conn:
        conn.execute("BEGIN IMMEDIATE")
        # Retiring a QR must not terminate previously claimed devices.
        conn.execute("""UPDATE pairing_roles SET revoked=1 WHERE mode=? AND grant_id IN
            (SELECT id FROM grants WHERE parent_session=? AND factory=?)""",
            (mode, request.state.auth_session_id, factory))
        if mode == "clerk":
            conn.execute("""DELETE FROM grants WHERE parent_session=? AND factory=? AND claimed=0
                AND NOT EXISTS (SELECT 1 FROM pairing_roles WHERE grant_id=grants.id)""",
                (request.state.auth_session_id, factory))
        conn.execute("INSERT INTO grants(id,ticket_hash,parent_session,actor,auth_version,factory,ticket_expires) VALUES(?,?,?,?,?,?,?)", (pairing_id, digest(token), request.state.auth_session_id, user.id, user.authorization_version, factory, expires))
        conn.execute("INSERT INTO pairing_roles(grant_id,mode) VALUES(?,?)",(pairing_id,mode))
    url = origin + "/api/qc-mobile/app/#pair=" + token
    output = io.BytesIO()
    qrcode.make(url).save(output, format="PNG")
    return JSONResponse({"id": pairing_id, "url": url, "qr": "data:image/png;base64," + base64.b64encode(output.getvalue()).decode(), "expiresAt": expires, "factory": factory, "actor": user.display_name or user.username, "mode": mode, "maxClaims": 10 if mode=="inspector" else 1, "claimCount": 0, "revoked": False}, headers=HEADERS)


@router.get("/pairings/{identifier}/status")
@router.post("/pairings/{identifier}/revoke")
async def manage_pairing(identifier: str, request: Request, db: Session = Depends(get_db), user=Depends(get_current_user)):
    if request.method == "POST":
        await body(request)
    with store() as conn:
        row = conn.execute("""SELECT g.*,r.mode,r.revoked FROM grants g JOIN pairing_roles r ON r.grant_id=g.id
            WHERE g.id=? AND g.parent_session=? AND g.actor=?""",
            (identifier,request.state.auth_session_id,user.id)).fetchone()
        if not row:
            raise HTTPException(404,"未找到此二维码，请换码")
        if request.method == "POST":
            # The issuer can still retire a stale code with write permission.
            _ensure_permission(db, user, "qc_inspection:result_write", row["factory"])
        else:
            ensure_pairing_access(db, user, row["factory"])
            if user.authorization_version != row["auth_version"]:
                raise HTTPException(409, "账号权限已变化，请换码")
        revoked = bool(row["revoked"]) or request.method=="POST"
        if request.method=="POST":
            conn.execute("UPDATE pairing_roles SET revoked=1 WHERE grant_id=?", (identifier,))
        return JSONResponse({"claimCount":row["claimed"], "revoked":revoked}, headers=HEADERS)


@router.get("/health")
async def production_health(request: Request):
    if not production():
        raise HTTPException(404, "仅用于正式 HTTPS 入口检查")
    try:
        production_request_origin(request)
        await production_dependencies_ready()
    except HTTPException as exc:
        return JSONResponse({"service": "qc-mobile", "ready": False}, status_code=exc.status_code, headers=HEADERS)
    return JSONResponse(MOBILE_READY, headers=HEADERS)


@router.post("/exchange")
def exchange(request: Request, db: Session = Depends(get_db), data=Depends(pairing_body)):
    if set(data) != {"ticket"} or not isinstance(data["ticket"], str) or not TOKEN.fullmatch(data["ticket"]):
        raise HTTPException(422, "二维码无效，请重新生成")
    token = secrets.token_urlsafe(32)
    with store() as conn:
        conn.execute("BEGIN IMMEDIATE")
        grant = conn.execute("""SELECT g.*,COALESCE(r.mode,'clerk') AS mode FROM grants g
            LEFT JOIN pairing_roles r ON r.grant_id=g.id WHERE ticket_hash=? AND ticket_expires>?
            AND COALESCE(r.revoked,0)=0 AND claimed < CASE WHEN r.mode='inspector' THEN 10 ELSE 1 END""",
            (digest(data["ticket"]), time.time())).fetchone()
        if not grant:
            raise HTTPException(401, "二维码已使用或过期，请在电脑重新生成")
        validate(grant, db, request)
        expires = time.time()+TTL
        if grant["mode"]=="inspector":
            conn.execute("INSERT INTO inspector_devices VALUES(?,?,?)",(digest(token),grant["id"],expires))
            conn.execute("UPDATE grants SET claimed=claimed+1,session_expires=? WHERE id=?",(expires,grant["id"]))
        else:
            conn.execute("UPDATE grants SET claimed=1,session_hash=?,session_expires=? WHERE id=?", (digest(token), expires, grant["id"]))
    response = JSONResponse({"ok": True, "scope": grant["id"]}, headers=HEADERS)
    response.set_cookie(COOKIE, token, max_age=TTL, path="/api/qc-mobile", httponly=True, samesite="strict", secure=production() or settings.effective_session_cookie_secure)
    return response


@router.get("/context")
def context(auth=Depends(phone)):
    grant, user = auth
    return JSONResponse({"factory": grant["factory"], "actor": {"id": user.id, "name": user.display_name or user.username}, "mode": grant["mode"], "scope": grant["id"], "expiresAt": grant["session_expires"]}, headers=HEADERS)


@router.post("/logout")
def logout(request: Request, auth=Depends(phone), _body=Depends(pairing_body)):
    with store() as conn:
        if auth[0]["mode"]=="inspector":
            conn.execute("DELETE FROM inspector_devices WHERE session_hash=?",(digest(request.cookies[COOKIE]),))
        else:
            conn.execute("DELETE FROM grants WHERE id=?", (auth[0]["id"],))
    response = JSONResponse({"ok": True}, headers=HEADERS)
    response.delete_cookie(COOKIE, path="/api/qc-mobile")
    return response


def entry_detail(factory, entry_id):
    with qc_inspection_sheet.store() as conn:
        row = qc_inspection_sheet.get(conn, factory, entry_id)
        item = qc_inspection_sheet.unpack(conn, row)
    return JSONResponse(item, headers=HEADERS)


@router.api_route("/sheet/{path:path}", methods=["GET", "POST"])
async def sheet(path: str, request: Request, db: Session = Depends(get_db), auth=Depends(phone)):
    grant, user = auth
    expected_scope = request.headers.get("x-qc-mobile-scope")
    if expected_scope is not None and expected_scope != grant["id"]:
        raise HTTPException(409, "手机扫码会话已切换，请刷新后核对当前账号和厂区")
    if request.method=="POST" and grant["mode"]=="inspector":
        match = re.fullmatch(r"entries/([^/]+)/(inspector-capture|inspector-remove-photo|inspector-result)",path)
        if not match:
            raise HTTPException(403,"验货人员不能操作文员表单")
        entry_id, action = match.groups()
        operations = {"inspector-capture":qc_inspection_sheet.add_photo,
                      "inspector-remove-photo":qc_inspection_sheet.inspector_remove_photo,
                      "inspector-result":qc_inspection_sheet.inspector_result}
        capture = action=="inspector-capture"
        data = await body(request, 15*1024*1024 if capture else 4096)
        result = await run_in_threadpool(operations[action],grant["factory"],entry_id,data,
            {"id":user.id,"name":user.display_name or user.username},**({"capture":True} if capture else {}))
        return JSONResponse(result,headers=HEADERS)
    permitted = (request.method == "GET" and (path in {"entries", "options"} or re.fullmatch(r"entries/[^/]+(?:/photos/[^/]+|/photo-info)?", path))) or (request.method == "POST" and re.fullmatch(r"entries/[^/]+/(save|photos|remove-photo|submit|photo-annotations)", path))
    if not permitted:
        raise HTTPException(404, "移动验货未开放此操作")
    if request.method == "POST":
        await body(request, 15*1024*1024 if path.endswith("/photos") else 1024*1024)
    if request.method == "GET" and re.fullmatch(r"entries/[^/]+", path):
        return await run_in_threadpool(entry_detail, grant["factory"], path.split('/')[1])
    response = await inspection_sheet_request(path, request, db, user, grant["factory"])
    if request.method == "POST" and path.endswith("/photos"):
        response.headers.update(HEADERS)
    return response


def mobile_asset_path(name):
    return ASSETS / name if name in SHARED_ASSETS else ASSETS / "mobile-inspection" / name


@router.get("/app/{asset:path}")
def app_asset(asset: str):
    name = asset or "index.html"
    if name not in MOBILE_ASSETS:
        raise HTTPException(404, "资源不存在")
    return FileResponse(mobile_asset_path(name), headers={**HEADERS, "X-Frame-Options": "DENY", "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"})
