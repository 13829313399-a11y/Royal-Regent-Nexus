import { http } from '@/lib/http'
export type FeeAction =
  | 'QUOTE'
  | 'VOID_QUOTE'
  | 'DAMAGE_REPORT'
  | 'DAMAGE_REVIEW'
  | 'PRICE'
  | 'CONFIRM'
  | 'UNCONFIRM'
  | 'DEDUCTION'
  | 'VOID_DEDUCTION'
  | 'FREE_REWORK'
  | 'CHECK'
  | 'DISPUTE'
  | 'RESOLVE_DISPUTE'
  | 'STATEMENT_CHECK'
  | 'STATEMENT_CONFIRM'
  | 'STATEMENT_REVOKE'
export interface SupplierImport {
  filename: string
  token: string
  content_base64: string
}
export interface SupplierPreviewRow {
  row?: number
  id?: string
  factory?: string
  processor_code?: string
  task_no: string
  source_no: string
  source_line: string
  business_date: string
  supplier_amount?: string | null
  system_amount?: string | null
  status: string
  reason: string
}
export interface SupplierPreview {
  filename: string
  sheet: string
  sha256: string
  source_no: string
  supplier_total: string
  detail_total: string
  total_ok: boolean
  rows: SupplierPreviewRow[]
  missing: SupplierPreviewRow[]
  unresolved_count: number
  unresolved_total: string
  can_save: boolean
  revision: number
  token: string
}
export type DamageOutcome = 'DIRECT_PAYMENT' | 'REPLACEMENT' | 'WAIVED' | 'CANCELLED'
export interface SemiDamage {
  id: string
  task_id: string
  task_no: string
  processor_id: string
  processor: string
  source_no: string
  reason: string
  business_date: string
  updated: string
  actor_name: string
  item_code: string
  item_name: string
  repair_id?: string
  repair_no?: string
  own_report?: boolean
  status: DamageOutcome | 'PENDING' | 'DEDUCTION'
  decision?: {
    id: string
    business_date: string
    actor_name: string
    source_no: string
    reason: string
    amount?: string | null
  }
}
export interface FeeCommand {
  damage_outcome?: DamageOutcome
  repair_id?: string
  factory_id: 'huakang-c'
  request_id: string
  expected_revision: number
  action: FeeAction
  business_date: string
  processor_id?: string
  item_code?: string
  process_state?: string
  unit?: string
  purpose?: string
  deduction_disposition?: 'AGREED_UNCOLLECTED' | 'CASH_RECEIVED' | 'UNKNOWN'
  task_id?: string
  target_id?: string
  source_no?: string
  amount?: string
  free?: boolean
  unsettled_unpaid?: boolean
  date_from?: string
  date_to?: string
  supplier_total?: string
  statement_lines?: { id: string; supplier_amount: string | null; disputed: boolean; reason: string; agreed_amount?: string }[]
  reason: string
  supplier_import?: SupplierImport
}
export interface FeeLine {
  rework_send_id?: string
  anchor_kind?: 'TASK' | 'REWORK_SEND'
  id: string
  statement_check_id?: string
  statement_confirm_id?: string
  fee_total_basis?: boolean
  task_id: string
  task_no: string
  processor_id: string
  processor: string
  source_no: string
  source_line: string
  item_code: string
  item_name: string
  unit: string
  applied_credit?: boolean
  application_date?: string
  carry_credit?: boolean
  deduction_disposition?: string
  quantity: string
  billable_quantity?: string
  inventory_value?: string | null
  supplier_amount?: string | null
  supplier_difference?: string | null
  disputed?: boolean
  dispute_reason?: string
  held_excess?: string
  agreed_amount?: string
  business_date: string
  pricing_basis?: string
  quality_status?: string
  kind: 'OPENING_FEE' | 'NORMAL' | 'REWORK' | 'DEDUCTION' | 'REVERSAL' | 'DEDUCTION_REVERSAL'
  rate: string | null
  amount: string | null
  free: boolean
  quote_id: string
  price_basis: string
  price_date: string
  latest_fee_date?: string
  price_scope?: { count: number; first: string; latest: string }
  confirmed: boolean
  reversed: boolean
}
export interface FeeStatement {
  statement_version?: number
  replaced_by?: string
  replaces_statement_id?: string
  supplier_import?: SupplierPreview
  id: string
  source_no: string
  processor_id: string
  date_from: string
  date_to: string
  supplier_total: string
  status: 'CHECKED' | 'CONFIRMED' | 'REVOKED'
  confirmation_id: string
  confirmed_amount: string
  partial_scope?: boolean
  scope_count?: number
  scope_confirmed_amount?: string
  lines: {
    id: string
    business_date?: string
    task_no: string
    source_no: string
    source_line: string
    amount: string | null
    supplier_amount: string | null
    agreed_amount?: string
    held_excess?: string
    resolved_excess?: string
    status: string
    reason: string
  }[]
}
export interface FeeReport {
  incidents?: SemiDamage[]
  locked_through?: string
  revision: number
  month?: string
  archive_version?: string
  archive_current?: boolean
  archive_status?: 'ARCHIVED' | 'LEGACY_NO_SNAPSHOT'
  rows: FeeLine[]
  pending_count: number
  known_signed_amount: string
  confirmed_payable: string
  processing_amount?: string
  deduction_amount?: string
  disputed_amount?: string
  excess_disputed_amount?: string
  remaining_unconfirmed?: string
  undisputed_unconfirmed?: string
  statements?: FeeStatement[]
  quotes: {
    id: string
    referenced?: boolean
    locked?: boolean
    voided?: boolean
    void_reason?: string
    void_actor?: string
    void_day?: string
    processor_id: string
    processor: string
    effective_date: string
    item_code: string
    process_state: string
    unit: string
    purpose: string
    amount: string
    free: boolean
    reason: string
  }[]
  tasks: {
    id: string
    business_date?: string
    kind?: 'TASK' | 'REWORK_SEND'
    source_no: string
    source_line?: string
    processor_id?: string
    processor: string
    item_code: string
    unit: string
    reversed: boolean
  }[]
  permissions: { read: boolean; maintain: boolean; confirm: boolean; compare?: boolean }
  events: {
    id: string
    kind: string
    business_date: string
    actor_name: string
    occurred_at: string
    evidence: Record<string, unknown>
  }[]
}
export interface TaskPriceRequest {
  business_date: string
  processor_id: string
  item_code: string
  process_state: string
  unit: string
  purpose: string
  quantity: string
}

