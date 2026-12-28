"""Paged carton movement history, without changing the legacy list contract."""

from decimal import Decimal

from pydantic import BaseModel

from app.schemas.carton_procurement import CartonInventoryMovementOut


class CartonInventoryHistoryMovementOut(CartonInventoryMovementOut):
    # Computed from the full factory ledger, even when the reversal is on another page.
    is_reversed: bool = False
    returned_quantity: Decimal | None = None
    returnable_quantity: Decimal | None = None
    original_issue_document: str = ""


class CartonInventoryHistoryListOut(BaseModel):
    factory_id: str
    total: int
    limit: int
    offset: int
    items: list[CartonInventoryHistoryMovementOut]
