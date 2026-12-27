import type { SemiBorrowWindow, WarehouseBatch, WarehouseDocument, WarehouseDocumentInput } from '@/api/warehouseOperations'
import { paperKey } from './semiPaper'
import { receiptMicros, receiptText } from './semiReceiptQuantity'
import { pendingHandoffQuantity, remaining, signedDefectAllowance, sumQuantities } from './operations'

type PlannedInput = Pick<WarehouseBatch, 'item_code' | 'process_state' | 'unit'> & { remaining: string }

export function packSignChoices(sendId: string, documents: WarehouseDocument[]) {
  const source = documents.find((r) => r.kind === 'PACK_SEND' && r.id === sendId)
  const net = source ? signedDefectAllowance(source) : undefined
  const returns = new Map<string, string[]>()
  for (const { kind, reversed, data } of documents) {
    if (kind !== 'DEFECT_RETURN' || reversed || !data.pack_sign_id || data.original_id !== sendId) continue
    const amounts = returns.get(data.pack_sign_id) || []
    amounts.push(data.quantity)
    returns.set(data.pack_sign_id, amounts)
  }
  return documents
    .filter((row) => row.kind === 'PACK_RECEIVE' && !row.reversed && row.data.original_id === sendId)
    .map((row) => {
      const perSign = remaining(row.data.quantity, sumQuantities(returns.get(row.id) || []))
      const available =
        net !== undefined && (receiptMicros(net, true) ?? 0n) < (receiptMicros(perSign, true) ?? 0n) ? net : perSign
      return { ...row, available }
    })
    .filter((row) => (receiptMicros(row.available, true) ?? 0n) > 0n)
}

function exceeds(amount: bigint, max: string | undefined, unit: string, name: string) {
  const upper = receiptMicros(max || '0', true)
  if (upper === undefined) return '可用数量已变化，请刷新后核对原单'
  if (amount <= upper) return ''
  return '本次数量 ' + receiptText(amount) + ' ' + unit + '，超过' + name + ' ' + receiptText(upper) + ' ' + unit
}

export function eligibleIssueStock(batch: WarehouseBatch, request: WarehouseDocument, borrow=false) {
  const item = request.data
  return batch.item_code === item.item_code &&
    batch.item_name === item.item_name &&
    (!item.part || item.part === (batch.part || batch.semi_origin?.part)) &&
    batch.unit === item.unit &&
    (batch.process_state ?? '') === (item.process_state ?? '') &&
    (borrow
      ? !!paperKey(batch.production_no) && !!paperKey(item.production_no) && paperKey(batch.production_no) !== paperKey(item.production_no)
      : (batch.production_no || '') === (item.production_no || '')) &&
    (!item.cutting_request || batch.material_category === item.material_category)
}

export function borrowHint(value: SemiBorrowWindow, unit: string) {
  const text = '同生产单同料需求 ' + value.demand + ' ' + unit + '，已借发 ' + value.issued + '，另有待审或待发 ' + value.reserved
  return value.limit === undefined ? text + '。按原单位逐笔核对。'
    : text + '。试用上限 ' + value.limit + ' 个，本次最多可借 ' + value.remaining + ' 个。'
}

