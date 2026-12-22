from datetime import date

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.db import get_db
from app.schemas.fabric_settlements import Incident, Settlement, VoidIncident
from app.services import fabric_authorization as auth, fabric_settlements as service, warehouse_operations as wh
from app.services.auth import AuthContext, get_current_user

router = APIRouter(prefix='/fabric/subcontract')


def access(factory_id, actor, *, write=False, correct=False):
    wh.procurement.require_factory(factory_id)
    if (not auth.allows(actor, 'fabric_operations:read') or (write and not auth.can_operate(actor))
            or (correct and not auth.can_correct(actor))):
        raise HTTPException(403, '无布料仓委外对账或更正权限')


def read(db, actor, factory_id, processor_id, through):
    access(factory_id, actor)
    with wh.read_snapshot(db) as reader:
        wh.ensure_schema(reader)
        entries = {e['id']: e for e in wh.operation_entries(reader, 'fabric')}
        return service.statement(entries, processor_id, through)


@router.get('/settlements')
def statement(factory_id: str, processor_id: str, through: date | None = None, db: Session = Depends(get_db),
              actor: AuthContext = Depends(get_current_user)):
    return read(db, actor, factory_id, processor_id, through)


@router.post('/settlements')
def confirm(payload: Settlement, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    wh.procurement.require_factory(payload.factory_id)
    if not auth.can_confirm_settlement(actor):
        raise HTTPException(403, '仅有华康 C 布料仓月结权限的仓库主管或经理可确认加工厂应付')
    return service.write(db, actor, payload)


@router.post('/incidents')
def record_incident(payload: Incident, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    access(payload.factory_id, actor, write=True)
    return service.write(db, actor, payload)


@router.post('/incidents/void')
def cancel_incident(payload: VoidIncident, db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    access(payload.factory_id, actor, correct=True)
    return service.write(db, actor, payload)


@router.get('/settlements/export')
def download(factory_id: str, processor_id: str, through: date | None = None, statement_id: str = '',
             db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    from app.services.fabric_statement_excel import export
    result = read(db, actor, factory_id, processor_id, None if statement_id else through)
    if statement_id:
        result = next((r for r in result['history'] if r['id'] == statement_id), None)
        if result is None:
            raise HTTPException(404, '请核对加工厂与已确认对账单')
    return Response(content=export(result), media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': 'attachment; filename="processing-fees.xlsx"'})


@router.post('/settlements/compare')
def compare_bill(factory_id: str, processor_id: str, through: date, file: UploadFile = File(...),
                 db: Session = Depends(get_db), actor: AuthContext = Depends(get_current_user)):
    from app.services.fabric_statement_excel import compare
    result = read(db, actor, factory_id, processor_id, through)
    return compare(result, file.file.read(5_000_001))
