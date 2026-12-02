from typing import Literal

from pydantic import BaseModel, Field, field_validator


AssetUsageStatus = Literal['UNCLASSIFIED', 'DRAFT', 'PENDING', 'READY', 'HISTORY']


class CartonMarkAssetWorkflow(BaseModel):
    status: AssetUsageStatus = 'UNCLASSIFIED'
    note: str = ''
    version: int = 1
    previous_asset_id: str = ''
    superseded_by_asset_id: str = ''
    updated_by_name: str = ''
    updated_at: str = ''
    confirmed_by_name: str = ''
    confirmed_at: str = ''
    confirmation_note: str = ''


class CartonMarkAssetClassification(BaseModel):
    status: Literal['DRAFT', 'PENDING', 'READY', 'HISTORY']
    note: str = Field(default='', max_length=500)
    revision: int = Field(ge=1)


class CartonMarkAssociationTarget(BaseModel):
    order_kind: Literal['REGULAR', 'SAMPLE', 'MISC']
    order_id: str = Field(min_length=1, max_length=96)
    expected_revision: int = Field(ge=1)
    issue_id: str = Field(default='', max_length=96)
    line_id: str = Field(default='', max_length=96)


class CartonMarkAssociations(BaseModel):
    revision: int = Field(ge=1)
    request_id: str = Field(min_length=8, max_length=96, pattern=r'^[A-Za-z0-9_-]+$')
    targets: list[CartonMarkAssociationTarget] = Field(default_factory=list, max_length=100)


class CartonMarkAssetUploadOptions(BaseModel):
    status: Literal['DRAFT', 'PENDING', 'READY', 'HISTORY'] = 'DRAFT'
    note: str = Field(default='', max_length=500)
    previous_asset_id: str = Field(default='', max_length=96)
    previous_revision: int | None = Field(default=None, ge=1)
    sharing_mode: Literal['ORDER_BOUND', 'SUPPLIER', 'INTERNAL'] = 'ORDER_BOUND'
    supplier_id: str = Field(default='', max_length=96)
    request_id: str = Field(default='', max_length=96, pattern=r'^[A-Za-z0-9_-]*$')
    targets: list[CartonMarkAssociationTarget] | None = Field(default=None, max_length=100)
    owner_department: str | None = Field(default=None, max_length=64)


class CartonMarkAssetSharing(BaseModel):
    revision: int = Field(ge=1)
    sharing_mode: Literal['SUPPLIER', 'INTERNAL']
    supplier_id: str = Field(default='', max_length=96)


class CartonMarkBindingConfirmation(BaseModel):
    revision: int = Field(ge=1)


class CartonMarkSupplierBinding(BaseModel):
    revision: int = Field(ge=1)
    order_ids: list[str] = Field(min_length=1, max_length=100)


class CartonMarkAssetOrderOut(BaseModel):
    id: str
    order_no: str
    contract_no: str
    customer_name: str
    item_no: str


class CartonMarkAssetOut(BaseModel):
    id: str
    factory_id: str
    owner_department: str | None = None
    owner_supplier_id: str | None = None
    asset_purpose: str = 'MATERIAL'
    file_name: str
    kind: str
    photo_group_id: str | None = None
    size_bytes: int
    sha256: str
    contract_number: str
    bound_order_id: str | None
    bound_order_ids: list[str] = Field(default_factory=list)
    recognition_source: str
    candidates: list[str]
    warning: str
    binding_status: str
    orders: list[CartonMarkAssetOrderOut]
    revision: int
    created_by_name: str
    created_at: str
    workflow: CartonMarkAssetWorkflow = Field(default_factory=CartonMarkAssetWorkflow)
    sharing_mode: str = 'ORDER_BOUND'
    shared_supplier_id: str = ''
    shared_supplier_name: str = ''
    pending_bindings: list[dict] = Field(default_factory=list)
    special_orders: list[dict] = Field(default_factory=list)
    associations: list[dict] = Field(default_factory=list)


