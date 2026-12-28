<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import {
  customerOrderLedgerApi,
  customerOrderLedgerSourceUrl,
  type CustomerOrderLedgerCapabilities,
  type CustomerOrderLedgerDetail,
  type CustomerOrderLedgerLine,
  type CustomerOrderLedgerItem,
  type JpEnquiryLedgerLine,
  type CustomerOrderLedgerView,
} from '@/api/customerOrderLedger'
import { customerOrderHistoryApi } from '@/api/customerOrderHistory'
import CartonHuakangBScheduleDialog from '@/components/CartonHuakangBScheduleDialog.vue'
import JpEnquiryFields from './JpEnquiryFields.vue'
import CustomerOrderHistoryImport from './CustomerOrderHistoryImport.vue'
import { getApiErrorMessage, getApiErrorMessageAsync } from '@/lib/http'
import type { FeedbackContext } from '@/api/moduleFeedback'
import { useDialogFocus } from '@/composables/useDialogFocus'

const props = withDefaults(defineProps<{
  factoryId: string
  factoryName: string
  initialView?: CustomerOrderLedgerView
  integratedLedger?: boolean
  displayMode?: 'ledger' | 'schedule'
  detailOnly?: boolean
  focusLineId?: string
  historyImportEnabled?: boolean
  localOnly?: boolean
}>(), { initialView: 'all', displayMode: 'ledger', historyImportEnabled: true, localOnly: false })

const emit = defineEmits<{ import: []; changed: []; 'close-detail': []; feedback: [context: FeedbackContext] }>()
const emptyCapabilities: CustomerOrderLedgerCapabilities = {
  read: false, write: false, dispatch: false, shipment_confirm: false, inbox_read: false, inbox_receive: false,
}
const capabilities = ref<CustomerOrderLedgerCapabilities>(emptyCapabilities)
const lines = ref<CustomerOrderLedgerItem[]>([])
const customers = ref<Array<{ code: string; name: string }>>([])
const total = ref(0)
const loading = ref(false)
const message = ref('')
const customerCode = ref('')
const view = ref<CustomerOrderLedgerView | 'enquiries'>(props.initialView)
const enquiryDetail = ref<JpEnquiryLedgerLine | null>(null)
const query = ref('')
const selected = ref<CustomerOrderLedgerDetail | null>(null)
const detailLoading = ref(false)
const detailDialog = ref<HTMLElement | null>(null)
const actionError = ref('')
const importedIndonesiaLine = ref('')
const indonesiaSource = ref<'' | 'RRI' | 'RRM'>('')
watch(() => selected.value?.line.id, () => { indonesiaSource.value = '' })
const actionBusy = ref(false)
const page = ref(1)
const amend = ref({ quantity: '', requested_ship_date: '', note: '', reason: '' })
const cancelReason = ref('')
const restoreReason = ref('')
const statusConfirmation = ref<'cancel' | 'restore' | null>(null)
const recipients = ref<Array<'pmc' | 'warehouse' | 'injection' | 'cutting'>>([])
const shipment = ref({ quantity: '', ship_date: '', document_no: '', note: '', idempotency_key: '' })
const reversalReason = ref('')
const historyOpening = ref({ quantity: '', reason: '' })
const showHistoryImport = ref(false)
const huakangB = computed(() => props.factoryId === 'huakang-b' && !props.localOnly)
const enquiryLedger = computed(() => huakangB.value && !props.detailOnly && props.displayMode === 'ledger')
const showEnquiries = computed(() => enquiryLedger.value && capabilities.value.jp_enquiries === true)
const showHeyuanExport = computed(() => !props.localOnly && !props.detailOnly && props.displayMode === 'ledger'
  && (huakangB.value ? capabilities.value.huakang_b_export === true : capabilities.value.ledger_export === true))
const appliedQuery = ref('')
const queryChanged = computed(() => query.value.trim() !== appliedQuery.value)
const exporting = ref(false)
let downloadRequest: AbortController | undefined

function cancelDownload() {
  downloadRequest?.abort()
  downloadRequest = undefined
  exporting.value = false
}

async function exportHeyuan() {
  if (!showHeyuanExport.value || loading.value || exporting.value || queryChanged.value || !total.value) return
  const request = new AbortController()
  downloadRequest = request
  exporting.value = true
  message.value = ''
  try {
    const data = await customerOrderLedgerApi.exportHeyuan(props.factoryId, {
      customerCode: customerCode.value, view: view.value, q: appliedQuery.value,
    }, request.signal)
    if (request.signal.aborted) return
    const url = URL.createObjectURL(data)
    const link = document.createElement('a')
    link.href = url
    link.download = (huakangB.value ? '华康B' : props.factoryName) + '_订单数据台账_河源业务统一排期.xlsx'
    try {
      link.click()
    } finally {
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    }
  } catch (error) {
    const detail = await getApiErrorMessageAsync(error)
    if (!request.signal.aborted) message.value = '无法导出河源统一排期，' + detail
  } finally {
    if (downloadRequest === request) {
      downloadRequest = undefined
      exporting.value = false
    }
  }
}

const historyReview = ref(false)
const importReceipt = ref('')
watch(() => props.historyImportEnabled, enabled => { if (!enabled) showHistoryImport.value = false })
let listRequestSequence = 0
let detailRequestSequence = 0
let actionSequence = 0

const displayLines = computed(() => lines.value)
const batchAllowed = computed(() => props.factoryId === 'huakang-c' && props.displayMode === 'ledger'
  && !props.detailOnly && capabilities.value.dispatch && capabilities.value.cutting_dispatch_enabled)
const batchIds = ref<string[]>([])
const batchDialog = ref<HTMLElement | null>(null)
const batchTrigger = ref<HTMLButtonElement | null>(null)
const phase = ref<'idle' | 'review' | 'sending' | 'done'>('idle')
const results = ref<Record<string, string>>({})
const sentCount = computed(() => Object.values(results.value).filter(s => s === '已下发').length)

function cuttingBlock(line: CustomerOrderLedgerLine) {
  if (line.status !== 'active' || line.data.document_kind === 'cancellation') return '已取消'
  if (line.cutting_dispatched) return '已发裁床'
  if (line.cutting_dispatched == null && line.dispatch_status !== 'unsent') return '请在详情核对'
  if (!(Number(line.quantity) > 0)) return '待补数量'
  if (!stringField(line.data, ['requested_ship_date']).trim()) return '待补交期'
  if (!(Number(line.remaining_quantity) > 0)) return '无待走货量'
  return ''
}
const availableLines = computed(() => batchAllowed.value && !loading.value
  ? displayLines.value.filter((line): line is CustomerOrderLedgerLine => line.status !== 'enquiry' && !cuttingBlock(line)) : [])
const picked = computed(() => availableLines.value.filter(line => batchIds.value.includes(line.id)))
const allPicked = computed(() => !!availableLines.value.length && availableLines.value.length === picked.value.length)
function resetBatch() {
  phase.value = 'idle'
  batchIds.value = []
  results.value = {}
}
watch(batchAllowed, resetBatch, { flush: 'sync' })
function closeBatch() {
  if (phase.value === 'sending') return
  const refresh = phase.value === 'done'
  phase.value = 'idle'
  if (refresh) {
    emit('changed')
    void loadList()
  }
}
useDialogFocus(() => phase.value !== 'idle', batchDialog, {
  onEscape: closeBatch, inertBackground: true,
  initialFocus: () => batchDialog.value,
  returnFocus: () => batchTrigger.value,
})

