from datetime import date, timedelta
from decimal import Decimal
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from app.schemas.carton_weights import CartonPackingWeights
from app.schemas.carton_quantity import PaperQuantityRule


CartonOrderStatus = Literal[
    "DRAFT",
    "PENDING_SUPPLIER",
    "CONFIRMED",
    "PARTIALLY_RECEIVED",
    "COMPLETED",
    "CANCELLED",
]
CartonReceiptStatus = Literal["DRAFT", "PENDING_CONFIRMATION", "POSTED", "REVERSED"]
CartonReceiptLineSourceType = Literal["FORMAL_ORDER", "AD_HOC"]
CartonMovementType = Literal["INBOUND", "OUTBOUND", "ADJUSTMENT", "REVERSAL"]
CartonClosingStatus = Literal["DRAFT", "PENDING", "CONFIRMED", "LOCKED"]
CartonCustomerStatus = Literal["ACTIVE", "INACTIVE"]
DEFAULT_CARTON_SAFETY_LEAD_DAYS = 3


BUSINESS_IDENTIFIER_RE = re.compile(
    r"^[0-9A-Za-z\u4e00-\u9fff][0-9A-Za-z\u4e00-\u9fff._/#()（）+& -]*[0-9A-Za-z\u4e00-\u9fff]$"
)
# Source sheets can mix full-width and ASCII parentheses. Preserve the original SKU or PO.
PARENTHESIZED_IDENTIFIER_RE = re.compile(
    r"[0-9A-Za-z\u4e00-\u9fff][0-9A-Za-z\u4e00-\u9fff._/#+& -]*"
    r"(?:[(（][0-9A-Za-z\u4e00-\u9fff._/#+& -]*[0-9A-Za-z\u4e00-\u9fff][)）])+"
)


def _strip(value: str) -> str:
    return value.strip()


def _validate_iso_date(value: str) -> str:
    value = value.strip()
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("日期必须使用 YYYY-MM-DD 格式") from exc
    return value


def derive_carton_plan_due_date(
    order_date: str,
    customer_due_date: str,
    safety_lead_days: int = DEFAULT_CARTON_SAFETY_LEAD_DAYS,
) -> str:
    order_day = date.fromisoformat(order_date)
    customer_day = date.fromisoformat(customer_due_date)
    if customer_day < order_day:
        raise ValueError("客户交期不能早于下单日期")
    planned_day = customer_day - timedelta(days=safety_lead_days)
    return max(order_day, planned_day).isoformat()


def _validate_business_identifier(value: str, *, label: str) -> str:
    value = value.strip()
    if len(value) == 1 and re.fullmatch(r"[0-9A-Za-z\u4e00-\u9fff]", value):
        return value
    if not BUSINESS_IDENTIFIER_RE.fullmatch(value):
        if label in {"货号", "客户 PO"}:
            if PARENTHESIZED_IDENTIFIER_RE.fullmatch(value):
                return value
            raise ValueError(f"{label}格式无效，请核对字符和末尾括号，括号内须有文字或数字")
        raise ValueError(
            f"{label}格式无效；仅允许中英文、数字、空格及 - _ . / # ( ) + &，且首尾必须为文字或数字"
        )
    return value


class CartonCustomerCreate(BaseModel):
    factory_id: str = Field(min_length=1, max_length=64)
    customer_code: str = Field(default="", max_length=64)
    customer_name: str = Field(min_length=1, max_length=255)
    country_region: str = Field(default="", max_length=128)
    contact_name: str = Field(default="", max_length=128)
    contact_phone: str = Field(default="", max_length=64)
    note: str = Field(default="", max_length=2000)
    status: CartonCustomerStatus = "ACTIVE"

    @field_validator(
        "factory_id",
        "customer_code",
        "customer_name",
        "country_region",
        "contact_name",
        "contact_phone",
        "note",
    )
    @classmethod
    def strip_text(cls, value: str) -> str:
        return _strip(value)


class CartonCustomerUpdate(BaseModel):
    factory_id: str = Field(min_length=1, max_length=64)
    expected_revision: int = Field(ge=1)
    customer_code: str | None = Field(default=None, min_length=1, max_length=64)
    customer_name: str | None = Field(default=None, min_length=1, max_length=255)
    country_region: str | None = Field(default=None, max_length=128)
    contact_name: str | None = Field(default=None, max_length=128)
    contact_phone: str | None = Field(default=None, max_length=64)
    note: str | None = Field(default=None, max_length=2000)
    status: CartonCustomerStatus | None = None

    @field_validator(
        "factory_id",
        "customer_code",
        "customer_name",
        "country_region",
        "contact_name",
        "contact_phone",
        "note",
    )
    @classmethod
    def strip_optional_text(cls, value: str | None) -> str | None:
        return _strip(value) if value is not None else None

    @model_validator(mode="after")
    def validate_change(self):
        if not any(
            getattr(self, field) is not None
            for field in (
                "customer_code",
                "customer_name",
                "country_region",
                "contact_name",
                "contact_phone",
                "note",
                "status",
            )
        ):
            raise ValueError("至少需要提交一项客户资料变更")
        return self


class CartonCustomerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    business_customer_code: str = ""
    business_customer_name: str = ""
    id: str
    factory_id: str
    customer_code: str
    customer_name: str
    country_region: str
    contact_name: str
    contact_phone: str
    note: str
    status: CartonCustomerStatus
    revision: int
    created_by: str
    created_by_name: str
    updated_by: str
    updated_by_name: str
    created_at: str
    updated_at: str


class CartonCustomerListOut(BaseModel):
    factory_id: str
    total: int
    items: list[CartonCustomerOut]


