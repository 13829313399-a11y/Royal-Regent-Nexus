from datetime import date
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ReceiptCounts(BaseModel):
    model_config = ConfigDict(extra="forbid")
    counted_quantity: str = Field(default='', max_length=32)
    damaged_quantity: str = Field(default='0', max_length=32)
    rejected_quantity: str = Field(default='0', max_length=32)
    other_unusable_quantity: str = Field(default='0', max_length=32)


class ReceiptBatchInput(ReceiptCounts):
    quantity: str = Field(min_length=1, max_length=32)
    location: str = Field(min_length=1, max_length=128)
    location_id: str = Field(default='', max_length=64)
    dye_lot: str = Field(default="", max_length=128)
    roll_no: str = Field(default="", max_length=128)


class ReceiptPriceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    unit_price: str = Field(default='', max_length=32)
    price_unit: str = Field(default='', max_length=32)
    currency: Literal['', 'CNY'] = ''
    customer_name: str | None = Field(default=None, max_length=255)

    @model_validator(mode='after')
    def receipt_currency(self):
        if self.unit_price:
            self.currency = 'CNY'
        return self

    @field_validator('unit_price', 'price_unit', 'customer_name')
    @classmethod
    def strip_price_fields(cls, value):
        return value.strip() if value is not None else None


class ReceiptPackagingInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    standard_quantity: str = Field(pattern=r'^\d{1,12}(\.\d{1,6})?$', max_length=32)
    note: str = Field(default='', max_length=1000)


class ReceiptInput(ReceiptPriceInput):
    packaging: ReceiptPackagingInput | None = Field(default=None, exclude_if=lambda value: value is None)
    model_config = ConfigDict(extra="forbid")
    delivery_quantity: str = Field(default='', max_length=32)
    factory_id: Literal["huakang-c"]
    request_id: UUID
    receipt_date: date
    accounting_month: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    delivery_reference: str = Field(min_length=1, max_length=128)
    delivery_note_date: date | None = None
    material_category: Literal["FABRIC", "ACCESSORY", "THREAD"]
    note: str = Field(default="", max_length=2000)
    batches: list[ReceiptBatchInput] = Field(min_length=1, max_length=200)
    confirmed: bool = False


class ReceiveSourceRequest(ReceiptInput):
    expected_source_revision: int = Field(ge=1)
    expected_receipt_count: int = Field(ge=0)
    prior_received_quantity: str | None = Field(default=None, min_length=1, max_length=32)
    difference_reason: str = Field(default="", max_length=1000)


class ReceiveManualRequest(ReceiptInput):
    material_id: str = Field(min_length=1, max_length=64)
    material_revision: int = Field(ge=1)
    supplier_id: str = Field(min_length=1, max_length=64)
    supplier_revision: int = Field(ge=1)
    procurement_pending_reason: str = Field(default='', max_length=1000)


class ReceiptRollIdentifier(BaseModel):
    dye_lot: str = Field(max_length=128)
    roll_no: str = Field(max_length=128)


class ReceiptRollOrigin(BaseModel):
    source_line_id: str = Field(default='', max_length=64)
    material_id: str = Field(default='', max_length=64)
    supplier_id: str = Field(default='', max_length=64)
    rolls: list[ReceiptRollIdentifier] = Field(min_length=1, max_length=200)

    @model_validator(mode='after')
    def validate_identity(self):
        if not (self.source_line_id and not self.material_id and not self.supplier_id
                or not self.source_line_id and self.material_id and self.supplier_id):
            raise ValueError('请提供采购明细或有效的物料和供应商')
        return self


class ReceiptRollCheckRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    factory_id: Literal['huakang-c']
    delivery_reference: str = Field(min_length=1, max_length=128)
    origins: list[ReceiptRollOrigin] = Field(min_length=1, max_length=50)

    @model_validator(mode='after')
    def validate_size(self):
        if sum(len(origin.rolls) for origin in self.origins) > 500:
            raise ValueError('一次最多核对 500 项实物明细')
        return self


class ReverseReceiptRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    factory_id: Literal['huakang-c']
    request_id: UUID
    expected_revision: int = Field(ge=0)
    business_date: date
    reason: str = Field(min_length=1, max_length=1000)
    confirmed: bool = False


class ReceiptBatchMetadata(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    batch_id: str = Field(min_length=1, max_length=64)
    dye_lot: str = Field(max_length=128)
    roll_no: str = Field(max_length=128)


class ReceiptMetadataRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    factory_id: Literal['huakang-c']
    request_id: UUID
    expected_revision: int = Field(ge=0)
    receipt_id: str | None = Field(default=None, min_length=1, max_length=64)
    batch_id: str | None = Field(default=None, min_length=1, max_length=64)
    delivery_reference: str | None = Field(default=None, max_length=128)
    note: str | None = Field(default=None, max_length=2000)
    customer_name: str | None = Field(default=None, max_length=255, exclude_if=lambda value: value is None)
    batches: list[ReceiptBatchMetadata] = Field(default_factory=list, max_length=500)
    reason: str = Field(min_length=1, max_length=1000)

    @model_validator(mode='after')
    def validate_scope(self):
        if bool(self.receipt_id) == bool(self.batch_id):
            raise ValueError('请选择一笔入库单或一个批次')
        if self.batch_id and (self.delivery_reference is not None or self.note is not None or len(self.batches) > 1):
            raise ValueError('批次快捷更正只允许填写本批次的客户名称、缸号和卷号')
        return self


class ReceiveSourceItem(ReceiptPriceInput):
    packaging: ReceiptPackagingInput | None = Field(default=None, exclude_if=lambda value: value is None)
    model_config = ConfigDict(extra="forbid")
    delivery_quantity: str = Field(default='', max_length=32)
    source_line_id: str = Field(min_length=1, max_length=128)
    expected_source_revision: int = Field(ge=1)
    expected_receipt_count: int = Field(ge=0)
    material_category: Literal["FABRIC", "ACCESSORY", "THREAD"]
    difference_reason: str = Field(default="", max_length=1000)
    batches: list[ReceiptBatchInput] = Field(min_length=1, max_length=200)


class ReceiveSourcesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    factory_id: Literal["huakang-c"]
    request_id: UUID
    receipt_date: date
    delivery_reference: str = Field(min_length=1, max_length=128)
    delivery_note_date: date | None = None
    note: str = Field(default="", max_length=2000)
    items: list[ReceiveSourceItem] = Field(min_length=1, max_length=50)
    confirmed: bool = False