async function dispatchBatch() {
  if (phase.value !== 'review' || !picked.value.length || !batchAllowed.value) return
  const request = listRequestSequence
  const linesToSend = [...picked.value]
  const valid = () => request === listRequestSequence && batchAllowed.value && phase.value === 'sending'
  phase.value = 'sending'
  batchDialog.value?.focus()
  for (const line of linesToSend) {
    if (!valid()) return
    try {
      const saved = await customerOrderLedgerApi.dispatch(line.id, 'huakang-c', {
        expected_revision: line.revision, recipients: ['cutting'],
      })
      if (!valid()) return
      if (saved.id !== line.id || saved.factory_id !== 'huakang-c' || saved.version !== line.version || !saved.cutting_dispatched) {
        results.value[line.id] = '结果待核对，请刷新台账'
        break
      }
      results.value[line.id] = '已下发'
    } catch (error) {
      if (!valid()) return
      const status = (error as { response?: { status?: number } }).response?.status
      if (status === 401 || status === 403) {
        results.value[line.id] = '请核对登录状态和权限'
        break
      }
      if (!status || status >= 500 || status === 408 || status === 429) {
        results.value[line.id] = '结果待核对，请刷新台账'
        break
      }
      results.value[line.id] = status === 409 ? '版本冲突，请刷新后重新核对' : getApiErrorMessage(error)
    }
  }
  if (valid()) phase.value = 'done'
}

const pageCount = computed(() => Math.max(1, Math.ceil(total.value / 50)))
const requiresDispatchForEdit = computed(() => selected.value?.line.status === 'active'
  && selected.value.line.dispatch_status !== 'unsent')
const canEdit = computed(() => capabilities.value.write && selected.value?.line.status === 'active'
  && (!requiresDispatchForEdit.value || capabilities.value.dispatch))
const canRestore = computed(() => capabilities.value.write && selected.value?.line.status === 'cancelled' && selected.value?.line.data.document_kind !== 'cancellation'
  && (selected.value.line.dispatch_status === 'unsent' || capabilities.value.dispatch))
const canShip = computed(() => capabilities.value.shipment_confirm && selected.value?.line.status === 'active')
const canReverseShipment = computed(() => capabilities.value.shipment_confirm)
const canCorrectHistoryOpening = computed(() => Boolean(selected.value && historyMigrationFields(selected.value.line.data).length)
  && capabilities.value.write && capabilities.value.shipment_confirm
  && (selected.value?.line.dispatch_status === 'unsent' || capabilities.value.dispatch))
const title = computed(() => props.displayMode === 'schedule' ? `${props.factoryName}总排期` : `${props.factoryName}订单数据台账`)

const BUSINESS_FIELD_LABELS: Record<string, string> = {
  order_type: '订单类型', sample_quantity: '样板原数量', sample_unit: '样板单位', sample_requirements: '样板要求',
  po_no: '客户 P/O', contract_no: '合同号', customer_country: '客户/国家', country: '国家',
  product_no: '产品编号', parent_product_no: '母货号', product_name_zh: '中文名称', product_name_en: '英文名称',
  quantity: '订单数量', requested_ship_date: '客户要求交期', ship_date: '客户要求交期',
  units_per_carton: '装箱数', carton_count: '箱数', packaging: '包装', standard: '规格',
  unit_price_cny: '单价（CNY）', amount_cny: '金额（CNY）',
  unit_price_hkd: '单价（HKD）', amount_hkd: '金额（HKD）', unit_price_usd: '单价（USD）', amount_usd: '金额（USD）',
  line_q: '行要求', customer_q: '客户要求', note: '备注', remark: '备注', manual: '人工说明',
  label: '标签要求', customer_label: '客户标签', carton_mark: '箱唛', fabric_label: '布标', date_code: '日期码', barcode: '条码',
  port: '目的港', printing_requirement: '印刷要求', contact: '联系人', merchandiser: '跟单员',
  product_version: '版本备注',
  customer_release_no: '客户 Release 单号', factory_commit_date: '工厂承诺交期', planned_inspection_date: '验货日期',
  case_pack: '每箱数量', pack_qty: '每箱数量', master_carton_qty: '外箱数量', customer_po: '客户 P/O',
}
const INTERNAL_DATA_FIELDS = new Set([
  'id', 'issues', 'status', 'status_label', 'lineage', 'import_controls', 'source_kind',
  'source_po_file_name', 'received_date', 'input_template', 'target_template', 'item_sheet_name', 'recheck_notice', 'history_migration', 'history_fields', 'history_review',
])

function enquiryLabel(line: JpEnquiryLedgerLine) {
  if (line.jp_conflict) return 'JP 问单 · 同号多条待核对'
  const stage = line.jp_schedule?.stage
  if (stage === '确认单') return 'JP 确认单'
  return stage && stage !== '问单' ? `JP 问单 · 排期${stage}` : 'JP 问单'
}

function resetForFactory() {
  view.value = props.initialView
  enquiryDetail.value = null
  resetBatch()
  capabilities.value = emptyCapabilities
  listRequestSequence += 1
  detailRequestSequence += 1
  actionSequence += 1
  lines.value = []
  customers.value = []
  total.value = 0
  selected.value = null
  statusConfirmation.value = null
  restoreReason.value = ''
  detailLoading.value = false
  customerCode.value = ''
  page.value = 1
  message.value = ''
  actionError.value = ''
  actionBusy.value = false
  historyOpening.value = { quantity: '', reason: '' }
  showHistoryImport.value = false
}

async function loadList() {
  cancelDownload()
  const search = query.value.trim()
  importReceipt.value = ''
  resetBatch()
  const token = ++listRequestSequence
  const factoryId = props.factoryId
  loading.value = true
  message.value = ''
  try {
    const onlyEnquiries = view.value === 'enquiries'
    const withEnquiries = enquiryLedger.value && !customerCode.value && (view.value === 'all' || onlyEnquiries)
    const [nextCapabilities, result] = await Promise.all([
      customerOrderLedgerApi.capabilities(factoryId),
      customerOrderLedgerApi.list(factoryId, {
        customerCode: customerCode.value, view: view.value === 'enquiries' ? 'all' : view.value,
        ...(withEnquiries ? { jpEnquiries: onlyEnquiries ? 'only' : 'include' } as const : {}),
        q: search, page: page.value,
      }),
    ])
    if (token !== listRequestSequence || factoryId !== props.factoryId) return
    capabilities.value = nextCapabilities
    lines.value = result.items.filter(line => line.factory_id === factoryId
      && (line.status === 'enquiry' ? withEnquiries && showEnquiries.value : !onlyEnquiries))
    appliedQuery.value = search
    customers.value = result.customers
    total.value = result.total
  } catch (error) {
    if (token !== listRequestSequence || factoryId !== props.factoryId) return
    lines.value = []
    total.value = 0
    message.value = `无法读取订单台账：${getApiErrorMessage(error)}`
  } finally {
    if (token === listRequestSequence) loading.value = false
  }
}

function applyFilters() {
  if (view.value === 'enquiries') customerCode.value = ''
  page.value = 1
  clearDetail()
  void loadList()
}

function goToPage(nextPage: number) {
  if (nextPage < 1 || nextPage > pageCount.value || nextPage === page.value) return
  page.value = nextPage
  clearDetail()
  void loadList()
}

