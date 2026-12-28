from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class SemiCatalogCommand(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    factory_id: str = Field(min_length=1, max_length=64)
    request_id: UUID


class SemiMasterSave(SemiCatalogCommand):
    kind: Literal['PROCESS_STATE', 'PRODUCT', 'PARTNER', 'UNIT']
    id: str = Field(default='', max_length=64)
    expected_revision: int = Field(ge=0)
    code: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=255)
    status: Literal['ACTIVE', 'INACTIVE'] = 'ACTIVE'
    position: int = Field(default=0, ge=0, le=10000)
    style_no: str = Field(default='', max_length=128)
    part: str = Field(default='', max_length=128)
    unit_code: str = Field(default='', max_length=128)
    partner_type: Literal['EXTERNAL_PROCESSOR', 'INTERNAL_WORKSHOP', 'PACKAGING', 'SOURCE_DEPT', ''] = ''
    contact: str = Field(default='', max_length=128)
    phone: str = Field(default='', max_length=64)
    source_evidence: str = Field(default='', max_length=128, exclude_if=lambda v: not v)
    rename_reason: str = Field(default='', max_length=1000, exclude_if=lambda v: not v)
    rename_confirmed: bool = Field(default=False, exclude_if=lambda v: not v)
    impact_version: str = Field(default='', max_length=64, exclude_if=lambda v: not v)


class SemiLocationBatch(SemiCatalogCommand):
    warehouse: str = Field(min_length=1, max_length=64)
    bins: str = Field(min_length=1, max_length=33000)