// Mirror only the limits known in this view. The server still checks historical balances,
// line-level limits, reservations, adjacent dates, reversals and the expected revision.
export function stockEntryIssue(
  d: WarehouseDocumentInput,
  batch: WarehouseBatch | undefined,
  request: WarehouseDocument | undefined,
  plan: PlannedInput[] | undefined,
  supplement: boolean,
  borrow?: SemiBorrowWindow,
) {
  if (d.kind === 'REQUEST') {
    if (!paperKey(d.source_no)) return '请填写领料单号'
    if (!paperKey(d.source_line)) return '请核对领料单行号'
    if (!d.business_date) return '请选择业务日期'
    if (!d.item_code?.trim() || !d.item_name?.trim()) return '请选择产品或按纸单填写编码和名称'
    if (!d.process_state?.trim()) return '请选择加工状态'
    if (!d.counterparty?.trim()) return '请选择领用方'
    if (receiptMicros(d.quantity, false) === undefined) return '请填写大于零的申请数量'
    if (!d.unit?.trim()) return '请选择申请数量的原单位'
    return ''
  }
  if (d.kind === 'STOCK_HOLD' || d.kind === 'STOCK_RELEASE') {
    if (!batch || batch.id !== d.batch_id || !(Number(batch.quantity) > 0)) return '本批已无可处理的结余，请重新核对'
    if (
      batch.batch_bucket === 'DEFECT_PENDING' ||
      batch.quality_status === 'REJECTED' ||
      (d.kind === 'STOCK_RELEASE') !== (batch.quality_status === 'HOLD')
    )
      return '此批发料限制已变化，请刷新后核对'
    const last = batch.last_business_date || batch.received_on
    if (d.business_date < last) return '业务日期不能早于本批最近一次操作 ' + last
    return d.reason?.trim() ? '' : '请填写通知或现场核对依据'
  }
  if (
    !['REWORK_SEND', 'DEFECT_SCRAP', 'DEFECT_TO_NORMAL', 'TRANSFER', 'PACK_SEND', 'PROCESS_SEND', 'ISSUE'].includes(
      d.kind,
    )
  )
    return ''
  if (!batch || batch.id !== d.batch_id) return d.batch_id ? '原批次已变化，请刷新后核对' : '请选择实际批次'
  if (d.business_date < batch.received_on) return '业务日期不能早于本批入库日 ' + batch.received_on
  const amount = receiptMicros(d.quantity, false)
  if (amount === undefined) return d.quantity ? '请填写有效的正数量' : '请填写本次数量'
  if (d.kind === 'REWORK_SEND') {
    const error = exceeds(amount, batch.rework_available_quantity, batch.unit, '本批可送修量')
    if (error) return error
    if (!d.counterparty?.trim()) return '请选择或填写承修方'
    if (d.due_date && d.due_date < d.business_date) return '预计回期不能早于送修日'
    return ''
  }
  if (['TRANSFER', 'DEFECT_SCRAP', 'DEFECT_TO_NORMAL'].includes(d.kind)) {
    const error = exceeds(amount, batch.quantity, batch.unit, '本批实物结余')
    if (error) return error
    if (d.kind === 'TRANSFER' && !d.location_id) return '请选择调入仓位'
    if (d.kind === 'TRANSFER' && d.location_id === batch.location_id) return '调入仓位与当前仓位相同'
    return ''
  }
  const error = exceeds(amount, batch.available_quantity, batch.unit, '本批可发量')
  if (error) return error
  if (d.kind === 'ISSUE' && d.original_id) {
    if (!request || request.id !== d.original_id) return '领料申请已变化，请重新核对'
    return exceeds(amount, remaining(request.data.quantity, request.issued_quantity), batch.unit, '原申请待发量') ||
      (borrow?.remaining !== undefined ? exceeds(amount, borrow.remaining, batch.unit, '累计借用剩余额度') : '')
  }
  if (d.kind === 'PROCESS_SEND' && plan && !supplement) {
    const input = plan.find(
      (p) => p.item_code === batch.item_code && p.unit === batch.unit && p.process_state === batch.process_state,
    )
    if (!input) return '当前批次与原料计划不符'
    return exceeds(amount, input.remaining, batch.unit, '原计划可发量')
  }
  return ''
}

