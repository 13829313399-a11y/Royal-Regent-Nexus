"""Online Huakang A archive maintenance. Only the existing v1 archive is used.

A transaction writes one group, checks the stored block, its lookup keys and
all original columns, then removes precisely those hot rows. No schema changes.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg

sys.path[:0] = [os.getcwd(), str(Path(__file__).resolve().parent)]
import event_migration as mig
from app.services import three_d_event_archive as cold
from app.services.three_d_telemetry_storage import KEEP_DAYS

HOT = mig.SRC
BLOCKS = "public." + mig.BLOCK
KEYS = "public." + mig.KEY
PREFIX = "public.three_d_printing_"
HOUR = timedelta(hours=1)
BATCH = 256
MAX_PER_HOUR = 8192
RETENTION = 531603702
# The accepted one-time run covered both timestamps before 09:40:30 UTC.
# Replay the boundary hour. This is intentionally independent of host local time.
BASE = datetime(2026, 12, 7, 9, tzinfo=UTC)
PAUSE = Path("/run/health/guard.json")
FIELDS = mig.FIELDS.replace("ids,", "ids::text[],")
require = mig.require
one = mig.one


class Deferred(Exception):
    """End a slice at a transaction boundary. Already committed work is reusable."""


def stamp(t):
    return t.astimezone(UTC).isoformat(timespec="milliseconds")


def parse(value):
    result = datetime.fromisoformat(value)
    require(result.tzinfo is not None and result.utcoffset() == timedelta(0), "not UTC")
    return result


def check_schema(c):
    require(
        one(c, "SHOW server_version_num").startswith("16"), "PostgreSQL 16 required"
    )
    require(
        one(c, "SHOW block_size") == "8192"
        and not one(c, "SELECT pg_is_in_recovery()"),
        "unexpected storage",
    )
    require(
        one(c, "SHOW transaction_isolation") == "read committed",
        "need fresh pin checks",
    )
    require(one(c, "SHOW session_replication_role") == "origin", "triggers disabled")
    require(
        one(
            c,
            f"""SELECT count(*)=2 FROM pg_class WHERE oid IN
        ('{BLOCKS}'::regclass,'{KEYS}'::regclass) AND obj_description(oid,'pg_class')=%s""",
            (cold.VERSION,),
        ),
        "wrong codec",
    )
    require(
        one(
            c,
            f"""SELECT count(*)=1 FROM pg_trigger WHERE tgrelid='{HOT}'::regclass
         AND tgname='rr3d_reserved_event' AND tgenabled IN ('A','O')
         AND tgfoid='public.three_d_printing_reserved_event()'::regprocedure
         AND encode(sha256(convert_to(pg_get_functiondef(tgfoid),'UTF8')),'hex')
             ='767af7037f31b3ed01681f212f9088f9aaea316b4b5104e5d0be4d874b8daa12'
         AND encode(sha256(convert_to(pg_get_triggerdef(oid),'UTF8')),'hex')
             ='1287e078249ad24ea7c6696eaf164240a1be3104728b7b54c5da7c892dcde4f4'""",
        ),
        "write guard missing",
    )
    require(
        one(
            c,
            f"""SELECT count(*)=1 FROM pg_constraint WHERE confrelid='{HOT}'::regclass
         AND conname='fk_3d_movement_event' AND conrelid='{PREFIX}inventory_movements'::regclass
         AND contype='f' AND convalidated AND confdeltype='r'""",
        ),
        "missing inventory restriction",
    )
    require(
        one(
            c, f"SELECT count(*)=1 FROM pg_constraint WHERE confrelid='{HOT}'::regclass"
        ),
        "unknown inbound links",
    )
    require(
        one(
            c,
            f"""SELECT count(*)=2 FROM pg_trigger WHERE tgrelid='{PREFIX}audit_events'::regclass
                AND NOT tgisinternal AND tgenabled IN ('A','O') AND
                tgfoid='public.reject_three_d_printing_audit_mutation()'::regprocedure""",
        ),
        "audit guards",
    )
    for table, fields in [
        (HOT, cold.Event._fields),
        (BLOCKS, ("id", *cold.Encoded._fields)),
        (KEYS, ("id", "block_id")),
    ]:
        names = tuple(
            r[0]
            for r in c.execute(
                "SELECT attname FROM pg_attribute WHERE attrelid=%s::regclass AND attnum>0 AND NOT attisdropped ORDER BY attnum",
                (table,),
            )
        )
        require(names == fields, "column drift")
    require(
        one(
            c,
            f"""SELECT count(*)=11 FROM pg_index WHERE indrelid IN
        ('{HOT}'::regclass,'{BLOCKS}'::regclass,'{KEYS}'::regclass) AND indisready AND indisvalid""",
        ),
        "index mismatch",
    )
    require(
        one(
            c,
            f"SELECT NOT EXISTS(SELECT FROM {PREFIX}printers WHERE factory_id<>%s)",
            (cold.FACTORY,),
        ),
        "factory drift",
    )
    cold.codec()


def read_pins(c, permit):
    # Audit evidence can predate the rolling window. Read the append-only
    # audit table once per invocation, one small TID range at a time.
    since = stamp(one(c, "SELECT clock_timestamp()") - HOUR)
    query = f"SELECT pg_relation_filenode('{PREFIX}audit_events'),pg_relation_size('{PREFIX}audit_events')/8192"
    file, pages = c.execute(query).fetchone()
    pins = {v for (v,) in c.execute(mig.PINS) if v}
    for i in range(0, pages, 768):
        permit()
        args = (f"({i},0)", f"({i + 768},0)")
        pins.update(
            v
            for (v,) in c.execute(
                mig.AUDIT + "ctid >= %s::tid AND ctid < %s::tid", args
            )
            if v
        )
    require(c.execute(query).fetchone()[0] == file, "audit rewritten")
    return pins, since


def groups(rows, pins, cutoff):
    result = defaultdict(list)
    for row in rows:
        require(row.factory_id == cold.FACTORY, "scope")
        if row.id in pins or not cold.ordinary(row):
            continue
        try:
            if not (
                row.observed_at.endswith("+00:00")
                and row.received_at.endswith("+00:00")
                and parse(row.received_at) < cutoff
                and parse(row.observed_at) < cutoff
            ):
                continue
        except ValueError:
            continue
        result[cold.group(row)].append(row)
    for group in result.values():
        if len(group) < 8:
            continue
        group.sort(key=lambda r: (r.observed_at, r.received_at, r.id))
        for i in range(0, len(group), BATCH):
            yield group[i : i + BATCH]


def fresh_references(c, printer, ids, since):
    # Connector audit() stamps new evidence with database_now() in UTC.
    # Recheck that tail as well as mutable references with writers excluded.
    return one(
        c,
        f"""
        WITH recent AS (
            SELECT id FROM {HOT} WHERE factory_id='huakang-a' AND printer_id=%s
            ORDER BY received_at DESC LIMIT 100
        ), links AS (
            SELECT id FROM recent
            UNION ALL SELECT source_event_id FROM {PREFIX}inventory_movements
            UNION ALL SELECT result_evidence_json::jsonb#>>'{{ack,event_id}}' FROM {PREFIX}printer_commands
            UNION ALL SELECT status_payload_json::jsonb#>>'{{connector,last_state_event_id}}' FROM {PREFIX}printers
            UNION ALL {mig.AUDIT}created_at>=%s
        ) SELECT EXISTS(SELECT FROM links WHERE id=ANY(%s))""",
        (printer, since, ids),
    )


def transfer(c, rows, since):
    # Keys and content are verified before the short final writer exclusion.
    # On contention this whole transaction rolls back, including the key map.
    payload = cold.encode(rows)
    ids = payload.ids
    with c.transaction():
        new_id = one(
            c,
            f"""INSERT INTO {BLOCKS} ({mig.FIELDS}) VALUES
            (%s,%s,%s,%s,%s,%s,%s,%s,%s::uuid[],%s,%s,%s,%s,%s,%s) RETURNING id""",
            tuple(payload),
        )
        block = cold.Encoded(
            *c.execute(
                f"SELECT {FIELDS} FROM {BLOCKS} WHERE id=%s", (new_id,)
            ).fetchone()
        )
        require(cold.decode(block) == rows, "stored event mismatch")
        linked = c.execute(
            f"""INSERT INTO {KEYS}(id,block_id) SELECT unnest(ids),id FROM {BLOCKS}
             WHERE id=%s RETURNING id::text,block_id""",
            (new_id,),
        ).fetchall()
        require(
            len(linked) == len(ids) and dict(linked) == dict.fromkeys(ids, new_id),
            "key mismatch",
        )
        # Warm the hot primary key pages before excluding writers.
        require(
            one(c, f"SELECT count(*) FROM {HOT} WHERE id=ANY(%s)", (ids,)) == len(rows),
            "source disappeared",
        )
        if not one(c, "SELECT pg_try_advisory_xact_lock(%s)", (RETENTION,)):
            raise Deferred("retention")
        c.execute("SET LOCAL idle_in_transaction_session_timeout='750ms'")
        c.execute("SET LOCAL statement_timeout='200ms'")
        c.execute(f"""LOCK TABLE {HOT},{PREFIX}audit_events,{PREFIX}inventory_movements,
                    {PREFIX}printer_commands,{PREFIX}printers IN SHARE MODE NOWAIT""")
        if fresh_references(c, rows[0].printer_id, ids, since):
            raise Deferred("new_reference")
        removed = c.execute(
            f"""DELETE FROM {HOT} WHERE factory_id=%s AND printer_id=%s
                  AND id=ANY(%s) RETURNING {mig.COLS}""",
            (cold.FACTORY, rows[0].printer_id, ids),
        ).fetchall()
        require(
            len(removed) == len(rows)
            and {r[0]: r for r in removed} == {r.id: r for r in rows},
            "source changed",
        )
    return new_id, block.checksum


def configure(c):
    c.prepare_threshold = None
    for stmt in (
        "SET search_path=pg_catalog,public",
        "SET lock_timeout='120ms'",
        "SET statement_timeout='6s'",
        "SET idle_in_transaction_session_timeout='10s'",
        "SET idle_session_timeout='8min'",
        "SET max_parallel_workers_per_gather=0",
        "SET jit=off",
        "SET work_mem='12MB'",
    ):
        c.execute(stmt)
    check_schema(c)


def scan(c, low, high, permit, *, pilot=False, emit=lambda **kw: None):
    require(c.autocommit and low >= BASE and low < high, "bad window")
    require(
        high <= one(c, "SELECT clock_timestamp()") - timedelta(days=7), "recent window"
    )
    require(one(c, "SELECT pg_try_advisory_lock(%s)", (mig.LOCK,)), "another archiver")
    try:
        permit()
        printers = [
            v
            for (v,) in c.execute(
                f"SELECT id FROM {PREFIX}printers WHERE factory_id=%s ORDER BY machine_no",
                (cold.FACTORY,),
            )
        ]
        pins, since = read_pins(c, permit)
        emit(kind="pins", count=len(pins), start=stamp(low), cutoff=stamp(high))
        digest = hashlib.sha256()
        moved = blocks = 0
        while low < high:
            end = min(low + HOUR, high)
            for printer in printers:
                permit()
                rows = [
                    cold.Event(*r)
                    for r in c.execute(
                        f"""SELECT {mig.COLS} FROM {HOT} WHERE
                       factory_id=%s AND printer_id=%s AND received_at>=%s AND received_at<%s
                       AND payload_version=3 ORDER BY received_at LIMIT %s""",
                        (
                            cold.FACTORY,
                            printer,
                            stamp(low),
                            stamp(end),
                            MAX_PER_HOUR + 1,
                        ),
                    )
                ]
                require(len(rows) <= MAX_PER_HOUR, "unexpected sample rate")
                for group in groups(rows, pins, high):
                    for attempt in range(12):
                        permit()
                        try:
                            new_id, checksum = transfer(c, group, since)
                            break
                        except (
                            psycopg.errors.LockNotAvailable,
                            psycopg.errors.DeadlockDetected,
                            Deferred,
                        ) as exc:
                            if isinstance(exc, Deferred) and str(exc) != "retention":
                                raise
                            if attempt == 11:
                                raise Deferred("contended") from exc
                            time.sleep(0.35 + attempt * 0.12)
                    blocks += 1
                    moved += len(group)
                    digest.update(new_id.to_bytes(8, "big") + checksum)
                    if pilot:
                        emit(
                            kind="pilot",
                            rows=moved,
                            blocks=blocks,
                            receipt=digest.hexdigest(),
                            block_id=new_id,
                        )
                        return moved
            low = end
            emit(
                kind="through",
                at=stamp(low),
                rows=moved,
                blocks=blocks,
                receipt=digest.hexdigest(),
            )
        return moved
    finally:
        c.execute("SELECT pg_advisory_unlock(%s)", (mig.LOCK,))


def emit(**kw):
    print(json.dumps(kw, sort_keys=True), flush=True)


def awaiting_first_batch(created, first, clock):
    if not created or not first:
        return False
    try:
        registered = datetime.fromisoformat(created)
        received = parse(first)
    except (ValueError, RuntimeError):
        return False
    # Registration is business time. Never infer a timezone for legacy dates.
    return (
        registered.tzinfo is not None
        and clock - timedelta(days=KEEP_DAYS)
        < registered.astimezone(UTC)
        <= received
        <= clock
    )


def eligible_end(c, clock, fleet_size):
    # Retention creates a cursor only after the first batch reaches KEEP_DAYS.
    # Check registration and the earliest actual receipt in one snapshot.
    status = c.execute(
        f"""SELECT p.created_at, r.received_at, CASE WHEN r.printer_id IS NULL THEN
                   (SELECT e.received_at FROM {HOT} e WHERE e.factory_id=p.factory_id
                    AND e.printer_id=p.id ORDER BY e.received_at LIMIT 1) END
             FROM {PREFIX}printers p LEFT JOIN {PREFIX}retention_cursors r
               ON r.factory_id=p.factory_id AND r.printer_id=p.id
             WHERE p.factory_id=%s""",
        (cold.FACTORY,),
    ).fetchall()
    require(fleet_size in (26, 28) and len(status) == fleet_size, "retention fleet changed")
    end = clock - timedelta(days=7)
    for created, cursor, first in status:
        if cursor:
            end = min(end, parse(cursor))
        elif not awaiting_first_batch(created, first, clock):
            raise Deferred("retention_not_ready")
    return end.replace(minute=0, second=0, microsecond=0)


def live():
    require(__debug__ and sys.argv[1:] in (["--daily"], ["--pilot"]), "mode")
    args = json.loads(sys.stdin.readline())
    pilot = sys.argv[1] == "--pilot"
    fleet_size = args["fleet_size"]
    require(fleet_size in (26, 28), "unsupported fleet")
    cfg = args["db"]
    cfg.update(
        host="127.0.0.1", port=5432, application_name="rr3d_rolling", connect_timeout=6
    )
    with psycopg.connect(**cfg, autocommit=True) as c:
        require(one(c, "SELECT current_database()") == "royal_regent_nexus", "database")
        configure(c)
        clock = one(c, "SELECT clock_timestamp()")
        start = time.monotonic()
        deadline = start + (600 if pilot else 5400)
        last = 0

        def permit():
            nonlocal last
            time.sleep(0.16)
            for _ in range(72):
                now = time.monotonic()
                g = json.loads(PAUSE.read_text())
                if now >= deadline or g["stop"] or abs(g["at"] - time.time()) > 15:
                    raise Deferred("time_or_guard")
                require(g["fleet_size"] == fleet_size, "gateway fleet changed")
                if g["ok"]:
                    if now - last > 4:
                        fleet = c.execute(
                            """select now(),array_agg(p.machine_no order by p.machine_no),count(*) filter(where p.enabled and p.connected and p.last_seen_at::timestamptz>now()-interval '30s'),max(round(extract(epoch from now()-p.last_seen_at::timestamptz),1)),count(*) filter(where c.connection_owner='cloud-observer' and c.record_reconcile_enabled and c.connection_enabled and c.leader_leased_until::timestamptz>now()) from public.three_d_printing_printers p join public.three_d_printing_printer_connections c on (p.id,p.factory_id)=(c.printer_id,c.factory_id) where p.factory_id='huakang-a';"""
                        ).fetchone()
                        require(fleet[1] == list(range(1, fleet_size + 1)), "fleet changed")
                        if (
                            fleet[2] != fleet_size
                            or fleet[3] > 20
                            or fleet[3] < 0
                            or fleet[4] != fleet_size
                        ):
                            time.sleep(3)
                            continue
                        last = now
                    return
                time.sleep(2)
            raise Deferred("pressure")

        permit()
        end = eligible_end(c, clock, fleet_size)
        low = parse(args["through"]) if args["through"] else BASE
        require(low <= clock - timedelta(days=7) and low >= BASE, "progress in future")
        if end <= low:
            if pilot:
                raise Deferred("no_pilot_sample")
            emit(kind="caught_up")
            return
        # Revisit the boundary hour for out-of-order receipt/observation clocks.
        moved = scan(c, max(BASE, low - HOUR), end, permit, pilot=pilot, emit=emit)
        if pilot and not moved:
            raise Deferred("no_pilot_sample")
        emit(kind="complete")


if __name__ == "__main__":
    try:
        live()
    except Deferred as exc:
        emit(kind="deferred", reason=str(exc))
        sys.exit(75)
    except Exception as exc:  # noqa: BLE001 - never include a row or credentials in host logs
        import traceback

        emit(
            kind="failure",
            error=type(exc).__name__,
            code=getattr(exc, "sqlstate", ""),
            lines=[
                r.lineno
                for r in traceback.extract_tb(exc.__traceback__)
                if Path(r.filename).name == Path(__file__).name
            ],
        )
        sys.exit(1)
