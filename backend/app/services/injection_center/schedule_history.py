"""Live floor history starts after this plant's last whole-schedule clear."""

from sqlalchemy import func, select

from app.models.injection_center import Change, Release

CLEAR = "schedule-clear"


def last_clear(factory):
    # Keep the boundary in the immutable journal. Restoring an earlier draft
    # (possibly with the same line IDs) must never bring a release back to life.
    return (
        select(func.coalesce(func.max(Change.version), 0))
        .where(Change.factory == factory, Change.kind == CLEAR)
        .correlate(None)
        .scalar_subquery()
    )


def releases(factory):
    return select(Release).where(
        Release.factory == factory, Release.version > last_clear(factory)
    )


def release(db, factory):
    return db.scalar(releases(factory).order_by(Release.version.desc()).limit(1))
