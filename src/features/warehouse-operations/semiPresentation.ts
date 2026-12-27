import { paperKey as semiIdentityKey } from './semiPaper'
import type { InjectionKey, Ref } from 'vue'
import type { WarehouseBatch, WarehouseDocument } from '@/api/warehouseOperations'
import type { SemiMasterKind, SemiMasterRecord, SemiPartnerType } from '@/api/semiMaster'

export const semiSearchKey: InjectionKey<Ref<string>> = Symbol('semi-warehouse-search')
export const semiMasterLabels: Record<SemiMasterKind, string> = {
  PRODUCT: '产品',
  PROCESS_STATE: '加工状态',
  UNIT: '计量单位',
  PARTNER: '往来单位',
}
export const semiPartnerLabels: Record<SemiPartnerType, string> = {
  EXTERNAL_PROCESSOR: '外发加工厂',
  INTERNAL_WORKSHOP: '内部车间',
  PACKAGING: '包装部门',
  SOURCE_DEPT: '来单部门',
}
export const semiVoucher = (value?: string, replacement = '') =>
  (value || '')
    .replace(
      /\b(?:(?:SF|FB)-(?:[0-9a-f]{20}|[0-9a-f]{22})|(?:SM|SL|SI)-(?:[0-9a-f]{22}|[0-9a-f]{32}))(?![\w-])/gi,
      replacement,
    )
    .replace(/\+08:00\b/g, '')
    .trim()
// Source version is metadata, not the paper number or employee-entered reason.
export function semiSourceVersion(data: Pick<WarehouseDocument['data'], 'source_system' | 'source_version'>) {
  return data.source_system === 'OPENING_CARRY' && data.source_version === 'cutoff'
    ? '期初截止承接'
    : semiVoucher(data.source_version)
}
export const semiReleaseFields = [
  ['source_department', '来单部门'],
  ['contract_no', '合同号'],
  ['style_no', '货号 / 款号'],
  ['processor_name', '默认加工厂'],
] as const

// A hold or location check changes a status only. Its frozen scope is distinct
// from the zero document movement and must never be inferred from today's stock.
export function semiControlScope(row: WarehouseDocument) {
  const kind = row.kind === 'CORRECTION' ? row.data.reversed_kind : row.kind
  if (!kind || !['STOCK_HOLD', 'STOCK_RELEASE', 'QUALITY', 'LOCATION_BIND'].includes(kind)) return ''
  const batch = row.batch_snapshot
  const amount = batch?.quantity
  const unit = batch?.unit || row.data.unit
  return amount && unit ? '涉及 ' + amount + ' ' + unit : '库存数量不变'
}

export function semiDocumentAmount(row: WarehouseDocument) {
  const data = row.data
  return (
    semiControlScope(row) ||
    (data.quantity ? [data.quantity, data.unit || row.batch_snapshot?.unit].filter(Boolean).join(' ') : '')
  )
}

export function semiDocumentProduct(row: WarehouseDocument) {
  const name = row.data.item_name || row.batch_snapshot?.item_name
  const part = row.data.part || row.semi_part || row.batch_snapshot?.part || row.batch_snapshot?.semi_origin?.part
  return [name, part && !name?.includes(part) ? part : ''].filter(Boolean).join(' · ')
}
export function semiDocumentTitle(row: WarehouseDocument) {
  const data = row.data
  return [semiVoucher(data.source_no) || row.business_date, semiDocumentProduct(row), semiDocumentAmount(row)]
    .filter(Boolean)
    .join(' · ')
}

export function semiBatchSource(batch: WarehouseBatch) {
  const paper = semiVoucher(batch.source_no)
  const origin = batch.semi_origin
  if (!paper || !origin?.line) return paper
  return paper + ' · ' + (origin.automatic ? '序号 ' : '行 ') + semiVoucher(origin.line)
}
export function semiBatchProduct(batch: WarehouseBatch) {
  return [batch.item_name, batch.semi_origin?.part].filter(Boolean).join(' · ')
}
export function semiBatchSearch(batch: WarehouseBatch) {
  const origin = batch.semi_origin
  return [
    batch.item_name,
    batch.item_code,
    origin?.part,
    origin?.label_code,
    batch.lot,
    semiVoucher(batch.source_no),
    origin?.line,
    batch.production_no,
    batch.process_state,
    batch.counterparty,
    batch.warehouse_name,
    batch.location_label || batch.location,
  ]
    .filter(Boolean)
    .join(' ')
}

export { semiIdentityKey }

