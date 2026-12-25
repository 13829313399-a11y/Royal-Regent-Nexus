import { http } from '@/lib/http'
import type { InternalQuoteReferenceFxDraft, InternalQuoteHistoryEvidence, InternalQuoteHistorySelection, InternalQuoteSectionCode, InternalQuoteReadiness } from '@/types/internalQuoteDesk'

export interface InternalQuoteHttpClient {
  get<T = unknown>(url: string, config?: unknown): Promise<{ data: T; headers?: Record<string, unknown> }>
  post<T = unknown>(url: string, data?: unknown, config?: unknown): Promise<{ data: T; headers?: Record<string, unknown> }>
  put<T = unknown>(url: string, data?: unknown, config?: unknown): Promise<{ data: T; headers?: Record<string, unknown> }>
  patch<T = unknown>(url: string, data?: unknown, config?: unknown): Promise<{ data: T; headers?: Record<string, unknown> }>
  delete<T = unknown>(url: string, config?: unknown): Promise<{ data: T; headers?: Record<string, unknown> }>
}

export interface ApiInternalQuoteTemplate {
  import_type: ApiInternalQuoteImportPreview['import_type']
  department: string
  department_name: string
  title: string
  note: string
  file_name: string
}

export interface ApiInternalQuoteSection {
  id: string
  department: string
  department_name: string
  status: string
  payload: Record<string, unknown>
  calculation: Record<string, unknown>
  calculation_status: string
  calculation_hash: string
  calculation_formula_version: string
  calculation_reference_snapshot_id: string
  calculated_at: string
  dependency_hash: string
  dependency_status: string
  revision: number
  is_required: boolean
  filled_by: string
  filled_at: string
  submitted_by: string
  submitted_by_id: string
  submitted_at: string
  reviewed_by: string
  reviewed_at: string
  review_comment: string
  updated_at: string
}

export interface ApiInternalQuote {
  readiness?: InternalQuoteReadiness | null
  document_product_count?: number
  document_version_count?: number
  series_customer_revision?: string
  series_customer_mismatch?: boolean
  document_quote_id?: string
  product_root_id?: string
  delete_block_reason?: string
  delete_batch_revision?: string
  summary_visible?: boolean | null
  created_product_ids?: string[]
  history_sources?: InternalQuoteHistoryEvidence[]
  id: string
  factory_id: string
  workshop_code: string
  workshop_name: string
  quote_no: string
  product_name: string
  quote_type: 'single' | 'series' | 'multi_region'
  batch_id: string
  batch_quote_no: string
  batch_position: number
  batch_size: number
  baseline_quote_id: string
  region_code: '' | 'mainland' | 'indonesia'
  customer: string
  qty: number
  version_label: string
  status: string
  initiator_department: string
  business_owner_id: string
  business_owner_name: string
  target_customer_price?: string
  target_date: string
  remark: string
  module_version: string
  reference_snapshot_id: string
  formula_version: string
  current_formula_version?: string
  formula_recalculation_required?: boolean | null
  header_revision: number
  cloned_from_quote_id: string
  document_archive?: { quote_id: string; revision: number; reason: string } | null
  version_archived?: boolean
  archived_by: string
  archived_at: string
  archive_reason: string
  final_release_status: string
  final_submission_revision: number
  final_submission_manifest: Record<string, unknown>
  final_submitted_by: string
  final_submitted_by_name: string
  final_submitted_at: string
  final_reviewed_by: string
  final_reviewed_by_name: string
  final_reviewed_at: string
  final_review_comment: string
  final_release_revision: number
  final_release_invalidated_at: string
  final_release_invalidation_reason: string
  created_by: string
  created_by_name: string
  created_at: string
  updated_at: string
  sections: ApiInternalQuoteSection[]
}

export function internalQuoteAttachmentPreviewUrl(quoteId: string, attachmentId: string) {
  const baseUrl = String(import.meta.env?.VITE_API_BASE_URL ?? '/api').replace(/\/+$/, '')
  return `${baseUrl}/internal-quotes/${encodeURIComponent(quoteId)}/attachments/${encodeURIComponent(attachmentId)}/preview`
}

export interface ApiInternalQuotePage {
  items: ApiInternalQuote[]
  total: number
  page: number
  page_size: number
  total_pages: number
  customers: string[]
}

export interface ApiInternalQuoteAudit {
  id: string
  department: string
  actor_id: string
  actor_name: string
  action: string
  detail: string
  old_revision: number | null
  new_revision: number | null
  reason: string
  created_at: string
}

export interface ApiInternalQuoteTimeline {
  business_events: ApiInternalQuoteAudit[]
  view_records: ApiInternalQuoteAudit[]
}

export interface ApiInternalQuoteReferenceSet {
  id: string
  quote_id: string
  factory_id: string
  version_label: string
  formula_version: string
  source_type: string
  source_revision: number
  snapshot: Record<string, unknown>
  sha256: string
  is_current: boolean
  created_by: string
  created_by_name: string
  created_at: string
  superseded_at: string
}

export interface ApiInternalQuotePricingCompleteness {
  pricing_complete?: boolean
  incomplete_sections?: Array<{ section_code: string; section_name: string; reason: string; state?: string }>
  authoritative_factory_quote_hkd?: string | null
}

