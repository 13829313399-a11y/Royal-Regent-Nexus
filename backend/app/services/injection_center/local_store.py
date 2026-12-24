"""Open the existing local scheduling database without running application bootstrap."""

import sqlite3
from pathlib import Path

from sqlalchemy import Engine, create_engine
from sqlalchemy.pool import NullPool

from app.core.config import BACKEND_DIR, settings
from app.models.injection_center import Change, Draft, Master, Release, Shipment, Shot

TRIAL_DATABASE = BACKEND_DIR.parent / ".local-dev" / "injection-trial.db"


def is_local_trial(db) -> bool:
    """Both local launch modes must be connected to this worktree's trial file."""
    if (
        settings.app_env.strip().lower() not in {"development", "local"}
        or not settings.injection_center_store
        or db.get_bind().dialect.name != "sqlite"
    ):
        return False
    # The dedicated engine uses a creator, so its SQLAlchemy URL has no filename.
    # Check the actual main file, never an attached database or a client flag.
    files = db.connection().exec_driver_sql("PRAGMA database_list")
    return any(
        name == "main"
        and Path(path) == TRIAL_DATABASE
        and Path(path).resolve() == TRIAL_DATABASE
        for _, name, path in files
    )


def _check_schema(conn: sqlite3.Connection) -> None:
    for model in (Draft, Master, Shot, Change, Release, Shipment):
        table = model.__table__
        fields = conn.execute(f"PRAGMA table_info({table.name})").fetchall()
        columns = {row[1] for row in fields}
        primary = [row[1] for row in sorted(fields, key=lambda r: r[5]) if row[5]]
        if (
            not columns.issuperset(table.columns.keys())
            or primary != table.primary_key.columns.keys()
        ):
            raise sqlite3.OperationalError("Incompatible local scheduling table")

    # The two unique keys protect stale writes and retries across concurrent sessions.
    keys = {
        tuple(
            row[0]
            for row in conn.execute("SELECT name FROM pragma_index_info(?)", (name,))
        )
        for (name,) in conn.execute(
            'SELECT name FROM pragma_index_list(?) WHERE "unique" = 1 AND partial = 0',
            (Change.__tablename__,),
        )
    }
    if not {("factory", "version"), ("factory", "key")} <= keys:
        raise sqlite3.OperationalError("Missing local schedule revision or request key")


def local_schedule_engine(path: Path) -> Engine:
    def connect():
        # Recheck on each connection so removing or replacing the file cannot
        # silently create an empty schedule or leave us writing an old file.
        if path.resolve() != path or not path.is_file():
            raise sqlite3.OperationalError("Local scheduling database unavailable")
        conn = sqlite3.connect(
            path.as_uri() + "?mode=rw", uri=True, timeout=30, check_same_thread=False
        )
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            _check_schema(conn)
        except Exception:
            conn.close()
            raise
        return conn

    return create_engine("sqlite://", creator=connect, poolclass=NullPool)
