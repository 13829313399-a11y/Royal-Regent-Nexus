from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


Process = Literal['捆条', '贴合', '电绣', '丝印']
Identifier = Annotated[str, Field(min_length=1, max_length=64)]
Reference = Annotated[str, Field(min_length=1, max_length=128)]
Quantity = Annotated[str, Field(max_length=19, pattern=r'^(?:[1-9][0-9]{0,11}(?:\.[0-9]{1,6})?|0\.0*[1-9][0-9]*)$')]
OutputShare = Annotated[str, Field(max_length=19, pattern=r'^(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,6})?$')]


class Fields(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class Command(Fields):
    factory_id: Literal['huakang-c']
    request_id: UUID
    expected_revision: int = Field(ge=0)


class Processor(Command):
    id: Identifier | None = None
    code: Reference
    name: Reference
    processes: list[Process] = Field(min_length=1, max_length=4)
    contact: str = Field(default='', max_length=128)
    phone: str = Field(default='', max_length=64)
    active: bool = True


class PlanLine(Fields):
    id: Identifier
    revision: int | None = Field(default=None, ge=0, exclude_if=lambda value: value is None)
    quantity: Quantity


class Order(Command):
    process: Process
    processor_id: Identifier
    business_date: date
    due_date: date
    source_no: str = Field(default='', max_length=128)
    customer_name: str | None = Field(default=None, max_length=255, exclude_if=lambda value: value is None)
    previous_order_id: Identifier | None = None
    inputs: list[PlanLine] = Field(max_length=100)
    # The engineering document describes materials, not inventory batch IDs.
    requirements: list[PlanLine] | None = Field(default=None, min_length=1, max_length=100,
                                                 exclude_if=lambda value: value is None)
    outputs: list[PlanLine] = Field(min_length=1, max_length=100)

    @model_validator(mode='after')
    def distinct_lines(self):
        if self.requirements and self.inputs:
            raise ValueError('工程用料与预选库存批次不能混填')
        for group in (self.inputs, self.outputs, self.requirements or []):
            if len({line.id for line in group}) != len(group):
                raise ValueError('请合并重复的用料、批次或产物')
        return self


class RawAllocation(Fields):
    send_id: Identifier
    quantity: Quantity
    output_quantity: OutputShare


class PackageCount(Fields):
    kind: Literal['饼', '捆']
    count: int = Field(ge=1, le=100000)
    quantity_per_package: Quantity


class Action(Command):
    kind: Literal['SELECT', 'ADD_INPUT', 'SEND', 'SIGN', 'RAW_RETURN', 'DELIVER', 'RECEIVE', 'DELIVER_AND_RECEIVE', 'REWORK', 'ISSUE', 'VOID', 'SOURCE', 'CLOSE']
    target_id: Identifier
    business_date: date
    quantity: Quantity | None = None
    received_quantity: Quantity | None = None
    customer_name: str | None = Field(default=None, max_length=255, exclude_if=lambda value: value is None)
    voucher: str = Field(default='', max_length=128)
    location_id: str = Field(default='', max_length=64)
    lot: str = Field(default='', max_length=128)
    roll_no: str = Field(default='', max_length=128)
    recipient: str = Field(default='', max_length=128)
    destination: str = Field(default='', max_length=128)
    reason: str = Field(default='', max_length=255)
    allocations: list[RawAllocation] = Field(default_factory=list, max_length=100, exclude_if=lambda value: not value)
    packaging: list[PackageCount] = Field(default_factory=list, max_length=30, exclude_if=lambda value: not value)
    rework_id: Identifier | None = Field(default=None, exclude_if=lambda value: value is None)
    approval_action: Literal['SUBMIT'] | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def check_received_quantity(self):
        if self.customer_name is not None and self.kind not in {'RECEIVE', 'DELIVER_AND_RECEIVE'}:
            raise ValueError('仅在委外回仓点收时填写客户名称')
        if self.kind == 'DELIVER_AND_RECEIVE' and self.received_quantity is None:
            raise ValueError('请填写本次实收数量')
        if self.kind != 'DELIVER_AND_RECEIVE' and self.received_quantity is not None:
            raise ValueError('仅在同时登记送达和点收时单独填写实收数量')
        if self.kind not in {'RECEIVE', 'DELIVER_AND_RECEIVE'} and (self.allocations or self.rework_id):
            raise ValueError('原料投入分摊或原退修凭证仅用于回仓点收')
        if self.rework_id and self.allocations:
            raise ValueError('回修沿原退修归属，无须重复分配原料')
        if len({row.send_id for row in self.allocations}) != len(self.allocations):
            raise ValueError('请合并同一原发料凭证的投入')
        if self.packaging and self.kind not in {'SEND', 'RECEIVE', 'DELIVER_AND_RECEIVE'}:
            raise ValueError('仅在实发或实收填写捆条包装明细')
        if self.approval_action and self.kind != 'CLOSE':
            raise ValueError('仅损耗结案可提交审批')
        return self
