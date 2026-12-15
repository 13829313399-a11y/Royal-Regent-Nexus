"""Append-only history of fabric warehouse accounting controls."""
from sqlalchemy import Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class FabricPeriodEvent(Base):
    __tablename__ = 'fabric_period_events'
    __table_args__ = (
        UniqueConstraint('factory_id', 'month', 'revision', name='uq_fabric_period_revision'),
        Index('ix_fabric_period_month', 'factory_id', 'month', 'revision'),
    )

    request_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    factory_id: Mapped[str] = mapped_column(String(64))
    month: Mapped[str] = mapped_column(String(7))
    revision: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(12))
    payload_json: Mapped[str] = mapped_column(Text)
    request_hash: Mapped[str] = mapped_column(String(64))
    actor_name: Mapped[str] = mapped_column(String(128))
    actor_id: Mapped[str] = mapped_column(String(64))
    occurred_at: Mapped[str] = mapped_column(String(40))