class CartonMarkAssetBindingRequest(BaseModel):
    order_ids: list[str] | None = Field(default=None, min_length=1, max_length=100)
    contract_number: str = Field(default="", max_length=128)
    order_id: str | None = Field(default=None, max_length=96)
    revision: int = Field(ge=1)


class CartonScheduleMarkRow(BaseModel):
    source_fingerprint: str = ""
    source_sheet: str
    source_row: int
    status: Literal['UPLOADED', 'MISSING', 'REVIEW', 'RESTRICTED']
    asset_ids: list[str]
    has_materials: bool = False
    confirmed_count: int = 0
    pending_count: int = 0
    draft_count: int = 0
    status_label: str = ''


class CartonScheduleMarkFile(BaseModel):
    id: str
    file_name: str
    usage_status: AssetUsageStatus


class CartonScheduleMarksOut(BaseModel):
    factory_id: str
    batch_id: str
    source_policy: str = 'LEGACY'
    rows: list[CartonScheduleMarkRow]
    assets: list[CartonScheduleMarkFile]


class CartonMarkAssetUploadResult(BaseModel):
    file_name: str
    status: str
    message: str = ""
    asset: CartonMarkAssetOut | None = None


class CartonMarkAssetReference(BaseModel):
    id: str = Field(min_length=1, max_length=96)
    revision: int = Field(ge=1)


class CartonMarkManualReviewRequest(BaseModel):
    factory_id: str = Field(min_length=1, max_length=64)
    order_id: str = Field(min_length=1, max_length=96)
    issue_id: str = Field(default="", max_length=96)
    assets: list[CartonMarkAssetReference] = Field(min_length=1, max_length=50)
    note: str = Field(default="", max_length=500)
    approve: bool = False


class CartonMarkPhotoGroupMembers(BaseModel):
    assets: list[CartonMarkAssetReference] = Field(min_length=1, max_length=50)


class CartonMarkPhotoGroupRequest(CartonMarkPhotoGroupMembers):
    order_ids: list[str] | None = Field(default=None, min_length=1, max_length=100)
    contract_number: str = Field(default="", max_length=128)
    order_id: str | None = Field(default=None, max_length=96)


class CartonMarkExtractedField(BaseModel):
    key: str
    label: str
    value: str
    confidence: float = Field(ge=0, le=1)
    source: str


class CartonMarkComparisonItem(BaseModel):
    side: str
    field_key: str
    label: str
    comparison_scope: str = "right_value"
    expected: str
    actual: str
    status: str
    confidence: float = Field(ge=0, le=1)
    note: str = ""


class CartonMarkExtractionStatus(BaseModel):
    source: str
    ok: bool
    engine: str
    message: str = ""
    raw_text: str = ""
    matched_page: int | None = Field(default=None, ge=1)
    page_count: int | None = Field(default=None, ge=1)
    match_confidence: float | None = Field(default=None, ge=0, le=1)
    requires_review: bool = False
    review_reason: str = ""


class CartonMarkAutoCheckSummary(BaseModel):
    overall_status: str
    pass_count: int
    mismatch_count: int
    missing_count: int
    review_count: int


class CartonMarkAutoCheckResponse(BaseModel):
    summary: CartonMarkAutoCheckSummary
    template_fields: list[CartonMarkExtractedField]
    front_template_fields: list[CartonMarkExtractedField] = Field(default_factory=list)
    side_template_fields: list[CartonMarkExtractedField] = Field(default_factory=list)
    front_photo_fields: list[CartonMarkExtractedField]
    side_photo_fields: list[CartonMarkExtractedField]
    comparisons: list[CartonMarkComparisonItem]
    extraction: list[CartonMarkExtractionStatus]


class CartonMarkBatchCheckItem(BaseModel):
    side: str
    file_name: str
    file_index: int = Field(ge=0)
    result: CartonMarkAutoCheckResponse


class CartonMarkBatchCheckResponse(BaseModel):
    summary: CartonMarkAutoCheckSummary
    items: list[CartonMarkBatchCheckItem]