class CartonOrderLineCreate(CartonPackingWeights):
    item_no: str | None = Field(default=None, max_length=128)
    quantity_rule: PaperQuantityRule | None = None
    packaging_type: str = Field(min_length=1, max_length=64)
    paper_quality: str = Field(default="", max_length=128)
    specification: str = Field(default="", max_length=255)
    dimension_unit: str = Field(default="cm", max_length=16)
    usage_quantity: Decimal | None = Field(
        default=None, gt=0,
        max_digits=18,
        decimal_places=8,
        description="每箱个数；纸箱数量按产品订单数量除以每箱个数并向上取整",
    )
    required_quantity: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    unit: str = Field(min_length=1, max_length=32)
    unit_price: Decimal = Field(default=Decimal(0), ge=0, max_digits=18, decimal_places=6)
    currency: str = Field(default="CNY", min_length=3, max_length=8)
    price_source: str = Field(default="manual", max_length=128)
    process_note: str | None = Field(default=None, max_length=2000)
    note: str = Field(default="", max_length=2000)

    @field_validator("process_note")
    @classmethod
    def trim_process_note(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator(
        "packaging_type",
        "paper_quality",
        "specification",
        "dimension_unit",
        "unit",
        "currency",
        "price_source",
        "note",
    )
    @classmethod
    def strip_text(cls, value: str) -> str:
        return _strip(value)


class CartonScheduleOrderSource(BaseModel):
    batch_id: str = Field(min_length=1, max_length=96)
    source_sheet: str = Field(min_length=1, max_length=128)
    source_row: int = Field(ge=1)


class CartonOrderCreate(CartonPackingWeights):
    order_kind: Literal["REGULAR", "SAMPLE", "WORKSHOP_MISC"] = "REGULAR"
    requester_name: str = Field(default="", max_length=128)
    workshop_id: str = Field(default="", max_length=96)
    request_id: str | None = Field(default=None, min_length=16, max_length=96, pattern=r"^[A-Za-z0-9_-]+$")
    schedule_source: CartonScheduleOrderSource | None = None
    customer_po: str = Field(default="", max_length=128)

    @model_validator(mode="before")
    @classmethod
    def authenticated_creator(cls, value):
        if isinstance(value, dict) and value.get("order_kind") in {"SAMPLE", "WORKSHOP_MISC"}:
            if any(key in value for key in ("created_by", "created_by_name")):
                raise ValueError("创建人由登录账号记录，不能代填")
        return value

    @field_validator("customer_po")
    @classmethod
    def validate_customer_po(cls, value: str) -> str:
        return _validate_business_identifier(value.strip(), label="客户 PO") if value.strip() else ""

    master_config_id: str = Field(default="", max_length=96)
    master_config_revision: int = Field(default=0, ge=0)
    master_config_action: Literal["REUSE", "COMPLETE", "NEW", "ONCE"] | None = None
    factory_id: str = Field(min_length=1, max_length=64)
    customer_code: str = Field(default="", max_length=64)
    customer_name: str = Field(default="", max_length=255)
    supplier_id: str | None = Field(default=None, max_length=96)
    contract_no: str = Field(default="", max_length=128)
    item_no: str = Field(default="", max_length=128)
    product_name: str = Field(default="", max_length=255)
    quantity_basis: Literal["CALCULATED", "EXPLICIT"] = "CALCULATED"
    product_order_quantity: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=6)
    order_date: str
    customer_due_date: str | None = None
    due_date: str
    plan_date_manual: bool = False
    rush: bool = False
    rush_reason: str = Field(default="", max_length=255)
    status: Literal["DRAFT", "PENDING_SUPPLIER", "CONFIRMED"] = "CONFIRMED"
    note: str = Field(default="", max_length=4000)
    lines: list[CartonOrderLineCreate] = Field(min_length=1, max_length=50)

    @field_validator(
        "factory_id",
        "customer_code",
        "customer_name",
        "contract_no",
        "item_no",
        "product_name",
        "note",
    )
    @classmethod
    def strip_text(cls, value: str) -> str:
        return _strip(value)

    @field_validator("contract_no")
    @classmethod
    def validate_contract_no(cls, value: str) -> str:
        return _validate_business_identifier(value, label="合同号") if value else ""

    @field_validator("item_no")
    @classmethod
    def validate_item_no(cls, value: str) -> str:
        return _validate_business_identifier(value, label="货号") if value else ""

    @field_validator("order_date", "due_date")
    @classmethod
    def validate_dates(cls, value: str) -> str:
        return _validate_iso_date(value)

    @field_validator("customer_due_date")
    @classmethod
    def validate_optional_customer_due_date(cls, value: str | None) -> str | None:
        return _validate_iso_date(value) if value is not None else None

    @model_validator(mode="after")
    def validate_due_date(self):
        if self.order_kind == "REGULAR" and not all((self.customer_code, self.customer_name, self.contract_no, self.item_no)):
            raise ValueError("正单必须填写客户、合同号和货号")
        if self.order_kind != "REGULAR":
            if self.quantity_basis != "EXPLICIT":
                raise ValueError("样板及杂单须逐行直接填写纸品数量")
            if self.customer_name and not self.customer_code:
                raise ValueError("填写客户名称时须选择对应的客户编号")
        if self.customer_due_date is not None and self.quantity_basis == "CALCULATED" and self.plan_date_manual is False:
            self.due_date = derive_carton_plan_due_date(
                self.order_date,
                self.customer_due_date,
            )
        elif self.due_date < self.order_date:
            raise ValueError("计划交期不能早于下单日期")
        return self


class CartonOrderUpdate(CartonPackingWeights):
    order_kind: Literal["REGULAR", "SAMPLE", "WORKSHOP_MISC"] = "REGULAR"
    requester_name: str = Field(default="", max_length=128)
    workshop_id: str = Field(default="", max_length=96)
    customer_po: str = Field(default="", max_length=128)

    @field_validator("customer_po")
    @classmethod
    def validate_customer_po(cls, value: str) -> str:
        return _validate_business_identifier(value.strip(), label="客户 PO") if value.strip() else ""

    master_config_id: str = Field(default="", max_length=96)
    master_config_revision: int = Field(default=0, ge=0)
    master_config_action: Literal["REUSE", "COMPLETE", "NEW", "ONCE"] | None = None
    factory_id: str = Field(min_length=1, max_length=64)
    expected_revision: int = Field(ge=1)
    reason: str = Field(default="", max_length=500)
    customer_code: str = Field(default="", max_length=64)
    customer_name: str = Field(default="", max_length=255)
    supplier_id: str | None = Field(default=None, max_length=96)
    contract_no: str = Field(default="", max_length=128)
    item_no: str = Field(default="", max_length=128)
    product_name: str = Field(default="", max_length=255)
    quantity_basis: Literal["CALCULATED", "EXPLICIT"] = "CALCULATED"
    product_order_quantity: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=6)
    order_date: str
    customer_due_date: str | None = None
    due_date: str
    plan_date_manual: bool | None = None
    note: str = Field(default="", max_length=4000)
    lines: list[CartonOrderLineCreate] = Field(min_length=1, max_length=50)

    @field_validator(
        "factory_id",
        "reason",
        "customer_code",
        "customer_name",
        "contract_no",
        "item_no",
        "product_name",
        "note",
    )
    @classmethod
    def strip_text(cls, value: str) -> str:
        return _strip(value)

    @field_validator("contract_no")
    @classmethod
    def validate_contract_no(cls, value: str) -> str:
        return _validate_business_identifier(value, label="合同号") if value else ""

    @field_validator("item_no")
    @classmethod
    def validate_item_no(cls, value: str) -> str:
        return _validate_business_identifier(value, label="货号") if value else ""

    @field_validator("order_date", "due_date")
    @classmethod
    def validate_dates(cls, value: str) -> str:
        return _validate_iso_date(value)

    @field_validator("customer_due_date")
    @classmethod
    def validate_optional_customer_due_date(cls, value: str | None) -> str | None:
        return _validate_iso_date(value) if value is not None else None

    @model_validator(mode="after")
    def validate_due_date(self):
        if self.order_kind == "REGULAR" and not all((self.customer_code, self.customer_name, self.contract_no, self.item_no)):
            raise ValueError("正单必须填写客户、合同号和货号")
        if self.order_kind != "REGULAR":
            if self.quantity_basis != "EXPLICIT":
                raise ValueError("样板及杂单须逐行直接填写纸品数量")
            if bool(self.customer_code) != bool(self.customer_name):
                raise ValueError("请选择有效客户或同时留空客户资料")
        if self.customer_due_date is not None and self.quantity_basis == "CALCULATED" and self.plan_date_manual is False:
            self.due_date = derive_carton_plan_due_date(
                self.order_date,
                self.customer_due_date,
            )
        elif self.due_date < self.order_date:
            raise ValueError("计划交期不能早于下单日期")
        return self


