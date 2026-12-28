import { http } from '@/lib/http'
import type { SemiMasterRecord } from './semiMaster'

export interface ReleaseImportRegion {
  sheet: string
  header_row: number
  start_col: number
  end_col: number
  end_row: number
  row_count: number
}
export interface ReleaseImportDefaults {
  source_no: string
  business_date: string
  process_state: string
  unit: string
}
export type ReleaseImportAction = 'NEW' | 'SKIP' | 'CHANGE' | 'CONFLICT' | 'ERROR'
export interface ReleaseImportEvidence {
  row_number: number
  action: ReleaseImportAction
  source_no: string
  source_line: string
  applied?: boolean
  errors?: string[]
  before_quantity?: string
  quantity?: string
}
export interface ReleaseImportRow {
  row_number: number
  action: ReleaseImportAction
  before_quantity?: string
  received?: string
  notice?: string
  errors: string[]
  references: Record<string, string>
  data: ReleaseImportDefaults & {
    source_line: string
    production_no: string
    item_code: string
    item_name: string
    part: string
    label_code: string
    quantity: string
    due_date: string
    source_department: string
    contract_no: string
    style_no: string
    processor_name: string
    semi_customer?: string
    semi_price_reference?: string
  }
}
export interface ReleaseImportPreview {
  filename: string
  sheet: string
  token: string
  rows: ReleaseImportRow[]
  region?: ReleaseImportRegion
  regions?: ReleaseImportRegion[]
  requires_selection?: boolean
  new_count: number
  skip_count: number
  change_count?: number
  error_count: number
}
export interface ReleaseImportBatch {
  batch_no: string
  filename: string
  sheet: string
  imported_at: string
  actor_name: string
  region?: ReleaseImportRegion
  new_count: number
  skip_count: number
  change_count?: number
  phase?: string
  evidence?: string
  unprocessed_count?: number
  rows: ReleaseImportEvidence[]
}
const base = '/warehouse-operations/semi/release-imports'
export const semiReleaseImportApi = {
  async history() {
    return (
      await http.get<{ batches: ReleaseImportBatch[]; can_operate: boolean; catalog: SemiMasterRecord[] }>(base, {
        params: { factory_id: 'huakang-c' },
      })
    ).data
  },
  async template() {
    return (await http.get<Blob>(base + '/template', { params: { factory_id: 'huakang-c' }, responseType: 'blob' }))
      .data
  },
  async preview(form: FormData) {
    return (await http.postForm<ReleaseImportPreview>(base + '/preview', form)).data
  },
  async apply(form: FormData) {
    return (await http.postForm<ReleaseImportBatch>(base + '/apply', form)).data
  },
}
