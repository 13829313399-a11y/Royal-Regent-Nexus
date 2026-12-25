"""Capture 出货资料 / 通关一体化资料 attachments from shipping emails."""
import email
import io
from zipfile import ZipFile
from datetime import datetime
from email import policy
from uuid import uuid4

from fastapi import HTTPException
from openpyxl import load_workbook
from sqlalchemy import select
import xlrd

from app.models.shipping_mail import ShippingCustomsDoc
from app.services.auth import AuthContext
from app.services.file_open import format_workbook_cell
from app.services.shipping_mail_service import authorize

KEYWORDS = ('通关一体化', '出货资料', '装箱单')
ALLOWED = ('.xls', '.xlsx', '.pdf', '.xlsm')


def _now() -> str:
    return datetime.now().isoformat(timespec='seconds')


def capture_from_eml(db, factory_id: str, mail_item_id: str, raw: bytes, fields: dict | None = None) -> int:
    try:
        message = email.message_from_bytes(raw, policy=policy.default)
    except Exception:  # noqa: BLE001
        return 0
    subject = str(message.get('Subject') or '')
    saved = 0
    fields = fields or {}
    port = str(fields.get('from_port') or fields.get('terminal') or '')[:120]
    container_type = str(fields.get('container_type') or '')[:60]
    si_cutoff = str(fields.get('cutoff_date') or '')[:40]
    for part in message.walk():
        filename = part.get_filename()
        if not filename:
            continue
        lower = filename.lower()
        if not lower.endswith(ALLOWED):
            continue
        if not (any(keyword in subject for keyword in KEYWORDS) or '装箱单' in filename):
            continue
        payload = part.get_payload(decode=True) or b''
        if not payload:
            continue
        existing = db.scalar(select(ShippingCustomsDoc.id).where(
            ShippingCustomsDoc.factory_id == factory_id,
            ShippingCustomsDoc.mail_item_id == mail_item_id,
            ShippingCustomsDoc.filename == filename[:500],
        ))
        if existing:
            continue
        db.add(ShippingCustomsDoc(
            id=f'customs-{uuid4().hex}', factory_id=factory_id, mail_item_id=mail_item_id,
            subject=subject[:500], port=port, container_type=container_type, si_cutoff=si_cutoff,
            special_note='', filename=filename[:500], content=payload,
            created_at=_now(), read_at='',
        ))
        saved += 1
    return saved


def _doc(row: ShippingCustomsDoc) -> dict:
    return {
        'id': row.id, 'factory_id': row.factory_id, 'subject': row.subject,
        'port': row.port, 'container_type': row.container_type, 'si_cutoff': row.si_cutoff,
        'special_note': row.special_note,
        'filename': row.filename, 'size': len(row.content or b''),
        'created_at': row.created_at, 'read': bool(row.read_at),
    }


def list_docs(db, user: AuthContext, factory_id: str, limit: int = 200) -> dict:
    authorize(user, factory_id, 'read')
    rows = db.scalars(
        select(ShippingCustomsDoc)
        .where(ShippingCustomsDoc.factory_id == factory_id)
        .order_by(ShippingCustomsDoc.created_at.desc())
        .limit(limit)
    ).all()
    unread = sum(1 for row in rows if not row.read_at)
    return {'docs': [_doc(row) for row in rows], 'unread': unread}


def mark_read(db, user: AuthContext, factory_id: str) -> dict:
    authorize(user, factory_id, 'read')
    rows = db.scalars(select(ShippingCustomsDoc).where(
        ShippingCustomsDoc.factory_id == factory_id, ShippingCustomsDoc.read_at == '',
    )).all()
    now = _now()
    for row in rows:
        row.read_at = now
    db.commit()
    return {'marked': len(rows)}