export interface TaskPrice {
  purposes: string[]
  rate: string | null
  free: boolean
  total: string | null
}

const base = '/warehouse-operations/semi/fees'
export const semiFeesApi = {
  async taskPrice(query: TaskPriceRequest, signal: AbortSignal) {
    return (await http.post<TaskPrice>(base + '/task-estimate', { ...query, factory_id: 'huakang-c' }, { signal })).data
  },
  async quotes(processor_id: string) {
    const response = await http.get<Pick<FeeReport, 'revision' | 'quotes' | 'locked_through'>>(base + '/quotes', {
      params: { factory_id: 'huakang-c', processor_id },
    })
    return response.data
  },
  async view(
    q: {
      processor_id: string
      date_from: string
      date_to: string
      month?: string
      archive_version?: string
      task_id?: string
    },
    compare = false,
  ) {
    return (await http.get<FeeReport>(base + (compare ? '/check' : ''), { params: { factory_id: 'huakang-c', ...q } }))
      .data
  },
  async supplierTemplate() {
    return (
      await http.get<Blob>(base + '/supplier-template', { params: { factory_id: 'huakang-c' }, responseType: 'blob' })
    ).data
  },
  async supplierOriginal(statement_id: string) {
    return (
      await http.get<Blob>(base + '/supplier-original', {
        params: { factory_id: 'huakang-c', statement_id },
        responseType: 'blob',
      })
    ).data
  },
  async supplierPreview(file: File, q: { processor_id: string; date_from: string; date_to: string; revision: number }) {
    const d = new FormData()
    d.append('file', file)
    d.append('factory_id', 'huakang-c')
    for (const [k, v] of Object.entries(q)) d.append(k, String(v))
    return (await http.postForm<SupplierPreview>(base + '/supplier-preview', d)).data
  },
  async submit(p: FeeCommand) {
    return (await http.post(base, p)).data
  },
  async download(
    q: {
      processor_id: string
      date_from: string
      date_to: string
      month?: string
      archive_version?: string
      task_id?: string
    },
    version: number,
    compare = false,
  ) {
    return (
      await http.get<Blob>(base + (compare ? '/check' : '') + '/export', {
        params: { factory_id: 'huakang-c', ...q, version },
        responseType: 'blob',
      })
    ).data
  },
}