class CartonMarkDocumentTextItem(BaseModel):
    text: str
    location: str
    field_key: str = ""
    # Extraction-only metadata. Artwork text is retained for diagnostics but
    # does not become a PDF-only business-text difference.
    is_graphic_text: bool = Field(default=False, exclude=True)


class CartonMarkDocumentComparisonItem(BaseModel):
    status: str
    expected: str = ""
    actual: str = ""
    expected_location: str = ""
    actual_location: str = ""
    note: str = ""


class CartonMarkDocumentCheckSummary(BaseModel):
    overall_status: str
    pass_count: int
    changed_count: int
    missing_count: int
    unexpected_count: int
    review_count: int


class CartonMarkDocumentCheckResponse(BaseModel):
    excel_file_name: str
    pdf_file_name: str
    summary: CartonMarkDocumentCheckSummary
    excel_items: list[CartonMarkDocumentTextItem]
    pdf_items: list[CartonMarkDocumentTextItem]
    comparisons: list[CartonMarkDocumentComparisonItem]
    extraction: list[CartonMarkExtractionStatus]
    review_method: str = "excel_pdf"
    review_note: str = ""
    review_order_id: str = ""
    source_assets: list[dict] = Field(default_factory=list)
    confirmed_checks: list[str] = Field(default_factory=list)


class CartonMarkCustomerOptionOut(BaseModel):
    id: str
    name: str


class CartonMarkCustomerCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = " ".join(value.strip().split())
        if not normalized:
            raise ValueError("客户名称不能为空")
        return normalized


class CartonMarkCustomerUpdateRequest(CartonMarkCustomerCreateRequest):
    revision: int = Field(ge=1)


class CartonMarkCustomerRecognitionRequest(BaseModel):
    contract_number: str = Field(default="", max_length=128)
    item: str = Field(default="", max_length=128)
    po: str = Field(default="", max_length=128)
    order_id: str | None = Field(default=None, max_length=96)
    excel_asset_id: str | None = Field(default=None, max_length=96)
    pdf_asset_id: str | None = Field(default=None, max_length=96)


class CartonMarkCustomerOrderCandidate(BaseModel):
    id: str
    order_no: str
    contract_no: str
    item_no: str
    customer_code: str
    customer_name: str


class CartonMarkCustomerRecognitionOut(BaseModel):
    status: str
    customer_name: str = ""
    managed_customer_id: str | None = None
    message: str
    orders: list[CartonMarkCustomerOrderCandidate] = Field(default_factory=list)


class CartonMarkCustomerInitializationCandidate(BaseModel):
    name: str
    order_count: int
    customer_codes: list[str]
    existing_customer_id: str | None = None
    warning: str = ""


class CartonMarkCustomerInitializationRequest(BaseModel):
    names: list[str] = Field(min_length=1, max_length=200)


class CartonMarkCustomerInitializationOut(BaseModel):
    created_names: list[str]
    existing_names: list[str]


class CartonMarkCustomerOut(CartonMarkCustomerOptionOut):
    factory_id: str
    revision: int = Field(ge=1)
    created_by: str
    created_by_name: str
    created_at: str
    updated_by: str
    updated_by_name: str
    updated_at: str


class CartonMarkTemplateManualReleaseRequest(BaseModel):
    reason: str = Field(default="", max_length=500)
    confirmed_checks: list[str] = Field(default_factory=list, max_length=4)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str) -> str:
        normalized = " ".join(value.strip().split())
        return normalized


class CartonMarkTemplateOut(BaseModel):
    id: str
    factory_id: str
    customer_name: str
    po: str
    item: str
    contract_number: str
    version: int = Field(ge=1)
    check_status: str
    check_result: CartonMarkDocumentCheckResponse
    excel_file_name: str
    excel_file_size: int = Field(ge=0)
    pdf_file_name: str
    pdf_file_size: int = Field(gt=0)
    created_at: str
    updated_at: str
    created_by_name: str
    qc_ready: bool
    manual_released: bool
    manual_release_reason: str
    manual_release_source_status: str
    manual_released_by_name: str
    manual_released_at: str