function clearDetail() {
  if (actionBusy.value) return
  enquiryDetail.value = null
  if (props.detailOnly) listRequestSequence += 1
  detailRequestSequence += 1
  selected.value = null
  detailLoading.value = false
  statusConfirmation.value = null
  actionError.value = ''
  emit('close-detail')
}

const detailOpen = computed(() => Boolean(selected.value || enquiryDetail.value || detailLoading.value || ((props.detailOnly || props.focusLineId) && actionError.value)))
useDialogFocus(() => detailOpen.value, detailDialog, {
  onEscape: () => { if (statusConfirmation.value) statusConfirmation.value = null; else clearDetail() },
})

function showEnquiry(line: JpEnquiryLedgerLine) {
  detailRequestSequence += 1
  detailLoading.value = false
  selected.value = null
  actionError.value = ''
  enquiryDetail.value = line
}

async function openDetail(line: Pick<CustomerOrderLedgerLine, 'id'>) {
  enquiryDetail.value = null
  const token = ++detailRequestSequence
  const factoryId = props.factoryId
  detailLoading.value = true
  actionError.value = ''
  try {
    const detail = await customerOrderLedgerApi.detail(line.id, factoryId)
    if (token !== detailRequestSequence || factoryId !== props.factoryId) return
    if (detail.line.factory_id !== factoryId || detail.line.id !== line.id) throw new Error('返回的订单与当前选择不一致，请重新打开详情。')
    applyDetail(detail)
  } catch (error) {
    if (token !== detailRequestSequence || factoryId !== props.factoryId) return
    actionError.value = `无法读取订单详情：${getApiErrorMessage(error)}`
  } finally {
    if (token === detailRequestSequence) detailLoading.value = false
  }
}

function stringField(data: Record<string, unknown>, keys: string[]) {
  for (const key of keys) {
    const value = data[key]
    if (typeof value === 'string') return value
  }
  return ''
}

function businessFields(data: Record<string, unknown>) {
  return Object.entries(data).flatMap(([key, value]) => {
    const label = BUSINESS_FIELD_LABELS[key]
    if (!label || INTERNAL_DATA_FIELDS.has(key) || !['string', 'number', 'boolean'].includes(typeof value)) return []
    return [{ key, label, value: typeof value === 'boolean' ? (value ? '是' : '否') : (String(value) || '—') }]
  })
}

function lineageFields(data: Record<string, unknown>) {
  const lineage = data.lineage
  if (!lineage || typeof lineage !== 'object' || Array.isArray(lineage)) return []
  return Object.entries(lineage as Record<string, unknown>).flatMap(([key, value]) => {
    const label = BUSINESS_FIELD_LABELS[key]
    if (!label || !['string', 'number', 'boolean'].includes(typeof value)) return []
    return [{ key, label, value: typeof value === 'boolean' ? (value ? '是' : '否') : (String(value) || '—') }]
  })
}

function historyMigrationFields(data: Record<string, unknown>) {
  const migration = data.history_migration
  if (!migration || typeof migration !== 'object' || Array.isArray(migration)) return []
  const labels: Record<string, string> = {
    cutoff_date: '历史截止日期', opening_shipped_quantity: '期初已走货数量', original_opening_shipped_quantity: '原始期初已走货数量',
    sheet: '来源工作表', row: '来源行号', section: '原排期分组', reason: '迁入原因', actor: '迁入人员', confirmed_at: '确认时间',
    correction_reason: '更正原因', corrected_by: '更正人员', corrected_at: '更正时间',
  }
  return Object.entries(migration as Record<string, unknown>).flatMap(([key, value]) => {
    if (!labels[key] || !['string', 'number', 'boolean'].includes(typeof value)) return []
    const display = key === 'section'
      ? ({ unshipped: '未走货', shipped: '已走货', cancelled: '已取消' } as Record<string, string>)[String(value)] ?? String(value)
      : typeof value === 'boolean' ? (value ? '是' : '否') : (String(value) || '—')
    return [{ key, label: labels[key], value: display }]
  })
}

function historyMigrationOpening(data: Record<string, unknown>) {
  const migration = data.history_migration
  if (!migration || typeof migration !== 'object' || Array.isArray(migration)) return ''
  const value = (migration as Record<string, unknown>).opening_shipped_quantity
  return typeof value === 'string' || typeof value === 'number' ? String(value) : ''
}

function historyOriginalFields(data: Record<string, unknown>) {
  const fields = data.history_fields
  if (!Array.isArray(fields)) return []
  return fields.flatMap((field) => {
    if (!field || typeof field !== 'object' || Array.isArray(field)) return []
    const source = field as Record<string, unknown>
    const column = typeof source.column === 'string' ? source.column : ''
    const header = typeof source.header === 'string' && source.header.trim() ? source.header.trim() : '未命名原始字段'
    return [{ key: `${column}-${header}`, column, header, value: displayHistoryOriginalValue(source.value) }]
  })
}

function historyOriginalLocation(data: Record<string, unknown>) {
  const migration = data.history_migration
  if (!migration || typeof migration !== 'object' || Array.isArray(migration)) return ''
  const source = migration as Record<string, unknown>
  const sheet = typeof source.sheet === 'string' ? source.sheet : ''
  const row = typeof source.row === 'number' || typeof source.row === 'string' ? String(source.row) : ''
  return sheet && row ? `${sheet} · 第 ${row} 行` : sheet || (row ? `第 ${row} 行` : '')
}

function displayHistoryOriginalValue(value: unknown) {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') return String(value)
  try { return JSON.stringify(value) } catch { return '（无法显示的原始值）' }
}

function refreshHuakangB() {
  customerCode.value = ''
  query.value = ''
  view.value = 'all'
  applyFilters()
  emit('changed')
}

function handleHistoryMigrationSaved(result?: { customer: string; created: number; existing: number }) {
  showHistoryImport.value = false
  if (result) {
    customerCode.value = result.customer
    query.value = ''
    view.value = 'all'
  }
  page.value = 1
  clearDetail()
  void loadList()
  if (result) {
    importReceipt.value = `排期已入账，新增 ${result.created} 条，已有 ${result.existing} 条保留原记录。`
    emit('changed')
  }
}

function sourceKindLabel(kind: string) {
  return ({ formal: '正式 PO', supplementary: '补充合同', schedule: '原排期' } as Record<string, string>)[kind] ?? '订单原件'
}

function recipientLabel(recipient: string) {
  return ({ pmc: 'PMC', warehouse: '仓库', injection: '啤机部', cutting: '裁床部' } as Record<string, string>)[recipient] ?? recipient
}

function createIdempotencyKey() {
  return globalThis.crypto?.randomUUID?.() ?? `shipment-${Date.now()}-${Math.random().toString(36).slice(2)}`
}

function today() {
  const date = new Date()
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
}

function applyDetail(detail: CustomerOrderLedgerDetail) {
  selected.value = detail
  amend.value = {
    quantity: detail.line.quantity,
    requested_ship_date: stringField(detail.line.data, ['requested_ship_date', 'ship_date']),
    note: stringField(detail.line.data, ['note', 'remark']),
    reason: '',
  }
  cancelReason.value = ''
  restoreReason.value = ''
  statusConfirmation.value = null
  recipients.value = []
  shipment.value = { quantity: detail.line.remaining_quantity, ship_date: today(), document_no: '', note: '', idempotency_key: createIdempotencyKey() }
  reversalReason.value = ''
  historyOpening.value = { quantity: historyMigrationOpening(detail.line.data), reason: '' }
}

