import { computed, nextTick, reactive, ref, watch, type Ref } from 'vue'
import { cartonProcurementApi, type CartonClosingResponse, type CartonPricingIssue } from '@/api/cartonProcurement'
import { type ProductionFactoryContextId } from '@/data/enterpriseMock'
import { cartonClosings as cartonClosingDemo, type CartonTone } from '@/features/carton-procurement/demoData'
import { getApiErrorMessage } from '@/lib/http'

interface CartonMonthClosingOptions {
  factory: () => ProductionFactoryContextId
  viewer: () => string
  connected: Readonly<Ref<boolean>>
  canFinalize: () => boolean
  canManagePrices: () => boolean
  canManage: () => boolean
  businessToday: () => string
  offsetDate: (value: string, days: number) => string
  matchesCustomer: (name: string) => boolean
  includesSearch: (values: Array<string | number>) => boolean
  invalidateInventory: () => void
  actionMessage: Ref<string>
  reportActionFailure: (message: string, tone?: 'warning' | 'error') => void
}

export function useCartonMonthClosing(options: CartonMonthClosingOptions) {
  const closingQueryPeriod = ref(''), closingStatusFilter = ref('ALL')
  let closingGeneration = 0

  const closingPeriod = ref(options.offsetDate(`${options.businessToday().slice(0, 7)}-01`, -1).slice(0, 7))
  const closingBusyId = ref('')
  const closingDecision = ref<{ closing: CartonClosingResponse; action: 'LOCK' | 'UNLOCK' } | null>(null)
  const closingDecisionReason = ref('')
  const closingDecisionError = ref('')

  const localClosings = reactive(cartonClosingDemo.map((row) => ({ ...row })))

  const closingRecords = ref<CartonClosingResponse[]>([])

  const pricingTarget = ref<CartonPricingIssue | null>(null)
  const pricingGain = computed(() => pricingTarget.value?.source_type === 'STOCKTAKE')
  const priceInput = ref<HTMLInputElement>()
  let priceOpener: HTMLElement | null = null
  watch(pricingTarget, target => {
    if (target) return
    const opener = priceOpener
    priceOpener = null
    void nextTick(() => opener?.isConnected && opener.focus())
  })
  const pricingAmount = ref('')
  const pricingZeroConfirmed = ref(false)
  watch(pricingAmount, () => { pricingZeroConfirmed.value = false })
  const pricingReason = ref('')
  const pricingFeedback = ref('')
  const pricingBusy = ref(false)

  const visibleClosings = computed(() => localClosings.filter((row) =>
    (!closingQueryPeriod.value || row.period === closingQueryPeriod.value)
    && (closingStatusFilter.value === 'ALL' || (closingStatusFilter.value === 'OPEN' ? row.status !== '已锁账' : row.status === '已锁账'))
    && options.matchesCustomer(row.customer)
    && options.includesSearch([row.customer, row.period, row.status]),
  ))

  function mapClosing(row: CartonClosingResponse) {
    const status = ({ DRAFT: '草稿', PENDING: '待核对', CONFIRMED: '已核对确认', LOCKED: '已锁账' } as Record<string, string>)[row.status] ?? row.status
    const tone: CartonTone = row.status === 'LOCKED' || row.status === 'CONFIRMED'
      ? 'green'
      : row.status === 'PENDING'
        ? 'amber'
        : 'slate'
    return {
      id: row.id,
      customer: row.customer_name,
      period: row.period,
      openingQuantity: Number(row.opening_quantity),
      inboundQuantity: Number(row.inbound_quantity),
      outboundQuantity: Number(row.outbound_quantity),
      adjustmentQuantity: Number(row.adjustment_quantity),
      endingQuantity: Number(row.ending_quantity),
      endingAmount: Number(row.ending_amount),
      currency: row.currency,
      status,
      tone,
    }
  }

  async function generateClosingSnapshot() {
    if (!options.connected.value || !options.canManagePrices() || closingBusyId.value || !closingPeriod.value) return
    const factory = options.factory(), period = closingPeriod.value, generation = ++closingGeneration
    const current = () => factory === options.factory() && generation === closingGeneration
    closingQueryPeriod.value = period
    closingBusyId.value = 'generate'
    try {
      const closings = await cartonProcurementApi.generateClosings(factory, period)
      if (!current()) return
      closingRecords.value = [...closingRecords.value.filter(row => !closings.some(next => next.id === row.id)), ...closings]
      localClosings.splice(0, localClosings.length, ...closingRecords.value.map(mapClosing))
      options.actionMessage.value = `已生成 ${period} 月结草稿，共 ${closings.filter(row => row.status !== 'LOCKED').length} 份待重新核对；已锁账快照保留。`
    } catch (error) {
      if (current()) options.reportActionFailure(`月结生成失败：${getApiErrorMessage(error)}`)
    } finally {
      if (current()) closingBusyId.value = ''
    }
  }

  function closingNextStatus(status: CartonClosingResponse['status']) {
    return ({ DRAFT: 'PENDING', PENDING: 'CONFIRMED', CONFIRMED: 'LOCKED' } as const)[status as 'DRAFT' | 'PENDING' | 'CONFIRMED']
  }

  function closingActionLabel(status: CartonClosingResponse['status']) {
    return ({ DRAFT: '提交核对', PENDING: '核对确认', CONFIRMED: '最终锁账', LOCKED: '已最终锁账' } as const)[status]
  }

  function closingRecord(rowId: string) {
    return closingRecords.value.find((row) => row.id === rowId)
  }

  function closingQuantityText(rowId: string, field: 'opening_quantity' | 'inbound_quantity' | 'outbound_quantity' | 'adjustment_quantity' | 'ending_quantity') {
    const amounts = closingRecord(rowId)?.quantities_by_unit ?? []
    return amounts.map(amount => {
      const value = Number(amount[field])
      if (value < 0 && (field === 'outbound_quantity' || field === 'inbound_quantity')) {
        const sign = field === 'outbound_quantity' ? '+' : '-'
        return `${sign}${Math.abs(value).toLocaleString('zh-CN', { maximumFractionDigits: 4 })} ${amount.unit}（净冲销）`
      }
      const prefix = value > 0 && (field === 'inbound_quantity' || field === 'adjustment_quantity') ? '+' : value > 0 && field === 'outbound_quantity' ? '-' : ''
      return `${prefix}${value.toLocaleString('zh-CN', { maximumFractionDigits: 4 })} ${amount.unit}`
    }).join('\n') || '—'
  }

  function closingButtonLabel(rowId: string) {
    const closing = closingRecord(rowId)
    return closing ? closingActionLabel(closing.status) : '等待正式数据'
  }

  function closingButtonHint(rowId: string) {
    const closing = closingRecord(rowId)
    if (!closing) return '等待正式数据'
    if (closing.status === 'LOCKED' && closing.snapshot_stale) return '已锁账快照与当前流水不一致，请主管核对并按顺序解锁重核'
    if (closing.quantity_snapshot_missing) return closing.status === 'LOCKED' ? '旧锁账未保存分单位数量，原金额保留；如需补齐请解锁重核' : '旧月结未保存分单位数量，请重新生成草稿'
    if (closing.status === 'LOCKED') return '最终锁账后，禁止新增和冲销影响本期结存的流水'
    if (closing.snapshot_stale) return '收发数据已有变动，请重新生成草稿并核对'
    if (closing.status === 'CONFIRMED' && closing.period >= options.businessToday().slice(0, 7)) return '月份尚未结束，可继续正常收发货'
    if (closing.status === 'CONFIRMED' && !options.canFinalize()) return '最终锁账须由有权限的主管执行'
    return closing.status === 'CONFIRMED' ? '月份已结束，核对完成后可最终锁账' : '核对确认不限制正常收发货'
  }

  function closingButtonDisabled(rowId: string) {
    const closing = closingRecord(rowId)
    return !options.connected.value || !options.canManage()
      || !closing || closing.status === 'LOCKED' || Boolean(closingBusyId.value) || closing.snapshot_stale || closing.quantity_snapshot_missing
      || (closing.status === 'CONFIRMED' && (!options.canFinalize() || closing.period >= options.businessToday().slice(0, 7)))
      || (closing.status !== 'DRAFT' && Boolean(closing.pricing_issues?.length))
  }

  function openClosingDecision(closing: CartonClosingResponse, action: 'LOCK' | 'UNLOCK') {
    if (!options.canFinalize() || closingBusyId.value) return
    closingDecision.value = { closing, action }
    closingDecisionReason.value = ''
    closingDecisionError.value = ''
  }

  async function confirmClosingDecision() {
    const decision = closingDecision.value
    const factoryId = options.factory()
    if (!decision || closingBusyId.value || !options.canFinalize()) return
    if (decision.action === 'UNLOCK' && closingDecisionReason.value.trim().length < 4) {
      closingDecisionError.value = '请填写至少 4 个字的解锁原因。'
      return
    }
    if (decision.action === 'LOCK' && closingButtonDisabled(decision.closing.id)) {
      closingDecisionError.value = closingButtonHint(decision.closing.id)
      return
    }
    closingBusyId.value = decision.closing.id
    try {
      const updated = decision.action === 'UNLOCK'
        ? await cartonProcurementApi.unlockClosing(factoryId, decision.closing, closingDecisionReason.value.trim())
        : await cartonProcurementApi.updateClosingStatus(factoryId, decision.closing, 'LOCKED')
      if (options.factory() !== factoryId) return
      closingRecords.value = closingRecords.value.map((row) => row.id === updated.id ? updated : row)
      localClosings.splice(0, localClosings.length, ...closingRecords.value.map(mapClosing))
      closingDecision.value = null
      options.actionMessage.value = decision.action === 'UNLOCK'
        ? `${updated.customer_name} ${updated.period} ${updated.currency} 已解锁并退回草稿，原因已留痕；更正后需重新生成、核对确认。`
        : `${updated.customer_name} ${updated.period} ${updated.currency} 已最终锁账。`
    } catch (error) {
      if (options.factory() !== factoryId) return
      const message = getApiErrorMessage(error)
      closingDecisionError.value = message.includes('Not Found') ? '当前后端尚未启用解锁接口，账目未改动。' : `操作失败：${message}`
    } finally {
      closingBusyId.value = ''
    }
  }

  function openPriceConfirmation(issue: CartonPricingIssue) {
    if (!options.canManagePrices() || !options.connected.value) return
    priceOpener = document.activeElement instanceof HTMLElement ? document.activeElement : null
    pricingTarget.value = issue
    void nextTick(() => priceInput.value?.focus())
    pricingAmount.value = ''
    pricingZeroConfirmed.value = false
    pricingReason.value = ''
    pricingFeedback.value = ''
  }

  async function confirmClosingPrice() {
    const target = pricingTarget.value
    if (!target || pricingBusy.value || !options.canManagePrices()) return
    if (!pricingAmount.value.trim() || !Number.isFinite(Number(pricingAmount.value)) || Number(pricingAmount.value) < 0) {
      pricingFeedback.value = '请输入有效的单价。'
      return
    }
    if (Number(pricingAmount.value) === 0 && !pricingZeroConfirmed.value) {
      pricingFeedback.value = '零单价需要明确勾选免费物料。'
      return
    }
    const factoryId = options.factory()
    const viewer = options.viewer()
    pricingBusy.value = true
    let saved = false
    try {
      await cartonProcurementApi.confirmInventoryPrice(target.movement_id, {
        factory_id: factoryId, unit_price: pricingAmount.value,
        zero_price_confirmed: Number(pricingAmount.value) === 0 && pricingZeroConfirmed.value,
        reason: pricingReason.value.trim(),
      })
      saved = true
      if (factoryId !== options.factory() || viewer !== options.viewer()) return
      pricingTarget.value = null
      options.invalidateInventory()
      options.actionMessage.value = '单价已核实，受影响的未锁账月结已退回草稿，请重新核对。'
      const rows = await cartonProcurementApi.listClosings(factoryId)
      if (factoryId !== options.factory() || viewer !== options.viewer()) return
      closingRecords.value = rows
      localClosings.splice(0, localClosings.length, ...rows.map(mapClosing))
    } catch (error) {
      if (factoryId !== options.factory() || viewer !== options.viewer()) return
      if (saved) options.reportActionFailure(`单价已保存，月结刷新失败：${getApiErrorMessage(error)}。请点击刷新查看，勿重复补价。`, 'warning')
      else pricingFeedback.value = `核价失败：${getApiErrorMessage(error)}`
    } finally {
      pricingBusy.value = false
    }
  }

  async function advanceClosing(rowId: string) {
    const closing = closingRecords.value.find((row) => row.id === rowId)
    if (!closing || closingButtonDisabled(rowId)) return
    if (closing.status === 'CONFIRMED') {
      openClosingDecision(closing, 'LOCK')
      return
    }
    const nextStatus = closingNextStatus(closing.status)
    if (!nextStatus) return
    const factoryId = options.factory()
    closingBusyId.value = rowId
    try {
      const updated = await cartonProcurementApi.updateClosingStatus(factoryId, closing, nextStatus)
      if (factoryId !== options.factory()) return
      closingRecords.value = closingRecords.value.map((row) => row.id === updated.id ? updated : row)
      localClosings.splice(0, localClosings.length, ...closingRecords.value.map(mapClosing))
      options.actionMessage.value = `${updated.customer_name} ${updated.period} 月结已更新为“${mapClosing(updated).status}”。`
    } catch (error) {
      if (factoryId !== options.factory()) return
      options.reportActionFailure(`月结状态更新失败：${getApiErrorMessage(error)}`)
    } finally {
      closingBusyId.value = ''
    }
  }

  function invalidateClosingRead() { closingGeneration++ }

  return {
    closingQueryPeriod, closingStatusFilter, closingPeriod, closingBusyId, closingDecision,
    closingDecisionReason, closingDecisionError, localClosings, closingRecords, pricingTarget, pricingGain, priceInput,
    pricingAmount, pricingZeroConfirmed, pricingReason, pricingFeedback, pricingBusy, visibleClosings,
    mapClosing, generateClosingSnapshot, closingRecord, closingQuantityText, closingButtonLabel,
    closingButtonHint, closingButtonDisabled, openClosingDecision, confirmClosingDecision,
    openPriceConfirmation, confirmClosingPrice, advanceClosing, invalidateClosingRead,
  }
}
