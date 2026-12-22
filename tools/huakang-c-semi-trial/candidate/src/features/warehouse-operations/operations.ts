import type { SemiStockControlKind, SupplierReturnPolicy, WarehouseDocument, WarehouseDomain, WarehouseOperationKind, WarehouseQuality } from '@/api/warehouseOperations'
import type { Batch, SubOrder } from '@/api/fabricSubcontract'

export const operationLabels: Record<WarehouseOperationKind, string> = {
  PROCESS_ARRIVAL:'登记外发到厂待点收', UNFINISHED_OPENING:'新增未完清册', UNFINISHED_VOID:'作废未完清册',
  MASTER_LOCATION:'维护仓位', MASTER_LOCATION_BATCH:'批量维护仓位', MASTER_PRODUCT:'维护产品', MASTER_UNIT:'维护单位', MASTER_PROCESS_STATE:'维护加工状态', MASTER_PARTNER:'维护往来单位', SEMI_RELEASE_IMPORT:'放产计划导入', OPENING_IMPORT:'期初导入', STOCKTAKE_DRAFT:'新建盘点草稿', STOCKTAKE_SAVE:'保存盘点草稿', STOCKTAKE_REFRESH:'更新账面重盘', STOCKTAKE_POST:'盘点确认过账', STOCKTAKE_CANCEL:'取消盘点', PERIOD_LOCK:'月结签认', PERIOD_UNLOCK:'月结解锁',
  CUTTING_REQUEST_REUSE: '确认领料申请续用', REQUEST_CLOSE: '关闭申请余量', CUTTING_RECEIPT: '裁床物料签收', CUTTING_RECEIPT_VOID: '撤销裁床签收',
  OPENING: '期初库存', STOCKTAKE: '盘点差异', SEMI_RELEASE: '登记放产明细', SUB_REWORK: '委外退厂返工',
  SUPPLIER_REPLACEMENT: '供应商补回', SUPPLIER_RETURN: '退给供应商', RECEIPT: '登记实收', REQUEST: '登记领料申请', ISSUE: '登记出库', RETURN: '登记退料', TRANSFER: '登记调仓',
  LOCATION_BIND: '核实仓位', QUALITY: '登记质检结论', CORRECTION: '冲销录错单据', TASK: '登记加工任务', PROCESS_SEND: '登记加工发出',
  PROCESS_RETURN: '登记加工回货', PACK_SEND: '登记包装发出', PACK_RECEIVE: '代录包装接收回执',
  DEFECT_RETURN: '登记不良退回', REWORK_SEND: '登记送修', REWORK_RETURN: '登记返修回仓', REWORK_CLOSE: '返修结案',
  TASK_CLOSE: '手动结单', PACK_CLOSE: '差异结案', RELEASE_LINK: '补挂放产明细',
  STOCK_HOLD: '暂停发料', STOCK_RELEASE: '解除暂停', DEFECT_TO_NORMAL: '转回正常库存', DEFECT_SCRAP: '不良报废结案',
}
export const qualityLabels: Record<WarehouseQuality, string> = { PENDING_INSPECTION: '待检', QUALIFIED: '合格', REJECTED: '不合格', HOLD: '暂停' }
export function fabricOperationLabel(kind: WarehouseOperationKind) {
  return kind === 'RECEIPT' ? '入库' : operationLabels[kind]
}
export function semiOperationLabel(kind: WarehouseOperationKind) {
  if (kind === 'OPENING') return '期初入账'
  if (kind === 'STOCKTAKE') return '盘点调整'
  return operationLabels[kind]
}
export function isSubcontractSend(row: WarehouseDocument) {
  return row.kind === 'ISSUE' && row.data.subcontract_stage === 'SEND' && !!row.data.subcontract_order_id
}
export function isSubcontractRawReturn(row: WarehouseDocument, sends?: ReadonlySet<string>) {
  return row.kind === 'RETURN' && (row.data.subcontract_stage === 'RAW_RETURN' || !!sends?.has(row.data.original_id))
}
export function sumQuantities(values: string[]): string {
  const scale = Math.max(0, ...values.map(value => (value.split('.')[1] ?? '').length))
  const sum = values.reduce((total, value) => { const [whole, fraction = ''] = value.split('.'); return total + BigInt(`${whole}${fraction.padEnd(scale, '0')}`) }, 0n)
  const digits = sum.toString().padStart(scale + 1, '0')
  return scale ? `${digits.slice(0, -scale)}.${digits.slice(-scale)}`.replace(/\.?0+$/, '') : digits
}
export function operationsView(domain: WarehouseDomain, section: string, view: string): { stock: boolean; kinds: WarehouseOperationKind[]; actions: WarehouseOperationKind[]; progress?: boolean } | undefined {
  if (section === 'overview') return { stock: false, kinds: [], actions: domain === 'fabric' ? ['REQUEST'] : ['TASK', 'RECEIPT'] }
  if (section === 'activity') return { stock: false, kinds: [], actions: [] }
  if (domain === 'semi' && section === 'exceptions' && view === 'rework') return {
    stock: false, kinds: ['DEFECT_RETURN', 'REWORK_SEND', 'REWORK_RETURN', 'REWORK_CLOSE', 'DEFECT_TO_NORMAL', 'DEFECT_SCRAP'], actions: ['DEFECT_RETURN'],
  }
  if (section === 'exceptions' && view !== 'missing') return { stock: view === 'holds', kinds: view === 'holds' ? [] : ['CORRECTION'], actions: [] }
  if (domain === 'semi' && section === 'receipts' && view === 'pending') return { stock: false, kinds: ['SEMI_RELEASE'], actions: ['SEMI_RELEASE', 'RECEIPT'], progress: true }
  if (domain === 'semi' && section === 'receipts' && view === 'processing') return {
    stock: false, kinds: ['TASK', 'TASK_CLOSE', 'PROCESS_SEND', 'PROCESS_RETURN', 'RETURN'], actions: ['TASK', 'PROCESS_SEND', 'PROCESS_RETURN'],
  }
  if (domain === 'semi' && section === 'receipts' && view !== 'import-review') return {
    stock: false, kinds: ['RECEIPT', 'PROCESS_RETURN'], actions: ['RECEIPT'],
  }
  if (section !== 'inventory') return undefined
  const map: Record<string, { stock: boolean; kinds: WarehouseOperationKind[]; actions: WarehouseOperationKind[] }> = {
    stock: { stock: true, kinds: [], actions: ['ISSUE', 'TRANSFER'] },
    'pending-issues': { stock: false, kinds: ['REQUEST'], actions: domain === 'fabric' ? [] : ['REQUEST', 'ISSUE'] },
    issues: { stock: false, kinds: ['ISSUE'], actions: domain === 'fabric' ? [] : ['ISSUE'] },
    returns: { stock: false, kinds: ['RETURN'], actions: domain === 'fabric' ? [] : ['RETURN'] },
    transfers: { stock: false, kinds: ['TRANSFER'], actions: domain === 'fabric' ? [] : ['TRANSFER'] },
    movements: { stock: false, kinds: [], actions: domain === 'semi' ? ['ISSUE', 'TRANSFER', 'RETURN'] : [] },
    processing: { stock: false, kinds: ['PROCESS_SEND'], actions: ['PROCESS_SEND', 'PROCESS_RETURN'] },
    packaging: { stock: false, kinds: domain === 'semi' ? ['PACK_SEND', 'PACK_RECEIVE', 'PACK_CLOSE', 'RETURN'] : ['PACK_SEND', 'PACK_RECEIVE'], actions: ['PACK_SEND', 'PACK_RECEIVE'] },
  }
  return map[view]
}
export function referenceKinds(kind: WarehouseOperationKind, domain: WarehouseDomain = 'fabric'): WarehouseOperationKind[] {
  if (kind === 'REQUEST_CLOSE') return ['REQUEST']
  if (kind === 'ISSUE') return ['REQUEST']
  if (kind === 'RETURN') return domain === 'semi' ? ['ISSUE', 'PACK_SEND', 'PROCESS_SEND'] : ['ISSUE', 'PACK_SEND']
  if (kind === 'PROCESS_RETURN') return ['PROCESS_SEND']
  if (kind === 'PACK_RECEIVE') return ['PACK_SEND']
  if (kind === 'CORRECTION') return domain === 'semi' ? semiCorrectableKinds
    : ['SUPPLIER_RETURN', 'SUPPLIER_REPLACEMENT', 'RECEIPT', 'ISSUE', 'RETURN', 'TRANSFER', 'PROCESS_SEND', 'PACK_SEND', 'SEMI_RELEASE', 'TASK']
  return []
}
// Display-only exact decimal subtraction. Posting quantities are validated by the server.
export function remaining(total: string, used = '0'): string {
  const parts = [total, used].map(value => value.split('.'))
  const scale = Math.max(...parts.map(part => (part[1] ?? '').length))
  const values = parts.map(part => BigInt(`${part[0] || '0'}${(part[1] ?? '').padEnd(scale, '0')}`))
  const difference = values[0]! - values[1]!
  const sign = difference < 0n ? '-' : ''
  const digits = (difference < 0n ? -difference : difference).toString().padStart(scale + 1, '0')
  return scale ? `${sign}${digits.slice(0, -scale)}.${digits.slice(-scale)}` : `${sign}${digits}`
}