class CartonOrderCancelRequest(BaseModel):
    factory_id: str = Field(min_length=1, max_length=64)
    expected_revision: int = Field(ge=1)
    reason: str = Field(default="", max_length=500)

    @field_validator("factory_id", "reason")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return _strip(value)


class CartonOrderSupplement(CartonOrderCancelRequest):
    customer_code: str = Field(default="", max_length=64)
    contract_no: str = Field(default="", max_length=128)
    item_no: str = Field(default="", max_length=128)

    @model_validator(mode="after")
    def has_supplement(self):
        if not any(value.strip() for value in (self.customer_code, self.contract_no, self.item_no)):
            raise ValueError("请选择至少一项待补资料")
        return self


class CartonReplenishmentUndo(CartonOrderCancelRequest):
    request_id: str = Field(min_length=8, max_length=96)


class CartonOrderReturnRequest(CartonOrderCancelRequest):
    return_date: str | None = None

    @field_validator("return_date")
    @classmethod
    def valid_return_date(cls, value):
        return _validate_iso_date(value) if value else None


class CartonOrderStockReturnLine(BaseModel):
    order_line_id: str = Field(min_length=1, max_length=96)
    location_id: str = Field(min_length=1, max_length=96)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)


class CartonOrderStockReturnRequest(CartonOrderReturnRequest):
    request_id: str = Field(min_length=16, max_length=96, pattern=r"^[A-Za-z0-9_-]+$")
    return_date: str
    source_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    lines: list[CartonOrderStockReturnLine] = Field(min_length=1, max_length=100)

    @field_validator("return_date")
    @classmethod
    def valid_return_date(cls, value: str) -> str:
        return _validate_iso_date(value)

    @model_validator(mode="after")
    def validate_return_lines(self):
        if len({(line.order_line_id, line.location_id) for line in self.lines}) != len(self.lines):
            raise ValueError("同一纸品仓位只能退货一次")
        return self


class CartonOrderSubmitRequest(BaseModel):
    factory_id: str = Field(min_length=1, max_length=64)
    expected_revision: int = Field(ge=1)

    @field_validator("factory_id")
    @classmethod
    def strip_factory_id(cls, value: str) -> str:
        return _strip(value)


class CartonOrderDatesRequest(BaseModel):
    issue_to_supplier: bool = False
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    factory_id: str = Field(min_length=1, max_length=64)
    expected_revision: int = Field(ge=1)
    reason: str = Field(default="", max_length=500)
    customer_due_date: str | None = None
    due_date: str | None = None
    plan_date_manual: bool | None = None

    @field_validator("customer_due_date", "due_date")
    @classmethod
    def validate_optional_date(cls, value: str | None) -> str | None:
        return _validate_iso_date(value) if value is not None else None

    @model_validator(mode="after")
    def require_date(self):
        if self.customer_due_date is None and self.due_date is None:
            raise ValueError("请填写客户交期或计划交期")
        return self


class CartonOrderRushRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    factory_id: str = Field(min_length=1, max_length=64)
    rush: bool
    reason: str = Field(default="", max_length=255)


class CartonOrderLineTarget(BaseModel):
    order_line_id: str = Field(min_length=1, max_length=96)
    required_quantity: Decimal = Field(ge=0, max_digits=18, decimal_places=4)


class CartonOrderAppendRequest(BaseModel):
    issue_to_supplier: bool = False
    factory_id: str = Field(min_length=1, max_length=64)
    expected_revision: int = Field(ge=1)
    additional_quantity: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=6)
    line_quantities: list[CartonOrderLineTarget] = Field(default_factory=list, max_length=50)
    reason: str = Field(default="", max_length=500)
    customer_due_date: str | None = None
    due_date: str | None = None

    @field_validator("factory_id")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return _strip(value)

    @field_validator("reason", mode="before")
    @classmethod
    def default_reason(cls, value: object) -> str:
        return _strip(value) if isinstance(value, str) else ""

    @field_validator("customer_due_date", "due_date")
    @classmethod
    def validate_optional_date(cls, value: str | None) -> str | None:
        return _validate_iso_date(value) if value is not None else None


class CartonOrderReduceRequest(BaseModel):
    issue_to_supplier: bool = False
    factory_id: str = Field(min_length=1, max_length=64)
    expected_revision: int = Field(ge=1)
    reduction_quantity: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=6)
    line_quantities: list[CartonOrderLineTarget] = Field(default_factory=list, max_length=50)
    reason: str = Field(default="", max_length=500)

    @field_validator("factory_id")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return _strip(value)

    @field_validator("reason", mode="before")
    @classmethod
    def default_reason(cls, value: object) -> str:
        return _strip(value) if isinstance(value, str) else ""


class CartonOrderActionItem(BaseModel):
    order_no: str = Field(min_length=1, max_length=64)
    expected_revision: int = Field(ge=1)

    @field_validator("order_no")
    @classmethod
    def strip_order_no(cls, value: str) -> str:
        return _strip(value)


class CartonOrderBulkSubmitRequest(BaseModel):
    factory_id: str = Field(min_length=1, max_length=64)
    items: list[CartonOrderActionItem] = Field(min_length=1, max_length=100)

    @field_validator("factory_id")
    @classmethod
    def strip_factory_id(cls, value: str) -> str:
        return _strip(value)

    @model_validator(mode="after")
    def validate_unique_orders(self):
        order_nos = [item.order_no for item in self.items]
        if len(order_nos) != len(set(order_nos)):
            raise ValueError("批量操作不能重复选择同一张订单")
        return self


class CartonOrderBulkCancelRequest(BaseModel):
    factory_id: str = Field(min_length=1, max_length=64)
    reason: str = Field(default="", max_length=500)
    items: list[CartonOrderActionItem] = Field(min_length=1, max_length=100)

    @field_validator("factory_id", "reason")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return _strip(value)

    @model_validator(mode="after")
    def validate_unique_orders(self):
        order_nos = [item.order_no for item in self.items]
        if len(order_nos) != len(set(order_nos)):
            raise ValueError("批量操作不能重复选择同一张订单")
        return self


