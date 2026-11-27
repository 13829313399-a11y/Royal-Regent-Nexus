import type { Plan } from './scheduleTypes'

export interface Asset {
  id: string
  code: string
  name?: string | null
}
export interface Work {
  planned?: boolean
  queue_kind?: string
  candidate_id?: string | null
  demand_id: string
  code: string
  order_no?: string | null
  name?: string | null
  machine_id: string | null
  machine?: string | null
  mold_id: string | null
  mold?: string | null
  process_version?: string | null
  sequence: number | null
  locked: boolean
  protected: string | null
  actual: string
  risk: string
  remaining: number | null
  target: number | string | null
  due: string | null
  stock_in: string | null
  slack: string | null
  start: string | null
  setup_start: string | null
  end: string | null
  ready: boolean
  reasons?: string[]
  conditional?: boolean
}
export interface Period {
  machine?: string | null
  sequence?: number | null
  demand_id: string
  lane: string
  machine_id: string
  mold_id: string
  start: string
  end: string | null
  kind: string
  layer: string
  order_no: string
  locked: boolean
  risk: string
  due: string | null
  protected: string | null
}
export interface Occupation {
  demand_id: string
  code: string
  machine: string
  mold: string
  machine_id: string
  mold_id: string
  state: string
  at: string | null
}
export interface Timeline {
  focused?: Work | null
  plan: Plan
  revision: number
  as_of: string
  published: string | null
  start: string
  end: string
  axis: 'machine' | 'mold'
  resources: Asset[]
  machines: Asset[]
  resource_count: number
  bars: Period[]
  bar_count: number
  tasks: Work[]
  unknown: Work[]
  unknown_count: number
  occupancy: Occupation[]
  calendar: string[] | null
  shifts: { start: string; end: string; label: string }[] | null
}
export interface Check {
  rule: string
  label: string
  status: string
  reason: string
}
export interface Match {
  resource_id: string
  code: string
  name: string
  sequence: number
  current: boolean
  status: string
  version: string | null
  version_no?: number | null
  checks: Check[]
  blockers: number
  forecast: Record<string, string | null>
}
export interface Candidates {
  data: Match[]
  mold_code?: string | null
  mold_version?: number | null
  process_code?: string | null
  process_version_no?: number | null
  total: number
  mold_id: string | null
  process_version: string | null
  revision: number
}
export interface Move {
  demand_id: string
  machine_id: string
  before_id: string | null
  candidate_id?: string
  mold_id?: string
  process_version?: string
}
export type Mode = 'manual' | 'urgent' | 'breakdown' | 'priority'
export interface Proposal {
  plan_id: string | null
  as_of: string
  start: string
  end: string
  mode: Mode
  machine_ids: string[]
  movable_ids: string[]
  moves: Move[]
  failed_machine_id?: string
}
export interface Position {
  machine: string
  sequence: number
  start: string | null
  end: string | null
  stock_in: string | null
  slack: string | null
  due: string | null
  setup_minutes: string | null
}
export interface Difference {
  demand_id: string
  code: string
  selected: boolean
  outside: boolean
  before: Position | null
  after: Position | null
}
export interface Preview {
  offset?: number
  limit?: number
  blockers_count?: number
  differences_count?: number
  baseline_issues_count?: number
  fault_count?: number
  token: string
  basis: { factory_revision: number; plan_version: number }
  applicable: boolean
  changed: number
  differences: Difference[]
  blockers: { code: string; rule: string; reason: string }[]
  fault: {
    demand_id: string
    code: string
    protected: string | null
    moved: boolean
    end: string | null
    expected_end: string | null
    stock_in: string | null
    risk: string
    outside: boolean
  }[]
}
export const shanghaiDateTime = (instant: string | Date) =>
  new Date(new Date(instant).getTime() + 8 * 3600_000).toISOString().slice(0, 16)
export const hourMinute = (instant: string | null | undefined) =>
  instant ? shanghaiDateTime(instant).slice(5).replace('T', ' ') : '待核实'
export const fromInput = (local: string) => (local.length === 16 ? local + ':00+08:00' : local + '+08:00')
export const riskName = (s: string) =>
  ({ late: '预计逾期', on_time: '预计按期', unknown: '交期风险待核' })[s] ?? '交期风险待核'
export const layerName: Record<string, string> = {
  plan: '当前预测',
  actual: '现场实绩',
  published: '正式基线',
}
export const periodKey = (b: Period) => [b.lane, b.demand_id, b.layer, b.kind, b.start].join('/')
export const periodName: Record<string, string> = {
  production: '生产',
  mold: '换模',
  color: '转色',
  setup: '调整',
  downtime: '停机',
  trial: '试啤',
}
export const stateName: Record<string, string> = {
  compatible: '可排入',
  blocked: '队列阻断',
  unknown: '待核实',
  incompatible: '不适配',
}