export function pendingHandoffQuantity(row: WarehouseDocument): string | undefined {
  if (row.reversed || row.closed || row.handoff_closed) return undefined
  let pending: string
  if (row.kind === 'PROCESS_SEND') pending = remaining(remaining(row.data.quantity, row.consumed_quantity), row.raw_returned_quantity)
  else if (row.kind === 'PACK_SEND') pending = remaining(remaining(row.data.quantity, row.received_quantity), row.returned_quantity)
  else if (row.kind === 'REWORK_SEND') pending = remaining(row.data.quantity, row.received_quantity)
  else return undefined
  return Number(pending) > 0 ? pending : undefined
}

export function hasProcessingFollowup(row: WarehouseDocument) {
  return row.kind === 'PROCESS_SEND' && !row.reversed && !row.handoff_closed && (!!pendingHandoffQuantity(row) || Number(row.task_pending_output_quantity ?? '0') > 0)
}

export const semiStockControls: SemiStockControlKind[] = ['STOCK_HOLD', 'STOCK_RELEASE', 'DEFECT_TO_NORMAL', 'DEFECT_SCRAP']
export function isSemiStockControl(kind: WarehouseOperationKind | undefined): kind is SemiStockControlKind {
  return !!kind && semiStockControls.includes(kind as SemiStockControlKind)
}
const semiCorrectableKinds: WarehouseOperationKind[] = ['RECEIPT', 'ISSUE', 'RETURN', 'TRANSFER', 'PROCESS_SEND', 'PACK_SEND',
  'SEMI_RELEASE', 'TASK', 'REQUEST', 'PROCESS_RETURN', 'PACK_RECEIVE', 'DEFECT_RETURN', 'REWORK_SEND', 'REWORK_RETURN', 'REWORK_CLOSE', 'TASK_CLOSE', 'PACK_CLOSE', 'OPENING', ...semiStockControls]

