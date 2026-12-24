"""Explicit 3D event migration. PostgreSQL only. No action on import or API start.

One operator, one isolated schema, bounded repeatable-read page ranges. Regular
vacuum can prune dead tuples but cannot move a committed live tuple to a new
page. Capture all concurrent DML and reject relfilenode changes and cold edits.
"""

import argparse
import hashlib
import json
import os
import sys
import time
from collections import defaultdict
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from app.services import three_d_event_archive as cold

ROOT = Path(__file__).resolve().parent
HOT = "three_d_printing_printer_state_events"
BLOCK = cold.Block.__tablename__
KEY = cold.Key.__tablename__
SRC = "public." + HOT
DST = "rr3d_stage." + HOT
B = "rr3d_stage." + BLOCK
K = "rr3d_stage." + KEY
COLS = ",".join(cold.Event._fields)
FIELDS = ",".join(cold.Encoded._fields)
STATE = "rr3d_stage.progress"
DELTA = "rr3d_stage.delta"
LOCK = 531603708
INDEXES = [
    f"ALTER TABLE {DST} ADD CONSTRAINT {HOT}_pkey PRIMARY KEY(id)",
    f"ALTER TABLE {DST} ADD CONSTRAINT uq_3d_event_id_factory UNIQUE(id,factory_id)",
    f"ALTER TABLE {DST} ADD CONSTRAINT uq_3d_event_session_sequence UNIQUE(printer_id,connection_session_id,sequence)",
    f"CREATE INDEX ix_3d_event_printer_observed ON {DST}(factory_id,printer_id,observed_at)",
    f"CREATE INDEX ix_3d_event_printer_received ON {DST}(factory_id,printer_id,received_at)",
    f"CREATE INDEX ix_3d_event_analytics ON {DST}(factory_id,machine_no,observed_at) INCLUDE(state,error_code,temperatures_json)",
    f"CREATE INDEX ix_3d_block_session ON {B}(printer_id,session_id)",
    f"CREATE INDEX ix_3d_block_recent ON {B}(factory_id,printer_id,last_received)",
    f"CREATE INDEX ix_3d_block_clock ON {B}(factory_id,machine_no,hour_at)",
    f"ALTER TABLE {K} ADD CONSTRAINT {KEY}_pkey PRIMARY KEY(id)",
    f"ANALYZE {DST}",
    f"ANALYZE {B}",
    f"ANALYZE {K}",
]
PINS = """
SELECT source_event_id FROM public.three_d_printing_inventory_movements
UNION ALL SELECT result_evidence_json::jsonb#>>'{ack,event_id}' FROM public.three_d_printing_printer_commands
UNION ALL SELECT status_payload_json::jsonb#>>'{connector,last_state_event_id}' FROM public.three_d_printing_printers
UNION ALL SELECT recent.id FROM public.three_d_printing_printers p CROSS JOIN LATERAL (
    SELECT id FROM public.three_d_printing_printer_state_events e
    WHERE e.factory_id=p.factory_id AND e.printer_id=p.id ORDER BY received_at DESC LIMIT 100
) recent
"""
AUDIT = """SELECT detail_json::jsonb->>'event_id' FROM public.three_d_printing_audit_events
           WHERE detail_json LIKE '%%"event_id"%%' AND """


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def one(c, sql, args=None):
    row = c.execute(sql, args).fetchone()
    require(row is not None, "no result")
    return row[0]


def status(c, *, guarded=True):
    with c.cursor(row_factory=dict_row) as cur:
        s = cur.execute(f"SELECT * FROM {STATE}").fetchone()
    require(s and s["singleton"], "missing progress")
    if guarded:
        require(
            one(
                c,
                f"""SELECT source_oid='{SRC}'::regclass AND source_file=pg_relation_filenode('{SRC}')
                        AND EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid=source_oid
                            AND tgname='rr3d_event_change' AND tgenabled='O'
                            AND tgfoid='rr3d_stage.changed()'::regprocedure) FROM {STATE}""",
            ),
            "source/trigger changed",
        )
    return s


