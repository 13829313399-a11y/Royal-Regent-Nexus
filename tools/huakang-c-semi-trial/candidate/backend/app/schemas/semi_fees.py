"""Explicit fee evidence commands, independent of physical warehouse posting."""
from datetime import date
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field

class FeeCommand(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    factory_id: Literal['huakang-c']
    request_id: UUID
    expected_revision: int = Field(ge=0)
    action: Literal['QUOTE','PRICE','CONFIRM','UNCONFIRM','DEDUCTION','VOID_DEDUCTION','FREE_REWORK']
    business_date: date
    processor_id: str = Field(default='',max_length=64)
    item_code: str = Field(default='',max_length=128)
    process_state: str = Field(default='',max_length=64)
    unit: str = Field(default='',max_length=32)
    purpose: str = Field(default='',max_length=255)
    task_id: str = Field(default='',max_length=64)
    target_id: str = Field(default='',max_length=64)
    source_no: str = Field(default='',max_length=128)
    amount: str = Field(default='',max_length=32)
    free: bool = False
    reason: str = Field(min_length=1,max_length=1000)