export const semiActivityKinds: WarehouseOperationKind[] = ['PROCESS_ARRIVAL','UNFINISHED_OPENING','UNFINISHED_VOID','MASTER_LOCATION','MASTER_LOCATION_BATCH','MASTER_PRODUCT','MASTER_UNIT','MASTER_PROCESS_STATE','MASTER_PARTNER','SEMI_RELEASE_IMPORT','OPENING_IMPORT','STOCKTAKE_DRAFT','STOCKTAKE_SAVE','STOCKTAKE_REFRESH','STOCKTAKE_POST','STOCKTAKE_CANCEL','PERIOD_LOCK','PERIOD_UNLOCK','SEMI_RELEASE', 'TASK', 'RECEIPT', 'REQUEST', 'ISSUE', 'RETURN',
  'TRANSFER', 'PROCESS_SEND', 'PROCESS_RETURN', 'PACK_SEND', 'PACK_RECEIVE', 'DEFECT_RETURN', 'REWORK_SEND', 'REWORK_RETURN',
  'REWORK_CLOSE', 'TASK_CLOSE', 'PACK_CLOSE', 'RELEASE_LINK', 'LOCATION_BIND', ...semiStockControls, 'OPENING', 'STOCKTAKE', 'CORRECTION']
export const semiMovementKinds: WarehouseOperationKind[] = ['RECEIPT', 'ISSUE', 'RETURN', 'TRANSFER', 'CORRECTION',
  'PROCESS_SEND', 'PROCESS_RETURN', 'PACK_SEND', 'PACK_RECEIVE', 'DEFECT_RETURN', 'REWORK_SEND', 'REWORK_RETURN',
  'DEFECT_TO_NORMAL', 'DEFECT_SCRAP', 'OPENING', 'STOCKTAKE']