def definition(c, table):
    return sorted(
        r[0]
        for r in c.execute(
            """
        SELECT split_part(pg_get_indexdef(indexrelid),' USING ',2)
               || ':' || indisprimary::text || ':' || indisunique::text
        FROM pg_index WHERE indrelid=%s::regclass AND indisvalid AND indisready
        UNION ALL SELECT conname || ':' || pg_get_constraintdef(oid)
        FROM pg_constraint WHERE conrelid=%s::regclass AND convalidated
    """,
            (table, table),
        )
    )


def start(c):
    require(one(c, "SHOW block_size") == "8192", "unexpected page size")
    require(
        one(c, "SHOW server_version_num").startswith("16"),
        "rehearse PostgreSQL 16 first",
    )
    require(
        one(
            c,
            f"SELECT to_regclass('public.{BLOCK}') IS NULL AND to_regclass('public.{KEY}') IS NULL"
            " AND to_regnamespace('rr3d_retired') IS NULL",
        ),
        "existing archive",
    )
    require(
        one(
            c,
            "SELECT count(*) FROM public.three_d_printing_printers WHERE factory_id<>'huakang-a'",
        )
        == 0,
        "unexpected factory",
    )
    require(
        tuple(
            a[0]
            for a in c.execute(f"""SELECT attname FROM pg_attribute
           WHERE attrelid='{SRC}'::regclass AND NOT attisdropped AND attnum>0 ORDER BY attnum""")
        )
        == cold.Event._fields,
        "source columns changed",
    )
    require(
        one(c, f"SELECT count(*) FROM pg_constraint WHERE confrelid='{SRC}'::regclass")
        == 1,
        "unexpected inbound references",
    )
    require(
        not one(
            c,
            f"""SELECT EXISTS(SELECT 1 FROM pg_trigger WHERE tgrelid='{SRC}'::regclass
                             AND NOT tgisinternal)""",
        ),
        "unexpected source trigger",
    )
    require(
        one(
            c,
            f"""SELECT relowner=current_user::regrole AND relacl IS NULL AND NOT relrowsecurity
                        AND NOT relispartition AND relkind='r' FROM pg_class WHERE oid='{SRC}'::regclass""",
        ),
        "preserve custom grants, policies and ownership first",
    )
    c.execute((ROOT / "event_stage.sql").read_text(encoding="utf-8"))
    return status(c)


def pin(c, s, pages):
    low = s["cursor_page"]
    high = min(low + pages, s["audit_pages"])
    if high > low:
        c.execute(
            "INSERT INTO rr3d_stage.pins SELECT id FROM ("
            + AUDIT
            + "ctid >= %s::tid AND ctid < %s::tid) a(id) WHERE id IS NOT NULL ON CONFLICT DO NOTHING",
            (f"({low},0)", f"({high},0)"),
        )
    if high == s["audit_pages"]:
        c.execute(
            "INSERT INTO rr3d_stage.pins SELECT id FROM ("
            + PINS
            + ") a(id) WHERE id IS NOT NULL ON CONFLICT DO NOTHING"
        )
        c.execute(f"UPDATE {STATE} SET phase='copy',cursor_page=0")
    else:
        c.execute(f"UPDATE {STATE} SET cursor_page=%s", (high,))


def blocks(events, pinned, cutoff):
    groups = defaultdict(list)
    hot = []
    for row in events:
        require(row.factory_id == cold.FACTORY, "out-of-scope factory")
        if (
            row.observed_at < cutoff
            and row.received_at < cutoff
            and row.observed_at.endswith("+00:00")
            and row.received_at.endswith("+00:00")
            and row.id not in pinned
            and cold.ordinary(row)
        ):
            groups[cold.group(row)].append(row)
        else:
            hot.append(row)
    encoded = []
    for rows in groups.values():
        if len(rows) < 8:
            hot.extend(rows)
            continue
        rows.sort(key=lambda r: (r.observed_at, r.received_at, r.id))
        for idx in range(0, len(rows), 1024):
            encoded.append(cold.encode(rows[idx : idx + 1024]))
    return hot, encoded