async function refreshAfterWrite(id: string, factoryId: string, actionToken: number) {
  if (!props.detailOnly) await loadList()
  if (actionToken !== actionSequence || factoryId !== props.factoryId) return
  const detailToken = ++detailRequestSequence
  const detail = await customerOrderLedgerApi.detail(id, factoryId)
  if (actionToken !== actionSequence || detailToken !== detailRequestSequence || factoryId !== props.factoryId) return
  if (detail.line.factory_id !== factoryId || detail.line.id !== id) throw new Error('返回的订单与当前选择不一致，请重新打开详情。')
  applyDetail(detail)
}

async function runAction(action: () => Promise<unknown>) {
  if (actionBusy.value || detailLoading.value) return
  const factoryId = props.factoryId
  const lineId = selected.value?.line.id
  if (!lineId) return
  const actionToken = ++actionSequence
  detailRequestSequence += 1
  actionError.value = ''
  actionBusy.value = true
  try {
    await action()
    if (actionToken !== actionSequence || factoryId !== props.factoryId) return
    emit('changed')
    await refreshAfterWrite(lineId, factoryId, actionToken)
  } catch (error) {
    if (actionToken !== actionSequence || factoryId !== props.factoryId) return
    actionError.value = getApiErrorMessage(error)
  } finally {
    if (actionToken === actionSequence) actionBusy.value = false
  }
}

async function importIndonesia() {
  const source = indonesiaSource.value
  if (!source || !selected.value || !capabilities.value.indonesia_schedule_import) return
  const { id, revision } = selected.value.line
  const factory = props.factoryId
  await runAction(async () => {
    await customerOrderLedgerApi.importIndonesia(id, factory, revision, source)
    if (props.factoryId === factory && selected.value?.line.id === id) importedIndonesiaLine.value = id + ':' + revision
  })
}

function submitAmend() {
  if (!selected.value || amend.value.reason.trim().length < 4) {
    actionError.value = '修改数量、交期或备注必须填写至少 4 个字的修改原因。'
    return
  }
  void runAction(() => customerOrderLedgerApi.amend(selected.value!.line.id, props.factoryId, {
    expected_revision: selected.value!.line.revision,
    quantity: amend.value.quantity,
    requested_ship_date: amend.value.requested_ship_date,
    note: amend.value.note,
    reason: amend.value.reason.trim(),
  }))
}

function prepareStatusChange(action: 'cancel' | 'restore') {
  if (actionBusy.value || detailLoading.value || !(action === 'cancel' ? canEdit.value : canRestore.value)) return
  const reason = action === 'cancel' ? cancelReason.value.trim() : restoreReason.value.trim()
  if (reason.length < 4 || reason.length > 500) {
    actionError.value = '取消或恢复订单必须填写 4 至 500 个字的原因。'
    return
  }
  actionError.value = ''
  statusConfirmation.value = action
}

function confirmStatusChange() {
  const action = statusConfirmation.value
  if (!action || !selected.value || actionBusy.value || detailLoading.value) return
  const reason = action === 'cancel' ? cancelReason.value.trim() : restoreReason.value.trim()
  if (!(action === 'cancel' ? canEdit.value : canRestore.value) || reason.length < 4 || reason.length > 500) {
    statusConfirmation.value = null
    actionError.value = '请重新核对操作权限和原因后确认。'
    return
  }
  const line = selected.value.line
  const factoryId = props.factoryId
  const payload = { expected_revision: line.revision, reason }
  statusConfirmation.value = null
  void runAction(() => action === 'cancel'
    ? customerOrderLedgerApi.cancel(line.id, factoryId, payload)
    : customerOrderLedgerApi.restore(line.id, factoryId, {
      ...payload, confirmed: true, notify_recipients: line.dispatch_status !== 'unsent',
    }))
}

function dispatchDate(data: Record<string, unknown>) {
  return stringField(data, props.integratedLedger ? ['requested_ship_date'] : ['requested_ship_date', 'ship_date'])
}
const deliveryDateMissing = computed(() => Boolean(selected.value && !dispatchDate(selected.value.line.data)))
const dispatchQuantityMissing = computed(() => props.integratedLedger && selected.value && !(Number(selected.value.line.quantity) > 0))

function submitDispatch() {
  if (deliveryDateMissing.value) {
    actionError.value = '客户交期待补，请在修改订单中补齐交期并保存后再发送。'
    return
  }
  if (dispatchQuantityMissing.value) {
    actionError.value = '请补齐有效订单数量并保存后再发送。'
    return
  }
  if (!selected.value || recipients.value.length === 0) {
    actionError.value = '请选择至少一个接收部门。'
    return
  }
  void runAction(() => customerOrderLedgerApi.dispatch(selected.value!.line.id, props.factoryId, {
    expected_revision: selected.value!.line.revision, recipients: recipients.value,
  }))
}

function submitShipment() {
  if (!selected.value || !shipment.value.quantity.trim() || !shipment.value.ship_date || !shipment.value.document_no.trim()) {
    actionError.value = '请填写出货单号、走货日期和数量。'
    return
  }
  void runAction(() => customerOrderLedgerApi.confirmShipment(selected.value!.line.id, props.factoryId, {
    expected_revision: selected.value!.line.revision,
    idempotency_key: shipment.value.idempotency_key,
    quantity: shipment.value.quantity,
    ship_date: shipment.value.ship_date,
    document_no: shipment.value.document_no.trim(),
    note: shipment.value.note,
  }))
}

function submitReversal(shipmentId: string) {
  if (!selected.value || reversalReason.value.trim().length < 4) {
    actionError.value = '撤销走货必须填写至少 4 个字的纠错原因。'
    return
  }
  void runAction(() => customerOrderLedgerApi.reverseShipment(shipmentId, props.factoryId, {
    expected_revision: selected.value!.line.revision, reason: reversalReason.value.trim(),
  }))
}

function submitHistoryOpeningCorrection() {
  if (!selected.value || !historyOpening.value.quantity.trim()) {
    actionError.value = '请填写更正后的期初已走货数量。'
    return
  }
  if (historyOpening.value.reason.trim().length < 4) {
    actionError.value = '更正历史期初必须填写至少 4 个字的原因。'
    return
  }
  void runAction(() => customerOrderHistoryApi.correctOpening(selected.value!.line.id, props.factoryId, {
    expected_revision: selected.value!.line.revision,
    opening_shipped_quantity: historyOpening.value.quantity.trim(),
    reason: historyOpening.value.reason.trim(),
  }))
}

async function loadFocusedDetail() {
  const factoryId = props.factoryId
  const id = props.focusLineId
  if (!id) return
  const token = ++listRequestSequence
  detailLoading.value = true
  try {
    const nextCapabilities = await customerOrderLedgerApi.capabilities(factoryId)
    if (token !== listRequestSequence || factoryId !== props.factoryId || id !== props.focusLineId) return
    capabilities.value = nextCapabilities
    await openDetail({ id })
  } catch (error) {
    if (token !== listRequestSequence) return
    detailLoading.value = false
    actionError.value = `无法读取订单详情：${getApiErrorMessage(error)}`
  }
}

