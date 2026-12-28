"""Optional PostgreSQL storage for 3D. Kept outside main create_all and the QC release marker."""
from functools import lru_cache
import os
from sqlalchemy import BigInteger, CheckConstraint, Index, Integer, LargeBinary, String, Text, inspect, text
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

VERSION = "rr-three-d-packs-v1"


class ArchiveBase(DeclarativeBase):
    pass


class Pack(ArchiveBase):
    """Lossless bodies and independently readable, exact clocks of ordinary observations."""
    __tablename__ = "three_d_printing_telemetry_packs"
    __table_args__ = (
        CheckConstraint(
            "cardinality(ids) BETWEEN 1 AND 4096 AND cardinality(ids)=cardinality(observed) "
            "AND cardinality(ids)=cardinality(received) AND octet_length(checksum)=32",
            name="ck_3d_pack_arrays"),
        Index("ix_3d_pack_recent", "factory_id", "printer_id", "kind", "last_received"),
        Index("ix_3d_pack_clock", "factory_id", "machine_no", "hour_at"),
        Index("ix_3d_pack_ids", "ids", postgresql_using="gin"),
        Index("ix_3d_pack_session", "printer_id", "session_id", "last_seq"),
        Index("ix_3d_pack_expire", "kind", "last_received"),
        CheckConstraint("kind in ('journal','clock')", name="ck_3d_pack_kind"),
        {"comment": VERSION},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    factory_id: Mapped[str] = mapped_column(String(64))
    printer_id: Mapped[str] = mapped_column(String(96))
    machine_no: Mapped[int] = mapped_column(Integer)
    session_id: Mapped[str] = mapped_column(String(96))
    first_seq: Mapped[int] = mapped_column(BigInteger)
    last_seq: Mapped[int] = mapped_column(BigInteger)
    state: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(12))
    hour_at: Mapped[str] = mapped_column(String(13))
    last_received: Mapped[str] = mapped_column(String(32))
    ids: Mapped[list[str]] = mapped_column(ARRAY(UUID(as_uuid=False)))
    observed: Mapped[list[str]] = mapped_column(ARRAY(Text))
    received: Mapped[list[str]] = mapped_column(ARRAY(Text))
    body: Mapped[bytes] = mapped_column(LargeBinary)
    checksum: Mapped[bytes] = mapped_column(LargeBinary(32))


def verify(connection):
    inspector = inspect(connection)
    name = Pack.__tablename__
    if not inspector.has_table(name):
        return False
    columns = {c["name"]: c for c in inspector.get_columns(name)}
    indexes = {i["name"]: i for i in inspector.get_indexes(name)}
    valid = set(connection.scalars(text("""
        SELECT i.relname FROM pg_index x JOIN pg_class i ON x.indexrelid=i.oid
        WHERE x.indrelid=to_regclass(:name) AND x.indisvalid AND x.indisready
    """), {"name": name}))
    checks = {c["name"] for c in inspector.get_check_constraints(name)}
    if (inspector.get_table_comment(name)["text"] != VERSION
            or columns.keys() != set(Pack.__table__.columns.keys())
            or any(c["nullable"] or c["type"].compile(dialect=connection.dialect)
                   != Pack.__table__.c[k].type.compile(dialect=connection.dialect)
                   for k, c in columns.items())
            or not {"ck_3d_pack_arrays", "ck_3d_pack_kind"} <= checks
            or any(i.name not in valid or i.name not in indexes or
                   list(i.columns.keys()) != indexes[i.name]["column_names"]
                   for i in Pack.__table__.indexes)
            or indexes["ix_3d_pack_ids"].get("dialect_options", {}).get("postgresql_using") != "gin"):
        raise RuntimeError("Incomplete 3D archive installation")
    return True


@lru_cache(maxsize=16)
def available(engine):
    if engine.dialect.name != "postgresql":
        return False
    with engine.connect() as connection:
        present = verify(connection)
        if not present and os.environ.get("THREE_D_REQUIRE_PACKS") == "1":
            raise RuntimeError("3D telemetry archive is required but missing")
        return present
