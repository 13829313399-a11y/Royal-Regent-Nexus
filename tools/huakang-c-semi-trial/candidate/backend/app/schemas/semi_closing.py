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
    expected_version: str = Field(default='', max_length=64)
    note: str = Field(default='', max_length=1000)


class PeriodUnlock(PeriodCommand):
    expected_lock_version: str = Field(default='', max_length=64)
    reason: str = Field(min_length=1, max_length=1000)