export interface ApiInternalQuoteSummary extends ApiInternalQuotePricingCompleteness {
  quote_id: string
  status: string
  formula_version: string
  current_formula_version: string
  reference_snapshot_id: string
  factory_price_hkd: string
  mold_amortization_usd: string
  components_hkd: Record<string, string>
  rr2_cost_summary?: {
    currency: string
    indonesia_freight_hkd: string
    t1: Array<{ key: string; label: string; value: string; format?: string; display?: boolean }>
    t2: Array<{ key: string; label: string; value: string; format?: string; display?: boolean }>
    t3: Array<{ key: string; label: string; value: string; format?: string; display?: boolean }>
    molding_material_breakdown?: { total_hkd: string; imported_hkd: string; domestic_hkd: string }
    t4: Array<{ key: string; label: string; amount_hkd: string; rate_percent: string | null; deduction_hkd: string | null }>
    totals: { rmb_purchase_cost_hkd: string; total_deduction_hkd: string; after_deduction_cost_hkd: string; after_deduction_profit_hkd?: string }
    shipping_pricing: {
      enabled: boolean
      freight_enabled?: boolean
      lifting_enabled?: boolean
      freight_share_percent: string
      lift_share_percent: string
      markup: string
      active_markup_moq?: string
      edu_offers?: Array<{ moq: number; route_key: string; freight_hkd: string; lift_hkd: string; quote_hkd: string }>
      markup_tiers?: Array<{ moq: string; markup: string; is_active: boolean; include_in_output?: boolean }>
      misc_ratio: string
      settlement: string
      factory_price_hkd: string
      additional_tax_hkd: string
      shipping_floor_hkd: string
      hkd_usd: string
      mold_amortization_usd: string
      pricing_mode?: 'standard' | 'component'
      pricing_groups?: Array<Record<string, string>>
      global_pricing?: Record<string, unknown>
      customer_supplied_hkd?: string
      rows: Array<Record<string, unknown>>
    }
  }
  sections: Array<Record<string, unknown>>
  warnings: Array<Record<string, unknown>>
}

export type ApiInternalQuoteRr2CostSummary = NonNullable<ApiInternalQuoteSummary['rr2_cost_summary']>

export interface ApiInternalQuoteAttachment {
  pricing_component_id?: string
  id: string
  quote_id: string
  department: string
  file_name: string
  content_type: string
  size_bytes: number
  sha256: string
  uploaded_by: string
  uploaded_by_name: string
  uploaded_at: string
  is_import_source: boolean
  import_batch_id: string
  import_type: string
}

export interface ApiInternalQuoteExport {
  id: string
  quote_id: string
  file_name: string
  content_type: string
  size_bytes: number
  sha256: string
  section_revisions: Record<string, number>
  status: string
  template_version: string
  formula_version: string
  reference_snapshot_id: string
  header_revision: number
  release_stage: string
  export_manifest: Record<string, unknown>
  exported_by: string
  exported_by_name: string
  exported_at: string
  superseded_at: string
}

export interface ApiPaintingSource {
  batch_id: string
  file_name: string
  product_name: string
}

export type PaintingAllocations = Record<string, { style_row: number; component_assignments?: Record<string, string> } | null>
export interface ApiInternalQuoteImportPreview {
  sewing_options?: Array<{ sheet_name: string; sku: string; row_count: number; group_count: number; total_hkd: string }>
  painting_targets?: Array<{ quote_id: string; quote_no: string; product_name: string; version_label: string; scenario_name: string; components: Array<{ id: string; name: string }> }>
  painting_options?: Array<{ row: number; code: string; name: string; detail_count: number; sheet_name?: string; source_row?: number; total_hkd?: string; image_count?: number; warnings?: string[]
    lines?: Array<{ key: string; label: string; source_row: number }> }>
  painting_style_row?: number | null
  embedded_images?: Array<{ source_row: number; file_name: string; content_type: string; data_base64: string }>
  assignment_rows?: Array<{ key: string; label: string; source_row: string | number; mold_no: string }>
  assignment_components?: Array<{ id: string; name: string }>
  batch_id: string
  quote_id: string
  import_type: 'mold' | 'hardware' | 'auxiliary' | 'electronic' | 'molding' | 'painting' | 'slush' | 'sewing' | 'hair' | 'assembly'
  target_department: string
  source_file_name: string
  source_sha256: string
  source_size_bytes: number
  preview_schema_version: string
  target_revision: number
  sheet_name: string
  header_row: number
  row_count: number
  payload_fragment: Record<string, unknown>
  diff_summary: Record<string, unknown>
  warnings: string[]
  status: string
  created_by_name: string
  created_at: string
  confirm_mode: string
  confirmed_revision: number
  confirmed_by_name: string
  confirmed_at: string
}

export interface ApiInternalQuoteImportConfirm {
  batch: ApiInternalQuoteImportPreview
  section: ApiInternalQuoteSection
}

export interface ApiInternalQuoteFinalRelease {
  quote: ApiInternalQuote
  review?: Record<string, unknown> | null
  export?: ApiInternalQuoteExport | null
}

export interface ApiInternalQuoteVersionCandidate {
  id: string
  quote_no: string
  version_label: string
  product_name: string
  customer: string
  status: string
  final_release_status: string
  final_release_revision: number
  updated_at: string
}

export interface ApiInternalQuoteFieldChange {
  path: string
  before: unknown
  after: unknown
}

export interface ApiInternalQuoteSectionComparison {
  section_code: string
  section_name: string
  before_status: string
  after_status: string
  before_revision: number
  after_revision: number
  before_total_hkd: string
  after_total_hkd: string
  delta_hkd: string
  payload_changes: ApiInternalQuoteFieldChange[]
}

export interface ApiInternalQuoteVersionComparison {
  base: ApiInternalQuoteVersionCandidate
  target: ApiInternalQuoteVersionCandidate
  header_changes: ApiInternalQuoteFieldChange[]
  sections: ApiInternalQuoteSectionComparison[]
  total_before_hkd: string
  total_after_hkd: string
  total_delta_hkd: string
}

export interface ApiPackagingCopyRequest {
  revision: number
  targets: Array<{ quote_id: string; revision: number }>
  include_assembly: boolean
  reason: string
  preview_token?: string
}
export interface ApiPackagingCopyPreview {
  preview_token: string
  source_name: string
  material_details?: Array<{ item: string; quantity: number | string; price: number | string; currency: string; specification: string }>
  targets: Array<{ quote_id: string; product_name: string; changed: boolean; packaging_material_count: number; carton_count: number; replaces_existing: boolean }>
}

export interface ApiAlternativeSyncRequest {
  revision: number
  family_revision: number
  blocks: string[]
  targets: Array<{ quote_id: string; revision: number; create_version: boolean }>
  reason: string
  preview_token?: string
}
export interface ApiAlternativeSyncPreview {
  preview_token: string
  targets: Array<{ quote_id: string; version_label: string; create_version: boolean; changed: boolean;
    before: ApiInternalQuote; after: ApiInternalQuote; sections: ApiInternalQuoteSectionComparison[] }>
}

