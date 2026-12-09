"""Immutable customer PO price reference revisions; never factory prices."""
from sqlalchemy import CheckConstraint, Integer, JSON, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column
from app.db import Base


class CustomerPOPriceReference(Base):
    __tablename__ = 'customer_po_price_references'
    __table_args__ = (CheckConstraint('revision > 0', name='ck_po_price_revision'),)
    factory_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    customer_code: Mapped[str] = mapped_column(String(64), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    file_name: Mapped[str] = mapped_column(String(255))
    sha256: Mapped[str] = mapped_column(String(64))
    actor: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[str] = mapped_column(String(40))
    entries: Mapped[list] = mapped_column(JSON)
    content: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
