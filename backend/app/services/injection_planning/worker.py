"""Durable, single-job-per-runner intake. Parsers are separate bounded child processes."""

import asyncio
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
import sqlalchemy as sa
from app.db import SessionLocal
from app.models.auth import AuthUser
from app.models.injection_planning import tables as T
from app.services.auth import build_auth_context
from .authz import Scope, operating_factories
from .importing import root, original
from .ledger import eq, epoch, find, now, uid
from .workbook import read_workbook
from .workbook_layout import source_matches_factory

LIMIT_OUTPUT = 96 * 1024 * 1024


def validate_installed(engine):
    with engine.connect() as connection:
        inspector = sa.inspect(connection)
        names = set(inspector.get_table_names())
        if (
            any(t.name not in names for key, t in T.items() if key not in ("solver_jobs","solver_images","solver_dispatch"))
            or "alembic_version" not in names
        ):
            raise RuntimeError("注塑接管须先在获授权的环境完成 0207 迁移")
        revisions = (
            connection.exec_driver_sql("SELECT version_num FROM alembic_version")
            .scalars()
            .all()
        )
        if len(revisions) != 1:
            raise RuntimeError("注塑接管数据库迁移头不唯一")
        if revisions[0] != "20261125_0207":
            from alembic.config import Config
            from alembic.script import ScriptDirectory

            backend = Path(__file__).resolve().parents[3]
            config = Config(str(backend / "alembic.ini"))
            config.set_main_option("script_location", str(backend / "alembic"))
            graph = ScriptDirectory.from_config(config)
            if "20261125_0207" not in {
                r.revision for r in graph.iterate_revisions(revisions[0], "base")
            }:
                raise RuntimeError("注塑接管数据库缺少已核实的迁移谱系")
        from .catalog import FACTORIES

        if set(connection.execute(sa.select(T["factories"].c.id)).scalars()) != set(
            FACTORIES
        ):
            raise RuntimeError("四厂基础修订记录不完整")


def current_owner(db, batch):
    user = db.get(AuthUser, batch["owner"])
    if not user or user.status != "active" or user.force_password_change:
        raise ValueError("authorization_changed")
    scope = Scope(batch["factory_id"], build_auth_context(db, user))
    if (
        epoch(scope) != batch["epoch"]
        or not scope.enabled
        or not scope.allows("import_preview")
    ):
        raise ValueError("authorization_changed")


