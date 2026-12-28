from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


Month = Annotated[str, Field(pattern=r'^[0-9]{4}-(0[1-9]|1[0-2])$')]


class PeriodCommand(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    factory_id: Literal['huakang-c']
    month: Month
    request_id: UUID


class PeriodLock(PeriodCommand):
    confirmed: bool = False
    confirmed_early: bool = Field(default=False, exclude_if=lambda value: not value)
    expected_version: str = Field(default='', max_length=64)
    note: str = Field(default='', max_length=1000)


class PeriodUnlock(PeriodCommand):
    expected_lock_version: str = Field(default='', max_length=64)
    reason: str = Field(min_length=1, max_length=1000)
    financial_status: Literal['UNKNOWN', 'UNSETTLED', 'SETTLED'] = Field(
        default='UNKNOWN', exclude_if=lambda v: v == 'UNKNOWN'
    )
    financial_reference: str = Field(default='', max_length=128, exclude_if=lambda v: not v)
    confirmed_unsettled: bool = Field(default=False, exclude_if=lambda v: not v)
    disposition: Literal['REOPEN', 'CURRENT_PERIOD_DIFFERENCE'] = Field(
        default='REOPEN', exclude_if=lambda v: v == 'REOPEN'
    )


class PeriodCutoff(PeriodCommand):
    effective_month: Month
    expected_revision: int = Field(ge=0)
    receipt_day: int = Field(ge=0, le=31)
    issue_day: int = Field(ge=0, le=31)
    reason: str = Field(min_length=1, max_length=1000)


class PeriodAssignment(PeriodCommand):
    check_id: str = Field(min_length=1, max_length=128)
    target_id: str = Field(min_length=1, max_length=128)
    expected_version: str = Field(min_length=1, max_length=64)
    reason: str = Field(min_length=1, max_length=1000)