class CartonOrderBulkDeleteRequest(CartonOrderBulkCancelRequest):
    reason: str = Field(min_length=4, max_length=500)

    @field_validator("reason")
    @classmethod
    def validate_delete_reason(cls, value: str) -> str:
        if len(value.strip()) < 4:
            raise ValueError("删除原因至少需要四个字符")
        return value.strip()


class CartonImportBatchUndoRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    factory_id: str = Field(min_length=1, max_length=64)
    reason: str = Field(min_length=4, max_length=500)
    confirmed: bool = False
    preview_fingerprint: str = Field(default="", max_length=64)
    request_id: str = Field(default="", max_length=96)


class CartonOrderSelectionRequest(BaseModel):
    factory_id: str = Field(min_length=1, max_length=64)
    order_nos: list[str] = Field(min_length=1, max_length=100)

    @field_validator("factory_id")
    @classmethod
    def strip_factory_id(cls, value: str) -> str:
        return _strip(value)

    @field_validator("order_nos")
    @classmethod
    def normalize_order_nos(cls, values: list[str]) -> list[str]:
        normalized = [_strip(value) for value in values]
        if any(not value for value in normalized):
            raise ValueError("订单编号不能为空")
        if len(normalized) != len(set(normalized)):
            raise ValueError("不能重复选择同一张订单")
        return normalized


class CartonOrderLineOut(CartonPackingWeights):
    item_no: str = ""
    material_correction_id: str = ""
    replenishment_review_required: bool = False
    replenishment_options: list[dict] = Field(default_factory=list)
    replenished_quantity: Decimal = Decimal(0)
    model_config = ConfigDict(from_attributes=True)

    id: str
    line_no: int
    packaging_type: str
    paper_quality: str
    specification: str
    dimension_unit: str
    usage_quantity: Decimal | None
    quantity_rule: PaperQuantityRule | None = None
    required_quantity: Decimal
    received_quantity: Decimal
    remaining_quantity: Decimal
    pending_received_quantity: Decimal = Decimal(0)
    in_transit_quantity: Decimal | None = None
    maximum_reducible_quantity: Decimal = Decimal(0)
    unit: str
    unit_price: Decimal
    currency: str
    price_source: str
    process_note: str = ""
    note: str


class CartonOrderHistoryLineOut(CartonPackingWeights):
    quantity_rule: PaperQuantityRule | None = None
    line_no: int
    packaging_type: str
    paper_quality: str
    specification: str
    dimension_unit: str
    usage_quantity: Decimal | None
    unit: str
    unit_price: Decimal
    currency: str
    price_source: str
    process_note: str = ""
    note: str


class CartonOrderHistorySuggestionOut(BaseModel):
    item_no: str
    customer_code: str
    customer_name: str
    product_name: str
    latest_order_no: str
    latest_contract_no: str
    latest_order_date: str
    latest_product_order_quantity: Decimal
    order_count: int
    match_type: Literal["EXACT", "PREFIX", "CONTAINS", "SIMILAR"]
    match_score: int
    lines: list[CartonOrderHistoryLineOut]


class CartonOrderHistorySuggestionListOut(BaseModel):
    factory_id: str
    query: str
    total: int
    items: list[CartonOrderHistorySuggestionOut]


class CartonSupplierDeliveryDifferenceOut(BaseModel):
    order_line_id: str
    packaging_type: str
    planned_date: str
    promised_date: str
    difference_days: int


class CartonSupplierAcceptanceOut(BaseModel):
    status: Literal["NOT_ISSUED", "PENDING", "PARTIAL", "ACCEPTED", "PENDING_CHANGE", "NOT_REQUIRED", "CANCELLED"] = "NOT_ISSUED"
    label: str = "尚未发送供应商"
    issue_id: str = ""
    document_no: str = ""
    total_line_count: int = 0
    accepted_line_count: int = 0
    accepted_at: str = ""
    delivery_differences: list[CartonSupplierDeliveryDifferenceOut] = Field(default_factory=list)


class CartonPurchaseOrderBatchOut(BaseModel):
    id: str
    document_no: str
    order_count: int
    generated_at: str


class CartonScheduleSplitSourceOut(BaseModel):
    source_contract_no: str
    current_contract_no: str
    batch_id: str
    source_sheet: str
    source_row: int


class CartonOrderOut(BaseModel):
    master_config_id: str = ""
    master_config_revision: int = 0
    master_config_action: Literal["REUSE","COMPLETE","NEW","ONCE"] | None = None
    order_kind: Literal["REGULAR", "SAMPLE", "WORKSHOP_MISC"] = "REGULAR"
    requester_name: str = Field(default="", max_length=128)
    workshop_id: str = Field(default="", max_length=96)
    undoable_replenishments: list[dict[str, str]] = Field(default_factory=list)
    order_split: dict | None = None
    print_split: dict | None = None
    material_corrections: list[dict] = Field(default_factory=list)
    net_weight_kg: Decimal | None = None
    gross_weight_kg: Decimal | None = None
    purchase_order_batch: CartonPurchaseOrderBatchOut | None = None
    supplier_acceptance: CartonSupplierAcceptanceOut = Field(default_factory=CartonSupplierAcceptanceOut)
    split_records: list[dict] = Field(default_factory=list)
    schedule_split_source: CartonScheduleSplitSourceOut | None = None
    can_delete: bool = False
    deletion_block_reason: str = ""
    customer_po: str = ""
    usage_status: str = "NOT_RECEIVED"
    usage_status_label: str = "未入库"
    model_config = ConfigDict(from_attributes=True)

    id: str
    factory_id: str
    order_no: str
    customer_code: str
    customer_name: str
    supplier_id: str
    supplier_name: str
    contract_no: str
    item_no: str
    product_name: str
    quantity_basis: Literal["CALCULATED", "EXPLICIT"] = "CALCULATED"
    product_order_quantity: Decimal | None
    order_date: str
    customer_due_date: str | None
    safety_lead_days: int
    due_date: str
    plan_date_manual: bool = False
    rush: bool = False
    rush_reason: str = ""
    rush_at: str | None = None
    rush_ack_at: str | None = None
    rush_acknowledged: bool = False
    status: CartonOrderStatus
    note: str
    revision: int
    created_by: str
    created_by_name: str
    updated_by: str
    updated_by_name: str
    created_at: str
    updated_at: str
    maximum_reducible_quantity: Decimal | None
    lines: list[CartonOrderLineOut]


class CartonOrderListOut(BaseModel):
    factory_id: str
    total: int
    limit: int
    offset: int
    items: list[CartonOrderOut]
    statistics: dict[str, int] = Field(default_factory=dict)


CartonPurchaseOrderDocumentType = Literal[
    "LEGACY_BASELINE", "INITIAL", "APPEND", "REDUCE", "ADJUSTMENT"
]


class CartonPurchaseOrderIssueCreate(BaseModel):
    factory_id: str = Field(min_length=1, max_length=64)
    expected_revision: int = Field(ge=1)

    @field_validator("factory_id")
    @classmethod
    def strip_factory_id(cls, value: str) -> str:
        return _strip(value)


