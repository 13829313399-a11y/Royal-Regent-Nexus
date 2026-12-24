import { http } from '@/lib/http'
export const plants: Record<string, string> = {
  huaxing: '华兴',
  'huakang-a': '华康 A',
  'huakang-b': '华康 B',
  huadeng: '华登',
}
export type Mode = '排单' | '产量登记' | '换模安排' | '外发跟踪' | '已完工' | '基础资料'
export const coreOptions = ['尚未确认', '需要抽芯', '无需抽芯'] as const
export type CoreRequirement = (typeof coreOptions)[number]
export function capability(core?: boolean | null) {
  return core === true ? '有抽芯功能' : core === false ? '无抽芯功能' : '抽芯能力未确认'
}
// Mirror the calendar keys accepted by core_pull.normalized_size, including
// annotated legacy rows. Never infer an A rating from bare numbers or tonnage.
export function rateCode(value?: string | number) {
  const raw = String(value ?? '')
    .trim()
    .toUpperCase()
    .replaceAll('Ａ', 'A')
  const marked = raw
    .replace(/\s+/g, '')
    .match(/^(\d+(?:\.\d+)?A)(?:模小长\/|模小长\/电热\+|两边|双\+?)?抽芯模?$/)
  const size = (marked?.[1] || raw).match(/^(\d{1,4}(?:\.\d{1,2})?)\s*A(?:\s+\d+\s*T)?$/)
  return size && Number(size[1]) > 0 ? Number(size[1]) + 'A' : raw
}
export interface Slot {
  machine?: string
  level: string
  reasons: string[]
  issues: string[]
  blocked: boolean
  late?: number
  change: string
  setup: number
  start?: string
  end?: string
  stock?: string
  prepare?: string
}
export interface Line {
  id: string
  machine: string
  name: string
  mold: string
  tool: string
  bill: string
  sku: string
  rank: number
  status: string
  locked?: boolean
  urgent?: boolean
  qty: number
  done: number
  left: number
  target: number
  note?: string
  source: string
  sets?: number
  pieces?: number
  kg?: number
  value?: number
  price?: number
  weight?: number
  rating?: string
  arm?: string
  fixture?: string
  coreRequirement?: CoreRequirement
  coreEvidence?: string
  material?: string
  color?: string
  powder?: string
  due?: string
  slot?: Slot
  original?: Record<string, string>
  master?: string
  limits?: string
  inventoryReview?: boolean
  reference?: Record<string, string>
  missingMaster?: boolean
  detached?: string
  needsCore?: boolean
  kind?: string
  screw?: string
  loan?: string
  sourceId?: string
  supplementOf?: string
  supplementReason?: '不良' | '少件'
  shipment?: string
  owner: string
  special?: string
}
export type Machine = {
  id: string
  core?: boolean | null
  workshop?: string
  rating?: string
  spec?: string
  tool?: string
  fixture?: string
  screw?: string
  arm?: string
  kind?: string
  limits?: string
  ban?: string
  only?: string
  reason?: string
  allow?: string
  forbid?: string
  stopped?: boolean
  available?: string
  changedAt?: string
  changedBy?: string
}
export interface Shot {
  id: string
  line: string
  qty: number
  day: string
  shift: string
  note: string
  actor: string
  stamp: string
  factory: string
}
export type Entry = Pick<Shot, 'day' | 'shift' | 'qty' | 'note'> & {
  id: string
  mode?: 'total' | 'add'
  actual?: number
}
export interface Item {
  line: string
  name: string
  unit: string
  qty: number
  received: number
}
export interface Shipment {
  id: string
  origin: string
  target: string
  tool: string
  mold: string
  due: string
  sent: string
  state: string
  items: Item[]
  lines: { id: string; bill: string; left: number; name: string }[]
  receipts: { index: number; qty: number; stamp: string; actor: string }[]
}
export type Handover = {
  machine: string
  operation: 'up' | 'down' | 'issue'
  actor: string
  stamp: string
  ids: string[]
  fromTool: string
  toTool: string
  currentId?: string
  nextId?: string
  note?: string
  category?: string
  line?: string
  tool?: string
  bill?: string
  name?: string
  release?: number
  closedAt?: string
  closedBy?: string
  reply?: string
}
export type FloorIssue = Omit<Handover, 'operation' | 'ids' | 'fromTool' | 'toTool'> & {
  note: string
  tool: string
}
export type Published = Partial<Line & Slot> &
  Pick<Line, 'id' | 'machine' | 'mold' | 'bill' | 'tool'>
