"""Transition-period Excel import/export and online edits for Huaxing sales."""
from pathlib import PurePath
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Path, Query, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, load_only
from app.api.customer_order_ledger import authorize, schedule_customer_options, transaction
from app.core.config import settings
from app.db import get_db
from app.models.buzzbee_schedule import BuzzBeeScheduleBook as Book, BuzzBeeScheduleRow as Row, BuzzBeeScheduleEdit as Edit
from app.services import buzzbee_schedule as service, buzzbee_schedule_excel as excel
from app.services.auth import get_current_user, AuthContext
from app.services.business_authz import has_permission_for_departments
from app.services.customer_order_buzzbee import BUZZBEE_SCHEDULE_MAX_MB
from app.services.customer_order_ledger import actor_name

routes = APIRouter()
router = APIRouter(tags=["customer-order-ledger"])
Sheet = Annotated[str, Field(min_length=1, max_length=16)]


def scope(request, db, user, factory, action="read"):
    customer = request.path_params.get("customer_code")
    if customer is None and factory != "huaxing":
        raise HTTPException(404, "此客户排期仅在华兴开放")
    authorize(db, user, factory)
    if action != "read":
        authorize(db, user, factory, action)
    if customer is not None and not any(item["code"] == customer for item in schedule_customer_options(db, factory)):
        raise HTTPException(404, "当前厂区没有此客户")
    return service.book_scope(factory, customer or "buzzbee")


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


@routes.get("")
def read(request: Request, factory_id: str, sheet: Sheet = "order", page: int = Query(1, ge=1),
         whole_sheet: bool = False, q: str = Query("", max_length=255), db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    book_id = scope(request, db, user, factory_id)
    book = db.get(Book, book_id)
    writable = has_permission_for_departments(user, "customer_order:write", factory_id, ("sales-business",))
    result = dict(factory_id=factory_id, initialized=bool(book), import_token=book.last_digest if book else "new", can_write=writable, import_enabled=settings.buzzbee_schedule_excel_import,
                  can_export=has_permission_for_departments(user,"customer_order:export",factory_id,("sales-business",)),
                  revision=book.revision if book else 0, filename=book.filename if book else "",
                  sheets=[dict(key=k, label=v["label"], columns=v["columns"]) for k,v in book.layout.items()] if book else [],
                  rows=[], total=0, page=page, page_size=50)
    if book:
        last = db.get(Edit, book.last_digest)
        result["last_import"] = last.details[0] if last else None
        if sheet not in book.layout:
            return result
        query = select(Row).where(Row.book_id == book_id, Row.sheet == sheet)
        if q.strip():
            from sqlalchemy import or_
            query = query.where(or_(*(Row.cells[k]["v"].as_string().contains(q.strip(), autoescape=True)
                                      for k in ("contract_no","po_no","reference_no","product_no","product_name_zh","product_name_en"))))
        result["total"] = db.scalar(select(func.count()).select_from(query.subquery()))
        query = query.options(load_only(Row.id, Row.sheet, Row.position, Row.link, Row.cells, Row.versions)).order_by(Row.position)
        if whole_sheet:
            result.update(page=1, page_size=result["total"])
        else:
            query = query.offset((page-1)*50).limit(50)
        rows = db.scalars(query).all()
        result["rows"] = [service.public_row(row, book.layout[sheet]["columns"], book.revision == 1) for row in rows]
    return result


@routes.get("/revision")
def revision(request: Request, factory_id: str, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    book_id = scope(request, db, user, factory_id)
    state = db.execute(select(Book.revision, Book.last_digest, Book.layout).where(Book.id == book_id)).first()
    return {"item_sheets": [v["label"] for k,v in state.layout.items() if k not in ("order","review")] if state else [], "revision":state.revision if state else 0, "import_token":state.last_digest if state else "new", "import_enabled":settings.buzzbee_schedule_excel_import}


@routes.patch("/cells")
def update(request: Request, factory_id: str, body: BatchEdit, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    book_id = scope(request, db, user, factory_id, "write")
    return transaction(db, lambda: service.patch(db, body.edits, actor_name(user), book_id))


@routes.post("/import")
def import_excel(request: Request, factory_id: str, file: UploadFile = File(...), expected_import: str | None = Form(None, max_length=64),
                 expected_revision: int | None = Form(None, ge=0), db: Session = Depends(get_db),
                 user: AuthContext = Depends(get_current_user)):
    book_id = scope(request, db, user, factory_id, "write")
    if not settings.buzzbee_schedule_excel_import:
        raise HTTPException(409, "过渡期导入已关闭")
    max_mb = BUZZBEE_SCHEDULE_MAX_MB if book_id == service.BOOK_ID else excel.DEFAULT_WORKBOOK_MAX_MB
    content = file.file.read(max_mb * 1024**2 + 1)
    filename = PurePath((file.filename or "BuzzBee.xlsx").replace("\\","/")).name
    if not filename.lower().endswith(".xlsx") or len(filename) > 255:
        raise HTTPException(422, "请选择 XLSX 客户排期")
    if expected_import is None or (expected_revision is None and "customer_code" in request.path_params):
        state = db.execute(select(Book.last_digest, Book.revision).where(Book.id == book_id)).first()
        if expected_import is None:
            expected_import = state.last_digest if state else "new"
        if expected_revision is None and "customer_code" in request.path_params:
            expected_revision = state.revision if state else 0
    parsed = excel.parse(content, max_mb=max_mb)
    if request.path_params.get("customer_code") == "zuru" and not {"order","review"}.issubset(parsed[0]):
        raise HTTPException(422, "ZURU 周排期用于本批 PO 参照，在线工作簿请上传接单、评审和 ITEM 三类业务页。")
    return transaction(db, lambda: service.apply_workbook(db, parsed, content, filename, actor_name(user), expected_import, book_id, expected_revision))


@routes.get("/export")
def export_excel(request: Request, factory_id: str, db: Session = Depends(get_db), user: AuthContext = Depends(get_current_user)):
    book_id = scope(request, db, user, factory_id, "export")
    # Read a single coherent revision, including when another editor saves during export.
    service.reserve(db, book_id)
    book = db.get(Book, book_id)
    if not book:
        raise HTTPException(404, "请先初始化排期")
    # Snapshot only the envelope and edited cells, then release the business lock
    # before compressing the output so other editors can continue saving.
    from types import SimpleNamespace
    snapshot = SimpleNamespace(id=book.id, source=book.source, layout=book.layout)
    rows = []
    if book.revision > 1:
        for record in db.execute(select(Row.sheet, Row.position, Row.cells, Row.changes).where(Row.book_id == book_id)):
            if record.changes:
                rows.append(record)
    filename = book.filename
    db.rollback()
    content = excel.export(snapshot, rows)
    name = quote(PurePath(filename).stem + "_线上排期.xlsx", safe="")
    return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition":f"attachment; filename*=UTF-8''{name}", "Cache-Control":"no-store"})


router.include_router(routes, prefix="/api/customer-order-ledger/schedule/buzzbee")
def workbook_customer(customer_code: str = Path(min_length=1, max_length=64)):
    return customer_code


router.include_router(routes, prefix="/api/customer-order-ledger/workbooks/{customer_code}",
                      dependencies=[Depends(workbook_customer)])
