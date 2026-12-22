"""Independent spool loan ledger for the Huakang C fabric warehouse."""
from datetime import date

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class FabricSpoolLedgerState(Base):
    __tablename__ = 'fabric_spool_ledger_state'
    __table_args__ = (
        CheckConstraint("factory_id = 'huakang-c'", name='ck_fabric_spool_state_factory'),
        CheckConstraint('revision >= 0', name='ck_fabric_spool_state_revision'),
    )

    factory_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer)


class FabricSpoolEntry(Base):
    __tablename__ = 'fabric_spool_entries'
    __table_args__ = (
        UniqueConstraint('factory_id', 'sequence', name='uq_fabric_spool_sequence'),
        Index('ix_fabric_spool_party_day', 'factory_id', 'party_key', 'business_date', 'sequence'),
        CheckConstraint("party_type IN ('SUPPLIER', 'WORKSHOP')", name='ck_fabric_spool_party_type'),
        CheckConstraint("direction IN ('LEND', 'RETURN')", name='ck_fabric_spool_direction'),
        CheckConstraint('quantity BETWEEN 1 AND 1000000000', name='ck_fabric_spool_quantity'),
    )

    request_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    factory_id: Mapped[str] = mapped_column(ForeignKey('fabric_spool_ledger_state.factory_id'))
    sequence: Mapped[int] = mapped_column(Integer)
    request_hash: Mapped[str] = mapped_column(String(64))
    business_date: Mapped[date] = mapped_column(Date)
    party_key: Mapped[str] = mapped_column(String(64))
    party_type: Mapped[str] = mapped_column(String(8))
    party_name: Mapped[str] = mapped_column(String(128))
    direction: Mapped[str] = mapped_column(String(6))
    quantity: Mapped[int] = mapped_column(Integer)
    actor_id: Mapped[str] = mapped_column(String(64))
    actor_name: Mapped[str] = mapped_column(String(128))
    note: Mapped[str] = mapped_column(String(500))
    occurred_at: Mapped[str] = mapped_column(String(40))


class FabricSpoolFlow(Base):
    """One immutable movement per warehouse posting or confirmed empty handoff."""
    __tablename__ = 'fabric_spool_flows'
    __table_args__ = (
        CheckConstraint("factory_id = 'huakang-c'", name='ck_fabric_flow_factory'),
        UniqueConstraint('factory_id', 'sequence', name='uq_fabric_flow_sequence'),
    )

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    factory_id: Mapped[str] = mapped_column(String(64))
    sequence: Mapped[int] = mapped_column(Integer)
    business_date: Mapped[str] = mapped_column(String(10))
    payload_json: Mapped[str] = mapped_column(Text)
