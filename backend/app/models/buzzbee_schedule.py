"""Editable business schedules are independent of confirmed orders and shipments."""
from sqlalchemy import Integer, JSON, LargeBinary, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class BuzzBeeScheduleBook(Base):
    __tablename__ = "buzzbee_schedule_books"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    filename: Mapped[str] = mapped_column(String(255))
    source: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    layout: Mapped[dict] = mapped_column(JSON)
    revision: Mapped[int] = mapped_column(Integer)
    last_digest: Mapped[str] = mapped_column(String(64))


class BuzzBeeScheduleRow(Base):
    __tablename__ = "buzzbee_schedule_rows"
    __table_args__ = (UniqueConstraint("book_id", "sheet", "position", name="uq_buzzbee_schedule_position"),)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    book_id: Mapped[str] = mapped_column(String(64), default="huaxing/buzzbee")
    sheet: Mapped[str] = mapped_column(String(16))
    position: Mapped[int] = mapped_column(Integer)
    identity: Mapped[str] = mapped_column(String(64))
    link: Mapped[str] = mapped_column(String(64), index=True)
    cells: Mapped[dict] = mapped_column(JSON)
    baseline: Mapped[dict] = mapped_column(JSON)
    versions: Mapped[dict] = mapped_column(JSON)
    # Fields whose current value must be written back over the immutable XLSX.
    changes: Mapped[dict] = mapped_column(JSON)


class BuzzBeeScheduleEdit(Base):
    __tablename__ = "buzzbee_schedule_edits"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, index=True)
    book_id: Mapped[str] = mapped_column(String(64), index=True, default="huaxing/buzzbee")
    actor: Mapped[str] = mapped_column(String(255))
    at: Mapped[str] = mapped_column(String(32))
    origin: Mapped[str] = mapped_column(String(16))
    details: Mapped[list] = mapped_column(JSON)
