import type { WarehouseBatch, WarehouseDocument } from '@/api/warehouseOperations'
import { fabricOperationLabel, isStockPolicyOperation, isSubcontractRawReturn, isSubcontractSend, qualityLabels } from './operations'
import { stockStatusLabels } from './fabricApprovalLinks'

export function operationTime(value: string) {
  if (!value) return ''
  const date = new Date(/(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : `${value.replace(' ', 'T')}+08:00`)
  return Number.isNaN(date.getTime()) ? '' : new Intl.DateTimeFormat('sv-SE', {
    timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
  }).format(date)
}
type ActivityPrice = { unit_price?: string; currency?: string; price_unit?: string }
type StockStatus = keyof typeof stockStatusLabels
type ActivityBatch = Pick<WarehouseBatch, 'item_name' | 'item_code'>

const lossKinds = [
  ['raw_loss', '原料损耗'], ['rework_loss', '返工损耗'], ['shortfalls', '产物少回'],
] as const

export function activityMaterial(row: WarehouseDocument, batches?: ReadonlyMap<string, ActivityBatch>) {
  const lossParts = lossKinds.flatMap(([key]) => row.data.subcontract_loss?.[key] ?? [])
  const batch = row.batch_snapshot ?? batches?.get(row.data.batch_id)
  const lossNames = [...new Set(lossParts.map(part => part.item_name || batches?.get(part.batch_id ?? part.stock_id ?? '')?.item_name).filter(Boolean))]
  const lossCodes = [...new Set(lossParts.map(part => batches?.get(part.batch_id ?? part.stock_id ?? '')?.item_code).filter(Boolean))]
  const itemName = row.kind === 'SUB_LOSS' && row.data.item_name === '委外损耗出库' ? '' : row.data.item_name
  return {
    name: itemName || batch?.item_name || lossNames.join('、') || '未记录物料名称',
    code: row.data.item_code || batch?.item_code || lossCodes.join('、'),
  }
}

export function activityLabel(row: WarehouseDocument, rawSends?: ReadonlySet<string>) {
  if (isSubcontractRawReturn(row, rawSends)) return '委外原料退回'
  if (isSubcontractSend(row)) return '委外原料实发'
  if (row.kind === 'RECEIPT' && row.read_only) return '采购实收入库 · 批次'
  return fabricOperationLabel(row.kind)
}
export function activitySummary(row: WarehouseDocument) {
  const data = row.data as typeof row.data & {
    book_quantity?: string; actual_quantity?: string
    action?: 'STATUS' | 'PRICE'; inventory_status?: StockStatus; valuation_override?: ActivityPrice
  }
  const place = row.batch_snapshot?.location || '未记录'
  const unit = data.unit || row.batch_snapshot?.unit || ''
  const quantity = data.quantity ? [data.quantity, unit].filter(Boolean).join(' ') : ''
  const kind = String(row.kind)

  if (isStockPolicyOperation(kind)) {
    const price = data.valuation_override
    const priced = price?.unit_price ? [price.unit_price, price.currency].filter(Boolean).join(' ') + (price.price_unit ? ' / ' + price.price_unit : '') : ''
    if (data.action === 'PRICE') return priced ? '更正库存单价 · ' + priced : '更正库存单价'
    const status = data.inventory_status && stockStatusLabels[data.inventory_status]
    if (status) return ['库存状态变更为' + status, priced && '减值后单价 ' + priced].filter(Boolean).join(' · ')
    return '已登记库存状态或单价变更'
  }
  if (kind === 'SUB_LOSS') {
    const lines = lossKinds.flatMap(([key, label]) => (data.subcontract_loss?.[key] ?? []).map(part =>
      [label, part.item_name, part.quantity, part.unit].filter(Boolean).join(' '),
    ))
    return [lines.length ? lines.join('；') : ['委外损耗出库', quantity].filter(Boolean).join(' '), data.counterparty].filter(Boolean).join(' · ')
  }
  if (kind === 'LOCATION_BIND') return '仓位 ' + place + ' → ' + (data.location || '未记录') + '；数量不变'
  if (kind === 'TRANSFER') return [place + ' → ' + (data.location || '未记录'), ['调仓', quantity].filter(Boolean).join(' ')].join('；')
  if (kind === 'STOCKTAKE') return ['账面 ' + (data.book_quantity ?? '未记录') + ' → 实盘 ' + (data.actual_quantity ?? '未记录'), unit && ' ' + unit, '；差异 ' + (data.quantity || '未记录')].join('')
  if (kind === 'CORRECTION') return ['冲销' + fabricOperationLabel(data.reversed_kind || 'RECEIPT').replace(/^登记/, ''), quantity].filter(Boolean).join(' ') + '；原单保留'
  if (kind === 'QUALITY') return '历史质检：' + (row.batch_snapshot?.quality_status ? qualityLabels[row.batch_snapshot.quality_status] : '未记录') + ' → ' + (qualityLabels[data.quality_status] || '未记录')
  if (kind === 'REQUEST') return ['领料申请', quantity].filter(Boolean).join(' ') + '，登记申请不扣库存'
  if (kind === 'REQUEST_CLOSE') return '关闭领料申请未发余量'
  if (kind === 'CUTTING_REQUEST_REUSE') return '确认领料申请沿用当前裁床计划'
  if (kind === 'SUPPLIER_REPLACEMENT') return [['收到', data.counterparty, '补回'].join(''), quantity].filter(Boolean).join(' ') + (data.location ? ' · ' + data.location : '')
  if (kind === 'SUPPLIER_RETURN') return [data.counterparty ? '退给' + data.counterparty : '退给供应商', quantity].filter(Boolean).join(' ')
  if (kind === 'SUB_REWORK') return [['委外退厂返工', quantity].filter(Boolean).join(' '), data.counterparty].filter(Boolean).join(' · ')

  const action = kind === 'RECEIPT' && quantity ? '实收'
    : kind === 'ISSUE' ? (isSubcontractSend(row) ? '委外原料实发' : '发出')
    : kind === 'RETURN' ? (isSubcontractRawReturn(row) ? '委外原料退回' : '退回')
    : kind === 'OPENING' ? '建立期初'
    : fabricOperationLabel(kind)
  return [[action, quantity].filter(Boolean).join(' '), data.location].filter(Boolean).join(' · ')
}

export interface ActivityFilters { search: string; from: string; to: string; kind: string; actor: string; state: string; dateField: 'OPERATION' | 'BUSINESS'; sort: 'DESC' | 'ASC' }
export function filterActivity(rows: WarehouseDocument[], filters: ActivityFilters, rawSends = new Set(rows.filter(isSubcontractSend).map(row => row.id))) {
  if (filters.from && filters.to && filters.from > filters.to) return []
  const day = (row: WarehouseDocument) => filters.dateField === 'BUSINESS' ? row.business_date : operationTime(row.occurred_at).slice(0, 10)
  const query = filters.search.trim().toLocaleLowerCase()
  return rows.filter(row => (!filters.kind || row.kind === filters.kind) && (!filters.actor || row.actor_name === filters.actor)
    && (!filters.state || Boolean(row.reversed) === (filters.state === 'REVERSED'))
    && (!filters.from || !!day(row) && day(row) >= filters.from) && (!filters.to || !!day(row) && day(row) <= filters.to)
    && (!query || [JSON.stringify(row), activityLabel(row, rawSends), activitySummary(row)].join(' ').toLocaleLowerCase().includes(query)))
    .sort((a, b) => {
      const at = filters.dateField === 'BUSINESS' ? a.business_date : operationTime(a.occurred_at)
      const bt = filters.dateField === 'BUSINESS' ? b.business_date : operationTime(b.occurred_at)
      if (!at || !bt) return at ? -1 : bt ? 1 : a.id.localeCompare(b.id)
      return (bt.localeCompare(at) || b.sequence - a.sequence || b.id.localeCompare(a.id)) * (filters.sort === 'ASC' ? -1 : 1)
    })
}
