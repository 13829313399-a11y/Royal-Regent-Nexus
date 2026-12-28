from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.warehouse_operations import IssueReview

RollMode = Literal['WHOLE', 'CUT']


class IssuePick(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    batch_id: str = Field(min_length=1, max_length=64)
    original_id: str = Field(default='', max_length=64)
    quantity: str = Field(min_length=1, max_length=32)
    mode: RollMode | None = Field(default=None, exclude_if=lambda value: value is None)


class RollIssue(BaseModel):
    issue_review: IssueReview | None = Field(default=None, exclude_if=lambda value: value is None)
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    factory_id: Literal['huakang-c']
    request_id: UUID
    business_date: date
    expected_revision: int = Field(ge=0)
    counterparty: str = Field(default='', max_length=255)
    reason: str = Field(default='', max_length=1000)
    source_no: str = Field(default='', max_length=128, exclude_if=lambda value: not value)
    destination: Literal['INDONESIA'] | None = Field(default=None, exclude_if=lambda value: value is None)
    approval_action: Literal['SUBMIT'] | None = Field(default=None, exclude_if=lambda value: value is None)
    items: list[IssuePick] = Field(min_length=1, max_length=100)


class Decision(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    factory_id: Literal['huakang-c']
    decision: Literal['APPROVE', 'RETURN']
    reason: str = Field(default='', max_length=1000)
