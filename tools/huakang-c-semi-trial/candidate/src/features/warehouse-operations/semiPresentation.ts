import type { InjectionKey, Ref } from 'vue'
import type { WarehouseDocument } from '@/api/warehouseOperations'
import type { SemiMasterKind, SemiPartnerType } from '@/api/semiMaster'

export const semiSearchKey: InjectionKey<Ref<string>> = Symbol('semi-warehouse-search')
export const semiMasterLabels: Record<SemiMasterKind, string> = { PRODUCT: '产品', PROCESS_STATE: '加工状态', UNIT: '计量单位', PARTNER: '往来单位' }
export const semiPartnerLabels: Record<SemiPartnerType, string> = { EXTERNAL_PROCESSOR: '外发加工厂', INTERNAL_WORKSHOP: '内部车间', PACKAGING: '包装部门', SOURCE_DEPT: '来单部门' }
export const semiVoucher = (value?: string, replacement = '') => (value || '')
  .replace(/\b(?:(?:SF|FB)-(?:[0-9a-f]{20}|[0-9a-f]{22})|(?:SM|SL|SI)-(?:[0-9a-f]{22}|[0-9a-f]{32}))(?![\w-])/gi, replacement).replace(/\+08:00\b/g, '').trim()
export const semiReleaseFields = [
  ['source_department', '来单部门'], ['contract_no', '合同号'], ['style_no', '货号 / 款号'], ['processor_name', '默认加工厂'],
] as const

export function semiDocumentTitle(row: WarehouseDocument) {
  const data = row.data
  return [semiVoucher(data.source_no) || row.business_date, data.item_name || row.batch_snapshot?.item_name,
    data.quantity && `${data.quantity} ${data.unit || row.batch_snapshot?.unit || ''}`].filter(Boolean).join(' · ')
}

export function semiMatches(text: string, query: string) {
  const haystack = text.toLocaleLowerCase()
  return query.trim().toLocaleLowerCase().split(/\s+/).every(word => haystack.includes(word))
}

export function semiDocumentSearch(row: WarehouseDocument) {
  const d = row.data
  return [semiVoucher(d.source_no), d.source_line, d.production_no, d.item_code, d.item_name, d.process_state, d.part, d.label_code,
    d.source_department, d.contract_no, d.style_no, d.processor_name, d.counterparty, d.lot, d.location, d.arrival_source_no, d.arrival_source_line, ...(d.processing_allocations||[]).flatMap(line=>[line.source_no,line.source_line,line.item_code]), row.batch_snapshot?.item_name, row.batch_snapshot?.process_state, row.batch_snapshot?.lot, d.reason, d.responsible_person, row.actor_name]
    .filter(Boolean).join(' ').toLocaleLowerCase()
}
