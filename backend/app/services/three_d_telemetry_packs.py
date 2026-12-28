"""PostgreSQL lossless observation blocks. No synthetic observations or clocks."""

import hashlib
import json
from collections import defaultdict
from types import SimpleNamespace
from uuid import UUID
import zlib

from fastapi import HTTPException
from sqlalchemy import select

from app.services import three_d_event_archive as archive
from app.services.three_d_pack_schema import Pack, available
from app.services.three_d_telemetry_storage import payload_digest

FACTORY = "huakang-a"


def canonical_id(value):
    try:
        return str(UUID(value)) == value
    except (ValueError, TypeError, AttributeError):
        return False


def checksum(row):
    header = [row.factory_id, row.printer_id, row.machine_no, row.session_id, row.first_seq,
              row.last_seq, row.state, row.kind, row.hour_at, row.last_received,
              row.ids, row.observed, row.received]
    digest = hashlib.sha256(json.dumps(header, separators=(",", ":")).encode())
    digest.update(row.body)
    return digest.digest()


def block(*, kind, machine_no, state, ids, observed, received, values,
          printer_id="", session_id="", first_seq=0, last_seq=0):
    if (not 1 <= len(ids) <= 4096 or len(ids) != len(set(ids)) or
            not len(ids) == len(observed) == len(received) == len(values)
            or any(not canonical_id(i) for i in ids)
            or any(not t or t[:13] != observed[0][:13] for t in observed)):
        raise ValueError("invalid_telemetry_pack")
    if kind == "clock":
        if any(len(digest) != 32 for digest in values):
            raise ValueError("invalid_clock_digest")
        body = b"".join(values)
    elif kind == "journal":
        if (not session_id or not printer_id or last_seq - first_seq + 1 != len(ids)
                or state not in {"RUNNING", "FINISH", "IDLE", "PREPARE", "PAUSE"}):
            raise ValueError("invalid_journal_pack")
        for i, value in enumerate(values):
            raw = json.loads(value)
            if (raw["event_id"] != ids[i] or raw["factory_id"] != FACTORY
                    or raw["printer_id"] != printer_id or raw["connection_session_id"] != session_id
                    or not raw["connected"] or raw["state"] != state or raw["sequence"] != first_seq + i
                    or raw["error_code"] not in {"", "0"} or raw["nozzle_temperature"] > 320
                    or raw["bed_temperature"] > 130):
                raise ValueError("invalid_ordinary_frame")
        body = zlib.compress(json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode(), 3)
    else:
        raise ValueError("unknown_telemetry_pack")
    row = Pack(factory_id=FACTORY, machine_no=machine_no, state=state, kind=kind,
               hour_at=observed[0][:13], last_received=max(received),
               ids=ids, observed=observed, received=received, body=body,
               printer_id=printer_id, session_id=session_id, first_seq=first_seq, last_seq=last_seq)
    row.checksum = checksum(row)
    return row


def unpack(row):
    if row.checksum != checksum(row):
        raise ValueError("telemetry_pack_checksum_mismatch")
    if row.kind == "clock":
        return [row.body[i:i + 32] for i in range(0, len(row.body), 32)]
    return json.loads(zlib.decompress(row.body))


def find_ids(db, ids):
    valid = [i for i in ids if canonical_id(i)]
    found = archive.find_ids(db, valid)
    if not valid or not available(db.get_bind()):
        return found
    wanted = set(valid)
    for row in db.scalars(select(Pack).where(Pack.ids.overlap(valid))):
        values = unpack(row)
        for index, key in enumerate(row.ids):
            if key not in wanted:
                continue
            if key in found or row.factory_id != FACTORY:
                raise HTTPException(409, "历史事件标识冲突")
            if row.kind == "clock":
                found[key] = values[index]
            else:
                found[key] = payload_digest(values[index])
    return found


def guard_sequence(db, payload, last):
    archive.guard_sequence(db, payload, last)
    if not available(db.get_bind()):
        return
    # Retained event sequences remain reserved even if a session name is reused.
    query = select(Pack).where(
        Pack.printer_id == payload.printer_id, Pack.session_id == payload.connection_session_id,
        Pack.last_seq >= payload.sequence, Pack.first_seq <= last,
    )
    if db.scalar(query.limit(1)):
        raise HTTPException(409, "设备会话序号已使用")


def event_rows(row):
    if row.kind == "journal":
        for i, body in enumerate(unpack(row)):
            report = json.loads(body)
            yield SimpleNamespace(
                id=row.ids[i], state=row.state, observed_at=row.observed[i], received_at=row.received[i],
                connection_session_id=row.session_id, raw_payload_json=body, payload_version=2, error_text="",
                printer_id=row.printer_id, machine_no=row.machine_no, sequence=report["sequence"],
                progress=0, current_file="", factory_id=row.factory_id,
            )


def recent(db, printer_id, events):
    """Expose the latest original frames even when the tail contains compressed reports."""
    frames = {e.id: e for e in events}
    for frame in archive.recent(db, printer_id, events):
        frames[frame.id] = frame
    if not available(db.get_bind()):
        return events if len(frames) == len(events) else sorted(
            frames.values(), key=lambda e: (e.received_at, e.observed_at, e.id), reverse=True)[:100]
    query = select(Pack).where(Pack.factory_id == FACTORY, Pack.printer_id == printer_id,
                               Pack.kind == "journal")
    if len(events) >= 100:
        query = query.where(Pack.last_received >= events[-1].received_at)
    for row in db.scalars(query.order_by(Pack.last_received.desc(), Pack.id.desc()).limit(100)):
        for event in event_rows(row):
            frames[event.id] = event
    return sorted(frames.values(), key=lambda e: (e.received_at, e.observed_at, e.id), reverse=True)[:100]


def clocks(records):
    """Group exact, non-alarming timing facts, with a per-event retry proof."""
    groups = defaultdict(list)
    for machine, state, key, observed, received, digest in records:
        groups[machine, state, observed[:13]].append((key, observed, received, digest))
    for (machine, state, _), rows in groups.items():
        for start in range(0, len(rows), 2048):
            ids, observed, received, digests = map(list, zip(*rows[start:start + 2048]))
            yield block(kind="clock", machine_no=machine, state=state, ids=ids,
                        observed=observed, received=received, values=digests)


def expire_journals(db, cutoff, limit=600, *, execute=True, frame_limit=None):
    """Never expire part of a batch. Clocks replace journals atomically."""
    query = select(Pack).where(Pack.factory_id == FACTORY, Pack.kind == "journal",
                               Pack.last_received < cutoff).order_by(Pack.last_received).limit(limit)
    facts = []
    for row in db.scalars(query.with_for_update() if execute else query):
        if frame_limit is not None and len(facts) + len(row.ids) > frame_limit:
            break
        bodies = unpack(row)
        for key, observed, received, body in zip(row.ids, row.observed, row.received, bodies, strict=True):
            facts.append((row.machine_no, row.state, key, observed, received, payload_digest(body)))
        if execute:
            db.delete(row)
    if execute:
        db.add_all(clocks(facts))
    return len(facts)