export function semiCatalogIssue(records: SemiMasterRecord[], kind: SemiMasterKind, value?: string, part?: string) {
  if (!value) return ''
  const key = semiIdentityKey(value)
  const names = (row: SemiMasterRecord) =>
    row.kind === 'PRODUCT' ? [row.code] : [row.name, row.code, row.ledger_name, ...(row.aliases || [])]
  const options = records.filter((r) => r.kind === kind)
  const exact = options.filter((r) => names(r).includes(value))
  const matched = exact.length ? exact : options.filter((r) => names(r).some((n) => n && semiIdentityKey(n) === key))
  if (!matched.length) return ''
  if (matched.every((r) => r.status !== 'ACTIVE')) return semiMasterLabels[kind] + '已停用，请核对原资料'
  if (kind !== 'PARTNER' && matched.length > 1) return semiMasterLabels[kind] + '对应多份资料，请核对编码'
  const product = matched[0]
  if (kind === 'PRODUCT' && part && product?.part && semiIdentityKey(product.part) !== semiIdentityKey(part))
    return product.code + ' 已登记为「' + product.part + '」，请核对部位和编码'
  return ''
}

export function semiMaterialIssue(
  records: SemiMasterRecord[],
  row: {
    item_code?: string
    process_state?: string
    unit?: string
    counterparty?: string
    part?: string
    release_id?: string
  },
  originalUnit?: string,
) {
  return (
    semiCatalogIssue(records, 'PRODUCT', row.item_code, row.release_id ? undefined : row.part) ||
    semiCatalogIssue(records, 'PROCESS_STATE', row.process_state) ||
    (row.unit !== originalUnit && semiCatalogIssue(records, 'UNIT', row.unit)) ||
    semiCatalogIssue(records, 'PARTNER', row.counterparty)
  )
}

export function semiMatches(text: string, query: string) {
  const haystack = text.normalize('NFKC').toLocaleLowerCase()
  return query
    .normalize('NFKC')
    .trim()
    .toLocaleLowerCase()
    .split(/\s+/)
    .every((word) => haystack.includes(word))
}

export function semiDocumentSearch(row: WarehouseDocument) {
  const d = row.data
  return [
    semiVoucher(d.source_no),
    d.source_line,
    d.production_no,
    d.item_code,
    d.item_name,
    d.process_state,
    d.part,
    row.semi_part,
    row.batch_snapshot?.semi_origin?.part,
    d.label_code,
    d.source_department,
    d.contract_no,
    d.style_no,
    d.processor_name,
    d.counterparty,
    d.lot,
    d.location,
    d.arrival_source_no,
    d.arrival_source_line,
    ...(d.processing_allocations || []).flatMap((line) => [line.source_no, line.source_line, line.item_code]),
    row.batch_snapshot?.item_name,
    row.batch_snapshot?.process_state,
    row.batch_snapshot?.lot,
    d.reason,
    d.responsible_person,
    row.actor_name,
  ]
    .filter(Boolean)
    .join(' ')
    .toLocaleLowerCase()
}

export function semiLogSubject(row: WarehouseDocument) {
  const meta = row.data.source_meta
  const name = semiVoucher(semiDocumentProduct(row))
  if (name) return name
  if (!meta) return ''
  if (meta.kind.startsWith('STOCKTAKE_')) return '盘点单'
  if (meta.kind.startsWith('PERIOD_')) return meta.kind === 'PERIOD_CUTOFF' ? '截账设置' : '月结'
  if (meta.kind === 'F3_PROCESS_GROUP') return '加工点收 ' + (meta.group_point_ids?.length || 0) + ' 行'
  if (meta.kind.startsWith('F3_CARRY_') || meta.kind === 'F3_OPEN_FEE') return '期初承接'
  return ''
}

export function semiLogReference(row: WarehouseDocument) {
  const d = row.data
  const ref = semiVoucher(d.source_no || d.source_meta?.reference || d.task_close_voucher)
  if (!ref || ref === semiLogSubject(row) || (d.source_meta?.kind.startsWith('MASTER_') && semiLogSubject(row)))
    return ''
  return [ref, d.source_line].filter(Boolean).join(' / ')
}

export function semiLogReferenceLabel(row: WarehouseDocument) {
  if (row.kind.startsWith('STOCKTAKE_')) return '盘点单号'
  if (row.kind === 'PERIOD_CUTOFF') return '开始按此截账'
  if (row.kind.startsWith('PERIOD_')) return '核算月份'
  if (row.kind.endsWith('_IMPORT')) return '导入批次'
  return '原始凭证'
}
