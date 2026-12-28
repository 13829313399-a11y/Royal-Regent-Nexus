"""Shared carton route authorization and upload checks."""
from contextlib import contextmanager
from pathlib import Path

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from app.db import get_db
from app.services import carton_file_jobs as file_jobs
from app.services.auth import AuthContext, ensure_permission_in_scope, has_permission_in_scope
from app.services.carton_procurement import CARTON_DEPARTMENTS, require_carton_factory


def view_reader(factory_id: str, db: Session = Depends(get_db)):
    """Opt in only clean, request-owned read sessions, before user authentication."""
    from sqlalchemy.engine import Engine
    owned = (not db.in_transaction()
             and isinstance(db.get_bind(), Engine) and db.get_bind().dialect.name == "postgresql")
    if owned:
        db.info["carton_view_request"] = True
    try:
        yield db
    finally:
        if owned:
            db.info.pop("carton_view_request", None)


def _ensure_permission(
    db: Session,
    user: AuthContext,
    permission: str,
    factory_id: str,
) -> str:
    factory_id = require_carton_factory(factory_id)
    if permission == "carton_procurement:customer_manage" and any(
        has_permission_in_scope(user, "carton_procurement:master_manage", factory_id, department)
        for department in CARTON_DEPARTMENTS
    ):
        return factory_id
    if any(
        has_permission_in_scope(user, permission, factory_id, department)
        for department in CARTON_DEPARTMENTS
    ):
        return factory_id
    ensure_permission_in_scope(db, user, permission, factory_id, CARTON_DEPARTMENTS[0])
    return factory_id


def _ensure_order_adjustment_permission(db: Session, user: AuthContext, factory_id: str) -> None:
    factory_id = require_carton_factory(factory_id)
    if any(
        has_permission_in_scope(user, "carton_procurement:order_adjust", factory_id, department)
        for department in CARTON_DEPARTMENTS
    ):
        return
    # Warehouse order adjustments do not grant supervisor-only stocktake/closing rights.
    for permission in ("order_write", "inventory_write"):
        _ensure_permission(db, user, f"carton_procurement:{permission}", factory_id)


def _ensure_order_deletion_permission(db: Session, user: AuthContext, factory_id: str) -> None:
    # Warehouse deletion uses existing scoped operating permissions without granting
    # supervisor privileges or bypassing the service's customer responsibility check.
    _ensure_permission(db, user, "carton_procurement:order_write", factory_id)
    _ensure_order_adjustment_permission(db, user, factory_id)


def _read_carton_upload(file, import_type=None):
    from app.services.carton_procurement import import_byte_limit, ALLOWED_IMPORT_SUFFIXES
    if Path(file.filename or "").suffix.lower() not in ALLOWED_IMPORT_SUFFIXES | {".xlsm"}:
        raise HTTPException(422, "仅支持 Excel、PDF、PNG、JPG 或 HEIC 文件")
    byte_limit = import_byte_limit(import_type)
    content = file.file.read(byte_limit + 1)
    if not content:
        raise HTTPException(422, "导入文件不能为空")
    if len(content) > byte_limit:
        raise HTTPException(413, f"导入文件不能超过 {byte_limit // (1024 * 1024)} MB")
    return content


@contextmanager
def _isolated_sheet_upload(db, file, factory, user, permission):
    from app.services.carton_procurement_imports import prepared_sheets
    from app.services.auth import build_auth_context, get_authenticated_user
    content = _read_carton_upload(file)
    db.rollback()
    sheets = file_jobs.run_file_job("sheets", file.filename or "", content)
    user = build_auth_context(db, get_authenticated_user(db, user))
    _ensure_permission(db, user, permission, factory)
    with prepared_sheets(Path(file.filename or "").name, content, sheets):
        yield content, user