watch(() => [props.factoryId, props.detailOnly, props.focusLineId, enquiryLedger.value], () => {
  cancelDownload()
  resetForFactory()
  capabilities.value = emptyCapabilities
  if (props.detailOnly) void loadFocusedDetail()
  else {
    const factory = props.factoryId, id = props.focusLineId
    void loadList().then(() => {
      if (id && factory === props.factoryId && id === props.focusLineId) return openDetail({ id })
    })
  }
}, { immediate: true })
watch(() => props.initialView, (next) => { view.value = next; applyFilters() })
watch(query, cancelDownload)
onBeforeUnmount(() => {
  cancelDownload()
  listRequestSequence += 1
  detailRequestSequence += 1
  actionSequence += 1
})
</script>

<template>
  <section class="ledger" data-testid="customer-order-ledger">
    <template v-if="!detailOnly">
    <header class="ledger__header">
      <div>
        <p class="ledger__eyebrow">订单事实台账</p>
        <h2>{{ title }}</h2>
        <p v-if="showEnquiries">按订单编号关联 JP 问单。转正后只列正单，可在详情查看原问单。「仅 JP 问单」显示未关联正单的记录。</p>
        <p v-else>{{ displayMode === 'schedule' ? '仅展示本厂各客户订单的公共字段、发送状态和走货数量。' : '显示本厂已保存的订单、版本、发送和业务人员凭出货单确认的分批走货记录。' }}</p>
      </div>
      <div class="ledger__header-actions">
        <button v-if="historyImportEnabled && huakangB" class="ledger__button" type="button" :disabled="!capabilities.read"
          @click="historyReview = true; showHistoryImport = true">核对历史统一表</button>
        <button v-if="historyImportEnabled" class="ledger__button" type="button" :disabled="!capabilities.read"
          :title="huakangB ? '上传 Justplay 原表，导出河源统一表或按客户入账' : '上传客户原排期，导出河源统一表或核对后迁入台账'"
          @click="historyReview = false; showHistoryImport = true">上传排期识别</button>
        <button class="ledger__button ledger__button--primary" type="button" @click="emit('import')">新建导入</button>
      </div>
    </header>

    <div class="ledger__filters" data-yl-help="customer-orders.filters">
      <input v-model="query" type="search" placeholder="搜索客户、参考号或产品编号" @keyup.enter="applyFilters">
      <select v-model="customerCode" :disabled="view === 'enquiries'" aria-label="筛选客户" @change="applyFilters"><option value="">全部客户</option><option v-for="customer in customers" :key="customer.code" :value="customer.code">{{ customer.name || customer.code }}</option></select>
      <select v-model="view" :aria-label="integratedLedger ? '筛选订单' : '筛选走货状态'" @change="applyFilters"><option value="all">{{ integratedLedger ? '全厂订单' : '全部订单' }}</option><option v-if="showEnquiries" value="enquiries">仅 JP 问单</option><option v-if="integratedLedger" value="needs_info">待处理 · 待补下发资料</option><option value="unshipped">未走货</option><option value="shipped">已走货</option><option value="cancelled">已取消</option></select>
      <button class="ledger__button" type="button" :disabled="loading" @click="loadList">{{ loading ? '加载中…' : '刷新' }}</button>
      <span>共 {{ total }} 条</span>
      <template v-if="showHeyuanExport">
        <button class="ledger__button" type="button" data-testid="ledger-export-heyuan"
          :disabled="loading || exporting || !total || queryChanged" @click="exportHeyuan">
          {{ exporting ? '正在生成排期…' : '导出河源统一排期' }}
        </button>
        <span role="status">{{ queryChanged ? '请按回车或点刷新应用搜索条件' : '导出筛选结果的全部页，无需上传原表' }}</span>
      </template>
    </div>
    <p v-if="integratedLedger && view === 'needs_info'" class="ledger__muted">显示有效订单中数量缺失、数量小于等于零或缺少客户要求交期的记录。</p>
    <p v-if="importReceipt" role="status">{{ importReceipt }}</p>
    <div v-if="batchAllowed" class="batch-bar">
      <span aria-live="polite">本页可下发 {{ availableLines.length }} 笔 · 已选 <strong>{{ picked.length }}</strong> 笔</span>
      <button ref="batchTrigger" class="ledger__button ledger__button--primary" type="button" :aria-disabled="!picked.length"
        @click="picked.length && (phase = 'review')">批量下发至裁床部</button>
    </div>
    <p v-if="message" class="ledger__message">{{ message }}</p>
    <div class="ledger__table-wrap">
      <table>
        <thead><tr><th v-if="batchAllowed"><input type="checkbox" aria-label="全选本页可下发订单" :checked="allPicked"
            :indeterminate="picked.length > 0 && !allPicked" :disabled="!availableLines.length"
            @change="batchIds = allPicked ? [] : availableLines.map(row => row.id)"></th><th>客户</th><th>参考号 / P/O</th><th>产品编号</th><th data-yl-help="customer-orders.quantity">订单数量</th><th>客户要求交期</th><th>已走货</th><th data-yl-help="customer-orders.remaining">未走货</th><th data-yl-help="customer-orders.status">状态</th><th>发送</th><th>版本</th><th></th></tr></thead>
        <tbody>
          <template v-for="line in displayLines" :key="line.id">
            <tr v-if="line.status === 'enquiry'"><td v-if="batchAllowed">问单</td>
              <td>{{ line.customer_name || '—' }}<div class="ledger__enquiry-mobile">{{ enquiryLabel(line) }}</div></td>
              <td class="mono">{{ line.reference_no || '—' }}<div v-if="line.data.order_number && line.data.po_no" class="ledger__muted">{{ line.data.po_no }}</div></td>
              <td class="mono">{{ line.product_no || '—' }}</td>
              <td>{{ line.quantity || '—' }}</td><td>{{ line.data.requested_ship_date || '—' }}</td>
              <td>—</td><td>—</td><td><strong>{{ enquiryLabel(line) }}</strong></td><td>—</td><td>—</td>
              <td><button type="button" class="ledger__link" @click="showEnquiry(line)">详情</button></td>
            </tr>
            <tr v-else :class="{ 'batch-picked': batchIds.includes(line.id) }">
            <td v-if="batchAllowed"><input v-if="!cuttingBlock(line)" v-model="batchIds" type="checkbox" :value="line.id" :disabled="loading"
              :aria-label="'选择 ' + line.reference_no + ' ' + line.product_no">
              <small v-else>{{ cuttingBlock(line) }}</small></td>
            <td>{{ line.customer_name || line.customer_code }}</td><td class="mono">{{ line.reference_no }}<div v-if="line.data.order_type === '样板单'" class="ledger__muted">样板单</div><div v-if="showEnquiries && line.jp_converted" class="ledger__muted">问单已转正</div></td><td class="mono">{{ line.product_no }}</td><td>{{ line.quantity ?? '待补' }}</td><td>{{ dispatchDate(line.data) || '待补' }}</td><td>{{ line.shipped_quantity }}</td><td>{{ line.remaining_quantity }}</td><td>{{ line.data.document_kind === 'cancellation' ? '取消通知已归档' : line.status === 'cancelled' ? '已取消' : line.data.intake_notice ? '有提醒' : '有效' }}</td><td>{{ line.dispatch_status === 'unsent' ? '未发送' : line.dispatch_status === 'changed' ? '有变更' : '已发送' }}</td><td>V{{ line.version }}</td><td><button class="ledger__link" type="button" @click="openDetail(line)">详情</button></td></tr>
          </template>
          <tr v-if="!loading && displayLines.length === 0"><td :colspan="batchAllowed ? 12 : 11">当前筛选范围没有订单记录。</td></tr>
        </tbody>
      </table>
    </div>
    <footer class="ledger__pagination" aria-label="订单台账分页">
      <span>第 {{ page }} / {{ pageCount }} 页</span>
      <button class="ledger__button" type="button" :disabled="loading || page <= 1" @click="goToPage(page - 1)">上一页</button>
      <button class="ledger__button" type="button" :disabled="loading || page >= pageCount" @click="goToPage(page + 1)">下一页</button>
    </footer>
    </template>

    <Teleport to="body">
      <div v-if="phase !== 'idle'" class="ledger__backdrop batch-shade" @click.self="closeBatch">
        <section ref="batchDialog" class="batch-sheet" role="dialog" aria-modal="true" aria-labelledby="batch-heading" tabindex="-1">
          <header>
            <p class="ledger__eyebrow">华康 C · 订单下发</p>
            <h3 id="batch-heading">{{ phase === 'done' ? '裁床下发结果' : '核对下发至裁床部的订单' }}</h3>
            <p role="status">{{ phase === 'review' ? '共 ' + picked.length + ' 笔，首次下发后裁床自动接单。' : '已下发 ' + sentCount + ' / ' + picked.length + ' 笔' }}</p>
          </header>
          <div class="ledger__table-wrap" tabindex="0" aria-label="本次下发明细">
            <table>
              <thead><tr><th>客户 / 参考号</th><th>货号 / 品名</th><th>订单数量</th><th>客户交期</th><th>版本</th><th v-if="phase !== 'review'">结果</th></tr></thead>
              <tbody><tr v-for="line in picked" :key="line.id">
                <td>{{ line.customer_name || line.customer_code }}<br>{{ line.reference_no }}</td>
                <td><strong>{{ line.product_no }}</strong><br>{{ line.data.product_name_zh || line.data.product_name_en }}
                  <p v-if="line.data.intake_notice || line.data.recheck_notice">{{ line.data.intake_notice || line.data.recheck_notice }}</p>
                </td>
                <td>{{ line.quantity }}<p v-if="Number(line.shipped_quantity)">已走货 {{ line.shipped_quantity }}</p></td>
                <td>{{ line.data.requested_ship_date }}</td><td>V{{ line.version }}</td>
                <td v-if="phase !== 'review'" :class="{ 'batch-warn': phase === 'done' && results[line.id] !== '已下发' }">{{ results[line.id] || (phase === 'done' ? '未执行' : '处理中') }}</td>
              </tr></tbody>
            </table>
          </div>
          <footer>
            <button class="ledger__button" type="button" :disabled="phase === 'sending'" @click="closeBatch">{{ phase === 'done' ? '返回并刷新台账' : '返回修改' }}</button>
            <button v-if="phase !== 'done'" class="ledger__button ledger__button--primary" type="button" :disabled="phase !== 'review'" @click="dispatchBatch">{{ phase === 'sending' ? '下发中…' : '确认下发 ' + picked.length + ' 笔' }}</button>
          </footer>
        </section>
      </div>
    </Teleport>
    <div v-if="detailOpen" class="ledger__backdrop" @click.self="clearDetail">
      <aside ref="detailDialog" class="ledger__detail" role="dialog" aria-modal="true" :aria-label="enquiryDetail ? 'JP 问单详情' : '订单详情'" tabindex="-1">
        <button class="ledger__close" type="button" aria-label="关闭详情" :disabled="actionBusy" @click="clearDetail">×</button>
        <p v-if="detailLoading">正在读取详情…</p>
        <p v-else-if="!selected && actionError" class="ledger__message">{{ actionError }}</p>
        <template v-else-if="enquiryDetail">
          <h3>JP 问单详情</h3>
          <JpEnquiryFields :enquiry="enquiryDetail" />
        </template>
        <template v-else-if="selected">
          <h3>{{ selected.line.customer_name || selected.line.customer_code }} · {{ selected.line.product_no }}</h3>
          <p class="ledger__muted">参考号 {{ selected.line.reference_no }} · V{{ selected.line.version }} · 修订 {{ selected.line.revision }}</p>
          <details v-if="showEnquiries && selected.jp_enquiry" class="ledger__details">
            <summary>原 JP 问单 · {{ selected.jp_enquiry.data.order_number }}</summary>
            <JpEnquiryFields :enquiry="selected.jp_enquiry" original />
          </details>
          <button v-if="!localOnly" type="button" class="ledger__button" @click="emit('feedback', { page: '订单详情', section: displayMode === 'schedule' ? 'schedule' : 'ledger', order_id: selected.line.id, customer_code: selected.line.customer_code, order_reference: selected.line.reference_no, product_no: selected.line.product_no, error_message: actionError.slice(0, 1000) || undefined })">反馈此订单的问题</button>
          <p v-if="actionError" class="ledger__message">{{ actionError }}</p>
          <button v-if="actionError" type="button" class="ledger__button" :disabled="actionBusy || detailLoading" @click="openDetail({ id: selected.line.id })">刷新订单详情后核对</button>
          <p v-if="typeof selected.line.data.recheck_notice === 'string'" class="ledger__recheck">{{ selected.line.data.recheck_notice }}</p>
          <p v-if="selected.line.data.intake_notice" class="ledger__recheck" role="status">{{ selected.line.data.intake_notice }}</p>
          <section v-if="historyMigrationFields(selected.line.data).length"><h4>历史排期迁入期初</h4><p class="ledger__muted">历史截止日期包含当日走货。该期初不是新的出货单；截止日期后的实际走货仍须凭出货单确认。</p><dl><template v-for="field in historyMigrationFields(selected.line.data)" :key="field.key"><dt>{{ field.label }}</dt><dd>{{ field.value }}</dd></template></dl><div v-if="canCorrectHistoryOpening" class="ledger__history-correction"><h5>更正期初走货</h5><p class="ledger__muted">更正会保留原始期初和原因；已发送订单还需要订单发送权限。</p><div class="ledger__form"><label>更正后的期初已走货数量<input v-model="historyOpening.quantity" type="text"></label><label>更正原因（至少 4 个字）<textarea v-model="historyOpening.reason" rows="2" /></label><button class="ledger__button ledger__button--primary" type="button" :disabled="actionBusy" @click="submitHistoryOpeningCorrection">保存历史期初更正</button></div></div></section>
          <section v-if="historyOriginalFields(selected.line.data).length"><h4>历史排期原始字段</h4><details class="ledger__details"><summary>展开原排期字段{{ historyOriginalLocation(selected.line.data) ? `（${historyOriginalLocation(selected.line.data)}）` : '' }}</summary><dl><template v-for="field in historyOriginalFields(selected.line.data)" :key="field.key"><dt>{{ field.header }}{{ field.column ? `（${field.column}列）` : '' }}</dt><dd>{{ field.value }}</dd></template></dl></details></section>
          <section><h4>原件与客户字段</h4><p v-if="selected.sources.length === 0" class="ledger__muted">暂无关联原件。</p><ul><li v-for="source in selected.sources" :key="source.id"><a :href="customerOrderLedgerSourceUrl(source.id, factoryId)" target="_blank" rel="noopener">{{ source.file_name }}</a> <small>{{ sourceKindLabel(source.kind) }}</small></li></ul><dl v-if="businessFields(selected.line.data).length"><template v-for="field in businessFields(selected.line.data)" :key="field.key"><dt>{{ field.label }}</dt><dd>{{ field.value }}</dd></template></dl><p v-else class="ledger__muted">暂无可展示的客户字段。</p><details v-if="lineageFields(selected.line.data).length" class="ledger__details"><summary>字段来源说明</summary><dl><template v-for="field in lineageFields(selected.line.data)" :key="field.key"><dt>{{ field.label }}</dt><dd>{{ field.value }}</dd></template></dl></details></section>
          <section><h4>版本记录</h4><div class="ledger__versions"><details v-for="item in selected.versions" :key="`${item.version}-${item.created_at}`" class="ledger__details"><summary>V{{ item.version }} · {{ item.reason || '初始确认' }} · {{ item.actor }} · {{ item.created_at }}</summary><dl v-if="businessFields(item.data).length"><template v-for="field in businessFields(item.data)" :key="field.key"><dt>{{ field.label }}</dt><dd>{{ field.value }}</dd></template></dl><p v-else class="ledger__muted">该版本没有可展示的客户字段。</p></details></div></section>
          <section><h4>发送记录</h4><p v-if="localOnly" class="ledger__recheck">本机试用：发送只写入这台电脑的部门收件记录，不会通知线上员工或更新正式仓库。</p><p v-if="selected.dispatches.length === 0" class="ledger__muted">尚未发送给接收部门。</p><ul v-else><li v-for="item in selected.dispatches" :key="item.id">{{ recipientLabel(item.recipient) }} · V{{ item.version }} · {{ item.status === 'received' ? '已接收' : '已发送' }} · {{ item.created_at }}<template v-if="item.received_at"> · 接收于 {{ item.received_at }}{{ item.received_by ? `（${item.received_by}）` : '' }}</template></li></ul></section>
          <section v-if="capabilities.write && selected.line.status === 'active'"><h4>修改订单</h4><p v-if="requiresDispatchForEdit && !capabilities.dispatch" class="ledger__muted">该订单已发送；修改或取消需要订单发送权限。</p><div class="ledger__form"><label>数量<input v-model="amend.quantity" type="text"></label><label>客户要求交期<input v-model="amend.requested_ship_date" type="date"></label><label>备注<textarea v-model="amend.note" rows="2" /></label><label>修改原因（必填）<textarea v-model="amend.reason" rows="2" /></label><button class="ledger__button ledger__button--primary" type="button" :disabled="actionBusy || !canEdit" @click="submitAmend">保存修改</button></div></section>
          <section v-if="capabilities.dispatch && selected.line.status === 'active'"><h4>发送接收部门</h4><p v-if="dispatchQuantityMissing" class="ledger__recheck">请补齐有效订单数量并保存后再发送。</p><p v-if="deliveryDateMissing" class="ledger__recheck" data-testid="pending-delivery-date">客户交期待补，订单已保留。请在修改订单中补齐交期并保存后再发送；仅在输入框填写尚未生效。</p><div class="ledger__checks"><label><input v-model="recipients" type="checkbox" value="pmc"> PMC</label><label><input v-model="recipients" type="checkbox" value="warehouse"> 仓库</label><label><input v-model="recipients" type="checkbox" value="injection"> 啤机部</label><label v-if="capabilities.cutting_dispatch_enabled"><input v-model="recipients" type="checkbox" value="cutting"> 裁床部</label></div><button class="ledger__button" type="button" :disabled="actionBusy || deliveryDateMissing || !!dispatchQuantityMissing" @click="submitDispatch">发送订单</button></section>
          <section v-if="!localOnly && capabilities.indonesia_schedule_import && selected.line.status === 'active'">
            <h4>印尼接单排期</h4>
            <p class="ledger__muted">确认这条明细属于印尼订单后，将按当前厂区和客户导入。</p>
            <label>印尼排期来源 <select v-model="indonesiaSource"><option disabled value="">请选择</option><option>RRI</option><option>RRM</option></select></label>
            <button class="ledger__button" type="button" :disabled="!indonesiaSource || actionBusy || detailLoading" @click="importIndonesia">将此明细作为印尼订单导入</button>
            <p v-if="importedIndonesiaLine === selected.line.id + ':' + selected.line.revision" role="status">已导入印尼接单排期</p>
          </section>
          <section v-if="canShip"><h4>凭出货单确认分批走货</h4><div class="ledger__form"><label>走货数量<input v-model="shipment.quantity" type="text"></label><label>走货日期<input v-model="shipment.ship_date" type="date"></label><label>出货单号<input v-model="shipment.document_no" type="text"></label><label>备注<textarea v-model="shipment.note" rows="2" /></label><button class="ledger__button ledger__button--primary" type="button" :disabled="actionBusy" @click="submitShipment">确认走货</button></div></section>
          <section><h4>走货批次与纠错</h4><p v-if="selected.shipments.length === 0" class="ledger__muted">暂无走货确认。</p><ul class="ledger__shipments"><li v-for="item in selected.shipments" :key="item.id"><span>{{ item.ship_date }} · {{ item.document_no }} · {{ item.quantity }}{{ item.reversed ? ` · 已撤销：${item.reversal_reason}` : '' }}</span><button v-if="canReverseShipment && !item.reversed" class="ledger__link" type="button" :disabled="actionBusy" @click="submitReversal(item.id)">撤销</button></li></ul><label v-if="canReverseShipment && selected.shipments.some((item) => !item.reversed)">纠错原因（撤销必填）<textarea v-model="reversalReason" rows="2" /></label></section>
          <section v-if="capabilities.write && selected.line.status === 'active'"><h4>取消订单</h4><p class="ledger__muted">这是业务取消，不是关闭窗口。取消后该明细不再计入待走货；原订单与走货记录仍会保留。</p><label>取消原因（必填）<textarea v-model="cancelReason" rows="2" maxlength="500" :disabled="actionBusy" /></label><button class="ledger__button ledger__button--danger" type="button" :disabled="actionBusy || detailLoading || !canEdit" @click="prepareStatusChange('cancel')">取消该订单明细</button></section>
          <section v-if="capabilities.write && selected.line.status === 'cancelled' && selected.line.data.document_kind !== 'cancellation'"><h4>恢复已取消订单</h4><p class="ledger__muted">恢复原订单明细并新增版本；保留原编号、数量和实际走货记录，不重新导入。未走货数量按当前订单数量减实际已走货重新计算；原数量未知时仍保留待核对。</p><p v-if="selected.line.dispatch_status !== 'unsent'" class="ledger__muted">已发送订单还需发送权限。恢复会通知原接收部门，不自动恢复生产任务或调整库存。</p><label>恢复原因（必填）<textarea v-model="restoreReason" rows="2" maxlength="500" :disabled="actionBusy" /></label><button class="ledger__button ledger__button--primary" type="button" :disabled="actionBusy || detailLoading || !canRestore" @click="prepareStatusChange('restore')">恢复该订单明细</button></section>
          <section v-if="statusConfirmation" role="alertdialog" aria-label="订单状态二次确认" class="ledger__status-confirmation">
            <h4>{{ statusConfirmation === 'restore' ? '确认恢复这条订单？' : '确认取消这条订单？' }}</h4>
            <p>{{ factoryName }} · {{ selected.line.customer_name }} · {{ selected.line.reference_no }} · {{ selected.line.product_no }} · V{{ selected.line.version }}</p>
            <p>订单数量：{{ selected.line.quantity || '未知（仍需核对）' }}；实际已走货：{{ selected.line.shipped_quantity }}；客户交期：{{ stringField(selected.line.data, ['requested_ship_date', 'ship_date']) || '未知' }}。</p>
            <p>原因：{{ statusConfirmation === 'restore' ? restoreReason.trim() : cancelReason.trim() }}</p>
            <p v-if="selected.line.dispatch_status !== 'unsent'">确认后将向原接收部门发送新的{{ statusConfirmation === 'restore' ? '恢复' : '取消' }}版本；下游业务仍需接收部门核对。</p>
            <p v-else>此订单未发送，本次操作不会自动发送订单。</p>
            <div class="ledger__checks"><button type="button" class="ledger__button" @click="statusConfirmation = null">返回核对</button><button type="button" class="ledger__button ledger__button--primary" @click="confirmStatusChange">{{ statusConfirmation === 'restore' ? '确认恢复并保留记录' : '确认业务取消' }}</button></div>
          </section>
        </template>
      </aside>
    </div>
    <CartonHuakangBScheduleDialog v-if="historyImportEnabled && showHistoryImport && huakangB && !historyReview"
      origin="business" :read-only="!capabilities.write" @close="showHistoryImport = false" @imported="refreshHuakangB" />
    <CustomerOrderHistoryImport v-else-if="historyImportEnabled && showHistoryImport" :factory-id="factoryId" :initial-customer-code="customerCode" @close="showHistoryImport = false" @saved="handleHistoryMigrationSaved" />
  </section>
