"""Compact already retired timing receipts. Default is a rollback-only rehearsal."""
import argparse
from datetime import date, datetime, timedelta, timezone
import math
from pathlib import Path
import sys
import time

from sqlalchemy import select, text
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from app.services.three_d_telemetry_packs import Pack, unpack
from app.services.three_d_pack_schema import verify

SQL = Path(__file__).with_suffix(".sql").read_text(encoding="utf-8")
PREDICATE = SQL.split("WHERE factory_id", 1)[1].split("), numbered AS", 1)[0]
REMOVE = "DELETE FROM three_d_printing_telemetry_ticks WHERE factory_id" + PREDICATE


def compact(engine, machine, lo, hi, execute=False):
    if (lo.tzinfo != timezone.utc or hi.tzinfo != timezone.utc or not 1 <= machine <= 26
            or not lo < hi <= datetime.now(timezone.utc) - timedelta(days=3)
            or hi - lo > timedelta(days=1)):
        raise ValueError("Expected a closed UTC interval of at most 24 hours")
    with Session(engine) as db:
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
        db.execute(text("SET LOCAL statement_timeout = '35s'"))
        db.execute(text("SET LOCAL lock_timeout = '1s'"))
        db.execute(text("SET LOCAL work_mem = '24MB'"))
        db.execute(text("SET LOCAL jit = off"))
        if not db.scalar(text("SELECT pg_try_advisory_xact_lock(531603705)")):
            raise RuntimeError("Compactor already active")
        params = dict(machine=machine, lo=lo.isoformat(timespec="milliseconds"),
                      hi=hi.isoformat(timespec="milliseconds"))
        count, differences, keys = db.execute(text(SQL), params).one()
        if differences:
            raise RuntimeError("Clock comparison failed")
        if not count:
            return 0
        restored = 0
        for pack in db.scalars(select(Pack).where(Pack.id.in_(keys))):
            values = unpack(pack)
            if (pack.kind != "clock" or len(values) != len(pack.ids)
                    or any(t[:13] != pack.hour_at for t in pack.observed)):
                raise RuntimeError("Clock roundtrip mismatch")
            restored += len(values)
        if restored != count or db.execute(text(REMOVE), params).rowcount != count:
            raise RuntimeError("Source count mismatch")
        if execute:
            db.commit()
        else:
            db.rollback()
        return count


def run(engine, args):
    if args.first > args.last or not math.isfinite(args.pause) or args.pause < 0:
        raise ValueError("Invalid machine interval or pause")
    begin = datetime.combine(date.fromisoformat(args.begin), datetime.min.time(), timezone.utc)
    end = datetime.combine(date.fromisoformat(args.end), datetime.min.time(), timezone.utc)
    if begin >= end or end > datetime.now(timezone.utc) - timedelta(days=3):
        raise ValueError("Only closed UTC days outside the 72-hour journal are eligible")
    with engine.connect() as db:
        if engine.dialect.name != "postgresql" or not verify(db):
            raise RuntimeError("Storage is not ready")
    total = 0
    while begin < end:
        stop = min(end, begin + timedelta(hours=args.hours))
        for machine in range(args.first, args.last + 1):
            start = time.monotonic()
            n = compact(engine, machine, begin, stop, args.execute)
            total += n
            if n:
                print(begin.isoformat(), machine, n, total, round(time.monotonic()-start, 2), flush=True)
                time.sleep(args.pause)
        begin = stop
    print("committed" if args.execute else "verified-and-rolled-back", total, flush=True)


if __name__ == "__main__":
    from app.db import engine
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--begin", required=True, help="UTC date YYYY-MM-DD")
    p.add_argument("--end", required=True, help="Exclusive UTC date YYYY-MM-DD")
    p.add_argument("--first", type=int, choices=range(1, 27), default=1)
    p.add_argument("--last", type=int, choices=range(1, 27), default=26)
    p.add_argument("--hours", type=int, choices=(1, 3, 6, 12, 24), default=6)
    p.add_argument("--pause", type=float, default=0.25)
    p.add_argument("--execute", action="store_true")
    run(engine, p.parse_args())
