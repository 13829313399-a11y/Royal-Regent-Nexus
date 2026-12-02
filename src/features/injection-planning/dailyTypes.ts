export type Scalar = string | number | boolean | null
export interface PlanColumn {
  key: string
  label: string
  type: string
  unit: string
  source: string
}
export interface Layout {
  key: string
  width: number
  visible: boolean
  frozen: boolean
}
export interface Rule {
  field: string
  op: 'eq' | 'in' | 'contains' | 'range' | 'empty' | 'known'
  values: string[]
}
export interface DayQuery {
  business_date?: string
  search: string
  exact: boolean
  filters: Rule[]
  sort?: string | null
  descending: boolean
  offset: number
  limit: number
}
export interface DayRow {
  [key: string]: unknown
  id: string
  demand_code: string
  machine: string | null
  machine_id: string | null
  mold_id: string | null
  candidate_id: string | null
  task_id: string | null
  process_version: string | null
  actual: string
  ready: boolean
  review: boolean
  hold: boolean
  locked: boolean
  sequence: number | null
  capability: {
    machine_a?: Scalar
    tonnage?: Scalar
    robot_arm?: string
    type?: string
  }
  workshop: string | null
}
export interface DayResponse {
  meta: {
    factory_id: string
    factory_revision: number
    as_of: string
    published: string | null
    source_count: number
    shift_teams?: string[]
    business_date: string
    unknown: number
    known_balance: number
    total_remaining?: number
    total_excess?: number
  }
  columns: PlanColumn[]
  data: DayRow[]
  pagination: { offset: number; total: number; limit: number }
}
export interface PrivateView {
  name: string
  columns: Layout[]
  query: DayQuery
  version: number
}
export interface Detail {
  row: DayRow
  revision: number
  machine: Facts
  mold: Facts
  process: Facts
  definition: Facts
  demand: Facts
  sources: {
    id: string
    machine: string
    machine_id?: string
    mold_id?: string
    process_version?: string
    mold: string
    sheet: string
    row_no: number
    state: string
  }[]
  openings: { cutoff: string; measure: string; initial: number; net: number }[]
  events: {
    kind: string
    occurred_at: string
    reason: string
    revision: number
  }[]
  reports: {
    id: string
    business_date: string
    shift: string
    initial: number
    net: number
    version: number
    reason: string
  }[]
  molds?: { id: string; code: string }[]
  processes?: { id: string; code: string }[]
  machines: { id: string; code: string }[]
}
export interface Facts {
  quantities?: Record<string, { state: string; value?: string | number | null; unit?: string }>
  name?: string
  archive_code?: string
  notes?: string
  material?: string
  color?: string
  pigment?: string
  identity_evidence?: string
  outputs?: { code: string; per_shot: number; per_set: number }[]
  [k: string]: unknown
}
export const stateName: Record<string, string> = {
  queued: '待排队',
  observed: '接管时在机',
  setup: '换模调机',
  trial: '试啤',
  running: '正在生产',
  downtime: '停机',
  finished: '已完工',
  waiting: '待排',
  in_machine: '接管时在机',
  pending: '待核实',
  published: '已发布',
  superseded: '历史版本',
  draft: '草稿',
  discarded: '已撤销',
  sample_pass: '签板通过',
  sample_fail: '签板未通过',
  trial_pass: '试装通过',
  trial_fail: '试装未通过',
  material_ready: '已确认齐料',
  material_withdrawn: '已撤销齐料',
  start: '开始生产',
  color_change: '转色',
  resume: '恢复生产',
  finish: '完工释放',
  hold: '暂停',
  release_hold: '解除暂停',
}
export function shown(value: unknown, key = '') {
  if (value == null || value === '') {
    if (['day_shots', 'night_shots', 'downtime'].includes(key)) return '未登记'
    if (['start', 'end', 'stock_in', 'slack', 'completion_month'].includes(key)) return '暂无预测'
    return '待核实'
  }
  if (typeof value === 'boolean') return value ? '是' : '否'
  if (['start', 'end', 'stock_in', 'at'].includes(key))
    return new Date(String(value)).toLocaleString('zh-CN', {
      timeZone: 'Asia/Shanghai',
      hour12: false,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    })
  if (key === 'runner_ratio')
    return (
      (Number(value) * 100).toLocaleString('zh-CN', {
        maximumFractionDigits: 4,
      }) + '%'
    )
  return String(value)
}
export function failure(e: unknown) {
  const r = (e as { response?: { status?: number; data?: { detail?: unknown } } }).response
  if (typeof r?.data?.detail === 'string') return r.data.detail
  if (Array.isArray(r?.data?.detail)) return '字段未通过校验，请检查输入值、日期和必填项。'
  return r?.status === 403 ? '本厂岗位权限已变更，请重新进入。' : '请求未完成，请检查网络后重试。'
}
