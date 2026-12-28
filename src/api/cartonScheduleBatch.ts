import { http } from '@/lib/http'
import type { CartonOrderCreateRequest, CartonOrderResponse } from './cartonProcurement'

export interface ScheduleBatchSource { batch_id: string; source_sheet: string; source_row: number }
export interface ScheduleBatchLineOverride { line_no: number; process_note?: string; manual_quantity?: number | null; net_weight_kg?: number | null; gross_weight_kg?: number | null }
export interface ScheduleBatchOrderOverride extends ScheduleBatchSource { planned_due_date?: string; lines?: ScheduleBatchLineOverride[] }
export interface ScheduleBatchResult extends CartonOrderResponse { planned_lead_days: number | null; planned_due_warning: string }
export interface ScheduleBatchPackingChoice extends ScheduleBatchSource { master_config_id:string; master_config_revision:number; action?:import("@/features/carton-procurement/packagingMatch").PackagingAction; lines?:CartonOrderCreateRequest["lines"] }
export interface ScheduleBatchBody {
  master_config_action?:import("@/features/carton-procurement/packagingMatch").PackagingAction; packing_choices?:ScheduleBatchPackingChoice[]
  factory_id: string; request_id: string; sources: ScheduleBatchSource[]; planned_due_date: string
  lines: CartonOrderCreateRequest['lines']; master_config_id: string; master_config_revision: number
  note?: string; rush?: boolean; rush_reason?: string; order_overrides?: ScheduleBatchOrderOverride[]
}
export const cartonScheduleBatchApi = {
  async create(body: ScheduleBatchBody, signal?: AbortSignal, verifyOnly = false) {
    return (await http.post<ScheduleBatchResult[]>('/carton-procurement/orders/from-schedule-batch', body, { signal, params: verifyOnly ? { verify_only: true } : undefined })).data
  },
}