export function returnEntryIssue(
  d: WarehouseDocumentInput,
  original: WarehouseDocument | undefined,
  notices: WarehouseDocument[],
  signs: ReturnType<typeof packSignChoices>,
  documents: WarehouseDocument[] = [],
) {
  if (!['RETURN', 'DEFECT_RETURN', 'REWORK_RETURN'].includes(d.kind) || !d.original_id) return ''
  if (!original || original.id !== d.original_id || original.reversed) return '原发凭证已变化，请重新核对'
  if (d.business_date < original.business_date) return '业务日期不能早于原发日期 ' + original.business_date
  if (original.kind === 'PACK_SEND' && paperKey(d.source_no)) {
    const line = paperKey(d.source_line)
    const previous = documents.find(
      (row) =>
        !row.reversed &&
        ['DEFECT_RETURN', 'RETURN'].includes(row.kind) &&
        row.data.original_id === original.id &&
        paperKey(row.data.source_no) === paperKey(d.source_no) &&
        (!line || !row.data.source_line || paperKey(row.data.source_line) === line),
    )
    if (previous) return '本张包装交接单的退料凭证行已于 ' + previous.business_date + ' 登记，请查退回记录'
  }
  const repair = d.kind === 'REWORK_RETURN'
  const amount = receiptMicros(d.quantity, false)
  if (amount === undefined)
    return d.quantity ? '请填写有效的正数量' : repair ? '请填写本次回仓数量' : '请填写本次实退数量'
  const unit = original.data.unit || original.batch_snapshot?.unit || d.unit
  const available =
    d.kind === 'DEFECT_RETURN' && original.kind === 'PACK_SEND'
      ? signedDefectAllowance(original)
      : ['REWORK_SEND', 'PROCESS_SEND', 'PACK_SEND'].includes(original.kind)
        ? pendingHandoffQuantity(original)
        : remaining(original.data.quantity, original.returned_quantity)
  const cap = exceeds(amount, available, unit, repair ? '在修待回量' : '原单可退量')
  if (cap) return cap
  if (d.pack_return_notice_id) {
    const notice = notices.find((n) => n.id === d.pack_return_notice_id)
    if (!notice) return '退料预告已变化，请重新核对'
    if (d.business_date < notice.business_date) return '实退日不能早于预告日 ' + notice.business_date
    const extra = exceeds(amount, remaining(notice.data.quantity, notice.actual_returned), unit, '预告待退量')
    if (extra) return extra
  }
  if (d.pack_sign_id) {
    const sign = signs.find((n) => n.id === d.pack_sign_id)
    if (!sign) return '原签次已变化，请重新核对'
    if (d.business_date < sign.business_date) return '实退日不能早于签收日 ' + sign.business_date
    const extra = exceeds(amount, sign.available, unit, '本次签收可退量')
    if (extra) return extra
  }
  return d.location_id ? '' : repair ? '请选择回仓仓位' : '请选择实际退回仓位'
}

