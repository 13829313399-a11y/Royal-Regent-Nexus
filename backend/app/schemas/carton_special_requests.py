from datetime import date
from decimal import Decimal
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    factory_id: str = Field(min_length=1, max_length=64)
    request_id: str = Field(min_length=8, max_length=96, pattern=r"^[A-Za-z0-9_-]+$")
    expected_revision: int = Field(default=0, ge=0)


class Line(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str = Field(default="", max_length=96)
    item_no: str = Field(default="", max_length=128)
    packaging_type: str = Field(min_length=1, max_length=64)
    paper_quality: str = Field(min_length=1, max_length=128)
    specification: str = Field(min_length=1, max_length=255)
    dimension_unit: Literal["cm", "in"]
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    unit: str = Field(default="个", min_length=1, max_length=32)
    mark_mode: Literal["EXISTING", "UPLOAD", "NONE", "PENDING"] = "PENDING"


class Create(Command):
    kind: Literal["SAMPLE", "WORKSHOP_MISC", "SUPPLIER_GIFT"] = "SAMPLE"
    title: str = Field(default="", max_length=255)
    requester_name: str = Field(default="", max_length=128)
    customer_code: str = Field(default="", max_length=64)
    workshop_id: str = Field(default="", max_length=96)
    purpose: str = Field(default="", max_length=2000)
    required_date: date
    lines: list[Line] = Field(min_length=1, max_length=50)


class MarkSet(Command):
    mark_mode: Literal["EXISTING", "UPLOAD", "NONE", "PENDING"]
    asset_id: str = Field(default="", max_length=96)
    asset_revision: int = Field(default=0, ge=0)
    attachment_id: str = Field(default="", max_length=96)
