"""Reversible storage for old, normal, retained (v3) printer events on PostgreSQL."""

import hashlib
import json
import math
import os
import re
from collections import namedtuple
from functools import lru_cache

from fastapi import HTTPException
from sqlalchemy import (
    BigInteger,
    Integer,
    LargeBinary,
    String,
    Text,
    inspect,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.services.three_d_pack_schema import ArchiveBase

FACTORY = "huakang-a"
VERSION = "rr-three-d-events-zstd-v1"
LIMIT = 4 * 1024 * 1024
NORMAL = {"IDLE", "RUNNING", "PAUSE", "FINISH", "PREPARE"}
CANONICAL = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
Event = namedtuple(
    "Event",
    (
        "id factory_id connector_instance_id printer_id machine_no connection_session_id sequence "
        "observed_at received_at state progress remaining_minutes current_file temperatures_json "
        "error_code error_text payload_version raw_payload_json"
    ),
)
Encoded = namedtuple(
    "Encoded",
    (
        "factory_id connector_instance_id printer_id machine_no session_id state hour_at "
        "last_received ids seqs observed received plain_size body checksum"
    ),
)


class Block(ArchiveBase):
    __tablename__ = "three_d_printing_event_blocks"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    factory_id: Mapped[str] = mapped_column(String(64))
    connector_instance_id: Mapped[str] = mapped_column(String(96))
    printer_id: Mapped[str] = mapped_column(String(96))
    machine_no: Mapped[int] = mapped_column(Integer)
    session_id: Mapped[str] = mapped_column(String(96))
    state: Mapped[str] = mapped_column(String(32))
    hour_at: Mapped[str] = mapped_column(String(13))
    last_received: Mapped[str] = mapped_column(String(32))
    ids: Mapped[list[str]] = mapped_column(ARRAY(UUID(as_uuid=False)))
    seqs: Mapped[list[int]] = mapped_column(ARRAY(BigInteger))
    observed: Mapped[list[str]] = mapped_column(ARRAY(Text))
    received: Mapped[list[str]] = mapped_column(ARRAY(Text))
    plain_size: Mapped[int] = mapped_column(Integer)
    body: Mapped[bytes] = mapped_column(LargeBinary)
    checksum: Mapped[bytes] = mapped_column(LargeBinary)


class Key(ArchiveBase):
    __tablename__ = "three_d_printing_event_keys"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    block_id: Mapped[int] = mapped_column(BigInteger)


@lru_cache(maxsize=1)
def codec():
    """Python 3.14 has zstd built in. The pinned 3.13 API image ships libzstd."""
    try:
        from compression import zstd
    except ImportError:
        import ctypes as ct
        from ctypes.util import find_library

        lib = ct.CDLL(find_library("zstd") or "libzstd.so.1")
        size = ct.c_size_t
        lib.ZSTD_isError.argtypes = (size,)
        lib.ZSTD_isError.restype = ct.c_uint
        lib.ZSTD_compressBound.argtypes = (size,)
        lib.ZSTD_compressBound.restype = size
        args = (ct.c_void_p, size, ct.c_char_p, size)
        lib.ZSTD_compress.argtypes = args + (ct.c_int,)
        lib.ZSTD_decompress.argtypes = args
        lib.ZSTD_compress.restype = lib.ZSTD_decompress.restype = size

        def transform(fn, data, capacity, *options):
            dest = ct.create_string_buffer(capacity)
            result = fn(dest, capacity, data, len(data), *options)
            if lib.ZSTD_isError(result) or result > capacity:
                raise ValueError("invalid_zstd_event_frame")
            return dest.raw[:result]

        def compress(data):
            return transform(
                lib.ZSTD_compress, data, lib.ZSTD_compressBound(len(data)), 5
            )

        def decompress(data, capacity):
            return transform(lib.ZSTD_decompress, data, capacity)
    else:

        def compress(data):
            return zstd.compress(data, level=5)

        def decompress(data, capacity):
            dec = zstd.ZstdDecompressor()
            result = dec.decompress(data, max_length=capacity + 1)
            if not dec.eof or dec.unused_data:
                raise ValueError("invalid_zstd_event_frame")
            return result

    return compress, decompress


def ordinary(row):
    if (
        row.factory_id != FACTORY
        or row.payload_version != 3
        or row.state not in NORMAL
        or row.error_code not in ("", "0")
        or row.error_text
        or not CANONICAL.fullmatch(row.id)
        or not row.connection_session_id
        or not row.observed_at
        or not row.received_at
    ):
        return False
    try:
        evidence = json.loads(row.raw_payload_json)
        temps = json.loads(row.temperatures_json)
        return (
            evidence.get("connected") is True
            and set(evidence) <= {"_sha256", "connected", "device_job_key"}
            and bool(re.fullmatch("[0-9a-f]{64}", evidence.get("_sha256", "")))
            and all(
                math.isfinite(temps[k]) and temps[k] <= limit
                for k, limit in (("nozzle", 320), ("bed", 130))
            )
        )
    except (ValueError, TypeError, AttributeError, KeyError, OverflowError):
        return False


def group(row):
    return (
        row.factory_id,
        row.connector_instance_id,
        row.printer_id,
        row.machine_no,
        row.connection_session_id,
        row.state,
        row.observed_at[:13],
    )


def projection(rows):
    header = group(rows[0])
    if (
        not 1 <= len(rows) <= 2048
        or any(group(r) != header for r in rows)
        or len({r.id for r in rows}) != len(rows)
        or len({r.sequence for r in rows}) != len(rows)
    ):
        raise ValueError("invalid_event_group")
    received = [r.received_at for r in rows]
    return (
        *header,
        max(received),
        [r.id for r in rows],
        [r.sequence for r in rows],
        [r.observed_at for r in rows],
        received,
    )


def encode(rows):
    if not rows or not all(ordinary(r) for r in rows):
        raise ValueError("not_ordinary_events")
    data = json.dumps(rows, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(data) > LIMIT:
        raise ValueError("oversized_event_group")
    return Encoded(
        *projection(rows), len(data), codec()[0](data), hashlib.sha256(data).digest()
    )


def decode(block):
    if not 0 < block.plain_size <= LIMIT or len(block.body) > LIMIT * 2:
        raise ValueError("bad_event_block_size")
    data = codec()[1](block.body, block.plain_size)
    if len(data) != block.plain_size or hashlib.sha256(data).digest() != block.checksum:
        raise ValueError("event_checksum_mismatch")
    rows = [Event(*r) for r in json.loads(data)]
    if not rows or projection(rows) != tuple(
        getattr(block, k) for k in Encoded._fields[:-3]
    ):
        raise ValueError("event_projection_mismatch")
    return rows


@lru_cache(maxsize=16)
def available(engine):
    if engine.dialect.name != "postgresql":
        return False
    with engine.connect() as conn:
        db = inspect(conn)
        tables = (Block.__tablename__, Key.__tablename__)
        trigger = conn.scalar(
            text("""
            SELECT EXISTS (SELECT 1 FROM pg_trigger
            WHERE tgrelid = to_regclass('three_d_printing_printer_state_events')
              AND tgname='rr3d_reserved_event' AND tgenabled IN ('O', 'A'))
        """)
        )
        if (
            not trigger
            and not any(db.has_table(t) for t in tables)
            and os.getenv("THREE_D_REQUIRE_COLD") != "1"
        ):
            return False
        for model in (Block, Key):
            name = model.__tablename__
            if (
                not trigger
                or not db.has_table(name)
                or db.get_table_comment(name)["text"] != VERSION
            ):
                raise RuntimeError("Missing 3D event archive or write guard")
            columns = {c["name"]: c for c in db.get_columns(name)}
            if (
                columns.keys() != set(model.__table__.columns.keys())
                or any(
                    c["nullable"]
                    or c["type"].compile(dialect=conn.dialect)
                    != model.__table__.c[k].type.compile(dialect=conn.dialect)
                    for k, c in columns.items()
                )
                or db.get_pk_constraint(name)["constrained_columns"] != ["id"]
            ):
                raise RuntimeError("Invalid 3D event archive")
        indexes = set(
            conn.scalars(
                text("""
            SELECT indexrelid::regclass::text FROM pg_index
            WHERE indrelid=to_regclass('three_d_printing_event_blocks')
              AND indisvalid AND indisready
        """)
            )
        )
        if (
            not {"ix_3d_block_session", "ix_3d_block_clock", "ix_3d_block_recent"}
            <= indexes
        ):
            raise RuntimeError("Missing 3D event archive index")
        compress, decompress = codec()
        if decompress(compress(b"3D"), 2) != b"3D":
            raise RuntimeError("3D event archive self-test failed")
    return True


def find_ids(db, ids):
    wanted = {key for key in ids if CANONICAL.fullmatch(key)}
    if not wanted or not available(db.get_bind()):
        return {}
    refs = dict(
        db.execute(select(Key.id, Key.block_id).where(Key.id.in_(wanted))).all()
    )
    if not refs:
        return {}
    result = {}
    for block in db.scalars(select(Block).where(Block.id.in_(set(refs.values())))):
        for event in decode(block):
            if refs.get(event.id) == block.id:
                result[event.id] = bytes.fromhex(
                    json.loads(event.raw_payload_json)["_sha256"]
                )
    if result.keys() != refs.keys():
        raise ValueError("event_key_mismatch")
    return result


def guard_sequence(db, payload, last):
    if (
        available(db.get_bind())
        and db.scalar(
            select(Block.id)
            .where(
                Block.printer_id == payload.printer_id,
                Block.session_id == payload.connection_session_id,
                Block.seqs.overlap(list(range(payload.sequence, last + 1))),
            )
            .limit(1)
        )
        is not None
    ):
        raise HTTPException(409, "设备会话序号已使用")


def recent(db, printer_id, events):
    if not available(db.get_bind()):
        return
    query = select(Block).where(
        Block.factory_id == FACTORY, Block.printer_id == printer_id
    )
    if len(events) >= 100:
        query = query.where(Block.last_received >= events[-1].received_at)
    for block in db.scalars(
        query.order_by(Block.last_received.desc(), Block.id.desc()).limit(100)
    ):
        yield from decode(block)


def replay(db, start, end):
    query = select(Block).where(Block.factory_id == FACTORY)
    if start:
        query = query.where(Block.hour_at >= start[:13])
    if end:
        query = query.where(Block.hour_at <= end[:13])
    for block in db.scalars(query.execution_options(yield_per=64)):
        for event in decode(block):
            if (not start or event.observed_at >= start) and (
                not end or event.observed_at <= end
            ):
                yield event
