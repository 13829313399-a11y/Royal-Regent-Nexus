"""Transition-period Excel import/export and online edits for Huaxing sales."""
from pathlib import PurePath
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, load_only
from app.api.customer_order_ledger import authorize, transaction
from app.core.config import settings
from app.db import get_db
from app.models.buzzbee_schedule import BuzzBeeScheduleBook as Book, BuzzBeeScheduleRow as Row, BuzzBeeScheduleEdit as Edit
from app.services import buzzbee_schedule as service, buzzbee_schedule_excel as excel
from app.services.auth import get_current_user, AuthContext
from app.services.business_authz import has_permission_for_departments
from app.services.customer_order_ledger import actor_name

router = APIRouter(prefix="/api/customer-order-ledger/schedule/buzzbee", tags=["customer-order-ledger"])
Sheet = Literal["order", "review", "bullet", "water", "set", "figure"]


def scope(db, user, factory, action="read"):
    if factory != "huaxing":
        raise HTTPException(404, "此客户排期仅在华兴开放")
    authorize(db, user, factory)
    if action != "read":
        authorize(db, user, factory, action)


class CellEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    row_id: str = Field(min_length=1, max_length=64)
    sheet: Sheet
    field: str = Field(min_length=1, max_length=70)
    base_value: str = Field(max_length=32767)
    base_version: int = Field(ge=0)
    value: str = Field(max_length=32767, pattern=r"^[^\x00-\x08\x0b\x0c\x0e-\x1f]*$")


class BatchEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    edits: list[CellEdit] = Field(min_length=1, max_length=500)


@router.get("")
def read(factory_id: str, sheet: Sheet = "order", page: int = Query(1, ge=1),
         q: str = Query("", max_length=255), db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    scope(db, user, factory_id)
    book = db.get(Book, service.BOOK_ID)
    writable = has_permission_for_departments(user, "customer_order:write", factory_id, ("sales-business",))
    result = dict(factory_id=factory_id, initialized=bool(book), import_token=book.last_digest if book else "new", can_write=writable, import_enabled=settings.buzzbee_schedule_excel_import,
                  can_export=has_permission_for_departments(user,"customer_order:export",factory_id,("sales-business",)),
                  revision=book.revision if book else 0, filename=book.filename if book else "",
                  sheets=[dict(key=k, label=v, columns=book.layout[k]["columns"] if book else []) for k,v in excel.SHEETS.items()],
                  rows=[], total=0, page=page, page_size=50)
    if book:
        last = db.get(Edit, book.last_digest)
        result["last_import"] = last.details[0] if last else None
        query = select(Row).where(Row.sheet == sheet)
        if q.strip():
            from sqlalchemy import or_
            query = query.where(or_(*(Row.cells[k]["v"].as_string().contains(q.strip(), autoescape=True)
                                      for k in ("contract_no","po_no","reference_no","product_no","product_name_zh","product_name_en"))))
        result["total"] = db.scalar(select(func.count()).select_from(query.subquery()))
        rows = db.scalars(query.options(load_only(Row.id, Row.sheet, Row.position, Row.link, Row.cells, Row.versions))
                          .order_by(Row.position).offset((page-1)*50).limit(50)).all()
        result["rows"] = [service.public_row(row, book.layout[sheet]["columns"], book.revision == 1) for row in rows]
    return result


@router.get("/revision")
def revision(factory_id: str, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    scope(db, user, factory_id)
    state = db.execute(select(Book.revision, Book.last_digest).where(Book.id == service.BOOK_ID)).first()
    return {"revision":state.revision if state else 0, "import_token":state.last_digest if state else "new", "import_enabled":settings.buzzbee_schedule_excel_import}


@router.patch("/cells")
def update(factory_id: str, body: BatchEdit, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    scope(db, user, factory_id, "write")
    return transaction(db, lambda: service.patch(db, body.edits, actor_name(user)))


@router.post("/import")
def import_excel(factory_id: str, file: UploadFile = File(...), expected_import: str | None = Form(None, max_length=64),
                 db: Session = Depends(get_db),
                 user: AuthContext = Depends(get_current_user)):
    scope(db, user, factory_id, "write")
    if not settings.buzzbee_schedule_excel_import:
        raise HTTPException(409, "过渡期导入已关闭")
    content = file.file.read(excel.LIMIT + 1)
    filename = PurePath((file.filename or "BuzzBee.xlsx").replace("\\","/")).name
    if not filename.lower().endswith(".xlsx") or len(filename) > 255:
        raise HTTPException(422, "请选择 XLSX 客户排期")
    if expected_import is None:
        expected_import = db.scalar(select(Book.last_digest).where(Book.id == service.BOOK_ID)) or "new"
    parsed = excel.parse(content)
    return transaction(db, lambda: service.apply_workbook(db, parsed, content, filename, actor_name(user), expected_import))


@router.get("/export")
def export_excel(factory_id: str, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    scope(db, user, factory_id, "export")
    # Read a single coherent revision, including when another editor saves during export.
    service.reserve(db)
    book = db.get(Book, service.BOOK_ID)
    if not book:
        raise HTTPException(404, "请先初始化排期")
    # Snapshot only the envelope and edited cells, then release the business lock
    # before compressing the output so other editors can continue saving.
    from types import SimpleNamespace
    snapshot = SimpleNamespace(source=book.source, layout=book.layout)
    rows = []
    if book.revision > 1:
        for record in db.execute(select(Row.sheet, Row.position, Row.cells, Row.changes)):
            if record.changes:
                rows.append(record)
    filename = book.filename
    db.rollback()
    content = excel.export(snapshot, rows)
    name = quote(PurePath(filename).stem + "_线上排期.xlsx", safe="")
    return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition":f"attachment; filename*=UTF-8''{name}", "Cache-Control":"no-store"})
