<script setup lang="ts">
import { vFabricStickyTable } from './fabricStickyTable'
import { fabricCustomerLabel, fabricQuantity } from './fabricDisplay'
import { handoverDocument, purchaseLocation, purchaseLocationId, purchaseReceipts } from './fabricReceiptLinks'
import { WAREHOUSE_FACTORY, WAREHOUSE_HOME } from './navigation'
import { computed, inject, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { ChevronDown } from '@lucide/vue'
import { RouterLink, onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter, type RouteLocationNormalized } from 'vue-router'
import { isAxiosError } from 'axios'
import { useAuthStore } from '@/stores/auth'
import { pendingFabricImports, readPendingFabricSource } from './pendingFabricRequests'
import { ClipboardList, Truck } from '@lucide/vue'
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogDescription, DialogClose } from 'reka-ui'
import { Button } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import FabricReceiptDialog from './FabricReceiptDialog.vue'
import FabricCutoverReturn from './FabricCutoverReturn.vue'
import FabricBatchReceiptDialog from './FabricBatchReceiptDialog.vue'
import CartonSelectionSummary from '@/components/CartonSelectionSummary.vue'
import { purchaseSearchKey } from './purchaseSearch'
import FabricChaseDialog from './FabricChaseDialog.vue'
import FabricPurchaseFilters from './FabricPurchaseFilters.vue'
import FabricPurchaseGroups from './FabricPurchaseGroups.vue'
import FabricImportPreviewRows from './FabricImportPreviewRows.vue'
import FabricManualSourceDialog from './FabricManualSourceDialog.vue'
import { sourceLabel, usageLabel } from './fabricSourceLabels'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import FabricPurchaseReadTarget from './FabricPurchaseReadTarget.vue'
import type { ManualFabricSource, ManualFabricSourceResult, PurchaseFilters, PurchaseMaterialGroup } from '@/api/fabricProcurement'
import type { FabricReceipt, ReceiveSourcesResult } from '@/api/fabricReceiving'
import { warehouseRequestId } from './requestIdentity'
import { getApiErrorMessage } from '@/lib/http'
import { fabricProcurementApi as api, type ImportAction, type PurchaseScope, type PurchasePreview, type PurchaseLine, type PurchaseDetail, type PurchaseImport, type PurchaseFacts, type PurchaseView, type TrackingSummary, type WithdrawalPreview } from '@/api/fabricProcurement'

const props = defineProps<{ mode: 'import' | 'pending' | 'orders' | 'returned'; tracking?: string; orderNo?: string; purchaseId?: string }>()
const auth = useAuthStore()
const canImport = ref<boolean>()
const route = useRoute(), router = useRouter()
const pendingImport = computed(() => pendingFabricImports.get(auth.currentUser?.id ?? ''))
const importSaving = computed(() => !!pendingImport.value?.inFlight)
const canRetryImport = computed(() => !!pendingImport.value && pendingImport.value.actorId === auth.currentUser?.id)
const importScopes: Record<PurchaseScope, { label: string; note: string }> = {
  TRACKING: { label: '跟踪未回与已有变化（推荐）', note: '正常采购与补数未回 + 已有订单变化。检查已有来源是否移入已回料或补数已回，其他已回历史不新增。' },
  PENDING: { label: '仅未回', note: '仅正常采购与补数未回，不检查移入已回。' },
  RETURNED: { label: '仅已回历史', note: '正常采购与补数已回，仅作历史参考。' },
  ALL: { label: '全部采购与补数', note: '全部采购与补数历史及未回。' },
}
const file = ref<File>(), scope = ref<PurchaseScope>('TRACKING'), preview = ref<PurchasePreview>()
const customerChoices = ref<Record<string, string>>({})
const busy = ref(false), error = ref(''), result = ref<PurchaseImport>(), confirmOpen = ref(false), acknowledged = ref(false)
const previewAction = ref<ImportAction>('ALL'), previewOffset = ref(0), requestId = ref('')
const headerSearch = inject(purchaseSearchKey, undefined)
const search = headerSearch?.search ?? ref(''), lines = ref<PurchaseLine[]>([]), total = ref<number>(), offset = ref(0)
const history = ref<PurchaseImport[]>([]), detail = ref<PurchaseDetail>(), detailOpen = ref(false)
const purchaseDetailTrigger = ref<HTMLButtonElement>()
const linkedPurchase = computed(() => props.mode === 'pending' ? purchaseLocationId(props.purchaseId) : '')
const locatedOrder = computed(() => props.mode === 'pending' ? (props.orderNo ?? '').trim().slice(0, 128) : '')
const positioned = computed(() => !!(linkedPurchase.value || locatedOrder.value))
const locatedLabel = computed(() => detail.value?.facts.order_no || lines.value[0]?.facts.order_no || locatedOrder.value || '指定采购明细')
const linkedDetailError = ref<{ message: string; missing: boolean }>()
const linkedRetryButton = ref<{ $el: HTMLButtonElement }>()
let retryFocusTarget: { source: string; actor: string | undefined } | undefined
let handledPurchase = ''
type ListReadState = 'loading' | 'ready' | 'failed' | 'forbidden'
const listReadState = ref<ListReadState>('loading')
const listReadLabels = { loading: '读取中…', ready: '', failed: '读取失败', forbidden: '无读取权限' }
const detailIdentityReview = computed(() => !!(detail.value?.receipt_identity_review_required || detail.value?.receipt_reconciliation_required))
const detailNeedsQuantityReview = computed(() => !!detail.value && (
  detail.value.receipt_quantity_review_required || detail.value.warehouse_outstanding_quantity == null || detail.value.warehouse_outstanding_quantity === ''
))
const canReviewStartingQuantity = computed(() => !!detail.value?.can_review && !!detail.value.active && !detailIdentityReview.value && !detail.value.reduced_below_quota)
const historyOffset = ref(0)
const pendingView = ref<PurchaseView>('OUTSTANDING'), summary = ref<TrackingSummary>()
const trackingViews = new Set<PurchaseView>(['OUTSTANDING', 'NOT_ARRIVED', 'PARTIAL', 'ARRIVAL_REVIEW', 'CHANGED', 'OVERDUE', 'DUE_TODAY', 'AWAITING_DATE', 'QUANTITY_REVIEW'])
const defaultFilters = (): PurchaseFilters => ({ supplier: '', unit: '', source_category: '', category: '', promise_from: '', promise_to: '', order_no: '', production_no: '', material_code: '', style_no: '', import_batch: '', quantity_review: '', sort: 'OVERDUE',
  source_type: '', usage: '' })
