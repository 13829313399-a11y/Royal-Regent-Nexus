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
    cutoff_day: int | None = Field(default=None, ge=1, le=31, strict=True, exclude_if=lambda v: v is None)


Price = Annotated[str, Field(max_length=19, pattern=r'^(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,6})?$')]
Money = Annotated[str, Field(max_length=15, pattern=r'^(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,2})?$')]
RollCount = Annotated[str, Field(max_length=12, pattern=r'^[1-9][0-9]{0,11}$')]


class Quote(Command):
    processor_id: Identifier
    process: Process
    item_code: str = Field(default='', max_length=128)
    specification: str = Field(default='', max_length=255)
    unit: str = Field(min_length=1, max_length=32)
    unit_price: Price
    minimum: Money
    effective_date: date
    basis: str = Field(min_length=1, max_length=500)


class PriceSelection(Fields):
    quote_id: Identifier | None = Field(default=None, exclude_if=lambda v: v is None)
    override_price: Price | None = Field(default=None, exclude_if=lambda v: v is None)
    price_reason: str = Field(default='', max_length=255, exclude_if=lambda v: not v)
    billing_quantity: RollCount | None = Field(default=None, exclude_if=lambda v: v is None)


class SupplementPrice(Command, PriceSelection):
    business_date: date
    output_id: Identifier
    receipt_quantities: dict[Identifier, RollCount] = Field(default_factory=dict, max_length=10000)


class PlanLine(Fields):
    id: Identifier
    revision: int | None = Field(default=None, ge=0, exclude_if=lambda value: value is None)
    quantity: Quantity


class ProductLine(PlanLine, PriceSelection):
    article_no: str = Field(default='', max_length=128, exclude_if=lambda v: not v)
    specification: str = Field(default='', max_length=255, exclude_if=lambda v: not v)


class Order(Command):
    fee_version: Literal[1] | None = Field(default=None, exclude_if=lambda v: v is None)
    process: Process
    processor_id: Identifier
    business_date: date
    due_date: date
    source_no: str = Field(default='', max_length=128)
    fkb_no: str = Field(default='', max_length=128, exclude_if=lambda v: not v)
    customer_name: str | None = Field(default=None, max_length=255, exclude_if=lambda value: value is None)
    previous_order_id: Identifier | None = None
    inputs: list[PlanLine] = Field(max_length=100)
    # The engineering document describes materials, not inventory batch IDs.
    requirements: list[PlanLine] | None = Field(default=None, min_length=1, max_length=100,
                                                 exclude_if=lambda value: value is None)
    outputs: list[ProductLine] = Field(min_length=1, max_length=100)

    @model_validator(mode='after')
    def distinct_lines(self):
        if self.requirements and self.inputs:
            raise ValueError('工程用料与预选库存批次不能混填')
        for group in (self.inputs, self.requirements or []):
            if len({line.id for line in group}) != len(group):
                raise ValueError('请合并重复的用料、批次或产物')
        by_material = {}
        for line in self.outputs:
            if not self.fee_version and (line.article_no or line.specification or line.quote_id
                    or line.override_price is not None or line.price_reason or line.billing_quantity):
                raise ValueError('请按新版委外单登记加工明细')
            articles = by_material.setdefault(line.id, set())
            article = line.article_no.casefold()
            if articles and (not article or '' in articles or article in articles):
                raise ValueError('同一产物请按不同货号分开登记，重复行请合并')
            articles.add(article)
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
    same_material_weighted: bool = Field(default=False, exclude_if=lambda value: not value)
    packaging: list[PackageCount] = Field(default_factory=list, max_length=30, exclude_if=lambda value: not value)
    rework_id: Identifier | None = Field(default=None, exclude_if=lambda value: value is None)
    normal_loss: bool = Field(default=False, exclude_if=lambda value: not value)
    approval_action: Literal['SUBMIT'] | None = Field(default=None, exclude_if=lambda value: value is None)

    billing_quantity: RollCount | None = Field(default=None, exclude_if=lambda v: v is None)
    responsibility: Literal['US', 'PROCESSOR', 'SHARED'] | None = Field(default=None, exclude_if=lambda v: v is None)
    rework_unit_price: Price | None = Field(default=None, exclude_if=lambda v: v is None)
    fee_reason: str = Field(default='', max_length=255, exclude_if=lambda v: not v)
    remake_id: Identifier | None = Field(default=None, exclude_if=lambda v: v is None)

    @model_validator(mode='after')
    def check_received_quantity(self):
        if self.remake_id and self.kind != 'SEND':
            raise ValueError('仅补发原料可关联重做记录')
        if self.billing_quantity and self.kind not in {'RECEIVE', 'DELIVER_AND_RECEIVE'}:
            raise ValueError('仅点收时登记实际计费匹数')
        if self.kind != 'REWORK' and (self.responsibility or self.rework_unit_price is not None or self.fee_reason):
            raise ValueError('仅退修时登记返工责任及费用')
        if self.customer_name is not None and self.kind not in {'RECEIVE', 'DELIVER_AND_RECEIVE'}:
            raise ValueError('仅在委外回仓点收时填写客户名称')
        if self.kind == 'DELIVER_AND_RECEIVE' and self.received_quantity is None:
            raise ValueError('请填写本次实收数量')
        if self.kind != 'DELIVER_AND_RECEIVE' and self.received_quantity is not None:
            raise ValueError('仅在同时登记送达和点收时单独填写实收数量')
        if self.kind not in {'RECEIVE', 'DELIVER_AND_RECEIVE'} and (self.allocations or self.rework_id):
            raise ValueError('原料投入分摊或原退修凭证仅用于回仓点收')
        if self.same_material_weighted and (self.kind not in {'RECEIVE', 'DELIVER_AND_RECEIVE'}
                or self.rework_id or self.allocations):
            raise ValueError('同单同料加权仅用于无法逐卷分配的正常点收，不与逐卷或回修凭证混用')
        if self.rework_id and self.allocations:
            raise ValueError('回修沿原退修归属，无须重复分配原料')
        if len({row.send_id for row in self.allocations}) != len(self.allocations):
            raise ValueError('请合并同一原发料凭证的投入')
        if self.packaging and self.kind not in {'SEND', 'RECEIVE', 'DELIVER_AND_RECEIVE'}:
            raise ValueError('仅在实发或实收填写捆条包装明细')
        if self.normal_loss and self.kind != 'CLOSE':
            raise ValueError('正常损耗均摊仅可在结案时确认')
        if self.approval_action and self.kind != 'CLOSE':
            raise ValueError('仅损耗结案可提交审批')
        return self
