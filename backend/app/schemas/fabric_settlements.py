from datetime import date
from typing import Annotated, Literal

from pydantic import Field, model_validator

from app.schemas.fabric_subcontract import Command, Fields, Identifier, Quantity, Reference

Money = Annotated[str, Field(pattern=r'^-?(?:0|[1-9]\d{0,17})(?:\.\d{1,2})?$')]
Note = Annotated[str, Field(min_length=1, max_length=255)]


class Settlement(Command):
    processor_id: Identifier
    through: date
    evidence: Note
    confirmed_amount: Money
    preview_hash: Identifier


class Supply(Fields):
    material_id: Identifier
    quantity: Quantity


class Incident(Command):
    order_id: Identifier
    output_id: Identifier
    business_date: date
    voucher: Reference
    reason: Note
    responsibility: Literal['US', 'PROCESSOR', 'SHARED']
    handling: Literal['REMAKE', 'LOSS', 'DEDUCTION']
    rework_id: str = Field(default='', max_length=64)
    quantity: Quantity | None = None
    supplier: Literal['US', 'PROCESSOR', 'NONE'] = 'NONE'
    supplies: list[Supply] = Field(default_factory=list, max_length=100)
    disposition: Note
    compensation: Literal['NONE', 'MONEY', 'MATERIAL', 'BOTH']
    deduction: Money = '0'
    replacement: str = Field(default='', max_length=255)
    extra: Money = '0'

    @model_validator(mode='after')
    def consistent(self):
        from decimal import Decimal
        if self.handling == 'DEDUCTION':
            if self.quantity or self.compensation == 'NONE':
                raise ValueError('单独赔偿只登记实际协商结果，不增减实物')
        elif not self.quantity:
            raise ValueError('请填写实际损坏数量')
        if (self.handling == 'REMAKE') != (self.supplier != 'NONE'):
            raise ValueError('只有重做时需要明确供料方')
        if (self.supplier == 'US') != bool(self.supplies) or len({r.material_id for r in self.supplies}) != len(self.supplies):
            raise ValueError('请按工程用料逐项核对补料上限，不要重复填同一原料')
        if Decimal(self.extra) < 0 or (Decimal(self.extra) and self.handling != 'REMAKE'):
            raise ValueError('仅重做可填约定的额外费用')
        if Decimal(self.deduction) < 0 or (Decimal(self.deduction) > 0) != (self.compensation in {'MONEY', 'BOTH'}):
            raise ValueError('请核对双方确认的扣款金额')
        if bool(self.replacement) != (self.compensation in {'MATERIAL', 'BOTH'}):
            raise ValueError('请核对赔料约定，不能直接计入库存')
        return self


class VoidIncident(Command):
    incident_id: Identifier
    reason: Note
