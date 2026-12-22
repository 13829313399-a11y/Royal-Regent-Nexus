import re
from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SpoolEntryCreate(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)

    factory_id: Literal['huakang-c']
    request_id: UUID
    business_date: date
    party_type: Literal['SUPPLIER', 'WORKSHOP']
    party_name: str = Field(min_length=1, max_length=128)
    direction: Literal['LEND', 'RETURN']
    quantity: int = Field(strict=True, ge=1, le=1_000_000_000)
    note: str = Field(default='', max_length=500)

    @field_validator('business_date', mode='before')
    @classmethod
    def check_business_date(cls, value):
        if not isinstance(value, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
            raise ValueError('请填写有效的业务日期')
        return value

    @field_validator('party_name', 'note')
    @classmethod
    def check_text(cls, value):
        if re.search(r'[\x00-\x08\x0b-\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]', value):
            raise ValueError('请删除名称或备注中的无效字符')
        return value


class EmptySpoolCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    factory_id: Literal["huakang-c"]
    request_id: UUID
    revision: int = Field(ge=0)
    business_date: date
    action: Literal["COLLECT", "SEND_BACK"]
    reverse_id: str = Field(default="", pattern=r"^(EMPTY-[a-f0-9-]{36})?$")
    account: str = Field(pattern=r"^[0-9a-f]{64}$")
    quantity: int = Field(strict=True, ge=1, le=1_000_000_000)
    note: str = Field(default="", max_length=500)

    @field_validator("business_date", mode="before")
    @classmethod
    def validate_date(cls, value):
        return SpoolEntryCreate.check_business_date(value)

    @field_validator("note")
    @classmethod
    def validate_note(cls, value):
        return SpoolEntryCreate.check_text(value)


class EmptySpoolLine(BaseModel):
    model_config = ConfigDict(extra='forbid')
    account: str = Field(pattern=r'^[0-9a-f]{64}$')
    quantity: int = Field(strict=True, ge=1, le=1_000_000_000)


class EmptySpoolBatch(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    factory_id: Literal['huakang-c']
    request_id: UUID
    revision: int = Field(ge=0)
    business_date: date
    action: Literal['COLLECT', 'SEND_BACK']
    note: str = Field(default='', max_length=500)
    lines: list[EmptySpoolLine] = Field(min_length=1)

    @field_validator('lines')
    @classmethod
    def distinct_accounts(cls, lines):
        if len({line.account for line in lines}) != len(lines):
            raise ValueError('同一往来对象不能重复登记')
        return lines

    @field_validator('business_date', mode='before')
    @classmethod
    def validate_date(cls, value):
        return SpoolEntryCreate.check_business_date(value)

    @field_validator('note')
    @classmethod
    def validate_note(cls, value):
        return SpoolEntryCreate.check_text(value)
