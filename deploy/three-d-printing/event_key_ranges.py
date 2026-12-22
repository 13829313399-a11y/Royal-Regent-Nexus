"""Optional locality-preserving continuation of the shadow event key fill."""

import time
from uuid import UUID

import event_index_batches as batches
import event_migration as m

# Part of the resumable format. A window stays fixed through all 64 prefixes.
PAGES = 4096
PREFIXES = 64
WIDTH = (1 << 128) // PREFIXES
PHASE = "keys_4096_64"


def step(c):
    s = m.status(c)
    part = s["cursor_page"]
    m.require(
        (s["phase"] == "filling" and part == 0)
        or (s["phase"] == PHASE and 0 < part < PREFIXES),
        "not on a key checkpoint",
    )
    m.require(
        m.one(
            c,
            f"SELECT pos=pages AND copied=%s FROM {batches.PROGRESS} WHERE kind='hot'",
            (s["hot"],),
        ),
        "finish hot rows first",
    )
    src = "rr3d_heap." + m.KEY
    low, pages, count = c.execute(f"""SELECT pos,pages,copied FROM {batches.PROGRESS}
        WHERE kind='keys' AND source_oid='{src}'::regclass AND target_oid='{m.K}'::regclass
          AND source_file=pg_relation_filenode('{src}') AND pages=pg_relation_size('{src}')/8192
        FOR UPDATE""").fetchone()
    if low == pages:
        m.require(count == s["cold"] and part == 0, "key total mismatch")
        return None
    high = min(low + PAGES, pages)
    lower = UUID(int=part * WIDTH)
    upper = UUID(int=(part + 1) * WIDTH - 1)
    n, written, diff = c.execute(
        f"""
        WITH original AS MATERIALIZED (
            SELECT id,block_id FROM {src}
            WHERE ctid >= %s::tid AND ctid < %s::tid AND id BETWEEN %s AND %s
        ), inserted AS (
            INSERT INTO {m.K}(id,block_id) SELECT id,block_id FROM original ORDER BY id
            RETURNING id,block_id
        ), differences AS (
            (SELECT * FROM original EXCEPT ALL SELECT * FROM inserted)
            UNION ALL
            (SELECT * FROM inserted EXCEPT ALL SELECT * FROM original)
        )
        SELECT (SELECT count(*) FROM original), (SELECT count(*) FROM inserted),
               (SELECT count(*) FROM differences)""",
        (f"({low},0)", f"({high},0)", lower, upper),
    ).fetchone()
    m.require(
        n == written and diff == 0 and count + n <= s["cold"], "key comparison failed"
    )
    part = (part + 1) % PREFIXES
    # Advance pages only once every UUID prefix in the current window has committed.
    c.execute(
        f"UPDATE {batches.PROGRESS} SET pos=%s,copied=copied+%s WHERE kind='keys'",
        (low if part else high, n),
    )
    c.execute(
        f"UPDATE {m.STATE} SET phase=%s,cursor_page=%s",
        (PHASE if part else "filling", part),
    )
    return low, high, part, count + n, s["cold"]


def run(c, permit=lambda: None, steps=None, pause=0.24):
    c.execute("SET search_path=public,pg_catalog")
    c.execute("SET lock_timeout='300ms'")
    c.execute("SET statement_timeout='40s'")
    c.execute("SET idle_in_transaction_session_timeout='45s'")
    c.execute("SET max_parallel_workers_per_gather=0")
    c.execute("SET work_mem='24MB'")
    c.execute("SET jit=off")
    m.require(m.one(c, "SELECT pg_try_advisory_lock(%s)", (m.LOCK,)), "busy")
    try:
        i = 0
        while steps is None or i < steps:
            permit()
            with c.transaction():
                c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                result = step(c)
            i += 1
            if i % 16 == 1 or i == steps or not result or result[2] == 0:
                print(int(time.time()), "range", result, flush=True)
            if result is None:
                break
            time.sleep(pause)
    finally:
        c.execute("SELECT pg_advisory_unlock(%s)", (m.LOCK,))