</template>

<style scoped>
.ledger__enquiry-mobile { display: none; }
@media (max-width: 700px) {
  .ledger__enquiry-mobile { display: block; color: #003d9b; font-weight: 700; }
}
.ledger { color: #191b23; } .ledger__header { display:flex; justify-content:space-between; gap:18px; align-items:start; margin-bottom:18px; } .ledger__header-actions{display:flex;flex-wrap:wrap;gap:8px}.ledger__header h2,.ledger__header p,.ledger h3,.ledger h4 { margin:0; } .ledger__header h2 { margin-top:4px; font-size:28px; } .ledger__header>div>p:last-child,.ledger__muted { color:#596070; font-size:13px; line-height:1.5; } .ledger__eyebrow { color:#003d9b; font-size:11px !important; font-weight:800; letter-spacing:.08em; } .ledger__filters,.ledger__checks,.ledger__pagination { display:flex; flex-wrap:wrap; gap:9px; align-items:center; margin-bottom:14px; } .ledger__pagination { justify-content:flex-end; margin-top:10px; } .ledger__pagination span { color:#596070; font-size:12px; } .ledger__filters input,.ledger__filters select,.ledger__form input,.ledger__form textarea,.ledger__detail>section>label textarea { border:1px solid #c3c6d6; border-radius:6px; padding:8px; font:inherit; } .ledger__filters input { min-width:260px; } .ledger__filters span { color:#596070; font-size:12px; } .ledger__button { border:1px solid #c3c6d6; border-radius:6px; background:#fff; padding:8px 12px; color:#303440; font-weight:800; } .ledger__button:disabled{cursor:not-allowed;opacity:.55}.ledger__button--primary { border-color:#003d9b; background:#003d9b; color:white; } .ledger__button--danger { border-color:#ba1a1a; background:#ba1a1a; color:white; } .ledger__table-wrap { overflow:auto; border:1px solid #cfd2df; border-radius:8px; background:white; } table { min-width:980px; width:100%; border-collapse:collapse; font-size:12px; } th,td { padding:11px 10px; border-bottom:1px solid #e6e7ee; text-align:left; } th { background:#f3f3fd; color:#434654; white-space:nowrap; } .mono { font-family:ui-monospace,Consolas,monospace; } .ledger__link { border:0; background:transparent; color:#003d9b; font-weight:800; } .ledger__message { margin:8px 0; color:#93000a; } .ledger__recheck { margin:10px 0; border-left:3px solid #a86500; background:#fff3dc; padding:9px; color:#6b3d00; font-size:12px; line-height:1.5; } .ledger__backdrop { position:fixed; inset:0; z-index:90; display:flex; justify-content:flex-end; background:rgb(16 20 30 / 35%); } .ledger__detail { width:min(650px,100vw); overflow:auto; background:#fff; padding:24px; box-shadow:-12px 0 28px rgb(0 0 0 / 18%); } .ledger__close { float:right; border:0; background:transparent; font-size:26px; } .ledger__detail>section { display:grid; gap:9px; margin-top:22px; padding-top:18px; border-top:1px solid #e1e2e8; } .ledger__detail h4 { font-size:15px; } .ledger__detail ul { display:grid; gap:7px; margin:0; padding-left:18px; } .ledger__detail dl { display:grid; grid-template-columns:minmax(120px,.42fr) 1fr; gap:7px 12px; margin:0; font-size:12px; } .ledger__detail dt { color:#596070; } .ledger__detail dd { margin:0; word-break:break-word; } .ledger__form { display:grid; grid-template-columns:1fr 1fr; gap:9px; } .ledger__form label,.ledger__detail>section>label { display:grid; gap:4px; color:#434654; font-size:12px; font-weight:700; } .ledger__form textarea,.ledger__form label:nth-child(3),.ledger__form label:nth-child(4) { grid-column:1 / -1; } .ledger__shipments li { display:flex; justify-content:space-between; gap:8px; } @media(max-width:700px){.ledger__header{display:grid}.ledger__filters input{min-width:0;width:100%}.ledger__form{grid-template-columns:1fr}}
.ledger__details { border:1px solid #d9dbe5; border-radius:6px; background:#fafaff; padding:9px; }
.ledger__details summary { cursor:pointer; color:#003d9b; font-size:12px; font-weight:800; }
.ledger__details dl { margin-top:10px; }
.ledger__versions { display:grid; gap:8px; }
.batch-bar, .batch-sheet footer { display:flex; align-items:center; flex-wrap:wrap; gap:12px; justify-content:space-between; }
.batch-bar { margin:0 0 12px; padding:10px 14px; background:#eef4ff; border-radius:10px; font-size:14px; color:#183867; }
.batch-bar [aria-disabled=true] { background:#fff; color:#425679; border-color:#bccce3; cursor:not-allowed; }
.ledger table input[type=checkbox] { width:17px; height:17px; accent-color:#003d9b; vertical-align:middle; }
.batch-picked { background:#eff6ff; }
.batch-shade { align-items:center; justify-content:center; padding:12px; }
.batch-sheet { display:grid; grid-template-rows:auto minmax(0,1fr) auto; width:min(860px,100%); max-height:90dvh; background:white; border-radius:16px; padding:clamp(14px, 3vw, 26px); color:#191b23; gap:18px; box-shadow:0 16px 60px #10204638; }
.batch-sheet h3 { font-size:20px; font-weight:700; margin:4px 0; }
.batch-sheet header p:last-child { color:#505d73; font-size:14px; }
.batch-sheet footer { justify-content:flex-end; }
.batch-sheet table { min-width:580px; font-size:14px; }
.batch-sheet th { position:sticky; top:0; }
.batch-sheet td { max-width:240px; overflow-wrap:anywhere; }
.batch-sheet td:nth-child(3), .batch-sheet th:nth-child(3) { text-align:right; font-variant-numeric:tabular-nums; }
.batch-sheet td p, .batch-warn { color:#92400e; }
</style>