def get_content(db, user: AuthContext, factory_id: str, doc_id: str) -> tuple[str, bytes]:
    authorize(user, factory_id, 'read')
    row = db.scalar(select(ShippingCustomsDoc).where(
        ShippingCustomsDoc.id == doc_id, ShippingCustomsDoc.factory_id == factory_id,
    ))
    if row is None:
        raise HTTPException(404, '资料不存在')
    return row.filename, row.content


def _xls_preview_cell(workbook, cell) -> str:
    if cell.ctype == xlrd.XL_CELL_ERROR:
        return ''
    value = cell.value
    if cell.ctype == xlrd.XL_CELL_DATE:
        value = xlrd.xldate_as_datetime(value, workbook.datemode)
    elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
        value = bool(value)
    style = workbook.xf_list[cell.xf_index]
    number_format = workbook.format_map.get(style.format_key)
    return format_workbook_cell(value, number_format.format_str[:64] if number_format else '')


def preview_workbook(db, user: AuthContext, factory_id: str, doc_id: str) -> dict:
    filename, content = get_content(db, user, factory_id, doc_id)
    if not filename.lower().endswith(('.xls', '.xlsx', '.xlsm')):
        raise HTTPException(422, '无法预览此表格，请下载原文件')
    if len(content) > 20 * 1024 * 1024:
        raise HTTPException(422, '表格过大，请下载原文件')
    try:
        if content.startswith(b'PK'):
            # Mail attachments are untrusted. Bound ZIP expansion and stream worksheet rows.
            with ZipFile(io.BytesIO(content)) as archive:
                if sum(item.file_size for item in archive.infolist()) > 40 * 1024 * 1024:
                    raise HTTPException(422, '表格过大，请下载原文件')
            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True, keep_links=False)
            try:
                visible = [sheet for sheet in workbook.worksheets if sheet.sheet_state == 'visible']
                sheets = [
                    {'name': sheet.title, 'rows': [
                        [format_workbook_cell(cell.value, (cell.number_format or '')[:64]) for cell in row]
                        for row in sheet.iter_rows(max_row=120, max_col=30)
                    ]}
                    for sheet in visible[:10]
                ]
            finally:
                workbook.close()
        else:
            workbook = xlrd.open_workbook(file_contents=content, on_demand=True, formatting_info=True)
            try:
                sheets = []
                for index in range(workbook.nsheets):
                    sheet = workbook.sheet_by_index(index)
                    if sheet.visibility != 0:
                        workbook.unload_sheet(index)
                        continue
                    sheets.append({
                        'name': sheet.name,
                        'rows': [
                            [_xls_preview_cell(workbook, cell) for cell in sheet.row_slice(row, end_colx=30)]
                            for row in range(min(sheet.nrows, 120))
                        ],
                    })
                    workbook.unload_sheet(index)
                    if len(sheets) == 10:
                        break
            finally:
                workbook.release_resources()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, '无法读取此表格，请下载原文件') from exc
    return {'filename': filename, 'sheets': sheets}


def open_doc(db, user: AuthContext, factory_id: str, doc_id: str) -> dict:
    from app.services.file_open import open_bytes
    filename, content = get_content(db, user, factory_id, doc_id)
    path = open_bytes(filename, content)
    return {'opened': True, 'path': path}


def delete_doc(db, user: AuthContext, factory_id: str, doc_id: str) -> dict:
    authorize(user, factory_id, 'write')
    row = db.scalar(select(ShippingCustomsDoc).where(
        ShippingCustomsDoc.id == doc_id, ShippingCustomsDoc.factory_id == factory_id,
    ))
    if row is None:
        raise HTTPException(404, '资料不存在')
    db.delete(row)
    db.commit()
    return {'deleted': True}


def save_doc(db, user: AuthContext, factory_id: str, doc_id: str) -> dict:
    from app.services.shipping_exports import save_shipping_download
    filename, content = get_content(db, user, factory_id, doc_id)
    path = save_shipping_download(factory_id, filename, content)
    return {'saved': True, 'path': path}
