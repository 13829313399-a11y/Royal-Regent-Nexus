"""Four-site carton intake. A daily comparison never imports a file or places orders."""
import asyncio
import json
import logging
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError, TimeoutError as PoolTimeout

from app.core.time import business_now
from app.models.carton_procurement import CartonAuditEvent as Event
from app.services.carton_schedule_handoff import CATEGORIES, handoff_check
from app.services.carton_sites import CARTON_SITES

logger = logging.getLogger(__name__)
ENTITY = "carton_handoff_monitor"
CHECKED = "CARTON_HANDOFF_CHECKED"
FAILED = "CARTON_HANDOFF_CHECK_FAILED"
DAILY_ATTEMPTS = 3
DELAYS = (0.25, 1.0)


def transient(error):
    if isinstance(error, HTTPException):
        # A 504 here means the original file job's deadline has expired.
        return error.status_code in {429, 502, 503}
    if isinstance(error, OperationalError):
        code = getattr(error.orig, "sqlstate", None) or getattr(error.orig, "pgcode", None)
        return (error.connection_invalidated or code in {"40001", "40P01", "55P03"}
                or getattr(error.orig, "sqlite_errorcode", None) in {5, 6})
    return isinstance(error, (ConnectionError, TimeoutError, PoolTimeout))


def event(factory, kind, key, detail, *, identifier=None):
    return Event(id=identifier or uuid4().hex, factory_id=factory, event_type=kind,
                 entity_type=ENTITY, entity_id=key, actor_user_id="system", actor_name="排期收件检查",
                 created_at=business_now().isoformat(timespec="seconds"), detail_json=json.dumps(detail))


def log_failure(db, factory, key, error, attempt):
    # Roll back the failed intake first. Never store source bytes, credentials or exception text.
    db.rollback()
    try:
        db.add(event(factory, "CARTON_HANDOFF_FAILED", key,
                     dict(attempt=attempt, status=getattr(error, "status_code", None), transient=transient(error))))
        db.commit()
    except Exception:
        db.rollback()
        logger.warning("Unable to record carton intake failure for %s", factory)


async def deliver(db, factory, key, send, refresh):
    """Retry only within the original authenticated request and its file-job budget."""
    from app.services.customer_order_carton_schedule import StaleSchedule
    for index in range(len(DELAYS) + 1):
        try:
            if index:
                refresh()
            return await send(bool(index))
        except StaleSchedule:
            raise
        except Exception as error:
            if factory not in CARTON_SITES:
                raise
            log_failure(db, factory, key, error, index + 1)
            if index == len(DELAYS) or not transient(error):
                raise
            await asyncio.sleep(DELAYS[index])


def checks(factory):
    return select(Event).where(Event.factory_id == factory, Event.entity_type == ENTITY,
                               Event.event_type.in_((CHECKED, FAILED)))


def last_check(db, factory):
    row = db.scalar(checks(factory).order_by(Event.sequence.desc()).limit(1))
    if not row:
        return {"status": "PENDING"}
    if row.event_type == FAILED:
        return dict(status="FAILED", checked_at=row.created_at)
    counts = json.loads(row.detail_json)["counts"]
    return dict(status="SUCCESS", checked_at=row.created_at, counts={k: counts[k] for k in CATEGORIES})


def check_factory(sessions, factory, now):
    if factory not in CARTON_SITES:
        raise ValueError("Unknown carton site")
    day = now.date().isoformat()
    with sessions() as db:
        previous = list(db.scalars(checks(factory).where(Event.entity_id == day)))
        if any(item.event_type == CHECKED for item in previous) or len(previous) >= DAILY_ATTEMPTS:
            return
        attempt = len(previous) + 1
        db.rollback()
        try:
            if db.get_bind().dialect.name == "postgresql":
                db.connection(execution_options={"isolation_level": "REPEATABLE READ", "postgresql_readonly": True})
            elif db.get_bind().dialect.name == "sqlite":
                db.connection().exec_driver_sql("BEGIN")
            result = handoff_check(db, factory, limit=0)
            counts = {k: result["counts"][k] for k in CATEGORIES}
            kind, detail = CHECKED, dict(counts=counts, attempt=attempt)
        except Exception:
            logger.warning("Carton daily comparison failed for %s on attempt %s", factory, attempt)
            kind, detail = FAILED, dict(attempt=attempt)
        finally:
            db.rollback()
        # Multiple API processes may scan, but only one can publish this attempt.
        stamp = f"carton-check:{factory}:{day}:{attempt}"
        db.add(event(factory, kind, day, detail, identifier=stamp))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            if not db.scalar(select(Event.id).where(Event.id == stamp)):
                raise


async def worker():
    from app.db import SessionLocal
    while True:
        for factory in sorted(CARTON_SITES):
            now = business_now()
            if now.hour < 9:
                break
            try:
                await asyncio.to_thread(check_factory, SessionLocal, factory, now)
            except Exception:
                logger.warning("Carton daily check unavailable for %s", factory)
        await asyncio.sleep(600)
