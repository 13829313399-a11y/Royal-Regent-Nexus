"""One versioned draft per plant. The journal and releases never get overwritten."""

from sqlalchemy import JSON, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Draft(Base):
    __tablename__ = "injection_center_drafts"
    factory: Mapped[str] = mapped_column(String(24), primary_key=True)
    version: Mapped[int]
    data: Mapped[dict] = mapped_column(JSON)


class Master(Base):
    __tablename__ = "injection_center_masters"
    factory: Mapped[str] = mapped_column(String(24), primary_key=True)
    mold: Mapped[str] = mapped_column(String(180), primary_key=True)
    data: Mapped[dict] = mapped_column(JSON)


class Shot(Base):
    __tablename__ = "injection_center_shots"
    __table_args__ = (Index("ix_center_shots_order_day", "line", "day"),)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    line: Mapped[str] = mapped_column(String(64))
    factory: Mapped[str] = mapped_column(String(24))
    day: Mapped[str] = mapped_column(String(10))
    shift: Mapped[str] = mapped_column(String(8))
    qty: Mapped[int]
    actor: Mapped[str]
    stamp: Mapped[str]
    note: Mapped[str]


class Change(Base):
    __tablename__ = "injection_center_changes"
    __table_args__ = (
        UniqueConstraint("factory", "version"),
        UniqueConstraint("factory", "key"),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    factory: Mapped[str] = mapped_column(String(24))
    version: Mapped[int]
    key: Mapped[str] = mapped_column(String(96))
    digest: Mapped[str]
    actor: Mapped[str]
    stamp: Mapped[str]
    kind: Mapped[str]
    details: Mapped[dict] = mapped_column(JSON)


class Release(Base):
    __tablename__ = "injection_center_releases"
    factory: Mapped[str] = mapped_column(String(24), primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True)
    stamp: Mapped[str]
    actor: Mapped[str]
    rows: Mapped[list] = mapped_column(JSON)


class Shipment(Base):
    __tablename__ = "injection_center_shipments"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    origin: Mapped[str] = mapped_column(String(24))
    target: Mapped[str] = mapped_column(String(24))
    data: Mapped[dict] = mapped_column(JSON)
