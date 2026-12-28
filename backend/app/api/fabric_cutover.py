"""Supervisor-only workbook uploads for the Huakang C fabric cutover."""
from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from app.db import get_db
from app.services import fabric_authorization as auth, fabric_cutover as cutover
from app.services.auth import AuthContext, get_current_user
from app.services.fabric_cutover_workbook import MAX_BYTES, template

router = APIRouter(prefix='/fabric/cutover')
PageFilter = Literal['ALL', 'NEW', 'LINKED', 'VERIFIED', 'ERROR']


def allowed(actor, factory_id, writing=False):
    if factory_id != auth.FACTORY or not auth.allows(actor, 'fabric_operations:read'):
        raise HTTPException(403, '无华康 C 布料仓切账台账权限')
    can_import = auth.can_correct(actor) and auth.can_manage(actor)
    if writing and not can_import:
        raise HTTPException(403, '活账切账须由有权的布料仓主管或经理办理')
    return can_import


@router.get('')
def history(factory_id: str, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    can_import = allowed(actor, factory_id)
    return {'can_import': can_import, 'history': cutover.history(db)}


@router.get('/template')
def download(factory_id: str, actor: AuthContext = Depends(get_current_user)):
    allowed(actor, factory_id, writing=True)
    return Response(template(), media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': 'attachment; filename="fabric-live-cutover.xlsx"', 'Cache-Control': 'no-store'})


@router.post('/preview')
def preview(factory_id: str = Form(...), cutoff: date = Form(...), source_no: str = Form(..., max_length=128),
            request_id: UUID = Form(...), page: int = Form(1, ge=1), size: int = Form(50, ge=1, le=100),
            action: PageFilter = Form('ALL'), file: UploadFile = File(...),
            db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    allowed(actor, factory_id, writing=True)
    return cutover.run(db, actor, file.file.read(MAX_BYTES + 1), file.filename or '', cutoff, source_no, request_id,
                       page=page, size=size, action=action)


@router.post('/apply')
def apply(factory_id: str = Form(...), cutoff: date = Form(...), source_no: str = Form(..., max_length=128),
          request_id: UUID = Form(...), token: str = Form(..., max_length=64), confirmations: list[str] = Form(...),
          file: UploadFile = File(...), db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    allowed(actor, factory_id, writing=True)
    return cutover.run(db, actor, file.file.read(MAX_BYTES + 1), file.filename or '', cutoff, source_no, request_id,
                       expected_token=token, confirmations=confirmations, commit=True)


@router.get('/requests/{request_id}')
def request_result(request_id: UUID, factory_id: str, db: Session = Depends(get_db),
                   actor: AuthContext = Depends(get_current_user)):
    allowed(actor, factory_id, writing=True)
    return JSONResponse(cutover.request_status(db, actor, request_id), headers={'Cache-Control': 'no-store'})


@router.get('/batches/{identifier}')
def batch(identifier: str, factory_id: str, page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=100),
          action: PageFilter = 'ALL', db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    allowed(actor, factory_id)
    return cutover.paginate(cutover.details(db, identifier), page, size, action)
