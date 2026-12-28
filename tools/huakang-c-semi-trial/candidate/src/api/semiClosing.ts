import { http } from '@/lib/http'

export type SemiClosingView = 'monthly' | 'reconciliation' | 'records'
export interface MonthlyQuery { month: string; archive_version?: string; warehouse?: string; process_state?: string; batch_bucket?: string; unit?: string; search?: string }
export interface ReconciliationQuery { month: string; archive_version?: string; counterparty?: string; status?: string; search?: string }
interface Balances { opening: string; opening_import: string; inbound: string; outbound: string; adjustment: string; closing: string }
interface BucketAmounts extends Balances { bucket_name: string; unit: string; batch_bucket: string }
export interface ReportSourceDetail {day:string;period:string;kind:string;voucher:string;original_voucher?:string;amount:string;unit:string}
export interface MonthlyRow extends BucketAmounts {
  source_details?: ReportSourceDetail[]
  item_code: string; item_name: string; warehouse: string; process_state: string; balanced: boolean
}
export interface MonthlyReport {
  month: string; version: string; basis: string; anomaly_count: number
  source_conflicts?: {source_no:string;source_line:string;first_date:string;second_date:string;reason?:string}[]
  archive_status?: 'LIVE' | 'ARCHIVED' | 'LEGACY_NO_SNAPSHOT'; archive_version?: string; archive_current?: boolean
  options: { warehouses: string[]; process_states: string[]; units: string[] }
  rows: MonthlyRow[]; totals: BucketAmounts[]
}
export interface PartyLine {
  source_details?: ReportSourceDetail[]
  voucher: string; counterparty: string; production_no: string; item_code: string; item_name: string
  unit: string; process_state: string; purpose: string; status_name: string
}
export interface InputAmounts {
  item_code?: string; item_name?: string
  unit: string; process_state: string; sent: string; consumed: string; returned: string; pending: string
  month_sent: string; month_consumed: string; month_returned: string; settled_difference?: string
}
export interface ProcessingLine extends PartyLine {
  task_origin?: 'INTERNAL'|'EXTERNAL'; processor_code?:string
  inputs: InputAmounts[]; planned: string; received: string; month_received: string; extra: string
  pending_output?: string; settled_output_difference?: string; arrived_pending?: string; closure_basis?: string
}
export interface RepairLine extends PartyLine {
  sent: string; returned_normal: string; returned_defect: string; short: string; pending: string
  month_sent: string; month_returned_normal: string; month_returned_defect: string; month_short: string
}
export interface ReconciliationReport {
  month: string; version: string; basis: string; counterparties: string[];
  source_conflicts?: {source_no:string;source_line:string;first_date:string;second_date:string;reason?:string}[]; tasks: ProcessingLine[]; reworks: RepairLine[]
  archive_status?: 'LIVE' | 'ARCHIVED' | 'LEGACY_NO_SNAPSHOT'; archive_version?: string; archive_current?: boolean
}
export interface PeriodMetrics {
  open_tasks: number; pending_pack: number; defect_batches: number; documents: number; drafts: number; anomalies: number
}
export interface PeriodEvent { archive_status?: 'ARCHIVED'; archive_version?: string; lock_version?: string; month: string; locked: boolean; action: string; actor_name: string; recorded_at: string; note: string; metrics: PeriodMetrics | null }
export interface PeriodReport {
  month: string; current_month: string; metrics: PeriodMetrics; basis: string; verification_version: string
  archive_status?: 'LIVE' | 'ARCHIVED' | 'LEGACY_NO_SNAPSHOT'
  permissions: { read: boolean; operate: boolean; correct: boolean }
  periods: { month: string; locked: boolean; last_event: PeriodEvent | null }[]
  history: PeriodEvent[]
}
export type PeriodCommand = { month: string; request_id: string } & (
  { confirmed: boolean; note: string; expected_version: string } | { reason: string; expected_lock_version: string })

const base = '/warehouse-operations/semi/closing'
const factory_id = 'huakang-c'
export const semiClosingApi = {
  async monthly(query: MonthlyQuery) {
    return (await http.get<MonthlyReport>(base + '/monthly', { params: { ...query, factory_id } })).data
  },
  async reconciliation(query: ReconciliationQuery) {
    return (await http.get<ReconciliationReport>(base + '/reconciliation', { params: { ...query, factory_id } })).data
  },
  async records(month: string) {
    return (await http.get<PeriodReport>(base + '/records', { params: { month, factory_id } })).data
  },
  async export(view: 'monthly' | 'reconciliation', query: MonthlyQuery | ReconciliationQuery, version: string) {
    return (await http.get<Blob>(base + '/' + view + '/export', { params: { ...query, version, factory_id }, responseType: 'blob' })).data
  },
  async changePeriod(action: 'lock' | 'unlock', command: PeriodCommand) {
    return (await http.post<PeriodEvent>(base + '/' + action, { ...command, factory_id })).data
  },
}