class CartonPurchaseOrderIssueOut(BaseModel):
    purchase_order_batch: CartonPurchaseOrderBatchOut | None = None
    is_replenishment: bool = False
    is_cancellation: bool = False
    id: str
    factory_id: str
    order_no: str
    document_no: str
    document_type: CartonPurchaseOrderDocumentType
    issue_sequence: int
    source_order_revision: int
    before_product_quantity: Decimal | None
    after_product_quantity: Decimal | None
    product_quantity_delta: Decimal | None
    generated_by: str
    generated_by_name: str
    generated_at: str


class CartonPurchaseOrderContextOut(BaseModel):
    factory_id: str
    order_no: str
    order_revision: int
    pending_type: Literal["NONE", "INITIAL", "APPEND", "REDUCE", "ADJUSTMENT"]
    pending_product_quantity: Decimal | None
    pending_line_count: int
    can_generate: bool
    latest_document_no: str
    historical_baseline: bool
    issues: list[CartonPurchaseOrderIssueOut] = Field(default_factory=list)


class CartonReplenishmentLine(BaseModel):
    order_line_id: str = Field(min_length=1, max_length=96)
    location_id: str = Field(min_length=1, max_length=96)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)


class CartonReplenishmentCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    factory_id: str = Field(min_length=1, max_length=64)
    expected_revision: int = Field(ge=1)
    request_id: str = Field(min_length=16, max_length=96, pattern=r"^[A-Za-z0-9_-]+$")
    responsibility: Literal["OWN", "SUPPLIER"]
    reason: str = Field(default="", max_length=500)
    lines: list[CartonReplenishmentLine] = Field(min_length=1, max_length=100)


class CartonReplenishmentOut(BaseModel):
    order: CartonOrderOut
    issue: CartonPurchaseOrderIssueOut


class CartonLocationAllocation(BaseModel):
    label: str = Field(default="", max_length=129)
    location_id: str = Field(min_length=1, max_length=96)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)


class CartonReceiptLineCreate(BaseModel):
    supplier_extra_line_id: str = Field(default="", max_length=96)
    special_source_line_id: str = Field(default="", max_length=96)
    unordered_receipt: bool = False
    dimension_unit: Literal["cm", "in"] = "cm"
    zero_price_kind: Literal["FREE", "PENDING"] | None = None
    material_correction_id: str = Field(default="", max_length=96)
    replenishment_issue_id: str | None = Field(default=None, min_length=1, max_length=96)
    location_allocations: list[CartonLocationAllocation] = Field(default_factory=list, max_length=100)
    source_type: CartonReceiptLineSourceType = "FORMAL_ORDER"
    order_line_id: str | None = Field(default=None, min_length=1, max_length=96)
    customer_code: str = Field(default="", max_length=64)
    contract_no: str = Field(default="", max_length=128)
    item_no: str = Field(default="", max_length=128)
    packaging_type: str = Field(default="", max_length=64)
    paper_quality: str = Field(default="", max_length=128)
    specification: str = Field(default="", max_length=255)
    unit: str = Field(default="个", min_length=1, max_length=32)
    currency: str = Field(default="CNY", min_length=1, max_length=8)
    delivered_quantity: Decimal = Field(ge=0, max_digits=18, decimal_places=4)
    received_quantity: Decimal = Field(ge=0, max_digits=18, decimal_places=4)
    damaged_quantity: Decimal = Field(default=Decimal(0), ge=0, max_digits=18, decimal_places=4)
    rejected_quantity: Decimal = Field(default=Decimal(0), ge=0, max_digits=18, decimal_places=4)
    unusable_quantity: Decimal = Field(default=Decimal(0), ge=0, max_digits=18, decimal_places=4)
    unit_price: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=6)
    location: str = Field(default="", max_length=128)
    feedback_note: str = Field(default="", max_length=2000)

    @field_validator(
        "customer_code",
        "contract_no",
        "item_no",
        "packaging_type",
        "paper_quality",
        "specification",
        "unit",
        "currency",
        "location",
        "feedback_note",
    )
    @classmethod
    def strip_text(cls, value: str) -> str:
        return _strip(value)

    @field_validator("order_line_id")
    @classmethod
    def strip_order_line_id(cls, value: str | None) -> str | None:
        value = _strip(value or "")
        return value or None

    @model_validator(mode="after")
    def validate_effective_quantity(self):
        if self.zero_price_kind and self.unit_price != 0:
            raise ValueError("免费赠送或暂未定价须明确填写零单价")
        unusable = self.damaged_quantity + self.rejected_quantity + self.unusable_quantity
        if unusable > self.received_quantity:
            raise ValueError("破损、拒收和其他不可用数量之和不能大于实收数量")
        if self.received_quantity > self.delivered_quantity:
            raise ValueError("实收数量不能大于送货数量")
        if self.unordered_receipt and self.source_type != "AD_HOC":
            raise ValueError("无落单入库必须使用非正式收料类型")
        if self.customer_code == "__UNORDERED__" and not self.unordered_receipt:
            raise ValueError("无落单入库必须明确选择无落单模式")
        if self.source_type == "FORMAL_ORDER":
            if not self.order_line_id:
                raise ValueError("正式订单收料必须关联订单明细")
            return self
        if self.order_line_id:
            raise ValueError("非正式收料不能伪造正式订单明细关联")
        if self.replenishment_issue_id:
            raise ValueError("非正式收料不能关联补单")
        missing = [
            label
            for label, value in (
                ("客户", self.customer_code or self.unordered_receipt or self.special_source_line_id),
                ("货号", self.item_no or self.unordered_receipt or self.special_source_line_id or self.supplier_extra_line_id),
                ("纸品类型", self.packaging_type),
                ("纸质", self.paper_quality),
                ("规格", self.specification),
                ("单位", self.unit),
            )
            if not value
        ]
        if missing:
            raise ValueError(f"非正式收料必须补齐：{'、'.join(missing)}")
        if self.unordered_receipt and not (self.location or self.location_allocations):
            raise ValueError("无落单入库必须选择仓位")
        if self.unordered_receipt and (self.unit_price is None or self.unit_price <= 0):
            raise ValueError("无落单入库必须填写大于零的单价")
        if self.received_quantity - unusable <= 0 and not self.special_source_line_id:
            raise ValueError("非正式收料的有效收料数量必须大于 0")
        return self