export interface ApiInternalQuoteAlternative {
  header_revision?: number
  final_release_status?: string
  can_delete?: boolean
  delete_block_reason?: string
  quote_id: string
  scenario_id: string
  scenario_name: string
  version_number: number
  version_label: string
  source_quote_id: string
  change_note: string
  status: string
  issued_at: string
  reported_at: string
  created_at: string
  quote_no: string
  product_name: string
  customer: string
  quantity: number
  archived: boolean
}

export interface ApiInternalQuoteAlternativeFamily {
  document_archive?: { quote_id: string; revision: number; reason: string } | null
  family_id: string
  revision: number
  selected_quote_id: string
  items: ApiInternalQuoteAlternative[]
}

export interface QuoteOutputSelection {
  quote_id: string
  revision: number
  confirm_zero_freight?: boolean
}

export interface ApiInternalQuoteFreezeOptions {
  products: Array<{
    product_root_id: string; product_name: string; family_revision: number
    current_quote_id: string; locked_region: string
    options: Array<ApiInternalQuoteAlternative & { region_code: string; pending_freight: boolean }>
  }>
}

export interface ApiInternalQuoteAlternativeGroup {
  group_id: string
  document_quote_id: string
  kind: 'scenario' | 'version'
  name: string
  products: Array<{ product_root_id: string; source_quote_id: string; quote_id: string }>
}

export interface ApiInternalQuoteBusinessOwner {
  id: string
  username: string
  display_name: string
}

export interface ApiInternalQuoteCustomer {
  id: string
  factory_id: string
  name: string
  revision: number
  created_by: string
  created_by_name: string
  created_at: string
  updated_by: string
  updated_by_name: string
  updated_at: string
}

export interface ApiInternalQuoteSectionPreview extends ApiInternalQuotePricingCompleteness {
  summary_visible?: boolean
  quote_id: string
  section_code: InternalQuoteSectionCode
  section_revision: number
  calculation_status: string
  calculation: Record<string, unknown>
  warnings: Array<Record<string, unknown>>
  saved_factory_price_hkd: string | null
  preview_factory_price_hkd: string | null
  delta_hkd: string | null
  components_hkd: Record<string, string>
  rr2_cost_summary: ApiInternalQuoteRr2CostSummary
  formula_version: string
  reference_snapshot_id: string
  generated_at: string
}

export interface ApiInternalQuoteCostPreview extends ApiInternalQuotePricingCompleteness {
  summary_visible?: boolean
  quote_id: string
  calculations: Partial<Record<InternalQuoteSectionCode, Record<string, unknown>>>
  warnings: Array<Record<string, unknown>>
  saved_factory_price_hkd: string | null
  preview_factory_price_hkd: string | null
  delta_hkd: string | null
  components_hkd: Record<string, string>
  rr2_cost_summary: ApiInternalQuoteRr2CostSummary
  formula_version: string
  reference_snapshot_id: string
  generated_at: string
}

export interface ApiInternalQuoteWholeProductSave {
  quote: ApiInternalQuote
  sections: ApiInternalQuoteSection[]
}

export type InternalQuoteDashboardPeriod = 'week' | 'month' | 'year'

export interface ApiInternalQuoteDashboard {
  factory_id: string
  period: InternalQuoteDashboardPeriod
  period_label: string
  period_start: string
  period_end: string
  totals: {
    total: number
    in_progress: number
    completed: number
    canceled: number
  }
  status_distribution: Array<{
    key: 'in_progress' | 'completed' | 'canceled'
    label: string
    count: number
    percentage: number
  }>
  customer_quote_counts: Array<{
    customer: string
    count: number
    percentage: number
  }>
  progress_items: Array<{
    quote_id: string
    quote_no: string
    product_name: string
    customer: string
    status: string
    approved_sections: number
    required_sections: number
    percentage: number
    updated_at: string
  }>
  customer_speed: Array<{
    customer: string
    completed_count: number
    average_hours: number
    average_days: number
    fastest_hours: number
    slowest_hours: number
    median_hours: number
  }>
  first_output_missing_time_count: number
  pending_first_output: {
    count: number
    over_three_days: number
    oldest_hours: number | null
    items: Array<{
      quote_id: string
      quote_no: string
      product_name: string
      customer: string
      created_at: string
      waiting_hours: number | null
    }>
  }
}

export interface ApiInternalQuoteMaterialBaselineRow {
  material: string
  grade: string
  price_hkd_lb: string
}

export interface ApiInternalQuoteMachineBaselineRow {
  machine_range: string
  machine: string
  shift_price_hkd: string
}

export interface ApiInternalQuoteFreightBaselineRow {
  route_key: string
  route_name: string
  capacity_key: string
  freight_hkd: string
  lifting_hkd: string
}

export type { QuotePaperPrice } from '@/lib/internalQuotePaper'

export interface ApiInternalQuotePricingBaseline {
  factory_id: string
  workshop_code: string
  workshop_name: string
  revision: number
  source_type: 'default' | 'custom'
  material_prices: ApiInternalQuoteMaterialBaselineRow[]
  machine_prices: ApiInternalQuoteMachineBaselineRow[]
  paper_prices?: import('@/lib/internalQuotePaper').QuotePaperPrice[]
  freight_routes: ApiInternalQuoteFreightBaselineRow[]
  updated_by: string
  updated_by_name: string
  updated_at: string
}

export interface InternalQuotePricingBaselineUpdateRequest {
  revision: number
  workshop_name: string
  material_prices: ApiInternalQuoteMaterialBaselineRow[]
  machine_prices: ApiInternalQuoteMachineBaselineRow[]
  paper_prices?: import('@/lib/internalQuotePaper').QuotePaperPrice[]
  freight_routes: ApiInternalQuoteFreightBaselineRow[]
}

export interface InternalQuoteReferenceMaterialsUpdateRequest {
  paper_prices?: import('@/lib/internalQuotePaper').QuotePaperPrice[]
  revision: number
  material_prices: ApiInternalQuoteMaterialBaselineRow[]
}

export interface ApiInternalQuoteHistoryProduct {
  paper_options?: InternalQuoteHistorySelection['paper_options']
  paper_fingerprint?: string
  quote_id: string
  quote_no: string
  batch_quote_no: string
  product_name: string
  customer: string
  region_code: '' | 'mainland' | 'indonesia'
  version_label: string
  status: string
  qty: number
  fingerprint: string
  is_justplay: boolean
  components: Array<{ id: string; name: string }>
  component_sections?: Record<string, InternalQuoteSectionCode[]>
  participating_sections: InternalQuoteSectionCode[]
  updated_at: string
}