export interface PaceSuggestion {
  machine: string
  before: string
  after: string
  start: string
  end: string
  stock: string
  change: string
  setup: number
  saved: number
}
export interface PaceLine {
  suggestion?: PaceSuggestion
  planned?: number
  actual?: number
  samples?: { day: string; shift: string; qty: number }[]
  median?: number
  reason?: string
  estimate?: {
    end: string
    stock: string
    late: number
    standardEnd: string
    standardStock: string
    standardLate: number
    afterRun: boolean
    warning: boolean
  }
}
export interface PaceReport {
  through: string
  release: number
  lines: Record<string, PaceLine>
  adopted?: { id: string; from: string; machine: string; stock: string }
}
export interface RunRequirement {
  id: string
  count: number
  limit: string
  required: number | null
  median: number
  best: number
}
export interface StockScenarios {
  usual?: string
  best?: string
  goal?: string
}
export interface DeadlineReport {
  at: string
  lines: Record<string, StockScenarios & { latest?: string; limit?: string }>
  runs: Record<string, RunRequirement>
  trials: Record<
    string,
    {
      run: RunRequirement
      head: StockScenarios
      latest: string
      prepare: string
      stock: string
    }
  >
}
interface ScheduleCounts {
  bills: number
  lines: number
  shots: number
  trial?: { release: number; mounted: number; running: number }
}
export interface ScheduleReset extends ScheduleCounts {
  blocked: string
  backups: (ScheduleCounts & {
    id: string
    version: number
    stamp: string
    source: string
    actor: string
  })[]
}
export interface Board {
  scheduleReset?: ScheduleReset
  materialChecks?: { machine: string; resin: string; note: string }[]
  sharedTools?: { tool: string; first: string; second: string; reserved: boolean }[]
  version: number
  catalogVersion?: number
  handoverLog?: Handover[]
  published?: Published[]
  releaseHolds?: string[]
  floorIssues?: Record<string, FloorIssue>
  mounted?: Record<
    string,
    {
      tool: string
      line?: string
      upAt?: string
      downAt?: string
      upBy?: string
      downBy?: string
    }
  >
  factory: string
  actor: string
  source: string
  at: string
  anchor: string
  daysOff: string[]
  releases: number
  shift: { day: string; shift: string }
  pace?: PaceReport
  jointAdopted?: import('./joint').JointReceipt
  deadlines?: DeadlineReport
  shiftChecks?: { id: string; machines: string[]; source: '交接' | '发布' }[]
  rates: Record<string, number[]>
  machines: Machine[]
  rows: Line[]
  shots: Shot[]
  shipments: Shipment[]
  tools: Record<string, { mold: string; away?: string; loan?: string }>
  labels: Record<string, string>
  issues: {
    id?: string
    row: number
    machine: string
    mold: string
    name: string
    bill: string
    reason: string
  }[]
}
export interface History {
  logs: {
    kind: string
    actor: string
    stamp: string
    version: number
    details: Record<string, unknown>
  }[]
  candidates: {
    machine: string
    level: string
    reasons: string[]
    coreIssue?: string
  }[]
}
export type Move = { machine: string; ids: string[]; before?: string }
export type Trial = {
  grouped?: { molds: number; colors: number; minutes: number }
  moves: Move[]
  skipped: string[]
  diff: { id: string; old?: Slot; new?: Slot }[]
  previous: number[]
  next: number[]
  recommendations?: Record<string, { machine: string; reason: string; slot: Slot }[]>
  alternatives?: (Move & { slot: Slot; diff: Trial['diff'] })[]
}
export interface Step {
  tool: string
  currentId: string
  nextId: string
  nextTool: string
  afterId: string
  groupIds: string[]
  action: 'up' | 'down' | ''
  blocked: string
  continues: boolean
  lastOnly: boolean
  held: boolean
  token: string
  upAt?: string
  upBy?: string
  downAt?: string
  downBy?: string
  previous?: string
}
export interface Floor {
  feedback?: FloorIssue[]
  preparations?: {
    id: string
    machine: string
    prepare: string
    period: '已到计划时间' | '本班' | '下一班'
    ahead: string
    occupied: boolean
  }[]
  stations?: string[]
  steps?: Record<string, Step>
  held?: string[]
  version: number
  stamp: string
  updated: string
  rows: (Line & Slot)[]
}
export type Action = (kind: string, fields?: Record<string, unknown>) => Promise<boolean>
export type Filter = { field: string; op: string; value: string }
export type Preferences = {
  fields: string[]
  freeze: number
  filters: Filter[]
  widths: Record<string, number>
  sort: { id: string; desc: boolean }[]
  workshop: string
  machine: string
  state: string
  query: string
}
export const mainCols = 'machine mold bill color done left end due status'.split(' ')
export const qtyCols = 'machine mold bill color target day done left end'.split(' ')
export const paperCols = 'machine mold name bill color handDay handNight sign handNote'.split(' ')
export const shifts = ['白班', '夜班']
export const states = [
  '全部',
  '待排',
  '待核',
  '交期风险',
  '已排',
  '生产中',
  '暂停',
  '待料',
  '待通知',
  '改模',
  '等模',
  '外发',
]
export const labels: Record<string, string> = {
  master: '更新工模资料',
  handover: '换模交接',
  resolve: '处理交接异常',
  move: '调整排期',
  progress: '确认产量',
  publish: '发布排期',
  import: '批量导入',
  ship: '随模外发',
  order: '编辑订单',
  supplement: '发起补啤',
  lock: '锁定变更',
  status: '状态调整',
  archive: '归档',
  restore: '恢复',
  receive: '收货',
  accept: '接模',
  arrive: '收到还模',
  return: '归还',
}
// Reuse the same formatter across day/night cells and timeline labels.
const numberFormat = new Intl.NumberFormat('zh-CN', {
  maximumFractionDigits: 5,
})
export const format = (x: unknown) =>
  x == null || x === '' ? '—' : typeof x === 'number' ? numberFormat.format(x) : String(x)