class CartonReceiptCreate(BaseModel):
    legacy_correction_receipt_id: str | None = Field(default=None, min_length=1, max_length=96)
    acceptance_date: str | None = None
    post_immediately: bool = False
    split_confirmation: str = Field(default="", max_length=64)
    request_id: str | None = Field(default=None, min_length=8, max_length=128)
    factory_id: str = Field(min_length=1, max_length=64)
    delivery_note_no: str = Field(min_length=1, max_length=128)
    delivery_date: str
    supplier_id: str | None = Field(default=None, max_length=96)
    import_batch_id: str | None = Field(default=None, max_length=96)
    note: str = Field(default="", max_length=4000)
    lines: list[CartonReceiptLineCreate] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def require_posting_request(self):
        if any(line.unordered_receipt for line in self.lines) and not self.acceptance_date:
            raise ValueError("无落单入库必须填写验收日期")
        if self.post_immediately and not (self.request_id or "").strip():
            raise ValueError("直接入库必须提供提交标识")
        return self

    @field_validator("factory_id", "delivery_note_no", "note")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return _strip(value)

    @field_validator("delivery_date")
    @classmethod
    def validate_date(cls, value: str) -> str:
        return _validate_iso_date(value)

    @field_validator("acceptance_date")
    @classmethod
    def validate_acceptance_date(cls, value):
        return _validate_iso_date(value) if value else None


class CartonReceiptLineOut(BaseModel):
    unordered_receipt: bool = False
    dimension_unit: str | None = None
    zero_price_kind: Literal["FREE", "PENDING"] | None = None
    pending_cost_movement_id: str | None = None
    replenishment_issue_id: str | None = None
    child_request_id: str | None = None
    parent_request_id: str | None = None
    document_no: str | None = None
    responsibility: str | None = None
    settlement_unit_price: Decimal | None = None
    location_allocations: list[CartonLocationAllocation] = Field(default_factory=list)
    model_config = ConfigDict(from_attributes=True)

    id: str
    line_no: int
    source_type: CartonReceiptLineSourceType
    order_line_id: str | None
    customer_code: str
    customer_name: str
    contract_no: str
    item_no: str
    packaging_type: str
    paper_quality: str
    specification: str
    delivered_quantity: Decimal
    received_quantity: Decimal
    damaged_quantity: Decimal
    rejected_quantity: Decimal
    unusable_quantity: Decimal
    effective_quantity: Decimal
    unit: str
    unit_price: Decimal
    currency: str
    location: str
    feedback_note: str


class CartonReceiptOut(BaseModel):
    source_requests: list[dict[str, str]] = Field(default_factory=list)
    delivery_id: str | None = None
    original_delivery_note_no: str | None = None
    business_kinds: list[str] = Field(default_factory=list)
    special_request_id: str | None = None
    special_shipment_id: str | None = None
    acceptance_date: str | None = None
    id: str
    factory_id: str
    receipt_no: str
    delivery_note_no: str
    delivery_date: str
    supplier_id: str
    supplier_name: str
    import_batch_id: str | None
    status: CartonReceiptStatus
    note: str
    revision: int
    created_by: str
    created_by_name: str
    confirmed_by: str
    confirmed_by_name: str
    created_at: str
    updated_at: str
    confirmed_at: str
    lines: list[CartonReceiptLineOut]


class CartonReceiptListOut(BaseModel):
    factory_id: str
    total: int
    limit: int
    offset: int
    items: list[CartonReceiptOut]


class CartonReceiptConfirmRequest(BaseModel):
    split_confirmation: str = Field(default="", max_length=64)
    factory_id: str = Field(min_length=1, max_length=64)
    expected_revision: int = Field(ge=1)


class CartonReceiptReverseRequest(CartonReceiptConfirmRequest):
    reason: str = Field(default="", max_length=2000)

    @field_validator("reason", mode="before")
    @classmethod
    def trim_reason(cls, value):
        return value.strip() if isinstance(value, str) else value


class CartonInventoryRelocateRequest(BaseModel):
    factory_id: str = Field(min_length=1, max_length=64)
    reference_movement_id: str = Field(min_length=1, max_length=96)
    expected_location_revision: int = Field(ge=0)
    location: str = Field(min_length=1, max_length=128)
    note: str = Field(default="", max_length=2000)

    @field_validator("factory_id", "reference_movement_id", "location", "note", mode="before")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return _strip(value)


class CartonInventoryMovementCreate(BaseModel):
    original_supplier: str = Field(default="", max_length=255)
    original_document_no: str = Field(default="", max_length=128)
    return_date: str | None = None
    workshop_id: str = Field(default="", max_length=96)
    location_id: str = ""
    issue_kind: Literal["USAGE", "RETURN", "LOSS", "LOAN", "OTHER", "UNKNOWN"] = "UNKNOWN"
    request_id: str = Field(min_length=16, max_length=96, pattern=r"^[A-Za-z0-9_-]+$")
    factory_id: str = Field(min_length=1, max_length=64)
    order_line_id: str | None = Field(default=None, min_length=1, max_length=96)
    reference_movement_id: str | None = Field(default=None, min_length=1, max_length=96)
    movement_type: Literal["OUTBOUND", "ADJUSTMENT"]
    quantity: Decimal = Field(max_digits=18, decimal_places=4)
    location: str = Field(default="", max_length=128)
    document_no: str = Field(min_length=1, max_length=128)
    reason: str = Field(min_length=1, max_length=2000)

    @field_validator("factory_id", "location", "document_no", "reason")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return _strip(value)

    @field_validator("order_line_id", "reference_movement_id")
    @classmethod
    def strip_optional_id(cls, value: str | None) -> str | None:
        normalized = _strip(value or "")
        return normalized or None

    @model_validator(mode="after")
    def validate_quantity(self):
        if self.return_date:
            self.return_date = _validate_iso_date(self.return_date)
            if self.movement_type != "OUTBOUND" or self.issue_kind != "RETURN":
                raise ValueError("实际退货日期仅适用于退供应商出库")
        if not self.order_line_id and not self.reference_movement_id:
            raise ValueError("必须选择一条库存结存记录")
        if self.movement_type == "OUTBOUND" and self.quantity <= 0:
            raise ValueError("出库数量必须大于 0")
        if self.movement_type == "ADJUSTMENT" and self.quantity == 0:
            raise ValueError("调整数量不能为 0")
        return self


class CartonInventoryBulkItem(BaseModel):
    original_supplier: str = Field(default="", max_length=255)
    original_document_no: str = Field(default="", max_length=128)
    movement_type: Literal["OUTBOUND"] = Field(default="OUTBOUND", exclude=True)
    workshop_id: str = Field(default="", max_length=96)
    location_id: str = ""
    order_line_id: str | None = Field(default=None, min_length=1, max_length=96)
    reference_movement_id: str | None = Field(default=None, min_length=1, max_length=96)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    location: str = Field(default="", max_length=128)

    @field_validator("order_line_id", "reference_movement_id")
    @classmethod
    def strip_optional_id(cls, value: str | None) -> str | None:
        normalized = _strip(value or "")
        return normalized or None

    @field_validator("location")
    @classmethod
    def strip_location(cls, value: str) -> str:
        return _strip(value)

    @model_validator(mode="after")
    def validate_target(self):
        if bool(self.order_line_id) == bool(self.reference_movement_id):
            raise ValueError("每条批量出库记录必须且只能选择一个库存结存来源")
        return self


