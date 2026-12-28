"""One private archive per Nexus factory. Never adopt an unscoped legacy database."""
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
import hashlib
import json
import re
from functools import lru_cache

from app.core.config import settings
from app.services.identity_catalog import FACTORIES
from .business import Problem, factory_ids_match, fold, iso_day, string
from .history import retain
from .repository import INDEX_SCHEMA, evaluation_rows

BASE, HISTORY = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8").split("-- schema v2")
SCHEMA = BASE + INDEX_SCHEMA + ";CREATE TABLE archive_scope(factory_id TEXT PRIMARY KEY);"


def apply(db, sql):
    for statement in sql.split(";"):
        if statement.strip():
            db.execute(statement)


def install_history(db):
    apply(db, HISTORY)
    for table in ("record_revisions", "revision_media", "sync_changes"):
        for op in ("UPDATE", "DELETE"):
            db.execute(f"""CREATE TRIGGER protect_{table}_{op} BEFORE {op} ON {table}
                BEGIN SELECT RAISE(ABORT,'append only'); END""")
    db.execute("PRAGMA user_version=2")


def structure(db):
    return {tuple(row) for row in db.execute(
        "SELECT name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' AND sql IS NOT NULL")}


@lru_cache(maxsize=2)
def expected(version):
    with closing(sqlite3.connect(":memory:")) as reference:
        apply(reference, SCHEMA)
        if version == 2:
            install_history(reference)
        return structure(reference)


def check(db, factory_id, version):
    if version not in (1, 2) or structure(db) != expected(version):
        raise Problem(503, "未知档案结构或版本")
    if [r[0] for r in db.execute("SELECT factory_id FROM archive_scope")] != [factory_id]:
        raise Problem(503, "档案厂区不匹配")


def upgrade(db, folder, factory_id):
    """Explicit, offline operation on a verified copy. No migration on HTTP access."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        check(db, factory_id, version)
        if version == 2:
            return
        if folder.name != factory_id or db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise Problem(503, "厂库完整性异常")
        # A missing owner would let the next writer claim a pre-existing private object.
        for rid, actor in db.execute("""SELECT items.id,o.actor FROM (
                SELECT id FROM drafts UNION SELECT id FROM records UNION SELECT record_id FROM media
            ) items LEFT JOIN owners o ON items.id=o.id"""):
            if not string(rid) or not string(actor):
                raise Problem(503, "档案缺少登记人归属")
        for digest, size in db.execute("SELECT DISTINCT digest,bytes FROM media"):
            if not re.fullmatch("[0-9a-f]{64}", digest or ""):
                raise Problem(503, "照片摘要无效")
            original, thumb = folder/(digest+".hd"), folder/(digest+".thumb")
            if (not original.is_file() or not thumb.is_file() or not thumb.stat().st_size
                    or original.stat().st_size != size or hashlib.sha256(original.read_bytes()).hexdigest() != digest):
                raise Problem(503, "照片缺失或摘要不匹配")
        for rid, raw in db.execute("SELECT id,body FROM drafts"):
            record = json.loads(raw)["record"]
            rating = record.get("rating") or {}
            if (record["id"] != rid or not factory_ids_match(record, factory_id)
                    or rating.get("factory") not in (None, FACTORIES[factory_id])
                    or record.get("factory") != FACTORIES[factory_id] or any(
                        not db.execute("SELECT 1 FROM media WHERE record_id=? AND id=?",
                                       (rid, photo["id"])).fetchone() for photo in record.get("photos", []))):
                raise Problem(503, f"草稿 {rid} 归属或照片异常")
        install_history(db)
        if db.execute("""SELECT 1 FROM evaluation_lookup e LEFT JOIN records r ON r.id=e.id
                         WHERE r.id IS NULL LIMIT 1""").fetchone():
            raise Problem(503, "评分索引缺少对应记录")
        rows = db.execute("""SELECT r.id,r.rev,r.body,s.id,s.scope,a.day,a.created,a.supplier_id,t.rowid
            FROM records r LEFT JOIN supplier_arrivals x ON x.record_id=r.id
            LEFT JOIN suppliers s ON s.id=x.supplier_id
            LEFT JOIN arrival_lookup a ON a.id=r.id LEFT JOIN record_terms t ON t.rowid=a.rowid""")
        for rid, rev, body, sid, scope, day, created, indexed, term in rows:
            r = json.loads(body)
            rating = r.get("rating") or {}
            evaluations = {tuple(row) for row in db.execute("SELECT * FROM evaluation_lookup WHERE id=?", (rid,))}
            if (not sid or indexed != sid or term is None or not isinstance(rev, int) or rev < 1
                    or scope != FACTORIES[factory_id] or r.get("id") != rid or r.get("factory") != scope
                    or not factory_ids_match(r, factory_id) or rating.get("factory") not in (None, scope)
                    or day != iso_day(r.get("date")) or created != string(r.get("createdAt"))
                    or (rating.get("state") == "submitted" and not any(row[1] == "rating" for row in evaluations))
                    or evaluations != set(evaluation_rows(r, sid))):
                raise Problem(503, f"记录 {rid} 归属、索引或评分待核")
            retain(db, rid, sid)
        if db.execute("""SELECT 1 FROM records r LEFT JOIN record_revisions v
                ON v.record_id=r.id AND v.rev=r.rev AND v.body=r.body WHERE v.rev IS NULL""").fetchone():
            raise Problem(503, "升级前后版本不一致")
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise Problem(503, "升级后完整性异常")
        check(db, factory_id, 2)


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
                    apply(db, SCHEMA)
                    db.execute("INSERT INTO archive_scope VALUES (?)", (factory_id,))
                    install_history(db)
        if db.execute("PRAGMA user_version").fetchone()[0] != 2:
            raise Problem(503, "档案需要独立副本升级核验")
        check(db, factory_id, 2)
        yield db, folder
