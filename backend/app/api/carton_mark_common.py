"""Shared document upload and asset scope checks."""

from fastapi import HTTPException, UploadFile
from app.services.carton_mark import MAX_DOCUMENT_FILE_BYTES
from app.services.carton_mark_library import (
    CARTON_MARK_READ_DEPARTMENTS,
    CARTON_MARK_WRITE_DEPARTMENTS,
    ensure_carton_mark_scope,
)
from fastapi import APIRouter


def _upload_database_error(db, exc):
    db.rollback()
    if any(word in str(exc.orig).lower() for word in ("locked", "busy")):
        raise HTTPException(429, "其他操作正在保存，请稍后重试本件") from exc
    raise exc


def _asset_scope(db, user, factory, write=False):
    from app.services import carton_asset_access as ownership
    if ownership.enabled():return ownership.internal_scope(user,factory,'manage' if write else 'read')
    return ensure_carton_mark_scope(db, user,
        "carton_mark:template_upload" if write else "carton_mark:read", factory,
        CARTON_MARK_WRITE_DEPARTMENTS if write else CARTON_MARK_READ_DEPARTMENTS)


async def _read_document_upload(upload: UploadFile, label: str) -> bytes:
    if upload.size is not None and upload.size > MAX_DOCUMENT_FILE_BYTES:
        raise HTTPException(status_code=413, detail=f"{label}不能超过 20 MB")
    content = await upload.read(MAX_DOCUMENT_FILE_BYTES + 1)
    if len(content) > MAX_DOCUMENT_FILE_BYTES:
        raise HTTPException(status_code=413, detail=f"{label}不能超过 20 MB")
    if not content:
        raise HTTPException(status_code=400, detail=f"{label}不能为空")
    return content