class CartonInventoryBulkCreate(BaseModel):
    movement_type: Literal["OUTBOUND"] = Field(default="OUTBOUND", exclude=True)
    return_date: str | None = None
    workshop_id: str = Field(default="", max_length=96)
    issue_kind: Literal["USAGE", "RETURN", "LOSS", "LOAN", "OTHER", "UNKNOWN"] = "UNKNOWN"
    request_id: str = Field(min_length=16, max_length=96, pattern=r"^[A-Za-z0-9_-]+$")
    factory_id: str = Field(min_length=1, max_length=64)
    document_no: str = Field(min_length=1, max_length=128)
    reason: str = Field(default="客户要货", min_length=1, max_length=2000)
    items: list[CartonInventoryBulkItem] = Field(min_length=1, max_length=100)

    @field_validator("factory_id", "document_no", "reason")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return _strip(value)

    @model_validator(mode="after")
    def validate_unique_targets(self):
        if self.return_date:
            self.return_date = _validate_iso_date(self.return_date)
            if self.issue_kind != "RETURN":
                raise ValueError("实际退货日期仅适用于退供应商出库")
        targets = [(item.order_line_id or item.reference_movement_id, item.location_id) for item in self.items]
        if len(targets) != len(set(targets)):
            raise ValueError("批量出库不能重复选择同一条库存结存")
        return self


class CartonWorkshopReturnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    factory_id: str = Field(min_length=1, max_length=64)
    request_id: str = Field(min_length=16, max_length=96, pattern=r"^[A-Za-z0-9_-]+$")
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    expected_remaining: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    reason: str = Field(min_length=1, max_length=500)


class CartonInventoryReversalRequest(BaseModel):
    factory_id: str = Field(min_length=1, max_length=64)
    reason: str = Field(min_length=1, max_length=2000)

    @field_validator("factory_id", "reason")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return _strip(value)


class CartonInventoryMovementOut(BaseModel):
    issue_kind: str = "UNKNOWN"
    return_date: str | None = None
    return_date_basis: str = ""
    return_posting_date: str = ""
    cost_status: str = "待核算"
    cost_currency: str = ""
    cost_amount: Decimal | None = None
    cost_unit_price: Decimal | None = None
    workshop_id: str = ""
    workshop_name: str = ""
    model_config = ConfigDict(from_attributes=True)

    id: str
    factory_id: str
    order_line_id: str | None
    customer_code: str
    customer_name: str
    contract_no: str
    item_no: str
    packaging_type: str
    paper_quality: str
    specification: str
    dimension_unit: str | None = None
    movement_type: CartonMovementType
    quantity: Decimal
    balance: Decimal
    unit: str
    unit_price: Decimal
    currency: str
    location: str
    document_no: str
    source_type: str
    source_id: str
    source_line_id: str
    reversal_of_movement_id: str | None
    reason: str
    actor_user_id: str
    actor_name: str
    occurred_at: str


class CartonInventoryMovementListOut(BaseModel):
    factory_id: str
    total: int
    limit: int
    offset: int
    items: list[CartonInventoryMovementOut]


class CartonInventoryFlowSummaryOut(BaseModel):
    business_date: str
    customer_code: str
    customer_name: str
    movement_type: Literal["INBOUND", "OUTBOUND"]
    document_count: int
    line_count: int
    quantity: Decimal


class CartonHistoryInventoryImportOut(BaseModel):
    factory_id: str
    original_filename: str
    row_count: int
    imported_count: int
    skipped_count: int
    matched_order_line_count: int
    standalone_count: int
    total_quantity: Decimal
    duplicate: bool = False
    movement_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class CartonPricingIssueOut(BaseModel):
    movement_id: str
    source_type: str = ""
    contract_no: str = ""
    paper_quality: str = ""
    specification: str = ""
    location: str = ""
    gain_quantity: Decimal | None = None
    receipt_line_id: str | None = None
    document_no: str
    item_no: str
    packaging_type: str
    occurred_at: str
    unit: str
    currency: str
    message: str
    can_price: bool = False


class CartonInventoryBalanceOut(BaseModel):
    pricing_sources: list[CartonPricingIssueOut] = Field(default_factory=list)
    source_requests: list[dict[str, str]] = Field(default_factory=list)
    business_kinds: list[Literal["PURCHASE", "SAMPLE", "WORKSHOP_MISC", "SUPPLIER_GIFT", "LEGACY"]] = Field(default_factory=list)
    inbound_quantity: Decimal | None = None
    outbound_quantity: Decimal | None = None
    opening_quantity: Decimal | None = None
    transfer_quantity: Decimal | None = None
    adjustment_quantity: Decimal | None = None
    cost_status: str = "待核算"
    cost_currency: str = ""
    cost_amount: Decimal | None = None
    cost_unit_price: Decimal | None = None
    position_key: str = ""
    inventory_key: str = ""
    location_id: str = ""
    warehouse: str = ""
    bin_code: str = ""
    position_revision: int = 0
    factory_id: str
    customer_code: str
    customer_name: str
    contract_no: str
    item_no: str
    order_line_id: str | None
    packaging_type: str
    paper_quality: str
    specification: str
    dimension_unit: str | None = None
    unit: str
    balance: Decimal
    latest_location: str
    latest_movement_id: str
    latest_document_no: str
    latest_movement_at: str
    latest_inbound_at: str | None = None
    location_revision: int = 0


class CartonClosingGenerateRequest(BaseModel):
    factory_id: str = Field(min_length=1, max_length=64)
    period: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    customer_code: str | None = Field(default=None, max_length=64)

    @field_validator("factory_id")
    @classmethod
    def strip_factory(cls, value: str) -> str:
        return _strip(value)

    @field_validator("customer_code")
    @classmethod
    def strip_customer(cls, value: str | None) -> str | None:
        value = _strip(value or "")
        return value or None


class CartonClosingStatusRequest(BaseModel):
    factory_id: str = Field(min_length=1, max_length=64)
    expected_revision: int = Field(ge=1)
    status: Literal["PENDING", "CONFIRMED", "LOCKED"]


class CartonClosingUnlockRequest(BaseModel):
    factory_id: str = Field(min_length=1, max_length=64)
    expected_revision: int = Field(ge=1)
    reason: str = Field(min_length=4, max_length=2000)

    @field_validator("reason", mode="before")
    @classmethod
    def strip_reason(cls, value):
        return value.strip() if isinstance(value, str) else value


class CartonInventoryPriceConfirmRequest(BaseModel):
    factory_id: str = Field(min_length=1, max_length=64)
    unit_price: Decimal = Field(ge=0, max_digits=18, decimal_places=6)
    zero_price_confirmed: bool = False
    reason: str = Field(default="", max_length=500)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def require_zero_confirmation(self):
        if self.unit_price == 0 and not self.zero_price_confirmed:
            raise ValueError("零单价必须明确确认属于免费物料")
        return self


