from pydantic import BaseModel, field_validator


class CustomerOrderIssueOut(BaseModel):
    severity: str
    pending_information: bool = False
    code: str
    field: str
    message: str
    can_skip: bool
    skip_key: str
    skip_label: str
    can_edit: bool = False
    edit_field: str = ""
    edit_label: str = ""
    edit_input_type: str = "text"
    edit_value: str = ""


class CustomerOrderLineOut(BaseModel):
    id: str
    status: str
    status_label: str
    row_role: str = "detail"
    parent_product_no: str = ""
    received_date: str
    po_no: str
    contract_no: str
    customer_country: str
    customer_name: str
    country: str
    product_no: str
    shipping_item: str = ""
    reference_no: str = ""
    confirmation_no: str = ""
    source_line_no: str = ""
    document_kind: str = ""
    cancellation_evidence: str = ""
    caixing_mix_no: str = ""
    source_unit_price_hkd: str = ""
    price_factor: str = ""
    source_product_no: str = ""
    source_order_date: str = ""
    edu_reservation_row: str = ""
    product_name_zh: str
    product_name_en: str
    product_version: str = ""
    date_code: str = ""
    production_no: str = ""
    order_type: str = ""
    customer_release_no: str = ""
    customer_label: str = ""
    price_basis: str = ""
    po_price_source: str = ""
    po_price_values: dict[str, str] | None = None
    price_details: list[dict[str, str]] = []
    price_details_text: str = ""
    quantity: str
    units_per_carton: str
    carton_count: str
    standard: str
    unit_price_hkd: str
    amount_hkd: str
    factory_unit_price_hkd: str = ""
    factory_amount_hkd: str = ""
    unit_price_usd: str = ""
    amount_usd: str = ""
    unit_price_cny: str = ""
    amount_cny: str = ""
    packaging: str
    line_q: str
    customer_q: str
    requested_ship_date: str
    input_template: str
    target_template: str
    item_sheet_name: str
    source_po_file_name: str
    lineage: dict[str, str]
    issues: list[CustomerOrderIssueOut]
    ai_candidates: list[dict] = []

    @field_validator('unit_price_usd', 'amount_usd', 'unit_price_cny', 'amount_cny', mode='before')
    @classmethod
    def normalize_optional_price(cls, value):
        # Other customer parsers may already expose numeric or absent price facts.
        return '' if value is None else str(value)


class CustomerOrderImportSummaryOut(BaseModel):
    total: int
    valid: int
    warning: int
    blocked: int


class CustomerOrderImportPreviewOut(BaseModel):
    po_price_reference: dict | None = None
    generation_notice: dict | None = None
    ai_recognition: dict | None = None
    preview_schema_version: str
    customer_code: str
    factory_id: str
    po_file_name: str
    po_file_names: list[str]
    po_file_count: int
    schedule_file_name: str
    source_po_sha256: str
    source_po_sha256s: list[str]
    source_schedule_sha256: str
    input_template: str
    target_template: str
    output_file_name: str
    duplicate_confirmation_enabled: bool = False
    duplicate_confirmation_authorized: bool = False
    confirmation_count: int = 0
    preview_fingerprint: str
    summary: CustomerOrderImportSummaryOut
    rows: list[CustomerOrderLineOut]
    warnings: list[str]


class CustomerOrderExportAuditOut(BaseModel):
    id: str
    actor_user_id: str | None
    actor_username: str
    actor_display_name: str
    factory_id: str
    customer_code: str
    received_date: str
    preview_schema_version: str
    preview_fingerprint: str
    po_file_names: list[str]
    source_po_sha256s: list[str]
    schedule_file_name: str
    source_schedule_sha256: str
    output_file_name: str
    output_sha256: str
    output_template: str
    confirmed_issue_keys: list[str]
    confirmed_issue_count: int
    manual_overrides: list[dict[str, str]]
    manual_override_count: int
    confirmation_reason: str
    created_at: str
