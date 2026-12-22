"""Immutable, factory-scoped copies of the workbooks issued at lock time."""
import hashlib
import json
from urllib.parse import urlsplit

from fastapi import HTTPException
from sqlalchemy import inspect, select
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.models.fabric_periods import FabricMonthArchive, FabricPeriodEvent
from app.services.fabric_procurement import FACTORY


def available(db):
    return inspect(db.connection()).has_table(FabricMonthArchive.__tablename__)


def lock_failed(reason):
    # Only emitted before commit. The caller rolls the entire lock transaction back.
    return HTTPException(503, detail={'code': 'FABRIC_ARCHIVE_NOT_SAVED',
                                      'message': f'{reason}，本次未锁月，请联系管理员。'})


def public_origin():
    value = settings.fabric_report_public_origin.strip().rstrip('/')
    if not value:
        return ''
    parts = urlsplit(value)
    if (parts.scheme not in ('http', 'https') or not parts.hostname or parts.username is not None
            or parts.path or parts.query or parts.fragment):
        raise ValueError('Invalid fabric report public origin')
    return value


def build(db, snapshot, revision, occurred_at, actor_name):
    from app.services.fabric_month_close import export_pack

    if not available(db):
        raise lock_failed('锁月报表存档尚未升级')
    snapshot['period'].update(locked=True, revision=revision, locked_at=occurred_at, locked_by=actor_name)
    try:
        content = export_pack(snapshot, public_origin(), include_pending=True)
    except Exception as exc:
        raise lock_failed('原版报表生成失败') from exc
    return content, hashlib.sha256(content).hexdigest()


def store(db, request_id, content):
    # Caller owns the factory lock and commits the event and file in one transaction.
    try:
        db.add(FabricMonthArchive(request_id=request_id, content=content))
        db.flush()
    except SQLAlchemyError as exc:
        raise lock_failed('原版报表保存失败') from exc


def download(db, month, revision):
    from app.services.fabric_periods import ready

    if not ready(db):
        raise HTTPException(503, '月结功能尚未升级，请联系管理员。')
    event = db.scalar(select(FabricPeriodEvent).where(
        FabricPeriodEvent.factory_id == FACTORY, FabricPeriodEvent.month == month,
        FabricPeriodEvent.revision == revision, FabricPeriodEvent.action == 'LOCK',
    ))
    if not event:
        raise HTTPException(404, '未找到该账期的锁月版本。')
    checksum = json.loads(event.payload_json).get('archive_sha256')
    if not checksum:
        raise HTTPException(404, '本次锁月时未保存原版报表。')
    if not available(db):
        raise HTTPException(503, '锁月报表存档尚未升级，请联系管理员。')
    archive = db.get(FabricMonthArchive, event.request_id)
    if not archive or hashlib.sha256(archive.content).hexdigest() != checksum:
        raise HTTPException(409, '原版报表缺失或校验失败，请联系管理员核对备份。')
    return archive.content
