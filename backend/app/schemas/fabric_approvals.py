from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.material_handover import ReceiptPurchaseLinkInput


Source = Literal['MOVEMENT', 'RECEIPT', 'SUBCONTRACT', 'COUNT', 'METADATA', 'PRICE', 'STATUS', 'PURCHASE_LINK']


class Proposal(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    factory_id: Literal['huakang-c']
    source: Source
    target_id: str = Field(min_length=1, max_length=128)
    command: dict
    mode: Literal['SUBMIT', 'DIRECT'] = 'SUBMIT'


class StockChange(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    factory_id: Literal['huakang-c']
    request_id: UUID
    expected_revision: int = Field(ge=0)
    business_date: date
    reason: str = Field(min_length=1, max_length=1000)


class PriceChange(StockChange):
    unit_price: str = Field(pattern=r'^[0-9]{1,12}(\.[0-9]{1,6})?$', max_length=19)
    currency: Literal['CNY', 'HKD', 'USD', 'EUR']


class StatusChange(StockChange):
    status: Literal['NORMAL', 'COMMON', 'UNASSIGNED', 'STALE', 'IMPAIRMENT']
    reason_code: Literal['FINISHED_REMAINDER', 'ORDER_CANCELLED', 'GENERAL_RESERVE', 'URGENT_BORROWING', 'OTHER'] | None = None
    authorizer: str = Field(default='', max_length=128)
    authorization_basis: str = Field(default='', max_length=1000)
    impairment_unit_price: str | None = Field(default=None, pattern=r'^[0-9]{1,12}(\.[0-9]{1,6})?$', max_length=19)


class ReviewedPurchaseLink(ReceiptPurchaseLinkInput):
    review_reason: str = Field(min_length=1, max_length=1000)


class MonthControl(BaseModel):
    factory_id: Literal['huakang-c']
