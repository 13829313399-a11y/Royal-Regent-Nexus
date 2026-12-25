from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from pydantic import BaseModel, Field, StrictBool, field_validator, model_validator


InitiatorDepartment = Literal["sales-business", "engineering"]
ReviewDecision = Literal["approve", "reject"]
InternalQuoteWorkflowMode = Literal["section_review", "whole_quote_review", "direct_output"]
InternalQuoteType = Literal["single", "series", "multi_region"]
InternalQuoteRegionCode = Literal["", "mainland", "indonesia"]
InternalQuoteImportType = Literal["mold", "hardware", "auxiliary", "electronic", "molding", "painting", "slush", "sewing", "hair", "assembly"]
InternalQuoteSectionCode = Literal[
    "sales",
    "engineering",
    "electronic",
    "molding",
    "painting",
    "slush",
    "sewing",
    "hair",
    "assembly",
]
MANDATORY_SECTION_CODES = ("sales", "assembly")
DEFAULT_SECTION_CODES = ("sales", "engineering", "assembly")
OPTIONAL_SECTION_CODES = ("engineering", "electronic", "molding", "painting", "slush", "sewing", "hair")
SECTION_CODE_ORDER = (
    "engineering",
    "molding",
    "assembly",
    "painting",
    "electronic",
    "slush",
    "sewing",
    "hair",
    "sales",
)


def _normalize_section_codes(values: list[InternalQuoteSectionCode]) -> list[InternalQuoteSectionCode]:
    selected = set(values)
    return [code for code in SECTION_CODE_ORDER if code in selected]


def _validate_participating_sections(
    values: list[InternalQuoteSectionCode],
) -> list[InternalQuoteSectionCode]:
    missing = [code for code in MANDATORY_SECTION_CODES if code not in values]
    if missing:
        raise ValueError("业务部、装配部必须参与内部报价")
    return _normalize_section_codes(values)


def _positive_decimal_text(value: str, field_name: str) -> str:
    normalized = value.strip()
    try:
        parsed = Decimal(normalized)
    except (InvalidOperation, ValueError) as error:
        raise ValueError(f"{field_name}必须是有效数字") from error
    if not parsed.is_finite() or parsed <= 0:
        raise ValueError(f"{field_name}必须大于 0")
    return format(parsed, "f")


def _nonnegative_decimal_text(value: str, field_name: str) -> str:
    normalized = value.strip()
    try:
        parsed = Decimal(normalized)
    except (InvalidOperation, ValueError) as error:
        raise ValueError(f"{field_name}必须是有效数字") from error
    if not parsed.is_finite() or parsed < 0:
        raise ValueError(f"{field_name}不能小于 0")
    return format(parsed, "f")


class InternalQuoteHistoryReference(BaseModel):
    quote_id: str = Field(min_length=1, max_length=64)
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    component_id: str = Field(default="", max_length=48)


