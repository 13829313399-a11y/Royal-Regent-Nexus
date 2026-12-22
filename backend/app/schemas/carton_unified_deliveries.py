from datetime import date
from decimal import Decimal
from typing import ClassVar, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.schemas import carton_special_requests as special, carton_supplier_portal as portal
from app.schemas.carton_procurement import CartonReceiptLineCreate


# Empty legacy selection fields preserve existing receipt/dispatch replay fingerprints.
class WarehouseReceive(special.Command):
    delivery_note_no: str = Field(min_length=1, max_length=128)
    delivery_date: date
    acceptance_date: date
    split_confirmation: str = Field(default='', max_length=64)
    order_revisions: dict[str, int] = Field(default_factory=dict, max_length=200)
    formal_lines: list[CartonReceiptLineCreate] = Field(default_factory=list, max_length=200)
    special_requests: tuple[()] = ()

    @model_validator(mode='after')
    def unique_sources(self):
        if not self.formal_lines:
            raise ValueError('请选择实际到货纸品')
        ids = [line.order_line_id for line in self.formal_lines]
        if any(line.source_type != 'FORMAL_ORDER' or not line.order_line_id or line.received_quantity <= 0 for line in self.formal_lines) or len(ids) != len(set(ids)):
            raise ValueError('正单收料来源无效或重复')
        return self


class ExtraLine(special.Line):
    # Optional legacy description; printing material is independent file evidence.
    mark_mode: Literal['EXISTING', 'UPLOAD', 'NONE', 'PENDING'] = 'PENDING'
    unit_price: Decimal = Field(ge=0, max_digits=18, decimal_places=6)
    free_confirmed: bool = False
    purpose: str = Field(min_length=1, max_length=255)


class Dispatch(special.Command):
    require_formal_prices: ClassVar[bool] = True
    delivery_note_no: str = Field(min_length=1, max_length=128)
    delivery_date: date
    formal_lines: list[portal.ShipLine] = Field(default_factory=list, max_length=200)
    special_requests: tuple[()] = ()
    extra_lines: list[ExtraLine] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def unique(self):
        if not self.formal_lines and not self.extra_lines:
            raise ValueError("送货单至少需要一行纸品")
        if len(self.formal_lines) + len(self.extra_lines) > 200:
            raise ValueError("送货单不能超过 200 行")
        if self.require_formal_prices and any(line.unit_price is None for line in self.formal_lines):
            raise ValueError("请逐行填写供应商原送货单价，不能留空")
        return self


class OriginalFileDispatch(Dispatch):
    """Private adapter: ordinary imported prices retain existing receipt review."""
    require_formal_prices: ClassVar[bool] = False


class FormalAcceptance(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_revision: int = Field(ge=1)
    lines: list[portal.ReceiveLine] = Field(min_length=1, max_length=200)
    remaining_action: Literal["WAIT", "CLOSE"] = "WAIT"
    new_delivery_confirmation: bool = False
    correction_reason: str = Field(default="", max_length=1000)
    split_confirmation: str = Field(default="", max_length=64)


class Receive(special.Command):
    acceptance_date: date
    formal: FormalAcceptance
    special: tuple[()] = ()


class ReopenLine(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    shipment_line_id: str = Field(min_length=1, max_length=96)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)


class ReopenFormal(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_revision: int = Field(ge=1)
    lines: list[ReopenLine] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def unique(self):
        if len({item.shipment_line_id for item in self.lines}) != len(self.lines):
            raise ValueError("重开纸品不能重复")
        return self


class ReopenShortfall(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    factory_id: str = Field(min_length=1, max_length=64)
    request_id: str = Field(min_length=8, max_length=128)
    reason: str = Field(min_length=4, max_length=1000)
    formal: ReopenFormal
    special: tuple[()] = ()
