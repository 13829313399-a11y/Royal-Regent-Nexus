import { http } from '@/lib/http'
import { CUTTING_FACTORY } from './navigation'
import type { TaskRow, WorkOrder } from './workspaceApi'
import type { Command, Part } from './api'

export type ReportAction = 'save' | 'post' | 'void' | 'review' | 'discard'
export type ReportKind = 'daily' | 'match' | 'return' | 'accept' | 'handover'
export type TaskHandling = { row: TaskRow; day: string; kind: ReportKind }
  | { row: WorkOrder; day: string; kind: 'daily' }
export interface PieceInput { code: string; good: number; rejected: number; scrap: number }
export interface ProductionInput {
  task_id: string; plan_version: number; day: string; mode: 'sets' | 'parts'; kind: ReportKind
  sets: number; rejected: number; scrap: number; parts: PieceInput[]; evidence: string; exception_reason: string; handover_exception?: boolean
}
export interface ProductionContext { unplanned?:boolean; actual_supply?:string|null; plan_version: number; dispatch_id: string; bom_id: string; bom_version: number; parts: Part[]; task_name: string; task_target: number; resource_id: string; resource_name: string; execution: 'internal' | 'outsourced'; actual_review_pending: boolean }
export interface ReportEvent { id: string; version: number; document_id: string; action: ReportAction; data: { entry: ProductionInput; context: ProductionContext; handover_status?: 'pending_receipt'; sent_by?: {username: string; name: string}; early_supply?: string }; actor_id: string; created_at: string; reason: string }
export interface ReportDocument { document_id: string; posted: ReportEvent | null; draft: ReportEvent | null; review: ReportEvent | null; voided: boolean; history: ReportEvent[]; first_version: number }
export interface Balance { pending_receipt?: number; produced: number; completed: number; claimed: number; returned: number; accepted: number; rejected: number; handed: number; daily_rejected: number; daily_scrap: number; loose: Record<string,number>; matchable: number; part_rejected: Record<string,number>; part_scrap: Record<string,number> }
export interface ReportTask { unplanned?: boolean; actual_supply?: string|null; actual_review_pending?: boolean; reported_sets?: number; task_id: string; name: string; execution: 'internal' | 'outsourced'; mode: 'sets' | 'parts' | null; plan_version: number; target_sets: number; parts: Part[]; historical: boolean; balance: Balance | null; settlement_context?: ProductionContext | null }
export interface ProductionView {
  history_pagination?: HistoryPagination
  daily_document_id?: string | null
  line_id: string; version: number; as_of: string; tasks: ReportTask[]; documents: ReportDocument[]
  summary: { order_sets: number | null; completed: number; handed: number; actual_delivery: number; remaining: number | null; planned: number; plan_difference: number; completed_unhanded: number; day_completed: number; day_handed: number; months: Record<string,{planned:number;completed:number;handed:number}> }
}
export type ReportCommand = Command & { document_id: string; initial_resource?: { id:string; version:number }; entry?: ProductionInput }
export interface HistoryPagination { page:number;page_size:number;total:number }
const url = (id: string) => `/cutting-operations/orders/${encodeURIComponent(id)}`
export interface Correction { event:ReportEvent; original:ProductionInput; original_version:number; voided:boolean }
export const reportingApi = {
  async corrections(id:string, version:number, page:number):Promise<HistoryPagination & {data:Correction[]}> {
    return (await http.get(url(id)+'/reports',{params:{factory_id:CUTTING_FACTORY,corrections_only:true,expected_version:version,history_page:page}})).data
  },
  async read(id: string, asOf?: string, page=1, expectedVersion?:number, documentId?:string,taskId?:string): Promise<ProductionView> { return (await http.get(`${url(id)}/reports`, { params: { factory_id: CUTTING_FACTORY, history_page:page, expected_version:expectedVersion, history_document_id:documentId, ...(taskId ? { history_task_id:taskId } : {}), ...(asOf ? { as_of: asOf } : {}) } })).data },
  async command(id: string, action: ReportAction, body: ReportCommand, asOf?: string): Promise<ProductionView> { return (await http.post(`${url(id)}/reports/${action}`, body, {params:{paged_history:true, as_of:asOf}})).data },
  async recover(id: string, action: ReportAction, command: ReportCommand): Promise<{state:'committed';result:ProductionView} | {state:'abandoned'}> { return (await http.post(`${url(id)}/report-operations/recover`, { action, command })).data },
}
export const reportLabels: Record<ReportKind,string> = { daily:'每日报数', match:'裁片核套', return:'外发收回', accept:'外发验收', handover:'交接下道' }
export const reportPermission = (kind: ReportKind) => kind === 'handover' ? 'handover_write' : kind === 'return' ? 'return_write' : kind === 'accept' ? 'acceptance_write' : 'report_write'