// A completed raw-material dispatch can still be owed output. An entirely
// returned dispatch without any prior consumption is never such a source.
export function processReceiptIssue(
  d: WarehouseDocumentInput,
  original: WarehouseDocument | undefined,
  docs: ReadonlyMap<string, WarehouseDocument>,
) {
  if (!['PROCESS_RETURN', 'PROCESS_LATE_RETURN', 'PROCESS_REALLOCATE'].includes(d.kind)) return ''
  if (!original || original.id !== d.original_id || original.reversed) return '请选择有效原单'
  if (d.business_date < original.business_date) return '业务日期不得早于原凭证 ' + original.business_date
  if (d.kind === 'PROCESS_REALLOCATE') return allocationChangeIssue(d, original, docs)
  const qty = receiptMicros(d.quantity, false)
  const late = d.kind === 'PROCESS_LATE_RETURN'
  const task = late ? original : docs.get(original.data.task_id)
  if (!task || task.kind !== 'TASK' || task.reversed) return '找不到有效加工任务，请重新核对'
  if (late) {
    if (!task.closed) return '这张加工单未结案，请按原单点收'
    const closure = Array.from(docs.values()).find(
      (row) => row.kind === 'TASK_CLOSE' && row.data.original_id === task.id && !row.reversed,
    )
    if (closure && d.business_date < closure.business_date) return '补回不得早于结案日 ' + closure.business_date
  } else {
    if (original.kind !== 'PROCESS_SEND' || original.handoff_closed || task.closed)
      return '原加工已经结案，请核对原任务'
    if (task.data.task_origin === 'EXTERNAL') return '委外任务请从原委外单到厂点收'
  }
  if (qty === undefined) return '请填写本次实际产出数量（' + task.data.unit + '）'
  const owed = late ? task.settled_output_difference : original.task_pending_output_quantity
  if (!late) {
    const consumed = receiptMicros(d.consumed_quantity, true)
    if (consumed === undefined) return '请按原发出单位填写核销量（' + original.data.unit + '）'
    const available = original.input_pending_quantity ?? pendingHandoffQuantity(original) ?? '0'
    if (consumed > 0n) return exceeds(consumed, available, original.data.unit, '原发待核销量')
    if ((receiptMicros(available, true) ?? 0n) > 0n)
      return '原发还有 ' + available + ' ' + original.data.unit + ' 待核销，请填写实际耗用'
    if ((receiptMicros(original.consumed_quantity || '0', true) ?? 0n) <= 0n)
      return '原发没有实际耗用，不能按零核销补回'
  }
  const limit = owed ?? remaining(task.data.quantity, task.received_quantity)
  const over = exceeds(qty, limit, task.data.unit, late ? '原已结产出差' : '任务尚欠产出')
  if (over) return over
  if (!d.source_no.trim() || !d.source_line.trim()) return '补回需核对原回货凭证号和真实明细行号'
  return ''
}

export function allocationLimit(send: WarehouseDocument | undefined, prior: string) {
  if (!send || send.reversed || send.kind !== 'PROCESS_SEND') return undefined
  const before = receiptMicros(prior, true)
  const free = receiptMicros(send.input_pending_quantity ?? pendingHandoffQuantity(send) ?? '0', true)
  return before === undefined || free === undefined ? undefined : receiptText(before + free)
}

function allocationChangeIssue(
  d: WarehouseDocumentInput,
  point: WarehouseDocument,
  docs: ReadonlyMap<string, WarehouseDocument>,
) {
  const old = point.data.processing_allocations ?? []
  const proposed = d.processing_allocations ?? []
  if (point.kind !== 'PROCESS_RETURN' || !point.data.arrival_id || old.length < 2 || old.length !== proposed.length)
    return '原分摊已变化，请重新核对'
  if (docs.get(point.data.task_id)?.closed) return '加工任务已结案，需先核对原结案'
  let delta = 0n,
    changed = false
  for (const [i, row] of proposed.entries()) {
    const previous = old[i]
    const send = docs.get(row.send_id)
    if (!send || !previous || previous.send_id !== row.send_id || row.output_quantity !== previous.output_quantity)
      return '请保留每笔原发及其产出分配'
    const next = receiptMicros(row.consumed_quantity, true)
    const prior = receiptMicros(previous.consumed_quantity, true)
    if (prior === undefined || next === undefined) return '请填写每笔调整后实际耗用，最少为 0'
    const limit = allocationLimit(send, previous.consumed_quantity)
    if (limit === undefined) return '原发已变化，请核对明细'
    const error = exceeds(next, limit, send.data.unit, (send.data.source_no || '该行') + ' 可核销量')
    if (error) return error
    delta += next - prior
    if (next !== prior) changed = true
  }
  if (delta)
    return (
      '总耗用须保持不变，还需' +
      (delta > 0n ? '调减 ' : '调增 ') +
      receiptText(delta > 0n ? delta : -delta) +
      ' ' +
      (old[0]?.unit || '')
    )
  if (!changed) return '分摊未变，无需提交申请'
  if (!d.reason.trim()) return '请填写调整分摊的依据'
  return ''
}
