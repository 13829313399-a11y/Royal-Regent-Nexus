"""Run the durable P5 solver outside the business API process."""

import argparse
import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.auth import AuthSession
from app.models.injection_planning import tables as T
from app.services.auth import authenticated_session_user

from . import optimizer_jobs as solver
from .authz import Scope
from .ledger import eq, now

queue = T["solver_dispatch"]
jobs = solver.jobs
join = sa.and_(queue.c.factory_id == jobs.c.factory_id, queue.c.id == jobs.c.id)
logger = logging.getLogger(__name__)


def lease():
    return (
        datetime.now(timezone.utc)
        + timedelta(seconds=settings.injection_optimizer_lease_seconds)
    ).isoformat(timespec="microseconds")


def recover(db):
    moment = now()
    expired = sa.or_(jobs.c.expires_at <= moment, queue.c.lease_until <= moment)
    cancel_pending = sa.and_(jobs.c.state == "cancelling", queue.c.owner.is_(None))
    candidates = db.execute(
        sa.select(jobs.c.factory_id, jobs.c.id, jobs.c.state)
        .select_from(jobs.join(queue, join))
        .where(sa.or_(expired, cancel_pending, jobs.c.slot.is_(None)))
        .with_for_update(of=jobs, skip_locked=True)
        .limit(100)
    ).all()
    for factory, ident, state in candidates:
        still_due = sa.exists(
            sa.select(queue.c.id)
            .where(
                eq(queue, factory, ident),
                sa.or_(queue.c.lease_until <= moment, cancel_pending),
            )
            .correlate(jobs)
        )
        if state in solver.ACTIVE:
            updated = db.execute(
                jobs.update()
                .where(
                    eq(jobs, factory, ident),
                    jobs.c.state == state,
                    sa.or_(jobs.c.expires_at <= moment, still_due),
                )
                .values(
                    state="cancelled" if state == "cancelling" else "timed_out",
                    stage="已取消"
                    if state == "cancelling"
                    else "求解超时或进程中断，可重新计算",
                    slot=None,
                    progress=100,
                    updated_at=moment,
                )
            )
            if not updated.rowcount:
                continue
        db.execute(queue.delete().where(eq(queue, factory, ident)))
    db.commit()


def claim(engine):
    with Session(engine) as db:
        recover(db)
        item = db.execute(
            sa.select(queue.c.factory_id, queue.c.id, queue.c.session_id)
            .select_from(jobs.join(queue, join))
            .where(
                jobs.c.state == "queued",
                jobs.c.expires_at > now(),
                queue.c.owner.is_(None),
            )
            .order_by(jobs.c.created_at, jobs.c.id)
            .limit(1)
            .with_for_update(of=jobs, skip_locked=True)
        ).first()
        if not item:
            return None
        token = uuid4().hex
        taken = db.execute(
            queue.update()
            .where(eq(queue, item.factory_id, item.id), queue.c.owner.is_(None))
            .values(owner=token, lease_until=lease())
        )
        db.commit()
        return (*item, token) if taken.rowcount == 1 else None


def run_once(engine):
    work = claim(engine)
    if not work:
        return False
    factory, ident, session_id, owner = work
    mine = sa.and_(eq(queue, factory, ident), queue.c.owner == owner)
    stop = threading.Event()

    def heartbeat():
        while not stop.wait(max(1, settings.injection_optimizer_lease_seconds / 3)):
            try:
                with engine.begin() as conn:
                    if not conn.execute(
                        queue.update().where(mine).values(lease_until=lease())
                    ).rowcount:
                        return
            except sa.exc.SQLAlchemyError:
                logger.warning("Solver heartbeat could not reach its queue")

    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    try:
        with Session(engine) as db:
            user = authenticated_session_user(
                db,
                db.get(AuthSession, session_id),
                method="POST",
                path="/api/injection-planning/optimizer/jobs",
            )
            scope = Scope(factory, user).require("plan_write")
            job = solver.private_job(db, scope, ident)
            if solver.identity(scope) != job["request"]["auth"]:
                raise HTTPException(403, "当前任职或授权已变更")
        solver.run(engine, scope, ident, session_id)
    except HTTPException as exc:
        with engine.begin() as conn:
            conn.execute(
                jobs.update()
                .where(eq(jobs, factory, ident), jobs.c.state.in_(solver.ACTIVE))
                .values(
                    state="stale",
                    stage=str(exc.detail),
                    slot=None,
                    updated_at=now(),
                    progress=100,
                )
            )
    finally:
        stop.set()
        thread.join()
        # If the process or DB failed before a terminal state, preserve the handoff for lease recovery.
        with engine.begin() as conn:
            terminal = sa.exists(
                sa.select(jobs.c.id).where(
                    eq(jobs, factory, ident), jobs.c.slot.is_(None)
                )
            )
            conn.execute(queue.delete().where(mine, terminal))
    return True


def main():
    parser = argparse.ArgumentParser(description="华兴独立排产求解 Worker")
    parser.add_argument("--once", action="store_true", help="处理一个待运行作业后退出")
    parser.add_argument(
        "--healthcheck", action="store_true", help="核验数据库、队列结构和运行模式"
    )
    args = parser.parse_args()
    from app.db import engine

    if settings.injection_optimizer_dispatch != "worker":
        raise SystemExit("请将 INJECTION_OPTIMIZER_DISPATCH 配置为 worker")
    if not sa.inspect(engine).has_table(queue.name):
        raise SystemExit("独立求解服务需要 0210 数据库结构")
    if args.healthcheck:
        with engine.connect() as conn:
            conn.execute(sa.select(queue.c.id).limit(1)).close()
        return
    while True:
        worked = run_once(engine)
        if args.once:
            return
        if not worked:
            time.sleep(0.5)


if __name__ == "__main__":
    main()
