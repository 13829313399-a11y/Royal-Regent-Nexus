import type { PrintSplitInfo } from './cartonPrintSplits'
import type { MaterialCorrection } from './cartonMaterialCorrection'
import { http } from '@/lib/http'
import { inventorySubmissionError, postCartonInventoryRequest } from './cartonInventoryRequest'
import type { LocationAllocation } from './cartonPositions'
import type { SplitRecord } from './cartonOrderSplits'
import type { CartonSupplierAcceptanceResponse } from './cartonProcurement'
import type { CartonMarkAssetWorkflow, CartonMarkDocumentContentCheckResponse, CartonMarkSharing, CartonMarkAssociationTarget } from './cartonMark'
export interface PortalAttachment { id: string; filename: string; version: number; size: number; sha256: string; created_at: string }
export interface PortalPaper { item_no?: string; process_note?: string; id: string; line_no: number; child_no: string; packaging_type: string; paper_quality: string; specification: string; dimension_unit: string; unit: string; required_quantity: string; received_quantity: string; in_transit_quantity: string; remaining_to_ship: string; accepted: boolean; shipping_blocked_reason?: string; commitment_revision: number; promised_date: string; unit_price?: string; currency?: string }
export interface CancellationNotice { issue_id: string; order_revision: number; issued: boolean; acknowledged: boolean; acknowledged_at: string }
export interface ReplenishmentSource { issue_id: string; document_no: string; responsibility: 'OWN' | 'SUPPLIER'; planned_date: string; lines: PortalPaper[] }
export interface PortalOrder { order_kind?: 'REGULAR' | 'SAMPLE' | 'WORKSHOP_MISC'; order_split?: import('./cartonOrderDivisions').OrderDivisionInfo | null; schedule_split_source?: { source_contract_no: string; current_contract_no: string } | null; print_split?: PrintSplitInfo | null; rush_version?: string; rush?: boolean; rush_reason?: string; rush_at?: string | null; rush_acknowledged?: boolean; rush_ack_at?: string | null; replenishment_sources?: ReplenishmentSource[]; material_corrections?: MaterialCorrection[]; cancellation_notice?: CancellationNotice | null; split_records?: SplitRecord[]; id: string; order_no: string; customer_code?: string; revision?: number; customer_name: string; contract_no: string; customer_po: string; item_no: string; product_name: string; status: string; issue_id: string; document_no: string; order_date: string; planned_date: string; awaiting_issue: boolean; lines: PortalPaper[]; attachments: PortalAttachment[] }
export interface ShipmentLine { rejected_quantity?: string; damaged_quantity?: string; unusable_quantity?: string; receipt_classification?: Pick<ReceiveLine, 'no_order_decision' | 'customer_code' | 'requested_by' | 'sample_purpose' | 'workshop_id'>; closed_source_linkable?: boolean; replenishment_issue_id?: string | null; replenishment_document_no?: string; responsibility?: 'OWN' | 'SUPPLIER'; business_kind?: SupplierDocumentBusinessKind; free_confirmed?: boolean; received_quantity?: string; effective_quantity?: string; remaining_quantity?: string; receivable_quantity?: string; reserved_quantity?: string; closed_quantity?: string; material_correction_pending?: boolean; material_correction_note?: string; original_unmatched_line_id?: string; dimension_unit?: string; id: string; order_line_id: string | null; source_type?: 'FORMAL_ORDER' | 'AD_HOC_REVIEW'; order_no: string; contract_no: string; customer_po: string; item_no: string; customer_name: string; child_no: string; packaging_type: string; paper_quality: string; specification: string; unit: string; quantity: string; unit_price?: string | null; delivery_unit_price?: string | null; currency?: string }
export interface ReceiveLine { close_remaining?: boolean; price_action?: 'MATCH' | 'PENDING' | 'PROPOSE' | 'FREE'; price_reason?: string; zero_price_kind?: 'FREE' | 'PENDING'; shipment_line_id: string; received_quantity: number; damaged_quantity: number; rejected_quantity: number; unusable_quantity: number; unit_price: number; paper_quality: string; specification: string; location_allocations: LocationAllocation[]; difference_reason: string; dimension_unit?: 'cm' | 'in'; no_order_decision?: '' | 'SAMPLE' | 'GIFT' | 'WRONG_DELIVERY' | 'MISC' | 'UNORDERED'; customer_code?: string; sample_purpose?: string; requested_by?: string; workshop_id?: string; unit?: string }
export interface SampleReceipt { receipt_line_id: string; customer_code: string; customer_name: string; contract_no: string; item_no: string; packaging_type: string; paper_quality: string; specification: string; unit: string; quantity: string; linked_order_line_id: string }
export interface PortalShipment { legacy_correction_lines?: ReceiveLine[]; partially_received?: boolean; pending_reason?: string; can_operate?: boolean; requires_receipt_link?: boolean; linked_existing_receipt?: boolean; id: string; delivery_note_no: string; delivery_date: string; status: string; revision: number; created_at: string; confirmed_at: string; source_filename?: string; source_sha256?: string; receipt_id?: string; receipt_status?: string; requires_correction?: boolean; acceptance_history?: { receipt_id?: string; confirmed_at: string; acceptance_date: string | null; status: string; lines: PortalShipment['acceptance_lines'] }[]; sample_receipts?: SampleReceipt[]; acceptance_date: string | null; lines: ShipmentLine[]; acceptance_lines: Pick<ReceiveLine, 'shipment_line_id' | 'received_quantity' | 'damaged_quantity' | 'rejected_quantity' | 'unusable_quantity' | 'difference_reason' | 'no_order_decision'>[] }
export interface PortalWorkspace { factory_id: string; supplier_name: string; orders: PortalOrder[]; shipments: PortalShipment[] }
export interface PendingSupplierShipment { id: string; delivery_note_no: string; delivery_date: string; requires_correction: boolean }
export interface PendingSupplierShipments { factory_id: string; total: number; items: PendingSupplierShipment[] }
export interface DeliverySource { source_kind?: 'REGULAR' | 'SPECIAL'; special_request_id?: string; order_kind?: 'REGULAR' | 'SAMPLE' | 'MISC' }
export interface DeliveryRowSelection extends DeliverySource { source_sheet: string; source_row: number; order_line_id: string; issue_id: string; order_revision: number; free_confirmed?: boolean }
export interface DeliveryCandidate extends DeliverySource { replenishment?: boolean; responsibility?: 'OWN' | 'SUPPLIER'; order_line_id: string; issue_id: string; order_revision: number; order_no: string; customer_po: string; document_no: string; planned_date: string; status: string; required_quantity: string; remaining_to_ship: string; child_no: string; unit: string }
export interface DeliveryImportRow extends DeliverySource { candidates?: DeliveryCandidate[]; order_revision?: number; source_sheet: string; source_row: number; contract_no: string; item_no: string; packaging_type: string; paper_quality: string; specification: string; delivered_quantity: number; unit_price?: number | null; unit_price_provided?: boolean; free_confirmation_required?: boolean; free_confirmed?: boolean; order_no: string; child_no: string; order_line_id: string; issue_id: string; status: 'READY' | 'AD_HOC_REVIEW' | 'BLOCKED'; reason: string }
export interface DeliveryImportGroup {
  manual_delivery_id?: string; factory_id: string; destination: string; delivery_note_no: string; delivery_date: string; ready: boolean; receipt_link_ready?: boolean; existing_receipt_count?: number; issues: string[]; rows: DeliveryImportRow[] }
