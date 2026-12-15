from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StocktakeCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    factory_id: str = Field(min_length=1, max_length=64)
    reference_movement_ids: list[str] = Field(default_factory=list, max_length=500)
    position_keys: list[str] = Field(default_factory=list, max_length=500)


class StocktakeCount(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    id: str
    actual_quantity: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    reason: str = Field(default="", max_length=1000)


class StocktakeAction(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    factory_id: str = Field(min_length=1, max_length=64)
    expected_revision: int = Field(ge=1)
    action: Literal["SAVE", "AUTO_SUBMIT", "SUBMIT", "APPROVE", "CONFIRM", "RETURN", "CANCEL", "TRANSFER"]
    assignee_id: str = Field(default="", max_length=128)
    posting_date: date | None = None
    posting_confirmed: bool = False
    ledger_token: str = Field(default="", max_length=64)
    cutoff_acknowledged: bool = False
    lines: list[StocktakeCount] = Field(default_factory=list, max_length=500)
    reason: str = Field(default="", max_length=1000)


class PostedStocktakeReview(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    factory_id: str = Field(min_length=1, max_length=64)
    expected_revision: int = Field(ge=1)
    conclusion: str = Field(min_length=1, max_length=4000)


class StocktakePolicyUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    factory_id: str = Field(min_length=1, max_length=64)
    expected_revision: int = Field(ge=0)
    amount_threshold: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    ratio_threshold: Decimal = Field(gt=0, le=1, max_digits=7, decimal_places=6)
    reason: str = Field(min_length=4, max_length=1000)
