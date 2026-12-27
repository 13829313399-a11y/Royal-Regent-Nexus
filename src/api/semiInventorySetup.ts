import { http } from '@/lib/http'
import type { SemiBatchBucket, WarehouseBatch } from './warehouseOperations'

export interface OpeningCutoffState {
  status: 'UNSET' | 'FIXED' | 'CONFLICT'
  cutoff: string
  dates: string[]
}
type OpeningOutcome = 'NEW' | 'SKIP' | 'ERROR'
export interface SemiOpeningReview {
  cutoff_state?: OpeningCutoffState
  filename: string
  source_no: string
  business_date: string
  token: string
  new_count: number
  skip_count: number
  error_count: number
  rows: {
    row_number: number
    action: OpeningOutcome
    errors: string[]
    data: {
      source_line: string
      item_code: string
      item_name: string
      process_state: string
      unit: string
      part?: string
      label_code?: string
      production_no?: string
      warehouse: string
      bin_code: string
      lot: string
      quantity: string
      batch_bucket: SemiBatchBucket | ''
    }
  }[]
}
export interface SemiOpeningBatch {
  batch_no: string
  filename: string
  sheet: string
  source_no: string
  business_date: string
  actor_name: string
  imported_at: string
  new_count: number
  skip_count: number
  rows: { row_number: number; action: OpeningOutcome; source_line: string }[]
}
export type SemiCountStatus = 'DRAFT' | 'PENDING' | 'POSTED' | 'CANCELLED'
export type SemiCountAction =
  | 'SAVE'
  | 'REFRESH'
  | 'SUBMIT'
  | 'POST'
  | 'CANCEL'
  | 'HANDOVER'
  | 'RETURN'
  | 'REVIEW'
  | 'DEFER'
export interface SemiCountLine {
  batch_id: string
  actual: string
  reason: string
}
export interface SemiCount {
  ever_counted?: boolean
  deferrals?: { from_month: string; to_month: string; reason: string; actor_name: string; at: string }[]
  count_no: string
  revision: number
  status: SemiCountStatus
  business_date: string
  owner_id?: string
  owner_name?: string
  owner_username?: string
  review_pending?: boolean
  review_conclusion?: string
  posted_on?: string
  created_at: string
  actor_name: string
  reason: string
  changed_batch_ids?: string[]
  reversed_batch_ids?: string[]
  lines: (SemiCountLine & { snapshot: WarehouseBatch; difference?: string })[]
  events: {
    action: 'DRAFT' | SemiCountAction
    actor_name: string
    at: string
    reason: string
    removed_lines?: SemiCount['lines']
    before_status?: string
    after_status?: string
  }[]
}
export interface SemiCountCommand {
  request_id: string
  action: SemiCountAction
  expected_revision: number
  business_date: string
  lines?: SemiCountLine[]
  remove_reversed_ids?: string[]
  confirmed?: boolean
  reason?: string
  target_id?: string
  review_pending?: boolean
}
export interface SemiInventorySetup {
  permissions: { read: boolean; operate: boolean; correct: boolean }
  actor_id?: string
  assignees?: { id: string; name: string; username?: string }[]
  locked_months?: string[]
  cutoff_state?: OpeningCutoffState
  openings: SemiOpeningBatch[]
  counts: SemiCount[]
  batches: WarehouseBatch[]
}

const base = '/warehouse-operations/semi/inventory-setup'
const factory_id = 'huakang-c'
const params = { factory_id }
export const semiInventorySetupApi = {
  async workspace(section?: 'opening' | 'counts') {
    return (await http.get<SemiInventorySetup>(base, { params: section ? { ...params, section } : params })).data
  },
  async assignees(q: string) {
    return (
      await http.get<{ assignees: NonNullable<SemiInventorySetup['assignees']> }>(base + '/assignees', {
        params: { ...params, q },
      })
    ).data.assignees
  },
  async template() {
    return (await http.get<Blob>(base + '/template', { params, responseType: 'blob' })).data
  },
  async preview(body: FormData) {
    return (await http.postForm<SemiOpeningReview>(base + '/preview', body)).data
  },
  async apply(body: FormData) {
    return (await http.postForm<SemiOpeningBatch>(base + '/import', body)).data
  },
  async create(batch_ids: string[], request_id: string) {
    return (await http.post<SemiCount>(base + '/counts', { factory_id, batch_ids, request_id })).data
  },
  async act(countNo: string, command: SemiCountCommand) {
    return (await http.post<SemiCount>(base + '/counts/' + encodeURIComponent(countNo), { ...command, factory_id }))
      .data
  },
}