class InternalQuoteProductCreateRequest(BaseModel):
    product_name: str = Field(min_length=1, max_length=255)
    qty: int = Field(gt=0)
    region_code: InternalQuoteRegionCode = ""
    target_customer_price: str | None = Field(default=None, min_length=1, max_length=128)
    participating_sections: list[InternalQuoteSectionCode] | None = None
    excluded_history_sections: list[InternalQuoteSectionCode] = Field(default_factory=list)
    pricing_components: list[str] | None = Field(default=None, max_length=50)
    history_source: InternalQuoteHistoryReference | None = None
    history_reference_mode: Literal["source", "current"] = "source"
    history_paper_mode: Literal["source", "current"] = "source"
    history_paper_fingerprint: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    component_sources: list[InternalQuoteHistoryReference | None] | None = Field(default=None, max_length=50)

    @field_validator("product_name")
    @classmethod
    def strip_product_name(cls, value: str) -> str:
        name = value.strip()
        if not name or name in {"产品名—大陆价", "产品名—印尼价"}:
            raise ValueError("请填写实际产品名称")
        return name

    @field_validator("target_customer_price")
    @classmethod
    def product_target(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("客人未提供目标价时请填写‘无’")
        return value.strip() if value is not None else None

    @field_validator("participating_sections")
    @classmethod
    def validate_product_sections(
        cls, values: list[InternalQuoteSectionCode] | None
    ) -> list[InternalQuoteSectionCode] | None:
        return _validate_participating_sections(values) if values is not None else None


class InternalQuoteCreateRequest(BaseModel):
    factory_id: str = Field(min_length=1, max_length=64)
    workshop_code: str = Field(default="huaxing-workshop", min_length=1, max_length=64)
    workshop_name: str = Field(default="华兴", min_length=1, max_length=128)
    quote_no: str = Field(min_length=1, max_length=128)
    product_name: str = Field(min_length=1, max_length=255)
    customer: str = Field(min_length=1, max_length=128)
    qty: int = Field(gt=0)
    version_label: str = Field(default="V1", min_length=1, max_length=64)
    initiator_department: InitiatorDepartment
    business_owner_id: str = Field(min_length=1, max_length=64)
    business_owner_name: str = Field(min_length=1, max_length=128)
    target_customer_price: str = Field(default="无", min_length=1, max_length=128)
    target_date: str = Field(default="", max_length=32)
    remark: str = Field(default="", max_length=4000)
    workflow_mode: InternalQuoteWorkflowMode = "direct_output"
    quote_type: InternalQuoteType = "single"
    products: list[InternalQuoteProductCreateRequest] = Field(default_factory=list, max_length=20)
    confirm_duplicate_regions: StrictBool = False
    pricing_components: list[str] = Field(default_factory=list, max_length=50)
    participating_sections: list[InternalQuoteSectionCode] = Field(
        default_factory=lambda: [
            code for code in SECTION_CODE_ORDER if code in DEFAULT_SECTION_CODES
        ]
    )

    @field_validator(
        "factory_id",
        "workshop_code",
        "workshop_name",
        "quote_no",
        "product_name",
        "customer",
        "version_label",
        "business_owner_id",
        "business_owner_name",
        "target_date",
        "remark",
    )
    @classmethod
    def strip_text(cls, value: str) -> str:
        return value.strip()

    @field_validator("target_customer_price")
    @classmethod
    def validate_target_customer_price(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("客人目标价不能为空，客人未提供时请填写‘无’")
        return normalized

    @field_validator("participating_sections")
    @classmethod
    def validate_participating_sections(
        cls, values: list[InternalQuoteSectionCode]
    ) -> list[InternalQuoteSectionCode]:
        return _validate_participating_sections(values)

    @model_validator(mode="after")
    def validate_products(self):
        products = self.products or [
            InternalQuoteProductCreateRequest(
                product_name=self.product_name,
                qty=self.qty,
            )
        ]
        if len(products) > 20:
            raise ValueError("一批内部报价最多包含 20 款产品")
        if self.quote_type == "single" and len(products) != 1:
            raise ValueError("单款报价只能包含 1 款产品")
        if self.quote_type == "multi_region" and {p.region_code for p in products} != {"mainland", "indonesia"}:
            raise ValueError("多地区报价必须指定每款地区，且同时包含大陆价和印尼价")
        if self.workflow_mode == "direct_output" and not self.confirm_duplicate_regions:
            seen = {}
            for index, product in enumerate(products, 1):
                if not product.region_code:
                    continue
                key = (product.product_name.lower(), product.region_code)
                if key in seen:
                    raise ValueError(f"第 {seen[key]}、{index} 款产品同名且地区相同，请核对后确认是否重复建单")
                seen[key] = index
        separate_departments = self.quote_type == "series" or (
            self.quote_type == "multi_region" and self.workflow_mode == "direct_output"
        )
        if any(product.participating_sections is not None for product in products):
            if not separate_departments:
                raise ValueError("仅系列报价和直接输出的多地区报价支持按款选择参与部门")
            baseline_sections = products[0].participating_sections or self.participating_sections
            for product in products:
                if product.participating_sections is None:
                    product.participating_sections = list(baseline_sections)
        normalized_factory = "".join(character for character in self.factory_id.lower() if character.isalnum())
        normalized_customer = "".join(character for character in self.customer.lower() if character.isalnum())
        is_justplay = normalized_factory == "huakangb" and normalized_customer == "justplay"
        component_names = [name.strip() for name in self.pricing_components if name.strip()]
        if len(component_names) != len({name.casefold() for name in component_names}):
            raise ValueError("JustPlay 分项名称不能重复")
        if any(len(name) > 64 for name in component_names):
            raise ValueError("JustPlay 分项名称不能超过 64 个字符")
        if not is_justplay and component_names:
            raise ValueError("只有华康B JustPlay 报价可以在建单时建立分项")
        baseline_names = component_names
        for index, product in enumerate(products, start=1):
            if product.excluded_history_sections and (
                not separate_departments or product.participating_sections is None
                or set(product.excluded_history_sections).intersection(product.participating_sections)
            ):
                raise ValueError(f"第 {index} 款只能确认排除本款未勾选的历史部门")
            names = (
                [name.strip() for name in product.pricing_components]
                if product.pricing_components is not None
                else list(baseline_names)
            )
            if is_justplay and not names:
                raise ValueError(f"华康B JustPlay 报价第 {index} 款至少要建立一个分项")
            if not is_justplay and names:
                raise ValueError("只有华康B JustPlay 报价可以在建单时建立分项")
            if any(not name for name in names):
                raise ValueError(f"第 {index} 款的 JustPlay 分项名称不能为空")
            if len(names) != len({name.casefold() for name in names}):
                raise ValueError(f"第 {index} 款的 JustPlay 分项名称不能重复")
            if any(len(name) > 64 for name in names):
                raise ValueError(f"第 {index} 款的 JustPlay 分项名称不能超过 64 个字符")
            product.pricing_components = names
            if product.history_source and product.history_source.component_id:
                raise ValueError("整款引用不能指定配件")
            if product.component_sources is not None:
                if not is_justplay or len(product.component_sources) != len(names):
                    raise ValueError("配件来源必须与本款 JustPlay 分项逐一对应")
                if any(source and not source.component_id for source in product.component_sources):
                    raise ValueError("请指定要引用的历史配件")
            if index == 1:
                baseline_names = names
        self.pricing_components = component_names
        self.products = products
        return self


class InternalQuoteBatchCopyRequest(BaseModel):
    revision: int = Field(ge=1)
    baseline_quote_id: str | None = Field(default=None, max_length=100)
    baseline_revision: int | None = Field(default=None, ge=1)
    copy_quantity: bool = False
    copy_departments: bool = False
    copy_target_price: bool = False
    copy_additional_tax: bool = Field(default=False, strict=True)
    copy_images: bool = False
    copy_costs: bool = True
    copy_engineering_assembly: bool = True
    copy_sales: bool = True


class InternalQuoteBusinessOwnerOut(BaseModel):
    id: str
    username: str
    display_name: str


class InternalQuoteCustomerCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        return value.strip()


class InternalQuoteCustomerUpdateRequest(InternalQuoteCustomerCreateRequest):
    revision: int = Field(ge=1)


class InternalQuoteCustomerOut(BaseModel):
    id: str
    factory_id: str
    name: str
    revision: int
    created_by: str
    created_by_name: str
    created_at: str
    updated_by: str
    updated_by_name: str
    updated_at: str


class InternalQuoteDashboardTotalsOut(BaseModel):
    total: int
    in_progress: int
    completed: int
    canceled: int


class InternalQuoteDashboardStatusOut(BaseModel):
    key: Literal["in_progress", "completed", "canceled"]
    label: str
    count: int
    percentage: float


class InternalQuoteDashboardCustomerCountOut(BaseModel):
    customer: str
    count: int
    percentage: float


class InternalQuoteDashboardProgressOut(BaseModel):
    quote_id: str
    quote_no: str
    product_name: str
    customer: str
    status: str
    approved_sections: int
    required_sections: int
    percentage: float
    updated_at: str
    ready_sections: int = 0


class InternalQuoteDashboardSpeedOut(BaseModel):
    customer: str
    completed_count: int
    average_hours: float
    average_days: float
    fastest_hours: float
    slowest_hours: float
    median_hours: float


class InternalQuotePendingOutputItem(BaseModel):
    quote_id: str
    quote_no: str
    product_name: str
    customer: str
    created_at: str
    waiting_hours: float | None


class InternalQuotePendingOutputOut(BaseModel):
    count: int = 0
    over_three_days: int = 0
    oldest_hours: float | None = None
    items: list[InternalQuotePendingOutputItem] = Field(default_factory=list)


class InternalQuoteDashboardOut(BaseModel):
    factory_id: str
    period: Literal["week", "month", "year"]
    period_label: str
    period_start: str
    period_end: str
    totals: InternalQuoteDashboardTotalsOut
    status_distribution: list[InternalQuoteDashboardStatusOut]
    customer_quote_counts: list[InternalQuoteDashboardCustomerCountOut]
    progress_items: list[InternalQuoteDashboardProgressOut]
    customer_speed: list[InternalQuoteDashboardSpeedOut]
    pending_first_output: InternalQuotePendingOutputOut = Field(default_factory=InternalQuotePendingOutputOut)
    first_output_missing_time_count: int = 0


class InternalQuoteMaterialBaselineRow(BaseModel):
    material: str = Field(min_length=1, max_length=64)
    grade: str = Field(min_length=1, max_length=128)
    price_hkd_lb: str = Field(min_length=1, max_length=32)

    @field_validator("material", "grade")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return value.strip()

    @field_validator("price_hkd_lb")
    @classmethod
    def validate_price(cls, value: str) -> str:
        return _positive_decimal_text(value, "材料价")


class InternalQuoteMachineBaselineRow(BaseModel):
    machine_range: str = Field(min_length=1, max_length=64)
    machine: str = Field(min_length=1, max_length=128)
    shift_price_hkd: str = Field(min_length=1, max_length=32)

    @field_validator("machine_range", "machine")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return value.strip()

    @field_validator("shift_price_hkd")
    @classmethod
    def validate_price(cls, value: str) -> str:
        return _positive_decimal_text(value, "机型价")


class InternalQuoteFreightBaselineRow(BaseModel):
    route_key: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
    route_name: str = Field(min_length=1, max_length=128)
    capacity_key: str = Field(min_length=1, max_length=128)
    freight_hkd: str
    lifting_hkd: str = "0"

    @field_validator("route_key", "route_name", "capacity_key")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return value.strip()

    @field_validator("freight_hkd", "lifting_hkd")
    @classmethod
    def validate_cost(cls, value: str, info) -> str:
        label = "吊柜费" if info.field_name == "lifting_hkd" else "运费"
        return _nonnegative_decimal_text(value, label)


class InternalQuotePaperPriceRow(BaseModel):
    key: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
    name: str = Field(min_length=1, max_length=128)
    price_factor_hkd: str = Field(min_length=1, max_length=32)
    remark: str = Field(default="", max_length=500)

    @field_validator("name", "remark")
    @classmethod
    def clean_text(cls, value):
        return value.strip()

    @field_validator("price_factor_hkd")
    @classmethod
    def validate_price(cls, value):
        return _positive_decimal_text(value, "纸材系数 HKD")


def _validate_paper_rows(rows):
    if rows is None:
        return
    keys = [row.key for row in rows]
    names = [row.name.casefold() for row in rows]
    if any(not name for name in names) or len(set(keys)) != len(keys) or len(set(names)) != len(names):
        raise ValueError("纸材名称不能为空，名称和标识不能重复")


class InternalQuotePricingBaselineUpdateRequest(BaseModel):
    revision: int = Field(ge=0)
    workshop_name: str = Field(default="华兴", min_length=1, max_length=128)
    material_prices: list[InternalQuoteMaterialBaselineRow] = Field(min_length=1, max_length=200)
    machine_prices: list[InternalQuoteMachineBaselineRow] = Field(min_length=1, max_length=100)
    freight_routes: list[InternalQuoteFreightBaselineRow] | None = Field(default=None, min_length=1, max_length=50)
    paper_prices: list[InternalQuotePaperPriceRow] | None = Field(default=None, max_length=100)

    @field_validator("workshop_name")
    @classmethod
    def strip_workshop_name(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def validate_unique_rows(self):
        _validate_paper_rows(self.paper_prices)
        material_keys = [
            (row.material.casefold(), row.grade.casefold()) for row in self.material_prices
        ]
        if len(material_keys) != len(set(material_keys)):
            raise ValueError("初始材料价存在重复的材质和料型")
        machine_ranges = [row.machine_range.casefold() for row in self.machine_prices]
        if len(machine_ranges) != len(set(machine_ranges)):
            raise ValueError("初始机型价存在重复的机型范围")
        if self.freight_routes is not None:
            reserved_keys = {"enabled", "cap_10t", "cap_5t", "cap_40", "cap_20"}
            route_keys = [row.route_key.lower() for row in self.freight_routes]
            route_names = [row.route_name.casefold() for row in self.freight_routes]
            if any(key in reserved_keys for key in route_keys):
                raise ValueError("运输方案标识不能使用系统保留字段")
            if len(route_keys) != len(set(route_keys)):
                raise ValueError("运输方案标识不能重复")
            if len(route_names) != len(set(route_names)):
                raise ValueError("运输方案名称不能重复")
        return self


class InternalQuotePricingBaselineOut(BaseModel):
    factory_id: str
    workshop_code: str
    workshop_name: str
    revision: int
    source_type: Literal["default", "custom"]
    material_prices: list[InternalQuoteMaterialBaselineRow]
    machine_prices: list[InternalQuoteMachineBaselineRow]
    freight_routes: list[InternalQuoteFreightBaselineRow]
    paper_prices: list[InternalQuotePaperPriceRow] = Field(default_factory=list)
    updated_by: str
    updated_by_name: str
    updated_at: str


class InternalQuoteCloneRequest(BaseModel):
    quote_no: str = Field(min_length=1, max_length=128)
    version_label: str = Field(min_length=1, max_length=64)
    business_owner_id: str = Field(min_length=1, max_length=64)
    business_owner_name: str = Field(min_length=1, max_length=128)
    target_customer_price: str | None = Field(default=None, min_length=1, max_length=128)
    target_date: str = Field(default="", max_length=32)
    remark: str | None = Field(default=None, max_length=4000)
    workflow_mode: InternalQuoteWorkflowMode | None = "direct_output"
    participating_sections: list[InternalQuoteSectionCode] | None = None

    @field_validator(
        "quote_no",
        "version_label",
        "business_owner_id",
        "business_owner_name",
        "target_date",
        "remark",
    )
    @classmethod
    def strip_optional_text(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator("target_customer_price")
    @classmethod
    def validate_target_customer_price(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("客人目标价不能为空，客人未提供时请填写‘无’")
        return normalized

    @field_validator("participating_sections")
    @classmethod
    def validate_participating_sections(
        cls, values: list[InternalQuoteSectionCode] | None
    ) -> list[InternalQuoteSectionCode] | None:
        return _validate_participating_sections(values) if values is not None else None


class InternalQuoteHeaderUpdateRequest(BaseModel):
    series_customer_revision: str | None = Field(default=None, min_length=64, max_length=64)
    revision: int = Field(ge=1)
    region_code: Literal["mainland", "indonesia"] | None = None
    product_name: str | None = Field(default=None, min_length=1, max_length=255)
    customer: str | None = Field(default=None, min_length=1, max_length=128)
    qty: int | None = Field(default=None, gt=0)
    business_owner_id: str | None = Field(default=None, min_length=1, max_length=64)
    business_owner_name: str | None = Field(default=None, min_length=1, max_length=128)
    target_customer_price: str | None = Field(default=None, min_length=1, max_length=128)
    target_date: str | None = Field(default=None, max_length=32)
    remark: str | None = Field(default=None, max_length=4000)

    @field_validator(
        "product_name",
        "customer",
        "business_owner_id",
        "business_owner_name",
        "target_date",
        "remark",
    )
    @classmethod
    def strip_optional_text(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator("target_customer_price")
    @classmethod
    def validate_target_customer_price(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("客人目标价不能为空，客人未提供时请填写‘无’")
        return normalized

    @model_validator(mode="after")
    def require_change(self):
        fields = self.model_dump(exclude={"revision", "series_customer_revision"}, exclude_none=True)
        if not fields:
            raise ValueError("至少提交一个需要修改的字段")
        if (self.business_owner_id is None) != (self.business_owner_name is None):
            raise ValueError("业务负责人编号和姓名必须同时提交")
        return self


class InternalQuoteParticipationUpdateRequest(BaseModel):
    revision: int = Field(ge=1)
    add_sections: list[InternalQuoteSectionCode] = Field(min_length=1)

    @field_validator("add_sections")
    @classmethod
    def validate_add_sections(
        cls, values: list[InternalQuoteSectionCode]
    ) -> list[InternalQuoteSectionCode]:
        invalid = [code for code in values if code not in OPTIONAL_SECTION_CODES]
        if invalid:
            raise ValueError("只能追加工程部、电子部、啤机部、喷油部、搪胶部、车缝部或车发部")
        return _normalize_section_codes(values)


class InternalQuoteParticipationRemoveRequest(BaseModel):
    revision: int = Field(ge=1)
    remove_sections: list[InternalQuoteSectionCode] = Field(min_length=1)

    @field_validator("remove_sections")
    @classmethod
    def validate_remove_sections(
        cls, values: list[InternalQuoteSectionCode]
    ) -> list[InternalQuoteSectionCode]:
        invalid = [code for code in values if code not in OPTIONAL_SECTION_CODES]
        if invalid:
            raise ValueError("业务部和装配部为固定参与部门，不能移除")
        return _normalize_section_codes(values)


class InternalQuoteSectionSaveRequest(BaseModel):
    revision: int = Field(ge=1)
    payload: dict[str, Any] = Field(default_factory=dict)
    reason: str = Field(default="", max_length=2000)

    @field_validator("reason")
    @classmethod
    def strip_reason(cls, value: str) -> str:
        return value.strip()


class InternalQuoteSectionPreviewRequest(BaseModel):
    revision: int = Field(ge=1)
    payload: dict[str, Any] = Field(default_factory=dict)


class InternalQuotePreviewBase(BaseModel):
    summary_visible: bool = False
    pricing_complete: bool = False
    incomplete_sections: list[dict[str, str]] = Field(default_factory=list)
    authoritative_factory_quote_hkd: str | None = None
    quote_id: str
    warnings: list[dict[str, Any]]
    saved_factory_price_hkd: str | None = None
    preview_factory_price_hkd: str | None = None
    delta_hkd: str | None = None
    components_hkd: dict[str, str] = Field(default_factory=dict)
    rr2_cost_summary: dict[str, Any] = Field(default_factory=dict)
    formula_version: str
    reference_snapshot_id: str
    generated_at: str


class InternalQuoteSectionPreviewOut(InternalQuotePreviewBase):
    section_code: InternalQuoteSectionCode
    section_revision: int
    calculation_status: str
    calculation: dict[str, Any]


class InternalQuoteCostPreviewDraft(BaseModel):
    section_code: InternalQuoteSectionCode
    revision: int = Field(ge=1)
    payload: dict[str, Any] = Field(default_factory=dict)


class InternalQuoteCostPreviewRequest(BaseModel):
    drafts: list[InternalQuoteCostPreviewDraft] = Field(min_length=1, max_length=9)

    @field_validator("drafts")
    @classmethod
    def validate_unique_sections(
        cls, values: list[InternalQuoteCostPreviewDraft]
    ) -> list[InternalQuoteCostPreviewDraft]:
        codes = [item.section_code for item in values]
        if len(codes) != len(set(codes)):
            raise ValueError("实时试算不能包含重复部门")
        return values


class InternalQuoteCostPreviewOut(InternalQuotePreviewBase):
    calculations: dict[str, dict[str, Any]]


class InternalQuoteWholeProductSectionSave(BaseModel):
    section_code: InternalQuoteSectionCode
    revision: int = Field(ge=1)
    payload: dict[str, Any] = Field(default_factory=dict)


class InternalQuoteFxValues(BaseModel):
    rmb_hkd: str = Field(min_length=1, max_length=32)
    hkd_usd: str = Field(min_length=1, max_length=32)

    @field_validator("rmb_hkd", "hkd_usd")
    @classmethod
    def validate_fx(cls, value: str, info) -> str:
        label = "RMB→HKD 汇率" if info.field_name == "rmb_hkd" else "HKD→USD 汇率"
        normalized = _positive_decimal_text(value, label)
        parsed = Decimal(normalized).normalize()
        if parsed > Decimal("1000"):
            raise ValueError(f"{label}不能大于 1000")
        if parsed.as_tuple().exponent < -2:
            raise ValueError(f"{label}最多保留 2 位小数")
        return format(parsed, "f")


class InternalQuoteReferenceFxUpdateRequest(InternalQuoteFxValues):
    revision: int = Field(ge=1)


class InternalQuotePricingTarget(BaseModel):
    quote_id: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=1)


class InternalQuoteBatchPricingRequest(BaseModel):
    targets: list[InternalQuotePricingTarget] = Field(min_length=1, max_length=20)
    markup: Decimal | None = Field(default=None, ge=Decimal("0.01"), le=Decimal("9.99"), decimal_places=2)
    misc_ratio: Decimal | None = Field(default=None, ge=0, lt=1, decimal_places=4)
    fx: InternalQuoteFxValues | None = None
    qty_per_carton: int | None = Field(default=None, gt=0, strict=True)
    packaging_markup: Decimal | None = Field(default=None, ge=Decimal("0.01"), le=Decimal("9.99"), decimal_places=2)

    @model_validator(mode="after")
    def validate_selection(self):
        if len({row.quote_id for row in self.targets}) != len(self.targets):
            raise ValueError("请勿重复选择同一产品")
        if all(value is None for key, value in self if key != "targets"):
            raise ValueError("请选择需要批量修改的参数")
        return self


class InternalQuoteWholeProductSaveRequest(BaseModel):
    reference_fx: InternalQuoteReferenceFxUpdateRequest | None = None
    sections: list[InternalQuoteWholeProductSectionSave] = Field(min_length=1, max_length=9)
    reason: str = Field(default="在连续报价页统一保存当前产品", max_length=2000)

    @field_validator("reason")
    @classmethod
    def strip_whole_save_reason(cls, value: str) -> str:
        return value.strip()

    @field_validator("sections")
    @classmethod
    def validate_unique_save_sections(
        cls, values: list[InternalQuoteWholeProductSectionSave]
    ) -> list[InternalQuoteWholeProductSectionSave]:
        codes = [item.section_code for item in values]
        if len(codes) != len(set(codes)):
            raise ValueError("整款保存不能包含重复部门")
        return values


class InternalQuoteRevisionRequest(BaseModel):
    revision: int = Field(ge=1)


class InternalQuoteReviewRequest(InternalQuoteRevisionRequest):
    decision: ReviewDecision
    reason: str = Field(default="", max_length=2000)

    @field_validator("reason")
    @classmethod
    def strip_reason(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def require_rejection_reason(self):
        if self.decision == "reject" and not self.reason:
            raise ValueError("退回时必须填写原因")
        return self


class InternalQuoteFinalReviewRequest(InternalQuoteRevisionRequest):
    decision: ReviewDecision
    reason: str = Field(default="", max_length=2000)

    @field_validator("reason")
    @classmethod
    def strip_reason(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def require_rejection_reason(self):
        if self.decision == "reject" and not self.reason:
            raise ValueError("最终放行退回时必须填写原因")
        return self


class InternalQuoteReasonRequest(InternalQuoteRevisionRequest):
    reason: str = Field(min_length=1, max_length=2000)

    @field_validator("reason")
    @classmethod
    def strip_reason(cls, value: str) -> str:
        return value.strip()


class InternalQuoteArchiveRequest(BaseModel):
    revision: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=2000)

    @field_validator("reason")
    @classmethod
    def strip_reason(cls, value: str) -> str:
        return value.strip()


class InternalQuoteReferenceSyncRequest(BaseModel):
    revision: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=2000)

    @field_validator("reason")
    @classmethod
    def strip_reason(cls, value: str) -> str:
        return value.strip()


class InternalQuoteReferenceMaterialsUpdateRequest(BaseModel):
    revision: int = Field(ge=1)
    material_prices: list[InternalQuoteMaterialBaselineRow] = Field(default_factory=list, max_length=200)
    paper_prices: list[InternalQuotePaperPriceRow] | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def validate_unique_rows(self):
        _validate_paper_rows(self.paper_prices)
        material_keys = [
            (row.material.casefold(), row.grade.casefold()) for row in self.material_prices
        ]
        if len(material_keys) != len(set(material_keys)):
            raise ValueError("本报价专用料价存在重复的材质和料型")
        return self


class InternalQuoteSectionOut(BaseModel):
    id: str
    department: str
    department_name: str
    status: str
    payload: dict[str, Any]
    calculation: dict[str, Any]
    calculation_status: str
    calculation_hash: str
    calculation_formula_version: str
    calculation_reference_snapshot_id: str
    calculated_at: str
    dependency_hash: str
    dependency_status: str
    revision: int
    is_required: bool
    filled_by: str
    filled_at: str
    submitted_by: str
    submitted_by_id: str
    submitted_at: str
    reviewed_by: str
    reviewed_at: str
    review_comment: str
    updated_at: str


class InternalQuoteReadinessBlocker(BaseModel):
    section_code: str
    section_name: str
    state: str
    reason: str


class InternalQuoteReadinessOut(BaseModel):
    ready_sections: int
    required_sections: int
    state: str
    blockers: list[InternalQuoteReadinessBlocker]


class InternalQuoteOut(BaseModel):
    readiness: InternalQuoteReadinessOut | None = None
    document_product_count: int = 1
    document_version_count: int = 1
    series_customer_revision: str = ""
    series_customer_mismatch: bool = False
    document_quote_id: str = ""
    product_root_id: str = ""
    delete_block_reason: str = ""
    delete_batch_revision: str = ""
    summary_visible: bool
    created_product_ids: list[str] = Field(default_factory=list)
    history_sources: list[dict[str, Any]] = Field(default_factory=list)
    id: str
    factory_id: str
    workshop_code: str
    workshop_name: str
    quote_no: str
    product_name: str
    quote_type: str
    batch_id: str
    batch_quote_no: str
    batch_position: int
    batch_size: int
    baseline_quote_id: str
    region_code: str
    customer: str
    qty: int
    version_label: str
    status: str
    initiator_department: str
    business_owner_id: str
    business_owner_name: str
    target_customer_price: str
    target_date: str
    remark: str
    module_version: str
    reference_snapshot_id: str
    formula_version: str
    current_formula_version: str = ""
    formula_recalculation_required: bool | None = None
    header_revision: int
    cloned_from_quote_id: str
    version_archived: bool = False
    document_archive: dict | None = None
    archived_by: str
    archived_at: str
    archive_reason: str
    final_release_status: str
    final_submission_revision: int
    final_submission_manifest: dict[str, Any]
    final_submitted_by: str
    final_submitted_by_name: str
    final_submitted_at: str
    final_reviewed_by: str
    final_reviewed_by_name: str
    final_reviewed_at: str
    final_review_comment: str
    final_release_revision: int
    final_release_invalidated_at: str
    final_release_invalidation_reason: str
    created_by: str
    created_by_name: str
    created_at: str
    updated_at: str
    sections: list[InternalQuoteSectionOut] = Field(default_factory=list)


class InternalQuoteWholeProductSaveOut(BaseModel):
    quote: InternalQuoteOut
    sections: list[InternalQuoteSectionOut]


class InternalQuoteProductImageOut(BaseModel):
    id: str
    file_name: str
    content_type: str
    size_bytes: int
    uploaded_by_name: str
    uploaded_at: str


class InternalQuotePackagingCopyStatusOut(BaseModel):
    formula_recalculation_required: bool = False
    material_count: int
    carton_count: int
    packaging_group_count: int
    packaging_labor_hkd: str | None = None
    source_issue: str = ""
    assembly_issue: str = ""
    target_issue: str = ""
    assembly_target_issue: str = ""


class InternalQuoteSeriesPartOut(BaseModel):
    name: str
    kind: Literal["main", "accessory", "packaging"]
    cost_hkd: str
    markup: str


class InternalQuoteSeriesRowOut(BaseModel):
    quote_id: str
    header_revision: int
    position: int
    product_name: str
    customer: str
    scenario_name: str
    version_label: str
    region_code: str
    qty: int
    frozen: bool
    archived: bool
    blockers: list[InternalQuoteReadinessBlocker] = Field(default_factory=list)
    target_text: str
    target_usd: str | None = None
    cost_hkd: str | None = None
    quote_hkd: str | None = None
    indonesia_freight_hkd: str | None = None
    additional_tax_hkd: str | None = None
    quote_usd: str | None = None
    difference_usd: str | None = None
    active_markup_moq: str | None = None
    markup: str | None = None
    rmb_hkd: str | None = None
    hkd_usd: str | None = None
    parts: list[InternalQuoteSeriesPartOut] = Field(default_factory=list)


class InternalQuoteCopySectionOut(BaseModel):
    code: str
    name: str
    state: Literal["empty", "invalid", "ready"]


class InternalQuoteBatchProductOut(BaseModel):
    copy_sections: list[InternalQuoteCopySectionOut] | None = None
    markup_followers: list[str] | None = None
    packaging_follows_markup: bool | None = None
    reference_fx: dict[str, str] | None = None
    quote_id: str
    quote_no: str
    product_name: str
    version_label: str = ""
    scenario_name: str = ""
    working_version_warning: str = ""
    output_state: Literal["pending", "ready", "output", "frozen"] = "pending"
    additional_tax_hkd: str | None = None
    archived: bool = False
    packaging_copy: InternalQuotePackagingCopyStatusOut | None = None
    qty: int
    position: int
    batch_size: int
    quote_type: str
    region_code: str
    status: str
    header_revision: int
    is_baseline: bool
    differs_from_baseline: bool
    different_header_fields: list[str] = Field(default_factory=list)
    different_sections: list[str] = Field(default_factory=list)
    different_section_details: dict[str, list[str]] = Field(default_factory=dict)
    main_image: InternalQuoteProductImageOut | None = None


class InternalQuotePageOut(BaseModel):
    items: list[InternalQuoteOut]
    total: int
    page: int
    page_size: int
    total_pages: int
    customers: list[str] = Field(default_factory=list)


class InternalQuoteRevisionOut(BaseModel):
    id: str
    revision: int
    status: str
    payload: dict[str, Any]
    calculation: dict[str, Any]
    formula_version: str
    input_hash: str
    reference_snapshot_id: str
    dependency_hash: str
    warnings: list[dict[str, Any]]
    reason: str
    created_by: str
    created_by_name: str
    created_at: str


class InternalQuoteAuditOut(BaseModel):
    id: str
    department: str
    actor_id: str
    actor_name: str
    action: str
    detail: str
    old_revision: int | None
    new_revision: int | None
    reason: str
    created_at: str


class InternalQuoteTimelineOut(BaseModel):
    business_events: list[InternalQuoteAuditOut]
    view_records: list[InternalQuoteAuditOut]


class InternalQuoteReferenceSetOut(BaseModel):
    id: str
    quote_id: str
    factory_id: str
    version_label: str
    formula_version: str
    source_type: str
    source_revision: int
    snapshot: dict[str, Any]
    sha256: str
    is_current: bool
    created_by: str
    created_by_name: str
    created_at: str
    superseded_at: str


class InternalQuotePaintingAllocation(BaseModel):
    style_row: int = Field(ge=1)
    component_assignments: dict[str, str] = Field(default_factory=dict, max_length=5000)


class InternalQuoteImportConfirmRequest(BaseModel):
    sewing_sheet: str | None = Field(default=None, min_length=1, max_length=100)
    painting_allocations: dict[str, InternalQuotePaintingAllocation | None] | None = Field(default=None, max_length=500)
    electronic_quote_target: str | None = Field(default=None, min_length=1, max_length=80)
    component_assignments: dict[str, str] = Field(default_factory=dict, max_length=5000)
    revision: int = Field(ge=1)
    # Kept for backward compatibility with older clients. Internal quote
    # imports now always replace the data region owned by their template.
    mode: Literal["append", "replace"] = "replace"


class InternalQuoteEngineeringExportRequest(BaseModel):
    header_revision: int | None = Field(default=None, ge=1)
    electronic_revision: int | None = Field(default=None, ge=0)
    electronic_selection: list[str] | None = Field(default=None, max_length=2000)


class InternalQuotePaintingSourcePreview(BaseModel):
    style_row: int | None = Field(default=None, ge=1)
    revision: int = Field(ge=1)
    draft_payload: dict[str, Any] | None = None


class InternalQuoteImportPreviewOut(BaseModel):
    sewing_options: list[dict[str, Any]] = Field(default_factory=list)
    painting_targets: list[dict[str, Any]] = Field(default_factory=list)
    painting_options: list[dict[str, Any]] = Field(default_factory=list)
    painting_style_row: int | None = None
    embedded_images: list[dict[str, Any]] = Field(default_factory=list)
    assignment_rows: list[dict[str, Any]] = Field(default_factory=list)
    assignment_components: list[dict[str, Any]] = Field(default_factory=list)
    batch_id: str
    quote_id: str
    import_type: InternalQuoteImportType
    target_department: str
    source_file_name: str
    source_sha256: str
    source_size_bytes: int
    preview_schema_version: str
    target_revision: int
    sheet_name: str
    header_row: int
    row_count: int
    payload_fragment: dict[str, Any]
    diff_summary: dict[str, Any]
    warnings: list[str]
    status: str
    created_by_name: str
    created_at: str
    confirm_mode: str = ""
    confirmed_revision: int = 0
    confirmed_by_name: str = ""
    confirmed_at: str = ""


class InternalQuoteImportConfirmOut(BaseModel):
    batch: InternalQuoteImportPreviewOut
    section: InternalQuoteSectionOut


class InternalQuoteAttachmentOut(BaseModel):
    pricing_component_id: str = ""
    id: str
    quote_id: str
    department: str
    file_name: str
    content_type: str
    size_bytes: int
    sha256: str
    uploaded_by: str
    uploaded_by_name: str
    uploaded_at: str
    is_import_source: bool = False
    import_batch_id: str = ""
    import_type: str = ""


class InternalQuoteAttachmentPreviewSheetOut(BaseModel):
    name: str
    rows: list[list[Any]]
    total_rows: int
    total_columns: int
    truncated: bool = False


class InternalQuoteAttachmentContentPreviewOut(BaseModel):
    file_name: str
    kind: str
    sheets: list[InternalQuoteAttachmentPreviewSheetOut] = Field(default_factory=list)
    paragraphs: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class InternalQuoteExportFileOut(BaseModel):
    id: str
    quote_id: str
    file_name: str
    content_type: str
    size_bytes: int
    sha256: str
    section_revisions: dict[str, int]
    status: str
    template_version: str
    formula_version: str
    reference_snapshot_id: str
    header_revision: int
    release_stage: str
    export_manifest: dict[str, Any]
    exported_by: str
    exported_by_name: str
    exported_at: str
    superseded_at: str


class InternalQuoteFinalReviewOut(BaseModel):
    id: str
    quote_id: str
    submission_revision: int
    decision: str
    header_revision: int
    section_revisions: dict[str, int]
    release_manifest: dict[str, Any]
    release_manifest_sha256: str
    submitted_by: str
    submitted_by_name: str
    submitted_at: str
    actor_id: str
    actor_name: str
    reason: str
    created_at: str


class InternalQuoteFinalReleaseOut(BaseModel):
    quote: InternalQuoteOut
    review: InternalQuoteFinalReviewOut | None = None
    export: InternalQuoteExportFileOut | None = None


class InternalQuoteVersionCandidateOut(BaseModel):
    id: str
    quote_no: str
    version_label: str
    product_name: str
    customer: str
    status: str
    final_release_status: str
    final_release_revision: int
    updated_at: str


class InternalQuoteFieldChangeOut(BaseModel):
    path: str
    before: Any = None
    after: Any = None


class InternalQuoteSectionComparisonOut(BaseModel):
    section_code: str
    section_name: str
    before_status: str
    after_status: str
    before_revision: int
    after_revision: int
    before_total_hkd: str
    after_total_hkd: str
    delta_hkd: str
    payload_changes: list[InternalQuoteFieldChangeOut]


class InternalQuoteVersionComparisonOut(BaseModel):
    base: InternalQuoteVersionCandidateOut
    target: InternalQuoteVersionCandidateOut
    header_changes: list[InternalQuoteFieldChangeOut]
    sections: list[InternalQuoteSectionComparisonOut]
    total_before_hkd: str
    total_after_hkd: str
    total_delta_hkd: str


class InternalQuoteArtifactConsumeRequest(BaseModel):
    consumer_reference: str = Field(default="", max_length=128)

    @field_validator("consumer_reference")
    @classmethod
    def strip_reference(cls, value: str) -> str:
        return value.strip()


class InternalQuoteArtifactHandoffOut(BaseModel):
    id: str
    quote_id: str
    export_id: str
    factory_id: str
    customer: str
    quote_no: str
    version_label: str
    release_revision: int
    status: str
    artifact_manifest: dict[str, Any]
    file_name: str
    content_type: str
    size_bytes: int
    sha256: str
    created_by: str
    created_by_name: str
    created_at: str
    consumed_by: str
    consumed_by_name: str
    consumed_at: str
    consumer_reference: str
    revoked_at: str
    revoke_reason: str
