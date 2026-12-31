import type { AssetDepartment, QuickAsset, QuickTarget, QuickTargetRef } from '@/api/cartonQuickAssets'
import { grantAllowsPermission, type useAuthStore } from '@/stores/auth'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { formatBusinessDateTime } from '@/lib/dateTime'

export type QuickAudience = 'sales' | 'warehouse' | 'supplier'
type Auth = ReturnType<typeof useAuthStore>
export const internalDepartments: AssetDepartment[] = ['sales-business', 'pmc-warehouse', 'carton']
const warehouseDepartments = ['pmc-warehouse', 'carton'] as const
export const departmentLabel: Record<AssetDepartment, string> = { 'sales-business': '业务部', 'pmc-warehouse': '仓库', carton: '纸箱部', supplier: '东康' }
export const quickStatusLabel: Record<string, string> = { DRAFT: '初稿', PENDING: '待确认', READY: '已确认', HISTORY: '历史版本', UNCLASSIFIED: '待分类' }
const explicitSources = ['override', 'user_override', 'inactive_permission', 'inactive_account']
const matches = (granted: string, requested: string) => granted === '*' || granted === requested

/** UI affordance only. Server canonical authorization remains authoritative. */
export function canQuickAsset(auth: Auth, factory: string, department: AssetDepartment, action: 'read' | 'manage' | 'confirm') {
  if (!factory || factory === 'ALL' || !auth.currentUser) return false
  if (department === 'supplier' && action === 'confirm') return false
  const code = 'carton_asset:' + action
  const access = (auth.effectiveAccess ?? []).filter(x => x.permission_code === code)
  const matching = access.filter(x => matches(x.factory_id, factory) && matches(x.department, department))
  if (matching.some(x => (x.effect === 'deny' || x.allowed === false) && explicitSources.includes(x.source_type))) return false
  if (!auth.hasEffectiveAccessSnapshot || !access.length) return false
  if (department === 'supplier' && !auth.can(action === 'manage' ? 'carton_supplier:edit' : 'carton_supplier:read', factory, '*')) return false
  const admin = (auth.grants ?? []).some(g => (g.role_code === 'admin' || g.role_id === 'admin') && g.factory_id === '*' && ['*', 'system'].includes(g.department) && (!g.factory_ceiling || g.factory_ceiling.includes(factory)))
  if (admin) return auth.can(code, factory, department)
  if (action === 'read' && department !== 'supplier'
    && auth.grants.some(g => g.role_id === 'position_shipping_admin' && g.factory_id === factory && g.permissions.includes(code))
    && matching.some(x => x.factory_id === factory && x.department === department && x.effect === 'allow' && x.allowed !== false)) {
    return auth.can(code, factory, department)
  }
  // As on the server, supplier global overrides cannot establish an internal
  // department. Nor may a position's function bundle impersonate other depts.
  if (matching.some(x => x.effect === 'allow' && x.allowed !== false && ['override', 'user_override'].includes(x.source_type)
    && (department === 'supplier' || x.department === department))) return true
  return auth.can(code, factory, department) && (auth.grants ?? []).some(g => (
    g.department === '*' || g.department === department || department === 'pmc-warehouse' && g.department === 'warehouse'
  ) && grantAllowsPermission(g, code, factory, department))
}
export function uploadDepartments(auth: Auth, factory: string, audience: QuickAudience) {
  return (audience === 'supplier' ? ['supplier' as const] : internalDepartments).filter(d => canQuickAsset(auth, factory, d, 'manage'))
}
export function canBindWarehouseSchedule(auth: Auth, factory: string, department: AssetDepartment | '') {
  return (department === 'pmc-warehouse' || department === 'carton')
    && canQuickAsset(auth, factory, department, 'manage')
    && warehouseDepartments.some(value => auth.can('carton_procurement:read', factory, value))
}
export function warehouseBindingDepartment(auth: Auth, factory: string) {
  return warehouseDepartments.find(department => canBindWarehouseSchedule(auth, factory, department))
}
export function viewerKey(auth: Auth) {
  return JSON.stringify([auth.currentUser?.id, auth.currentUser?.identity?.employment_epoch, auth.authorizationVersion, getAuthenticationGeneration()])
}
export function targetRef(target: QuickTarget): QuickTargetRef {
  return { kind: target.kind, id: target.id, sheet: target.sheet, row: target.row, fingerprint: target.fingerprint }
}
export function targetLabel(target: Pick<QuickTarget, 'kind' | 'contract_no' | 'item_no' | 'customer_name' | 'sheet' | 'row' | 'order_no'>) {
  const type = { REGULAR: '采购单（已建单）', SCHEDULE: '业务排期（采购前可关联）', SAMPLE: '样板', MISC: '杂单' }[target.kind]
  return [type, ['SAMPLE', 'MISC'].includes(target.kind) ? target.order_no : '', target.contract_no, target.customer_name, target.item_no, target.kind === 'SCHEDULE' ? `${target.sheet} 第${target.row}行` : ''].filter(Boolean).join(' · ')
}
export function warehouseTargetLabel(target: QuickTarget) {
  if (target.kind === 'REGULAR') {
    return ['已建单', target.order_no, target.contract_no, target.customer_name, target.item_no].filter(Boolean).join(' · ')
  }
  if (target.kind !== 'SCHEDULE') return targetLabel(target)
  const states = { PENDING: '待建单', EXTERNAL: '外部已下单', REVIEW: '待核对' }
  return [states[target.schedule_state || 'PENDING'], target.contract_no, target.customer_name, target.item_no,
    `${target.sheet} 第${target.row}行`].filter(Boolean).join(' · ')
}
export function targetPurchaseReferences(target: Pick<QuickTarget, 'kind' | 'customer_po' | 'schedule_po' | 'schedule_so'>) {
  if (target.kind === 'SCHEDULE') {
    return [target.schedule_po && `PO ${target.schedule_po}`, target.schedule_so && `SO ${target.schedule_so}`].filter(Boolean).join(' · ')
  }
  return target.customer_po ? `PO ${target.customer_po}` : ''
}
export function boundTargetLabel(target: QuickAsset['targets'][number]) {
  return [targetLabel(target), target.kind === 'SCHEDULE' && targetPurchaseReferences(target)].filter(Boolean).join(' · ')
}
export function matchesTargetSearch(target: QuickTarget, query: string) {
  return [target.customer_name, target.contract_no, target.customer_po, target.schedule_po, target.schedule_so,
    target.item_no, target.order_no, targetOrderTime(target)].join(' ').toLowerCase().includes(query.trim().toLowerCase())
}
export function targetOrderTime(target: Pick<QuickTarget, 'kind' | 'ordered_at'>) {
  return ['SAMPLE', 'MISC'].includes(target.kind) ? `下单时间：${formatBusinessDateTime(target.ordered_at, { fallback: '未记录' })}` : ''
}
function filenameStem(value: string) {
  return value.normalize('NFKC').replace(/\.[^.]+$/, '').trim()
    .replace(/[ _-]*(?:shipping[ _-]*marks?|carton[ _-]*marks?|箱唛|初稿|待确认|已确认|打印版|正唛|侧唛|照片|图片|front|side)(?:[ _-]*\(?\d+\)?)?$/i, '')
}
export function suggestedContract(value: string, filename = false) {
  const text = value.normalize('NFKC')
  const explicit = [...text.matchAll(/(?:合同(?:编号|号)?|CONTRACT\s*(?:NO\.?|NUMBER|#)?)\s*[:：#]?\s*([A-Za-z0-9][A-Za-z0-9./_-]{3,127})/gi)].map(x => x[1]!)
  if (filename) {
    const stem = filenameStem(text)
    const token = stem.match(/^(?:\d{6,20}|[A-Za-z]{1,12}[-/][A-Za-z0-9][A-Za-z0-9./_-]{2,80})$/)?.[0]
    if (token) explicit.push(token)
  }
  const unique = [...new Map(explicit.map(x => [x.toUpperCase(), x])).values()]
  return unique.length === 1 ? unique[0]! : ''
}
export function mayNameMultipleContracts(filename: string) {
  return (filenameStem(filename).match(/[A-Z0-9./-]{5,}/gi)?.length ?? 0) > 1
}
export function filenameContractMatches(filename: string, knownContracts: string[]) {
  const original = filename.normalize('NFKC').replace(/\.[^.]+$/, '').trim().toUpperCase()
  const stem = filenameStem(filename).toUpperCase()
  const found = new Map<string, string>()
  for (const contract of knownContracts) {
    const token = contract.normalize('NFKC').trim().toUpperCase()
    if (token.length >= 5 && token === original) {
      found.set(token, contract)
      continue
    }
    if (token.length < 5 || !stem.includes(token) || found.has(token)) continue
    const escaped = token.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    if (new RegExp(`(?:^|[^A-Z0-9./-])${escaped}(?=$|[^A-Z0-9./-])`).test(stem)) found.set(token, contract)
  }
  return [...found.values()].sort()
}
export function responseStatus(cause: unknown): number | undefined {
  return (cause as { response?: { status?: number } } | null)?.response?.status
}
