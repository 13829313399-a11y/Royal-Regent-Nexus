"""Versioned, content-addressed read model. Never serialize sessions, prices, originals or credentials."""

from collections import defaultdict
from datetime import datetime
from decimal import Decimal
import hashlib
import json
import zlib
from fastapi import HTTPException
import sqlalchemy as sa

from app.models.injection_planning import tables as T
from .daily_facts import Facts, execution_state, number
from .ledger import eq

FORMAT = "facts-v1/zlib"
MAX_RAW = 160 * 1024 * 1024


def project(record, keys):
    return {k: record.get(k) for k in keys}


def encode(snap):
    facts = snap.facts

    def grouped(source, keys):
        return {k: [project(v, keys) for v in rows] for k, rows in source.items()}

    job_keys = (
        "id",
        "machine_id",
        "demand_id",
        "sequence",
        "candidate_id",
        "mold_id",
        "process_version",
        "locked",
        "snapshot",
    )
    image = dict(
        factory=facts.factory,
        revision=facts.revision,
        as_of=snap.as_of,
        published=facts.published,
        masters={
            k: project(v, ("id", "kind", "code")) for k, v in facts.masters.items()
        },
        versions={
            k: project(
                v,
                (
                    "id",
                    "version",
                    "master_id",
                    "status",
                    "effective_from",
                    "effective_until",
                    "fields",
                ),
            )
            for k, v in facts.versions.items()
        },
        current={k: v["id"] for k, v in facts.current.items()},
        next_effective=facts.next_effective,
        settings=facts.settings.get("id"),
        openings=grouped(facts.openings, ("initial", "net")),
        reports=grouped(facts.reports, ("net",)),
        events=grouped(facts.events, ("kind", "detail", "occurred_at", "revision")),
        candidates=grouped(
            facts.candidates,
            (
                "id",
                "demand_id",
                "machine_id",
                "mold_id",
                "sequence",
                "process_version",
                "observed_state",
            ),
        ),
        published_tasks={
            k: project(j, job_keys) for k, j in facts.published_tasks.items()
        },
        source=dict(snap.source),
        jobs=[project(j, job_keys) for j in snap.jobs],
        reference=snap.reference,
    )

    # Forecast inputs only. P2 signed snapshots can also carry confidential price and commercial fact columns.
    for demand, candidates in facts.candidates.items():
        for stored, candidate in zip(image["candidates"][demand], candidates):
            if "source_row" in candidate:
                stored["source_row"] = candidate["source_row"]

    def trim_job(job):
        data = job["snapshot"] or {}
        job["snapshot"] = {
            k: data[k] for k in ("forecast", "remaining_as_of") if k in data
        }

    for job in image["published_tasks"].values():
        trim_job(job)
    for job in image["jobs"]:
        trim_job(job)
    out = zlib.compressobj(level=1)
    encoder = json.JSONEncoder(
        sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    sha = hashlib.sha256()
    parts = []
    used = 0
    # Encode independent top-level sections; avoid holding a second whole-factory JSON string.
    for key in sorted(image):
        value = (encoder.encode([key, image[key]]) + "\n").encode()
        used += len(value)
        if used > MAX_RAW:
            raise HTTPException(422, "计算输入超过已配置的快照资源预算")
        sha.update(value)
        parts.append(out.compress(value))
        if facts.checkpoint:
            facts.checkpoint()
    parts.append(out.flush())
    return sha.hexdigest(), used, b"".join(parts)


def keep(db, factory, encoded):
    ident, length, payload = encoded
    t = T["solver_images"]
    if not db.scalar(sa.select(t.c.id).where(eq(t, factory, ident))):
        db.execute(
            t.insert().values(
                factory_id=factory,
                id=ident,
                encoding=FORMAT,
                raw_bytes=length,
                payload=payload,
            )
        )
    return ident


def read(db, factory, ident, checkpoint):
    t = T["solver_images"]
    row = db.execute(sa.select(t).where(eq(t, factory, ident))).mappings().first()
    if not row or row["encoding"] != FORMAT or not 0 < row["raw_bytes"] <= MAX_RAW:
        raise HTTPException(409, "原计算输入已不可用或格式发生变化")
    decoder = zlib.decompressobj()
    data = decoder.decompress(row["payload"], row["raw_bytes"] + 1)
    if (
        len(data) != row["raw_bytes"]
        or not decoder.eof
        or hashlib.sha256(data).hexdigest() != ident
    ):
        raise HTTPException(409, "计算快照完整性校验失败")
    image = {}
    for line in data.splitlines():
        key, value = json.loads(line)
        image[key] = value
        if checkpoint:
            checkpoint()
    if image["factory"] != factory:
        raise HTTPException(409, "计算快照厂区不匹配")
    facts = Facts.__new__(Facts)
    facts.factory, facts.revision, facts.at = factory, image["revision"], image["as_of"]
    facts.checkpoint = checkpoint
    facts.costs = False
    facts.masters, facts.versions = image["masters"], image["versions"]
    facts.current = {k: facts.versions[v] for k, v in image["current"].items()}
    facts.next_effective = image["next_effective"]
    facts.settings = facts.versions.get(image["settings"], {})
    facts.standard_targets = {
        Decimal(str(x["machine_a"])): Decimal(x["shots_per_day"])
        for x in facts.settings.get("fields", {}).get("capacity_standards", [])
    }
    facts.archived_targets = defaultdict(set)
    for mid, v in facts.current.items():
        if facts.masters[mid]["kind"] == "machine":
            amp, target = (
                number(v["fields"], "machine_a"),
                number(v["fields"], "target"),
            )
            if amp is not None and target is not None:
                facts.archived_targets[amp].add(target)
    facts.openings, facts.reports, facts.events, facts.candidates = (
        defaultdict(list, image[k])
        for k in ("openings", "reports", "events", "candidates")
    )
    facts.state = {d: execution_state(events) for d, events in facts.events.items()}
    facts.published, facts.published_tasks = (
        image["published"],
        image["published_tasks"],
    )
    facts.equipment_checks, facts.setup_references = {}, {}
    return facts, image["source"], image["jobs"], image["reference"]