export const time = (v?: string) => (v ? v.slice(5, 16).replace('T', ' ') : '—')
export const api = (f: string) => '/injection-center/' + f
export function prefs(report = false): Preferences {
  return {
    fields: [...(report ? qtyCols : mainCols)],
    freeze: 2,
    filters: [],
    widths: {},
    sort: [],
    workshop: '',
    machine: '',
    state: '全部',
    query: '',
  }
}
export function lineStatus(r: Line) {
  if (r.status === '已归档') return r.status
  if (r.left <= 0) return '已完工'
  if (r.inventoryReview) return '库存待核'
  if (r.detached && ['已排', '待排'].includes(r.status)) return '待重排'
  if (r.missingMaster && !['外发', '等模'].includes(r.status)) return '待补工模'
  return r.status
}
export function pending(r: Line) {
  return Boolean(
    r.left > 0 &&
    !['已归档', '外发', '等模'].includes(r.status) &&
    (r.missingMaster ||
      r.detached ||
      ['待核', '待料', '暂停', '改模', '待通知'].includes(r.status) ||
      !r.due ||
      !r.material ||
      r.slot?.blocked ||
      (r.slot && r.slot.level !== '可接')),
  )
}
export function missingDurations(slot: Slot) {
  return slot.issues.filter((issue) => issue === '缺转模时长' || issue === '缺转色时长')
}
export function preparationMinutes(slot?: Slot | null) {
  return slot && !missingDurations(slot).length ? slot.setup : undefined
}
export function raw(r: Line, key: string): unknown {
  if (key === 'status') return lineStatus(r)
  if (key === 'setup') return preparationMinutes(r.slot)
  if (key === 'machine') return r.machine || '待排'
  return Reflect.get(r, key) ?? (r.slot && Reflect.get(r.slot, key))
}
export function matchFilter(x: unknown, f: Filter) {
  const value = String(x ?? '').toLowerCase(),
    needle = f.value.toLowerCase()
  switch (f.op) {
    case '等于':
      return value === needle
    case '不含':
      return !value.includes(needle)
    case '为空':
      return !value
    case '大于':
      return (
        value !== '' &&
        (Number.isFinite(Number(needle)) ? Number(value) > Number(needle) : value > needle)
      )
    case '小于':
      return (
        value !== '' &&
        (Number.isFinite(Number(needle)) ? Number(value) < Number(needle) : value < needle)
      )
    default:
      return value.includes(needle)
  }
}
export function quantities(shots: Shot[], day: string, entries: Entry[] = []) {
  const map = new Map<string, number[]>()
  for (const s of [...shots, ...entries]) {
    if (s.day !== day) continue
    const id = 'line' in s ? s.line : s.id
    const key = id + s.shift
    const list = map.get(key) ?? []
    list.push(s.qty)
    map.set(key, list)
  }
  return map
}
export const sum = (a: number[] = []) => a.reduce((n, x) => n + x, 0)
export const parts = (a: number[] = []) =>
  a.map((x, i) => (i === 0 ? String(x) : x >= 0 ? ' + ' + x : ' − ' + -x)).join('')
export function fieldText(key: string, x: unknown) {
  if (['start', 'end', 'stock', 'due', 'ordered'].includes(key)) return time(x as string)
  if (key === 'late' && x != null) return Number(x) > 0 ? '晚 ' + x + ' 天' : '按期'
  return format(x)
}
export function revision(board: Board) {
  return { version: board.version, catalogVersion: board.catalogVersion ?? 0 }
}
export function queryBoard(f: string) {
  return http.get<Board>(api(f) + '/board').then((r) => r.data)
}
export function loadPrefs<T>(key: string, empty: T): T {
  try {
    return JSON.parse(localStorage.getItem(key) || 'null') ?? empty
  } catch {
    return empty
  }
}
export function savePrefs(key: string, value: unknown) {
  localStorage.setItem(key, JSON.stringify(value))
}