class CartonClosingUnitQuantities(BaseModel):
    unit: str
    opening_quantity: Decimal
    inbound_quantity: Decimal
    outbound_quantity: Decimal
    adjustment_quantity: Decimal
    ending_quantity: Decimal


class CartonClosingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    factory_id: str
    period: str
    customer_code: str
    customer_name: str
    opening_quantity: Decimal
    inbound_quantity: Decimal
    outbound_quantity: Decimal
    adjustment_quantity: Decimal
    ending_quantity: Decimal
    ending_amount: Decimal
    currency: str
    status: CartonClosingStatus
    revision: int
    generated_by: str
    generated_by_name: str
    generated_at: str
    confirmed_by: str
    confirmed_at: str
    locked_by: str
    locked_at: str
    pricing_issues: list[CartonPricingIssueOut] = Field(default_factory=list)
    snapshot_stale: bool = False
    quantities_by_unit: list[CartonClosingUnitQuantities] = Field(default_factory=list)
    quantity_snapshot_missing: bool = False


class CartonImportBatchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    factory_id: str
    import_type: Literal["DELIVERY_NOTE", "WEEKLY_SCHEDULE", "INSPECTION_SCHEDULE"]
    original_filename: str
    source_sha256: str
    import_profile: str
    content_type: str
    source_size_bytes: int
    status: Literal["REQUIRES_REVIEW", "CONFIRMED", "REJECTED"]
    imported_by: str
    imported_by_name: str
    created_at: str
    parse_summary: dict[str, object] = Field(default_factory=dict)
    duplicate: bool = False
    detail_loaded: bool = True
    schedule_withdraw: dict[str, object] | None = None


class CartonImportBatchListOut(BaseModel):
    factory_id: str
    total: int
    limit: int
    offset: int
    items: list[CartonImportBatchOut]


class CartonScheduleChangeReviewRequest(BaseModel):
    factory_id: str = Field(min_length=1, max_length=64)
    batch_id: str = Field(min_length=1, max_length=96)
    source_sheet: str = Field(min_length=1, max_length=128)
    source_row: int = Field(ge=1)


class CartonInspectionAction(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    order_no: str = Field(min_length=1, max_length=64)
    expected_revision: int = Field(ge=1)
    expected_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    planned_arrival: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    mark_rush: bool = False

    @field_validator("planned_arrival")
    @classmethod
    def valid_arrival(cls, value):
        return _validate_iso_date(value) if value is not None else None


class CartonScheduleReviewActionRequest(CartonScheduleChangeReviewRequest):
    expected_fingerprint: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    inspection_action: CartonInspectionAction | None = None
    reason: str = Field(default="", max_length=500)


class CartonScheduleBulkReviewRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    batch_id: str = Field(min_length=1, max_length=96)
    source_sheet: str = Field(min_length=1, max_length=128)
    source_row: int = Field(ge=1)
    expected_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    inspection_action: CartonInspectionAction | None = None


class CartonScheduleBulkReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    factory_id: str = Field(min_length=1, max_length=64)
    rows: list[CartonScheduleBulkReviewRow] = Field(min_length=1, max_length=100)


class CartonScheduleOrderMarkRequest(CartonScheduleChangeReviewRequest):
    reason: str = Field(default="", max_length=500)
    marked: bool


class CartonScheduleOrderMarkRow(BaseModel):
    batch_id: str | None = Field(default=None, min_length=1, max_length=96)
    source_sheet: str = Field(min_length=1, max_length=128)
    source_row: int = Field(ge=1)


class CartonScheduleOrderMarkBulkRequest(BaseModel):
    current_only: bool = False
    reason: str = Field(default="", max_length=500)
    factory_id: str = Field(min_length=1, max_length=64)
    batch_id: str | None = Field(default=None, min_length=1, max_length=96)
    rows: list[CartonScheduleOrderMarkRow] = Field(min_length=1, max_length=100)
    marked: bool

    @model_validator(mode="after")
    def require_consistent_batch_coordinates(self):
        if self.batch_id is None and any(row.batch_id is None for row in self.rows):
            raise ValueError("跨批选择须为每行提供来源批次")
        if self.batch_id is not None and any(row.batch_id not in (None, self.batch_id) for row in self.rows):
            raise ValueError("来源批次与单批次请求不一致")
        return self


class CartonExceptionUpdate(BaseModel):
    factory_id: str = Field(min_length=1, max_length=64)
    expected_revision: int = Field(ge=1)
    status: Literal["OPEN", "IN_PROGRESS", "RESOLVED", "CLOSED"]
    owner_department: str = Field(default="", max_length=128)
    resolution_note: str = Field(default="", max_length=4000)

    @field_validator("factory_id", "owner_department", "resolution_note")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return _strip(value)

class CartonExceptionBulkItem(BaseModel):
    id: str = Field(min_length=1, max_length=96)
    expected_revision: int = Field(ge=1)


class CartonExceptionBulkUpdate(CartonExceptionUpdate):
    expected_revision: int = 1
    items: list[CartonExceptionBulkItem] = Field(min_length=1, max_length=500)


class CartonExceptionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    factory_id: str
    exception_no: str
    source_type: str
    source_id: str
    category: str
    severity: Literal["LOW", "MEDIUM", "HIGH"]
    customer_code: str
    customer_name: str
    contract_no: str
    item_no: str
    title: str
    description: str
    owner_department: str
    status: Literal["OPEN", "IN_PROGRESS", "RESOLVED", "CLOSED"]
    resolution_note: str
    revision: int
    created_by: str
    created_by_name: str
    updated_by: str
    updated_by_name: str
    created_at: str
    updated_at: str
    resolved_by: str
    resolved_by_name: str
    resolved_at: str


class CartonExceptionListOut(BaseModel):
    factory_id: str
    total: int
    limit: int
    offset: int
    items: list[CartonExceptionOut]


class CartonAuditEventOut(BaseModel):
    sequence: int
    id: str
    factory_id: str
    event_type: str
    entity_type: str
    entity_id: str
    detail: dict[str, object]
    detail_loaded: bool = True
    actor_user_id: str
    actor_name: str
    created_at: str


class CartonAuditEventListOut(BaseModel):
    factory_id: str
    total: int
    limit: int
    offset: int
    items: list[CartonAuditEventOut]
    event_types: dict[str, str] = Field(default_factory=dict)
    actors: list[dict[str, str]] = Field(default_factory=list)


class CartonDashboardOut(BaseModel):
    factory_id: str
    open_order_count: int
    partial_order_count: int
    pending_receipt_count: int
    inventory_balance: Decimal
    unlocked_closing_count: int
    open_exception_count: int

class PromiseNoticeAck(BaseModel):
    factory_id: str = Field(min_length=1, max_length=64)
    key: str = Field(min_length=3, max_length=200)
