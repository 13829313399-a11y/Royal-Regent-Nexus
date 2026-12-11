"""Standard in-transit purchase opening for the selected carton factory."""
from hashlib import sha256
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.api.carton_procurement_access import _ensure_permission, _read_carton_upload
from app.services.carton_procurement_export import XLSX_MEDIA_TYPE
from app.db import get_db
from app.services import carton_file_jobs, carton_opening_purchase_file, carton_opening_purchases
from app.services.auth import AuthContext, get_current_user
from app.services.carton_procurement import _lock_receipt_factory
from app.services.identity_policy import lock_mutation

router = APIRouter(prefix="/api/carton-procurement/opening-purchases", tags=["carton-procurement"])
WRITE = "carton_procurement:order_write"


@router.get("/template")
def download(factory_id: str, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    _ensure_permission(db, user, WRITE, factory_id)
    return Response(carton_opening_purchase_file.template(), media_type=XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote("在途采购期初.xlsx"),
                 "Cache-Control": "private, no-store"})


def process(request, db, user, factory, file, expected):
    factory = _ensure_permission(db, user, WRITE, factory)
    content = _read_carton_upload(file)
    db.rollback()
    rows = carton_file_jobs.run_file_job("opening_purchases", file.filename or "", content)
    if expected is not None:
        lock_mutation(db)
        _lock_receipt_factory(db, factory)
    actor = get_current_user(request=request, db=db)
    _ensure_permission(db, actor, WRITE, factory)
    return carton_opening_purchases.run(db, actor, factory, rows, sha256(content).hexdigest(), expected)


@router.post("/preview")
def preview(request: Request, factory_id: str = Form(...), file: UploadFile = File(...),
            db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    return process(request, db, user, factory_id, file, None)


@router.post("/confirm")
def confirm(request: Request, factory_id: str = Form(...), file: UploadFile = File(...),
            expected_fingerprint: str = Form(..., min_length=64, max_length=64),
            db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    return process(request, db, user, factory_id, file, expected_fingerprint)
