from datetime import date
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field

Kind = Literal['RECEIPT', 'REQUEST', 'ISSUE', 'SUPPLIER_RETURN', 'SUPPLIER_REPLACEMENT', 'RETURN', 'SUB_REWORK', 'TRANSFER', 'QUALITY', 'CORRECTION', 'SEMI_RELEASE', 'TASK', 'PROCESS_SEND', 'PROCESS_RETURN', 'PROCESS_ARRIVAL', 'PACK_SEND', 'PACK_RECEIVE', 'LOCATION_BIND', 'CUTTING_RECEIPT', 'CUTTING_RECEIPT_VOID', 'CUTTING_REQUEST_REUSE', 'REQUEST_CLOSE', 'DEFECT_RETURN', 'REWORK_SEND', 'REWORK_RETURN', 'REWORK_CLOSE', 'TASK_CLOSE', 'PACK_CLOSE', 'RELEASE_LINK', 'STOCK_HOLD', 'STOCK_RELEASE', 'DEFECT_TO_NORMAL', 'DEFECT_SCRAP']


class Allocation(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    production_no: str = Field(min_length=1, max_length=128)
    quantity: str = Field(min_length=1, max_length=32)


class SemiPlannedInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    item_code: str = Field(min_length=1,max_length=128)
    process_state: str = Field(min_length=1,max_length=64)
    unit: str = Field(min_length=1,max_length=32)
    quantity: str = Field(min_length=1,max_length=32)


class SemiPointAllocation(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    send_id: str = Field(min_length=1,max_length=64)
    consumed_quantity: str = Field(min_length=1,max_length=32)
    output_quantity: str = Field(min_length=1,max_length=32)


class WarehouseDocumentRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    factory_id: Literal['huakang-c']
    request_id: UUID
    expected_revision: int = Field(ge=0)
    kind: Kind
    business_date: date
    source_system: str = Field(default='MANUAL', min_length=1, max_length=64)
    source_no: str = Field(default='', max_length=128)
    source_line: str = Field(default='', max_length=128)
    source_version: str = Field(default='', max_length=128)
    item_code: str = Field(default='', max_length=128)
    item_name: str = Field(default='', max_length=255)
    unit: str = Field(default='', max_length=32)
    process_state: str = Field(default='', max_length=64)
    material_category: Literal['FABRIC', 'ACCESSORY', 'THREAD'] = 'FABRIC'
    location: str = Field(default='', max_length=128)
    location_id: str = Field(default='', max_length=64)
    confirmed: bool = False
    lot: str = Field(default='', max_length=128)
    roll_no: str = Field(default='', max_length=128)
    quantity: str = Field(default='', max_length=32)
    consumed_quantity: str = Field(default='', max_length=32)
    counterparty: str = Field(default='', max_length=255)
    customer_name: str = Field(default='', max_length=255, exclude_if=lambda value: not value)
    production_no: str = Field(default='', max_length=128)
    release_id: str = Field(default='', max_length=64)
    part: str = Field(default='', max_length=128)
    label_code: str = Field(default='', max_length=128)
    source_department: str = Field(default='', max_length=128, exclude_if=lambda value: not value)
    contract_no: str = Field(default='', max_length=128, exclude_if=lambda value: not value)
    style_no: str = Field(default='', max_length=128, exclude_if=lambda value: not value)
    processor_name: str = Field(default='', max_length=255, exclude_if=lambda value: not value)
    purpose: str = Field(default='', max_length=255)
    due_date: date | None = None
    batch_id: str = Field(default='', max_length=64)
    original_id: str = Field(default='', max_length=64)
    task_id: str = Field(default='', max_length=64)
    quality_status: Literal['PENDING_INSPECTION', 'QUALIFIED', 'REJECTED', 'HOLD'] = 'PENDING_INSPECTION'
    responsible_person: str = Field(default='', max_length=128)
    reason: str = Field(default='', max_length=1000)
    business_note: str = Field(default='', max_length=500, exclude_if=lambda value: not value)
    batch_bucket: Literal['NORMAL', 'DEFECT_PENDING'] | None = Field(default=None, exclude_if=lambda value: value is None)
    supplier_return_policy: Literal['SUPPLIER_FREE', 'NO_REPLACEMENT'] | None = Field(
        default=None, exclude_if=lambda value: value is None)
    allocations: list[Allocation] = Field(default_factory=list, max_length=100)
    task_origin: Literal['INTERNAL','EXTERNAL'] | None = Field(default=None,exclude_if=lambda value:value is None)
    semi_processor_id: str = Field(default='',max_length=64,exclude_if=lambda value:not value)
    planned_inputs: list[SemiPlannedInput] = Field(default_factory=list,max_length=100,exclude_if=lambda value:not value)
    arrival_id: str = Field(default='',max_length=64,exclude_if=lambda value:not value)
    processing_allocations: list[SemiPointAllocation] = Field(default_factory=list,max_length=100,exclude_if=lambda value:not value)



class WarehouseLocationSave(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    factory_id: Literal['huakang-c']
    request_id: UUID
    id: str = Field(default='', max_length=64)
    expected_revision: int = Field(ge=0)
    warehouse: str = Field(min_length=1, max_length=64)
    code: str = Field(min_length=1, max_length=64)
    status: Literal['ACTIVE', 'INACTIVE'] = 'ACTIVE'


class WarehouseIssueLine(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    original_id: str = Field(default='', max_length=64, exclude_if=lambda value:not value)
    batch_id: str = Field(min_length=1, max_length=64)
    quantity: str = Field(min_length=1, max_length=32)
    counterparty: str = Field(default='', max_length=255)


class WarehouseBulkIssue(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    factory_id: Literal['huakang-c']
    request_id: UUID
    expected_revision: int = Field(ge=0)
    business_date: date
    counterparty: str = Field(min_length=1, max_length=255)
    reason: str = Field(default='', max_length=1000)
    items: list[WarehouseIssueLine] = Field(min_length=1, max_length=100)
