export interface CustomerOrderIssue {
  severity: 'warning' | 'blocked' | string
  code: string
  field: string
  message: string
  pending_information?: boolean
  can_skip: boolean
  skip_key: string
  skip_label: string
  can_edit?: boolean
  edit_field?: string
  edit_label?: string
  edit_value?: string
  edit_input_type?: 'text' | 'number' | 'date' | string
}

export interface CustomerOrderManualOverride {
  row_id: string
  issue_key: string
  field: string
  value: string
}

export interface CustomerOrderPreviewRow {
  ai_candidates?: { field: string; value: string; source: string; quote: string; text_verified: boolean; message?: string }[]
  id: string
  status: 'valid' | 'warning' | 'blocked'
  status_label: string
  row_role?: 'parent' | 'detail'
  parent_product_no?: string
  received_date: string
  po_no: string
  contract_no: string
  customer_country: string
  customer_name: string
  country: string
  product_no: string
  reference_no?: string
  confirmation_no?: string
  source_line_no?: string
  document_kind?: string
  cancellation_evidence?: string
  caixing_mix_no?: string
  source_unit_price_hkd?: string
  price_factor?: string
  source_product_no?: string
  shipping_item?: string
  source_order_date?: string
  edu_reservation_row?: string
  product_name_zh: string
  product_name_en: string
  product_version?: string
  date_code?: string
  production_no?: string
  order_type?: string
  customer_release_no?: string
  customer_label?: string
  price_basis?: string
  po_price_source?: string
  po_price_values?: Record<string, string> | null
  price_details?: Record<string, string>[]
  price_details_text?: string
  quantity: string
  units_per_carton: string
  carton_count: string
  standard: string
  unit_price_hkd: string
  amount_hkd: string
  factory_unit_price_hkd?: string
  factory_amount_hkd?: string
  unit_price_usd?: string
  amount_usd?: string
  unit_price_cny?: string
  amount_cny?: string
  packaging: string
  line_q: string
  customer_q: string
  requested_ship_date: string
  input_template: string
  target_template: string
  item_sheet_name: string
  source_po_file_name: string
  lineage: Record<string, string>
  issues: CustomerOrderIssue[]
}

export interface WarehouseScheduleSyncResult {
  status: 'SUCCESS' | 'SKIPPED' | 'ERROR'
  message: string
  batch_id?: string
  duplicate?: boolean
  retry_token?: string
}

export interface CustomerOrderImportPreview {
  generation_notice?: {
    mode: 'standard' | 'pending'
    unrecognized_file_count: number
    message: string
  } | null
  ai_recognition?: {
    state: 'complete' | 'partial' | 'unavailable'
    files: number
    completed: number
    snapshot_digest: string
    models: string[]
    documents: { file: string; state: string; message: string; notes: string[] }[]
    unmatched: { file: string; document_kind: string; fields: Record<string, string>; evidence: Record<string, { source: string; quote: string; text_verified: boolean }> }[]
    matched: { file: string; document_kind: string; fields: Record<string, string>; evidence: Record<string, { source: string; quote: string; text_verified: boolean }> }[]
  } | null
  preview_schema_version: string
  customer_code: string
  factory_id: string
  po_file_name: string
  po_file_names: string[]
  po_file_count: number
  schedule_file_name: string
  source_po_sha256: string
  source_po_sha256s: string[]
  source_schedule_sha256: string
  input_template: string
  target_template: string
  output_file_name: string
  duplicate_confirmation_enabled?: boolean
  duplicate_confirmation_authorized?: boolean
  confirmation_count?: number
  preview_fingerprint: string
  summary: {
    total: number
    valid: number
    warning: number
    blocked: number
  }
  rows: CustomerOrderPreviewRow[]
  warnings: string[]
}
export type CustomerOrderCenterSection = 'dashboard' | 'import' | 'preview' | 'ledger' | 'customer-schedule' | 'exceptions' | 'schedule' | 'feedback' | 'jp-intake' | 'materials'