def insert_hot(c, rows, expected):
    if rows:
        c.execute(f"CREATE TEMP TABLE incoming (LIKE {SRC}) ON COMMIT DROP")
        with c.cursor().copy(f"COPY incoming({COLS}) FROM STDIN") as cp:
            for row in rows:
                cp.write_row(row)
        for row in c.execute(
            f"INSERT INTO {DST} SELECT * FROM incoming RETURNING {COLS}"
        ):
            require(expected.pop(row[0]) == row, "hot verification mismatch")


def copy_pages(c, s, pages, pinned):
    low = s["cursor_page"]
    high = min(s["total_pages"], low + pages)
    c.execute("SET LOCAL enable_mergejoin=off")
    c.execute("SET LOCAL enable_nestloop=off")
    cur = c.execute(
        f"""SELECT {COLS} FROM {SRC} e WHERE ctid >= %s::tid AND ctid < %s::tid
                         AND NOT EXISTS (SELECT 1 FROM {DELTA} d WHERE d.id=e.id)""",
        (f"({low},0)", f"({high},0)"),
    )
    expected = {r[0]: cold.Event(*r) for r in cur}
    require(len(expected) == cur.rowcount, "duplicate id")
    c.execute("SET LOCAL enable_nestloop=on")
    c.execute("SET LOCAL enable_mergejoin=on")
    hot, encoded = blocks(expected.values(), pinned, s["cutoff"])
    count = len(expected) - len(hot)
    digest = hashlib.sha256(s["receipt"])
    digest.update(json.dumps(hot, ensure_ascii=False, separators=(",", ":")).encode())
    insert_hot(c, hot, expected)
    last = s["last_block"]
    if encoded:
        with c.cursor().copy(f"COPY {B}({FIELDS}) FROM STDIN") as cp:
            for row in encoded:
                cp.write_row(row)
        # Verify the database representation, including UUID round trips and exact sequence gaps.
        ids = {}
        for row in c.execute(
            f"""SELECT id, {FIELDS.replace("ids,", "ids::text[],")}
                                  FROM {B} WHERE id>%s ORDER BY id""",
            (last,),
        ):
            last = row[0]
            block = cold.Encoded(*row[1:])
            for event in cold.decode(block):
                require(expected.pop(event.id) == event, "cold verification mismatch")
                ids[event.id] = last
            digest.update(block.checksum)
        require(len(ids) == count, "incomplete block coverage")
        for key, block_id in c.execute(
            f"""INSERT INTO {K}(id,block_id)
                SELECT unnest(ids),id FROM {B} WHERE id>%s RETURNING id::text, block_id""",
            (s["last_block"],),
        ):
            require(ids.pop(key) == block_id, "bad key mapping")
        require(not ids, "unindexed events")
    require(not expected, "missing events")
    c.execute(
        f"""UPDATE {STATE} SET phase=%s,cursor_page=%s,hot=hot+%s,cold=cold+%s,
                 last_block=%s,batches=batches+1,receipt=%s""",
        (
            "index" if high == s["total_pages"] else "copy",
            0 if high == s["total_pages"] else high,
            len(hot),
            count,
            last,
            digest.digest(),
        ),
    )


def build_index(c, s):
    i = s["cursor_page"]
    if i < len(INDEXES):
        c.execute("SET LOCAL statement_timeout='25min'")
        c.execute("SET LOCAL maintenance_work_mem='128MB'")
        c.execute(INDEXES[i])
        c.execute(f"UPDATE {STATE} SET cursor_page=cursor_page+1")
    else:
        require(
            definition(c, SRC) == definition(c, DST),
            "shadow indexes or constraints changed",
        )
        c.execute(f"UPDATE {STATE} SET phase='sync',cursor_page=total_pages")