export interface InternalQuoteCreateRequest {
  factory_id: string
  workshop_code: string
  workshop_name: string
  quote_no: string
  product_name: string
  customer: string
  qty: number
  version_label: string
  initiator_department: 'sales-business' | 'engineering'
  business_owner_id: string
  business_owner_name: string
  target_customer_price: string
  target_date: string
  remark: string
  participating_sections: InternalQuoteSectionCode[]
  workflow_mode: 'section_review' | 'whole_quote_review' | 'direct_output'
  quote_type: 'single' | 'series' | 'multi_region'
  confirm_duplicate_regions?: boolean
  products: Array<{
    product_name: string
    qty: number
    target_customer_price?: string
    region_code: '' | 'mainland' | 'indonesia'
    participating_sections?: InternalQuoteSectionCode[]
    excluded_history_sections?: InternalQuoteSectionCode[]
    pricing_components?: string[]
    history_source?: InternalQuoteHistorySelection
    history_reference_mode?: 'source' | 'current'
    history_paper_mode?: 'source' | 'current'
    history_paper_fingerprint?: string
    component_sources?: Array<InternalQuoteHistorySelection | null>
  }>
  pricing_components?: string[]
}

export interface ApiInternalQuoteAttachmentPreviewSheet {
  name: string
  rows: unknown[][]
  total_rows: number
  total_columns: number
  truncated: boolean
}

export interface ApiInternalQuoteAttachmentContentPreview {
  file_name: string
  kind: 'excel' | 'word'
  sheets: ApiInternalQuoteAttachmentPreviewSheet[]
  paragraphs: string[]
  warnings: string[]
}

export interface ApiPackagingCopyStatus {
  formula_recalculation_required?: boolean
  material_count: number
  carton_count: number
  packaging_group_count: number
  packaging_labor_hkd: string | null
  source_issue: string
  assembly_issue: string
  target_issue: string
  assembly_target_issue: string
}

export interface ApiInternalQuoteSeriesRow {
  quote_id: string
  header_revision: number
  position: number
  product_name: string
  customer: string
  scenario_name: string
  version_label: string
  region_code: '' | 'mainland' | 'indonesia'
  qty: number
  frozen: boolean
  archived: boolean
  blockers: Array<{ section_code: string; section_name: string; reason: string; state: string }>
  target_text: string
  target_usd: string | null
  cost_hkd: string | null
  quote_hkd: string | null
  indonesia_freight_hkd: string | null
  additional_tax_hkd: string | null
  quote_usd: string | null
  difference_usd: string | null
  active_markup_moq?: string | null
  markup?: string | null
  rmb_hkd?: string | null
  hkd_usd?: string | null
  parts: Array<{ kind: 'main' | 'accessory' | 'packaging'; name: string; cost_hkd: string; markup: string }>
}

export interface ApiInternalQuoteBatchProduct {
  copy_sections?: Array<{ code: string; name: string; state: 'empty' | 'invalid' | 'ready' }> | null
  markup_followers?: string[] | null
  packaging_follows_markup?: boolean | null
  reference_fx?: { rmb_hkd: string; hkd_usd: string } | null
  working_version_warning?: string
  output_state?: 'pending' | 'ready' | 'output' | 'frozen'
  additional_tax_hkd?: string | null
  quote_id: string
  quote_no: string
  product_name: string
  version_label?: string
  scenario_name?: string
  archived?: boolean
  packaging_copy?: ApiPackagingCopyStatus | null
  qty: number
  position: number
  batch_size: number
  quote_type: 'single' | 'series' | 'multi_region'
  region_code: '' | 'mainland' | 'indonesia'
  status: string
  header_revision: number
  is_baseline: boolean
  differs_from_baseline: boolean
  different_header_fields: string[]
  different_sections: InternalQuoteSectionCode[]
  different_section_details: Partial<Record<InternalQuoteSectionCode, string[]>>
  main_image: null | {
    id: string
    file_name: string
    content_type: string
    size_bytes: number
    uploaded_by_name: string
    uploaded_at: string
  }
}

export interface InternalQuoteCloneRequest {
  quote_no: string
  version_label: string
  business_owner_id: string
  business_owner_name: string
  target_customer_price?: string
  target_date: string
  remark?: string
  participating_sections?: InternalQuoteSectionCode[]
  workflow_mode?: 'section_review' | 'whole_quote_review' | 'direct_output'
}

export interface QuoteCopyOptions {
  baseline_quote_id?: string
  baseline_revision?: number
  copy_quantity: boolean
  copy_departments: boolean
  copy_target_price: boolean
  copy_additional_tax?: boolean
  copy_images: boolean
  copy_costs: boolean
  copy_engineering_assembly: boolean
  copy_sales: boolean
}

export interface QuoteBatchPricing {
  targets: Array<{ quote_id: string; revision: number }>
  markup?: number
  misc_ratio?: number
  packaging_markup?: number
  qty_per_carton?: number
  fx?: { rmb_hkd: string; hkd_usd: string }
}

export interface InternalQuoteHeaderUpdateRequest {
  series_customer_revision?: string
  region_code?: 'mainland' | 'indonesia'
  revision: number
  product_name: string
  customer: string
  qty: number
  business_owner_id: string
  business_owner_name: string
  target_customer_price: string
  target_date: string
  remark: string
}

const quoteStatusQueryMap: Record<string, string> = {
  pending_review: 'section_reviewing',
  fully_approved: 'ready_for_final_review',
  final_pending: 'final_reviewing',
  released: 'fully_approved',
}

function backendQuoteStatus(status: string | undefined) {
  return status ? (quoteStatusQueryMap[status] ?? status) : ''
}

