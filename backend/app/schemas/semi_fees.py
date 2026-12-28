"""Explicit fee evidence commands, independent of physical warehouse posting."""

from datetime import date
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field


class StatementLine(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    id: str = Field(min_length=1, max_length=64)
    supplier_amount: str | None = Field(default=None, max_length=32)
    disputed: bool = False
    agreed_amount: str | None = Field(default=None, max_length=32)
    reason: str = Field(default='', max_length=1000)


class SupplierImport(BaseModel):
    model_config = ConfigDict(extra='forbid')
    filename: str = Field(min_length=1, max_length=160)
    token: str = Field(min_length=64, max_length=64)
    content_base64: str = Field(min_length=1, max_length=349528)


class TaskEstimate(BaseModel):
    """Current draft facts only. No price or quote identifier is accepted from the caller."""

    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    factory_id: Literal['huakang-c']
    business_date: date
    processor_id: str = Field(min_length=1, max_length=64)
    item_code: str = Field(min_length=1, max_length=128)
    process_state: str = Field(min_length=1, max_length=64)
    unit: str = Field(min_length=1, max_length=32)
    purpose: str = Field(default='', max_length=255)
    quantity: str = Field(default='', max_length=32)


class FeeCommand(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    factory_id: Literal['huakang-c']
    request_id: UUID
    expected_revision: int = Field(ge=0)
    action: Literal[
        'QUOTE',
        'VOID_QUOTE',
        'DAMAGE_REPORT',
        'DAMAGE_REVIEW',
        'PRICE',
        'CONFIRM',
        'UNCONFIRM',
        'DEDUCTION',
        'VOID_DEDUCTION',
        'FREE_REWORK',
        'CHECK',
        'DISPUTE',
        'RESOLVE_DISPUTE',
        'STATEMENT_CHECK',
        'STATEMENT_CONFIRM',
        'STATEMENT_REVOKE',
    ]
    business_date: date
    processor_id: str = Field(default='', max_length=64)
    item_code: str = Field(default='', max_length=128)
    process_state: str = Field(default='', max_length=64)
    unit: str = Field(default='', max_length=32)
    purpose: str = Field(default='', max_length=255)
    task_id: str = Field(default='', max_length=64)
    target_id: str = Field(default='', max_length=64)
    source_no: str = Field(default='', max_length=128)
    amount: str = Field(default='', max_length=32)
    free: bool = False
    damage_outcome: Literal['DIRECT_PAYMENT', 'REPLACEMENT', 'WAIVED', 'CANCELLED'] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    repair_id: str = Field(default='', max_length=64, exclude_if=lambda v: not v)
    deduction_disposition: Literal['AGREED_UNCOLLECTED', 'CASH_RECEIVED', 'UNKNOWN'] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    unsettled_unpaid: bool = Field(default=False, exclude_if=lambda v: not v)
    date_from: str = Field(default='', max_length=10, exclude_if=lambda v: not v)
    date_to: str = Field(default='', max_length=10, exclude_if=lambda v: not v)
    supplier_total: str = Field(default='', max_length=32, exclude_if=lambda v: not v)
    statement_lines: list[StatementLine] = Field(
        default_factory=list, max_length=1000, exclude_if=lambda v: not v
    )
    supplier_import: SupplierImport | None = Field(default=None, exclude_if=lambda v: v is None)
    reason: str = Field(min_length=1, max_length=1000)
