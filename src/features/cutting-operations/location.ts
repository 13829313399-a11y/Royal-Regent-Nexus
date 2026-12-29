import { computed, inject, watch } from 'vue'
import { onBeforeRouteUpdate, routeLocationKey, type LocationQuery, type RouteLocationRaw, type Router } from 'vue-router'
import { CUTTING_BASE, CUTTING_FACTORY } from './navigation'
import type { TaskRow } from './workspaceApi'

export type FocusKind = 'task' | 'issue' | 'report' | 'usage' | 'warehouse' | 'cost_event'
export type ReportingView = 'tasks' | 'records' | 'parts' | 'external' | 'handover'
export type CostSubview = 'orders'|'issues'|'allocation'|'pending'|'history'
export const scheduleBuckets = { all:'总订单', scheduled:'已排期', unscheduled:'未排期', partial:'部分排期' } as const
export type ScheduleBucket = keyof typeof scheduleBuckets
export interface CuttingLocation { lineId: string; month?: string; day?: string; taskDay?: string; kind?: FocusKind; id?: string; costView?: CostSubview; reportingView?: ReportingView }
const kinds: FocusKind[] = ['task', 'issue', 'report', 'usage', 'warehouse', 'cost_event']
const scalar = (value: unknown) => typeof value === 'string' && value.length <= 200 && !/[\x00-\x1f]/.test(value) ? value : ''
export function cuttingQueryDay(value: unknown) {
  const day = scalar(value)
  return /^\d{4}-\d{2}-\d{2}$/.test(day) && Number.isFinite(Date.parse(day)) && new Date(day).toISOString().slice(0,10) === day ? day : undefined
}
export function readInventoryOrderView(query?: LocationQuery) {
  if (!query || query.factory !== CUTTING_FACTORY || query.view !== 'orders') return
  const material = scalar(query.material)
  if (query.material !== undefined && !/^[0-9a-f]{64}$/.test(material)) return
  return { material: material || undefined, day: cuttingQueryDay(query.day) }
}
export function cuttingInventoryDestination(view?: 'orders', day?: string, material?: string) {
  return { path: `${CUTTING_BASE}/materials`, query: { factory: CUTTING_FACTORY, view, day, material } }
}
export type StockFilters = { q: string; page: number; positive_only?: true }
export type OrderStockFilters = { q: string; page: number; day: string; execution: string }
function inventoryPage(value: unknown) {
  const page = Number(scalar(value))
  return Number.isInteger(page) && page > 0 && page <= 2147483647 ? page : 1
}
function inventoryKeyword(value: unknown) {
  const keyword = scalar(value)
  return keyword.length <= 80 ? keyword : ''
}
export function readScheduleBucket(query?: LocationQuery) {
  const bucket=query?.schedule_bucket
  if(query?.factory===CUTTING_FACTORY&&typeof bucket==='string'&&Object.hasOwn(scheduleBuckets,bucket)){
    return {bucket:bucket as ScheduleBucket,q:readScheduleKeyword(query)}
  }
}
export function readScheduleKeyword(query?: LocationQuery) {
  return query?.factory===CUTTING_FACTORY ? inventoryKeyword(query.schedule_q) : ''
}
export function scheduleWorkbenchQuery(query:LocationQuery,appliedKeyword=readScheduleKeyword(query)) {
  if(query.factory!==CUTTING_FACTORY)return
  const day=cuttingQueryDay(query.task_day)??cuttingQueryDay(query.day)
  const keyword=inventoryKeyword(appliedKeyword)
  return {...(day?{day}:{}),...(keyword?{schedule_q:keyword}:{})}
}
export function readStockFilters(query?: LocationQuery): StockFilters {
  if (query?.factory !== CUTTING_FACTORY) return { q: '', page: 1 }
  return { q: inventoryKeyword(query.stock_q), page: inventoryPage(query.stock_page),
    ...(query.stock_positive==='1'?{positive_only:true as const}:{}) }
}
export function readOrderStockFilters(query: LocationQuery | undefined, day: string): OrderStockFilters {
  const execution = query?.order_execution
  return { q: inventoryKeyword(query?.order_q), page: inventoryPage(query?.order_page), day,
    execution: execution === 'internal' || execution === 'outsourced' ? execution : '' }
}
export function stockInventoryLocation(home: StockFilters, material?: string, orders?: OrderStockFilters) {
  const to = cuttingInventoryDestination(orders ? 'orders' : undefined, orders?.day, material)
  return { ...to, query: { ...to.query, stock_q: home.q || undefined, stock_page: home.page > 1 ? String(home.page) : undefined,
    stock_positive: home.positive_only ? '1' : undefined,
    order_q: orders?.q || undefined, order_execution: orders?.execution || undefined,
    order_page: orders && orders.page > 1 ? String(orders.page) : undefined } }
}
const stockLocationUpdates=new WeakMap<Router,Promise<void>>()
function queueStockLocation(router:Router|undefined,update:(query:LocationQuery)=>RouteLocationRaw|undefined,mode:'push'|'replace'){
  if(!router)return
  // Serialize explicit navigation and both panes' URL updates so a read cannot cancel an in-flight click.
  const apply=async()=>{
    const current=router.currentRoute.value
    if(current.path!==`${CUTTING_BASE}/materials`||current.query.factory!==CUTTING_FACTORY)return
    if(mode==='replace'&&current.query.line_id)return
    const to=update(current.query)
    if(to&&router.resolve(to).fullPath!==current.fullPath)await router[mode](to)
  }
  const queue=stockLocationUpdates.get(router)??Promise.resolve()
  const pending=queue.then(apply,apply)
  stockLocationUpdates.set(router,pending)
  const release=()=>{if(stockLocationUpdates.get(router)===pending)stockLocationUpdates.delete(router)}
  void pending.then(release,release)
}
export function replaceStockLocation(router:Router|undefined,update:(query:LocationQuery)=>RouteLocationRaw|undefined){
  queueStockLocation(router,update,'replace')
}
export function navigateStockLocation(router:Router|undefined,target:(query:LocationQuery)=>RouteLocationRaw|undefined){
  queueStockLocation(router,target,'push')
}
export interface TaskFilters { day: string; q: string; execution: string; scope: string }
export interface TaskListPosition extends TaskFilters { page: number }
export function reportingTaskFilters(query: LocationQuery, defaultDay: string): TaskFilters {
  const keyword = scalar(query.task_q)
  const execution = query.task_execution
  // Old bookmarks used the separate unplanned activity tab.
  const scope = query.task_scope === 'history' ? 'reported' : query.task_scope
  return {
    day: cuttingQueryDay(query.task_query_day) ?? cuttingQueryDay(query.task_day) ?? cuttingQueryDay(query.day) ?? defaultDay,
    q: keyword.length <= 80 ? keyword : '',
    execution: execution === 'internal' || execution === 'outsourced' ? execution : '',
    scope: scope === 'advance' || scope === 'orders' ? 'orders' : scope === 'reported' || scope === 'unreported' || scope === 'acceptance' || scope === 'handover' || scope === 'abnormal' ? scope : 'daily',
  }
}
export function sameTaskFilters(left: TaskFilters, right: TaskFilters) {
  return left.day === right.day && left.q === right.q && left.execution === right.execution && left.scope === right.scope
}
export function workbenchTaskPage(value: unknown) {
  const page = Number(scalar(value))
  return Number.isSafeInteger(page) && page > 0 && page <= 2147483647 ? page : 1
}
export function workbenchOrderQuery(value: unknown) {
  const keyword = scalar(value)
  return keyword.length <= 80 ? keyword : ''
}
export function workbenchListQuery(position: TaskListPosition, orderQuery: string) {
  return {
    day: position.day, task_q: position.q || undefined, task_execution: position.execution || undefined,
    task_scope: position.scope === 'daily' ? undefined : position.scope,
    task_page: position.page > 1 ? String(position.page) : undefined, workbench_q: orderQuery || undefined,
  }
}
export function workbenchOrigin(position: TaskListPosition, orderQuery: string) {
  const filters = workbenchListQuery(position, orderQuery)
  return { origin_day: filters.day, origin_q: filters.task_q, origin_execution: filters.task_execution,
    origin_scope: filters.task_scope, origin_page: filters.task_page, origin_order_q: filters.workbench_q }
}
export function readWorkbenchOrigin(query?: LocationQuery) {
  const day = cuttingQueryDay(query?.origin_day)
  if (!query || query.factory !== CUTTING_FACTORY || !day) return
  const filters = reportingTaskFilters({ task_q: query.origin_q, task_execution: query.origin_execution, task_scope: query.origin_scope }, day)
  return { position: { ...filters, page: workbenchTaskPage(query.origin_page) }, orderQuery: workbenchOrderQuery(query.origin_order_q) }
}
export function carryWorkbenchOrigin(query?: LocationQuery) {
  const origin = readWorkbenchOrigin(query)
  return origin && workbenchOrigin(origin.position, origin.orderQuery)
}
export function workbenchReturn(query?: LocationQuery) {
  const origin = readWorkbenchOrigin(query)
  if (origin) return { path: `${CUTTING_BASE}/dashboard`, query: { factory: CUTTING_FACTORY,
    ...workbenchListQuery(origin.position, origin.orderQuery) }, hash: '#cutting-workbench-tasks' }
}
export function taskReportDestination(row: TaskRow, date: string, quick = false) {
  const document = quick ? row.daily_document_id : undefined
  const target = cuttingDestination(row.line_id, date.slice(0, 7), 'reporting', document ? 'report' : 'task', document ?? row.task_id)
  return { ...target, query: { ...target.query, day: date, task_day: date,
    ...(quick ? { quick_report: '1', quick_reported: row.reported ? '1' : undefined } : {}) } }
}
export function readCuttingLocation(query: LocationQuery): CuttingLocation | undefined {
  const lineId = scalar(query.line_id)
  if (query.factory !== CUTTING_FACTORY || !lineId) return
  const kind = scalar(query.focus_kind) as FocusKind, id = scalar(query.focus_id)
  const month = typeof query.month === 'string' && /^\d{4}-(0[1-9]|1[0-2])$/.test(query.month) ? query.month : undefined
  const day=cuttingQueryDay(query.day), taskDay=cuttingQueryDay(query.task_day)
  const costView=typeof query.cost_view==='string'&&['orders','issues','allocation','pending','history'].includes(query.cost_view)?query.cost_view as CostSubview:undefined
  const view = query.reporting_view
  const reportingView = view === 'tasks' || view === 'records' || view === 'parts' || view === 'external' || view === 'handover' ? view : undefined
  return { lineId, month, ...(day?{day}:{}), ...(taskDay?{taskDay}:{}), ...(costView?{costView}:{}), ...(reportingView?{reportingView}:{}), ...(kinds.includes(kind) && id ? { kind, id } : {}) }
}
export function cuttingDestination(lineId: string, month: string, workspace: string, kind?: FocusKind, id?: string) {
  const path = ['planning', 'reporting', 'materials', 'costs', 'closing'].includes(workspace) ? workspace : 'closing'
  return { path: `${CUTTING_BASE}/${path}`, query: { factory: CUTTING_FACTORY, line_id: lineId, month,
    ...(kind && id ? { focus_kind: kind, focus_id: id } : {}) } }
}
export function useCuttingLocation(discard: () => boolean, reload: () => void, presentationOnly?: (path: string) => boolean, reloadKey?: () => unknown) {
  const route = inject(routeLocationKey, undefined)
  const location = computed(() => route ? readCuttingLocation(route.query) : undefined)
  if (route) {
    const path = route.path
    onBeforeRouteUpdate((to, from) => to.fullPath === from.fullPath || presentationOnly?.(to.fullPath) || discard())
    watch(reloadKey ?? (() => route.fullPath), () => { if (route.path === path) reload() })
  }
  return location
}