export function semiCanLink(row: WarehouseDocument) {
  return !row.reversed && !row.data.release_id && (row.kind === 'RECEIPT' || (row.kind === 'DEFECT_RETURN' && !row.data.original_id))
}

export function signedDefectAllowance(row: WarehouseDocument) {
  return remaining(row.received_quantity || '0', row.defect_returned_quantity)
}

export function taskSettlement(row: WarehouseDocument) {
  const inputs = new Map<string, { item: string; state: string; unit: string; quantities: string[] }>()
  for (const line of row.data.settled_input_differences ?? []) if (Number(line.quantity) > 0) {
    const key=JSON.stringify([line.item_code || '',line.process_state,line.unit])
    const group=inputs.get(key) ?? {item:line.item_code || '原料码未留存',state:line.process_state,unit:line.unit,quantities:[]}
    group.quantities.push(line.quantity);inputs.set(key,group)
  }
  const labels = Array.from(inputs.values(), group => `投入差 ${group.item} · ${group.state} · ${sumQuantities(group.quantities)} ${group.unit}`)
  const output = row.data.settled_output_difference ?? row.data.quantity
  if (Number(output) > 0) labels.push(`产出差 ${output} ${row.data.unit}`)
  return (row.data.confirmed === true ? '' : '历史结案（原确认未明）· ') + (labels.length ? labels.join(' · ') : '未记录非零差异')
}
export function semiHandoffActions(row: WarehouseDocument): { kind: WarehouseOperationKind; label: string }[] {
  if (row.reversed || row.read_only) return []
  const actions: { kind: WarehouseOperationKind; label: string }[] = []
  const pending = pendingHandoffQuantity(row)
  if (row.kind === 'PACK_SEND') {
    if (pending) actions.push({ kind: 'PACK_RECEIVE', label: '代录签收' }, { kind: 'RETURN', label: '未签退回' }, { kind: 'PACK_CLOSE', label: '差异结案' })
    if (Number(signedDefectAllowance(row)) > 0) actions.push({ kind: 'DEFECT_RETURN', label: '不良退回' })
  } else if (hasProcessingFollowup(row)) {
    if(row.task_origin!=='EXTERNAL') actions.push({ kind: 'PROCESS_RETURN', label: '加工回货' })
    if (pending) actions.push({ kind: 'RETURN', label: '原物料退回' })
  } else if (row.kind === 'REWORK_SEND' && pending) {
    actions.push({ kind: 'REWORK_RETURN', label: '登记返修回仓' }, { kind: 'REWORK_CLOSE', label: '返修结案' })
  } else if (row.kind === 'TASK' && !row.closed) {
    actions.push({ kind: 'PROCESS_SEND', label: '发出半成品' }, { kind: 'TASK_CLOSE', label: '手动结单' })
  } else if (row.kind === 'ISSUE' && Number(remaining(row.data.quantity, row.returned_quantity)) > 0) {
    actions.push({ kind: 'RETURN', label: '登记退料' })
  }
  if (semiCanLink(row)) actions.push({ kind: 'RELEASE_LINK', label: '补挂放产明细' })
  return actions
}