def reconcile(c, limit):
    # Upsert locks on the capture queue serialize a later update with the dequeue.
    ids = [
        row[0]
        for row in c.execute(
            f"""DELETE FROM {DELTA} WHERE id IN (
          SELECT id FROM {DELTA} ORDER BY id LIMIT %s FOR UPDATE) RETURNING id""",
            (limit,),
        )
    ]
    if not ids:
        return 0
    valid = [key for key in ids if cold.CANONICAL.fullmatch(key)]
    if valid:
        require(
            not one(
                c,
                f"SELECT EXISTS(SELECT 1 FROM {K} WHERE id=ANY(%s::uuid[]))",
                (valid,),
            ),
            "cold event changed, rebuild before switching",
        )
    removed = c.execute(f"DELETE FROM {DST} WHERE id=ANY(%s)", (ids,)).rowcount
    rows = list(c.execute(f"SELECT {COLS} FROM {SRC} WHERE id=ANY(%s)", (ids,)))
    require(all(r[1] == cold.FACTORY for r in rows), "unexpected factory")
    expected = {r[0]: r for r in rows}
    insert_hot(c, rows, expected)
    require(not expected, "delta mismatch")
    c.execute(f"UPDATE {STATE} SET hot=hot+%s", (len(rows) - removed,))
    return len(ids)


def lock_writers(c):
    require(one(c, "SELECT pg_try_advisory_xact_lock(531603702)"), "retention running")
    c.execute(f"""LOCK TABLE {SRC},public.three_d_printing_inventory_movements,
        public.three_d_printing_printer_commands,public.three_d_printing_audit_events,
        public.three_d_printing_printers IN ACCESS EXCLUSIVE MODE NOWAIT""")


def switch(c):
    lock_writers(c)
    s = status(c)
    require(s["phase"] == "sync" and s["cold"] > 0 and s["hot"] > 0, "copy incomplete")
    require(definition(c, SRC) == definition(c, DST), "source definition drift")
    require(
        one(c, f"SELECT count(*) FROM {DELTA}") <= 3000, "drain more before switching"
    )
    reconcile(c, 3000)
    require(one(c, f"SELECT count(*) FROM {DELTA}") == 0, "capture queue not empty")
    latest = c.execute(PINS + " UNION ALL " + AUDIT + "created_at>=%s", (s["started"],))
    valid = [key for (key,) in latest if key and cold.CANONICAL.fullmatch(key)]
    if valid:
        require(
            not one(
                c,
                f"SELECT EXISTS(SELECT 1 FROM {K} WHERE id=ANY(%s::uuid[]))",
                (valid,),
            ),
            "protected reference changed",
        )
    c.execute((ROOT / "event_activate.sql").read_text(encoding="utf-8"))
    require(
        one(
            c,
            f"""SELECT confrelid='{SRC}'::regclass AND convalidated FROM pg_constraint
            WHERE conrelid='public.three_d_printing_inventory_movements'::regclass
              AND conname='fk_3d_movement_event'""",
        ),
        "bad reference",
    )


def reverse(c):
    lock_writers(c)
    s = status(c, guarded=False)
    require(
        s["phase"] == "switched" and one(c, f"SELECT count(*) FROM {DELTA}") == 0,
        "writes resumed",
    )
    require(
        one(
            c,
            f"""SELECT EXISTS(SELECT 1 FROM pg_trigger WHERE tgrelid='{SRC}'::regclass
             AND tgname='rr3d_after_switch' AND tgenabled='O')""",
        ),
        "missing rollback guard",
    )
    require(
        one(c, f"SELECT 'rr3d_retired.{HOT}'::regclass::oid") == s["source_oid"],
        "original missing",
    )
    c.execute(f"""
        DROP TRIGGER rr3d_after_switch ON {SRC};
        DROP TRIGGER rr3d_reserved_event ON {SRC};
        DROP FUNCTION public.three_d_printing_reserved_event();
        ALTER TABLE public.three_d_printing_inventory_movements DROP CONSTRAINT fk_3d_movement_event;
        ALTER TABLE {SRC} SET SCHEMA rr3d_stage;
        ALTER TABLE public.{KEY} SET SCHEMA rr3d_stage;
        ALTER TABLE public.{BLOCK} SET SCHEMA rr3d_stage;
        ALTER TABLE rr3d_retired.{HOT} SET SCHEMA public;
        ALTER TABLE public.three_d_printing_inventory_movements ADD CONSTRAINT fk_3d_movement_event
            FOREIGN KEY(source_event_id,factory_id) REFERENCES {SRC}(id,factory_id) ON DELETE RESTRICT;
        CREATE TRIGGER rr3d_event_change AFTER INSERT OR UPDATE OR DELETE
            ON {SRC} FOR EACH ROW EXECUTE FUNCTION rr3d_stage.changed();
        DROP SCHEMA rr3d_retired RESTRICT;
        UPDATE {STATE} SET phase='sync'
    """)
    status(c)


