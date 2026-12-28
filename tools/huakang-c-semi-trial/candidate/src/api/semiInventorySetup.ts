import { http } from '@/lib/http'
import type { SemiBatchBucket, WarehouseBatch } from './warehouseOperations'

type OpeningOutcome = 'NEW' | 'SKIP' | 'ERROR'
export interface SemiOpeningReview {
  filename: string
  source_no: string
  business_date: string
  token: string
  new_count: number
  skip_count: number
  error_count: number
  rows: { row_number: number; action: OpeningOutcome; errors: string[]; data: {
    source_line: string; item_code: string; item_name: string; process_state: string; unit: string
    warehouse: string; bin_code: string; lot: string; quantity: string; batch_bucket: SemiBatchBucket | ''
  } }[]
}
export interface SemiOpeningBatch {
  batch_no: string; filename: string; sheet: string; source_no: string; business_date: string
  actor_name: string; imported_at: string; new_count: number; skip_count: number
  rows: { row_number: number; action: OpeningOutcome; source_line: string }[]
}
export type SemiCountStatus = 'DRAFT' | 'POSTED' | 'CANCELLED'
export type SemiCountAction = 'SAVE' | 'REFRESH' | 'POST' | 'CANCEL'
export interface SemiCountLine { batch_id: string; actual: string; reason: string }
export interface SemiCount {
  count_no: string; revision: number; status: SemiCountStatus; business_date: string
  posted_on?: string; created_at: string; actor_name: string; reason: string; changed_batch_ids?: string[]
  lines: (SemiCountLine & { snapshot: WarehouseBatch; difference?: string })[]
  events: { action: 'DRAFT' | SemiCountAction; actor_name: string; at: string; reason: string }[]
}
export interface SemiCountCommand {
  request_id: string; action: SemiCountAction; expected_revision: number; business_date: string
  lines?: SemiCountLine[]; confirmed?: boolean; reason?: string
}
export interface SemiInventorySetup {
  permissions: { read: boolean; operate: boolean; correct: boolean }
  openings: SemiOpeningBatch[]
  counts: SemiCount[]
  batches: WarehouseBatch[]
}

const base = '/warehouse-operations/semi/inventory-setup'
const factory_id = 'huakang-c'
const params = { factory_id }
export const semiInventorySetupApi = {
  async workspace() { return (await http.get<SemiInventorySetup>(base, { params })).data },
  async template() { return (await http.get<Blob>(base + '/template', { params, responseType: 'blob' })).data },
  async preview(body: FormData) { return (await http.postForm<SemiOpeningReview>(base + '/preview', body)).data },
  async apply(body: FormData) { return (await http.postForm<SemiOpeningBatch>(base + '/import', body)).data },
  async create(batch_ids: string[], request_id: string) {
    return (await http.post<SemiCount>(base + '/counts', { factory_id, batch_ids, request_id })).data
  },
  async act(countNo: string, command: SemiCountCommand) {
    return (await http.post<SemiCount>(base + '/counts/' + encodeURIComponent(countNo), { ...command, factory_id })).data
  },
}
