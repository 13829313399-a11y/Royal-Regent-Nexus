import { type IssuePhotoDraft } from '@/features/carton-procurement/issuePhoto'
import { type CartonSourceRequest } from '@/features/carton-procurement/sourceLinks'
import { formatStockSpecification } from '@/lib/cartonDimensions'
import { estimateMoney, moneyTotals, type InventoryMoney } from '@/lib/cartonInventoryMoney'
import { formatShanghaiMovementTime } from '@/lib/cartonMovementTime'
import { cartonPositionsApi } from '@/api/cartonPositions'
import { computed, reactive, ref, shallowRef, watch, type Ref } from 'vue'
import { type DateRange } from 'reka-ui'
import {
  cartonProcurementApi,
  type CartonInventoryBalanceResponse,
  type CartonInventoryMovementResponse,
  type CartonOrderResponse,
} from '@/api/cartonProcurement'
import { type ProductionFactoryContextId } from '@/data/enterpriseMock'
import { inventoryMovements as inventoryMovementDemo, type InventoryMovementRow } from '@/features/carton-procurement/demoData'
import { getApiErrorMessage } from '@/lib/http'

export type InventoryMovementViewRow = InventoryMovementRow & {
  isReversed?: boolean
  returnable?: string | null
  returned?: string | null
  workshopName?: string
  unit?: string
  sourceType?: string
  money?: InventoryMoney
  rawMovementType?: CartonInventoryMovementResponse['movement_type']
  reversalOfMovementId?: string | null
}

export interface InventoryBalanceRow {
  sourceRequests?: CartonSourceRequest[]
  businessKinds?: string[]
  money?: InventoryMoney & Partial<CartonInventoryBalanceResponse>
  locationId?: string
  warehouse?: string
  positionRevision?: number
  id: string
  customer: string
  poNumber: string
  itemNo: string
  packagingType: string
  paperQuality: string
  specification: string
  unit: string
  orderLineId: string | null
  latestMovementId: string
  latestDocumentNo: string
  inboundDate: string
  locationRevision: number
  balance: number
  location: string
  date: string
}

interface CartonInventoryWorkspaceOptions {
  factory: () => ProductionFactoryContextId
  connected: Readonly<Ref<boolean>>
  canWrite: () => boolean
  orders: () => CartonOrderResponse[]
  customer: Ref<string>
  search: Ref<string>
  matchesCustomer: (name: string) => boolean
  includesSearch: (values: Array<string | number>) => boolean
  mobileWorkspace: () => string | undefined | null
  mobileIssueReady: () => boolean
  businessToday: () => string
  formatNumber: (value: number) => string
  actionMessage: Ref<string>
  clearActionNotice: () => void
  reportActionFailure: (message: string, tone?: 'error' | 'warning') => void
  reload: (factory: ProductionFactoryContextId) => Promise<{ success: boolean; error: string } | undefined>
}