def accept(c):
    # Keep the old relation for a separate, verified, explicit space-reclamation step.
    lock_writers(c)
    s = status(c, guarded=False)
    require(
        s["phase"] == "switched" and one(c, f"SELECT count(*) FROM {DELTA}") == 0,
        "not quiescent",
    )
    c.execute(f"DROP TRIGGER rr3d_after_switch ON {SRC}")
    c.execute(f"UPDATE {STATE} SET phase='accepted'")


def report(s):
    return {
        k: (v.hex() if isinstance(v, bytes) else v)
        for k, v in s.items()
        if k != "singleton"
    }


def run(c, action, pages=2048, pause=0.15, steps=None, permit=lambda: None):
    c.execute("SET search_path=public,pg_catalog")
    c.execute("SET lock_timeout='300ms'")
    c.execute("SET statement_timeout='45s'")
    c.execute("SET idle_in_transaction_session_timeout='60s'")
    c.execute("SET max_parallel_workers_per_gather=0")
    c.execute("SET max_parallel_maintenance_workers=0")
    c.execute("SET jit=off")
    c.execute("SET work_mem='24MB'")
    require(
        one(c, "SELECT pg_try_advisory_lock(%s)", (LOCK,)), "migration already running"
    )
    try:
        if action in ("start", "switch", "reverse", "accept", "status"):
            with c.transaction():
                if action != "status":
                    {
                        "start": start,
                        "switch": switch,
                        "reverse": reverse,
                        "accept": accept,
                    }[action](c)
                s = status(c, guarded=False)
            print(json.dumps(report(s)), flush=True)
            return
        require(
            action in ("build", "sync") and 1 <= pages <= 4096,
            "unknown action or page budget",
        )
        pinned = None
        n = 0
        while steps is None or n < steps:
            permit()
            done = False
            with c.transaction():
                if action == "build":
                    c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                s = status(c)
                phase = s["phase"]
                if action == "sync":
                    require(phase == "sync", "finish build first")
                    done = reconcile(c, 800) < 800
                elif phase == "pins":
                    pin(c, s, pages)
                elif phase == "copy":
                    if pinned is None:
                        pinned = {
                            key
                            for (key,) in c.execute("SELECT id FROM rr3d_stage.pins")
                        }
                    copy_pages(c, s, pages, pinned)
                elif phase == "index":
                    build_index(c, s)
                else:
                    require(phase == "sync", "invalid phase")
                    done = True
                s = status(c)
            n += 1
            if (
                n % 20 == 1
                or phase != s["phase"]
                or phase == "index"
                or done
                or n == steps
            ):
                print(int(time.time()), json.dumps(report(s)), flush=True)
            if done:
                break
            time.sleep(pause)
    finally:
        c.execute("SELECT pg_advisory_unlock(%s)", (LOCK,))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=["start", "build", "sync", "switch", "reverse", "accept", "status"],
    )
    parser.add_argument("--pages", type=int, default=2048)
    parser.add_argument("--pause", type=float, default=0.15)
    parser.add_argument("--steps", type=int)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    require(args.action == "status" or args.execute, "explicit execution required")
    with psycopg.connect(os.environ["RR3D_MIGRATION_DSN"], autocommit=True) as conn:
        run(conn, args.action, args.pages, args.pause, args.steps)