export type DeliveryRegistrationMode = 'SHIPMENT' | 'EXISTING_RECEIPT'
export interface ShipmentReceiptOption { already_linked?: boolean; id: string; revision: number; status: 'POSTED' | 'REVERSED'; receipt_no: string; delivery_note_no: string; delivery_date: string; acceptance_date: string | null; lines: { order_line_id: string; contract_no: string; item_no: string; packaging_type: string; paper_quality: string; specification: string; received_quantity: string; damaged_quantity: string; rejected_quantity: string; unusable_quantity: string; effective_quantity: string; unit: string; unit_price: string; currency: string }[] }
export interface DeliveryImportPreview { filename: string; sha256: string; row_count: number; groups: DeliveryImportGroup[] }
export interface SupplierMarkTemplate { id: string; customer_name: string; po: string; item: string; contract_number: string; version: number; check_status: string; manual_released: boolean; excel_file_name: string; pdf_file_name: string; created_at: string }
export type SupplierDocumentBusinessKind = 'REGULAR' | 'SAMPLE' | 'MISC' | 'UNKNOWN'
export interface SupplierDocumentOrder { order_kind?: SupplierDocumentBusinessKind; order_no: string; customer_name: string; contract_no: string; customer_po: string; item_no: string; product_name: string; order_date: string; planned_date: string; note?: string }
export interface SupplierDocumentLine { process_note?: string; rejected_quantity?: string; effective_quantity?: string; order_kind?: SupplierDocumentBusinessKind; order_no: string; child_no: string; contract_no?: string; item_no?: string; customer_name?: string; source_document_no?: string; packaging_type: string; paper_quality: string; specification: string; unit: string; quantity: string; before_quantity?: string; change_quantity?: string; received_quantity?: string }
export interface SupplierDocument {
  id: string
  kind: 'PURCHASE' | 'DELIVERY'
  factory_id: string
  document_no: string
  document_type: string
  date: string
  created_at: string
  status: string
  replenishment: boolean
  is_cancellation?: boolean
  supplier_acceptance?: Omit<CartonSupplierAcceptanceResponse, 'status' | 'issue_id' | 'document_no' | 'accepted_at'> & { status: string }
  export_count: number
  order_import_export_count?: number
  order_import_last_export_at?: string | null
  is_batch?: boolean
  source_documents?: { id: string; document_no: string; order_no: string }[]
  unmatched_line_count?: number
  source_filename?: string
  source_sha256?: string
  orders: SupplierDocumentOrder[]
  lines: SupplierDocumentLine[]
}
export interface SupplierActivity { id: string; created_at: string; action: string; reference_no: string; actor_name: string; factory_id: string }
export interface SupplierMarkAsset extends CartonMarkSharing {
  can_classify?: boolean
  binding_status?: 'BOUND' | 'NO_ORDER' | 'UNBOUND' | 'AMBIGUOUS'
  workflow?: CartonMarkAssetWorkflow
  photo_group_id?: string | null
  revision: number
  id: string; file_name: string; kind: 'pdf' | 'excel' | 'image' | 'text'; size_bytes: number; contract_number: string; created_at: string
  orders: { id: string; issue_id: string; document_no?: string; customer_name: string; contract_no: string; customer_po: string; item_no: string }[]
}
export interface SupplierMarkCheck extends SupplierMarkTemplate {
  factory_id: string; order_id: string; issue_id: string; excel_asset_id: string; qc_ready: boolean
  check_result: CartonMarkDocumentContentCheckResponse
}
export interface SupplierMarkCheckRequest {
  factory_id: string; order_id: string; issue_id: string; excel_asset_id: string; expected_revision: number
  print_pdf?: File
  pdf_asset_id?: string
  expected_pdf_revision?: number
}
export interface SupplierMarkUploadResult { file_name: string; status: 'created' | 'duplicate' | 'failed'; message: string; asset: SupplierMarkAsset | null }
export interface MarkLayoutRegion { x: number; y: number; width: number; height: number }
export interface MarkLayoutConfig {
  frame_style?: 'plain' | 'original_red'
  series?: 'standard' | 'zuru'
  mode: 'front_side' | 'front_only' | 'separate_pages'; paper: 'A4' | 'A3'; font: 'Helvetica' | 'Courier' | 'ArialNarrow' | 'ArialNarrowBold'; font_size: number
  front_percent: number; front_copies: number; side_copies: number; barcode: 'Code128' | 'ITF14' | 'none'
  side_address: string; instructions: string; reference_page: number; logo_region: MarkLayoutRegion | null; stamp_region: MarkLayoutRegion | null
  field_cells: Partial<Record<'item' | 'vendor' | 'product' | 'content' | 'gtin' | 'vendor_item' | 'dimensions' | 'gross_weight', string>>
  front_artwork_region?: MarkLayoutRegion | null; side_artwork_region?: MarkLayoutRegion | null; origin_artwork_region?: MarkLayoutRegion | null
}
export type MarkPdfSupplements = Partial<Record<'quantity' | 'carton_total' | 'dimensions' | 'gross_weight' | 'net_weight', string>>
export interface SupplierMarkLayout { id: string; factory_id: string; customer_name: string; name: string; version: number; reference_name: string; created_at: string; config: MarkLayoutConfig }
export interface MarkLayoutPreview { preview_data_url: string; page_width_mm: number; page_height_mm: number; page_count: number; suggested_side_address: string }
export interface SupplierMarkPdfResult { asset: SupplierMarkAsset; page_count: number; warnings: string[]; layout_id: string; layout_name: string; layout_version: number }
export interface MarkPdfAiStatus { available: boolean; customer_template_available?: boolean; template_id: string; name: string; model: string; message: string }
export interface MarkPdfDraftResult { blob: Blob; page_count: number; warnings: string[]; file_name: string }
export interface MarkConfirmedTemplate { id: string; name: string; version: number; reference_sha256: string }
export interface MarkDraftSource { factory_id?: string; excel?: File; excel_asset_id?: string; expected_revision?: number; worksheets?: string[]; ai_consent?: boolean; image_consent?: boolean; customer_template_id?: string }
export interface MarkSourceInspection { worksheets: { name: string; cells: number; chars: number }[]; selected: string[]; confirmed_template?: MarkConfirmedTemplate }
export interface MarkReadField { id: string; label: string; value: string; sources: string[]; locked: boolean; placeholder: boolean }
export interface MarkReadResult {
  mode?: 'ai' | 'native_layout' | 'needs_mapping' | 'confirmed_template'
  confirmed_template?: MarkConfirmedTemplate | null
  customer_template?: MarkConfirmedTemplate | null
  order_changes?: { record: number; face: 'front' | 'side'; summary: string; note_ids: string[] }[]
  logo_available?: boolean
  payload: string; signature: string; source_cells: number; paper: 'A3' | 'A4'; orientation: 'portrait' | 'landscape'; warnings: string[]
  records: { title?: string; panels: { face: 'front' | 'side'; copies: number; logo?: boolean; symbols?: string[]; fields: MarkReadField[]; barcodes: { value: string; kind: string; width_mm: number; height_mm: number; frame: string }[] }[] }[]
  notes: { id: string; location: string; text: string; status: string }[]
  images: { id: string; location: string; preview: string; text: string; status: string }[]
  unselected_cells: { id: string; location: string; text: string; printable: boolean }[]
  issues?: { kind: string; message: string; field_ids: string[]; sources: string[] }[]
}
export interface MarkReviewAddition { record: number; face: 'front' | 'side'; label?: string; value?: string; source_id?: string; as_barcode?: boolean }
export interface MarkGraphicSelection { record: number; face: 'front' | 'side'; logo: boolean; symbols: string[] }
export interface MarkReviewEdits { edits: Record<string, string>; reviewed_notes: string[]; paper: 'A3' | 'A4'; orientation: 'portrait' | 'landscape'; additions?: MarkReviewAddition[]; omissions?: string[]; graphics?: MarkGraphicSelection[]; include_sources?: boolean; ignored_changes?: number[] }
export type SupplierMarkUploadOrder = SupplierMarkAsset['orders'][number] & { document_no: string; order_date: string }
const base = '/carton-supplier'
export const cartonSupplierPortalApi = {
  async memberships() { return (await http.get<{ factory_id: string; supplier_name: string }[]>(base + '/memberships')).data },
  async workspace(factory_id: string, internal = false, responsibilityScope: 'OWN' | 'ALL' = 'OWN', signal?: AbortSignal) { return (await http.get<PortalWorkspace>(base + (internal ? '/internal' : '') + '/workspace', { params: { factory_id, ...(internal ? { responsibility_scope: responsibilityScope } : {}) }, signal })).data },
  async pendingShipments(factory_id: string, limit = 3) { return (await http.get<PendingSupplierShipments>(base + '/internal/shipments/pending', { params: { factory_id, limit } })).data },
  async documents(factory_id: string) { return (await http.get<SupplierDocument[]>(base + '/documents', { params: { factory_id } })).data },
  async activity(factory_id: string) { return (await http.get<SupplierActivity[]>(base + '/activity', { params: { factory_id } })).data },
  async activityPage(filters: Record<string, string | number>) { return (await http.get<{ items: SupplierActivity[]; total: number; limit: number; offset: number }>(base + '/activity-page', { params: filters })).data },
  async exportDocuments(documents: Pick<SupplierDocument, 'factory_id' | 'kind' | 'id'>[]) {
    const selections = documents.map(({ factory_id, kind, id }) => ({ factory_id, kind, id }))
    const { data } = await http.post<Blob>(base + '/documents/export.xlsx', { documents: selections }, { responseType: 'blob' })
    const url = URL.createObjectURL(data)
    const a = document.createElement('a')
    a.href = url
    a.download = '供应商单据.xlsx'
    a.click()
    URL.revokeObjectURL(url)
  },
  async exportOrderImport(documents: Pick<SupplierDocument, 'factory_id' | 'kind' | 'id'>[], acknowledgeUnaccepted = false) {
    const selections = documents.map(({ factory_id, kind, id }) => ({ factory_id, kind, id }))
    const { data } = await http.post<Blob>(base + '/documents/order-import.xlsx', { documents: selections, acknowledge_unaccepted: acknowledgeUnaccepted }, { responseType: 'blob' })
    const url = URL.createObjectURL(data)
    const a = document.createElement('a')
    a.href = url
    a.download = '东康订单导入模板.xlsx'
    a.click()
    URL.revokeObjectURL(url)
  },
  async markTemplates(factory_id: string) { return (await http.get<SupplierMarkTemplate[]>(base + '/carton-mark/templates', { params: { factory_id } })).data },
  async markAssets(factory_id: string, signal?: AbortSignal) { return (await http.get<SupplierMarkAsset[]>(base + '/carton-mark/assets', { params: { factory_id }, signal })).data },
  async classifyMarkAsset(factory_id: string, asset: { id: string; revision: number }, status: 'DRAFT' | 'PENDING', request_id: string, signal?: AbortSignal) {
    const { data } = await http.put<SupplierMarkAsset>(`${base}/carton-mark/assets/${encodeURIComponent(asset.id)}/classification`, { revision: asset.revision, status, request_id }, { params: { factory_id }, signal })
    if (data.id !== asset.id) throw new Error('状态保存结果与当前文件不一致，请原样重试核实。')
    return data
  },
  async markUploadOrders(factory_id: string, signal?: AbortSignal) { return (await http.get<SupplierMarkUploadOrder[]>(base + '/carton-mark/upload-orders', { params: { factory_id }, signal })).data },
  async markUploadResult(factoryId: string, requestId: string, signal?: AbortSignal) {
    return (await http.get<SupplierMarkUploadResult[]>(base + '/carton-mark/assets/uploads/' + encodeURIComponent(requestId), {
      params: { factory_id: factoryId }, timeout: 4000, signal,
    })).data
  },
  async uploadMarkAssets(factory_id: string, files: File[], order?: SupplierMarkAsset['orders'][number], signal?: AbortSignal, sharedUnbound = false, association?: { request_id: string; targets: CartonMarkAssociationTarget[] }) {
    const body = new FormData(); body.append('factory_id', factory_id)
    if (sharedUnbound) body.append('shared_unbound', 'true')
    if (association) { body.append('request_id', association.request_id); body.append('targets_json', JSON.stringify(association.targets)) }
    if (order) { body.append('order_id', order.id); body.append('issue_id', order.issue_id) }
    for (const file of files) body.append('files', file)
    return (await http.post<SupplierMarkUploadResult[]>(base + '/carton-mark/assets/upload', body, { headers: { 'Content-Type': 'multipart/form-data' }, signal, timeout: 300000 })).data
  },
  async markChecks(factory_id: string, signal?: AbortSignal) { return (await http.get<SupplierMarkCheck[]>(base + '/carton-mark/checks', { params: { factory_id }, signal })).data },
  async markLayouts(factory_id: string, order: SupplierMarkAsset['orders'][number], signal?: AbortSignal) {
    return (await http.get<SupplierMarkLayout[]>(base + '/carton-mark/layouts', { params: { factory_id, order_id: order.id, issue_id: order.issue_id }, signal })).data
  },
  async previewLayoutReference(factory_id: string, order: SupplierMarkAsset['orders'][number], file: File, page: number, signal?: AbortSignal) {
    const body = new FormData()
    body.append('factory_id', factory_id); body.append('order_id', order.id); body.append('issue_id', order.issue_id)
    body.append('reference_pdf', file); body.append('page', String(page))
    return (await http.post<MarkLayoutPreview>(base + '/carton-mark/layout-reference-preview', body, { headers: { 'Content-Type': 'multipart/form-data' }, signal, timeout: 120000 })).data
  },
  async previewSavedLayout(factory_id: string, order: SupplierMarkAsset['orders'][number], layout: SupplierMarkLayout, signal?: AbortSignal) {
    return (await http.get<MarkLayoutPreview>(`${base}/carton-mark/layouts/${encodeURIComponent(layout.id)}/preview`, { params: { factory_id, order_id: order.id, issue_id: order.issue_id }, signal })).data
  },
  async saveMarkLayout(factory_id: string, order: SupplierMarkAsset['orders'][number], name: string, config: MarkLayoutConfig, current: SupplierMarkLayout | null, file: File | null, signal?: AbortSignal) {
    const body = new FormData()
    body.append('factory_id', factory_id); body.append('order_id', order.id); body.append('issue_id', order.issue_id)
    body.append('name', name); body.append('config', JSON.stringify(config)); body.append('expected_version', String(current?.version ?? 0))
    if (current) body.append('base_template_id', current.id)
    if (file) body.append('reference_pdf', file)
    return (await http.post<SupplierMarkLayout>(base + '/carton-mark/layouts', body, { headers: { 'Content-Type': 'multipart/form-data' }, signal, timeout: 120000 })).data
  },
  async markPdfAiStatus(factory_id: string, order: Pick<SupplierMarkAsset['orders'][number], 'id' | 'issue_id'>, signal?: AbortSignal) {
    return (await http.get<MarkPdfAiStatus>(base + '/carton-mark/pdf-ai-status', { params: { factory_id, order_id: order.id, issue_id: order.issue_id }, signal })).data
  },
  async markPdfDraftStatus(factory_id = '', signal?: AbortSignal) {
    return (await http.get<MarkPdfAiStatus>(base + '/carton-mark/pdf-draft-status', { params: { factory_id }, signal })).data
  },
  async readMarkPdfDraft(request: MarkDraftSource, signal?: AbortSignal): Promise<MarkReadResult> {
    const body = new FormData()
    for (const key of ['factory_id', 'excel_asset_id', 'expected_revision'] as const) if (request[key] !== undefined) body.append(key, String(request[key]))
    if (request.excel) body.append('excel', request.excel)
    body.append('ai_consent', String(request.ai_consent ?? true))
    body.append('image_consent', String(request.image_consent ?? false))
    if (request.customer_template_id) body.append('customer_template_id', request.customer_template_id)
    body.append('worksheets_json', JSON.stringify(request.worksheets ?? []))
    return (await http.post<MarkReadResult>(base + '/carton-mark/read-pdf-draft', body, { headers: { 'Content-Type': 'multipart/form-data' }, signal, timeout: 360000 })).data
  },
  async inspectMarkPdfDraft(request: MarkDraftSource, signal?: AbortSignal): Promise<MarkSourceInspection> {
    const body = new FormData()
    for (const key of ['factory_id', 'excel_asset_id', 'expected_revision'] as const) if (request[key] !== undefined) body.append(key, String(request[key]))
    if (request.excel) body.append('excel', request.excel)
    return (await http.post<MarkSourceInspection>(base + '/carton-mark/inspect-pdf-draft', body, { headers: { 'Content-Type': 'multipart/form-data' }, signal, timeout: 120000 })).data
  },
  async renderReviewedMarkDraft(request: MarkDraftSource, review: MarkReadResult, edits: MarkReviewEdits, signal?: AbortSignal): Promise<MarkPdfDraftResult> {
    const body = new FormData()
    for (const key of ['factory_id', 'excel_asset_id', 'expected_revision'] as const) if (request[key] !== undefined) body.append(key, String(request[key]))
    if (request.excel) body.append('excel', request.excel)
    body.append('review_payload', review.payload); body.append('review_signature', review.signature)
    body.append('edits_json', JSON.stringify(edits.edits)); body.append('reviewed_notes_json', JSON.stringify(edits.reviewed_notes))
    body.append('include_sources', String(edits.include_sources ?? true))
    body.append('additions_json', JSON.stringify(edits.additions ?? [])); body.append('omissions_json', JSON.stringify(edits.omissions ?? []))
    body.append('graphics_json', JSON.stringify(edits.graphics ?? []))
    body.append('ignored_changes_json', JSON.stringify(edits.ignored_changes ?? []))
    body.append('paper', edits.paper); body.append('orientation', edits.orientation)
    try {
      const response = await http.post<Blob>(base + '/carton-mark/render-reviewed-draft', body, { headers: { 'Content-Type': 'multipart/form-data' }, signal, responseType: 'blob', timeout: 180000 })
      return { blob: response.data, page_count: Number(response.headers['x-carton-pdf-pages'] ?? 1), warnings: JSON.parse(decodeURIComponent(String(response.headers['x-carton-pdf-warnings'] ?? '%5B%5D'))) as string[], file_name: '箱唛_审阅稿.pdf' }
    } catch (cause) {
      const response = (cause as { response?: { data: unknown } })?.response
      if (response?.data instanceof Blob) { try { response.data = JSON.parse(await response.data.text()) } catch { /* Retain transport error. */ } }
      throw cause
    }
  },
  async generateMarkPdfDraft(request: { factory_id?: string; excel?: File; excel_asset_id?: string; expected_revision?: number; engine: 'excel_original' | 'deepseek_zumiez'; ai_consent?: boolean; supplements?: MarkPdfSupplements }, signal?: AbortSignal): Promise<MarkPdfDraftResult> {
    const body = new FormData()
    for (const key of ['factory_id', 'excel_asset_id', 'expected_revision', 'engine', 'ai_consent'] as const) {
      if (request[key] !== undefined) body.append(key, String(request[key]))
    }
    if (request.excel) body.append('excel', request.excel)
    body.append('supplements_json', JSON.stringify(request.supplements ?? {}))
    try {
      const response = await http.post<Blob>(base + '/carton-mark/generate-pdf-draft', body, {
        headers: { 'Content-Type': 'multipart/form-data' }, signal, responseType: 'blob', timeout: 360000,
      })
      const name = request.excel?.name ?? '箱唛'
      return { blob: response.data, page_count: Number(response.headers['x-carton-pdf-pages'] ?? 1),
        warnings: JSON.parse(decodeURIComponent(String(response.headers['x-carton-pdf-warnings'] ?? '%5B%5D'))) as string[],
        file_name: name.replace(/\.(xls|xlsx)$/i, '') + '_审阅稿.pdf' }
    } catch (cause) {
      const response = (cause as { response?: { data: unknown } })?.response
      if (response?.data instanceof Blob) {
        try { response.data = JSON.parse(await response.data.text()) } catch { /* Keep the original HTTP error. */ }
      }
      throw cause
    }
  },
  async generateMarkPdf(request: { factory_id: string; order_id: string; issue_id: string; excel_asset_id: string; expected_revision: number; layout_id: string; engine?: 'customer_layout' | 'deepseek_zumiez'; ai_consent?: boolean; supplements?: MarkPdfSupplements; source_item?: string }, signal?: AbortSignal) {
    return (await http.post<SupplierMarkPdfResult>(base + '/carton-mark/generate-pdf', request, { signal, timeout: 360000 })).data
  },
  async createMarkCheck(request: SupplierMarkCheckRequest) {
    const body = new FormData()
    for (const key of ['factory_id', 'order_id', 'issue_id', 'excel_asset_id', 'expected_revision'] as const) body.append(key, String(request[key]))
    if (request.print_pdf) body.append('print_pdf', request.print_pdf)
    if (request.pdf_asset_id) { body.append('pdf_asset_id', request.pdf_asset_id); body.append('expected_pdf_revision', String(request.expected_pdf_revision)) }
    return (await http.post<SupplierMarkCheck>(base + '/carton-mark/checks', body, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 300000 })).data
  },
  previewMarkCheckUrl(id: string, factory_id: string) { return http.getUri({ url: `${base}/carton-mark/checks/${encodeURIComponent(id)}/documents/print_pdf`, params: { factory_id, preview: true } }) },
  async downloadMarkCheck(id: string, kind: 'source_excel' | 'print_pdf', factory_id: string, signal?: AbortSignal) { return (await http.get<Blob>(`${base}/carton-mark/checks/${encodeURIComponent(id)}/documents/${kind}`, { params: { factory_id }, responseType: 'blob', signal })).data },
  previewMarkAssetUrl(id: string, factory_id: string) { return http.getUri({ url: `${base}/carton-mark/assets/${encodeURIComponent(id)}/document`, params: { factory_id, preview: true } }) },
  async downloadMarkAsset(id: string, factory_id: string, signal?: AbortSignal) { return (await http.get<Blob>(`${base}/carton-mark/assets/${encodeURIComponent(id)}/document`, { params: { factory_id }, responseType: 'blob', signal })).data },
  previewMarkPdfUrl(template_id: string, factory_id: string) { return http.getUri({ url: `${base}/carton-mark/templates/${encodeURIComponent(template_id)}/documents/print_pdf`, params: { factory_id, preview: true } }) },
  async downloadMarkDocument(template_id: string, kind: 'source_excel' | 'print_pdf', factory_id: string, filename: string) { const { data } = await http.get<Blob>(`${base}/carton-mark/templates/${template_id}/documents/${kind}`, { params: { factory_id }, responseType: 'blob' }); const url = URL.createObjectURL(data); const a = document.createElement('a'); a.href = url; a.download = filename; a.click(); URL.revokeObjectURL(url) },
  async acknowledgeCancellation(order: PortalOrder, factory_id: string) {
    return (await http.post<PortalOrder>(`${base}/orders/${encodeURIComponent(order.id)}/cancellation-ack`, { factory_id, issue_id: order.cancellation_notice?.issue_id, expected_order_revision: order.cancellation_notice?.order_revision })).data
  },
  async acknowledgeRush(order: PortalOrder, factory_id: string) {
    return (await http.post<PortalOrder>(`${base}/orders/${encodeURIComponent(order.id)}/rush-ack`, { factory_id, expected_rush_version: order.rush_version })).data
  },
  async accept(line: PortalPaper, order: PortalOrder, factory_id: string, promised_date: string) { return (await http.put<PortalOrder>(`${base}/papers/${line.id}/commitment`, { factory_id, issue_id: order.issue_id, expected_revision: line.commitment_revision, promised_date })).data },
  async acceptBatch(factory_id: string, lines: { order_line_id: string; issue_id: string; expected_revision: number; promised_date: string }[]) {
    return (await http.put<{ order_ids: string[] }>(base + '/commitments/batch', { factory_id, lines })).data
  },
  ship(payload: { factory_id: string; delivery_note_no: string; delivery_date: string; lines: { order_line_id: string; issue_id: string; quantity: number }[] }) { return postCartonInventoryRequest<PortalShipment>(base + '/shipments', payload) },
  async previewDeliveryImport(file: File, rowSelections: DeliveryRowSelection[] = []) {
    const form = new FormData(); form.append('file', file); if (rowSelections.length) form.append('row_selections', JSON.stringify(rowSelections))
    return (await http.post<DeliveryImportPreview>(base + '/shipments/import-preview', form, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 120000 })).data
  },
  async confirmDeliveryImport(file: File, preview: DeliveryImportPreview, selections: { factory_id: string; delivery_note_no: string; registration_mode?: DeliveryRegistrationMode }[], rowSelections: DeliveryRowSelection[] = []) {
    const form = new FormData(); form.append('file', file); form.append('sha256', preview.sha256)
    form.append('selections', JSON.stringify(selections))
    const noteKeys = new Set(selections.map(item => `${item.factory_id}:${item.delivery_note_no}`))
    const frozenRows = preview.groups.filter(group => noteKeys.has(`${group.factory_id}:${group.delivery_note_no}`)).flatMap(group => group.rows.filter(row => row.order_line_id && row.issue_id && row.order_revision).map(row => ({ source_sheet: row.source_sheet, source_row: row.source_row, order_line_id: row.order_line_id, issue_id: row.issue_id, order_revision: row.order_revision! })))
    const frozenByRow = new Map(frozenRows.map(row => [`${row.source_sheet}:${row.source_row}`, row]))
    for (const row of rowSelections) if (frozenByRow.has(`${row.source_sheet}:${row.source_row}`)) frozenByRow.set(`${row.source_sheet}:${row.source_row}`, row)
    if (frozenByRow.size) form.append('row_selections', JSON.stringify([...frozenByRow.values()]))
    try {
      return (await http.post<{ shipments: PortalShipment[] }>(base + '/shipments/import-confirm', form, { headers: { 'Content-Type': 'multipart/form-data' } })).data
    } catch (error) {
      throw inventorySubmissionError(error)
    }
  },
  async receiptOptions(factory_id: string, id: string) {
    return (await http.get<ShipmentReceiptOption[]>(`${base}/internal/shipments/${encodeURIComponent(id)}/receipt-options`, { params: { factory_id } })).data
  },
  linkReceipt(id: string, payload: { factory_id: string; expected_revision: number; receipt_id: string; expected_receipt_revision: number; reason: string }) {
    return postCartonInventoryRequest<PortalShipment>(`${base}/internal/shipments/${encodeURIComponent(id)}/link-receipt`, payload)
  },
  changeNonArrival(id: string, action: 'defer' | 'reopen', payload: { factory_id: string; expected_revision: number; reason: string }) {
    return postCartonInventoryRequest<PortalShipment>(`${base}/internal/shipments/${encodeURIComponent(id)}/${action}`, payload)
  },
  receive(id: string, payload: { remaining_action?: 'WAIT' | 'CLOSE'; new_delivery_confirmation?: boolean; correction_reason?: string; split_confirmation?: string; factory_id: string; expected_revision: number; acceptance_date: string; lines: ReceiveLine[] }) { return postCartonInventoryRequest<PortalShipment>(`${base}/internal/shipments/${id}/receive`, payload) },
  async linkShipmentLine(id: string, lineId: string, payload: { factory_id: string; customer_code: string; order_line_id: string; expected_revision: number; expected_order_revision: number; reason: string }) {
    return (await http.post<PortalShipment>(`${base}/internal/shipments/${encodeURIComponent(id)}/lines/${encodeURIComponent(lineId)}/link-order`, payload)).data
  },
  async linkSampleReceipt(receiptLineId: string, payload: { factory_id: string; order_line_id: string; expected_order_revision: number; reason: string }) {
    return (await http.post<{ receipt_line_id: string; order_line_id: string; order_no: string; quantity: string }>(`${base}/internal/receipt-lines/${encodeURIComponent(receiptLineId)}/link-order`, payload)).data
  },
  async upload(order_id: string, factory_id: string, file: File) { const form = new FormData(); form.append('factory_id', factory_id); form.append('file', file); return (await http.post<PortalAttachment>(`${base}/internal/orders/${order_id}/attachments`, form)).data },
  async download(id: string, factory_id: string, filename: string, internal = false) { const { data } = await http.get<Blob>(`${base}${internal ? '/internal' : ''}/attachments/${id}`, { params: { factory_id }, responseType: 'blob' }); const url = URL.createObjectURL(data); const a = document.createElement('a'); a.href = url; a.download = filename; a.click(); URL.revokeObjectURL(url) },
}