export function useCartonInventoryWorkspace(options: CartonInventoryWorkspaceOptions) {
  const showInventoryOperation = ref(false)
  const showInventoryRelocation = ref(false)
  const relocationTarget = shallowRef<InventoryBalanceRow | null>(null)
  const relocationLocation = ref('')
  const relocationQuantity = ref(0)

  const inventoryPaperType = ref(''), inventoryUnit = ref('')
  const inventoryBusinessKind = ref('ALL')
  const inventoryKindLabels: Record<string, string> = { PURCHASE: '正单', SAMPLE: '样板单', WORKSHOP_MISC: '杂单', SUPPLIER_GIFT: '历史赠送', LEGACY: '其他历史库存' }
  const inventoryPaperOptions = computed(() => [...new Set(localInventoryBalances.map(row => row.packagingType))].sort())
  const inventoryUnitOptions = computed(() => [...new Set(localInventoryBalances.map(row => row.unit))].sort())
  const warehouseFilter = ref(''), locationFilter = ref('')

  const outboundWorkshop = ref(''), bulkWorkshops = ref<Record<string, string>>({})

  const outboundKind = ref('USAGE')
  const inventoryReturnDate = ref('')
  const returnSuppliers = ref<Record<string, string>>({})
  const returnDocuments = ref<Record<string, string>>({})
  function openingProof(id: string) {
    if (outboundKind.value !== 'RETURN' || !(returnSuppliers.value[id] || returnDocuments.value[id])) return {}
    return { original_supplier: returnSuppliers.value[id] || '', original_document_no: returnDocuments.value[id] || '' }
  }
  const outboundKinds = [{ id: 'USAGE', label: '正常领用／发货' }, { id: 'RETURN', label: '退供应商' }, { id: 'LOSS', label: '损耗／报损' }, { id: 'LOAN', label: '借出' }, { id: 'OTHER', label: '其他用途' }]

  const relocationNote = ref('')
  const relocationBusy = ref(false)
  const relocationFeedback = ref('')
  const inventoryBulkMode = ref(false)
  const inventoryBulkQuantities = ref<Record<string, string | number>>({})
  const inventoryDialogTrigger = shallowRef<HTMLElement | null>(null)
  const inventoryTargetId = ref('')
  const inventoryOperationQuantity = ref<number | ''>('')
  const inventoryOperationLocation = ref('')
  const inventoryOperationDocumentNo = ref('')
  const inventoryOutboundReasons = computed(() => ({ USAGE: ['客户要货', '补货', '生产领用'], RETURN: ['退供应商'], LOSS: ['损耗', '报损'], LOAN: ['借出'], OTHER: ['其他'] }[outboundKind.value] ?? ['其他']))
  watch(outboundKind, () => { inventoryOperationReason.value = outboundKind.value === 'OTHER' ? '' : inventoryOutboundReasons.value[0] ?? '' })
  const inventoryOperationReason = ref('客户要货')
  const selectedInventoryTargetIds = ref<string[]>([])
  const inventoryBalanceSort = ref<'DEFAULT' | 'CUSTOMER_ASC' | 'CONTRACT_ASC' | 'ITEM_ASC' | 'LOCATION_ASC' | 'BALANCE_ASC' | 'BALANCE_DESC' | 'INBOUND_ASC' | 'INBOUND_DESC'>('DEFAULT')
  const inventoryTextCollator = new Intl.Collator('zh-CN', { numeric: true, sensitivity: 'base' })
  const inventoryBalanceDateRange = shallowRef<DateRange>({ start: undefined, end: undefined })
  const inventoryBalanceDateFrom = computed(() => inventoryBalanceDateRange.value.start?.toString() ?? '')
  const inventoryBalanceDateTo = computed(() => inventoryBalanceDateRange.value.end?.toString() ?? '')

  const inventoryOperationBusy = ref(false)
  const inventoryOperationFeedback = ref('')

  const reversingMovementId = ref('')
  const reversalReason = ref('')
  const reversalBusy = ref(false)

  const localMovements = reactive<InventoryMovementViewRow[]>(inventoryMovementDemo.map((row) => ({ ...row })))

  const localInventoryBalances = reactive<InventoryBalanceRow[]>([])

  const inventoryOrderLines = computed(() => {
    const result = new Map(options.orders().flatMap(order => order.lines.map(line => [line.id, line] as const)))
    for (const order of options.orders()) for (const plan of order.split_records ?? []) {
      if (plan.status !== 'ACTIVE') continue
      for (const target of plan.targets) for (const line of target.lines) {
        const original = order.lines.find(paper => paper.id === line.order_line_id)
        if (!original) continue
        const stock = line.stock.reduce((sum, part) => sum + Number(part.quantity), 0)
        result.set(line.target_line_id, { ...original, id: line.target_line_id,
          required_quantity: String(stock + Number(line.pending_quantity)),
          received_quantity: String(stock + Number(line.received_quantity)), remaining_quantity: line.pending_remaining })
      }
    }
    return result
  })

  function inventoryBalanceLatestDocumentNo(row: InventoryBalanceRow) {
    return row.latestDocumentNo
  }

  const inventoryBalances = computed(() => {
    const rows = localInventoryBalances.filter((row) => {
      const latestDocumentNo = inventoryBalanceLatestDocumentNo(row)
      const rowDate = row.inboundDate.slice(0, 10)
      const fields = [
        row.date,
        latestDocumentNo,
        row.customer,
        row.poNumber,
        row.itemNo,
        row.packagingType,
        row.paperQuality,
        row.specification,
        row.location,
      ]
      const dateMatches = (!(inventoryBalanceDateFrom.value || inventoryBalanceDateTo.value) || Boolean(rowDate))
        && (!inventoryBalanceDateFrom.value || rowDate >= inventoryBalanceDateFrom.value)
        && (!inventoryBalanceDateTo.value || rowDate <= inventoryBalanceDateTo.value)
      return row.balance > 0 && options.matchesCustomer(row.customer)
        && (inventoryBusinessKind.value === 'ALL' || (row.businessKinds || ['LEGACY']).includes(inventoryBusinessKind.value))
        && (!inventoryPaperType.value || row.packagingType === inventoryPaperType.value)
        && (!inventoryUnit.value || row.unit === inventoryUnit.value)
        && (!warehouseFilter.value || row.warehouse === warehouseFilter.value)
        && (!locationFilter.value || row.locationId === locationFilter.value)
        && dateMatches
        && options.includesSearch(fields)
    })
    return rows.sort((left, right) => {
      switch (inventoryBalanceSort.value) {
        case 'CUSTOMER_ASC': return inventoryTextCollator.compare(left.customer, right.customer)
        case 'CONTRACT_ASC': return inventoryTextCollator.compare(left.poNumber, right.poNumber)
        case 'ITEM_ASC': return inventoryTextCollator.compare(left.itemNo, right.itemNo)
        case 'LOCATION_ASC': return inventoryTextCollator.compare(left.location, right.location)
        case 'BALANCE_ASC': return left.balance - right.balance
        case 'BALANCE_DESC': return right.balance - left.balance
        case 'INBOUND_ASC':
        case 'INBOUND_DESC': {
          if (!left.inboundDate || !right.inboundDate) return Number(!left.inboundDate) - Number(!right.inboundDate)
          return inventoryBalanceSort.value === 'INBOUND_ASC'
            ? left.inboundDate.localeCompare(right.inboundDate)
            : right.inboundDate.localeCompare(left.inboundDate)
        }
        default: return 0
      }
    })
  })
  const hasInventoryBalanceFilters = computed(() => Boolean(
    inventoryBalanceSort.value !== 'DEFAULT' ||
    inventoryBusinessKind.value !== 'ALL' || inventoryPaperType.value || inventoryUnit.value
    ||
    options.customer.value !== '全部客户'
    || options.search.value.trim()
    || inventoryBalanceDateFrom.value
    || inventoryBalanceDateTo.value
    || warehouseFilter.value || locationFilter.value,
  ))
  const selectedInventoryBalances = computed(() => localInventoryBalances.filter((row) =>
    selectedInventoryTargetIds.value.includes(row.id),
  ))

  const selectedInventoryBalance = computed(() =>
    localInventoryBalances.find((row) => row.id === inventoryTargetId.value) ?? null,
  )

  function inventoryQuantity(value?: string | null) {
    return value == null || !Number.isFinite(Number(value)) ? '—' : Number(value).toLocaleString('zh-CN', { maximumFractionDigits: 4 })
  }
  function inventoryQuantityNotes(row?: Partial<CartonInventoryBalanceResponse>) {
    return ([['期初', row?.opening_quantity], ['调仓净额', row?.transfer_quantity], ['调整', row?.adjustment_quantity]] as const)
      .filter(([, value]) => value != null && Number(value) !== 0)
      .map(([label, value]) => `${label} ${label !== '期初' && Number(value) > 0 ? '+' : ''}${inventoryQuantity(value)} ${row?.unit || ''}`)
  }

  const showInventoryMoney = ref(false)
  const outboundMoneySummary = computed(() => moneyTotals(inventoryBulkMode.value
    ? selectedInventoryBalances.value.map(row => estimateMoney(row.money, inventoryBulkQuantities.value[row.id] || ''))
    : [estimateMoney(selectedInventoryBalance.value?.money, inventoryOperationQuantity.value)]))

  function mapMovement(row: CartonInventoryMovementResponse & Partial<import('@/api/cartonMovementHistory').CartonHistoryMovement>) {
    const movementType = row.source_type === 'WORKSHOP_RETURN'
      ? '领用退回' as const
      : row.source_type === 'HISTORY_INVENTORY'
      ? '期初' as const
      : row.movement_type === 'INBOUND'
      ? '入库' as const
      : row.movement_type === 'OUTBOUND'
        ? '出库' as const
        : row.movement_type === 'REVERSAL'
          ? '冲销' as const
          : '调整' as const
    return {
      id: row.id,
      date: formatShanghaiMovementTime(row.occurred_at),
      returnDate: row.return_date,
      returnDateBasis: row.return_date_basis,
      isReversed: row.is_reversed,
      returnable: row.returnable_quantity,
      returned: row.returned_quantity,
      workshopName: row.workshop_name,
      unit: row.unit,
      documentNo: row.document_no,
      customer: row.customer_name,
      poNumber: row.contract_no,
      itemNo: row.item_no,
      packagingType: row.packaging_type,
      paperQuality: row.paper_quality,
      specification: formatStockSpecification(row.specification, row.dimension_unit || inventoryOrderLines.value.get(row.order_line_id || '')?.dimension_unit),
      movementType,
      quantity: Number(row.quantity),
      balance: Number(row.balance),
      location: row.location,
      operator: row.actor_name,
      source: row.source_type === 'RECEIPT'
        ? '收料反馈'
        : row.source_type === 'HISTORY_INVENTORY'
          ? '历史库存导入'
          : [row.original_issue_document ? '原领用单 ' + row.original_issue_document : '', row.reason, row.workshop_name ? `领用车间：${row.workshop_name}` : ''].filter(Boolean).join('；'),
      money: row,
      rawMovementType: row.movement_type,
      sourceType: row.source_type,
      reversalOfMovementId: row.reversal_of_movement_id,
    }
  }

  function mapInventoryBalance(row: CartonInventoryBalanceResponse): InventoryBalanceRow {
    return {
      money: row,
      sourceRequests: row.source_requests,
      businessKinds: row.business_kinds || [row.order_line_id ? 'PURCHASE' : 'LEGACY'],
      id: row.position_key || row.inventory_key || row.order_line_id || JSON.stringify([
        row.customer_code,
        row.contract_no,
        row.item_no,
        row.packaging_type,
        row.paper_quality,
        row.specification,
        row.unit,
      ]),
      customer: row.customer_name,
      poNumber: row.contract_no,
      itemNo: row.item_no,
      packagingType: row.packaging_type,
      paperQuality: row.paper_quality,
      specification: formatStockSpecification(row.specification, row.dimension_unit || inventoryOrderLines.value.get(row.order_line_id || '')?.dimension_unit),
      unit: row.unit,
      orderLineId: row.order_line_id,
      latestMovementId: row.latest_movement_id,
      latestDocumentNo: row.latest_document_no
        || localMovements.find((movement) => movement.id === row.latest_movement_id)?.documentNo
        || '',
      balance: Number(row.balance),
      location: row.latest_location,
      date: row.latest_movement_at.replace('T', ' ').slice(0, 16),
      inboundDate: row.latest_inbound_at?.replace('T', ' ').slice(0, 16) ?? '',
      locationRevision: row.location_revision ?? 0,
      locationId: row.location_id, warehouse: row.warehouse, positionRevision: row.position_revision,
    }
  }

  function toggleVisibleInventoryBalances(selected: boolean) {
    const visibleIds = inventoryBalances.value.filter((row) => row.balance > 0).map((row) => row.id)
    selectedInventoryTargetIds.value = selected
      ? [...new Set([...selectedInventoryTargetIds.value, ...visibleIds])]
      : selectedInventoryTargetIds.value.filter((id) => !visibleIds.includes(id))
  }

  function clearInventoryBalanceFilters() {
    inventoryBalanceSort.value = 'DEFAULT'
    inventoryBusinessKind.value = 'ALL'; inventoryPaperType.value = ''; inventoryUnit.value = ''
    warehouseFilter.value = ''; locationFilter.value = ''
    options.customer.value = '全部客户'
    options.search.value = ''
    inventoryBalanceDateRange.value = { start: undefined, end: undefined }
  }

  async function openingInventoryImported(result: import('@/api/cartonProcurement').CartonHistoryInventoryImportResponse) {
    const factory = options.factory()
    const message = `期初库存已入账 ${result.imported_count} 行，跳过 ${result.skipped_count} 行。`
    try {
      await refreshInventoryLedger()
      if (factory === options.factory()) options.actionMessage.value = message
    } catch (error) {
      if (factory === options.factory()) options.reportActionFailure(`${message} 库存列表刷新失败：${getApiErrorMessage(error)}。请刷新查看；不要重复登记。`, 'warning')
    }
  }

  function openInventoryRelocation(row: InventoryBalanceRow, opener: Event | HTMLElement | null) {
    inventoryDialogTrigger.value = opener instanceof Event ? opener.currentTarget as HTMLElement | null : opener
    relocationTarget.value = { ...row }
    relocationLocation.value = ''
    relocationQuantity.value = row.balance
    relocationNote.value = ''
    relocationFeedback.value = ''
    showInventoryRelocation.value = true
  }

  async function submitInventoryRelocation() {
    if (!options.connected.value) return
    const target = relocationTarget.value
    const factoryId = options.factory()
    if (!target || relocationBusy.value) return
    const location = relocationLocation.value.trim()
    if (!location || location === target.locationId) {
      relocationFeedback.value = !location ? '请填写目标仓位。' : '目标仓位与当前仓位相同。'
      return
    }
    if (!Number.isFinite(relocationQuantity.value) || relocationQuantity.value <= 0 || relocationQuantity.value > target.balance
      || Math.abs(relocationQuantity.value * 10000 - Math.round(relocationQuantity.value * 10000)) > 0.00001) {
      relocationFeedback.value = '调仓数量须大于零、不超过本仓结存，最多四位小数。'
      return
    }
    relocationBusy.value = true
    relocationFeedback.value = ''
    try {
      const result = await cartonPositionsApi.transfer({
        factory_id: factoryId, position_key: target.id,
        expected_position_revision: target.positionRevision || 0,
        location_id: location, quantity: relocationQuantity.value, note: relocationNote.value.trim(),
      })
      if (options.factory() !== factoryId || relocationTarget.value !== target) return
      options.actionMessage.value = `调仓完成：${result.from_location} → ${result.to_location}，${result.quantity} ${target.unit}；总库存不变。`
      showInventoryRelocation.value = false
      try {
        await refreshInventoryLedger()
      } catch (error) {
        if (options.factory() === factoryId) options.reportActionFailure(`${options.actionMessage.value} 库存列表刷新失败：${getApiErrorMessage(error)}。可稍后点击刷新，勿重复调仓。`, 'warning')
      }
    } catch (error) {
      if (options.factory() !== factoryId || relocationTarget.value !== target) return
      relocationFeedback.value = `调仓失败：${getApiErrorMessage(error)}`
    } finally {
      relocationBusy.value = false
    }
  }

  const mobileIssueEditor = ref(false)
  const mobileIssuePhotoOpen = ref(false)
  const mobileIssueRequested = ref<Record<string, string>>({})
  function toggleMobileIssuePosition(id: string) {
    if (selectedInventoryTargetIds.value.includes(id)) removeMobileIssuePosition(id)
    else selectedInventoryTargetIds.value = [...selectedInventoryTargetIds.value, id]
  }
  function removeMobileIssuePosition(id: string) {
    selectedInventoryTargetIds.value = selectedInventoryTargetIds.value.filter(value => value !== id)
    delete inventoryBulkQuantities.value[id]
    delete bulkWorkshops.value[id]
    delete mobileIssueRequested.value[id]
    inventoryOperationFeedback.value = ''
    if (!selectedInventoryTargetIds.value.length) setInventoryDialogOpen(false)
  }
  function openInventoryOperation(targetId: string, bulk: boolean, event?: Event) {
    const mobile = options.mobileWorkspace() === 'issue' && bulk
    const resumeMobile = mobile && mobileIssueEditor.value
    inventoryDialogTrigger.value = (event?.currentTarget ?? document.activeElement) as HTMLElement | null
    if (!resumeMobile) {
      outboundKind.value = 'USAGE'
      inventoryReturnDate.value = ''
      returnSuppliers.value = {}
      returnDocuments.value = {}
      outboundWorkshop.value = ''; bulkWorkshops.value = {}
      inventoryOperationDocumentNo.value = ''
      inventoryOperationReason.value = '客户要货'
      mobileIssueRequested.value = {}
    }
    inventoryBulkMode.value = bulk
    inventoryBulkQuantities.value = bulk
      ? Object.fromEntries(selectedInventoryBalances.value.map((row) => [
        row.id, resumeMobile ? inventoryBulkQuantities.value[row.id] ?? '' : '',
      ]))
      : {}
    mobileIssueEditor.value = mobile
    if (mobileIssueEditor.value) inventoryDialogTrigger.value?.blur()
    selectInventoryTarget(targetId)
    showInventoryOperation.value = true
  }

  function applyMobileIssuePhoto(draft: IssuePhotoDraft) {
    if (!options.mobileIssueReady() || options.mobileWorkspace() !== 'issue') return
    if (mobileIssueEditor.value && inventoryOperationDocumentNo.value.trim()
      && inventoryOperationDocumentNo.value.trim() !== draft.documentNo) return
    const available = new Set(localInventoryBalances.filter(row => row.balance > 0).map(row => row.id))
    const positions = draft.positions.filter(id => available.has(id))
    if (!positions.length) return
    selectedInventoryTargetIds.value = [...new Set([...selectedInventoryTargetIds.value, ...positions])]
    openInventoryOperation('', true)
    if (draft.documentNo && !inventoryOperationDocumentNo.value.trim()) inventoryOperationDocumentNo.value = draft.documentNo
    mobileIssueRequested.value = Object.fromEntries(positions.flatMap(id => draft.requested[id] ? [[id, draft.requested[id]]] : []))
  }

  function clearMobileIssueSelection() {
    selectedInventoryTargetIds.value = []
    mobileIssueEditor.value = false
    mobileIssueRequested.value = {}
  }

  function setInventoryDialogOpen(open: boolean) {
    if (!inventoryOperationBusy.value) showInventoryOperation.value = open
  }

  function restoreInventoryFocus(event: Event) {
    event.preventDefault()
    inventoryDialogTrigger.value?.focus()
  }

  function focusMobileIssue(event: Event) {
    if (!mobileIssueEditor.value) return
    event.preventDefault()
    if (event.target instanceof HTMLElement) event.target.focus({ preventScroll: true })
  }

  function selectInventoryTarget(targetId: string) {
    inventoryTargetId.value = targetId
    const target = localInventoryBalances.find((row) => row.id === targetId)
    inventoryOperationLocation.value = target?.location ?? ''
    inventoryOperationQuantity.value = ''
    inventoryOperationFeedback.value = ''
  }

  async function refreshInventoryLedger() {
    const message = options.actionMessage.value, factory = options.factory()
    const result = await options.reload(options.factory())
    if (options.factory() === factory) options.actionMessage.value = message
    if (result && !result.success) throw new Error(result.error)
  }

  async function submitInventoryOperation() {
    if (!options.connected.value) return
    if (inventoryOperationBusy.value) return
    if (outboundKind.value === 'RETURN' && (!inventoryReturnDate.value || inventoryReturnDate.value > options.businessToday())) {
      inventoryOperationFeedback.value = '请填写不晚于今天的实际退货交接日期。'
      return
    }
    const target = selectedInventoryBalance.value
    const amount = Number(inventoryOperationQuantity.value)
    if (!target) {
      inventoryOperationFeedback.value = '请先选择需要出库的库存记录。'
      return
    }
    if (!Number.isFinite(amount) || amount <= 0) {
      inventoryOperationFeedback.value = '出库数量必须大于 0。'
      return
    }
    if (!inventoryOperationDocumentNo.value.trim() || !inventoryOperationReason.value.trim()) {
      inventoryOperationFeedback.value = '请填写来源单据号和业务原因。'
      return
    }
    const factoryId = options.factory()
    inventoryOperationBusy.value = true
    inventoryOperationFeedback.value = ''
    try {
      await cartonProcurementApi.createInventoryMovement({
        factory_id: factoryId,
        order_line_id: target.orderLineId,
        reference_movement_id: target.orderLineId ? null : target.latestMovementId,
        ...(!target.orderLineId && openingProof(target.id)),
        movement_type: 'OUTBOUND',
        location_id: target.locationId, issue_kind: outboundKind.value,
        ...(outboundKind.value === 'RETURN' ? { return_date: inventoryReturnDate.value } : {}),
        workshop_id: outboundWorkshop.value,
        quantity: amount,
        location: target.locationId ? '' : inventoryOperationLocation.value.trim(),
        document_no: inventoryOperationDocumentNo.value.trim(),
        reason: inventoryOperationReason.value.trim(),
      })
      if (options.factory() !== factoryId) return
      // A successful write stays successful even if the following read fails.
      inventoryOperationQuantity.value = ''
      inventoryOperationDocumentNo.value = ''
      inventoryOperationReason.value = '客户要货'
      inventoryOperationFeedback.value = '出库已登记。'
      options.actionMessage.value = inventoryOperationFeedback.value
      showInventoryOperation.value = false
      try {
        await refreshInventoryLedger()
      } catch (error) {
        if (options.factory() !== factoryId) return
        inventoryOperationFeedback.value += ` 结存刷新失败：${getApiErrorMessage(error)}。请稍后刷新台账，勿重复登记。`
        options.reportActionFailure(inventoryOperationFeedback.value, 'warning')
      }
      if (options.factory() !== factoryId) return
      options.actionMessage.value = inventoryOperationFeedback.value
    } catch (error) {
      if (options.factory() !== factoryId) return
      inventoryOperationFeedback.value = `出库失败：${getApiErrorMessage(error)}`
      options.reportActionFailure(inventoryOperationFeedback.value)
    } finally {
      inventoryOperationBusy.value = false
    }
  }

  async function submitBulkInventoryOutbound() {
    if (inventoryOperationBusy.value || !options.connected.value) return
    if (outboundKind.value === 'RETURN' && (!inventoryReturnDate.value || inventoryReturnDate.value > options.businessToday())) {
      inventoryOperationFeedback.value = '请填写不晚于今天的实际退货交接日期。'
      return
    }
    if (outboundKind.value === 'OTHER' && !inventoryOperationReason.value.trim()) {
      inventoryOperationFeedback.value = '其他出库请填写具体用途。'
      return
    }
    const rows = selectedInventoryBalances.value
    if (!rows.length || rows.length !== selectedInventoryTargetIds.value.length) {
      inventoryOperationFeedback.value = '请先勾选当前有结存的库存记录。'
      return
    }
    if (!inventoryOperationDocumentNo.value.trim()) {
      inventoryOperationFeedback.value = '批量出库前请填写来源单据号。'
      return
    }
    for (const row of rows) {
      const raw = String(inventoryBulkQuantities.value[row.id] ?? '').trim()
      const amount = Number(raw)
      const label = `${row.poNumber || row.customer} · ${row.itemNo} · ${row.packagingType} · ${row.location || '仓位未设置'}`
      if (!/^\d+(\.\d{1,4})?$/.test(raw) || !Number.isFinite(amount) || amount <= 0) {
        inventoryOperationFeedback.value = `${label}：请填写大于 0 的本次出库数量，最多 4 位小数。`
        return
      }
      if (amount > row.balance) {
        inventoryOperationFeedback.value = `${label}：本次出库数量不能超过当前结存 ${options.formatNumber(row.balance)} ${row.unit}。`
        return
      }
    }
    const factoryId = options.factory()
    inventoryOperationBusy.value = true
    inventoryOperationFeedback.value = ''
    try {
      await cartonProcurementApi.createInventoryMovementsBulk({
        factory_id: factoryId,
        document_no: inventoryOperationDocumentNo.value.trim(),
        reason: inventoryOperationReason.value.trim() || '客户要货',
        issue_kind: outboundKind.value, workshop_id: outboundWorkshop.value,
        ...(outboundKind.value === 'RETURN' ? { return_date: inventoryReturnDate.value } : {}),
        items: rows.map((row) => ({
          order_line_id: row.orderLineId,
          reference_movement_id: row.orderLineId ? null : row.latestMovementId,
          ...(!row.orderLineId && openingProof(row.id)),
          quantity: Number(inventoryBulkQuantities.value[row.id]),
          location_id: row.locationId, workshop_id: bulkWorkshops.value[row.id] || outboundWorkshop.value,
          location: row.locationId ? '' : row.location,
        })),
      })
      if (options.factory() !== factoryId) return
      selectedInventoryTargetIds.value = []
      inventoryBulkQuantities.value = {}
      mobileIssueRequested.value = {}
      inventoryOperationDocumentNo.value = ''
      inventoryOperationReason.value = '客户要货'
      inventoryOperationFeedback.value = `已按填写数量批量出库 ${rows.length} 条记录。`
      options.actionMessage.value = inventoryOperationFeedback.value
      showInventoryOperation.value = false
      try {
        await refreshInventoryLedger()
      } catch (error) {
        if (options.factory() !== factoryId) return
        inventoryOperationFeedback.value += ` 结存刷新失败：${getApiErrorMessage(error)}。请稍后刷新台账，勿重复出库。`
        options.reportActionFailure(inventoryOperationFeedback.value, 'warning')
      }
      if (options.factory() !== factoryId) return
      options.actionMessage.value = inventoryOperationFeedback.value
    } catch (error) {
      if (options.factory() !== factoryId) return
      inventoryOperationFeedback.value = `批量出库失败：${getApiErrorMessage(error)}`
      options.reportActionFailure(inventoryOperationFeedback.value)
    } finally {
      inventoryOperationBusy.value = false
      if (!selectedInventoryTargetIds.value.length) mobileIssueEditor.value = false
    }
  }

  function bulkOutboundRemaining(row: InventoryBalanceRow) {
    const raw = String(inventoryBulkQuantities.value[row.id] ?? '').trim()
    const amount = Number(raw)
    return raw && Number.isFinite(amount) && amount > 0 && amount <= row.balance
      ? `${Number((row.balance - amount).toFixed(4)).toLocaleString('zh-CN', { maximumFractionDigits: 4 })} ${row.unit}`
      : '—'
  }

  function movementCanReverse(row: InventoryMovementViewRow) {
    return options.connected.value
      && options.canWrite()
      && !['ORDER_REPLENISHMENT', 'STOCKTAKE'].includes(row.sourceType ?? '')
      && ['OUTBOUND', 'ADJUSTMENT'].includes(row.rawMovementType ?? '')
      && !Number(row.returned)
      && !row.isReversed
      && !localMovements.some((candidate) => candidate.reversalOfMovementId === row.id)
  }

  function openInventoryReversal(row: InventoryMovementViewRow) {
    reversingMovementId.value = row.id
    reversalReason.value = '原单录入有误，冲销重录'
  }

  async function confirmInventoryReversal() {
    options.clearActionNotice()
    if (!reversingMovementId.value || !reversalReason.value.trim()) {
      options.reportActionFailure('冲销必须填写原因。')
      return
    }
    reversalBusy.value = true
    const factoryId = options.factory(), movementId = reversingMovementId.value
    let saved = false
    try {
      await cartonProcurementApi.reverseInventoryMovement(
        factoryId,
        movementId,
        reversalReason.value.trim(),
      )
      saved = true
      if (factoryId !== options.factory()) return
      options.actionMessage.value = `库存流水 ${movementId} 已冲销；原记录未被覆盖。`
      reversingMovementId.value = ''
      reversalReason.value = ''
      await refreshInventoryLedger()
    } catch (error) {
      if (factoryId === options.factory()) options.reportActionFailure(saved
        ? `库存流水 ${movementId} 已冲销，但库存刷新失败：${getApiErrorMessage(error)}。请刷新查看，勿重复冲销。`
        : `库存冲销失败：${getApiErrorMessage(error)}`, saved ? 'warning' : 'error')
    } finally {
      reversalBusy.value = false
    }
  }

  return {
    showInventoryOperation, showInventoryRelocation, relocationTarget, relocationLocation,
    relocationQuantity, inventoryPaperType, inventoryUnit, inventoryBusinessKind, inventoryKindLabels,
    inventoryPaperOptions, inventoryUnitOptions, warehouseFilter, locationFilter, outboundWorkshop,
    bulkWorkshops, outboundKind, inventoryReturnDate, returnSuppliers, returnDocuments, outboundKinds, relocationNote, relocationBusy,
    relocationFeedback, inventoryBulkMode, inventoryBulkQuantities, inventoryTargetId,
    inventoryOperationQuantity, inventoryOperationDocumentNo, inventoryOutboundReasons,
    inventoryOperationReason, selectedInventoryTargetIds, inventoryBalanceSort,
    inventoryBalanceDateRange, inventoryBalanceDateFrom, inventoryBalanceDateTo,
    inventoryOperationBusy, inventoryOperationFeedback, reversingMovementId, reversalReason,
    reversalBusy, localMovements, localInventoryBalances, inventoryOrderLines,
    inventoryBalanceLatestDocumentNo, inventoryBalances, hasInventoryBalanceFilters,
    selectedInventoryBalances, selectedInventoryBalance, inventoryQuantity, inventoryQuantityNotes,
    showInventoryMoney, outboundMoneySummary, mapMovement, mapInventoryBalance,
    toggleVisibleInventoryBalances, clearInventoryBalanceFilters, openingInventoryImported,
    openInventoryRelocation, submitInventoryRelocation, mobileIssueEditor, mobileIssuePhotoOpen,
    mobileIssueRequested, toggleMobileIssuePosition, removeMobileIssuePosition,
    openInventoryOperation, applyMobileIssuePhoto, clearMobileIssueSelection, setInventoryDialogOpen,
    restoreInventoryFocus, focusMobileIssue, selectInventoryTarget, refreshInventoryLedger,
    submitInventoryOperation, submitBulkInventoryOutbound, bulkOutboundRemaining, movementCanReverse,
    openInventoryReversal, confirmInventoryReversal,
  }
}
