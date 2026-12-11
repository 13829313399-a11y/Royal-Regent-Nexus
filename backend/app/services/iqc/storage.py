"""One private archive per Nexus factory. Never adopt an unscoped legacy database."""
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3

from app.core.config import settings
from .business import Problem, fold
from .repository import INDEX_SCHEMA

SCHEMA = Path(__file__).with_name("schema.sql").read_text() + INDEX_SCHEMA


@contextmanager
def archive(factory_id):
    root = settings.iqc_archive_dir
    if root is None or not root.is_absolute():
        raise Problem(503, "未配置供应商质量私有存储")
    folder = root / factory_id
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(sqlite3.connect(folder / "archive.sqlite3", timeout=15)) as db:
        db.row_factory = sqlite3.Row
        db.create_function("fold", 1, fold, deterministic=True)
        if not db.execute("PRAGMA user_version").fetchone()[0]:
            db.execute("PRAGMA journal_mode=WAL")
            with db:
                db.execute("BEGIN IMMEDIATE")
                if not db.execute("PRAGMA user_version").fetchone()[0]:
                    if db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
                        raise Problem(503, "未知历史库，请先核实归属")
                    for statement in SCHEMA.split(";"):
                        if statement.strip():
                            db.execute(statement)
                    db.execute("CREATE TABLE archive_scope(factory_id TEXT PRIMARY KEY)")
                    db.execute("INSERT INTO archive_scope VALUES (?)", (factory_id,))
                    db.execute("PRAGMA user_version=1")
        scope = db.execute("SELECT factory_id FROM archive_scope").fetchall()
        if (db.execute("PRAGMA user_version").fetchone()[0] != 1
                or [row[0] for row in scope] != [factory_id]):
            raise Problem(503, "供应商档案版本或厂区不匹配")
        yield db, folder
