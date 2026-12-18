from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from app.db import get_db
from app.schemas.fabric_spools import EmptySpoolBatch, EmptySpoolCommand, SpoolEntryCreate
from app.services import fabric_authorization, fabric_spool_flow, fabric_spools
from app.services.auth import AuthContext, can, get_current_user

router = APIRouter(prefix='/fabric/spools')


def _access(actor, factory_id, *, write=False):
    if factory_id != fabric_spools.FACTORY:
        raise HTTPException(422, '线筒借还小本仅适用于华康 C 布料仓')
    if not can(actor, 'fabric_operations:read', factory_id, 'pmc-warehouse'):
        raise HTTPException(403, '无布料仓线筒借还查询权限')
    can_operate = can(actor, 'fabric_operations:operate', factory_id, 'pmc-warehouse')
    if write and not can_operate:
        raise HTTPException(403, '无布料仓线筒借还登记权限')
    return can_operate


@router.get('')
def workspace(factory_id: str, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    can_operate = _access(actor, factory_id)
    result = fabric_spools.ledger(db)
    return JSONResponse({**result, 'can_operate': can_operate}, headers={'Cache-Control': 'no-store'})


@router.post('')
def post(payload: SpoolEntryCreate, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    _access(actor, payload.factory_id, write=True)
    return fabric_spools.post(db, actor, payload)


@router.get('/export')
def export(factory_id: str, revision: int | None = Query(None, ge=0), db: Session = Depends(get_db),
           actor: AuthContext = Depends(get_current_user)):
    _access(actor, factory_id)
    result = fabric_spools.ledger(db)
    if revision is not None and result['revision'] != revision:
        raise HTTPException(409, '线筒借还记录已更新，请刷新小本后再导出')
    return Response(fabric_spools.export_xlsx(result), media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Cache-Control': 'no-store', 'Content-Disposition': 'attachment; filename="fabric-spool-ledger.xlsx"'})


@router.get('/flow')
def flow(factory_id: str, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    writable = _access(actor, factory_id)
    return JSONResponse({**fabric_spool_flow.ledger(db), 'can_operate': writable, 'can_correct': fabric_authorization.can_correct(actor)}, headers={'Cache-Control': 'no-store'})


def _monthly_report(factory_id: str, month: str = Query(pattern=r'^[0-9]{4}-(0[1-9]|1[0-2])$'),
                    search: str = Query('', max_length=128), db: Session = Depends(get_db),
                    actor: AuthContext = Depends(get_current_user)):
    _access(actor, factory_id)
    return fabric_spool_flow.monthly(db, month, search)


@router.get('/flow/monthly')
def monthly(report=Depends(_monthly_report)):
    return JSONResponse(report, headers={'Cache-Control': 'no-store'})


@router.get('/flow/monthly/export')
def export_monthly(revision: int = Query(ge=0), report=Depends(_monthly_report)):
    if revision != report['revision']:
        raise HTTPException(409, '线筒记录已更新，请刷新月报后重新导出')
    return Response(fabric_spool_flow.export_monthly(report),
                    media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Cache-Control': 'no-store', 'Content-Disposition':
                             f'attachment; filename="spool-monthly-{report["month"]}.xlsx"'})


@router.post('/flow')
def empty_handoff(payload: EmptySpoolCommand, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    _access(actor, payload.factory_id, write=True)
    if payload.reverse_id and not fabric_authorization.can_correct(actor):
        raise HTTPException(403, '需要布料仓冲销权限才能更正空筒交接')
    return fabric_spool_flow.handoff(db, actor, payload)


@router.post('/flow/batch')
def empty_batch(payload: EmptySpoolBatch, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    _access(actor, payload.factory_id, write=True)
    return fabric_spool_flow.handoff(db, actor, payload)


@router.get('/flow/export')
def export_flow(factory_id: str, revision: int, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    _access(actor, factory_id)
    report = fabric_spool_flow.ledger(db)
    if revision != report['revision']:
        raise HTTPException(409, '线筒记录已更新，请刷新后重新导出')
    return Response(fabric_spool_flow.export(report), media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Cache-Control': 'no-store', 'Content-Disposition': 'attachment; filename="spool-flow.xlsx"'})