def claim():
    t = T["batches"]
    stale = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()
    eligible = (t.c.state == "queued") | (
        (t.c.state == "parsing") & (t.c.updated_at < stale)
    )
    with SessionLocal.begin() as db:
        row = (
            db.execute(
                sa.select(t)
                .where(t.c.factory_id.in_(operating_factories()), eligible)
                .order_by(t.c.updated_at)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            .mappings()
            .first()
        )
        if not row:
            return None
        lease = uid()
        condition = eq(t, row["factory_id"], row["id"]) & eligible
        if (
            db.execute(
                t.update()
                .where(condition)
                .values(state="parsing", lease=lease, updated_at=now())
            ).rowcount
            != 1
        ):
            return None
        source = find(db, "sources", row["factory_id"], row["source_id"])
        return row["factory_id"], row["id"], lease, source["digest"]


def check(job):
    f, ident, lease, _ = job
    with SessionLocal.begin() as db:
        row = find(db, "batches", f, ident, lock=True)
        if row["state"] != "parsing" or row["lease"] != lease:
            return False
        current_owner(db, row)
        db.execute(
            T["batches"]
            .update()
            .where(eq(T["batches"], f, ident))
            .values(updated_at=now())
        )
        return row["mode"]


def finish(job, directory):
    f, ident, lease, _ = job
    with SessionLocal.begin() as db:
        t = T["batches"]
        batch = find(db, "batches", f, ident, lock=True)
        if batch["state"] != "parsing" or batch["lease"] != lease:
            return
        current_owner(db, batch)
        coverage = json.loads((directory / "coverage.json").read_text(encoding="utf8"))
        r = T["rows"]
        db.execute(r.delete().where(r.c.factory_id == f, r.c.batch_id == ident))
        with (directory / "rows.jsonl").open(encoding="utf8") as records:
            buffer = []
            for line in records:
                item = json.loads(line)
                buffer.append(
                    dict(
                        factory_id=f,
                        id=uid(),
                        batch_id=ident,
                        decision={},
                        version=1,
                        **item,
                    )
                )
                if len(buffer) == 100:
                    db.execute(r.insert(), buffer)
                    buffer = []
            if buffer:
                db.execute(r.insert(), buffer)
        db.execute(
            t.update()
            .where(eq(t, f, ident))
            .values(
                state="ready",
                lease="",
                updated_at=now(),
                failure="",
                version=batch["version"] + 1,
                coverage=coverage,
                region_end=coverage["region_end"],
            )
        )


def failed(job, reason):
    f, ident, lease, _ = job
    with SessionLocal.begin() as db:
        t = T["batches"]
        db.execute(
            t.update()
            .where(eq(t, f, ident), t.c.lease == lease, t.c.state == "parsing")
            .values(
                state="failed",
                lease="",
                updated_at=now(),
                failure=reason,
                version=t.c.version + 1,
            )
        )


async def run(job):
    f, ident, lease, sha = job
    process = None
    try:
        if not source_matches_factory(f, sha):
            raise ValueError("source_factory_mismatch")
        mode = await asyncio.to_thread(check, job)
        if not mode:
            return
        with TemporaryDirectory(dir=root(f), prefix="parse-") as temp:
            directory = Path(temp)
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                __name__
                if __name__ != "__main__"
                else "app.services.injection_planning.worker",
                str(original(f, sha)),
                temp,
                sha,
                mode,
                cwd=str(Path(__file__).resolve().parents[3]),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                started = time.monotonic()
                while process.returncode is None:
                    try:
                        await asyncio.wait_for(process.wait(), 2)
                    except TimeoutError:
                        if time.monotonic() - started > 250:
                            raise ValueError("parse_timeout")
                        if not await asyncio.to_thread(check, job):
                            return
                if process.returncode:
                    raise ValueError("workbook_rejected")
                await asyncio.to_thread(finish, job, directory)
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.wait()
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        reason = (
            str(exc)
            if str(exc)
            in ("parse_timeout", "authorization_changed", "workbook_rejected", "source_factory_mismatch")
            else "processing_failed"
        )
        await asyncio.to_thread(failed, job, reason)


async def worker():
    import logging

    while True:
        try:
            job = await asyncio.to_thread(claim)
            if job:
                await run(job)
            else:
                await asyncio.sleep(2)
        except asyncio.CancelledError:
            raise
        except Exception:
            logging.getLogger(__name__).exception(
                "injection_planning_worker_unavailable"
            )
            await asyncio.sleep(5)


def parse_child(path, directory, sha, mode="initial"):
    # The parent owns the wall-clock deadline and kills cancelled jobs. Limit
    # the parser separately so a malformed workbook cannot exhaust its host.
    ceiling = 640 * 1024 * 1024
    if os.name == "posix":
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (ceiling, ceiling))
        resource.setrlimit(resource.RLIMIT_CPU, (180, 200))

        def budget():
            pass
    else:
        import ctypes
        from ctypes import wintypes

        class Usage(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
                (name, ctypes.c_size_t)
                for name in (
                    "peak",
                    "working",
                    "quota_peak",
                    "quota",
                    "pool_peak",
                    "pool",
                    "page",
                    "page_peak",
                    "private",
                )
            ]

        def budget():
            usage = Usage()
            usage.size = ctypes.sizeof(usage)
            if not ctypes.windll.psapi.GetProcessMemoryInfo(
                ctypes.c_void_p(-1), ctypes.byref(usage), usage.size
            ):
                raise OSError("parser_memory_check_failed")
            if usage.private > ceiling or time.process_time() > 180:
                raise ValueError("parser_resource_limit")

    used = 0
    with (directory / "rows.jsonl").open("w", encoding="utf8") as rows:

        def emit(item):
            nonlocal used
            encoded = json.dumps(item, ensure_ascii=False)
            used += len(encoded.encode("utf8"))
            if used > LIMIT_OUTPUT:
                raise ValueError("evidence_limit")
            rows.write(encoded + "\n")

        coverage = read_workbook(
            path, emit, expected_digest=sha, history=mode == "history", heartbeat=budget
        )
    (directory / "coverage.json").write_text(
        json.dumps(coverage, ensure_ascii=False), encoding="utf8"
    )


if __name__ == "__main__":
    parse_child(
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        sys.argv[3],
        sys.argv[4] if len(sys.argv) > 4 else "initial",
    )
