"""Source-only identity for independent batch orders from a weekly schedule."""
from datetime import date
from decimal import Decimal
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator, model_validator
from app.schemas.carton_procurement import CartonScheduleOrderSource, CartonOrderLineCreate, CartonOrderOut, _validate_iso_date


class SchedulePaperOverride(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_no: int = Field(ge=1, le=50)
    process_note: str | None = Field(default=None, max_length=2000)
    manual_quantity: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=4)
    net_weight_kg: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=4)
    gross_weight_kg: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=4)


class ScheduleOrderOverrides(CartonScheduleOrderSource):
    model_config = ConfigDict(extra="forbid")

    planned_due_date: str | None = None
    lines: list[SchedulePaperOverride] = Field(default_factory=list, max_length=50)

    @field_validator("planned_due_date")
    @classmethod
    def validate_override_date(cls, value):
        if value is not None and date.fromisoformat(value).isoformat() != value:
            raise ValueError("计划交期必须使用 YYYY-MM-DD 格式")
        return value

    @model_validator(mode="after")
    def has_override(self):
        if self.planned_due_date is None and not self.lines:
            raise ValueError("逐单设置必须填写计划交期或纸品变更")
        return self


class ScheduleBatchOrderOut(CartonOrderOut):
    @computed_field
    @property
    def planned_lead_days(self) -> int | None:
        if not self.customer_due_date:
            return None
        return (date.fromisoformat(self.customer_due_date) - date.fromisoformat(self.due_date)).days

    @computed_field
    @property
    def planned_due_warning(self) -> str:
        days = self.planned_lead_days
        if days is None or days >= self.safety_lead_days:
            return ""
        if days < 0:
            return "计划交期晚于客户交期，请重点核对交付安排。"
        return f"距客户交期仅 {days} 天，少于安全提前 {self.safety_lead_days} 天，请重点跟进。"


class SchedulePackingChoice(CartonScheduleOrderSource):
    model_config = ConfigDict(extra="forbid")
    master_config_id: str = Field(default="",max_length=96)
    master_config_revision: int = Field(default=0,ge=0)
    action: Literal["REUSE","COMPLETE","NEW","ONCE"] | None = None
    lines: list[CartonOrderLineCreate] | None = Field(default=None,min_length=1,max_length=50)


class ScheduleBatchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    factory_id: str = Field(min_length=1, max_length=64)
    request_id: str = Field(min_length=16, max_length=96, pattern=r"^[A-Za-z0-9_-]+$")
    sources: list[CartonScheduleOrderSource] = Field(min_length=1, max_length=100)
    planned_due_date: str
    lines: list[CartonOrderLineCreate] = Field(min_length=1, max_length=50)
    master_config_id: str = Field(default="", max_length=96)
    master_config_revision: int = Field(default=0, ge=0)
    master_config_action: Literal["REUSE","COMPLETE","NEW","ONCE"] | None = None
    packing_choices: list[SchedulePackingChoice] = Field(default_factory=list,max_length=100)
    note: str = Field(default="", max_length=4000)
    rush: bool = False
    rush_reason: str = Field(default="", max_length=255)
    order_overrides: list[ScheduleOrderOverrides] = Field(default_factory=list, max_length=100)

    @field_validator("planned_due_date")
    @classmethod
    def date_value(cls, value):
        return _validate_iso_date(value)

    @model_validator(mode="after")
    def unique_sources(self):
        keys = [(s.batch_id, s.source_sheet, s.source_row) for s in self.sources]
        if len(keys) != len(set(keys)):
            raise ValueError("不能重复选择同一条排期")
        if any(line.required_quantity is not None or
               (line.quantity_rule and line.quantity_rule.manual_quantity is not None) for line in self.lines):
            raise ValueError("公共纸品不能提交手动需求数量，请在各订单的纸品中单独填写")
        choices=[(c.batch_id,c.source_sheet,c.source_row) for c in self.packing_choices]
        if len(choices)!=len(set(choices)) or (choices and set(choices)!=set(keys)):
            raise ValueError("逐单包装选择必须覆盖本批所有排期且不能重复")
        if any(c.lines and any(l.required_quantity is not None or (l.quantity_rule and l.quantity_rule.manual_quantity is not None) for l in c.lines) for c in self.packing_choices):
            raise ValueError("逐单包装资料不能保存手工需求数量")
        seen = set()
        for override in self.order_overrides:
            key = (override.batch_id, override.source_sheet, override.source_row)
            if key not in keys or key in seen:
                raise ValueError("逐单设置必须对应所选排期，且不能重复同一条排期")
            seen.add(key)
            positions = [line.line_no for line in override.lines]
            if len(positions) != len(set(positions)) or any(n > (50 if self.packing_choices else len(self.lines)) for n in positions):
                raise ValueError("逐单纸品设置不能重复，且必须对应当前有效纸品行")
        return self
