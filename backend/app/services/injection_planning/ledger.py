from datetime import datetime, timezone
import hashlib
import json
from uuid import uuid4

from fastapi import HTTPException
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from app.models.injection_planning import tables as T


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def uid():
    return uuid4().hex


def digest(data):
    return hashlib.sha256(
        json.dumps(
            data, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode()
    ).hexdigest()


def epoch(scope):
    return int((scope.user.identity or {}).get("employment_epoch") or 0)


def eq(table, factory, ident):
    return (table.c.factory_id == factory) & (table.c.id == ident)


def find(db, name, factory, ident, *, lock=False):
    t = T[name]
    q = sa.select(t).where(eq(t, factory, ident))
    row = db.execute(q.with_for_update() if lock else q).mappings().first()
    if row is None:
        raise HTTPException(404, "本厂记录不存在")
    return row


def insert(db, name, factory, **values):
    ident = values.pop("id", None) or uid()
    db.execute(T[name].insert().values(factory_id=factory, id=ident, **values))
    return ident


def revision(db, factory):
    return db.execute(
        sa.select(T["factories"].c.revision).where(T["factories"].c.id == factory)
    ).scalar_one()


def page(db, rows, offset, limit):
    return {
        "data": [
            dict(row) for row in db.execute(rows.offset(offset).limit(limit)).mappings()
        ],
        "pagination": {"offset": offset, "limit": limit},
    }


def receipt(db, scope, operation):
    t = T["receipts"]
    return (
        db.execute(
            sa.select(t).where(
                t.c.factory_id == scope.factory,
                t.c.actor == scope.user.id,
                t.c.epoch == epoch(scope),
                t.c.operation_id == operation,
            )
        )
        .mappings()
        .first()
    )


def receipt_result(scope, record):
    scope.require(record["action"], *record["result"]["extra_actions"])
    return record["result"]["data"]


def command(db, scope, action, body, target, apply, verify=None, extras=()):
    initial_extras = () if callable(extras) else extras
    scope.require(action, *initial_extras)
    f = scope.factory
    fingerprint = digest(
        [action, target, body.model_dump(mode="json", exclude_unset=True)]
    )
    try:
        # Serialize before testing receipts. SQLite obtains a writer reservation
        # from this no-op update; PostgreSQL locks the factory row until commit.
        ft = T["factories"]
        locked = db.execute(
            ft.update()
            .where(ft.c.id == f)
            .values(revision=ft.c.revision)
            .returning(ft.c.revision)
        ).scalar_one()
        if verify:
            scope = verify(scope)
            scope.require(action, *initial_extras)
        old = receipt(db, scope, body.operation_id)
        if old:
            authorized_result = receipt_result(scope, old)
            if old["fingerprint"] != fingerprint:
                raise HTTPException(409, "操作号已用于其他内容")
            db.rollback()
            return authorized_result
        extras = extras() if callable(extras) else extras
        scope.require(action, *extras)
        if locked != body.expected_revision:
            raise HTTPException(409, "厂区资料已更新，请重新载入并核对")
        result = apply(locked + 1)
        audit_detail = result.pop("_audit", None)
        result.update(revision=locked + 1, operation_id=body.operation_id)
        db.execute(ft.update().where(ft.c.id == f).values(revision=locked + 1))
        insert(
            db,
            "audit",
            f,
            actor=scope.user.id,
            action=action,
            subject=target[:96],
            reason=body.reason,
            recorded_at=now(),
            revision=locked + 1,
        )
        insert(
            db,
            "receipts",
            f,
            actor=scope.user.id,
            epoch=epoch(scope),
            operation_id=body.operation_id,
            fingerprint=fingerprint,
            action=action,
            result={
                "data": result,
                "extra_actions": list(extras),
                "audit": audit_detail,
            },
            recorded_at=now(),
        )
        db.commit()
        return result
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            409, "业务身份、实体归属或接管事实已存在，请重新核对"
        ) from exc
    except BaseException:
        db.rollback()
        raise