export function sendableSubcontractInputs(inputs: SubOrder['inputs'], stock: Batch[]) {
  const currentStock = new Map(stock.map(batch => [batch.id, batch]))
  return inputs.flatMap(input => {
    const batch = currentStock.get(input.id)
    const plannedRemainder = remaining(input.planned, input.net_sent ?? input.sent)
    if (!batch?.available || Number(batch.available) <= 0 || Number(plannedRemainder) <= 0) return []
    const max = remaining(plannedRemainder, batch.available).startsWith('-') ? plannedRemainder : batch.available
    return [{ batch, max }]
  })
}
export function hasUnissuedRemainder(row: WarehouseDocument): boolean {
  return row.kind === 'REQUEST' && !row.reversed && !row.closed && Number(remaining(row.data.quantity, row.issued_quantity)) > 0
}
export const supplierPolicyLabels: Record<SupplierReturnPolicy, string> = {
  SUPPLIER_FREE: '供应商责任 · 需免费补回',
  NO_REPLACEMENT: '退货不补 · 直接扣减对账',
}
export function supplierPolicyLabel(row: WarehouseDocument): string {
  const kind = row.kind === 'CORRECTION' ? row.data.reversed_kind : row.kind
  if (kind === 'SUPPLIER_REPLACEMENT') return '供应商免费补回'
  return kind === 'SUPPLIER_RETURN' ? supplierPolicyLabels[row.data.supplier_return_policy ?? 'SUPPLIER_FREE'] : ''
}
export function documentProgress(row: WarehouseDocument, outputUnit?: string, showQuantity = (value: string) => value): string {
  if (row.reversed) return '已冲销，原单保留'
  if (row.kind === 'CORRECTION') {
    const reversed = row.data.reversed_kind
    if (isSemiStockControl(reversed)) return '已冲销' + operationLabels[reversed] + '，原单保留'
    if (reversed === 'TASK_CLOSE' || reversed === 'PACK_CLOSE' || reversed === 'REWORK_CLOSE') return '已恢复追收'
    if (reversed === 'PACK_RECEIVE') return '已撤回本次包装签收'
    if (reversed === 'REWORK_SEND') return `已冲销送修，恢复 ${row.data.quantity} ${row.data.unit}`
    if (reversed === 'DEFECT_RETURN' || reversed === 'REWORK_RETURN' || reversed === 'PROCESS_RETURN') return `已冲销回仓，扣回 ${row.data.quantity} ${row.data.unit}`
    if (row.data.reversed_kind === 'SEMI_RELEASE') return '已冲销放产明细，原记录保留'
    if (row.data.reversed_kind === 'TASK') return '已冲销加工任务，原记录保留'
    if (row.data.reversed_kind === 'REQUEST') return '已冲销领料申请，实物影响0'
    if (row.data.reversed_kind === 'OPENING') return `冲销期初，扣回原期初 ${row.data.quantity} ${row.data.unit}（非收发）`
    if (row.data.reversed_kind === 'PROCESS_ARRIVAL') return '冲销到厂登记，实物影响0'
    const direction = row.data.reversed_kind === 'RETURN' ? '退料入库，扣回库存'
      : row.data.reversed_kind === 'SUPPLIER_REPLACEMENT' ? '供应商补回，扣回库存'
      : row.data.reversed_kind === 'SUPPLIER_RETURN' ? '退给供应商，恢复库存'
      : row.data.reversed_kind === 'SUB_REWORK' ? '委外退厂返工，恢复库存'
      : row.data.reversed_kind === 'RECEIPT' ? '入库，扣回库存'
      : row.data.reversed_kind === 'TRANSFER' ? '移库，退回原仓位' : '发出，恢复库存'
    return `冲销${direction} ${showQuantity(row.data.quantity)} ${row.data.unit}`
  }
  const returned = row.kind === 'SUPPLIER_RETURN' ? row.data.quantity : row.supplier_returned_quantity
  if (returned && Number(returned) > 0) {
    if (row.kind === 'SUPPLIER_RETURN' && row.data.supplier_return_policy === 'NO_REPLACEMENT') {
      return `已退 ${showQuantity(returned)} ${row.data.unit}`
    }
    const noReplacement = row.no_replacement_quantity || '0'
    const expected = remaining(returned, noReplacement)
    if (Number(expected) === 0) return `已退 ${showQuantity(returned)} ${row.data.unit} · 全部退货不补`
    const extra = Number(noReplacement) > 0 ? ` · 不补 ${showQuantity(noReplacement)}` : ''
    return `已退 ${showQuantity(returned)}${extra} · 已补 ${showQuantity(row.replaced_quantity || '0')} · 待补 ${showQuantity(remaining(expected, row.replaced_quantity))} ${row.data.unit}`
  }
  if (row.kind === 'REQUEST' && row.closed) return `已关闭未发余量；已发 ${showQuantity(row.issued_quantity ?? '0')} ${row.data.unit} · ${row.close_reason ?? ''}`
  if (row.kind === 'REQUEST') return `申请 ${showQuantity(row.data.quantity)} · 已发 ${showQuantity(row.issued_quantity ?? '0')} · 待发 ${showQuantity(remaining(row.data.quantity, row.issued_quantity))} ${row.data.unit}`
  if (row.kind==='PROCESS_ARRIVAL') return `到厂 ${row.data.quantity} · 待点收 ${remaining(row.data.quantity,row.received_quantity)} ${row.data.unit}（实物影响0）`
  if (row.data.source_meta) return row.data.reason || '已记录，非实物收发'
  if (row.kind === 'TASK_CLOSE') return `结差：${taskSettlement(row)} · 不改变仓内实物`
  if (row.kind === 'TASK') {
    const extra = remaining(row.received_quantity || '0', row.data.quantity)
    return `${row.data.task_origin==='EXTERNAL'?'外发原单':row.data.task_origin==='INTERNAL'?'内部加工':'历史任务（未分类）'} · 计划产出 ${row.data.quantity} · 已回 ${row.received_quantity ?? '0'} ${row.data.unit}${Number(extra) > 0 ? ` · 超收 ${extra} ${row.data.unit}` : ''}${row.closed ? ' · 已结案' : ''}`
  }
  if (row.kind === 'PROCESS_SEND') return `${row.handoff_closed ? '任务已结案' : `待核销 ${pendingHandoffQuantity(row) ?? '0'} ${row.batch_snapshot?.unit ?? ''}`} · 已回 ${row.returned_quantity ?? '0'}${outputUnit ? ` ${outputUnit}` : '（产出单位见任务）'}${Number(row.raw_returned_quantity) > 0 ? ` · 原物料退回 ${row.raw_returned_quantity} ${row.data.unit}` : ''}`
  if (row.kind === 'PACK_SEND') return `实发 ${row.data.quantity} · 接收 ${row.received_quantity ?? '0'} · 退回 ${row.returned_quantity ?? '0'} ${row.batch_snapshot?.unit ?? ''}${row.closed ? ` · 差异结案 ${row.closed_quantity}` : ''}${Number(row.defect_returned_quantity) > 0 ? ` · 不良退回 ${row.defect_returned_quantity}` : ''}`
  if (row.kind === 'REWORK_SEND') return `送修 ${row.data.quantity} · 回仓 ${row.received_quantity || '0'} · 在修 ${pendingHandoffQuantity(row) || '0'} ${row.data.unit}${row.closed ? ` · 少回结案 ${row.closed_quantity}` : ''}`
  if (row.kind === 'REWORK_RETURN') return row.data.batch_bucket === 'DEFECT_PENDING' ? '仍不良，待处理' : '修好回仓'
  if (row.kind === 'STOCK_HOLD') return '已按通知暂停发料'
  if (row.kind === 'STOCK_RELEASE') return '已留存解除暂停依据'
  if (row.kind === 'DEFECT_TO_NORMAL') return '已转回正常库存'
  if (row.kind === 'DEFECT_SCRAP') return '已从待处理不良扣减'
  return row.kind === 'QUALITY' ? qualityLabels[row.data.quality_status] : '已登记'
}
