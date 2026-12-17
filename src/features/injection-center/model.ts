import { http } from '@/lib/http'
export const plants: Record<string, string> = {
  huaxing: '华兴',
  'huakang-a': '华康 A',
  'huakang-b': '华康 B',
  huadeng: '华登',
}
export type Mode = '排单' | '产量登记' | '换模安排' | '外发跟踪' | '完工归档' | '基础资料'
export const coreOptions = ['尚未确认', '需要抽芯', '无需抽芯'] as const
export type CoreRequirement = (typeof coreOptions)[number]
export function capability(core?: boolean | null) {
  return core === true ? '有抽芯功能' : core === false ? '无抽芯功能' : '抽芯能力未确认'
}
export interface Slot {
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
  loan?: string
  sourceId?: string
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
export type Entry = Pick<Shot, 'day' | 'shift' | 'qty' | 'note'> & { id: string }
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
export interface Board {
  version: number
  factory: string
  actor: string
  source: string
  at: string
  anchor: string
  daysOff: string[]
  releases: number
  shift: { day: string; shift: string }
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
  candidates: { machine: string; level: string; reasons: string[]; coreIssue?: string }[]
}
export type Move = { machine: string; ids: string[]; before?: string }
export type Trial = {
  moves: Move[]
  skipped: string[]
  diff: { id: string; old?: Slot; new?: Slot }[]
  previous: number[]
  next: number[]
}
export interface Floor {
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
export const mainCols =
  'machine mold name bill color qty done left target end due late rating material'.split(' ')
export const qtyCols = 'machine mold name bill qty day night done left end color note'.split(' ')
export const paperCols = 'machine mold name bill color handDay handNight sign handNote'.split(' ')
export const shifts = ['白班', '夜班']
export const states = [
  '全部',
  '待排',
  '待核',
  '交期风险',
  '待完工',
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
  move: '调整排期',
  progress: '确认产量',
  publish: '发布排期',
  import: '批量导入',
  ship: '随模外发',
  order: '编辑订单',
  lock: '锁定变更',
  status: '状态调整',
  archive: '完工归档',
  restore: '恢复',
  receive: '收货',
  accept: '接模',
  arrive: '收到还模',
  return: '归还',
}
export const format = (x: unknown) =>
  x == null || x === ''
    ? '—'
    : typeof x === 'number'
      ? x.toLocaleString('zh-CN', { maximumFractionDigits: 5 })
      : String(x)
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
  if (r.left <= 0) return r.left < 0 ? '超啤' : '待完工'
  return r.status
}
export function pending(r: Line) {
  return r.status === '待核' || r.slot?.blocked || (r.slot && r.slot.level !== '可接')
}
export function raw(r: Line, key: string): unknown {
  if (key === 'status') return lineStatus(r)
  if (key === 'setup') return r.slot?.setup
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
