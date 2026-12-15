"""Compare uploaded Dongkang monthly statements without creating or modifying business records."""
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.db import get_db
from app.services import carton_monthly_settlement as monthly
from app.services.auth import AuthContext, get_current_user
from app.services.carton_dongkang_compare import compare_statements

router = APIRouter(prefix="/api/carton-procurement/monthly-settlements", tags=["carton-supplier-settlement"])


@router.post("/compare")
def compare(factory_id: str = Form(...), period: str = Form(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
            currency: str = Form(...), files: list[UploadFile] = File(...),
            db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    from app.services.carton_dongkang_reader import parse_statement

    monthly.require_monthly_read(db, user, factory_id)
    if currency != "CNY":
        raise HTTPException(422, "东康月结单按人民币核对，请先切换到人民币")
    if not 1 <= len(files) <= 10:
        raise HTTPException(422, "一次请选择 1 至 10 份同厂同月的东康账单")
    statements = []
    remaining = 10 * 1024 * 1024
    for index, file in enumerate(files, 1):
        name = Path((file.filename or "").replace("\\", "/")).name
        if Path(name).suffix.lower() not in (".xls", ".xlsx"):
            raise HTTPException(422, f"第 {index} 份请选择 .xls 或 .xlsx 月结单")
        content = file.file.read(remaining + 1)
        remaining -= len(content)
        if remaining < 0:
            raise HTTPException(413, "账单合计不能超过 10 MB")
        try:
            document = parse_statement(content, name, factory_id, period, currency)
        except HTTPException as error:
            raise HTTPException(error.status_code, f"第 {index} 份 · {name}：{error.detail}") from error
        statements.append((name, document))
    db.close()
    return compare_statements(monthly.read_workspace(factory_id, period, currency), statements)
