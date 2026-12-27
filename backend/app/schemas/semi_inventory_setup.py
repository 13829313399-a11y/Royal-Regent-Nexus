from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


BatchId = Annotated[str, Field(min_length=1, max_length=64)]


class SemiInventoryCommand(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    factory_id: Literal['huakang-c']
    request_id: UUID


class SemiCountCreate(SemiInventoryCommand):
    batch_ids: list[BatchId] = Field(min_length=1, max_length=1000)
    reason: str = Field(default='', max_length=1000)


class SemiCountLine(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    batch_id: BatchId
    actual: str = Field(default='', max_length=32)
    reason: str = Field(default='', max_length=1000)


class SemiCountAction(SemiInventoryCommand):
    action: Literal['SAVE', 'REFRESH', 'SUBMIT', 'POST', 'CANCEL', 'HANDOVER', 'RETURN', 'REVIEW', 'DEFER']
    expected_revision: int = Field(ge=1)
    business_date: date
    lines: list[SemiCountLine] = Field(default_factory=list, max_length=1000)
    confirmed: bool = False
    reason: str = Field(default='', max_length=1000)
    target_id: str = Field(default='', max_length=128)
    review_pending: bool = False
    remove_reversed_ids: list[BatchId] = Field(default_factory=list, max_length=1000)
