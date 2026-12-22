"""Build the migration's shadow indexes without a full hot-table sort.

The public event relation never moves here. Refill empty indexed shadow relations
from the verified scratch heaps, committing a checkpoint only after comparing
every column. Leave scratch heaps in place through cutover and acceptance.
"""

import json
import time

import event_migration as m
from psycopg import sql

PROGRESS = "rr3d_stage.index_fill"
PAIRS = {"hot": (m.HOT, m.DST), "keys": (m.KEY, m.K)}


def prepare(c, s):
    m.require(
        s["phase"] == "index" and s["cursor_page"] == 0, "need unindexed shadow copy"
    )
    m.require(
        m.one(c, "select to_regnamespace('rr3d_heap') is null"), "old scratch exists"
    )
    c.execute("CREATE SCHEMA rr3d_heap")
    c.execute(f"""CREATE TABLE {PROGRESS} (
        kind text PRIMARY KEY, source_oid oid NOT NULL, source_file oid NOT NULL,
        target_oid oid NOT NULL, pages bigint NOT NULL, pos bigint NOT NULL DEFAULT 0,
        copied bigint NOT NULL DEFAULT 0)""")
    for kind, (table, dest) in PAIRS.items():
        m.require(
            not m.one(
                c,
                f"""SELECT EXISTS(SELECT 1 FROM pg_index WHERE indrelid='{dest}'::regclass)
            OR EXISTS(SELECT 1 FROM pg_constraint WHERE confrelid='{dest}'::regclass)""",
            ),
            "unexpected inbound reference or index",
        )
        src = "rr3d_heap." + table
        c.execute(f"ALTER TABLE {dest} SET SCHEMA rr3d_heap")
        c.execute(f"CREATE TABLE {dest} (LIKE {src} INCLUDING ALL EXCLUDING INDEXES)")
        refs = list(
            c.execute(f"""SELECT conname,pg_get_constraintdef(oid) FROM pg_constraint
             WHERE conrelid='{src}'::regclass AND contype='f' AND convalidated""")
        )
        m.require(len(refs) == (2 if kind == "hot" else 1), "incomplete references")
        for name, definition in refs:
            c.execute(
                sql.SQL("ALTER TABLE {} ADD CONSTRAINT {} {}").format(
                    sql.SQL(dest), sql.Identifier(name), sql.SQL(definition)
                )
            )
        if kind == "keys":
            c.execute(f"COMMENT ON TABLE {dest} IS 'rr-three-d-events-zstd-v1'")
        m.require(
            m.definition(c, src) == m.definition(c, dest), "scratch constraints changed"
        )
        c.execute(
            f"""INSERT INTO {PROGRESS}(kind,source_oid,source_file,target_oid,pages)
           SELECT %s,'{src}'::regclass,pg_relation_filenode('{src}'),'{dest}'::regclass,
                  pg_relation_size('{src}')/8192""",
            (kind,),
        )
    # Build the same seven hot/key indexes using empty relations, one DDL transaction.
    for i in (0, 1, 2, 3, 4, 5, 9):
        c.execute(m.INDEXES[i])
    m.require(m.definition(c, m.SRC) == m.definition(c, m.DST), "different hot layout")
    c.execute(f"UPDATE {m.STATE} SET phase='filling'")


def fill(c, kind, expected, batch):
    table, dest = PAIRS[kind]
    src = "rr3d_heap." + table
    low, pages, count = c.execute(
        f"""SELECT pos,pages,copied FROM {PROGRESS}
        WHERE kind=%s AND source_oid='{src}'::regclass AND target_oid='{dest}'::regclass
          AND source_file=pg_relation_filenode('{src}') AND pages=pg_relation_size('{src}')/8192
        FOR UPDATE""",
        (kind,),
    ).fetchone()
    if low == pages:
        m.require(count == expected, "indexed heap count mismatch")
        return None
    high = min(low + batch, pages)
    n, inserted, diff = c.execute(
        f"""
        WITH original AS MATERIALIZED (
            SELECT * FROM {src} WHERE ctid>=%s::tid AND ctid<%s::tid
        ), inserted AS (
            INSERT INTO {dest} SELECT * FROM original ORDER BY id RETURNING *
        ), differences AS (
            (SELECT * FROM original EXCEPT ALL SELECT * FROM inserted)
            UNION ALL
            (SELECT * FROM inserted EXCEPT ALL SELECT * FROM original)
        )
        SELECT (SELECT count(*) FROM original), (SELECT count(*) FROM inserted),
               (SELECT count(*) FROM differences)""",
        (f"({low},0)", f"({high},0)"),
    ).fetchone()
    m.require(
        diff == 0 and n == inserted and count + n <= expected, "indexed row mismatch"
    )
    c.execute(
        f"UPDATE {PROGRESS} SET pos=%s,copied=copied+%s WHERE kind=%s", (high, n, kind)
    )
    return kind, high, pages, count + n, expected


def advance(c, hot_pages, key_pages):
    s = m.status(c)
    if s["phase"] == "index":
        if s["cursor_page"] >= 10:
            m.require(
                m.one(c, f"SELECT count(*) FROM {PROGRESS} WHERE pos=pages") == 2,
                "incomplete fill",
            )
            return None
        prepare(c, s)
        return ("prepared",)
    m.require(s["phase"] == "filling", "wrong phase")
    result = fill(c, "hot", s["hot"], hot_pages) or fill(
        c, "keys", s["cold"], key_pages
    )
    if result:
        return result
    i = s["cursor_page"]
    if i < 3:
        c.execute(m.INDEXES[6 + i])
        c.execute(f"UPDATE {m.STATE} SET cursor_page=cursor_page+1")
        return "block_index", i + 1
    m.require(m.definition(c, m.SRC) == m.definition(c, m.DST), "layout drift")
    m.require(
        m.one(c, f"SELECT obj_description('{m.K}'::regclass,'pg_class')")
        == m.cold.VERSION,
        "key version",
    )
    c.execute(f"UPDATE {m.STATE} SET phase='index',cursor_page=10")
    return None


def run(c, permit=lambda: None, hot_pages=384, key_pages=96, pause=0.20, steps=None):
    m.require(
        1 <= hot_pages <= 1024 and 1 <= key_pages <= 256 and pause >= 0, "bad limits"
    )
    c.execute("SET search_path=public,pg_catalog")
    c.execute("SET lock_timeout='300ms'")
    c.execute("SET statement_timeout='40s'")
    c.execute("SET idle_in_transaction_session_timeout='45s'")
    c.execute("SET max_parallel_workers_per_gather=0")
    c.execute("SET max_parallel_maintenance_workers=0")
    c.execute("SET jit=off")
    c.execute("SET work_mem='24MB'")
    m.require(m.one(c, "SELECT pg_try_advisory_lock(%s)", (m.LOCK,)), "busy")
    try:
        n = 0
        while steps is None or n < steps:
            permit()
            with c.transaction():
                c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                progress = advance(c, hot_pages, key_pages)
            n += 1
            if n % 40 == 1 or not progress or len(progress) < 3 or n == steps:
                print(int(time.time()), "fill", json.dumps(progress), flush=True)
            if not progress:
                break
            time.sleep(pause)
    finally:
        c.execute("SELECT pg_advisory_unlock(%s)", (m.LOCK,))