export function createInternalQuoteApi(client: InternalQuoteHttpClient = http) {
  return {
    async historyProducts(factoryId: string, options: { keyword?: string; customer?: string; region_code?: string; page?: number } = {}) {
      return (await client.get<{ items: ApiInternalQuoteHistoryProduct[]; total: number }>('/internal-quotes/history-products', {
        params: { factory_id: factoryId, page_size: 10, ...options },
      })).data
    },
    async list(factoryId: string, options: { status?: string; keyword?: string; customer?: string; page?: number; pageSize?: number } = {}) {
      const response = await client.get<ApiInternalQuotePage>('/internal-quotes', {
        params: {
          factory_id: factoryId,
          include_sections: true,
          page: options.page ?? 1,
          page_size: options.pageSize ?? 10,
          ...(options.status ? { status: backendQuoteStatus(options.status) } : {}),
          ...(options.keyword ? { keyword: options.keyword } : {}),
          ...(options.customer ? { customer: options.customer } : {}),
        },
      })
      return response.data
    },
    async getDashboard(factoryId: string, period: InternalQuoteDashboardPeriod) {
      const response = await client.get<ApiInternalQuoteDashboard>('/internal-quotes/dashboard', {
        params: { factory_id: factoryId, period },
      })
      return response.data
    },
    async get(quoteId: string) {
      const response = await client.get<ApiInternalQuote>(`/internal-quotes/${quoteId}`)
      return response.data
    },
    async seriesOverview(quoteId: string, onlyCurrent = false) {
      return (await client.get<ApiInternalQuoteSeriesRow[]>(`/internal-quotes/${quoteId}/series-overview${onlyCurrent ? '?only_current=true' : ''}`)).data
    },
    async listBatchProducts(quoteId: string) {
      const response = await client.get<ApiInternalQuoteBatchProduct[]>(`/internal-quotes/${quoteId}/batch-products`)
      return response.data
    },
    async previewPackagingCopy(quoteId: string, payload: ApiPackagingCopyRequest) {
      return (await client.post<ApiPackagingCopyPreview>(`/internal-quotes/${quoteId}/packaging-copy/preview`, payload)).data
    },
    async applyPackagingCopy(quoteId: string, payload: ApiPackagingCopyRequest) {
      return (await client.post<{ targets: ApiInternalQuote[] }>(`/internal-quotes/${quoteId}/packaging-copy/apply`, payload)).data
    },
    async updateBatchPricing(quoteId: string, payload: QuoteBatchPricing) {
      return (await client.put<{updated: string[]}>(`/internal-quotes/${quoteId}/batch-pricing`, payload)).data
    },
    async copyBatchBaseline(quoteId: string, targetQuoteId: string, revision: number, options?: QuoteCopyOptions) {
      const response = await client.post<ApiInternalQuote>(
        `/internal-quotes/${quoteId}/batch-products/${targetQuoteId}/copy-baseline`,
        { revision, ...options },
      )
      return response.data
    },
    async create(payload: InternalQuoteCreateRequest) {
      const response = await client.post<ApiInternalQuote>('/internal-quotes', payload)
      return response.data
    },
    async cloneDocument(quoteId: string, payload: InternalQuoteCloneRequest & { products: Array<{ source_quote_id?: string; revision?: number; product_name: string; qty: number; region_code?: 'mainland' | 'indonesia'; target_customer_price?: string; pricing_components?: string[] }> }) {
      return (await client.post<ApiInternalQuote>(`/internal-quotes/${quoteId}/clone-document`, payload)).data
    },
    async clone(quoteId: string, payload: InternalQuoteCloneRequest) {
      const response = await client.post<ApiInternalQuote>(`/internal-quotes/${quoteId}/clone`, payload)
      return response.data
    },
    async deleteQuote(quoteId: string, revision: number, batchRevision?: string) {
      await client.delete(`/internal-quotes/${quoteId}`, {
        params: { revision, ...(batchRevision ? { batch_revision: batchRevision } : {}) },
      })
    },
    async updateHeader(quoteId: string, payload: InternalQuoteHeaderUpdateRequest) {
      const response = await client.patch<ApiInternalQuote>(`/internal-quotes/${quoteId}`, payload)
      return response.data
    },
    async restoreQuote(quoteId: string, revision: number, reason: string) {
      return (await client.post<ApiInternalQuote>(`/internal-quotes/${quoteId}/restore`, { revision, reason })).data
    },
    async archiveQuote(quoteId: string, revision: number, reason: string) {
      const response = await client.post<ApiInternalQuote>(`/internal-quotes/${quoteId}/archive`, { revision, reason })
      return response.data
    },
    async addParticipation(quoteId: string, revision: number, addSections: InternalQuoteSectionCode[]) {
      const response = await client.post<ApiInternalQuote>(`/internal-quotes/${quoteId}/participation`, {
        revision,
        add_sections: addSections,
      })
      return response.data
    },
    async removeParticipation(quoteId: string, revision: number, removeSections: InternalQuoteSectionCode[]) {
      const response = await client.post<ApiInternalQuote>(`/internal-quotes/${quoteId}/participation/remove`, {
        revision,
        remove_sections: removeSections,
      })
      return response.data
    },
    async listBusinessOwners(factoryId: string, quoteId?: string) {
      const response = await client.get<ApiInternalQuoteBusinessOwner[]>('/internal-quotes/business-owners', {
        params: { factory_id: factoryId, workflow_mode: 'direct_output', ...(quoteId ? { quote_id: quoteId } : {}) },
      })
      return response.data
    },
    async listCustomers(factoryId: string) {
      const response = await client.get<ApiInternalQuoteCustomer[]>('/internal-quotes/customers', {
        params: { factory_id: factoryId },
      })
      return response.data
    },
    async createCustomer(factoryId: string, name: string) {
      const response = await client.post<ApiInternalQuoteCustomer>(
        '/internal-quotes/customers',
        { name },
        { params: { factory_id: factoryId } },
      )
      return response.data
    },
    async updateCustomer(customerId: string, name: string, revision: number) {
      const response = await client.put<ApiInternalQuoteCustomer>(
        `/internal-quotes/customers/${customerId}`,
        { name, revision },
      )
      return response.data
    },
    async deleteCustomer(customerId: string, revision: number) {
      await client.delete(`/internal-quotes/customers/${customerId}`, {
        params: { revision },
      })
    },
    async getPricingBaseline(factoryId: string, workshopCode = 'huaxing-workshop') {
      const response = await client.get<ApiInternalQuotePricingBaseline>('/internal-quotes/pricing-baseline', {
        params: { factory_id: factoryId, workshop_code: workshopCode },
      })
      return response.data
    },
    async updatePricingBaseline(
      factoryId: string,
      workshopCode: string,
      payload: InternalQuotePricingBaselineUpdateRequest,
    ) {
      const response = await client.put<ApiInternalQuotePricingBaseline>('/internal-quotes/pricing-baseline', payload, {
        params: { factory_id: factoryId, workshop_code: workshopCode },
      })
      return response.data
    },
    async getTimeline(quoteId: string) {
      const response = await client.get<ApiInternalQuoteTimeline>(`/internal-quotes/${quoteId}/timeline`)
      return response.data
    },
    async getReferenceSnapshot(quoteId: string) {
      const response = await client.get<ApiInternalQuoteReferenceSet>(`/internal-quotes/${quoteId}/reference-snapshot`)
      return response.data
    },
    async getSummary(quoteId: string) {
      const response = await client.get<ApiInternalQuoteSummary>(`/internal-quotes/${quoteId}/summary`)
      return response.data
    },
    async listAttachments(quoteId: string) {
      const response = await client.get<ApiInternalQuoteAttachment[]>(`/internal-quotes/${quoteId}/attachments`)
      return response.data
    },
    async listExports(quoteId: string) {
      const response = await client.get<ApiInternalQuoteExport[]>(`/internal-quotes/${quoteId}/exports`)
      return response.data
    },
    async saveSection(quoteId: string, sectionCode: string, revision: number, payload: Record<string, unknown>, reason = '') {
      const response = await client.put<ApiInternalQuoteSection>(`/internal-quotes/${quoteId}/sections/${sectionCode}`, {
        revision,
        payload,
        reason,
      })
      return response.data
    },
    async previewSection(
      quoteId: string,
      sectionCode: InternalQuoteSectionCode,
      revision: number,
      payload: Record<string, unknown>,
    ) {
      const response = await client.post<ApiInternalQuoteSectionPreview>(`/internal-quotes/${quoteId}/sections/${sectionCode}/preview`, {
        revision,
        payload,
      })
      return response.data
    },
    async previewCosts(
      quoteId: string,
      drafts: Array<{ sectionCode: InternalQuoteSectionCode; revision: number; payload: Record<string, unknown> }>,
    ) {
      const response = await client.post<ApiInternalQuoteCostPreview>(`/internal-quotes/${quoteId}/cost-preview`, {
        drafts: drafts.map((draft) => ({
          section_code: draft.sectionCode,
          revision: draft.revision,
          payload: draft.payload,
        })),
      })
      return response.data
    },
    async saveWholeProduct(
      quoteId: string,
      sections: Array<{ sectionCode: InternalQuoteSectionCode; revision: number; payload: Record<string, unknown> }>,
      reason = '在连续报价页统一保存当前产品',
      referenceFx?: InternalQuoteReferenceFxDraft,
    ) {
      const response = await client.put<ApiInternalQuoteWholeProductSave>(`/internal-quotes/${quoteId}/sections/save-all`, {
        sections: sections.map((section) => ({
          section_code: section.sectionCode,
          revision: section.revision,
          payload: section.payload,
        })),
        reason,
        ...(referenceFx ? { reference_fx: { revision: referenceFx.revision, rmb_hkd: referenceFx.rmbHkd, hkd_usd: referenceFx.hkdUsd } } : {}),
      })
      return response.data
    },
    async submitSection(quoteId: string, sectionCode: string, revision: number) {
      const response = await client.post<ApiInternalQuoteSection>(`/internal-quotes/${quoteId}/sections/${sectionCode}/submit`, { revision })
      return response.data
    },
    async withdrawSection(quoteId: string, sectionCode: string, revision: number) {
      const response = await client.post<ApiInternalQuoteSection>(`/internal-quotes/${quoteId}/sections/${sectionCode}/withdraw`, { revision })
      return response.data
    },
    async reviewSection(quoteId: string, sectionCode: string, revision: number, decision: 'approve' | 'reject', reason = '') {
      const response = await client.post<ApiInternalQuoteSection>(`/internal-quotes/${quoteId}/sections/${sectionCode}/review`, {
        revision,
        decision,
        reason,
      })
      return response.data
    },
    async requestSectionNa(quoteId: string, sectionCode: string, revision: number, reason: string) {
      const response = await client.post<ApiInternalQuoteSection>(`/internal-quotes/${quoteId}/sections/${sectionCode}/request-na`, { revision, reason })
      return response.data
    },
    async reopenSection(quoteId: string, sectionCode: string, revision: number, reason: string) {
      const response = await client.post<ApiInternalQuoteSection>(`/internal-quotes/${quoteId}/sections/${sectionCode}/reopen`, { revision, reason })
      return response.data
    },
    async syncReferenceSnapshot(quoteId: string, revision: number, reason: string) {
      const response = await client.post<ApiInternalQuote>(`/internal-quotes/${quoteId}/reference-snapshot/sync`, { revision, reason })
      return response.data
    },
    async recalculateFormula(quoteId: string, revision: number, reason: string) {
      const response = await client.post<ApiInternalQuote>(`/internal-quotes/${quoteId}/formula/recalculate`, { revision, reason })
      return response.data
    },
    async updateReferenceFx(quoteId: string, revision: number, rmbHkd: string, hkdUsd: string) {
      const response = await client.put<ApiInternalQuote>(`/internal-quotes/${quoteId}/reference-snapshot/fx`, {
        revision,
        rmb_hkd: rmbHkd,
        hkd_usd: hkdUsd,
      })
      return response.data
    },
    async previewImport(quoteId: string, importType: ApiInternalQuoteImportPreview['import_type'], file: File, draft?: { revision: number; payload: Record<string, unknown> }, replaceAttachmentId?: string, eduCompanion?: File) {
      const form = new FormData()
      form.append('file', file)
      if (eduCompanion) form.append('edu_companion', eduCompanion)
      if (replaceAttachmentId) form.append('replace_attachment_id', replaceAttachmentId)
      if (draft) {
        form.append('draft_payload', JSON.stringify(draft.payload))
        form.append('draft_revision', String(draft.revision))
      }
      const response = await client.post<ApiInternalQuoteImportPreview>(
        `/internal-quotes/${quoteId}/imports/${importType}/preview`,
        form,
        { headers: { 'Content-Type': 'multipart/form-data' } },
      )
      return response.data
    },
    async paintingSources(quoteId: string) {
      return (await client.get<ApiPaintingSource[]>(`/internal-quotes/${quoteId}/painting-sources`)).data
    },
    async previewPaintingSource(quoteId: string, sourceId: string, revision: number, payload?: Record<string, unknown>, styleRow?: number) {
      return (await client.post<ApiInternalQuoteImportPreview>(`/internal-quotes/${quoteId}/painting-sources/${sourceId}/preview`,
        { revision, draft_payload: payload, style_row: styleRow })).data
    },
    async listTemplates(factoryId: string, signal: AbortSignal) {
      return (await client.get<ApiInternalQuoteTemplate[]>('/internal-quotes/templates', {
        params: { factory_id: factoryId }, signal,
      })).data
    },
    async downloadLibraryTemplate(factoryId: string, type: ApiInternalQuoteTemplate['import_type'] | 'bundle', signal: AbortSignal) {
      const path = type === 'bundle' ? 'bundle' : `${type}/download`
      return (await client.get<Blob>(`/internal-quotes/templates/${path}`, {
        params: { factory_id: factoryId }, responseType: 'blob', timeout: 60_000, signal,
      })).data
    },
    async downloadImportTemplate(quoteId: string, importType: ApiInternalQuoteImportPreview['import_type']) {
      const response = await client.get<Blob>(
        `/internal-quotes/${quoteId}/imports/${importType}/template`,
        { ...(importType === 'painting' ? { params: { series_template: true } } : {}), responseType: 'blob', timeout: 60_000 },
      )
      return response.data
    },
    async confirmImport(
      quoteId: string,
      batchId: string,
      revision: number,
      componentAssignments?: Record<string, string>,
      electronicQuoteTarget?: string,
      paintingAllocations?: PaintingAllocations,
      sewingSheet?: string,
    ) {
      const response = await client.post<ApiInternalQuoteImportConfirm>(`/internal-quotes/${quoteId}/imports/${batchId}/confirm`, {
        revision,
        ...(componentAssignments ? { component_assignments: componentAssignments } : {}),
        ...(sewingSheet ? { sewing_sheet: sewingSheet } : {}),
        ...(paintingAllocations ? { painting_allocations: paintingAllocations } : {}),
        ...(electronicQuoteTarget ? { electronic_quote_target: electronicQuoteTarget } : {}),
      })
      return response.data
    },
    async uploadAttachment(quoteId: string, department: string, file: File) {
      const form = new FormData()
      form.append('department', department)
      form.append('file', file)
      const response = await client.post<ApiInternalQuoteAttachment>(
        `/internal-quotes/${quoteId}/attachments`,
        form,
        { headers: { 'Content-Type': 'multipart/form-data' } },
      )
      return response.data
    },
    async updateReferenceMaterials(
      quoteId: string,
      payload: InternalQuoteReferenceMaterialsUpdateRequest,
    ) {
      const response = await client.put<ApiInternalQuote>(
        `/internal-quotes/${quoteId}/reference-snapshot/materials`,
        payload,
      )
      return response.data
    },
    async uploadComponentImage(quoteId: string, componentId: string, file: File, revision: number) {
      const form = new FormData()
      form.append('file', file)
      form.append('revision', String(revision))
      const response = await client.post<ApiInternalQuoteAttachment>(`/internal-quotes/${quoteId}/components/${encodeURIComponent(componentId)}/image`, form,
        { headers: { 'Content-Type': 'multipart/form-data' } })
      return response.data
    },
    async deleteComponentImage(quoteId: string, componentId: string, revision: number) {
      await client.delete(`/internal-quotes/${quoteId}/components/${encodeURIComponent(componentId)}/image`, { params: { revision } })
    },
    async uploadProductImage(quoteId: string, file: File, revision?: number) {
      const form = new FormData()
      form.append('file', file)
      if (revision !== undefined) form.append('revision', String(revision))
      const response = await client.post<ApiInternalQuoteAttachment>(
        `/internal-quotes/${quoteId}/product-image`,
        form,
        { headers: { 'Content-Type': 'multipart/form-data' } },
      )
      return response.data
    },
    async downloadAttachment(quoteId: string, attachmentId: string) {
      const response = await client.get<Blob>(`/internal-quotes/${quoteId}/attachments/${attachmentId}/download`, { responseType: 'blob' })
      return response.data
    },
    async previewAttachment(quoteId: string, attachmentId: string) {
      const response = await client.get<Blob>(`/internal-quotes/${quoteId}/attachments/${attachmentId}/preview`, { responseType: 'blob' })
      return response.data
    },
    async previewAttachmentContent(quoteId: string, attachmentId: string) {
      const response = await client.get<ApiInternalQuoteAttachmentContentPreview>(`/internal-quotes/${quoteId}/attachments/${attachmentId}/content-preview`)
      return response.data
    },
    async deleteImportAttachment(quoteId: string, attachmentId: string, revision: number) {
      await client.delete(`/internal-quotes/${quoteId}/attachments/${attachmentId}`, {
        params: { revision },
      })
    },
    async deleteSupportingAttachment(quoteId: string, attachmentId: string, revision: number) {
      await client.delete(`/internal-quotes/${quoteId}/attachments/${attachmentId}/supporting`, {
        params: { revision },
      })
    },
    async createExport(quoteId: string) {
      const response = await client.post<ApiInternalQuoteExport>(`/internal-quotes/${quoteId}/exports`)
      return response.data
    },
    async getFreezeOptions(quoteId: string, workingQuoteId?: string) {
      return (await client.get<ApiInternalQuoteFreezeOptions>(`/internal-quotes/${quoteId}/freeze-options`, { params: { working_quote_id: workingQuoteId } })).data
    },
    async setDocumentFrozen(quoteId: string, payload: {
      products: Array<{ quote_id: string; revision: number; family_revision: number }>; frozen: boolean; reason: string
    }) {
      return (await client.post<ApiInternalQuote[]>(`/internal-quotes/${quoteId}/freeze`, payload)).data
    },
    async directIssue(quoteId: string, revision: number, confirmZeroFreight = false) {
      const response = await client.post<ApiInternalQuoteExport>(`/internal-quotes/${quoteId}/direct-issue`, { revision, ...(confirmZeroFreight && { confirm_zero_freight: true }) })
      return response.data
    },
    async exportAlternatives(quoteId: string, versions: QuoteOutputSelection[]) {
      try {
        return (await client.post<Blob>(`/internal-quotes/${quoteId}/alternatives-export`, { versions }, { responseType: 'blob' })).data
      } catch (cause) {
        const data = (cause as { response?: { data?: unknown } })?.response?.data
        if (data instanceof Blob) {
          let detail: unknown
          try { detail = JSON.parse(await data.text()).detail } catch { /* Preserve the transport error. */ }
          if (typeof detail === 'string') throw new Error(detail)
        }
        throw cause
      }
    },
    async exportSeries(quoteId: string, products: QuoteOutputSelection[]) {
      try {
        const response = await client.post<Blob>(`/internal-quotes/${quoteId}/series-export`, { products }, { responseType: 'blob' })
        return response.data
      } catch (cause) {
        const data = (cause as { response?: { data?: unknown } })?.response?.data
        if (data instanceof Blob) {
          let detail: unknown
          try { detail = JSON.parse(await data.text()).detail } catch { /* Retain the original transport error. */ }
          if (typeof detail === 'string') throw new Error(detail)
          if (detail && typeof detail === 'object' && 'message' in detail) throw new Error(String(detail.message))
        }
        throw cause
      }
    },
    async listAlternatives(quoteId: string) {
      return (await client.get<ApiInternalQuoteAlternativeFamily>(`/internal-quotes/${quoteId}/alternatives`)).data
    },
    async createAlternative(quoteId: string, payload: { revision: number; family_revision: number; kind: 'scenario' | 'version'; name: string; change_note: string; copy_departments?: InternalQuoteSectionCode[] }) {
      return (await client.post<ApiInternalQuote>(`/internal-quotes/${quoteId}/alternatives`, payload)).data
    },
    async selectAlternative(quoteId: string, payload: { family_revision: number; selected_quote_id: string; reason: string }) {
      return (await client.patch<ApiInternalQuoteAlternativeFamily>(`/internal-quotes/${quoteId}/alternative-selection`, payload)).data
    },
    async markReported(quoteId: string, revision: number) {
      return (await client.post<ApiInternalQuoteAlternativeFamily>(`/internal-quotes/${quoteId}/reported`, { revision })).data
    },
    async archiveAlternative(quoteId: string, payload: { family_revision: number; reason: string; archived: boolean }) {
      return (await client.post<ApiInternalQuoteAlternativeFamily>(`/internal-quotes/${quoteId}/alternative-archive`, payload)).data
    },
    async downloadExport(quoteId: string, exportId: string) {
      const response = await client.get<Blob>(`/internal-quotes/${quoteId}/exports/${exportId}/download`, { responseType: 'blob' })
      return response.data
    },
    async getAlternativeGroup(quoteId: string) {
      return (await client.get<ApiInternalQuoteAlternativeGroup | null>(`/internal-quotes/${quoteId}/alternative-group`)).data
    },
    async copyAlternativeGroup(quoteId: string, payload: {
      kind: 'scenario' | 'version'; name: string; change_note: string
      products: Array<{ quote_id: string; revision: number; family_revision: number }>
    }) {
      return (await client.post<{ group: ApiInternalQuoteAlternativeGroup; quotes: ApiInternalQuote[] }>(`/internal-quotes/${quoteId}/alternative-groups`, payload)).data
    },
    async getEngineeringExportOptions(quoteId: string) {
      return (await client.get<{ header_revision: number; electronic_revision: number; items: Array<{ id: string; name: string; specification: string; quantity: string | number; supplier: string }> }>(`/internal-quotes/${quoteId}/engineering-data/options`)).data
    },
    async downloadEngineeringWorkbook(quoteId: string, selection?: { header_revision: number; electronic_revision: number; electronic_selection: string[] }) {
      const response = await client.post<Blob>(
        `/internal-quotes/${quoteId}/engineering-data/export`,
        selection,
        { responseType: 'blob' },
      )
      return response.data
    },
    async submitFinal(quoteId: string, revision: number) {
      const response = await client.post<ApiInternalQuoteFinalRelease>(`/internal-quotes/${quoteId}/final-submit`, { revision })
      return response.data
    },
    async withdrawFinal(quoteId: string, revision: number, reason: string) {
      const response = await client.post<ApiInternalQuoteFinalRelease>(`/internal-quotes/${quoteId}/final-withdraw`, { revision, reason })
      return response.data
    },
    async reviewFinal(quoteId: string, revision: number, decision: 'approve' | 'reject', reason = '') {
      const response = await client.post<ApiInternalQuoteFinalRelease>(`/internal-quotes/${quoteId}/final-review`, { revision, decision, reason })
      return response.data
    },
    async listVersionCandidates(quoteId: string) {
      const response = await client.get<ApiInternalQuoteVersionCandidate[]>(`/internal-quotes/${quoteId}/version-candidates`)
      return response.data
    },
    async compareVersion(quoteId: string, baseQuoteId: string) {
      const response = await client.get<ApiInternalQuoteVersionComparison>(`/internal-quotes/${quoteId}/compare/${baseQuoteId}`)
      return response.data
    },
    async syncOptions(quoteId: string) {
      return (await client.get<Array<{ key: string; label: string; department: string }>>(`/internal-quotes/${quoteId}/alternative-sync/options`)).data
    },
    async previewAlternativeSync(quoteId: string, payload: ApiAlternativeSyncRequest) {
      return (await client.post<ApiAlternativeSyncPreview>(`/internal-quotes/${quoteId}/alternative-sync/preview`, payload)).data
    },
    async applyAlternativeSync(quoteId: string, payload: ApiAlternativeSyncRequest) {
      return (await client.post<{ targets: Array<{ quote_id: string; version_label: string; changed: boolean }> }>(`/internal-quotes/${quoteId}/alternative-sync/apply`, payload)).data
    },
  }
}

export const internalQuoteApi = createInternalQuoteApi()