const filters = ref(defaultFilters()), options = ref<{ suppliers: string[]; units: string[]; imports?: { id: string; name: string }[] }>()
const chaseSource = ref<PurchaseDetail>()
const withdrawal = ref<WithdrawalPreview>(), withdrawOpen = ref(false), withdrawReason = ref(''), withdrawConfirmed = ref(false)
const notice = ref('')
const canReceive = ref(false), canPendingPurchase = ref(false), receiptSource = ref<PurchaseDetail>(), manualReceiptOpen = ref(false)
const savedReceiptId = ref('')
const receiptFeedback = ref<HTMLElement>()
const newSourceKind = ref<ManualFabricSource['source_type']>()
const choosingBatch = ref(false)
const selected = ref<PurchaseLine[]>([]), batchSources = ref<PurchaseDetail[]>()
const layout = ref<'materials' | 'lines'>('materials'), groups = ref<PurchaseMaterialGroup[]>([]), lineTotal = ref(0)
const activeLayout = computed(() => positioned.value ? 'lines' : layout.value)
const activeGroup = ref<PurchaseMaterialGroup>(), groupOffset = ref(0)
const hasPurchaseFilters = computed(() => {
  const defaults = defaultFilters()
  return !!(positioned.value || activeGroup.value || search.value || pendingView.value !== 'OUTSTANDING' ||
    (Object.keys(defaults) as (keyof PurchaseFilters)[]).some(key => filters.value[key] !== defaults[key]))
})
const grouped = computed(() => props.mode === 'pending' && activeLayout.value === 'materials' && !activeGroup.value)
const selectedRows = computed(() => selected.value.map(line => ({ id: line.id, label: `${line.facts.order_no} · ${line.facts.material_code} · ${line.facts.material_name}` })))
const visibleIds = computed(() => lines.value.map(line => line.id))
function eligible(line: PurchaseLine) { return !line.receipt_reconciliation_required && !line.receipt_identity_review_required && !line.receipt_quantity_conflict && line.master_material?.status !== 'INACTIVE' }
const selectable = computed(() => lines.value.filter(eligible))
const allSelected = computed(() => selectable.value.length > 0 && selectable.value.every(line => selected.value.some(item => item.id === line.id)))
function removeSelected(id: string) { selected.value = selected.value.filter(line => line.id !== id) }
function selectLine(line: PurchaseLine, checked: boolean) {
  if (!checked) { removeSelected(line.id); return }
  if (!canReceive.value || !eligible(line) || selected.value.some(item => item.id === line.id)) return
  if (selected.value.length >= 50) { error.value = '一次最多选择 50 项物料，请分批登记。'; return }
  selected.value.push(line)
}
function selectPage(checked: boolean) {
  if (!checked) { selected.value = selected.value.filter(line => !selectable.value.some(item => item.id === line.id)); return }
  if (!canReceive.value) return
  const combined = [...selected.value, ...selectable.value.filter(line => !selected.value.some(item => item.id === line.id))]
  if (combined.length > 50) { error.value = '一次最多选择 50 项物料，请取消部分选择后再勾选当前页。'; return }
  selected.value = combined
}
let sequence = 0, alive = true, deferredLoad = false, backgroundRead = false
const status = computed<Exclude<PurchaseScope, 'TRACKING'>>(() => props.mode === 'pending' && !positioned.value ? 'PENDING' : props.mode === 'returned' ? 'RETURNED' : 'ALL')
const ready = computed(() => preview.value ? preview.value.counts.new + preview.value.counts.updated + preview.value.counts.unchanged : 0)
const labels: Partial<Record<keyof PurchaseFacts, string>> = {
  source_category: '来源类别', supplement_no: '补数单号', style_no: '款号', workshop_group: '车间组别', release_date: '放产日期', release_date_raw: '放产日期原文',
  status: '采购来源状态',
  order_no: '采购订单号', supplier: '供应商', customer_name: '客户名称', production_no: '生产 / 放产单号', plan_no: '计划跟踪号',
  material_code: '物料编码', old_material_code: '旧物料编码', material_name: '物料名称规格', contract_no: '合同号',
  unit: '原表单位', ordered_quantity: '订单数量', reported_received_quantity: '采购已回参考数量', unit_price: '采购参考单价（原币／基本单位）', currency: '原币',
  reported_received_quantity_basis: '已回数量依据',
  order_date: '订单日期', order_date_raw: '订单日期原文', supplier_reply: '供应商复期原文', supplier_reply_date: '供应商复期日期',
  second_reply: '二次复期原文', second_reply_date: '二次复期日期', delivery_detail: '交货明细原文',
  delivery_note_no: '送货单号原文', delivery_note_date: '送货单日期', delivery_note_date_raw: '送货单日期原文',
  reported_receipt_date: '原表入库日期', reported_receipt_date_raw: '原表入库日期原文', note: '备注', warehouse_note: '仓库备注', source_line_id: '采购明细 ID',
}
function shown(value: unknown) { return value === null || value === undefined || value === '' ? '未提供 / 待核对' : String(value) }
function factShown(field: string, value: unknown) {
  if (field === 'customer_name') return fabricCustomerLabel(typeof value === 'string' ? value : undefined)
  return field === 'reported_received_quantity_basis' && value === 'EMPTY_PENDING_DELIVERY' ? '未回表交货记录为空，按尚未到货处理' : field === 'source_category' ? value === 'SUPPLEMENT' ? '补数' : '正常采购' : field === 'status' && value ? (value === 'PENDING' ? '未回物料' : '已回料') : shown(value)
}
function time(value: string) { return new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', dateStyle: 'short', timeStyle: 'short' }).format(new Date(value)) }
function clearImport() {
  sequence++; preview.value = undefined; result.value = undefined; confirmOpen.value = false; acknowledged.value = false; requestId.value = ''; error.value = ''; previewOffset.value = 0; previewAction.value = 'ALL'
  customerChoices.value = {}
}
function chooseFile(event: Event) {
  if (!canImport.value || pendingImport.value) return
  clearImport(); file.value = (event.target as HTMLInputElement).files?.[0]
}
watch(scope, clearImport)
function clearPurchaseList() {
  lines.value = []; groups.value = []; total.value = undefined; lineTotal.value = 0; history.value = []; summary.value = undefined; canReceive.value = false; canPendingPurchase.value = false
}
async function load(background = false) {
  if (importSaving.value) { deferredLoad = true; return }
  deferredLoad = false
  const ticket = ++sequence
  let listError = ''
  let outcome: ListReadState = 'ready'
  if (!background) {
    listReadState.value = 'loading'
    busy.value = true; error.value = ''; clearPurchaseList(); detail.value = undefined; detailOpen.value = false
  }
  const linkedRead = linkedPurchase.value && handledPurchase !== linkedPurchase.value ? loadLinkedDetail(ticket) : undefined
  try {
    if (props.mode === 'import') {
      const records = await api.imports(historyOffset.value)
      if (ticket === sequence) {
        history.value = records.items
        canImport.value = records.can_import
      }
    } else if (grouped.value) {
      const data = await api.groups(search.value.trim(), offset.value, pendingView.value, filters.value)
      if (ticket === sequence) {
        groups.value = data.groups; total.value = data.total; lineTotal.value = data.line_total
        summary.value = data.summary; options.value = data.options; canReceive.value = !!data.can_receive; canPendingPurchase.value = !!data.can_receive_pending_purchase
        if (!canReceive.value) selected.value = []
      }
    } else {
      const queryFilters = { ...filters.value, ...(activeGroup.value ? { group_key: activeGroup.value.key } : {}),
        ...(linkedPurchase.value ? { purchase_id: linkedPurchase.value }
          : locatedOrder.value ? { located_order_no: locatedOrder.value } : {}) }
      const view = props.mode === 'pending' && !positioned.value ? pendingView.value : undefined
      const data = await api.lines(status.value, search.value.trim(), offset.value, view, queryFilters)
      if (ticket === sequence) {
        lines.value = data.items; total.value = data.total; summary.value = data.summary; options.value = data.options; canReceive.value = !!data.can_receive; canPendingPurchase.value = !!data.can_receive_pending_purchase
        if (!canReceive.value) selected.value = []
        else selected.value = selected.value.flatMap(line => { const current = data.items.find(item => item.id === line.id); return current ? eligible(current) ? [current] : [] : [line] })
      }
    }
  } catch (e) {
    listError = getApiErrorMessage(e)
    outcome = isAxiosError(e) && e.response?.status === 403 ? 'forbidden' : 'failed'
    if (ticket === sequence && props.mode === 'import' && outcome === 'forbidden') canImport.value = false
  }
  finally {
    if (ticket === sequence) listReadState.value = outcome
    await linkedRead
    if (ticket === sequence) {
      if (background && listError) clearPurchaseList()
      if (listError && (!linkedRead || !linkedDetailError.value || linkedDetailError.value.missing)) error.value = listError
      else if (background) error.value = ''
      if (!background) busy.value = false
    }
  }
}
watch(importSaving, saving => { if (!saving && deferredLoad) void load() })
let searchTimer: ReturnType<typeof setTimeout> | undefined
watch(() => [props.mode, props.tracking, locatedOrder.value, linkedPurchase.value], () => {
  clearRetryFocus()
  handledPurchase = ''; linkedDetailError.value = undefined
  clearImport()
  activeGroup.value = undefined; groupOffset.value = 0; file.value = undefined; search.value = ''
  filters.value = defaultFilters(); chaseSource.value = undefined; offset.value = 0
  pendingView.value = props.mode === 'pending' && trackingViews.has(props.tracking as PurchaseView)
    ? props.tracking as PurchaseView : 'OUTSTANDING'
  withdrawOpen.value = false; withdrawal.value = undefined; receiptSource.value = undefined
  choosingBatch.value = false
  manualReceiptOpen.value = false; newSourceKind.value = undefined; batchSources.value = undefined; selected.value = []; notice.value = ''
  clearTimeout(searchTimer)
  void load()
}, { immediate: true })
watch(search, () => {
  clearTimeout(searchTimer)
  if (props.mode === 'import') return
  sequence++; listReadState.value = 'loading'; busy.value = true; error.value = ''; lines.value = []; groups.value = []; total.value = undefined
  lineTotal.value = 0; summary.value = undefined; canReceive.value = false; canPendingPurchase.value = false
  searchTimer = setTimeout(query, 350)
}, { flush: 'sync' })
if (headerSearch) watch(headerSearch.submitted, query)
function refreshPendingWhenIdle() {
  if (props.mode !== 'pending' || backgroundRead || busy.value || detailOpen.value || receiptSource.value !== undefined || manualReceiptOpen.value || newSourceKind.value || batchSources.value || chaseSource.value || document.visibilityState !== 'visible') return
  backgroundRead = true
  void load(true).finally(() => { backgroundRead = false })
}
const refreshTimer = setInterval(refreshPendingWhenIdle, 60_000)
window.addEventListener('focus', refreshPendingWhenIdle)
document.addEventListener('visibilitychange', refreshPendingWhenIdle)
onBeforeUnmount(() => { alive = false; sequence++; clearRetryFocus(); clearInterval(refreshTimer); clearTimeout(searchTimer); window.removeEventListener('focus', refreshPendingWhenIdle); document.removeEventListener('visibilitychange', refreshPendingWhenIdle) })
function leaveImport(to: RouteLocationNormalized) {
  if (!pendingImport.value || canImport.value === false || to.name === 'login' || to.name === 'forbidden') return true
  error.value = '导入结果尚未确认，请先使用原请求核对结果，再切换页面。'
  return false
}
function beforeUnload(event: BeforeUnloadEvent) { if (pendingImport.value && canImport.value !== false) { event.preventDefault(); event.returnValue = '' } }
onBeforeRouteLeave(leaveImport); onBeforeRouteUpdate(leaveImport)
window.addEventListener('beforeunload', beforeUnload)
onBeforeUnmount(() => window.removeEventListener('beforeunload', beforeUnload))
watch([() => auth.currentUser?.id, () => auth.authorizationVersion], () => {
  canImport.value = undefined
  if (retryFocusTarget?.actor !== auth.currentUser?.id) clearRetryFocus()
  clearTimeout(searchTimer); clearImport(); file.value = undefined
  lines.value = []; groups.value = []; total.value = undefined; summary.value = undefined; options.value = undefined
  history.value = []; detail.value = undefined; detailOpen.value = false; canReceive.value = false; canPendingPurchase.value = false; savedReceiptId.value = ''
  selected.value = []; receiptSource.value = undefined; manualReceiptOpen.value = false; newSourceKind.value = undefined; batchSources.value = undefined; chaseSource.value = undefined
  handledPurchase = ''; linkedDetailError.value = undefined
  withdrawal.value = undefined; withdrawOpen.value = false; activeGroup.value = undefined; notice.value = ''
  busy.value = false
  if (!importSaving.value) void load()
}, { flush: 'sync' })
async function inspectFile(nextOffset = 0, action: ImportAction = previewAction.value) {
  if (!canImport.value || !file.value || busy.value || pendingImport.value) return
  const ticket = ++sequence
  busy.value = true; error.value = ''; preview.value = undefined; confirmOpen.value = false; acknowledged.value = false; result.value = undefined; requestId.value = ''
  previewOffset.value = nextOffset; previewAction.value = action
  try {
    const data = await api.preview(file.value, scope.value, nextOffset, action)
    if (ticket === sequence) {
      preview.value = data; requestId.value = warehouseRequestId()
      for (const row of data.items) {
        const chosen = customerChoices.value[row.row_key]
        if (chosen && !row.customer_suggestions?.includes(chosen)) delete customerChoices.value[row.row_key]
      }
    }
  } catch (e) { if (ticket === sequence) error.value = getApiErrorMessage(e) }
  finally { if (ticket === sequence) busy.value = false }
}
async function saveImport() {
  if (!canImport.value || busy.value || importSaving.value) return
  if (!pendingImport.value) {
    if (!file.value || !preview.value || !acknowledged.value || !requestId.value) return
    pendingFabricImports.set(auth.currentUser?.id ?? '', { file: file.value, scope: scope.value, token: preview.value.preview_token, requestId: requestId.value, actorId: auth.currentUser?.id, inFlight: false,
      customerChoices: Object.keys(customerChoices.value).length ? { ...customerChoices.value } : undefined })
  }
  if (!canRetryImport.value) return
  const submitted = pendingImport.value!
  const ticket = ++sequence
  busy.value = true; submitted.inFlight = true; error.value = ''
  try {
    const args = [submitted.file, submitted.scope, submitted.token, submitted.requestId, true] as const
    const saved = await (submitted.customerChoices ? api.apply(...args, submitted.customerChoices) : api.apply(...args))
    pendingFabricImports.delete(submitted.actorId ?? '')
    if (ticket === sequence) {
      result.value = saved; preview.value = undefined; confirmOpen.value = false
      history.value = []; historyOffset.value = 0
      const records = await api.imports()
      if (ticket === sequence) {
        history.value = records.items
        canImport.value = records.can_import
      }
    }
  } catch (e) {
    const statusCode = (e as { response?: { status?: number } }).response?.status
    if (statusCode && statusCode < 500 && ![401, 403, 408, 429].includes(statusCode)) pendingFabricImports.delete(submitted.actorId ?? '')
    if (ticket === sequence) {
      error.value = getApiErrorMessage(e)
      if (statusCode === 401 || statusCode === 403 || statusCode === 409) { preview.value = undefined; confirmOpen.value = false; detail.value = undefined; history.value = [] }
      // Network failures keep the same request ID: a retry retrieves a committed result.
    }
  } finally {
    submitted.inFlight = false
    if (ticket === sequence) busy.value = false
    else if (alive) void load()
  }
}
async function showDetail(id: string, event: MouseEvent) {
  const trigger = event.currentTarget
  purchaseDetailTrigger.value = trigger instanceof HTMLButtonElement ? trigger : undefined
  const ticket = ++sequence
  busy.value = true; error.value = ''; detail.value = undefined; detailOpen.value = false
  try { const data = await api.detail(id); if (ticket === sequence) { detail.value = data; detailOpen.value = true } }
  catch (e) { if (ticket === sequence) { error.value = getApiErrorMessage(e); lines.value = []; total.value = undefined } }
  finally { if (ticket === sequence) busy.value = false }
}
async function loadLinkedDetail(ticket: number) {
  const id = linkedPurchase.value
  if (!id) return
  purchaseDetailTrigger.value = undefined
  try {
    const data = await api.detail(id)
    if (ticket !== sequence || linkedPurchase.value !== id) return
    handledPurchase = id
    linkedDetailError.value = undefined
    detail.value = data
    detailOpen.value = true
  } catch (failure) {
    if (ticket !== sequence || linkedPurchase.value !== id) return
    handledPurchase = id
    linkedDetailError.value = { message: getApiErrorMessage(failure), missing: isAxiosError(failure) && failure.response?.status === 404 }
  }
}
function clearRetryFocus() {
  retryFocusTarget = undefined
  document.removeEventListener('focusin', retryFocusMoved)
  document.removeEventListener('pointerdown', clearRetryFocus)
  document.removeEventListener('keydown', retryFocusKey)
}
function retryFocusMoved(event: FocusEvent) {
  if (event.target !== linkedRetryButton.value?.$el && event.target !== document.body) clearRetryFocus()
}
function retryFocusKey(event: KeyboardEvent) {
  if (event.key === 'Tab') clearRetryFocus()
}
watch([busy, linkedDetailError], async () => {
  const target = retryFocusTarget
  if (!target || busy.value || !linkedDetailError.value) return
  await nextTick()
  if (retryFocusTarget !== target) return
  const restore = alive && !busy.value && linkedPurchase.value === target.source
    && auth.currentUser?.id === target.actor && !linkedDetailError.value?.missing
    && (document.activeElement === document.body || document.activeElement === linkedRetryButton.value?.$el)
  clearRetryFocus()
  if (restore) linkedRetryButton.value?.$el.focus()
}, { flush: 'post' })
function captureRetryFocus() {
  clearRetryFocus()
  retryFocusTarget = { source: linkedPurchase.value, actor: auth.currentUser?.id }
  document.addEventListener('focusin', retryFocusMoved)
  document.addEventListener('pointerdown', clearRetryFocus)
  document.addEventListener('keydown', retryFocusKey)
}
async function retryLinkedDetail() {
  if (busy.value || !linkedDetailError.value || linkedDetailError.value.missing) return
  captureRetryFocus()
  if (listReadState.value === 'failed' || listReadState.value === 'forbidden') {
    handledPurchase = ''
    await load()
    return
  }
  const ticket = ++sequence
  busy.value = true
  try { await loadLinkedDetail(ticket) }
  finally { if (ticket === sequence) busy.value = false }
}
async function returnToPurchaseList() {
  const failure = await router.replace({ path: route.path,
    query: { ...route.query, purchase_id: undefined, order_no: undefined, tracking: undefined }, hash: route.hash })
  if (!failure) headerSearch?.focus?.()
}
function restorePurchaseDetailFocus(event: Event) {
  if (!alive || chaseSource.value) return
  if (purchaseDetailTrigger.value?.isConnected) {
    event.preventDefault()
    purchaseDetailTrigger.value.focus()
  } else if (linkedPurchase.value && detail.value?.id === linkedPurchase.value && headerSearch?.focus) {
    event.preventDefault()
    headerSearch.focus()
  }
}
let receiptTrigger: HTMLElement | undefined
const quickTrigger = ref<{ $el: HTMLElement }>()
async function closeReceipt() {
  receiptSource.value = undefined
  manualReceiptOpen.value = false
  batchSources.value = undefined
  const trigger = receiptTrigger
  receiptTrigger = undefined
  await nextTick()
  if (alive && trigger?.isConnected) trigger.focus({ preventScroll: true })
}
async function startReceive(id: string, event?: MouseEvent) {
  receiptTrigger = detailOpen.value ? purchaseDetailTrigger.value : event?.currentTarget as HTMLElement | undefined
  const ticket = ++sequence
  busy.value = true; error.value = ''; detailOpen.value = false
  try {
    const data = await api.detail(id)
    if (ticket === sequence) {
      if (!data.can_receive) error.value = data.receipt_reconciliation_required ? '来源物料或单位等已有变化，请核对导入和入库记录后处理。' : data.receipt_quantity_review_required ? '来源数量需核对，请检查来源文件和导入记录，修正后重新导入。' : '当前账号无登记入库权限，或来源已撤销。'
      else {
        if (canPendingPurchase.value) clearPriorReceipt()
        receiptSource.value = data
      }
    }
  } catch (e) { if (ticket === sequence) { error.value = getApiErrorMessage(e); lines.value = []; total.value = undefined } }
  finally { if (ticket === sequence) busy.value = false }
}
function clearPriorReceipt() {
  if (!savedReceiptId.value) return
  if (notice.value.includes(savedReceiptId.value) || notice.value.startsWith('已保存')) notice.value = ''
  savedReceiptId.value = ''
}
function startManualReceive() {
  if (busy.value || !canPendingPurchase.value) return
  clearTimeout(searchTimer)
  error.value = ''; detailOpen.value = false; receiptSource.value = undefined
  clearPriorReceipt()
  receiptTrigger = quickTrigger.value?.$el
  manualReceiptOpen.value = true
}
async function sourceCreated(record: ManualFabricSourceResult) {
  newSourceKind.value = undefined
  savedReceiptId.value = ''
  await router.replace(purchaseLocation(record.source_id))
  notice.value = `已保存 ${record.order_no}，可在这张原单登记入库。`
}
async function continueReceipt() {
  savedReceiptId.value = ''
  notice.value = ''
  if (positioned.value) await returnToPurchaseList()
  else await load()
}
function changeSourceFilter() {
  activeGroup.value = undefined
  query()
}
async function receiptSaved(receipt: FabricReceipt) {
  receiptSource.value = undefined
  manualReceiptOpen.value = false
  savedReceiptId.value = receipt.id
  if (receipt.reversed) {
    notice.value = `原入库单 ${receipt.id} 已冲销，请核对入库记录。`
  } else if (receipt.stock_posted === false) {
    notice.value = `已保存差异单 ${receipt.id}，本次入库 0，全部为差异/退供应商；未增加库存。`
  } else if (receipt.receipt_origin === 'MANUAL') {
    notice.value = `上一笔入库单 ${receipt.id}，实收 ${receipt.quantity} ${receipt.unit}。`
  } else {
    notice.value = `已保存入库单 ${receipt.id}，本次实收 ${receipt.quantity} ${receipt.unit} 已计入待检库存。`
  }
  if (!receipt.reversed && receipt.accounting_month && receipt.accounting_month !== receipt.receipt_date.slice(0, 7)) notice.value += ` 本笔金额归入 ${receipt.accounting_month}。`
  if (receipt.purchase_status === 'PENDING') notice.value += ' 待补关联，可在入库记录核对并补挂来源。'
  await load()
  await revealReceiptFeedback()
}
async function revealReceiptFeedback() {
  await nextTick()
  if (!savedReceiptId.value) return
  receiptFeedback.value?.scrollIntoView?.({ block: 'start' })
  receiptFeedback.value?.focus({ preventScroll: true })
}
function batchAction(event: MouseEvent) {
  if (busy.value || !canReceive.value) return
  if (selected.value.length) return startBatchReceive(event)
  choosingBatch.value = true
  if (grouped.value) changeLayout('lines')
}
async function startBatchReceive(event: MouseEvent) {
  receiptTrigger = event.currentTarget as HTMLElement
  if (busy.value || !canReceive.value || !selected.value.length) return
  clearTimeout(searchTimer)
  const ticket = ++sequence, ids = selected.value.map(line => line.id)
  busy.value = true; error.value = ''; detailOpen.value = false
  try {
    const results = await Promise.allSettled(ids.map(id => api.detail(id)))
    if (ticket !== sequence) return
    const failed = results.find(result => result.status === 'rejected')
    if (failed?.status === 'rejected') throw failed.reason
    const details = results.map(result => (result as PromiseFulfilledResult<PurchaseDetail>).value)
    const blocked = details.find(item => !item.can_receive)
    if (blocked) error.value = `${blocked.facts.order_no} · ${blocked.facts.material_code} 当前不能入库，请查看来源核对后重新选择。`
    else batchSources.value = details
  } catch (e) { if (ticket === sequence) error.value = getApiErrorMessage(e) }
  finally { if (ticket === sequence) busy.value = false }
}
async function batchSaved(result: ReceiveSourcesResult) {
  batchSources.value = undefined; selected.value = []
  const first = result.receipts[0]
  savedReceiptId.value = first?.id ?? ''
  notice.value = result.receipts.some(receipt => receipt.reversed) ? '原批量请求已保存，其中有单据后来已冲销；本次重试没有重复增加库存，请核对入库记录与当前待收量。' : `已保存 ${result.receipts.length} 项物料的入库记录，本次实收已计入待检库存。`
  if (first?.accounting_month && first.accounting_month !== first.receipt_date.slice(0, 7)) notice.value += ` 本次金额归入 ${first.accounting_month}。`
  await load()
  await revealReceiptFeedback()
}
async function receiptStale(message: string) {
  receiptSource.value = undefined
  manualReceiptOpen.value = false
  batchSources.value = undefined
  await load()
  error.value = message
}
async function startWithdrawal(id: string) {
  if (!canImport.value) return
  const ticket = ++sequence
  busy.value = true; error.value = ''; withdrawal.value = undefined; withdrawReason.value = ''; withdrawConfirmed.value = false
  try { const data = await api.withdrawalPreview(id); if (ticket === sequence) { withdrawal.value = data; withdrawOpen.value = true } }
  catch (e) { if (ticket === sequence) error.value = getApiErrorMessage(e) }
  finally { if (ticket === sequence) busy.value = false }
}
async function withdrawImport() {
  if (!canImport.value || !withdrawal.value || !withdrawReason.value.trim() || !withdrawConfirmed.value || busy.value) return
  const ticket = ++sequence
  busy.value = true; error.value = ''
  try {
    await api.withdraw(withdrawal.value.id, withdrawal.value.preview_token, withdrawReason.value.trim())
    if (ticket !== sequence) return
    withdrawOpen.value = false; preview.value = undefined; result.value = undefined; requestId.value = ''
    notice.value = '已撤销本次导入，来源列表已回退；原始证据与撤销记录保留。库存未变化。'
    await load()
  } catch (e) { if (ticket === sequence) error.value = getApiErrorMessage(e) }
  finally { if (ticket === sequence) busy.value = false }
}
async function reviewChanges() {
  if (!detail.value || busy.value) return
  const ticket = ++sequence
  busy.value = true; error.value = ''
  try {
    await api.reviewChanges(detail.value.id, detail.value.revision)
    if (ticket !== sequence) return
    notice.value = '变更已标记已读；采购报到货待核对事项继续保留，未登记实收或增加库存。'
    await load()
  } catch (e) { if (ticket === sequence) error.value = getApiErrorMessage(e) }
  finally { if (ticket === sequence) busy.value = false }
}
function selectPendingView(view: PurchaseView) { pendingView.value = view; query() }
function query() { clearTimeout(searchTimer); offset.value = 0; groupOffset.value = 0; void load() }
function clearFilters() {
  if (props.mode === 'pending' && (route.query.purchase_id || route.query.order_no || route.query.tracking)) {
    void returnToPurchaseList()
    return
  }
  filters.value = defaultFilters(); search.value = ''; activeGroup.value = undefined; pendingView.value = 'OUTSTANDING'; query()
}
function changeLayout(value: 'materials' | 'lines') {
  if (value === 'materials' && positioned.value) { void returnToPurchaseList(); return }
  if (value === 'materials') choosingBatch.value = false
  layout.value = value; activeGroup.value = undefined; query()
}
function openGroup(group: PurchaseMaterialGroup) { clearTimeout(searchTimer); groupOffset.value = offset.value; activeGroup.value = group; offset.value = 0; void load() }
function backToGroups() { activeGroup.value = undefined; offset.value = groupOffset.value; void load() }
function startChase() {
  if (!detail.value || !canReviewStartingQuantity.value) return
  chaseSource.value = detail.value
}
async function chaseSaved() { chaseSource.value = undefined; notice.value = '原欠数量已确认，剩余待收已重新计算。'; await load() }
function page(delta: number) { offset.value += delta * 50; void load() }
const importTarget = { path: '/modules/pmc-warehouse/fabric-warehouse/receipts', query: { factory: 'huakang-c', view: 'import-review' } }
const importedOrdersTarget = { ...importTarget, query: { ...importTarget.query, source: 'all' } }
const returnedOrdersTarget = { ...importTarget, query: { ...importTarget.query, source: 'returned' } }
const dashboardTarget = { path: WAREHOUSE_HOME + '/fabric-warehouse/overview', query: { factory: WAREHOUSE_FACTORY } }
</script>

<template>
  <div class="fabric-procurement">
    <div v-if="mode === 'pending'" class="fabric-purchase-layout">
      <div v-if="activeGroup" class="fabric-group-breadcrumb"><Button variant="outline" size="sm" :disabled="busy" @click="backToGroups">返回物料汇总</Button><span><strong>{{ activeGroup.material_name }}</strong><small>{{ activeGroup.supplier }} · {{ activeGroup.material_code }} · {{ activeGroup.unit }}</small></span></div>
      <div v-else class="fabric-layout-buttons" role="group" aria-label="待收料显示方式"><Button variant="ghost" size="sm" :aria-pressed="activeLayout === 'materials'" :disabled="busy" @click="changeLayout('materials')">按物料汇总</Button><Button variant="ghost" size="sm" :aria-pressed="activeLayout === 'lines'" :disabled="busy" @click="changeLayout('lines')">按采购明细</Button></div>
    </div>
    <div v-if="mode === 'pending'" class="warehouse-table-heading pending-heading">
      <h2><Truck :size="20" aria-hidden="true" />采购待收料</h2>
      <slot name="help" />
      <span class="fabric-list-total" :class="{ 'fabric-group-total': grouped }" role="status">
        <template v-if="listReadState === 'ready'">{{ grouped ? `${total ?? 0} 个物料组 · ${lineTotal}` : total ?? 0 }} 条采购明细</template>
        <template v-else>{{ listReadLabels[listReadState] }}</template>
      </span>
    </div>
    <div v-else class="warehouse-table-heading">
      <h2>{{ mode === 'import' ? '采购订单文档导入' : mode === 'returned' ? '采购表已回料记录' : '已导入采购订单' }}</h2>
      <p>{{ mode === 'returned' ? '仅查看已导入且采购表标为“已回料”的资料，用于查旧单、核对原表；不代表仓库实际入库或当前库存。' : '保留采购原表依据；导入订单和采购历史不增加库存。' }}</p>
    </div>
    <p v-if="error && error !== linkedDetailError?.message" class="fabric-error" role="alert">{{ error }}</p>
    <div v-if="notice" ref="receiptFeedback" class="fabric-success" role="status" tabindex="-1">{{ notice }}
      <div v-if="savedReceiptId && (notice.includes(savedReceiptId) || notice.startsWith('已保存'))" class="fabric-receipt-result-actions">
        <Button as-child size="sm" variant="outline"><RouterLink :to="{ path: '/modules/pmc-warehouse/fabric-warehouse/receipts', query: { factory: 'huakang-c', view: 'history', receipt: savedReceiptId } }">查看本次入库</RouterLink></Button>
        <Button type="button" size="sm" :disabled="busy" @click="continueReceipt">继续收料</Button>
      </div>
    </div>
    <p v-if="busy" class="fabric-message" role="status">{{ mode === 'import' ? '正在读取或保存采购资料…' : '正在查询采购资料…' }}</p>
    <div v-if="linkedDetailError" class="fabric-error">
      <p role="alert">{{ linkedDetailError.missing ? '找不到该厂区的原采购明细，可返回采购列表查找。' : `无法打开原采购明细。${linkedDetailError.message}` }}</p>
      <FabricPurchaseReadTarget v-if="linkedPurchase" :key="`${auth.currentUser?.id}:${linkedPurchase}`" :id="linkedPurchase" />
      <Button v-if="linkedDetailError.missing" type="button" variant="outline" @click="returnToPurchaseList">返回采购列表</Button>
      <Button v-else ref="linkedRetryButton" type="button" variant="outline" :disabled="busy" @click="retryLinkedDetail">重试原采购明细</Button>
    </div>
    <p v-if="pendingImport && canImport" class="fabric-message" role="status">导入结果尚未确认，文件和提交内容已锁定。<Button v-if="canRetryImport && !confirmOpen" variant="outline" size="sm" :disabled="busy || importSaving" @click="saveImport">核对原导入结果</Button><span v-if="!canRetryImport">请使用原提交账号核对结果。</span></p>
    <template v-if="mode === 'import'">
      <p v-if="canImport === false" class="fabric-message">当前账号可查看采购导入历史。</p>
      <template v-if="canImport">
        <div class="fabric-import-controls">
          <label>采购跟踪文档<input type="file" accept=".xlsx" aria-label="选择采购跟踪文档" :disabled="!!pendingImport || busy" @change="chooseFile" /></label>
          <label>导入范围<select v-model="scope" aria-label="采购导入范围" :disabled="!!pendingImport || busy"><option v-for="(item, key) in importScopes" :key="key" :value="key">{{ item.label }}</option></select></label>
          <Button :disabled="!!pendingImport || !file || busy" @click="inspectFile(0, 'ALL')">读取并核对</Button>
        </div>
        <p class="import-scope-note" role="status">本次范围 · {{ importScopes[scope].note }}</p>
        <p class="fabric-message">支持物料跟踪表 .xlsx，最大 20 MiB / 50,000 条。正常采购和生产补数分别跟进，退货按原凭证预览核对。缺少唯一采购明细编号时，多行变化须核对对应关系。</p>
        <p class="fabric-message">采购报到货会提醒仓库核对，仓库按本次实物另行登记入库。原表未出现的旧订单仍保留，不推断取消。</p>
        <div v-if="result" class="fabric-success" role="status">已保存：新增 {{ result.counts.new }} 条，更新 {{ result.counts.updated }} 条，相同 {{ result.counts.unchanged }} 条，待核对 {{ result.counts.blocked }} 条<template v-if="result.counts.excluded">，已排除 {{ result.counts.excluded }} 条</template>。库存未增加。</div>
        <template v-if="preview">
          <div class="fabric-preview-summary"><p>本次核对 {{ preview.counts.total }} 条 · 新增 {{ preview.counts.new }} · 更新 {{ preview.counts.updated }} · 相同 {{ preview.counts.unchanged }} · 待核对 {{ preview.counts.blocked }}<template v-if="preview.counts.excluded"> · 已排除 {{ preview.counts.excluded }}</template></p><p>来自 {{ preview.sheets.join('、') }}。未回 {{ fabricQuantity(preview.counts.pending) }} 条，已回与退货参考 {{ fabricQuantity(preview.counts.returned) }} 条。{{ preview.counts.warnings }} 条含核对提醒。</p><p v-if="preview.excluded_history">已排除 {{ preview.excluded_history }} 条未关联的已回历史。</p></div>
          <div class="fabric-preview-controls"><label>核对明细<select :value="previewAction" aria-label="筛选导入核对结果" :disabled="!!pendingImport || busy" @change="inspectFile(0, ($event.target as HTMLSelectElement).value as ImportAction)"><option value="ALL">全部明细</option><option value="NEW">新增</option><option value="UPDATE">更新</option><option value="UNCHANGED">内容相同</option><option value="BLOCKED">待核对</option><option value="EXCLUDED">已排除</option></select></label>
            <Button v-if="Object.keys(customerChoices).length" type="button" variant="outline" :disabled="!!pendingImport || busy" @click="customerChoices = {}">清空客户确认（{{ Object.keys(customerChoices).length }}）</Button>
            <Button :disabled="!!pendingImport || !ready || busy" @click="confirmOpen = true">确认导入可用明细（{{ ready }}）</Button>
          </div>
          <FabricImportPreviewRows v-model="customerChoices" :rows="preview.items" :disabled="!!pendingImport || busy" :labels="labels" :show="shown" :fact="factShown" />
          <footer class="warehouse-list-footer"><span>当前 {{ preview.filtered_total ? previewOffset + 1 : 0 }}–{{ Math.min(previewOffset + preview.limit, preview.filtered_total) }} / {{ preview.filtered_total }} 条核对明细</span><div><Button variant="outline" size="sm" :disabled="!!pendingImport || busy || !previewOffset" @click="inspectFile(previewOffset - preview.limit)">上一页</Button><Button variant="outline" size="sm" :disabled="!!pendingImport || busy || previewOffset + preview.limit >= preview.filtered_total" @click="inspectFile(previewOffset + preview.limit)">下一页</Button></div></footer>
        </template>
      </template>
      <section class="fabric-import-history">
        <h3>最近导入记录</h3><p v-if="canImport">误导入可撤销最近一次有效导入；有后续导入时须依次撤销。操作留痕，不删除原始证据。</p>
        <p v-if="!busy && !error && !history.length">尚未保存采购导入记录。</p>
        <ul><li v-for="batch in history" :key="batch.id" class="fabric-batch">
          <div><strong>{{ batch.source_name }}</strong><span>{{ batch.actor_name }} · {{ time(batch.occurred_at) }}</span><span>新增 {{ batch.counts.new }} / 更新 {{ batch.counts.updated }} / 相同 {{ batch.counts.unchanged }} / 待核对 {{ batch.counts.blocked }}</span>
            <p v-if="batch.withdrawal">已撤销 · {{ batch.withdrawal.actor_name }} · {{ time(batch.withdrawal.occurred_at) }} · {{ batch.withdrawal.reason }}</p>
          </div>
          <Button v-if="canImport && !batch.withdrawal && batch.can_withdraw" variant="outline" size="sm" :disabled="!!pendingImport || busy" @click="startWithdrawal(batch.id)">撤销导入</Button>
          <span v-else-if="canImport && !batch.withdrawal">有后续导入或无撤销权限</span>
        </li></ul>
        <footer class="warehouse-list-footer"><span>第 {{ historyOffset / 20 + 1 }} 页导入记录</span><div><Button variant="outline" size="sm" :disabled="!!pendingImport || busy || historyOffset === 0" @click="historyOffset -= 20; load()">较新记录</Button><Button variant="outline" size="sm" :disabled="!!pendingImport || busy || history.length < 20" @click="historyOffset += 20; load()">较早记录</Button></div></footer>
        <details class="fabric-import-archive">
          <summary>历史采购资料<span>查旧单时展开</span></summary>
          <nav class="fabric-import-lookups" aria-label="历史采购资料查询">
            <div><RouterLink :to="importedOrdersTarget" class="fabric-import-link">查找全部采购资料</RouterLink><p>查看已导入的采购单，包括已收齐、不再出现在待收料中的单据。</p></div>
            <div><RouterLink :to="returnedOrdersTarget" class="fabric-import-link">采购表已回料记录</RouterLink><p>仅查看已导入且采购表标为“已回料”的资料；不代表仓库实际入库或当前库存。</p></div>
          </nav>
        </details>
      </section>
    </template>
    <template v-else>

      <div v-if="positioned" class="purchase-position" role="region" aria-label="采购单定位">
        <div><span>采购单定位</span><strong>{{ locatedLabel }}</strong></div>
        <div class="purchase-position-actions">
          <RouterLink :to="dashboardTarget">返回工作看板</RouterLink>
          <Button type="button" variant="outline" size="sm" @click="returnToPurchaseList">查看全部待收料</Button>
        </div>
      </div>
      <FabricPurchaseFilters v-model="filters" v-model:view="pendingView" v-model:search="search" :busy="busy" :has-filters="hasPurchaseFilters" :header-search="!!headerSearch" :pending="mode === 'pending' && !positioned" :options="options" :summary="summary" @query="query" @clear="clearFilters" @source-change="changeSourceFilter">
        <template #quick>
          <div v-if="mode === 'pending' && !positioned" class="fabric-follow-up-tabs" role="group" aria-label="采购跟进快捷筛选">
            <Button variant="ghost" :aria-pressed="pendingView === 'OUTSTANDING'" :disabled="busy" @click="selectPendingView('OUTSTANDING')">未齐料 <span>{{ fabricQuantity(summary?.outstanding ?? '—') }}</span></Button>
            <Button variant="ghost" :aria-pressed="pendingView === 'ARRIVAL_REVIEW'" :disabled="busy" @click="selectPendingView('ARRIVAL_REVIEW')">采购报到货 · 待核对 <span>{{ summary?.arrival_review ?? '—' }}</span></Button>
            <Button variant="ghost" class="fabric-follow-up-overdue" :aria-pressed="pendingView === 'OVERDUE'" :disabled="busy" @click="selectPendingView('OVERDUE')">复期已过 <span>{{ summary?.overdue ?? '—' }}</span></Button>
          </div>
        </template>
        <template v-if="mode === 'pending'" #actions>
          <div class="purchase-action-menus" role="group" aria-label="采购常用操作">
            <Button v-if="canReceive" type="button" class="batch-receive" :variant="selected.length ? 'default' : 'outline'"
              :disabled="busy" @click="batchAction">批量入库<span v-if="selected.length">（{{ selected.length }}）</span></Button>
            <DropdownMenu v-if="canReceive" :modal="false">
              <DropdownMenuTrigger as-child>
                <Button type="button" variant="outline" :disabled="busy">新建来源 <ChevronDown :size="15" aria-hidden="true" /></Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" side="bottom" @close-auto-focus="event => { if (newSourceKind) event.preventDefault() }">
                <DropdownMenuItem @select="newSourceKind = 'LOCAL'">{{ readPendingFabricSource(auth.currentUser?.id ?? '', 'LOCAL') ? '核对自采建单' : '新增自采单' }}</DropdownMenuItem>
                <DropdownMenuItem @select="newSourceKind = 'CUSTOMER'">{{ readPendingFabricSource(auth.currentUser?.id ?? '', 'CUSTOMER') ? '核对客供建单' : '登记客供来源' }}</DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
            <DropdownMenu :modal="false">
              <DropdownMenuTrigger as-child>
                <Button ref="quickTrigger" type="button" :variant="selected.length ? 'outline' : 'default'">快捷入库 <ChevronDown :size="15" aria-hidden="true" /></Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" side="bottom" @close-auto-focus="event => { if (manualReceiptOpen) event.preventDefault() }">
                <DropdownMenuItem as-child><RouterLink to="/modules/pmc-warehouse/material-handover?factory=huakang-c&tab=scan">扫码入库</RouterLink></DropdownMenuItem>
                <DropdownMenuItem as-child><RouterLink to="/modules/pmc-warehouse/material-handover?factory=huakang-c&tab=documents">送货单入库</RouterLink></DropdownMenuItem>
                <DropdownMenuItem v-if="canPendingPurchase" :disabled="busy" @select="startManualReceive">无单手动入库</DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </template>
        <template v-if="mode !== 'pending'" #context><RouterLink :to="importTarget" class="fabric-import-link">返回订单导入</RouterLink></template>
      </FabricPurchaseFilters>
      <p v-if="pendingView === 'ARRIVAL_REVIEW'" class="fabric-follow-up-context">采购报到货不代表仓库已确认，请按本次实物登记入库。</p>
      <p v-else-if="pendingView === 'CHANGED'" class="fabric-follow-up-context">来源详情可看前后变化；标记已读不代表完成收料。</p>
      <div v-if="mode === 'pending' && !grouped && canReceive && choosingBatch && !selected.length" class="batch-guide" role="status">
        请勾选要一起入库的采购明细，再点「批量入库」。
        <button type="button" @click="choosingBatch = false">收起提示</button>
      </div>
      <div v-if="selected.length || (activeGroup && canReceive)" class="fabric-selection-toolbar">
        <CartonSelectionSummary v-if="selected.length" :rows="selectedRows" :visible-ids="visibleIds" unit="项" @clear="selected = []" @remove="removeSelected" />
        <div class="fabric-receiving-actions">
          <Button v-if="activeGroup && canReceive" variant="outline" :disabled="busy" @click="changeLayout('lines')">跨物料选择</Button>
          <Button v-if="mode !== 'pending' && canReceive && selected.length" :disabled="busy" @click="startBatchReceive">登记所选订单入库（{{ selected.length }}）</Button>
        </div>
      </div>
      <FabricPurchaseGroups v-if="grouped" :groups="groups" :busy="busy" @open="openGroup" />
      <div v-else v-fabric-sticky-table class="warehouse-table-scroll" role="region" aria-label="采购来源列表" tabindex="0"><table class="fabric-pending-table"><thead><tr><th class="fabric-select-cell"><input v-if="canReceive" type="checkbox" aria-label="全选当前页可入库物料" :checked="allSelected" :indeterminate="!allSelected && selectable.some(line => selected.some(item => item.id === line.id))" :disabled="busy || !selectable.length" @change="selectPage(($event.target as HTMLInputElement).checked)" /></th><th>采购单 / 状态</th><th>供应商 / 复期</th><th>生产单 / 款号</th><th>物料</th><th>起始待收</th><th>本系统已入库</th><th>剩余待收</th><th>单位</th><th class="fabric-table-action">操作</th></tr></thead><tbody>
        <tr v-for="line in lines" :key="line.id" :data-source-id="line.id" :data-origin-detail="line.facts.source_line_id"
            :data-purchase-kind="line.facts.source_category || 'PURCHASE'" :class="{ 'fabric-selected': selected.some(item => item.id === line.id) }">
          <td class="fabric-select-cell"><input v-if="canReceive && eligible(line)" type="checkbox" :aria-label="`选择 ${line.facts.order_no} · ${line.facts.material_code}`" :checked="selected.some(item => item.id === line.id)" :disabled="busy" @change="selectLine(line, ($event.target as HTMLInputElement).checked)" /></td><td data-label="采购单 / 状态">{{ line.facts.order_no }}<small>客户 · {{ fabricCustomerLabel(line.facts.customer_name) }}</small><small>{{ sourceLabel(line.facts) }} · {{ usageLabel(line.facts) }}<template v-if="line.facts.source_category === 'SUPPLEMENT'"> · 生产补数</template></small><small>{{ line.tracking?.arrival_review ? '采购报到货 · 仓库待核对' : line.warehouse_outstanding_quantity === '0' || line.warehouse_outstanding_quantity === '0.0' ? '已收齐' : line.receipt_count ? '已部分收料' : '待收料' }}</small><strong v-if="line.unreviewed_changes" class="fabric-change-badge">{{ line.unreviewed_changes }} 次变更未读</strong></td>
          <td data-label="供应商 / 复期">
            {{ line.facts.supplier }}
            <div class="line-promise">
              <small>{{ line.promise_date || line.promise_text || '待供应商复期' }}</small>
              <strong v-if="line.tracking?.overdue" class="fabric-overdue">复期已过 {{ line.overdue_days }} 天</strong>
              <strong v-else-if="line.tracking?.due_today" class="fabric-due-today">今天到期</strong>
              <small v-else-if="line.warehouse_outstanding_quantity == null && line.promise_elapsed_days && line.promise_elapsed_days > 0" class="fabric-due-today">复期已过 {{ line.promise_elapsed_days }} 天 · 数量待核对</small>
            </div>
          </td>
          <td data-label="生产单 / 款号">{{ line.facts.production_no }}<small>{{ line.facts.plan_no || line.facts.style_no }}</small></td><td data-label="物料">{{ line.facts.material_code }}<small>{{ line.facts.material_name }}</small><small v-if="line.material_category">{{ line.material_category === 'FABRIC' ? '布料' : line.material_category === 'ACCESSORY' ? '辅料' : '线' }}</small></td>
          <td data-label="起始待收">
            {{ fabricQuantity(line.starting_chase_quantity ?? '待核对') }}
            <small>订单总量 {{ fabricQuantity(line.facts.cutover_ordered ?? line.facts.ordered_quantity) }}</small>
            <small v-if="(line.facts.cutover_received ?? line.prior_received_quantity) != null">
              此前已回 {{ fabricQuantity(line.facts.cutover_received ?? line.prior_received_quantity) }}
            </small>
          </td>
          <td data-label="本系统已入库">{{ fabricQuantity(line.warehouse_received_quantity ?? '0') }}</td><td data-label="剩余待收"><strong>{{ fabricQuantity(line.warehouse_outstanding_quantity ?? '待核对') }}</strong><small v-if="line.receipt_quantity_review_required">{{ line.receipt_quantity_conflict ? '数量来源冲突，先核对' : '到货记录不明确 · 可按实物收料' }}</small><strong v-if="line.receipt_reconciliation_required">来源身份已变，须核对</strong></td><td data-label="单位" class="purchase-native-unit">{{ line.facts.unit }}</td><td class="fabric-table-action"><div class="fabric-row-actions"><Button v-if="canReceive && eligible(line)" size="sm" :disabled="busy" @click="startReceive(line.id, $event)">登记入库</Button><Button variant="outline" size="sm" :disabled="busy" @click="showDetail(line.id, $event)">采购详情</Button></div></td>
        </tr>
      </tbody></table></div>
      <p v-if="total === 0 && !busy" class="fabric-message" role="status">{{ search ? '没有匹配的采购明细，请调整查询条件。' : mode === 'pending' ? '当前跟进范围没有记录，可切换范围查看或导入最新跟踪表。' : '尚未导入该范围的采购明细。' }}</p>
      <footer v-if="total !== undefined" class="warehouse-list-footer"><span>共 {{ total }} {{ grouped ? '组' : '条' }} · {{ total ? offset + 1 : 0 }}–{{ Math.min(offset + 50, total) }}</span><div><Button variant="outline" size="sm" :disabled="busy || offset === 0" @click="page(-1)">上一页</Button><Button variant="outline" size="sm" :disabled="busy || offset + 50 >= total" @click="page(1)">下一页</Button></div></footer>
    </template>
    <DialogRoot :open="canImport && confirmOpen" @update:open="value => { if (!importSaving) confirmOpen = value }"><DialogPortal><DialogOverlay class="warehouse-guide-overlay" /><DialogContent class="warehouse-guide fabric-confirm"><DialogTitle>确认保存采购来源</DialogTitle><DialogDescription>保存所选工作表全部可用明细，包括核对表的其他分页。库存不会增加。</DialogDescription><p v-if="preview">新增 {{ preview.counts.new }} 条，更新 {{ preview.counts.updated }} 条，相同 {{ preview.counts.unchanged }} 条，跳过待核对 {{ preview.counts.blocked }} 条<template v-if="preview.counts.excluded">，另有 {{ preview.counts.excluded }} 条排除</template>。</p><label><input v-model="acknowledged" type="checkbox" :disabled="busy || !!pendingImport" />已核对数量、单位、来源和更新差异，确认仅保存可用明细</label><p v-if="error" class="fabric-error" role="alert">{{ error }}</p><div class="fabric-dialog-actions"><DialogClose as-child><Button variant="outline" :disabled="busy">返回核对</Button></DialogClose><Button :disabled="busy || importSaving || (pendingImport ? !canRetryImport : !acknowledged)" @click="saveImport">{{ busy ? '正在保存…' : '保存采购来源' }}</Button></div></DialogContent></DialogPortal></DialogRoot>
    <DialogRoot v-if="canImport" v-model:open="withdrawOpen"><DialogPortal><DialogOverlay class="warehouse-guide-overlay" /><DialogContent class="warehouse-guide fabric-confirm">
      <DialogTitle>撤销这次导入</DialogTitle><DialogDescription>将本次新增来源移出业务列表，并恢复本次更新前的来源内容。原始证据与操作记录保留，库存不会变化。</DialogDescription>
      <template v-if="withdrawal"><strong>{{ withdrawal.source_name }}</strong><p>移出新增来源 {{ withdrawal.remove_count }} 条；恢复原有来源 {{ withdrawal.restore_count }} 条。</p></template>
      <label>撤销原因<input v-model="withdrawReason" aria-label="撤销导入原因" maxlength="500" :disabled="busy" placeholder="例如：选错文件，需要重新导入" /></label>
      <label><input v-model="withdrawConfirmed" type="checkbox" :disabled="busy" />已核对上述影响，确认撤销</label>
      <p v-if="error" class="fabric-error" role="alert">{{ error }}</p>
      <div class="fabric-dialog-actions"><DialogClose as-child><Button variant="outline" :disabled="busy">保留导入</Button></DialogClose><Button :disabled="busy || !withdrawConfirmed || !withdrawReason.trim()" @click="withdrawImport">确认撤销导入</Button></div>
    </DialogContent></DialogPortal></DialogRoot>
    <WarehouseDetailDialog v-if="detail" :open="detailOpen && !chaseSource" title="采购来源详情" :icon="ClipboardList"
      close-label="关闭采购来源详情" @close="detailOpen = false" @close-auto-focus="restorePurchaseDetailFocus">
      <FabricCutoverReturn />
      <section class="fabric-detail-overview" aria-label="待收概览">
        <div class="fabric-detail-identity">
          <h3>{{ detail.facts.material_name || '物料名称未填写' }}</h3>
          <p>{{ [detail.facts.material_code, detail.facts.supplier, detail.facts.order_no].filter(Boolean).join(' · ') || '采购来源未填写' }}</p><p>客户名称 · {{ fabricCustomerLabel(detail.facts.customer_name) }}</p>
        </div>
        <dl class="fabric-detail-metrics">
          <div>
            <dt>剩余待收</dt>
            <dd>
              <template v-if="!detailIdentityReview && !detailNeedsQuantityReview"><strong>{{ fabricQuantity(detail.warehouse_outstanding_quantity) }}</strong> <small>{{ detail.facts.unit }}</small></template>
              <span v-else class="purchase-detail-unknown">待核对</span>
            </dd>
          </div>
          <div>
            <dt>供应商复期</dt>
            <dd>
              {{ detail.promise_date || detail.promise_text || '未提供复期' }}
              <small v-if="detail.tracking?.overdue" class="purchase-detail-overdue">复期已过 {{ detail.overdue_days }} 天</small>
            </dd>
          </div>
        </dl>
      </section>

      <div v-if="detail.active === false || detailIdentityReview || detailNeedsQuantityReview" class="purchase-detail-review">
        <div>
          <strong>{{ detail.active === false ? '采购来源已撤销' : detailIdentityReview ? '采购来源待核对' : '待收数量需核对' }}</strong>
          <p v-if="detail.active === false">可展开下方记录查看原表与撤销依据。</p>
          <p v-else-if="detailIdentityReview">请与采购核对物料、供应商和单位，确认这条明细对应的来源。</p>
          <p v-else-if="detail.reduced_below_quota">订货量低于已占计价额度 {{ detail.quota_occupied_quantity }} {{ detail.facts.unit }}，请与采购核对订货版本。</p>
          <p v-else-if="detail.receipt_quantity_conflict">原表数量与已有记录不一致，请与采购确认原欠数量和依据。</p>
          <p v-else>原表数量依据不完整，暂时算不出还欠多少。</p>
        </div>
        <Button v-if="canReviewStartingQuantity" type="button" size="sm" variant="outline" :disabled="busy" @click="startChase">确认原欠数量</Button>
      </div>

      <p v-if="detail.tracking?.arrival_review" class="purchase-detail-arrival">采购已报到货。请按本次实物核对，在对应采购明细登记入库。</p>
      <p v-if="error" class="purchase-detail-error" role="alert">{{ error }}</p>

      <details class="fabric-detail-section fabric-detail-disclosure">
        <summary>待收计算依据</summary>
        <div class="purchase-detail-section-body">
          <dl class="fabric-detail-fields purchase-detail-calculation">
            <div><dt>系统开始登记前的原欠量</dt><dd>{{ fabricQuantity(detail.starting_chase_quantity || '待核对') }} <small v-if="detail.starting_chase_quantity">{{ detail.facts.unit }}</small></dd></div>
            <div><dt>本系统已入库</dt><dd>{{ fabricQuantity(detail.warehouse_received_quantity ?? '0') }} <small>{{ detail.facts.unit }}</small></dd></div>
            <div><dt>本系统已占计价额度</dt><dd>{{ fabricQuantity(detail.quota_occupied_quantity || '0') }} {{ detail.facts.unit }}<small v-if="detail.quota_history_estimated"> · 含历史估算</small></dd></div>
          </dl>
          <p>原欠量扣除本系统已入库量，得到剩余待收。少于 0 时按 0 显示。</p>
          <Button v-if="canReviewStartingQuantity && !detailNeedsQuantityReview" type="button" size="sm" variant="outline" :disabled="busy" @click="startChase">更正原欠数量</Button>
        </div>
      </details>

      <details class="fabric-detail-section fabric-detail-disclosure">
        <summary>来源单字段</summary>
        <dl class="fabric-detail-fields purchase-detail-section-body">
          <div><dt>来源 / 用途</dt><dd>{{ sourceLabel(detail.facts) }} · {{ usageLabel(detail.facts) }}</dd></div>
          <div v-if="detail.facts.source_document_no"><dt>原交接或送货凭证</dt><dd>{{ detail.facts.source_document_no }}</dd></div>
          <div v-for="(label, field) in labels" :key="field">
            <dt>{{ label }}</dt><dd>{{ factShown(field, detail.facts[field]) }}</dd>
          </div>
        </dl>
      </details>

      <details v-if="detail.evidence.length || detail.chase_resolution_history?.length || detail.unreviewed_changes" class="fabric-detail-section fabric-detail-disclosure">
        <summary>
          <span>来源与变更记录</span>
          <span v-if="detail.unreviewed_changes" class="purchase-detail-unread">{{ detail.unreviewed_changes }} 次未读</span>
        </summary>
        <div class="purchase-detail-section-body">
          <section v-if="detail.chase_resolution_history?.length">
            <h3>原欠数量确认记录</h3>
            <article v-for="entry in detail.chase_resolution_history" :key="entry.id" class="purchase-detail-evidence">
              <h4>第 {{ entry.revision }} 次 · 原欠 {{ fabricQuantity(entry.starting_quantity) }} {{ detail.facts.unit }}</h4>
              <p>{{ entry.actor_name }} · {{ time(entry.occurred_at) }} · 确认时本系统已入库 {{ entry.cutoff.warehouse_received_at_confirmation }} {{ detail.facts.unit }}</p>
              <p class="purchase-detail-evidence-text">{{ entry.evidence }}</p>
            </article>
          </section>
          <section v-if="detail.evidence.length">
            <h3>原表导入记录（最近 100 次）</h3>
            <article v-for="source in detail.evidence" :key="source.id || source.occurred_at + '-' + source.row_number" class="purchase-detail-evidence">
              <h4>{{ source.source_name }}<span v-if="source.withdrawal"> · 此次导入已撤销</span></h4>
              <p>{{ source.sheet }} 第 {{ source.row_number }} 行 · {{ source.actor_name }} · {{ time(source.occurred_at) }}</p>
              <template v-if="Object.keys(source.before).length">
                <template v-for="(label, field) in labels" :key="field">
                  <p v-if="source.before[field] !== source.after[field]" class="purchase-detail-evidence-text">{{ label }}：{{ factShown(field, source.before[field]) }} → {{ factShown(field, source.after[field]) }}</p>
                </template>
              </template>
              <p v-else>首次保存采购来源。</p>
            </article>
          </section>
          <Button v-if="detail.unreviewed_changes && detail.can_review" type="button" size="sm" variant="outline" :disabled="busy" @click="reviewChanges">将变更标记已读（不确认收料）</Button>
        </div>
      </details>
      <template #actions>
        <Button v-if="detail.can_receive && detail.active && detail.warehouse_outstanding_quantity !== '0'" @click="startReceive(detail.id)">登记入库</Button>
        <Button as-child variant="outline"><RouterLink :to="purchaseReceipts(detail.id)">查看入库记录</RouterLink></Button>
        <Button v-for="document in detail.delivery_documents" :key="document.id" as-child variant="outline"><RouterLink :to="handoverDocument(document.id, detail.id)">送货单 {{ document.source_no }}</RouterLink></Button>
      </template>
    </WarehouseDetailDialog>
  </div>
  <FabricChaseDialog v-if="chaseSource" :source="chaseSource" @close="chaseSource = undefined" @saved="chaseSaved" @stale="message => { chaseSource = undefined; receiptStale(message) }" />
  <FabricManualSourceDialog v-if="newSourceKind && canReceive && auth.currentUser?.id" :key="`${auth.currentUser.id}:${auth.authorizationVersion}:${newSourceKind}`"
    :kind="newSourceKind" :actor="auth.currentUser.id" @close="newSourceKind = undefined" @saved="sourceCreated" />
  <FabricBatchReceiptDialog v-if="batchSources" :sources="batchSources" @close="closeReceipt" @saved="batchSaved" @conflict="notice = ''" @stale="receiptStale" />
  <FabricReceiptDialog v-if="receiptSource || manualReceiptOpen" :source="receiptSource" :can-purchase="canReceive" :can-pending-purchase="canPendingPurchase" :initial-mode="receiptSource ? 'ORDER' : 'PENDING'" @close="closeReceipt" @saved="receiptSaved" @conflict="notice = ''" @stale="receiptStale" />
</template>

<style scoped>
.purchase-action-menus { display: flex; flex-wrap: wrap; gap: 8px; margin-inline-start: auto; }
.purchase-action-menus > button { height: 36px; }
.line-promise { display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 10px; font-variant-numeric: tabular-nums; }
.line-promise > strong { white-space: nowrap; }
.batch-receive { min-width: 126px; }
.batch-guide { padding: 9px var(--fabric-page-gutter); color: var(--primary); background: var(--accent); }
.batch-guide button { margin-inline-start: 10px; text-decoration: underline; }
@media (max-width: 639px) {
  .purchase-action-menus > button { height: 44px; }
}
.fabric-selection-toolbar { gap: 6px 12px; padding-block: 4px; }
.fabric-follow-up-context { margin: 4px var(--fabric-page-gutter, 24px); }
@media (min-width: 761px) {
  .fabric-purchase-layout { padding-block: 5px; }
  .fabric-pending-table :is(th, td) { padding-block: 6px; }
  .fabric-pending-table small { margin-top: 0; line-height: 1.32; }
  .fabric-pending-table .fabric-row-actions { gap: 4px; }
}

.fabric-receipt-result-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.fabric-receipt-result-actions{margin-top:6px}
.fabric-success{scroll-margin-block-start:170px}
@media (max-width: 639px) { .fabric-success{scroll-margin-block-start:224px} }
.fabric-purchase-layout{padding:10px var(--fabric-page-gutter, 24px);display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;border-bottom:1px solid var(--border)}
.fabric-purchase-layout p{font-size:13px;color:var(--muted-foreground);margin:0}
.fabric-layout-buttons{display:flex;gap:6px}.fabric-layout-buttons button[aria-pressed='true']{color:#0f766e;background:#f0fdfa;border:1px solid #99f6e4}
.fabric-group-breadcrumb{display:flex;align-items:center;gap:16px}.fabric-group-breadcrumb small,.fabric-group-total small{display:block;color:var(--muted-foreground);font-size:12px;margin-top:3px}
.purchase-position { margin: 10px var(--fabric-page-gutter, 24px); padding: 8px 12px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px 12px; border-inline-start: 3px solid var(--primary); border-radius: 6px; background: var(--accent); }
.purchase-position span { color: var(--muted-foreground); margin-inline-end: 8px; }
.purchase-position strong { overflow-wrap: anywhere; }
.purchase-position-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 12px; }
.purchase-position-actions a { color: var(--primary); text-decoration: underline; }
.fabric-pending-table .purchase-native-unit { max-width: 15ch; white-space: normal; overflow-wrap: anywhere; }
@media(max-width:760px){.fabric-purchase-layout{padding:12px 16px}.fabric-group-breadcrumb{align-items:flex-start}}

.purchase-detail-overdue { display: block; color: var(--destructive); }
.purchase-detail-unknown { color: #92400e; }
.purchase-detail-review, .purchase-detail-arrival {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 16px;
  padding: 10px 14px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--card);
  font-size: 13px;
}
.purchase-detail-review > div { flex: 1 1 250px; }
.purchase-detail-review strong { color: #92400e; }
.purchase-detail-review p { margin-top: 2px; }
.purchase-detail-error { color: var(--destructive); }
.purchase-detail-unread { margin-left: 8px; color: #92400e; font-size: 12px; }
.purchase-detail-section-body {
  padding: 12px 14px;
  border-top: 1px solid var(--border);
}
.purchase-detail-section-body > * + * { margin-top: 10px; }
.fabric-detail-fields.purchase-detail-section-body > div { margin-top: 0; }
.purchase-detail-calculation dd { font-weight: 600; }
.purchase-detail-evidence { padding-top: 10px; margin-top: 10px; border-top: 1px solid var(--border); }
.purchase-detail-evidence h4 { font-size: 13px; font-weight: 600; overflow-wrap: anywhere; }
.purchase-detail-evidence .purchase-detail-evidence-text { margin-top: 4px; white-space: pre-wrap; color: var(--foreground); }
</style>
