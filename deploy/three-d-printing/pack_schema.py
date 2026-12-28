"""Explicit, additive PostgreSQL installation. No changes to shared release markers."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from sqlalchemy import inspect, text
from app.services.three_d_pack_schema import Pack, VERSION, verify


def install(connection, execute=False):
    if connection.dialect.name != "postgresql":
        raise RuntimeError("PostgreSQL only")
    connection.execute(text("SET LOCAL lock_timeout='2s'"))
    connection.execute(text("SET LOCAL statement_timeout='15s'"))
    if not connection.scalar(text("SELECT pg_try_advisory_xact_lock(531603704)")):
        raise RuntimeError("3D storage installation already active")
    for table in ("printer_state_events", "telemetry_ticks", "retention_cursors"):
        if not inspect(connection).has_table("three_d_printing_" + table):
            raise RuntimeError("Missing source schema")
    present = verify(connection)
    if execute and not present:
        Pack.__table__.create(connection)
        if not verify(connection):
            raise RuntimeError("Installation failed")
    return {"storage": VERSION, "installed_before": present, "installed_after": verify(connection)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    from app.db import engine
    with engine.begin() as db:
        print(install(db, args.execute))
