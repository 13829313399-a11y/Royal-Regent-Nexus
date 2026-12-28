<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { ChevronDown, FileText, Plus, RefreshCw } from '@lucide/vue'
import DeliveryReceiptEvidence from './DeliveryReceiptEvidence.vue'
import WarehouseLocationPicker from '../warehouse-operations/WarehouseLocationPicker.vue'
import FabricReceiptPackaging from '../warehouse-operations/FabricReceiptPackaging.vue'
import { newReceiptPackaging, receiptPackagingDirty, validReceiptPackaging, remainingBundles } from '../warehouse-operations/receiptPackaging'
import FabricRollPaste from '../warehouse-operations/FabricRollPaste.vue'
import HandoverIssueRollDialog from './HandoverIssueRollDialog.vue'
import { rollCandidates } from '../warehouse-operations/fabricRollIssue'
import type { FabricIssuePlanLine } from '@/api/warehouseOperations'
import { warehouseRequestId } from '../warehouse-operations/requestIdentity'
import { fabricCustomerLabel } from '../warehouse-operations/fabricDisplay'
import { purchaseLocation, purchaseLocationId, receiptHistory } from '../warehouse-operations/fabricReceiptLinks'
import HandoverPurchaseDetails from './HandoverPurchaseDetails.vue'
import HandoverReceiptPrice from './HandoverReceiptPrice.vue'
import { previewReceipt, selectReceiptPrice, type PriceEdit } from './receiptPrice'
import HandoverOriginalPrint from './HandoverOriginalPrint.vue'
import HandoverSummaryPrint from './HandoverSummaryPrint.vue'
import HandoverRejectionSummary from './HandoverRejectionSummary.vue'
import MaterialHandoverMonthly from './MaterialHandoverMonthly.vue'
import { handoverReviewIssues } from './handoverReview'
import { suggestMaterialCategory } from '../warehouse-operations/materialCategorySuggestion'
import { duplicateReceiptSplitMessage, newReceiptCounts, quantityText, receiptCountFields, receiptNetQuantity, receiptQuantity, type ReceiptRow } from '../warehouse-operations/receiptQuantities'
import type { ReceiptCounts } from '@/api/fabricReceiving'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, RouterLink } from 'vue-router'
import axios from 'axios'
import { getApiErrorMessage, getApiErrorMessageAsync } from '@/lib/http'
import { useAuthStore } from '@/stores/auth'
import { handoverApi, HANDOVER_FACTORY, type HandoverAction, type HandoverData, type HandoverDocument, type HandoverIssuer, type HandoverLine, type HandoverPosting, type HandoverSave, type HandoverSummary, type HandoverWorkspace, type HandoverLinkInput, type HandoverLinkAction, type HandoverPurchaseSources, type HandoverListFilters } from '@/api/materialHandover'
import type { HandoverPriorReceipt, HandoverReceiptLink, HandoverReceiptUnlink, HandoverRejectionFollowup, HandoverRejectionStatus } from '@/api/materialHandover'

import { useId } from 'vue'
import { materials, useOptions, useRecipients } from '@/features/warehouse-operations/fabricCatalog'
const props = defineProps<{ external?: boolean }>()
const supplierTemplateUrl = `${import.meta.env.BASE_URL}templates/material-handover/supplier-delivery-v1.xlsx`
const route = useRoute(), auth = useAuthStore()
const sourceReturn = computed(() => purchaseLocationId(route.query.purchase_id))
const receiptResults = ref<string[]>([])
const receiptReadError = ref('')
const pendingReceiptRoute = '/modules/pmc-warehouse/fabric-warehouse/receipts?factory=huakang-c&view=pending'
const key = computed(() => props.external ? new URLSearchParams(route.hash.replace(/^#/, '')).get('key') || '' : '')
const api = computed(() => handoverApi(key.value))
const tab = ref<'documents' | 'scan' | 'issuers' | 'monthly'>('documents')
const workspace = ref<HandoverWorkspace | null>(null), issuer = ref<HandoverIssuer | null>(null)
const summaries = ref<HandoverSummary[]>([]), issuers = ref<HandoverIssuer[]>([])
const moreAvailable = ref(false)
const emptyFilters = (): HandoverListFilters => ({ search: '', supplier_id: '', kind: 'ALL', status: 'ALL' })
const filters = ref(emptyFilters()), appliedFilters = ref(emptyFilters()), total = ref(0)
const hasFilters = computed(() => Object.entries(appliedFilters.value).some(([key, value]) => value !== emptyFilters()[key as keyof HandoverListFilters]))
const pendingDeliveriesOnly = computed(() => !props.external && route.query.deliveries === 'pending')
const selected = ref<HandoverDocument | null>(null), draft = ref<HandoverData | null>(null)
const movementLines = computed(() => new Map(selected.value?.data.lines.map((line, index) =>
  [line.id, { label: `第 ${index + 1} 行 ${line.item_name}`, unit: line.unit }])))
const documentPanel = ref<HTMLElement | null>(null)
const documentDetailsOpen = ref(false)
const printPanelOpen = ref(false)
const manualCategories = new Set<string>()
const error = ref(''), notice = ref(''), busy = ref(false), loading = ref(false)
const showOptional = ref(false), voidReason = ref(''), showVoid = ref(false)
const supplierPortal = computed(() => props.external && issuer.value?.kind === 'SUPPLIER')
const reviewIssues = computed(() => draft.value ? handoverReviewIssues(draft.value, supplierPortal.value) : [])
const invalidFields = computed(() => new Set(reviewIssues.value.flatMap(issue => issue.fields)))
const compactSupplierForm = computed(() => props.external && !showOptional.value)
const sourceUrl = ref(''), qrUrl = ref(''), scanCode = ref(''), fileInput = ref<HTMLInputElement | null>(null)
const fileSequence = { source: 0, qr: 0 }
const scanInput = ref<HTMLInputElement | null>(null)
type PrintMode = 'original' | 'summary'
const printBlob = shallowRef<Blob>(), printUrl = ref(''), printCorner = ref<'left'|'right'>('right')
const printPreparing = ref<PrintMode | null>(null), printReady = ref(false), printToken = ref('')
const originalPrintActive = ref(false)
const printTrigger = ref<HTMLButtonElement | null>(null), summaryPrintTrigger = ref<HTMLButtonElement | null>(null)
const codeHeading = ref<HTMLElement | null>(null)
let printSequence = 0
type PostingPart = { key: number; quantity: string; warehouse: string; location_id: string; lot: string; roll_no: string; counts?: ReceiptCounts; suggestedQuantity?: string }
type PostingRow = {
  priceEdit?: PriceEdit
  selected: boolean
  packaging: ReturnType<typeof newReceiptPackaging>
  issueRolls?: FabricIssuePlanLine[]
  parts: PostingPart[]
  batch_id: string
  purchase_source_id: string
  difference_reason: string
  procurementPending: boolean
  procurementPendingReason: string
  showReceiptCounts: boolean
  previousRemaining?: string
  purchaseChoiceNeedsReview?: boolean
  showPurchase?: boolean
}
const posting = ref<Record<string, PostingRow>>({})
const receiptToLink = ref<{ lineId: string; receiptId: string } | null>(null)
const receiptToUnlink = ref('')
const unlinkReason = ref('')
const receiptObservationHistory = ref<HTMLDetailsElement | null>(null)
const rejectionDraft = ref<{ observationId: string; lineId: string; status: HandoverRejectionStatus | ''; reason: string } | null>(null)
const confirmedNewReceipts = ref<Record<string, boolean>>({})
const maxPostingParts = 100
const receiptRollDraftId = ref('')
let nextPostingPartKey = 0
const allocatePostingPartKey = () => ++nextPostingPartKey
const receivingLocations = computed(() => (workspace.value?.inventory.locations ?? []).filter(location => location.status === 'ACTIVE'))
const purchaseSources = ref<HandoverPurchaseSources | null>(null), purchaseLoading = ref(false), purchaseReady = ref(false), purchaseError = ref('')
let purchaseSequence = 0
const businessDate = ref(new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date()))
const outboundDestination = ref('')
const issuerName = ref(''), issuerSupplier = ref(''), issuerKind = ref<HandoverIssuer['kind']>('SUPPLIER'), issuerDays = ref(365), newLink = ref('')
const bindSupplier = ref<Record<string,string>>({})
type Management = { kind: 'create' | 'renew' | 'bind' | 'revoke'; id: string; body: HandoverLinkInput | HandoverLinkAction }
const managementPending = ref<Management | null>(null)
const statusLabels = { DRAFT: '待核对', CONFIRMED: '已确认', VOID: '已作废' }
const progressLabels = { PENDING: '未收发', PARTIAL: '部分完成', COMPLETE: '全部完成' }
const receiptProgress = {
  PENDING: { label: '待收货', classes: 'bg-slate-100 text-slate-700' },
  PARTIAL: { label: '部分收货', classes: 'bg-amber-50 text-amber-700' },
  COMPLETE: { label: '收货完成', classes: 'bg-emerald-50 text-emerald-700' },
} as const
const dirty = computed(() => Boolean(selected.value?.status === 'DRAFT' && draft.value && JSON.stringify(draft.value) !== JSON.stringify(selected.value.data)))
const canUpload = computed(() => Boolean(props.external ? issuer.value : workspace.value?.can_operate))
const warehouseSupplierDocument = computed(() => !props.external && Boolean(selected.value?.issuer_id) && selected.value?.data.kind === 'DELIVERY')
const warehousePosting = computed(() => !props.external && selected.value?.status === 'CONFIRMED'
  && selected.value.factory_id === 'huakang-c' && workspace.value?.can_operate)
const compactDocument = computed(() => warehouseSupplierDocument.value || warehousePosting.value)
function lineReference(line: HandoverLine) {
  return [line.specification, line.color, line.lot && '缸号 ' + line.lot, line.roll_no && '卷号 ' + line.roll_no,
    line.production_no && line.production_no !== selected.value?.data.production_no && '生产单 ' + line.production_no,
    line.note].filter(Boolean).join(' · ')
}
const summaryDocument = computed(() =>
  (tab.value === 'documents' || tab.value === 'scan') && draft.value && !warehouseSupplierDocument.value
    ? selected.value
    : null,
)
const canPrepare = computed(() => canUpload.value && !warehouseSupplierDocument.value)
const locked = computed(() => busy.value || loading.value || purchaseLoading.value ||
  (printPreparing.value === 'original' && !printReady.value) ||
  Boolean(pending.value) || Boolean(managementPending.value))
const printButtonsLocked = computed(() => locked.value || printPreparing.value !== null)
const draftEditable = computed(() => selected.value?.status === 'DRAFT' && canPrepare.value && !locked.value)
const suppliers = computed(() => workspace.value?.suppliers || [])
const choiceId = useId()
const { people: recipients } = useRecipients(() => !props.external && !!workspace.value && (tab.value === 'issuers' || (draftEditable.value && draft.value?.kind === 'ISSUE')),
  () => workspace.value?.inventory?.documents ?? [])
const { items: materialOptions } = useOptions('materials', materials, () => !props.external && !!workspace.value && draftEditable.value)
function suggestMaterial(line: import('@/api/materialHandover').HandoverLine) {
  if (props.external || !draftEditable.value) return
  const row = materialOptions.value.find(item => item.code === line.item_code.trim())
  if (!row || line.item_name && line.item_name !== row.name) return
  line.item_name ||= row.name
  line.specification ||= row.data.spec || ''
  line.color ||= row.data.color || ''
  line.unit ||= row.data.unit || ''
  line.material_category ||= row.data.category || ''
}
const activeSuppliers = computed(() => suppliers.value.filter(row => row.status === 'ACTIVE'))
const canMonthly = computed(() => props.external && Boolean(issuer.value?.kind === 'SUPPLIER' && issuer.value.supplier_id))
type Pending = { kind: 'save' | 'confirm' | 'void' | 'post' | 'linkReceipt' | 'unlinkReceipt' | 'rejectionFollowup'; id: string; body: HandoverSave | HandoverAction | HandoverPosting | HandoverReceiptLink | HandoverReceiptUnlink | HandoverRejectionFollowup; print_after?: boolean }
const pending = ref<Pending | null>(null)
let generation = 0
const uploadRequests = new WeakMap<File, string>()
const failedFiles = ref<File[]>([])
function clone<T>(value: T): T { return JSON.parse(JSON.stringify(value)) as T }
function uuid() { return crypto.randomUUID?.() || 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, c => { const n = Math.floor(Math.random() * 16); return (c === 'x' ? n : (n & 3) | 8).toString(16) }) }
function releasePrint() {
  printSequence++
  if (printUrl.value) URL.revokeObjectURL(printUrl.value)
  printUrl.value = ''
  printBlob.value = undefined
  printPreparing.value = null
  printReady.value = false
  printToken.value = ''
  originalPrintActive.value = false
}
function releaseUrls() { fileSequence.source++; fileSequence.qr++; for (const value of [sourceUrl.value, qrUrl.value]) if (value) URL.revokeObjectURL(value); sourceUrl.value = ''; qrUrl.value = ''; releasePrint() }
function clear() { generation++; purchaseSequence++; receiptReadError.value = ''; receiptResults.value = []; purchaseSources.value = null; purchaseLoading.value = false; purchaseReady.value = false; purchaseError.value = ''; workspace.value = null; issuer.value = null; summaries.value = []; moreAvailable.value = false; total.value = 0; filters.value = emptyFilters(); appliedFilters.value = emptyFilters(); selected.value = null; draft.value = null; rejectionDraft.value = null; posting.value = {}; issuers.value = []; pending.value = null; managementPending.value = null; bindSupplier.value = {}; failedFiles.value = []; newLink.value = ''; scanCode.value = ''; releaseUrls(); error.value = ''; notice.value = ''; busy.value = false; loading.value = false }
function showError(e: unknown, message = getApiErrorMessage(e)) { if (axios.isAxiosError(e) && [401, 403].includes(e.response?.status || 0)) clear(); error.value = message }
function scopeValid() { return props.external ? Boolean(key.value) : route.query.factory === HANDOVER_FACTORY }
function readList(offset = 0) { return pendingDeliveriesOnly.value ? api.value.pendingDeliveries(offset) : api.value.list(offset, appliedFilters.value) }
async function reloadList() { const epoch = generation; const result = await readList(); if (epoch === generation) { summaries.value = result.items; total.value = result.total ?? result.items.length; moreAvailable.value = typeof result.total === 'number' ? result.offset + result.items.length < result.total : result.items.length === result.limit } }
async function loadMore() { if (locked.value) return; const epoch = generation; loading.value = true; try { const result = await readList(summaries.value.length); if (epoch === generation) { summaries.value.push(...result.items.filter(row => !summaries.value.some(old => old.id === row.id))); total.value = result.total ?? summaries.value.length; moreAvailable.value = typeof result.total === 'number' ? result.offset + result.items.length < result.total : result.items.length === result.limit } } catch (e) { if (epoch === generation) showError(e) } finally { if (epoch === generation) loading.value = false } }
async function searchDocuments(reset = false) {
  if (locked.value || dirty.value || !scopeValid()) return
  if (reset) filters.value = emptyFilters()
  appliedFilters.value = { ...filters.value, search: filters.value.search.trim() }
  const epoch = generation
  loading.value = true; error.value = ''; summaries.value = []; total.value = 0; moreAvailable.value = false
  try { await reloadList() } catch (e) { if (epoch === generation) showError(e) }
  finally { if (epoch === generation) loading.value = false }
}
watch([tab, locked, selected], async () => {
  if (tab.value === 'scan' && !locked.value && !selected.value) { await nextTick(); scanInput.value?.focus() }
})
watch(() => selected.value?.id, () => {
  documentDetailsOpen.value = false
  printPanelOpen.value = false
  if (warehousePosting.value || (warehouseSupplierDocument.value && selected.value?.status === 'CONFIRMED' && workspace.value?.can_operate)) {
    documentPanel.value?.scrollIntoView?.({ block: 'start', inline: 'nearest' })
  }
}, { flush: 'post' })
async function initialize() {
  clear(); const epoch = generation
  tab.value = !props.external && route.query.tab === 'scan' ? 'scan' : 'documents'
  if (!scopeValid()) { error.value = props.external ? '请使用仓库发放的完整专用制单链接。' : '请从华康C布料仓进入制单扫码。'; return }
  loading.value = true
  try {
    const client = api.value
    if (props.external) { const context = await client.context(); if (epoch !== generation) return; issuer.value = context }
    else { const result = await client.workspace(); if (epoch !== generation) return; workspace.value = result }
    await reloadList()
    if (epoch !== generation) return
    if (workspace.value?.can_manage) { const result = await client.issuers(); if (epoch === generation) issuers.value = result }
    if (epoch === generation && !props.external && typeof route.query.document === 'string') {
      loading.value = false
      await open(route.query.document)
    }
  } catch (e) { if (epoch === generation) showError(e) }
  finally { if (epoch === generation) loading.value = false }
}
// Compare scope values, so replacing the same user's session does not discard work.
watch([
  () => props.external, () => key.value, () => route.query.factory,
  () => route.query.document, () => route.query.deliveries, () => route.query.tab,
  () => auth.currentUser?.id, () => auth.authorizationVersion,
], initialize, { immediate: true })
function accept(row: HandoverDocument, preserveReceipt = false) {
  const previous = selected.value
  receiptReadError.value = ''
  if (previous?.id !== row.id || previous?.revision !== row.revision || row.status === 'VOID') {
    receiptResults.value = []; notice.value = ''
  }
  const keepReceipt = preserveReceipt && previous?.id === row.id && previous.factory_id === row.factory_id &&
    previous.status === 'CONFIRMED' && row.status === 'CONFIRMED' && previous.code_version === row.code_version && row.data.kind === previous.data.kind
  if (!keepReceipt) outboundDestination.value = ''
  if (!keepReceipt && !props.external && row.data.kind === 'DELIVERY') receiptRollDraftId.value = warehouseRequestId()
  receiptToLink.value = null
  receiptToUnlink.value = ''
  unlinkReason.value = ''
  confirmedNewReceipts.value = {}
  if (selected.value?.id !== row.id || row.status === 'VOID') { showVoid.value = false; voidReason.value = ''; rejectionDraft.value = null }
  manualCategories.clear()
  row.data.lines.filter(line => line.material_category).forEach(line => manualCategories.add(line.id))
  purchaseSequence++; purchaseSources.value = null; purchaseLoading.value = false; purchaseReady.value = false; purchaseError.value = ''
  selected.value = row; draft.value = clone(row.data); showOptional.value = false
  posting.value = Object.fromEntries(postingLines.value.map(line => {
    const remaining = row.progress[line.id]?.remaining
    const quantity = remaining || line.quantity
    const canKeepLine = row.data.kind !== 'DELIVERY' || (receiptQuantity(remaining ?? '') ?? 0n) > 0n
    const existing = keepReceipt && canKeepLine ? posting.value[line.id] : undefined
    if (existing && previous) {
      const oldRemaining = previous.progress[line.id]?.remaining
      existing.previousRemaining = receiptDisplayQuantity(oldRemaining) !== receiptDisplayQuantity(remaining) ? oldRemaining : undefined
      const first = existing.parts[0]
      // Only an untouched quantity suggestion follows the refreshed remainder.
      if (!existing.selected && existing.parts.length === 1 && first && !first.counts &&
        !first.warehouse && !first.location_id && first.quantity === (oldRemaining || line.quantity)) {
        if (first.suggestedQuantity === first.quantity) first.suggestedQuantity = quantity
        first.quantity = quantity
      }
      return [line.id, existing]
    }
    return [line.id, {
      selected: false, packaging: newReceiptPackaging(), parts: [newPostingPart(line, quantity)],
      batch_id: '', purchase_source_id: '', difference_reason: '', showReceiptCounts: false,
      procurementPending: false, procurementPendingReason: '',
    }]
  }))
}
function newPostingPart(line: HandoverLine, quantity = ''): PostingPart {
  return { key: allocatePostingPartKey(), quantity, warehouse: '', location_id: '', lot: line.lot, roll_no: line.roll_no,
    ...(quantity ? { suggestedQuantity: quantity } : {}) }
}
function receiptWarehouses(line: HandoverLine) {
  return [...new Set(receivingLocations.value.filter(location => location.category === line.material_category).map(location => location.warehouse))]
}
function receiptWarehouse(line: HandoverLine, part: PostingPart) {
  const warehouses = receiptWarehouses(line)
  if (part.warehouse) return warehouses.includes(part.warehouse) ? part.warehouse : ''
  return warehouses.length === 1 ? warehouses[0]! : ''
}
function changeReceiptWarehouse(part: PostingPart, event: Event) {
  part.warehouse = (event.target as HTMLSelectElement).value
  part.location_id = ''
}
function receiptLocations(line: HandoverLine, warehouse: string) {
  return receivingLocations.value.filter(location => location.category === line.material_category && location.warehouse === warehouse)
}
function postingPartQuantity(value: string) {
  const text = value.trim()
  const plain = /^\d{1,3}(,\d{3})+(\.\d+)?$/.test(text) ? text.replaceAll(',', '') : text.replace(/^\+/, '')
  return receiptQuantity(plain.replace(/^0+(?=\d)/, ''))
}
function receiptCountDefaults(part: PostingPart) {
  const quantity = postingPartQuantity(part.quantity)
  return newReceiptCounts(quantity === undefined ? '' : quantityText(quantity))
}
function toggleReceiptCounts(row: PostingRow) {
  if (!row.showReceiptCounts) {
    for (const part of row.parts) part.counts ??= receiptCountDefaults(part)
  } else {
    const untouched = row.parts.every(part => {
      const defaults = receiptCountDefaults(part)
      return receiptCountFields.every(field => part.counts?.[field.key] === defaults[field.key])
    })
    if (untouched && !receiptPackagingDirty(row.packaging)) for (const part of row.parts) delete part.counts
  }
  row.showReceiptCounts = !row.showReceiptCounts
}
function addReceiptPart(row: PostingRow, line: HandoverLine) {
  const part = newPostingPart(line)
  if (row.parts[0]?.counts) part.counts = newReceiptCounts()
  row.parts.push(part)
}
function receiptRollRows(row: PostingRow): ReceiptRow[] {
  return row.parts.map(part => {
    const defaults = receiptCountDefaults(part)
    const suggested = part.suggestedQuantity === part.quantity && (!part.counts ||
      receiptCountFields.every(field => part.counts?.[field.key] === defaults[field.key]))
    return { key: part.key, dye_lot: part.lot, roll_no: part.roll_no, location_id: part.location_id,
      ...(suggested ? newReceiptCounts() : part.counts ?? defaults) }
  })
}
function packagingRows(line: HandoverLine, row: PostingRow): ReceiptRow[] {
  return row.parts.map(part => ({
    key: part.key, dye_lot: part.lot.trim() || line.lot, roll_no: part.roll_no,
    location_id: postingPartAmount(part) === 0n ? '未入库' : part.location_id,
    ...(part.counts ?? receiptCountDefaults(part)),
  }))
}
function receiptRollLimit(lineId: string) {
  return maxPostingParts - Object.entries(posting.value).reduce((count, [id, row]) =>
    count + (id !== lineId && row.selected ? row.parts.length : 0), 0)
}
function setReceiptRolls(row: PostingRow, rolls: ReceiptRow[]) {
  const previous = new Map(row.parts.map(part => [part.key, part]))
  const locations = new Map(receivingLocations.value.map(place => [place.id, place.warehouse]))
  row.parts = rolls.map(roll => {
    const original = previous.get(roll.key)
    if (original && original.roll_no === roll.roll_no) return original
    return { key: roll.key, quantity: roll.counted_quantity, lot: roll.dye_lot, roll_no: roll.roll_no,
      location_id: roll.location_id, warehouse: locations.get(roll.location_id) ?? '',
      ...(row.showReceiptCounts || receiptPackagingDirty(row.packaging) || original?.counts ? { counts: newReceiptCounts(roll.counted_quantity) } : {}) }
  })
}
function postingPartAmount(part: PostingPart) {
  return part.counts ? receiptNetQuantity(part.counts) : postingPartQuantity(part.quantity)
}
function calculatedNetText(part: PostingPart) {
  const amount = postingPartAmount(part)
  return amount === undefined ? '' : quantityText(amount)
}
function postingTotal(parts: PostingPart[]) {
  let total = 0n
  for (const part of parts) {
    const amount = postingPartAmount(part)
    if (amount === undefined) return undefined
    total += amount
  }
  return total
}
function receiptDuplicateIssue(line: HandoverLine, row: PostingRow) {
  if (line.material_category !== 'FABRIC') return
  return duplicateReceiptSplitMessage(row.parts.map(part => ({
    dye_lot: part.lot.trim() || line.lot,
    roll_no: part.roll_no,
    location_id: (postingPartAmount(part) ?? 0n) > 0n ? part.location_id : '',
  })))
}
function receiptInputIssue(line: HandoverLine, row: PostingRow) {
  const progressIssue = receiptProgressIssue(line.id, row)
  if (progressIssue) return progressIssue
  if (!validReceiptPackaging(row.packaging, line.material_category)) return '请核对整捆标准，须为大于零的数字，最多六位小数。'
  if (receiptPackagingDirty(row.packaging) && row.parts.some(part => !part.lot.trim() && !line.lot)) {
    return '登记交接包装请填写缸号。'
  }
  for (const part of row.parts) {
    const amount = postingPartAmount(part)
    if (part.counts) {
      if (amount === undefined) return '请核对实点、破损、拒收和其他不可用数量。'
      if (receiptQuantity(part.counts.counted_quantity) === 0n) return '实点数量须大于零，未到货的物料留待下次收料。'
      if (amount === 0n) continue
    }
    if ((!part.counts && !part.quantity.trim()) || !part.location_id) {
      return part.counts ? '有净入库量的分项请选择仓库和仓位。' : '请为每个入库仓位填写净入库量，并选择仓库和仓位。'
    }
    if (!receiptLocations(line, receiptWarehouse(line, part)).some(location => location.id === part.location_id)) {
      return '所选仓位已不可用，请重新选择仓库和仓位。'
    }
  }
  return receiptDuplicateIssue(line, row)
}
function receiptTotalLabel(line: HandoverLine) {
  const total = postingTotal(posting.value[line.id]!.parts)
  return total === undefined ? '—' : `${quantityText(total)} ${line.unit}`
}
function receiptDisplayQuantity(value: string | undefined) {
  const amount = value ? receiptQuantity(value) : undefined
  return amount === undefined ? value || '—' : quantityText(amount)
}
function receiptLineComplete(id: string) {
  return receiptQuantity(selected.value?.progress[id]?.remaining ?? '') === 0n
}
const deliveryComplete = computed(() => {
  const doc = selected.value
  return !props.external && doc?.status === 'CONFIRMED' && doc.data.kind === 'DELIVERY' &&
    (doc.processing_status === 'COMPLETE' || (doc.data.lines.length > 0 && doc.data.lines.every(line => receiptLineComplete(line.id))))
})
const postingLines = computed(() => {
  const doc = selected.value
  if (!doc) return []
  if (doc.data.kind === 'DELIVERY') return doc.data.lines
  if (doc.processing_status === 'COMPLETE') return []
  return doc.data.lines.filter(line => (receiptQuantity(doc.progress[line.id]?.remaining ?? '') ?? 0n) > 0n)
})
function receiptProgressIssue(id: string, row: PostingRow) {
  const remaining = receiptQuantity(selected.value?.progress[id]?.remaining ?? '')
  if (remaining === undefined) return '未能确认这项的剩余数量，请刷新进度。'
  if (remaining === 0n) return '这项已收完，不能重复入库。'
  const total = postingTotal(row.parts)
  if (total !== undefined && total > remaining) {
    const unit = selected.value?.data.lines.find(line => line.id === id)?.unit ?? ''
    return '分仓净入库合计超过单据尚余，最多还可收 ' + quantityText(remaining) + ' ' + unit + '。'
  }
}
const receiptProgressBlocked = computed(() =>
  Object.entries(posting.value).some(([id, row]) => row.selected && !!receiptProgressIssue(id, row)))
async function loadPurchaseSources(recheckOnChange = true) {
  const doc = selected.value
  if (props.external || !doc || doc.status !== 'CONFIRMED' || doc.data.kind !== 'DELIVERY' || deliveryComplete.value) return
  const epoch = generation, ticket = ++purchaseSequence, client = api.value
  purchaseSources.value = null
  if (workspace.value?.can_read_purchase === false) {
    purchaseLoading.value = false; purchaseReady.value = true; purchaseError.value = ''
    return
  }
  purchaseLoading.value = true; purchaseReady.value = false; purchaseError.value = ''
  try {
    const result = await client.purchaseSources(doc.id)
    if (epoch !== generation || ticket !== purchaseSequence || selected.value?.id !== doc.id) return
    if (result.document_revision !== selected.value.revision) {
      purchaseError.value = '单据已变化，请点「刷新进度」核对后再收料。'
      if (recheckOnChange) await recheckDelivery(true)
      return
    }
    purchaseSources.value = result
    for (const [lineId, state] of Object.entries(posting.value)) {
      if (receiptLineComplete(lineId)) continue
      const values = result.lines[lineId] ?? []
      if (state.purchase_source_id) {
        if (!values.some(value => value.id === state.purchase_source_id && value.can_receive)) {
          state.purchase_source_id = ''
          state.purchaseChoiceNeedsReview = true
        }
        continue
      }
      if (state.purchaseChoiceNeedsReview) continue
      const recommended = result.match_status?.[lineId] === 'MATCHED' ? values.filter(value => value.suggested) : []
      if (recommended.length === 1 && recommended[0]!.can_receive) state.purchase_source_id = recommended[0]!.id
    }
    purchaseReady.value = true
  } catch (e) { if (epoch === generation && ticket === purchaseSequence) { if (axios.isAxiosError(e) && [401,403].includes(e.response?.status || 0)) showError(e); else purchaseError.value = getApiErrorMessage(e) } }
  finally { if (epoch === generation && ticket === purchaseSequence) purchaseLoading.value = false }
}
function purchaseChoice(line: HandoverLine) {
  const state = posting.value[line.id]
  return state?.procurementPending ? undefined : purchaseSources.value?.lines[line.id]?.find(value => value.id === state?.purchase_source_id)
}
const receiptPrices = computed(() => {
  const result: Record<string, ReturnType<typeof selectReceiptPrice> & { preview: ReturnType<typeof previewReceipt> }> = {}
  if (!purchaseReady.value || !warehousePosting.value || selected.value?.data.kind !== 'DELIVERY') return result
  const occupied = new Map<string, bigint>()
  const lines = new Map(selected.value.data.lines.map(line => [line.id, line]))
  for (const [id, row] of Object.entries(posting.value)) {
    const line = lines.get(id)
    if (!line || receiptLineComplete(id) || postingTotal(row.parts) === 0n) continue
    const source = purchaseChoice(line)
    const options = source ? source.price_options
      : row.procurementPending || !purchaseSources.value?.lines[id]?.length ? purchaseSources.value?.delivery_prices?.[id] : undefined
    if (!options) continue
    const price = selectReceiptPrice(options, line.unit, source, row.priceEdit)
    result[id] = { ...price, preview: previewReceipt(row.parts.map(postingPartAmount), source, occupied, row.selected, price.choice) }
  }
  return result
})
const matchedPurchases = computed(() => Object.fromEntries(
  (selected.value?.data.lines ?? []).map(line => [line.id, matchedPurchase(line)] as const),
))
function matchedPurchase(line: HandoverLine) {
  const source = purchaseChoice(line)
  if (!warehousePosting.value || !source?.can_receive || (source.source_type && source.source_type !== 'PURCHASE')
    || !source.suggested || !source.primary_match || source.remaining == null
    || purchaseSources.value?.match_status?.[line.id] !== 'MATCHED'
    || !purchaseReady.value || Number(selected.value?.progress[line.id]?.remaining) <= 0
    || postingTotal(posting.value[line.id]!.parts) === 0n || purchaseOverage(line)) return
  if (purchaseSources.value.lines[line.id]?.filter(item => item.primary_match).length === 1) return source
}
function purchaseCollapsed(line: HandoverLine) {
  return !posting.value[line.id]?.showPurchase && !!matchedPurchases.value[line.id]
}
function purchaseMatchMessage(line: HandoverLine) {
  const state = posting.value[line.id]
  if (state?.purchaseChoiceNeedsReview && !state.purchase_source_id) return '原关联采购明细已变化，请重新选择。'
  switch (purchaseSources.value?.match_status?.[line.id]) {
    case 'MATCHED': {
      const exact = purchaseSources.value?.lines[line.id]?.filter(source => source.primary_match) ?? []
      if (exact.length > 1) return '单号对应多条采购明细。原下单量相符的候选排在前面，请核对后选择。'
      return exact[0]?.can_receive ? '原单编号唯一匹配，请核对对应采购明细。' : '原单编号找到的采购明细须核对或授权。'
    }
    case 'CONFLICT': return '原单的采购明细 ID 或单号存在冲突。请核对后手选采购候补。'
    case 'NOT_FOUND': return '原单编号未匹配到相符的采购明细。请核对后手选采购候补。'
    default: return '请按原件核对同供应商、同物料及单位的采购候补，手动选择。'
  }
}
function purchaseOverage(line: HandoverLine) {
  const choice = purchaseChoice(line)
  const remaining = receiptQuantity(choice?.remaining ?? '')
  if (!choice || remaining === undefined) return false
  const parts = Object.values(posting.value).filter(row => row.selected && !row.procurementPending && row.purchase_source_id === choice.id).flatMap(row => row.parts)
  const total = postingTotal(parts)
  return total !== undefined && total > remaining
}
function pauseReceipt() {
  receiptReadError.value = '暂时无法核对最新入库进度，已暂停收料。请点「刷新进度」核对后再办理。'
  purchaseReady.value = false
}
// Revisiting an old receipt window or receiving a definite conflict only triggers reads.
// Keep the frozen request intact if a previous submission has an unknown outcome.
async function recheckDelivery(afterConflict = false) {
  const before = selected.value
  if (props.external || !scopeValid() || !workspace.value?.can_operate || before?.status !== 'CONFIRMED' ||
      before.data.kind !== 'DELIVERY' || pending.value || managementPending.value ||
      (!afterConflict && (locked.value || printPreparing.value || !['documents', 'scan'].includes(tab.value)))) return
  const epoch = generation, client = api.value
  loading.value = true
  try {
    const latest = await client.detail(before.id)
    if (epoch !== generation || selected.value !== before) return
    if (latest.id !== before.id || latest.factory_id !== before.factory_id || latest.data.kind !== 'DELIVERY') {
      throw new Error('无法核对当前送货单。')
    }
    const changed = latest.status !== before.status || latest.revision !== before.revision ||
      latest.code_version !== before.code_version || latest.processing_status !== before.processing_status ||
      JSON.stringify(latest.progress) !== JSON.stringify(before.progress) ||
      JSON.stringify(latest.movements) !== JSON.stringify(before.movements)
    const reviewChanged = JSON.stringify(latest.prior_receipts) !== JSON.stringify(before.prior_receipts)
    if (!changed && !reviewChanged && !afterConflict && !receiptReadError.value) return
    if (latest.status !== 'CONFIRMED' || latest.code_version !== before.code_version) releaseUrls()
    if (changed || reviewChanged || receiptReadError.value) {
      accept(latest, true)
      notice.value = ''; receiptResults.value = []; error.value = ''
      if (latest.status === 'CONFIRMED' && !deliveryComplete.value) {
        if (changed) error.value = '送货单进度已变化，请核对最新剩余数量后再确认。'
        else if (reviewChanged) error.value = '相关入库记录已变化，请重新核对原实收。'
      }
      if (afterConflict || deliveryComplete.value || latest.status === 'VOID') {
        await nextTick()
        if (epoch !== generation) return
        documentPanel.value?.scrollIntoView?.({ block: 'start', inline: 'nearest' })
      }
    }
    if (latest.status === 'CONFIRMED' && !deliveryComplete.value) {
      const fresh = await client.workspace()
      if (epoch !== generation) return
      workspace.value = fresh
      // At most one follow-up read if the original and purchase sources changed between requests.
      await loadPurchaseSources(false)
    }
    if (changed && epoch === generation) {
      try { await reloadList() }
      catch (failure) { if (epoch === generation) showError(failure, '原单已更新，左侧列表刷新失败，请重新查询列表。') }
    }
  } catch (failure) {
    if (epoch === generation) { pauseReceipt(); showError(failure) }
  } finally { if (epoch === generation) loading.value = false }
}
function checkOnReturn() {
  if (document.visibilityState !== 'hidden') void recheckDelivery()
}
async function open(id: string, { preserveReceipt = false } = {}) {
  if (locked.value || dirty.value) { error.value = dirty.value ? '请先保存当前核对内容，再切换单据。' : '请先核对未确认的提交结果。'; return }
  releaseUrls()
  const epoch = generation, client = api.value; loading.value = true; error.value = ''
  try {
    const row = await client.detail(id); if (epoch !== generation) return
    accept(row, preserveReceipt)
    if (!props.external) { const latest = await client.workspace(); if (epoch !== generation) return; workspace.value = latest }
    await loadPurchaseSources()
  } catch (e) {
    if (epoch === generation) {
      if (preserveReceipt && selected.value?.id === id && selected.value.data.kind === 'DELIVERY') pauseReceipt()
      showError(e)
    }
  } finally { if (epoch === generation) loading.value = false }
}
async function upload(files: File[]) {
  if (!canUpload.value || locked.value || dirty.value) { error.value = '请先保存当前草稿或核对未确认的提交结果。'; return }
  if (!files.length) return
  releaseUrls()
  const epoch = generation, client = api.value; busy.value = true; error.value = ''; failedFiles.value = []
  let first: HandoverDocument | null = null
  for (const file of files) {
    if (epoch !== generation) break
    const requestId = uploadRequests.get(file) || uuid(); uploadRequests.set(file, requestId)
    try { const row = await client.upload(file, requestId); if (epoch !== generation) break; first ||= row; uploadRequests.delete(file) }
    catch (e) { if (epoch !== generation) break; failedFiles.value.push(file); showError(e); if (epoch !== generation) break; error.value = `${file.name}：${getApiErrorMessage(e)}` }
  }
  if (epoch !== generation) return
  if (first) { accept(first); notice.value = '原件已保存，请核对识别明细。' }
  try { await reloadList() } catch (e) { error.value = `已完成的上传保留；列表刷新失败：${getApiErrorMessage(e)}` }
  busy.value = false
}
function picked(event: Event) { const input = event.target as HTMLInputElement; const files = Array.from(input.files || []); input.value = ''; void upload(files) }
function dropped(event: DragEvent) { void upload(Array.from(event.dataTransfer?.files || [])) }
function addLine() { if (!draft.value) return; draft.value.lines.push({ id: 'L-' + uuid(), source_line: '', item_code: '', item_name: '', specification: '', color: '', quantity: '', unit: '', material_category: '', currency: draft.value.kind === 'DELIVERY' ? 'CNY' : '', lot: '', roll_no: '', roll_quantities: '', contract_no: '', production_no: '', product_no: '', note: '' }) }
function lineCurrency(line: HandoverLine) {
  return line.currency || (selected.value?.status === 'DRAFT' && draft.value?.kind === 'DELIVERY' ? 'CNY' : '')
}
function currencyChanged(line: HandoverLine, event: Event) {
  line.currency = (event.target as HTMLSelectElement).value as HandoverLine['currency']
}
function linePriceUnit(line: HandoverLine) {
  return line.price_unit || (selected.value?.status === 'DRAFT' && draft.value?.kind === 'DELIVERY' ? line.unit : '')
}
function unitChanged(line: HandoverLine, event: Event) {
  const previous = line.unit
  line.unit = (event.target as HTMLInputElement).value
  if (line.price_unit && line.price_unit === previous) line.price_unit = line.unit
  if (!manualCategories.has(line.id)) line.material_category = suggestMaterialCategory(line.unit)
}
function unsure(e: unknown) { return axios.isAxiosError(e) && (!e.response || [408, 500, 502, 503, 504].includes(e.response.status)) }
async function mutate(value: Pending) {
  if (busy.value) return
  const epoch = generation, client = api.value; pending.value ||= clone(value); const frozen = pending.value
  busy.value = true; error.value = ''; notice.value = ''; receiptResults.value = []
  try {
    let result: HandoverDocument
    if (frozen.kind === 'save') result = await client.save(frozen.id, frozen.body as HandoverSave)
    else if (frozen.kind === 'post') result = await client.post(frozen.id, frozen.body as HandoverPosting)
    else if (frozen.kind === 'linkReceipt') result = await client.linkReceipt(frozen.id, frozen.body as HandoverReceiptLink)
    else if (frozen.kind === 'unlinkReceipt') result = await client.unlinkReceipt(frozen.id, frozen.body as HandoverReceiptUnlink)
    else if (frozen.kind === 'rejectionFollowup') result = await client.recordRejectionFollowup(frozen.id, frozen.body as HandoverRejectionFollowup)
    else result = await client.action(frozen.id, frozen.kind, frozen.body as HandoverAction)
    if (epoch !== generation) return
    pending.value = null
    if (frozen.kind === 'void') releaseUrls()
    accept(result, frozen.kind === 'linkReceipt' || frozen.kind === 'unlinkReceipt' || frozen.kind === 'rejectionFollowup')
    if (frozen.kind === 'linkReceipt') {
      notice.value = '原实收已关联，送货单进度已更新。'
    } else if (frozen.kind === 'unlinkReceipt') {
      notice.value = '已撤回关联，送货单进度已更新。'
    } else if (frozen.kind === 'rejectionFollowup') {
      rejectionDraft.value = null
      notice.value = '拒收处理结果已保存。'
    } else if (frozen.kind === 'post') {
      const lines = (frozen.body as HandoverPosting).lines
      receiptResults.value = result.posted_receipt_ids ?? []
      if (lines.every(line => line.receipt_counts && receiptQuantity(line.quantity) === 0n)) {
        notice.value = '本次收料差异已保存，净入库量为零。可在本单收料差异记录中查看。'
      } else if (lines.some(line => line.procurement_pending_reason)) {
        notice.value = '本次实收已入库，待核对批次可到「收料入库 → 入库记录」补关联采购。'
      } else if (lines.some(line => line.purchase_source_id)) {
        notice.value = '本次实收已保存，库存、单据剩余数量和采购待收进度已同步更新。'
      } else {
        notice.value = '本次实际收发已保存，库存和剩余数量已更新。'
      }
    } else if (supplierPortal.value) {
      notice.value = frozen.kind === 'save' ? '草稿已保存，仅本供应商可见。'
        : frozen.kind === 'confirm' ? '送货单已确认，已生成交接二维码，仓库可按单收货。'
          : '送货单已作废。请上传正确的原单，重新确认后再打印。'
    } else {
      notice.value = frozen.kind === 'save' && props.external
        ? '已保存为待核对单据。仓库可在单据管理中查看原件并补全；补齐并确认后才能打印交接二维码。'
        : '单据已保存。'
    }
    if (frozen.print_after) {
      printPanelOpen.value = true
      await startPrint('original')
    }
    // Refresh failures must never change a completed write into a failed write.
    try { await reloadList(); if (!props.external) { const inventory = await client.workspace(); if (epoch === generation) { workspace.value = inventory; await loadPurchaseSources() } } }
    catch (e) { if (epoch === generation) error.value = `操作已保存；刷新失败，请重新打开单据核对：${getApiErrorMessage(e)}` }
  } catch (e) {
    if (epoch !== generation) return
    if (!unsure(e)) pending.value = null
    showError(e)
    if (epoch === generation && !pending.value && ['post', 'linkReceipt', 'unlinkReceipt'].includes(frozen.kind)
        && axios.isAxiosError(e) && e.response?.status === 409) await recheckDelivery(true)
  }
  finally { if (epoch === generation) busy.value = false }
}
function draftSnapshot() {
  const data = clone(draft.value!)
  data.document_date = data.document_date || null
  // Apply the entry default on an explicit save/confirm; opening history is read-only.
  if (data.kind === 'DELIVERY') data.lines.forEach(line => {
    line.currency ||= 'CNY'
    if (line.unit_price?.trim() && !line.price_unit) line.price_unit = line.unit
  })
  return data
}
function save() {
  if (!selected.value || !draft.value || !draftEditable.value) return
  void mutate({ kind: 'save', id: selected.value.id, body: { request_id: uuid(), expected_revision: selected.value.revision, data: draftSnapshot() } })
}
function confirm() {
  if (!selected.value || !draft.value || !draftEditable.value || reviewIssues.value.length) return
  void mutate({ kind: 'confirm', id: selected.value.id, print_after: !supplierPortal.value, body: { request_id: uuid(), expected_revision: selected.value.revision, acknowledge_warnings: true, reason: '', data: draftSnapshot() } })
}
function voidDocument() {
  if (!selected.value || !canPrepare.value || locked.value || selected.value.status === 'VOID' || selected.value.movements.length || !voidReason.value.trim()) return
  releaseUrls()
  void mutate({ kind: 'void', id: selected.value.id, body: { request_id: uuid(), expected_revision: selected.value.revision, acknowledge_warnings: false, reason: voidReason.value } })
  showVoid.value = false
}
async function scan() {
  if (props.external || locked.value || dirty.value || !scopeValid()) return
  releaseUrls()
  const epoch = generation, client = api.value
  loading.value = true; error.value = ''
  try {
    let row: HandoverDocument
    try { row = await client.scan(scanCode.value.trim()) }
    catch (failure) {
      if (epoch !== generation) return
      const detail = axios.isAxiosError(failure) && failure.response?.status === 409
        ? failure.response.data?.detail : undefined
      if (detail?.code !== 'DELIVERY_VOID' || typeof detail.document_id !== 'string') throw failure
      // The QR code is invalid for posting. Only display its voided original.
      selected.value = null; draft.value = null; receiptResults.value = []; notice.value = ''
      try { row = await client.detail(detail.document_id) }
      catch (lookupError) {
        if (epoch === generation) {
          const denied = axios.isAxiosError(lookupError) && [401, 403].includes(lookupError.response?.status ?? 0)
          if (denied) showError(lookupError)
          else showError(lookupError, (detail.message || '这张送货单已作废，不能入库。') + ' 未能读取原单，请稍后再查。')
        }
        return
      }
      if (row.id !== detail.document_id || row.factory_id !== HANDOVER_FACTORY ||
          row.status !== 'VOID' || row.data.kind !== 'DELIVERY') throw failure
    }
    if (epoch !== generation) return
    accept(row)
    tab.value = 'scan'
    const latest = await client.workspace()
    if (epoch === generation) { workspace.value = latest; await loadPurchaseSources() }
  } catch (e) { if (epoch === generation) showError(e) }
  finally { if (epoch === generation) loading.value = false }
}
function confirmReceiptLink(lineId: string, receipt: HandoverPriorReceipt) {
  if (!selected.value || locked.value || receiptReadError.value || deliveryComplete.value || receiptLineComplete(lineId) || !receipt.can_link) return
  void mutate({ kind: 'linkReceipt', id: selected.value.id, body: {
    factory_id: HANDOVER_FACTORY, request_id: uuid(), expected_revision: selected.value.revision,
    line_id: lineId, receipt_id: receipt.id,
  } })
}
const unlinkImpact = computed(() => {
  const doc = selected.value
  const movement = doc?.movements.find(item => item.operation_id === receiptToUnlink.value)
  if (!doc || !movement || movement.manual_reference === undefined) return
  const progress = doc.progress[movement.line_id]
  const line = doc.data.lines.find(item => item.id === movement.line_id)
  if (!line || !progress) return
  const received = receiptQuantity(progress.processed)
  const remaining = receiptQuantity(progress.remaining)
  const change = movement.reversed ? 0n : receiptQuantity(movement.quantity)
  if (received === undefined || remaining === undefined || change === undefined) return
  return { line, progress, received: quantityText(received - change), remaining: quantityText(remaining + change) }
})
function confirmReceiptUnlink() {
  if (!selected.value || !unlinkImpact.value || locked.value || !unlinkReason.value.trim()) return
  void mutate({ kind: 'unlinkReceipt', id: selected.value.id, body: {
    factory_id: HANDOVER_FACTORY, request_id: uuid(), expected_revision: selected.value.revision,
    link_id: receiptToUnlink.value, expected_processed: unlinkImpact.value.progress.processed, reason: unlinkReason.value.trim(),
  } })
}
function showReceiptObservations() {
  const history = receiptObservationHistory.value
  if (!history) return
  history.open = true
  history.scrollIntoView?.({ block: 'start' })
  history.querySelector('summary')?.focus({ preventScroll: true })
}
async function editRejection(observationId: string, lineId: string, status: HandoverRejectionStatus | null) {
  if (locked.value || !workspace.value?.can_operate || selected.value?.status !== 'CONFIRMED') return
  rejectionDraft.value = { observationId, lineId, status: status ?? '', reason: '' }
  await nextTick()
  receiptObservationHistory.value?.querySelector<HTMLSelectElement>('.rejection-followup-form select')?.focus()
}
function saveRejectionFollowup() {
  const doc = selected.value, followup = rejectionDraft.value
  if (!doc || doc.status !== 'CONFIRMED' || !workspace.value?.can_operate || locked.value || !followup?.status || !followup.reason.trim()) return
  void mutate({ kind: 'rejectionFollowup', id: doc.id, body: {
    factory_id: HANDOVER_FACTORY, request_id: uuid(), expected_revision: doc.revision,
    observation_request_id: followup.observationId, line_id: followup.lineId,
    status: followup.status, reason: followup.reason.trim(),
  } })
}
function post() {
  if (props.external || selected.value?.status !== 'CONFIRMED' || !workspace.value?.can_operate || locked.value) return
  const receiving = selected.value.data.kind === 'DELIVERY'
  if (receiving && (deliveryComplete.value || receiptReadError.value || receiptProgressBlocked.value)) return
  if (receiving && !purchaseReady.value) { error.value = '请先加载并核对采购待收明细。'; return }
  const selectedRows = Object.entries(posting.value).filter(([, row]) => row.selected)
  if (!selectedRows.length) { error.value = '请勾选本次实际收到或发出的明细。'; return }
  const manualReceiptReviews: Record<string, string> = {}
  if (receiving) {
    for (const [id, row] of selectedRows) {
      const hasStock = row.parts.some(part => !part.counts || (postingPartAmount(part) ?? 0n) > 0n)
      const review = selected.value.prior_receipts?.[id]
      if (hasStock && review) {
        if (review.items.some(item => item.blocks_posting)) {
          error.value = '同单号已有实收，请先核对并关联原入库。'
          return
        }
        if (!confirmedNewReceipts.value[id]) {
          error.value = '请核对可能对应的旧入库，关联原实收或确认本批为新到货。'
          return
        }
        manualReceiptReviews[id] = review.review_token
      }
      if (hasStock && row.procurementPending && !row.procurementPendingReason.trim()) {
        error.value = '请填写采购待核对原因。'
        return
      }
      if (hasStock && !row.procurementPending && (purchaseSources.value?.lines[id]?.length || 0) > 0 && !row.purchase_source_id) {
        error.value = '请为本次实收选择对应采购待收明细。'
        return
      }
      const line = selected.value.data.lines.find(line => line.id === id)!
      const issue = receiptInputIssue(line, row)
      if (issue) { error.value = issue; return }
      if (receiptPrices.value[id]?.invalid) {
        error.value = line.item_name + '的入库单价无效，请填写非负单价，最多 6 位小数。'
        return
      }
    }
  }
  const lines = selectedRows.flatMap<HandoverPosting['lines'][number]>(([line_id, row]) => {
    if (!receiving && row.issueRolls?.length) {
      return row.issueRolls.map(pick => ({ line_id, quantity: pick.quantity, batch_id: pick.batch_id,
        location_id: '', lot: '', roll_no: '', issue_roll_mode: pick.mode }))
    }
    const originalRoll = selected.value?.data.lines.find(line => line.id === line_id)?.roll_no
    const choice = row.procurementPending ? undefined : purchaseSources.value?.lines[line_id]?.find(value => value.id === row.purchase_source_id)
    return row.parts.map(part => {
      const quantity = part.counts ? calculatedNetText(part) : part.quantity
      const zeroReceipt = !!part.counts && quantity === '0'
      return { line_id, quantity, batch_id: row.batch_id, location_id: zeroReceipt ? '' : part.location_id, lot: part.lot, roll_no: part.roll_no,
        ...(receiving && originalRoll && !part.roll_no.trim() ? { roll_no_is_blank: true } : {}),
        ...(part.counts ? { receipt_counts: { ...part.counts } } : {}),
        ...(!zeroReceipt && receiptPrices.value[line_id]?.choice ? { receipt_price: receiptPrices.value[line_id]!.choice } : {}),
        ...(row.procurementPending && !zeroReceipt ? { procurement_pending_reason: row.procurementPendingReason.trim() } : {}),
        ...(choice && !zeroReceipt ? { purchase_source_id: choice.id, expected_source_revision: choice.revision, expected_receipt_count: choice.receipt_count, difference_reason: row.difference_reason } : {}) }
    })
  })
  if (lines.length > maxPostingParts) { error.value = '一次最多办理 100 条收发明细，请分次办理。'; return }
  const packaging = Object.fromEntries(selectedRows.flatMap(([id, row]) =>
    receiving && row.packaging.standard_quantity ? [[id, { ...row.packaging }]] : []))
  void mutate({ kind: 'post', id: selected.value.id, body: {
    ...(Object.keys(packaging).length ? { receipt_packaging: packaging } : {}),
    factory_id: HANDOVER_FACTORY, request_id: uuid(), expected_revision: selected.value.revision,
    expected_inventory_revision: workspace.value.inventory.revision, code_version: selected.value.code_version,
    business_date: businessDate.value, lines,
    ...(!receiving && outboundDestination.value === 'INDONESIA' ? { issue_destination: 'INDONESIA' as const } : {}),
    ...(Object.keys(manualReceiptReviews).length ? { manual_receipt_reviews: manualReceiptReviews } : {}),
  } })
}
function batches(line: HandoverLine) { return (workspace.value?.inventory.stock || []).filter(b => b.item_code === line.item_code && b.unit === line.unit && Number(b.available_quantity) > 0 && (!line.lot || b.lot === line.lot)) }
function selectedFabricBatches(line: HandoverLine, row: PostingRow) {
  if (line.material_category !== 'FABRIC') return []
  const ids = new Set(row.issueRolls?.length ? row.issueRolls.map(pick => pick.batch_id) : [row.batch_id])
  return batches(line).filter(batch => batch.material_category === 'FABRIC' && ids.has(batch.id))
}
function issueRollCandidates(line: HandoverLine) {
  return rollCandidates(batches(line).filter(batch => batch.item_name === line.item_name
    && batch.material_category === line.material_category && (!line.roll_no || line.roll_no === batch.roll_no)))
}
function issuePickLabel(row: PostingRow, batchId: string, unit: string) {
  const pick = row.issueRolls?.find(item => item.batch_id === batchId)
  return pick ? `${pick.mode === 'CUT' ? '散剪' : '整卷'} ${pick.quantity} ${unit}` : ''
}
function chooseIssueRolls(lineId: string, picks: FabricIssuePlanLine[]) {
  const row = posting.value[lineId]
  if (row) {
    row.issueRolls = picks
    row.selected = !!picks.length
  }
}
async function preview(kind: 'source' | 'qr') {
  if (!selected.value || loading.value || busy.value || (kind === 'qr' && (warehouseSupplierDocument.value || selected.value.status !== 'CONFIRMED'))) return
  const identifier = selected.value.id, ticket = ++fileSequence[kind]
  try {
    const blob = await api.value.file(identifier, kind)
    if (ticket !== fileSequence[kind] || selected.value?.id !== identifier || (kind === 'qr' && selected.value.status !== 'CONFIRMED')) return
    const target = kind === 'source' ? sourceUrl : qrUrl
    if (target.value) URL.revokeObjectURL(target.value)
    target.value = URL.createObjectURL(blob)
    return { url: target.value, ticket }
  } catch (e) {
    if (ticket !== fileSequence[kind] || selected.value?.id !== identifier) return
    if (kind === 'qr' && axios.isAxiosError(e) && e.response?.status === 409) {
      discardStalePrint()
    } else showError(e)
  }
}
function createIssuer() { void manage({ kind: 'create', id: '', body: { request_id: uuid(), name: issuerKind.value === 'REQUESTOR' ? issuerName.value : '', kind: issuerKind.value, supplier_id: issuerKind.value === 'SUPPLIER' ? issuerSupplier.value : '', valid_days: issuerDays.value } }) }
async function manage(value: Management) {
  if (busy.value) return; const epoch=generation,client=api.value;managementPending.value ||= clone(value);const frozen=managementPending.value;busy.value=true;error.value='';newLink.value=''
  try { const result=frozen.kind==='create' ? await client.createIssuer(frozen.body as HandoverLinkInput) : await client.linkAction(frozen.id,frozen.kind,frozen.body as HandoverLinkAction);if(epoch!==generation)return;managementPending.value=null
    if(result.token)newLink.value=`${location.origin}/material-handover/prepare#key=${result.token}`
    notice.value=result.replayed && !result.token && ['create','renew'].includes(frozen.kind) ? '链接操作已保存；密钥仅生成时返回。请更新原入口链接领取新密钥，历史单据不会丢失。' : '入口操作已保存。'
    try { const rows=await client.issuers();if(epoch===generation)issuers.value=rows } catch(e){if(epoch===generation)error.value=`操作已保存；列表刷新失败：${getApiErrorMessage(e)}`}
  } catch(e){if(epoch===generation){if(!unsure(e))managementPending.value=null;showError(e)}}finally{if(epoch===generation)busy.value=false}
}
function linkAction(value: HandoverIssuer, kind: 'renew'|'bind'|'revoke') { void manage({ kind, id: value.id, body: { request_id: uuid(), expected_revision: value.revision, ...(kind==='renew'?{valid_days:issuerDays.value}:{}), ...(kind==='bind'?{supplier_id:bindSupplier.value[value.id] || ''}:{}) } }) }
function chooseSupplier() { const supplier=activeSuppliers.value.find(row=>row.id===draft.value?.supplier_id);if(draft.value)draft.value.counterparty=supplier?.name || '' }
function isPrintCurrent(id: string, ticket: number) {
  return ticket === printSequence && summaryDocument.value?.id === id &&
    summaryDocument.value.status === 'CONFIRMED' && scopeValid()
}
async function openPrintDialog(mode: PrintMode, id: string, ticket: number) {
  if (!isPrintCurrent(id, ticket)) return
  originalPrintActive.value = mode === 'original'
  await nextTick()
  if (isPrintCurrent(id, ticket)) {
    try { window.print() }
    catch (e) {
      originalPrintActive.value = false
      error.value = `无法打开打印弹窗：${getApiErrorMessage(e)}`
    }
  } else if (ticket === printSequence) {
    originalPrintActive.value = false
  }
}
async function startPrint(mode: PrintMode) {
  const row = summaryDocument.value
  if (row?.status !== 'CONFIRMED' || printPreparing.value || !scopeValid()) return
  const reuseOriginal = mode === 'original' && printReady.value
  if (!reuseOriginal) releasePrint()
  const ticket = printSequence
  let waitingForOriginalPages = false
  printPreparing.value = mode
  error.value = ''
  try {
    if (reuseOriginal) {
      if (await printCopyIsCurrent(printToken.value)) await openPrintDialog(mode, row.id, ticket)
    } else if (mode === 'original') {
      const blob = await api.value.printFile(row.id, row.revision, printCorner.value)
      if (!isPrintCurrent(row.id, ticket)) return
      printUrl.value = URL.createObjectURL(blob)
      printToken.value = String(ticket)
      waitingForOriginalPages = true
      printBlob.value = blob
    } else {
      const qr = await preview('qr')
      if (!qr || !isPrintCurrent(row.id, ticket)) return
      await nextTick()
      const picture = document.querySelector<HTMLImageElement>('.print-qr')
      if (picture?.decode) await picture.decode()
      if (qr.ticket === fileSequence.qr) await openPrintDialog(mode, row.id, ticket)
    }
  } catch (e) {
    const message = await getApiErrorMessageAsync(e)
    if (isPrintCurrent(row.id, ticket)) {
      showError(e, mode === 'original' ? `原单加码准备失败，单据仍已保存：${message}` : `统一明细准备失败：${message}`)
    }
  } finally {
    if (ticket === printSequence && !waitingForOriginalPages) printPreparing.value = null
  }
}
function discardStalePrint(row?: HandoverDocument) {
  releaseUrls()
  if (row) accept(row)
  error.value = '单据已变化，旧二维码和加码副本不可再用。请重新打开单据核对。'
}
async function printCopyIsCurrent(token: string) {
  const row = selected.value
  if (!token || token !== printToken.value || row?.status !== 'CONFIRMED' || !scopeValid()) return false
  try {
    const current = await api.value.detail(row.id)
    if (token !== printToken.value || selected.value?.id !== row.id) return false
    if (current.status === 'CONFIRMED' && current.code === row.code) return true
    discardStalePrint(current)
  } catch (e) {
    if (token === printToken.value) showError(e)
  }
  return false
}
async function originalReady(token: string) {
  if (token !== printToken.value || printPreparing.value !== 'original' || printReady.value) return
  const id = selected.value?.id
  const ticket = printSequence
  printReady.value = true
  try {
    if (id && await printCopyIsCurrent(token)) await openPrintDialog('original', id, ticket)
  } finally {
    if (ticket === printSequence) printPreparing.value = null
  }
}
function originalFailed(token: string, message: string) {
  if (token !== printToken.value) return
  printPreparing.value = null
  printReady.value = false
  printBlob.value = undefined
  error.value = `原单已准备，浏览器无法生成打印页：${message}。可下载加码 PDF 打印。`
}
function downloadFile(url: string, fileName: string) {
  const link = document.createElement('a')
  link.href = url; link.download = fileName; link.click()
}
async function downloadPrepared() {
  const token = printToken.value
  if (await printCopyIsCurrent(token) && token === printToken.value && printUrl.value) {
    downloadFile(printUrl.value, `${selected.value?.data.source_no || '交接单'}-原单加码.pdf`)
  }
}
async function downloadQr() {
  const id = selected.value?.id
  const qr = await preview('qr')
  if (id && selected.value?.id === id && qr?.ticket === fileSequence.qr) downloadFile(qr.url, id + '.svg')
}
async function cancelPrint() {
  const trigger = printPreparing.value === 'summary' ? summaryPrintTrigger : printTrigger
  if (printPreparing.value === 'summary') fileSequence.qr++
  releasePrint()
  const ticket = printSequence
  await nextTick()
  if (ticket !== printSequence) return
  if (trigger.value && !trigger.value.disabled) trigger.value.focus()
  else codeHeading.value?.focus()
}
watch(printCorner,releasePrint)
function finishPrint() { originalPrintActive.value = false }
function preventUnload(event: BeforeUnloadEvent) { if (dirty.value || pending.value || managementPending.value) { event.preventDefault(); event.returnValue = '' } }
function refreshAuthorization() { void initialize() }
window.addEventListener('authorization-context-changed', refreshAuthorization)
window.addEventListener('focus', checkOnReturn)
document.addEventListener('visibilitychange', checkOnReturn)
window.addEventListener('beforeunload', preventUnload)
window.addEventListener('afterprint', finishPrint)
onBeforeRouteLeave(() => { if (dirty.value || pending.value || managementPending.value) { error.value = '请先保存核对内容或确认提交结果，再离开。'; return false }; return true })
onBeforeRouteUpdate(() => { if (dirty.value || pending.value || managementPending.value) { error.value = '请先保存核对内容或确认提交结果，再切换单据。'; return false }; return true })
onBeforeUnmount(() => {
  generation++
  releaseUrls()
  window.removeEventListener('authorization-context-changed', refreshAuthorization)
  window.removeEventListener('focus', checkOnReturn)
  document.removeEventListener('visibilitychange', checkOnReturn)
  window.removeEventListener('beforeunload', preventUnload)
  window.removeEventListener('afterprint', finishPrint)
})
</script>

<template>
  <main class="handover" :class="{ 'handover-warehouse-mobile': !external, 'original-print-active': originalPrintActive, 'has-summary-print': summaryDocument }">
    <HandoverSummaryPrint v-if="summaryDocument" :document="summaryDocument" :qr-url="qrUrl" />
    <HandoverOriginalPrint v-if="printBlob" :file="printBlob" :token="printToken" @ready="originalReady" @failed="originalFailed" />
    <header class="handover-header">
      <RouterLink v-if="!external" class="handover-back" :to="sourceReturn ? purchaseLocation(sourceReturn) : pendingReceiptRoute"><span aria-hidden="true">←</span> {{ sourceReturn ? '返回来源单' : '返回待收料' }}</RouterLink>
      <div><p class="eyebrow">{{ external ? '专用制单入口' : '华康C · 布料仓' }}</p><h1>制单与扫码交接</h1><p>{{ external ? `${issuer?.name || '制单方'} · 上传原单，核对明细后生成交接二维码` : '统一整理送货与领料单据，按实际数量分批收发' }}</p></div>
      <span class="scope-badge">{{ external ? (issuer?.name || '专用制单入口') : '仓库端 · 全部制单方' }}</span>
    </header>
    <template v-if="!external">
      <datalist :id="choiceId"><option v-for="name in recipients" :key="name" :value="name" /></datalist>
      <datalist :id="choiceId + '-materials'"><option v-for="row in materialOptions" :key="row.id" :value="row.code">{{ row.name }}</option></datalist>
    </template>
    <nav class="handover-tabs" aria-label="单据交接功能"><button :class="{ active: tab === 'documents' }" :aria-current="tab === 'documents' ? 'page' : undefined" @click="tab = 'documents'">{{ external ? '上传与打印' : '单据管理' }}</button><button v-if="!external" :class="{ active: tab === 'scan' }" :aria-current="tab === 'scan' ? 'page' : undefined" @click="tab = 'scan'">扫码收发</button><button v-if="canMonthly" :class="{ active: tab === 'monthly' }" @click="tab = 'monthly'">本供应商数量记录</button><button v-if="!external && workspace?.can_manage" :class="{ active: tab === 'issuers' }" @click="tab = 'issuers'">制单方与链接</button></nav>
    <p v-if="error" class="handover-message error" role="alert">{{ error }}</p>
    <div v-if="notice" class="handover-message success" role="status">
      {{ notice }}
      <div v-if="!external && workspace?.can_read_purchase === true && receiptResults.length" class="handover-receipt-result">
        <RouterLink v-for="(id, index) in receiptResults" :key="id" :to="receiptHistory(id)">查看本次入库{{ receiptResults.length > 1 ? ' ' + (index + 1) : '' }}</RouterLink>
        <RouterLink :to="pendingReceiptRoute">继续收料</RouterLink>
      </div>
    </div>
    <p v-if="loading || busy" class="handover-message" role="status">{{ busy ? '正在处理，请稍候…' : '正在加载…' }}</p>
    <aside v-if="pending && !busy" class="handover-message warning"><p>提交结果尚未确认，已保留原提交内容。可重试原提交；请勿另建一笔重复收发。</p><button @click="mutate(pending)">重试原提交</button></aside>
    <aside v-if="managementPending && !busy" class="handover-message warning"><p>链接操作结果待确认，已保留原请求。</p><button @click="manage(managementPending)">重试原链接操作</button></aside>
    <MaterialHandoverMonthly v-if="tab === 'monthly' && canMonthly" :client="api" :external="external" :suppliers="suppliers" />
    <section v-else-if="tab === 'issuers' && !external && workspace?.can_manage" class="card">
      <h2>发放专用制单链接</h2><p>每家供应商使用固定入口，只能查看本供应商通过专用入口提交的单据；领用方只能查看本入口单据。仓库内部上传的原件不会自动对外开放，实物收发由仓库确认。</p>
      <p v-if="!activeSuppliers.length" class="review-warning">请先在布料仓「基础资料 → 往来单位」维护并启用供应商，再回到这里发放链接。</p>
      <form class="fields" @submit.prevent="createIssuer"><label>用途<select v-model="issuerKind" :disabled="locked"><option value="SUPPLIER">供应商送货</option><option value="REQUESTOR">裁床 / 车间领料</option></select></label><label v-if="issuerKind==='SUPPLIER'">供应商基础资料<select v-model="issuerSupplier" required :disabled="locked" aria-label="入口供应商"><option value="">请选择已启用供应商</option><option v-for="party in activeSuppliers" :key="party.id" :value="party.id">{{ party.code }} · {{ party.name }}</option></select></label><label v-else>领用方名称<input v-model="issuerName" :list="external ? undefined : choiceId" required maxlength="255" :disabled="locked" /></label><label>有效天数<input v-model.number="issuerDays" type="number" min="1" max="365" :disabled="locked" /></label><button :disabled="locked">生成专用链接</button></form>
      <label v-if="newLink" class="link-result">请保存并发给对应制单方<input :value="newLink" readonly aria-label="专用制单链接" /></label>
      <p>更新链接会让旧密钥失效，原单据和月度记录仍归同一供应商。旧入口必须先关联基础资料，不能凭名称自动合并。</p><div class="table-scroll"><table><thead><tr><th>制单方 / 编号</th><th>用途</th><th>有效期</th><th>状态</th><th>操作</th></tr></thead><tbody><tr v-for="value in issuers" :key="value.id"><td>{{ value.name }}<small>{{ value.supplier_code || (value.kind==='SUPPLIER'?'基础资料待关联':'领用方') }}</small></td><td>{{ value.kind === 'SUPPLIER' ? '送货' : '领料' }}</td><td>{{ value.expires_at.slice(0, 10) }}</td><td>{{ value.active ? '可用' : '已停用' }}</td><td><template v-if="value.kind==='SUPPLIER' && !value.supplier_id"><select v-model="bindSupplier[value.id]" :disabled="locked" :aria-label="`${value.name}关联供应商`"><option value="">选择同名基础资料</option><option v-for="party in activeSuppliers.filter(p=>p.name===value.name)" :key="party.id" :value="party.id">{{ party.code }} · {{ party.name }}</option></select><button :disabled="locked || !bindSupplier[value.id]" @click="linkAction(value,'bind')">关联原入口</button></template><button v-else :disabled="locked" @click="linkAction(value,'renew')">续期并更新链接</button><button v-if="value.active" :disabled="locked" @click="linkAction(value,'revoke')">停用链接</button></td></tr></tbody></table></div>
    </section>
    <template v-else>
      <section v-if="tab === 'scan' && !external" class="card scan-card">
        <div class="scan-heading"><h2>扫码打开单据</h2><span>① 扫码打开　② 核对实物　③ 确认收发</span></div>
        <form @submit.prevent="scan"><label>扫描单据二维码<input ref="scanInput" v-model="scanCode" placeholder="扫码枪扫码后按回车，也可粘贴交接码" autocomplete="off" aria-label="扫描单据二维码" :disabled="locked || dirty" /></label><button class="primary" :disabled="locked || dirty || !scanCode.trim()">打开交接单</button></form><p>扫码仅打开明细。核对数量、仓位并确认本次收发后，才更新库存；同一张单支持分批办理。</p>
      </section>
      <section class="card document-tools">
        <div class="scope-note"><strong>{{ external ? '本制单方单据' : pendingDeliveriesOnly ? '待入库送货单' : '全部制单方单据' }}</strong><span>{{ external ? '仅显示本制单方通过专用入口提交的记录。' : pendingDeliveriesOnly ? '已确认、尚未全部入库的供应商送货单。' : '供应商送货单确认后在此显示，可与车间领料单一并查询。' }}</span></div>
        <form v-if="!pendingDeliveriesOnly" class="document-filters" role="search" aria-label="查询交接单据" @submit.prevent="searchDocuments()">
          <label class="document-search"><span class="sr-only">搜索交接单据</span><input v-model="filters.search" type="search" maxlength="200" aria-label="搜索交接单据" placeholder="搜索单号、制单方、物料或生产单" :disabled="locked || dirty" /></label>
          <label v-if="!external">供应商<select v-model="filters.supplier_id" aria-label="筛选供应商" :disabled="locked || dirty || filters.kind === 'ISSUE'" @change="searchDocuments()"><option value="">全部供应商 / 领用方</option><option v-for="party in suppliers" :key="party.id" :value="party.id">{{ party.code }} · {{ party.name }}</option></select></label>
          <label v-if="!external">用途<select v-model="filters.kind" aria-label="筛选单据用途" :disabled="locked || dirty" @change="filters.kind === 'ISSUE' && (filters.supplier_id = ''); searchDocuments()"><option value="ALL">全部用途</option><option value="DELIVERY">送货单</option><option value="ISSUE">领料单</option></select></label>
          <label>状态<select v-model="filters.status" aria-label="筛选单据状态" :disabled="locked || dirty" @change="searchDocuments()"><option value="ALL">全部状态</option><option value="DRAFT">待核对</option><option value="CONFIRMED">已确认</option><option value="VOID">已作废</option></select></label>
          <button class="primary" :disabled="locked || dirty">查询</button><button type="button" :disabled="locked || dirty" @click="searchDocuments(true)">重置</button>
        </form>
        <RouterLink v-else :to="{ path: route.path, query: { factory: HANDOVER_FACTORY, tab: 'documents' } }">查看全部单据与筛选 →</RouterLink>
      </section>
      <div class="handover-layout">
        <aside class="card document-list">
          <div v-if="tab === 'documents' && canUpload" class="upload-box" @dragover.prevent @drop.prevent="dropped">
            <strong>{{ external ? '上传自己的原单' : '上传送货单 / 领料单' }}</strong>
            <p>支持拖入 Excel、Word、PDF 或照片<br />每份 ≤ 20 MB，PDF ≤ 20 页</p>
            <input ref="fileInput" type="file" multiple accept=".xls,.xlsx,.docx,.pdf,.png,.jpg,.jpeg,.webp" class="sr-only" @change="picked" />
            <div class="upload-actions">
              <button :disabled="locked || dirty" @click="fileInput?.click()">选择文件并识别</button>
              <a v-if="external && issuer?.kind === 'SUPPLIER'" class="template-download" :href="supplierTemplateUrl" download="供应商统一送货单模板.xlsx">下载统一模板</a>
            </div>
            <p v-if="external && issuer?.kind === 'SUPPLIER'" class="template-help">布料、辅料、线共用。填好后上传，核对并确认后打印带二维码的送货单。</p>
          </div>
          <div v-if="failedFiles.length" class="handover-message error"><p>{{ failedFiles.length }} 份文件未完成，原文件已保留。</p><button :disabled="locked" @click="upload([...failedFiles])">重试未完成文件</button></div>
          <div class="list-heading"><h2>单据列表 <span class="list-count">{{ total }}</span></h2><button :disabled="locked || dirty" @click="searchDocuments()">刷新</button></div>
          <small class="list-order">最近更新在前 · 已显示 {{ summaries.length }} 张</small>
          <p v-if="!summaries.length && !loading" class="list-empty">{{ hasFilters ? '没有符合条件的单据，请调整筛选或重置。' : pendingDeliveriesOnly ? '当前没有待入库的送货单。' : '暂无单据，上传原单或等待制单方提交。' }}</p>
          <button
            v-for="row in summaries"
            :key="row.id"
            class="document-item"
            :class="{ selected: selected?.id === row.id }"
            :aria-pressed="selected?.id === row.id"
            :disabled="locked || dirty"
            @click="open(row.id)"
          >
            <span class="document-title">
              <span class="document-number">{{ row.data.source_no || '原单号待补' }}</span>
              <span class="document-statuses">
                <span class="status-tag" :class="row.status.toLowerCase()">{{ statusLabels[row.status] }}</span>
                <span
                  v-if="!external && row.status === 'CONFIRMED' && row.data.kind === 'DELIVERY' && row.processing_status && (row.processing_status !== 'PENDING' || !row.receipt_rejection)"
                  class="status-tag"
                  :class="receiptProgress[row.processing_status].classes"
                >{{ receiptProgress[row.processing_status].label }}</span>
              </span>
            </span>
            <span class="document-party">{{ row.data.counterparty || '制单方待核对' }}</span>
            <HandoverRejectionSummary v-if="!external && row.receipt_rejection" :summary="row.receipt_rejection" />
            <small>{{ row.data.kind === 'DELIVERY' ? '送货单' : '领料单' }} · {{ row.line_count }} 项 <span>{{ row.data.document_date || '日期待核对' }}</span></small>
          </button>
          <button v-if="moreAvailable" :disabled="locked" @click="loadMore">加载更早单据</button>
        </aside>
        <section ref="documentPanel" class="card document-detail" :class="{ 'posting-detail': warehousePosting }">
          <div v-if="!selected" class="empty"><span class="empty-symbol" aria-hidden="true">{{ tab === 'scan' ? '▦' : '≡' }}</span><h2>{{ tab === 'scan' ? '等待扫描交接二维码' : '选择单据，查看原件与明细' }}</h2><p>{{ tab === 'scan' ? '使用上方扫码框，或从左侧选择单据。' : external ? '从左侧选择已有单据，也可上传原单后开始核对。' : '从左侧选择单据。供应商已确认的送货单可直接收料。' }}</p><div class="empty-steps"><span><b>01</b>{{ !external ? '打开交接单' : '上传或选择原单' }}</span><span><b>02</b>{{ !external ? '核对本次数量与仓位' : '核对数量与单位' }}</span><span><b>03</b>{{ !external ? '确认本次实物收发' : '确认并打印二维码' }}</span></div><small>{{ !external ? '未到货或未发出的物料不勾选，剩余数量保留到下次办理。' : '原件与核对明细一起保留；确认单据后，实物收发仍需仓库办理。' }}</small></div>
          <template v-else-if="draft">
            <div v-if="compactDocument" class="detail-heading supplier-document-heading">
              <div>
                <div class="supplier-document-title">
                  <h2>{{ selected.data.source_no || selected.file_name }}</h2>
                  <span class="status-tag" :class="selected.status.toLowerCase()">{{ statusLabels[selected.status] }}</span>
                  <span v-if="selected.status !== 'VOID'" class="supplier-document-progress">{{ progressLabels[selected.processing_status] }}</span>
                </div>
                <p class="supplier-document-meta">
                  <span>{{ selected.data.kind === 'DELIVERY' ? '送货单' : '领料单' }}</span>
                  <strong>{{ selected.data.counterparty || '制单方待补' }}</strong>
                  <span v-if="selected.data.document_date"><time :datetime="selected.data.document_date">{{ selected.data.document_date }}</time></span>
                  <span v-if="selected.data.production_no">生产单 {{ selected.data.production_no }}</span>
                  <span>{{ selected.data.lines.length }} 项物料</span>
                </p>
              </div>
              <div class="supplier-document-actions">
                <button type="button" class="receipt-secondary-action" @click="preview('source')">
                  <FileText :size="15" aria-hidden="true" />查看原件
                </button>
                <button
                  type="button"
                  class="receipt-secondary-action"
                  :aria-expanded="documentDetailsOpen"
                  :aria-controls="warehouseSupplierDocument ? 'handover-supplier-document-details' : 'handover-document-details'"
                  @click="documentDetailsOpen = !documentDetailsOpen"
                >
                  <ChevronDown :size="15" aria-hidden="true" />单据明细<span v-if="selected.warnings.length">（{{ selected.warnings.length }} 条提示）</span>
                </button>
                <button v-if="!warehouseSupplierDocument" type="button" class="receipt-secondary-action"
                  :aria-expanded="printPanelOpen" aria-controls="handover-print-panel" :disabled="!!printPreparing"
                  @click="printPanelOpen = !printPanelOpen">
                  <ChevronDown :size="15" aria-hidden="true" />二维码与打印
                </button>
              </div>
            </div>
            <div v-else class="detail-heading">
              <div>
                <p class="eyebrow">{{ statusLabels[selected.status] }} · {{ progressLabels[selected.processing_status] }}</p>
                <h2>{{ selected.data.source_no || selected.file_name }}</h2>
                <p>{{ selected.file_name }} · {{ selected.data.counterparty || '制单方待补' }}</p>
              </div>
              <button @click="preview('source')">查看原件</button>
            </div>
            <DeliveryReceiptEvidence v-if="!external && selected.data.kind === 'DELIVERY' && selected.status !== 'DRAFT'"
              :document="selected" :complete="deliveryComplete" :can-read-history="workspace?.can_read_purchase === true"
              :busy="locked" @refresh="open(selected.id, { preserveReceipt: true })" />
            <p v-if="!external && selected.data.kind === 'DELIVERY' && receiptReadError" class="review-warning error" role="alert">{{ receiptReadError }}</p>
            <div v-if="!external && selected.receipt_rejection" class="receipt-rejection-overview">
              <HandoverRejectionSummary :summary="selected.receipt_rejection" />
              <button type="button" class="receipt-secondary-action" @click="showReceiptObservations">查看收料差异</button>
            </div>
            <iframe v-if="sourceUrl && selected.file_name.toLowerCase().endsWith('.pdf')" :src="sourceUrl" title="单据原件" class="source-preview" />
            <img v-else-if="sourceUrl && /\.(png|jpe?g|webp)$/i.test(selected.file_name)" :src="sourceUrl" alt="单据原件" class="source-preview" />
            <a v-else-if="sourceUrl" :href="sourceUrl" :download="selected.file_name">下载原始文档核对</a>
             <section v-if="selected.status === 'DRAFT' && !warehouseSupplierDocument" class="draft-review" aria-label="确认前待补信息">
               <strong>{{ reviewIssues.length ? `确认前，还需填写或更正 ${reviewIssues.length} 处信息` : '资料已齐全，请对照原单核对后确认' }}</strong>
              <ul v-if="reviewIssues.length"><li v-for="issue in reviewIssues" :key="issue.label">{{ issue.label }}</li></ul>
               <p v-if="supplierPortal">请填齐必填项并核对原单。草稿仅本供应商可见，确认后仓库才可按单收货。</p>
               <p v-else>{{ external ? '不清楚的信息可留空，点击下方“保存，交仓库补全”。仓库可查看原件并继续补录。' : '可先保存待核对单据，补齐后再确认。保存和确认单据均不会直接入库。' }}</p>
            </section>
            <div
              v-show="!compactDocument || documentDetailsOpen"
              :id="warehouseSupplierDocument ? 'handover-supplier-document-details' : 'handover-document-details'"
              :class="compactDocument ? 'supplier-document-details' : 'document-review-fields'"
            >
              <p v-if="compactDocument" class="supplier-document-note">原始文件 {{ selected.file_name }}</p>
              <p v-if="warehouseSupplierDocument && selected.status === 'CONFIRMED'" class="supplier-document-note">
                原单有误请联系供应商更正重开。
              </p>
              <details v-if="selected.warnings.length" class="review-warning recognition-notes">
                <summary>原单识别提示 · {{ selected.warnings.length }} 项</summary>
                <p v-if="!warehouseSupplierDocument">识别提示供对照原件参考，不影响保存。确认打印前请核对数量和单位。</p>
                <ul><li v-for="text in selected.warnings" :key="text">{{ text }}</li></ul>
              </details>
              <fieldset class="fields document-fields" :class="{ compact: compactSupplierForm }" :disabled="!draftEditable"><label>单据用途<select v-model="draft.kind" :disabled="external || Boolean(selected.issuer_id)"><option value="DELIVERY">送货单</option><option value="ISSUE">领料申请 / 发料依据</option></select></label><label>原单号<input v-model="draft.source_no" maxlength="128" aria-label="原单号" :aria-invalid="selected.status === 'DRAFT' && invalidFields.has('原单号')" /></label><label>单据日期<input v-model="draft.document_date" type="date" aria-label="单据日期" :aria-invalid="selected.status === 'DRAFT' && invalidFields.has('单据日期')" /></label><label v-if="!external && !selected.issuer_id && draft.kind==='DELIVERY'">供应商基础资料<select v-model="draft.supplier_id" @change="chooseSupplier" aria-label="制单供应商" :aria-invalid="selected.status === 'DRAFT' && invalidFields.has('制单供应商')"><option value="">请选择已启用供应商</option><option v-for="party in activeSuppliers" :key="party.id" :value="party.id">{{ party.code }} · {{ party.name }}</option></select></label><label>供应商 / 领用方<input v-model="draft.counterparty" :list="external || draft.kind === 'DELIVERY' ? undefined : choiceId" :readonly="external || Boolean(selected.issuer_id) || draft.kind==='DELIVERY'" maxlength="255" aria-label="制单方" :aria-invalid="selected.status === 'DRAFT' && invalidFields.has('制单方')" /></label><label v-if="draft.kind === 'DELIVERY'" class="optional-field">采购订单号（行未注明时用）<input v-model="draft.purchase_order_no" maxlength="128" aria-label="整单采购订单号" /></label><label class="optional-field">合同号<input v-model="draft.contract_no" maxlength="128" /></label><label class="optional-field">放产 / 生产单号<input v-model="draft.production_no" maxlength="128" /></label><label class="optional-field">货号<input v-model="draft.product_no" maxlength="128" /></label><label class="optional-field">说明<input v-model="draft.note" maxlength="1000" /></label></fieldset>
              <div class="line-heading"><h3 id="handover-lines-title">物料明细</h3><div class="actions"><button v-if="external" :aria-expanded="showOptional" @click="showOptional = !showOptional">{{ showOptional ? '收起选填信息' : '展开选填信息' }}</button><button v-if="selected.status === 'DRAFT' && canPrepare" :disabled="!draftEditable || draft.lines.length >= 200" @click="addLine">添加明细</button></div></div>
               <p v-if="supplierPortal && selected.status === 'DRAFT'" class="line-help">每行须填物料编码、名称、数量、单位和分类。规格、缸号和价格等按原单选填。</p>
               <p v-else-if="external && selected.status === 'DRAFT'" class="line-help">按原单核对名称、数量和单位。物料编码不清楚可留空，由仓库补全；规格、缸号和价格等可展开选填。</p>
              <p v-if="selected.status === 'DRAFT'" class="line-help">分类按单位默认建议，可手动修改；无法判断时请自行选择。</p>
              <p v-if="!external && selected.status === 'DRAFT' && draft.kind === 'DELIVERY' && workspace?.can_operate" class="line-help">确认单据后，在「本次实际收料入库」选择仓库和仓位。同一条物料可分到多个仓位。</p>
              <div class="table-scroll lines-scroll" role="region" aria-labelledby="handover-lines-title" tabindex="0"><table class="lines" :class="{ compact: compactSupplierForm }"><thead><tr><th>物料编码 / 名称</th><th>规格 / 颜色</th><th>单据数量 / 单位</th><th>类别</th><th>单价依据（选填）</th><th>缸号 / 卷号</th><th>关联 / 说明</th><th>进度 / 操作</th></tr></thead><tbody><tr v-for="(line, index) in draft.lines" :key="line.id"><td data-label="物料编码 / 名称"><input v-model="line.item_code" :list="external ? undefined : choiceId + '-materials'" @change="suggestMaterial(line)" :disabled="!draftEditable" :aria-label="`第${index+1}行物料编码`" :aria-invalid="selected.status === 'DRAFT' && invalidFields.has(`第${index+1}行物料编码`)" placeholder="物料编码" /><input v-model="line.item_name" :disabled="!draftEditable" :aria-label="`第${index+1}行物料名称`" :aria-invalid="selected.status === 'DRAFT' && invalidFields.has(`第${index+1}行物料名称`)" placeholder="物料名称" /><small class="line-source">{{ line.source_line || `补录第 ${index + 1} 行` }}</small></td><td data-label="规格 / 颜色"><input v-model="line.specification" :disabled="!draftEditable" placeholder="规格" /><input v-model="line.color" :disabled="!draftEditable" placeholder="颜色" /></td><td data-label="单据数量 / 单位"><input v-model="line.quantity" inputmode="decimal" :disabled="!draftEditable" :aria-label="`第${index+1}行单据数量`" :aria-invalid="selected.status === 'DRAFT' && invalidFields.has(`第${index+1}行单据数量`)" /><input :value="line.unit" @input="unitChanged(line, $event)" :disabled="!draftEditable" :aria-label="`第${index+1}行单位`" :aria-invalid="selected.status === 'DRAFT' && invalidFields.has(`第${index+1}行单位`)" placeholder="单位" /></td><td data-label="类别"><select v-model="line.material_category" @change="manualCategories.add(line.id)" :aria-label="`第${index+1}行物料分类`" :aria-invalid="selected.status === 'DRAFT' && invalidFields.has(`第${index+1}行物料分类`)" :disabled="!draftEditable"><option value="">待分类</option><option value="FABRIC">布料</option><option value="ACCESSORY">辅料</option><option value="THREAD">线</option></select></td><td data-label="单价依据（选填）"><input v-model="line.unit_price" inputmode="decimal" :disabled="!draftEditable" :aria-label="`第${index+1}行参考单价`" :aria-invalid="selected.status === 'DRAFT' && invalidFields.has(`第${index+1}行参考单价`)" placeholder="单价，空白为未记录" /><small class="price-unit-hint" v-if="linePriceUnit(line)">{{ line.price_unit && line.price_unit !== line.unit ? '原单按' : '单价按' }}{{ linePriceUnit(line) }}计价</small><small v-else-if="line.unit_price" class="price-unit-hint">计价单位未注明</small><select :value="lineCurrency(line)" @change="currencyChanged(line, $event)" :aria-label="`第${index+1}行币种`" :disabled="!draftEditable"><option v-if="selected.status !== 'DRAFT' || draft.kind !== 'DELIVERY'" value="">币种未注明</option><option value="CNY">CNY 人民币</option><option value="HKD">HKD 港币</option><option value="USD">USD 美元</option><option value="EUR">EUR 欧元</option></select><input v-model="line.price_note" :disabled="!draftEditable" placeholder="报价 / 含税口径等原单依据" /></td><td data-label="缸号 / 卷号"><input v-model="line.lot" :disabled="!draftEditable" placeholder="缸号" /><input v-model="line.roll_no" :disabled="!draftEditable" placeholder="卷号" /><small v-if="line.roll_quantities">逐卷：{{ line.roll_quantities }}</small></td><td data-label="关联 / 说明"><input v-model="line.production_no" :disabled="!draftEditable" placeholder="放产 / 生产单号" :aria-label="`第${index+1}行生产单号`" /><input v-model="line.note" :disabled="!draftEditable" placeholder="说明" />
                <details v-if="draft.kind === 'DELIVERY'" class="line-purchase-references">
                  <summary>原单采购信息<span v-if="line.purchase_order_no || line.ordered_quantity"> · {{ line.purchase_order_no }} {{ line.ordered_quantity ? `${line.ordered_quantity} ${line.unit}` : '' }}</span></summary>
                  <fieldset :disabled="!draftEditable">
                    <label v-if="!external">采购明细 ID<input v-model="line.purchase_detail_id" maxlength="128" :aria-label="`第${index+1}行采购明细 ID`" /></label>
                    <label>采购订单号<input v-model="line.purchase_order_no" maxlength="128" :aria-label="`第${index+1}行采购订单号`" /></label>
                    <label>合同号<input v-model="line.contract_no" maxlength="128" :aria-label="`第${index+1}行合同号`" /></label>
                    <label>计划跟踪号<input v-model="line.plan_no" maxlength="255" :aria-label="`第${index+1}行计划跟踪号`" /></label>
                    <label>货号<input v-model="line.product_no" maxlength="128" :aria-label="`第${index+1}行货号`" /></label>
                    <label>原下单量<input v-model="line.ordered_quantity" inputmode="decimal" maxlength="32" placeholder="按本行单位" :aria-label="`第${index+1}行原下单量`" :aria-invalid="selected.status === 'DRAFT' && invalidFields.has(`第${index+1}行原下单量`)" /></label>
                  </fieldset>
                </details>
              </td><td data-label="进度 / 操作"><template v-if="selected.status === 'CONFIRMED'"><p>已{{ selected.data.kind === 'DELIVERY' ? '收' : '发' }} {{ selected.progress[line.id]?.processed }} {{ line.unit }}</p><small>未完成 {{ selected.progress[line.id]?.remaining }} {{ line.unit }}</small></template><button v-else-if="selected.status === 'DRAFT' && canPrepare" :disabled="!draftEditable" @click="draft.lines.splice(index, 1)">移除此行</button></td></tr></tbody></table></div>
            </div>
             <footer v-if="selected.status === 'DRAFT' && !warehouseSupplierDocument" class="actions document-confirmation">
               <button :class="{ primary: external && !supplierPortal && reviewIssues.length > 0 }" :disabled="!draftEditable || ((!external || supplierPortal) && !dirty)" @click="save">{{ supplierPortal ? '保存草稿' : external ? '保存，交仓库补全' : '保存核对内容' }}</button>
               <label v-if="!supplierPortal">原单二维码位置<select v-model="printCorner" :disabled="locked" aria-label="原单二维码位置"><option value="right">右上角</option><option value="left">左上角</option></select></label>
               <button class="primary" :disabled="!draftEditable || reviewIssues.length > 0" aria-describedby="confirmation-help" @click="confirm">{{ supplierPortal ? '确认送货单' : '确认并打印原单' }}</button>
               <p v-if="supplierPortal" id="confirmation-help" class="confirmation-help">{{ reviewIssues.length ? '请更正上面列出的问题后再确认。' : '确认后单据锁定并生成交接二维码，之后可选择打印方式。' }}</p>
               <p v-else id="confirmation-help" class="confirmation-help">{{ reviewIssues.length ? '上方已列出待补项。可先保存，补齐后再确认打印。' : '点击“确认并打印原单”表示已对照原件核对明细、数量和单位；确认后明细将锁定。' }}</p>
            </footer>
             <section v-if="selected.status === 'CONFIRMED' && !warehouseSupplierDocument"
              v-show="!compactDocument || printPanelOpen" id="handover-print-panel" class="code-card" @keydown.esc="printPreparing && cancelPrint()">
              <div>
                <h3 ref="codeHeading" tabindex="-1">交接二维码</h3>
                <p>原单纸面保留供应商信息与物料表，二维码放在新增顶部空白区域，不盖住原内容。可重复打印、分批使用；每次扫码仍需核对本次实物。</p>
                <code>{{ selected.code }}</code>
                <div class="actions code-actions">
                   <button type="button" :disabled="locked" @click="preview('qr')">显示二维码</button>
                  <label>原单二维码位置<select v-model="printCorner" :disabled="locked" aria-label="原单二维码位置"><option value="right">右上角</option><option value="left">左上角</option></select></label>
                  <button ref="printTrigger" class="code-print" type="button" :disabled="printButtonsLocked" @click="startPrint('original')">原单加码打印</button>
                  <button ref="summaryPrintTrigger" class="code-print" type="button" :disabled="printButtonsLocked" @click="startPrint('summary')">打印统一明细（备用）</button>
                  <button v-if="printUrl" type="button" class="print-download" :disabled="printButtonsLocked" @click="downloadPrepared">下载加码原单 PDF</button>
                   <button v-if="qrUrl" type="button" class="print-download" :disabled="locked" @click="downloadQr">下载二维码</button>
                  <button v-if="printPreparing" type="button" @click="cancelPrint">取消准备</button>
                </div>
                <p v-if="printPreparing" class="print-preparing" role="status">{{ printPreparing === 'original' ? '正在准备加码原单…' : '正在准备统一明细…' }}</p>
              </div>
              <img v-if="qrUrl" :src="qrUrl" alt="交接二维码" class="qr-image" />
            </section>
            <section v-if="selected.status === 'CONFIRMED' && !external && workspace?.can_operate && !deliveryComplete && postingLines.length" class="posting-card" :class="{ 'receipt-card': selected.data.kind === 'DELIVERY' }">
              <template v-if="selected.data.kind === 'DELIVERY'">
                <div class="receipt-toolbar">
                  <div>
                    <h3>本次实际收料入库</h3>
                    <p>勾选到货物料，选择仓位，核对净入库量。破损、拒收请填「实点与差异」。</p>
                  </div>
                  <div class="receipt-toolbar-controls">
                    <label class="receipt-date">实际日期<input v-model="businessDate" type="date" :disabled="locked" /></label>
                    <button
                      type="button"
                      class="receipt-secondary-action"
                      aria-label="刷新采购与库存进度"
                      title="刷新采购与库存进度"
                      :disabled="locked"
                      @click="open(selected.id, { preserveReceipt: true })"
                    >
                      <RefreshCw :size="15" aria-hidden="true" />刷新进度
                    </button>
                  </div>
                </div>
                <p v-if="purchaseLoading" role="status">正在读取采购待收明细与最新实收进度…</p>
                <p v-if="purchaseError" class="review-warning error" role="alert">{{ purchaseError }}</p>
                <p v-if="workspace.can_read_purchase === false" class="review-warning">本账号没有采购来源查询权限；有采购来源的送货单需要取得布料仓查询及收料权限后关联办理。</p>
              </template>
              <template v-else>
                <div class="line-heading"><h3>本次实际发料出库</h3><label>实际日期<input v-model="businessDate" type="date" :disabled="locked" /></label></div>
                <label>出库去向<select v-model="outboundDestination" :disabled="locked"><option value="">本厂领用</option><option value="INDONESIA">发印尼（印尼专员领走打包）</option></select></label>
                <p>勾选本次发料明细，按原单位填写实际发出量。同一行可分批发料。</p>
              </template>
              <fieldset :disabled="locked || !!receiptReadError">
                <div
                  v-for="(line, lineIndex) in postingLines"
                  :key="line.id"
                  class="posting-row"
                  :class="{ 'receipt-line': selected.data.kind === 'DELIVERY', 'receipt-line-selected': posting[line.id]!.selected }"
                >
                  <div v-if="selected.data.kind === 'DELIVERY' && receiptLineComplete(line.id)" role="status">
                    第 {{ lineIndex + 1 }} 行 · {{ line.item_name }} · {{ line.item_code }} 已收完 {{ receiptDisplayQuantity(line.quantity) }} {{ line.unit }}，不能重复入库。
                  </div>
                  <template v-else-if="selected.data.kind === 'DELIVERY'">
                    <div class="receipt-line-heading">
                      <label class="check-label receipt-material">
                        <input v-model="posting[line.id]!.selected" type="checkbox" />
                        <span><strong>{{ line.item_name }}</strong>
                          <small>{{ [line.item_code, lineReference(line)].filter(Boolean).join(' · ') }}</small>
                        </span>
                      </label>
                      <div class="receipt-line-summary">
                        <dl class="receipt-metrics">
                          <div><dt>送货单数量</dt><dd>{{ receiptDisplayQuantity(line.quantity) }} {{ line.unit }}</dd></div>
                          <div><dt>单据尚余</dt><dd>{{ receiptDisplayQuantity(selected.progress[line.id]?.remaining) }} {{ line.unit }}</dd></div>
                          <div class="receipt-metric-total"><dt>本次净入库合计</dt><dd>{{ receiptTotalLabel(line) }}</dd></div>
                        </dl>
                      </div>
                    </div>
                    <details v-if="selected.prior_receipts?.[line.id]?.items.length" open class="prior-receipts">
                      <summary>核对已有入库 · {{ selected.prior_receipts[line.id]!.items.length }} 笔</summary>
                      <ul>
                        <li v-for="old in selected.prior_receipts[line.id]!.items" :key="old.id">
                          <div>
                            <strong>{{ old.reference || '旧记录未填单号' }}</strong>
                            <span> · {{ old.date }} · {{ receiptDisplayQuantity(old.quantity) }} {{ line.unit }}</span>
                            <span v-if="old.exact_reference"> · 同单号</span>
                            <small v-if="old.order_no || old.production_no || old.contract_no">
                              {{ [old.order_no && `采购单 ${old.order_no}`, old.production_no && `生产单 ${old.production_no}`, old.contract_no && `合同 ${old.contract_no}`].filter(Boolean).join(' · ') }}
                            </small>
                            <small v-for="(part, index) in old.parts" :key="index">
                              {{ [part.location, part.lot && `缸 ${part.lot}`, part.roll_no && `卷 ${part.roll_no}`].filter(Boolean).join(' · ') }}
                            </small>
                            <small v-if="old.reason">{{ old.reason }}</small>
                          </div>
                          <button v-if="old.can_link" type="button" :aria-label="`关联旧入库 ${old.reference || old.date}`"
                            @click="receiptToLink = { lineId: line.id, receiptId: old.id }">关联这笔入库</button>
                          <div v-if="receiptToLink?.lineId === line.id && receiptToLink.receiptId === old.id" class="prior-receipt-confirm">
                            <p>确认是本单同一批货后，将原实收 {{ receiptDisplayQuantity(old.quantity) }} {{ line.unit }}计入送货单进度。库存只计原入库。</p>
                            <button type="button" @click="receiptToLink = null">取消</button>
                            <button type="button" class="primary" @click="confirmReceiptLink(line.id, old)">确认补关联</button>
                          </div>
                        </li>
                      </ul>
                      <label v-if="!selected.prior_receipts[line.id]!.items.some(item => item.blocks_posting)" class="check-label">
                        <input v-model="confirmedNewReceipts[line.id]" type="checkbox" />
                        <span>已核对以上记录，本次是新到货</span>
                      </label>
                    </details>
                    <div class="receipt-allocations">
                      <p v-if="posting[line.id]!.previousRemaining !== undefined" class="review-warning" role="status">
                        单据尚余由 {{ receiptDisplayQuantity(posting[line.id]!.previousRemaining) }} {{ line.unit }}更新为 {{ receiptDisplayQuantity(selected.progress[line.id]?.remaining) }} {{ line.unit }}。请核对本次净入库量。
                      </p>
                      <p v-if="postingTotal(posting[line.id]!.parts) !== 0n && !receiptWarehouses(line).length" class="review-warning" role="status">没有匹配物料分类的可用仓位，请先到基础资料启用仓位。</p>
                      <p v-if="receiptProgressIssue(line.id, posting[line.id]!)" class="review-warning error" role="alert">{{ receiptProgressIssue(line.id, posting[line.id]!) }}</p>
                      <p v-if="receiptDuplicateIssue(line, posting[line.id]!)" class="review-warning error" role="alert">{{ receiptDuplicateIssue(line, posting[line.id]!) }}</p>
                      <div v-for="(part, partIndex) in posting[line.id]!.parts" :key="part.key" class="receipt-allocation">
                        <div v-if="posting[line.id]!.parts.length > 1" class="receipt-allocation-heading">
                          <strong>入库仓位 {{ partIndex + 1 }}</strong>
                          <button type="button" :aria-label="`移除第${lineIndex + 1}项的第${partIndex + 1}个仓位`" @click="posting[line.id]!.parts.splice(partIndex, 1)">移除仓位</button>
                        </div>
                        <div class="receipt-allocation-fields">
                          <label>仓库
                            <select :value="receiptWarehouse(line, part)" :aria-label="`第${lineIndex + 1}项第${partIndex + 1}个入库仓库`" :disabled="!receiptWarehouses(line).length || (!!part.counts && calculatedNetText(part) === '0')" @change="changeReceiptWarehouse(part, $event)">
                              <option value="" disabled>请选择仓库</option>
                              <option v-for="warehouse in receiptWarehouses(line)" :key="warehouse" :value="warehouse">{{ warehouse }}</option>
                            </select>
                          </label>
                          <label>仓位
                            <WarehouseLocationPicker
                              v-if="receiptWarehouse(line, part)"
                              :key="receiptWarehouse(line, part)"
                              v-model="part.location_id"
                              :locations="receiptLocations(line, receiptWarehouse(line, part))"
                              :category="line.material_category"
                              :disabled="locked || (!!part.counts && calculatedNetText(part) === '0')"
                              :label="`第${lineIndex + 1}项第${partIndex + 1}个入库仓位`"
                              short-help
                            />
                            <input v-else disabled placeholder="请先选择仓库" />
                          </label>
                          <label v-if="!posting[line.id]!.showReceiptCounts || !part.counts" class="receipt-quantity">
                            本次净入库量
                            <input v-if="part.counts" :value="calculatedNetText(part)" readonly :aria-label="`第${lineIndex + 1}项第${partIndex + 1}个仓位净入库量`" />
                            <input v-else v-model="part.quantity" inputmode="decimal" maxlength="32" :aria-label="`第${lineIndex + 1}项第${partIndex + 1}个仓位净入库量`"
                              @input="delete part.suggestedQuantity" />
                          </label>
                          <label>本次缸号<input v-model="part.lot" maxlength="128" /></label>
                          <label>卷号<input v-model="part.roll_no" maxlength="128" /></label>
                        </div>
                        <div v-if="posting[line.id]!.showReceiptCounts && part.counts" class="receipt-allocation-fields receipt-count-fields">
                          <label v-for="field in receiptCountFields" :key="field.key">
                            {{ field.label }}
                            <input
                              v-model.trim="part.counts[field.key]"
                              inputmode="decimal"
                              maxlength="32"
                              :aria-label="`第${lineIndex + 1}项第${partIndex + 1}个仓位${field.label}`"
                              @input="delete part.suggestedQuantity"
                            />
                          </label>
                          <label class="receipt-quantity">
                            净入库量（自动）
                            <input :value="calculatedNetText(part)" readonly :aria-label="`第${lineIndex + 1}项第${partIndex + 1}个仓位净入库量`" />
                          </label>
                        </div>
                        <p v-if="part.counts && receiptQuantity(part.counts.counted_quantity) !== 0n && calculatedNetText(part) === '0'" class="receipt-count-note">本分项净入库为零，仅保存差异。</p>
                      </div>
                    </div>
                    <div class="receipt-tools">
                      <button
                        type="button"
                        class="receipt-secondary-action"
                        :aria-expanded="posting[line.id]!.showReceiptCounts"
                        :disabled="Number(selected.progress[line.id]?.remaining) <= 0"
                        @click="toggleReceiptCounts(posting[line.id]!)"
                      >
                        <ChevronDown :size="15" aria-hidden="true" />实点与差异
                      </button>
                      <button
                        type="button"
                        class="receipt-secondary-action"
                        :disabled="Number(selected.progress[line.id]?.remaining) <= 0 || posting[line.id]!.parts.length >= maxPostingParts"
                        @click="addReceiptPart(posting[line.id]!, line)"
                      >
                        <Plus :size="15" aria-hidden="true" />增加仓位
                      </button>
                      <FabricRollPaste v-if="line.material_category === 'FABRIC' && !line.roll_no.trim() && Number(selected.progress[line.id]?.remaining) > 0"
                        :key="`${receiptRollDraftId}:${line.id}`" :rows="receiptRollRows(posting[line.id]!)" :label="`第${lineIndex + 1}项`"
                        :unit="line.unit" :locations="receivingLocations" :max-rows="receiptRollLimit(line.id)" :request-id="receiptRollDraftId"
                        :next-key="allocatePostingPartKey" :disabled="locked" @update:rows="rows => setReceiptRolls(posting[line.id]!, rows)" />
                      <FabricReceiptPackaging v-if="line.material_category === 'FABRIC' && Number(selected.progress[line.id]?.remaining) > 0"
                        v-model="posting[line.id]!.packaging" :label="`第${lineIndex + 1}项`" :unit="line.unit"
                        :rows="packagingRows(line, posting[line.id]!)" :locations="receivingLocations" :disabled="locked"
                        @input="!posting[line.id]!.showReceiptCounts && toggleReceiptCounts(posting[line.id]!)" />
                    </div>
                    <div v-if="matchedPurchases[line.id]" class="matched-purchase">
                      <span>采购单 <strong>{{ matchedPurchases[line.id]!.order_no }}</strong></span>
                      <span>客户 <strong>{{ fabricCustomerLabel(matchedPurchases[line.id]!.customer_name) }}</strong></span>
                      <span>采购尚欠 <strong>{{ matchedPurchases[line.id]!.remaining }} {{ line.unit }}</strong></span>
                      <button type="button" class="receipt-secondary-action" :aria-expanded="!!posting[line.id]!.showPurchase"
                        @click="posting[line.id]!.showPurchase = !posting[line.id]!.showPurchase">
                        <ChevronDown :size="15" aria-hidden="true" />核对采购
                      </button>
                    </div>
                    <div v-if="!posting[line.id]!.procurementPending && postingTotal(posting[line.id]!.parts) !== 0n && purchaseSources?.lines[line.id]?.length" class="receipt-purchase-source" :class="{ 'receipt-summary-only': purchaseCollapsed(line) }">
                      <label v-show="!purchaseCollapsed(line)">对应采购待收明细
                        <select v-model="posting[line.id]!.purchase_source_id" :aria-label="`${line.id}采购待收明细`">
                          <option value="">请选择对应采购单</option>
                          <option v-for="source in purchaseSources.lines[line.id]" :key="source.id" :value="source.id" :disabled="!source.can_receive">{{ source.order_no }} · {{ source.production_no || source.plan_no || '生产单未注明' }}{{ source.ordered_quantity ? ` · 下单 ${source.ordered_quantity} ${source.unit}` : '' }}{{ source.ordered_quantity_matches ? '（下单量相符）' : '' }} · 客户 {{ fabricCustomerLabel(source.customer_name) }} · 尚欠 {{ source.remaining ?? '待核对' }} {{ source.unit }} · {{ source.id.slice(-8) }}{{ source.can_receive ? '' : '（须核对或授权）' }}</option>
                        </select>
                      </label>
                      <p v-if="Number(selected.progress[line.id]?.remaining) > 0" v-show="!purchaseCollapsed(line)" class="purchase-match-message" role="status">{{ purchaseMatchMessage(line) }}</p>
                      <HandoverPurchaseDetails v-if="Number(selected.progress[line.id]?.remaining) > 0 && purchaseReady && purchaseChoice(line)" :source="purchaseChoice(line)!" :line="line" :collapsed="purchaseCollapsed(line)" />
                    </div>
                    <p v-else-if="!posting[line.id]!.procurementPending && postingTotal(posting[line.id]!.parts) !== 0n && purchaseReady && workspace.can_read_purchase !== false" class="receipt-source-note">
                      <strong>{{ posting[line.id]!.purchaseChoiceNeedsReview ? '原关联采购明细已不可用' : '未匹配采购来源' }}</strong>
                      <span>可登记实收，采购待收保持原数量。请核对采购资料。</span>
                    </p>
                    <div v-if="postingTotal(posting[line.id]!.parts) !== 0n && purchaseReady && workspace.can_read_purchase !== false" v-show="!purchaseCollapsed(line)" class="receipt-purchase-source">
                      <label class="check-label"><input v-model="posting[line.id]!.procurementPending" type="checkbox" :aria-label="`${line.id}采购待核对`" />采购待核对</label>
                      <label v-if="posting[line.id]!.procurementPending">待核对原因
                        <input v-model="posting[line.id]!.procurementPendingReason" :aria-label="`${line.id}采购待核对原因`" maxlength="1000" placeholder="例如原件合同号与候选采购单不符" />
                      </label>
                    </div>
                    <p v-if="!matchedPurchases[line.id]" class="receipt-source-note">客户名称 · {{ fabricCustomerLabel(purchaseChoice(line)?.customer_name) }}<template v-if="!purchaseChoice(line)">（补关联采购后自动同步）</template></p>
                    <HandoverReceiptPrice v-if="receiptPrices[line.id]" :line="line" :pricing="receiptPrices[line.id]!"
                      :disabled="locked" @edit="posting[line.id]!.priceEdit = $event" />
                    <label v-if="purchaseOverage(line)">超收说明<input v-model="posting[line.id]!.difference_reason" :aria-label="`${line.id}超收说明`" maxlength="1000" /></label>
                  </template>
                  <template v-else>
                    <div class="issue-line">
                      <div class="issue-heading">
                        <label class="check-label">
                          <input v-model="posting[line.id]!.selected" type="checkbox" />
                          <span><strong>{{ line.item_name }}</strong> · {{ line.item_code }}
                            <small v-if="warehousePosting" class="issue-reference">{{ lineReference(line) }}</small>
                          </span>
                        </label>
                        <span class="issue-due">本单待发 <strong>{{ selected.progress[line.id]?.remaining }} {{ line.unit }}</strong></span>
                        <HandoverIssueRollDialog v-if="issueRollCandidates(line).length"
                          :key="selected.id + ':' + line.id" :line="line" :remaining="selected.progress[line.id]!.remaining"
                          :candidates="issueRollCandidates(line)" :picks="posting[line.id]!.issueRolls ?? []" :disabled="locked"
                          @apply="chooseIssueRolls(line.id, $event)" />
                      </div>
                      <div v-if="!posting[line.id]!.issueRolls?.length" class="issue-fields">
                        <label>实际出库批次
                          <select v-model="posting[line.id]!.batch_id">
                            <option value="">请选择批次与仓位</option>
                            <option v-for="batch in batches(line)" :key="batch.id" :value="batch.id">{{ batch.location }} · {{ batch.lot || '无缸号' }} / {{ batch.roll_no || '无卷号' }} · 可发 {{ batch.available_quantity }} {{ batch.unit }}</option>
                          </select>
                        </label>
                        <label>本次数量（{{ line.unit }}）<input v-model="posting[line.id]!.parts[0]!.quantity" inputmode="decimal" :aria-label="`本次${line.item_code}数量`" /></label>
                      </div>
                      <div v-else class="issue-picked">
                        <strong role="status">已选 {{ posting[line.id]!.issueRolls!.length }} 卷 · 本次发出 {{ quantityText(posting[line.id]!.issueRolls!.reduce((total, item) => total + (receiptQuantity(item.quantity) ?? 0n), 0n)) }} {{ line.unit }}</strong>
                        <button type="button" @click="chooseIssueRolls(line.id, [])">改用批次</button>
                      </div>
                      <p v-for="batch in selectedFabricBatches(line, posting[line.id]!)" :key="batch.id" class="issue-bundle">
                        <strong v-if="posting[line.id]!.issueRolls?.length">{{ issuePickLabel(posting[line.id]!, batch.id, line.unit) }} · </strong>
                        {{ [batch.location, batch.lot, batch.roll_no].filter(Boolean).join(' / ') }} · {{ remainingBundles(batch) }}
                      </p>
                    </div>
                  </template>
                </div>
              </fieldset>
              <footer class="posting-submit">
                <span>{{ selected.data.kind === 'DELIVERY' ? '按勾选物料的净入库量记账，同一批货只登记一次。' : '只办理已勾选明细，按本次实物数量记账。' }}</span>
                <button class="primary" :disabled="locked || (selected.data.kind === 'DELIVERY' && (!purchaseReady || !!receiptReadError || receiptProgressBlocked))" @click="post">确认本次实物收发</button>
              </footer>
            </section>
            <details v-if="!external && selected.receipt_observations?.length" :key="selected.id" ref="receiptObservationHistory"
              :open="Boolean(selected.receipt_rejection)" class="history receipt-observation-history">
              <summary>收料差异记录{{ selected.receipt_observations.some(entry => entry.lines.some(line => line.packaging)) ? '与原收货包装' : '' }} · {{ selected.receipt_observations.length }} 次</summary>
              <article v-for="entry in selected.receipt_observations" :key="entry.request_id">
                <strong>{{ entry.business_date }} · {{ entry.actor_name }}</strong>
                <div v-for="line in entry.lines" :key="line.line_id">
                  <p>{{ line.item_name }} · {{ line.item_code }}</p>
                  <div v-if="line.packaging" class="original-packaging">
                    <strong>原收货包装 · 每捆 {{ line.packaging.standard_quantity }} {{ line.unit }}</strong>
                    <p v-for="group in line.packaging.groups" :key="group.id">
                      缸号 {{ group.dye_lot }} · {{ group.location }} · 实点 {{ group.counted_quantity }} {{ line.unit }} · {{ group.whole_bundle_count }} 整捆<template v-if="group.tail_quantity"> · 1 尾捆 {{ group.tail_quantity }} {{ line.unit }}</template>
                    </p>
                    <p v-if="line.packaging.note">包装备注 {{ line.packaging.note }}</p>
                  </div>
                  <p v-if="line.delivered_quantity">本批送货 {{ line.delivered_quantity }} {{ line.unit }} · 短少 {{ line.shortage_quantity }} {{ line.unit }}</p>
                  <p v-for="(part, index) in line.parts" :key="index">
                    {{ [part.location, part.lot, part.roll_no].filter(Boolean).join(' / ') || '本次分项' }}
                    · 实点 {{ part.counted_quantity }} {{ line.unit }}
                    · 破损 {{ part.damaged_quantity }} · 拒收 {{ part.rejected_quantity }} · 其他不可用 {{ part.other_unusable_quantity }}
                    · 净入库 {{ part.accepted_quantity }} {{ line.unit }}
                    <span v-if="selected.movements.some(move => move.operation_id === part.operation_id && move.reversed)">· 入库已冲销</span>
                  </p>
                  <div v-if="line.full_rejection" class="receipt-rejection-followup">
                    <HandoverRejectionSummary :summary="{ rejected_quantity: line.full_rejection.rejected_quantity,
                      unit: line.unit, status: line.full_rejection.followup?.status ?? null }" />
                    <p v-if="line.full_rejection.followup" class="rejection-evidence">
                      {{ line.full_rejection.followup.reason }} · {{ line.full_rejection.followup.actor_name }}
                      · {{ line.full_rejection.followup.recorded_at.slice(0, 16).replace('T', ' ') }}
                    </p>
                    <template v-if="selected.status === 'CONFIRMED' && workspace?.can_operate">
                      <form v-if="rejectionDraft?.observationId === entry.request_id && rejectionDraft.lineId === line.line_id"
                        class="rejection-followup-form" @submit.prevent="saveRejectionFollowup">
                        <label>处理结果<select v-model="rejectionDraft.status" required :disabled="locked">
                          <option value="" disabled>请选择处理结果</option>
                          <option value="PENDING_REDELIVERY">待补送</option>
                          <option value="RESOLVED">差异已处理</option>
                        </select></label>
                        <label>处理原因<textarea v-model="rejectionDraft.reason" maxlength="1000" rows="2" required :disabled="locked" /></label>
                        <div class="prior-receipt-confirm">
                          <button type="button" :disabled="locked" @click="rejectionDraft = null">取消</button>
                          <button type="submit" class="rejection-save" :disabled="locked || !rejectionDraft.status || !rejectionDraft.reason.trim()">保存处理结果</button>
                        </div>
                      </form>
                      <button v-else type="button" class="receipt-secondary-action" :disabled="locked"
                        @click="editRejection(entry.request_id, line.line_id, line.full_rejection.followup?.status ?? null)">
                        {{ line.full_rejection.followup ? '修改处理结果' : '处理拒收' }}
                      </button>
                    </template>
                  </div>
                </div>
              </article>
            </details>
            <details v-if="selected.movements.length || selected.revoked_receipt_links?.length" class="history">
              <summary>本单实际收发记录 · {{ selected.movements.length }} 笔<span v-if="selected.revoked_receipt_links?.length"> · 撤回关联 {{ selected.revoked_receipt_links.length }} 笔</span></summary>
              <div v-for="(movement, index) in selected.movements" :key="movement.operation_id ?? index" class="receipt-history-entry">
                <p v-if="external" class="external-movement">
                  <span>{{ movement.business_date }}</span><span>{{ movementLines.get(movement.line_id)?.label ?? movement.line_id }}</span>
                  <span>{{ receiptDisplayQuantity(movement.quantity) }} {{ movementLines.get(movement.line_id)?.unit }}</span>
                  <span>{{ movement.reversed ? '已冲销' : selected.data.kind === 'DELIVERY' ? '已入库' : '已出库' }}</span>
                </p>
                <p v-else>
                  {{ movement.business_date }} · {{ movement.line_id }} · {{ receiptDisplayQuantity(movement.quantity) }}
                  · {{ movement.reversed ? '已冲销' : '已入库存流水' }}
                  <template v-if="movement.manual_reference !== undefined"> · 关联旧入库 {{ movement.manual_reference }}</template>
                  <template v-else> · {{ movement.operation_id }}</template>
                  <button v-if="movement.manual_reference !== undefined && movement.operation_id && workspace?.can_operate" type="button"
                    :disabled="locked" @click="receiptToUnlink = movement.operation_id; unlinkReason = ''">撤回关联</button>
                </p>
                <form v-if="receiptToUnlink === movement.operation_id && unlinkImpact" class="receipt-unlink-form" @submit.prevent="confirmReceiptUnlink">
                  <strong>{{ unlinkImpact.line.item_name }}</strong>
                  <p>已收 {{ unlinkImpact.progress.processed }} → {{ unlinkImpact.received }} {{ unlinkImpact.line.unit }} · 待收 {{ unlinkImpact.progress.remaining }} → {{ unlinkImpact.remaining }} {{ unlinkImpact.line.unit }}</p>
                  <label>撤回原因<input v-model="unlinkReason" maxlength="1000" required :disabled="locked" /></label>
                  <div class="prior-receipt-confirm">
                    <button type="button" :disabled="locked" @click="receiptToUnlink = ''">取消</button>
                    <button type="submit" class="receipt-unlink-button" :disabled="locked || !unlinkReason.trim()">确认撤回关联</button>
                  </div>
                </form>
              </div>
              <p v-for="item in selected.revoked_receipt_links" :key="item.link_id" class="receipt-history-entry">
                已撤回关联 · {{ item.reference }} · {{ receiptDisplayQuantity(item.quantity) }} · {{ item.revoked_by }}
                · {{ item.revoked_at.slice(0, 16).replace('T', ' ') }} · {{ item.reason }}
              </p>
            </details>
            <details v-if="selected.raw_text" class="history"><summary>查看识别原文与字段出处</summary><pre>{{ selected.raw_text }}</pre><pre>{{ JSON.stringify(selected.evidence, null, 2) }}</pre></details>
             <div v-if="selected.status !== 'VOID' && canPrepare" class="actions"><button :disabled="locked || selected.movements.length > 0" @click="showVoid = !showVoid">作废未执行单据</button><form v-if="showVoid" @submit.prevent="voidDocument"><p v-if="supplierPortal && selected.status === 'CONFIRMED'">作废后旧二维码失效。请上传正确的原单，重新确认和打印。</p><label>作废原因<input v-model="voidReason" required maxlength="1000" /></label><button :disabled="locked || !voidReason.trim()">确认作废</button></form></div>
          </template>
        </section>
      </div>
    </template>
  </main>
</template>

<style scoped>
.handover-receipt-result { display: flex; flex-wrap: wrap; gap: 8px 16px; margin-top: 6px; }
.handover-receipt-result a { color: var(--primary); text-decoration: underline; }
.handover{min-height:100vh;background:#f4f6f5;color:#233a35;padding:28px;font:14px/1.6 sans-serif}.handover-header,.detail-heading,.list-heading,.line-heading{display:flex;align-items:center;justify-content:space-between;gap:20px}.handover-header{margin-bottom:22px}h1{font-size:28px;font-weight:650}h2{font-size:19px;font-weight:650}h3{font-size:16px;font-weight:650}.eyebrow{font-size:12px;letter-spacing:1.5px;color:#467468}p,small{color:#667a73}small{display:block;font-size:12px}a{color:#0e7867}button{border:1px solid #cadbd5;border-radius:7px;background:white;padding:8px 14px;color:#264d42;cursor:pointer;white-space:nowrap}button:disabled{opacity:.45;cursor:not-allowed}.primary,.handover-tabs .active{background:#126d5b;color:white;border-color:#126d5b}.handover-tabs,.actions{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:16px 0}.handover-layout{display:grid;grid-template-columns:280px minmax(0,1fr);gap:18px}.card{background:white;border:1px solid #dce5e1;border-radius:12px;padding:20px;min-width:0}.document-list{align-self:start}.upload-box{border:1px dashed #84b4a2;border-radius:9px;padding:22px 14px;text-align:center;background:#f4faf7;margin-bottom:22px}.upload-box p{margin:8px 0 14px}.document-item{display:flex;flex-direction:column;text-align:left;width:100%;margin:9px 0;padding:12px;white-space:normal}.document-item.selected{border-color:#278772;background:#f0faf5}.document-item span{font-weight:600}.fields{display:grid;grid-template-columns:repeat(4,minmax(140px,1fr));gap:16px;border:0;padding:0;margin:20px 0}label{display:flex;flex-direction:column;gap:5px;color:#53665e}input,select{border:1px solid #cfdbd6;border-radius:6px;background:#fff;padding:8px;min-width:0;font:inherit;color:#233a35;max-width:100%}input:focus,select:focus{outline:2px solid #a6d4c3}input:disabled,select:disabled{background:#f8faf9;color:#566a60}.table-scroll{overflow:auto}table{border-collapse:collapse;width:100%;text-align:left}th{padding:11px;background:#f4f8f5;font-size:12px;white-space:nowrap}td{padding:11px;border-bottom:1px solid #e8eee9;vertical-align:top}.lines input{display:block;width:155px;margin:5px 0}.lines td:nth-child(3) input{width:105px}.review-warning,.handover-message{padding:13px 16px;border-radius:8px;background:#f1f5f3;margin:14px 0}.review-warning,.warning{background:#fff7e8;color:#835f24}.review-warning li{margin:5px 0}.review-warning ul{padding-left:20px}.error{background:#fff0ec;color:#a2392d}.success{background:#eaf7ee;color:#287050}.source-preview{display:block;max-width:100%;width:100%;max-height:580px;border:1px solid #e5e9e6;border-radius:8px;margin:14px 0}iframe.source-preview{height:520px}.code-card{display:flex;align-items:center;justify-content:space-between;padding:20px;background:#f4faf6;margin:20px 0;border-radius:10px;gap:20px}.code-card code{display:block;overflow-wrap:anywhere;font-size:12px}.qr-image{width:160px;height:160px}.posting-card{border-top:1px solid #dce6df;padding-top:20px}.posting-card>p{margin:10px 0}.posting-card fieldset{border:0;padding:0}.posting-row{display:flex;align-items:start;gap:16px;flex-wrap:wrap;padding:16px 0;border-top:1px solid #e8eee9}.posting-row label:first-child{flex:1;min-width:200px}.posting-row input{max-width:160px}.posting-row select{max-width:400px}.check-label{flex-direction:row;align-items:center}.check-label input{width:auto}.history{padding:12px 0;border-top:1px solid #e6eee8}.history pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:320px;overflow:auto;padding:14px;background:#f6f8f6;font-size:12px}.empty{padding:90px 20px;text-align:center}.scan-card{margin-bottom:18px}.scan-card form{display:flex;align-items:end;gap:16px}.scan-card label{flex:1}.link-result{padding:16px;background:#ecf8f0}.link-result input{width:100%}.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0)}@media(max-width:1100px){.fields{grid-template-columns:repeat(2,minmax(120px,1fr))}.handover-layout{grid-template-columns:240px minmax(0,1fr)}}@media(max-width:720px){.handover{padding:14px}.handover-layout{grid-template-columns:1fr}.handover-header{align-items:start}.handover-header a{font-size:12px}h1{font-size:22px}.document-list{max-height:430px;overflow:auto}.fields{grid-template-columns:1fr 1fr}.card{padding:15px}.code-card{flex-direction:column;align-items:start}.scan-card form{flex-direction:column;align-items:stretch}.posting-row{flex-direction:column}.posting-row label{width:100%}.posting-row input,.posting-row select{max-width:100%}}@media print{.handover{background:white;padding:0}.handover-header,.handover-tabs,.document-list,.scan-card,.handover-message,.actions,.posting-card,.history,.review-warning,.source-preview{display:none!important}.handover-layout{display:block}.document-detail{border:0;padding:0}.detail-heading button,.line-heading button{display:none}.fields{grid-template-columns:repeat(4,1fr)}input,select{border:0;padding:0;appearance:none}th,td{padding:5px}.lines input{width:auto}.qr-image{width:190px;height:190px}.code-card{break-inside:avoid;background:white}.lines{font-size:10px}.lines th:last-child,.lines td:last-child{display:none}}
</style>
<style scoped>
.handover{background:#f1f5f9;color:#0f172a;padding:20px;line-height:1.5}
.handover-header{justify-content:flex-start;gap:18px;margin-bottom:18px}
.handover-header h1{font-size:24px;line-height:1.4}
.handover-header p{margin:2px 0;font-size:13px;color:#64748b}
.handover-header .eyebrow{color:#0f766e;font-size:12px;letter-spacing:.5px}
.handover-back{display:inline-flex;align-items:center;gap:8px;flex-shrink:0;border:1px solid #cbd5e1;background:white;border-radius:8px;padding:10px 14px;color:#334155;text-decoration:none}
.handover-back:hover{border-color:#0f766e;color:#0f766e}
.scope-badge{margin-left:auto;border:1px solid #99f6e4;border-radius:20px;background:#f0fdfa;padding:6px 12px;color:#0f766e;font-size:12px;max-width:30%;overflow-wrap:anywhere}
.handover-tabs{gap:8px;margin:0 0 16px;padding:9px 12px;background:white;border:1px solid #e2e8f0;border-radius:10px}
.handover-tabs button{border-color:transparent;padding:9px 16px}
.handover-tabs button:not(.active):hover{background:#f1f5f9}
.primary,.handover-tabs .active{background:#0f766e;border-color:#0f766e}
.card{border-color:#e2e8f0;box-shadow:0 1px 2px #0f172a04}
.handover-layout{grid-template-columns:320px minmax(0,1fr);gap:16px}
.document-list{padding:16px}
.document-detail{min-height:390px;scroll-margin-top:12px}
.document-tools{margin-bottom:16px;padding:16px 18px}
.scope-note{display:flex;gap:12px;align-items:baseline;flex-wrap:wrap;margin-bottom:12px}
.scope-note strong{font-size:15px}
.scope-note span{font-size:12px;color:#64748b}
.document-filters{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.document-filters label{flex-direction:row;align-items:center;gap:8px;white-space:nowrap;font-size:12px;color:#475569}
.document-filters .document-search{flex:1;min-width:240px}
.document-search input{width:100%;background:#f8fafc}
.document-filters select{max-width:230px}
.document-filters input,.document-filters select{font-size:13px;padding:8px 10px;border-color:#e2e8f0;border-radius:7px}
.document-filters button{padding:8px 13px;font-size:13px}
.upload-box{padding:16px 12px;margin-bottom:18px;background:#f0fdfa;border-color:#99d5ce}
.upload-box p{font-size:12px;color:#64748b;margin:7px 0 12px}
.upload-box button{color:#0f766e;border-color:#99d5ce;font-weight:600}
.upload-actions{display:flex;align-items:center;justify-content:center;flex-wrap:wrap;gap:8px}
.upload-actions button,.template-download{font-size:12px;padding:8px 9px;min-height:36px}
.template-download{display:inline-flex;align-items:center;justify-content:center;border:1px solid #99d5ce;border-radius:8px;background:white;color:#0f766e;font-weight:600;text-decoration:none}
.template-download:hover{background:#e6f4f1;border-color:#0f766e}
.template-download:focus-visible{outline:2px solid #0f766e;outline-offset:3px}
.upload-box .template-help{margin:10px 0 0;line-height:1.6}
.list-heading{gap:10px}
.list-heading h2{font-size:16px}
.list-heading button{font-size:12px;padding:5px 10px}
.list-count{font-size:12px;font-weight:500;border-radius:5px;background:#f1f5f9;color:#64748b;padding:2px 6px;margin-left:4px}
.list-order{margin:7px 0 10px;color:#94a3b8}
.list-empty{padding:24px 8px;text-align:center;font-size:13px}
.document-item{gap:7px;margin:10px 0;padding:13px;border-color:#e2e8f0;color:#334155}
.document-item:hover{border-color:#5bb8ab}
.document-item.selected{background:#f0fdfa;border-color:#0f766e;box-shadow:inset 3px 0 #0f766e}
.document-title{display:flex;align-items:start;justify-content:space-between;gap:8px;width:100%;overflow-wrap:anywhere;color:#0f172a}
.document-number{min-width:0}
.document-statuses{display:flex;flex:none;flex-direction:column;min-inline-size:56px;gap:3px;text-align:center;white-space:nowrap}
.document-item .document-party{font-size:13px;font-weight:400;color:#475569}
.document-item small{display:flex;justify-content:space-between;gap:10px;width:100%;font-size:12px;color:#64748b}
.document-item small span{font-weight:400}
.document-item .status-tag{font-size:11px;font-weight:500;white-space:nowrap;border-radius:4px;padding:2px 6px;flex-shrink:0}
.status-tag.draft{background:#fff7ed;color:#b45309}
.status-tag.confirmed{background:#ccfbf1;color:#0f766e}
.status-tag.void{background:#f1f5f9;color:#64748b}
.empty{padding:36px 14px;max-width:680px;margin:0 auto}
.empty-symbol{display:flex;align-items:center;justify-content:center;width:54px;height:54px;margin:0 auto 18px;border-radius:14px;background:#f0fdfa;color:#0f766e;font-size:32px}
.empty h2{font-size:19px}
.empty p{margin:10px 0;color:#64748b}
.empty-steps{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin:26px 0 20px;text-align:left}
.empty-steps span{padding:15px 12px;border:1px solid #e2e8f0;border-radius:9px;font-size:13px;background:#f8fafc}
.empty-steps b{display:block;font-size:12px;color:#0f766e;margin-bottom:8px}
.empty small{color:#94a3b8}
.scan-card{padding:18px 20px;border-color:#99d5ce;background:linear-gradient(110deg,#f0fdfa,white 65%)}
.scan-heading{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:15px}
.scan-heading h2{font-size:17px}
.scan-heading span{font-size:12px;color:#0f766e}
.scan-card label{font-size:12px;color:#64748b}
.scan-card input{font-size:16px;padding:12px;background:white}
.scan-card button{padding:13px 20px}
.scan-card p{font-size:12px;margin-top:10px;color:#64748b}
@media screen {
  .document-list{padding:20px}
  .detail-heading{align-items:flex-start}
  .detail-heading>div{min-width:0;overflow-wrap:anywhere}
  .detail-heading>button{flex-shrink:0}
  .document-fields{grid-template-columns:repeat(4,minmax(0,1fr));align-items:start}
  .document-fields label{min-width:0;gap:6px;font-size:13px}
  .document-fields input,.document-fields select{width:100%;height:38px;box-sizing:border-box;font-size:14px}
  .lines-scroll{margin-top:12px;border:1px solid #e2e8f0;border-radius:8px}
  .lines-scroll:focus-visible{outline:2px solid #99d5ce;outline-offset:2px}
  .lines{table-layout:fixed;min-width:1160px}
  .lines th,.lines td{padding:12px;vertical-align:top}
  .lines th:nth-child(1){width:20%}
  .lines th:nth-child(2),.lines th:nth-child(6){width:12%}
  .lines th:nth-child(3),.lines th:nth-child(8){width:10%}
  .lines th:nth-child(4){width:8%}
  .lines th:nth-child(5),.lines th:nth-child(7){width:14%}
  .lines input,.lines select{display:block;width:100%;height:38px;box-sizing:border-box;margin:0;font-size:13px}
  .lines td:nth-child(3) input{width:100%}
  .lines td>*+*{margin-top:8px}
  .lines .line-source{font-size:11px;color:#94a3b8;overflow-wrap:anywhere}
  .lines button,.detail-heading>button,.line-heading>button,.document-confirmation button{min-height:38px;font-size:13px}
  .document-confirmation{align-items:flex-end;gap:12px}
  .draft-review{margin:16px 0;padding:14px 16px;border:1px solid #cbd5e1;border-radius:8px;background:#f8fafc;font-size:13px}
  .draft-review strong{color:#334155}.draft-review ul{margin:8px 0;max-height:180px;overflow:auto;padding-left:20px;color:#9a3412}
  .draft-review p,.recognition-notes p,.line-help,.confirmation-help{font-size:13px;line-height:1.6;color:#64748b}
  .recognition-notes{background:#f8fafc;color:#64748b}.recognition-notes summary{cursor:pointer}
  .document-detail [aria-invalid="true"]{border-color:#f59e0b;background:#fffbeb}
  .document-fields.compact .optional-field,.lines.compact :is(th,td):nth-child(2),.lines.compact :is(th,td):nth-child(5),.lines.compact :is(th,td):nth-child(6),.lines.compact :is(th,td):nth-child(7){display:none}
  .lines.compact{min-width:600px}.lines.compact th:nth-child(1){width:35%}.lines.compact th:nth-child(3){width:25%}.lines.compact th:nth-child(4){width:20%}.lines.compact th:nth-child(8){width:20%}
  .confirmation-help{flex-basis:100%;margin:0}
}
@media(max-width:1100px){.handover-layout{grid-template-columns:290px minmax(0,1fr)}.document-filters .document-search{flex-basis:100%}.document-filters select{max-width:220px}}
@media screen and (max-width:1100px){.document-fields{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media screen and (max-width:720px){.document-list{padding:15px}.document-confirmation .check-label{flex-basis:100%}}
@media screen and (max-width:480px){.document-fields{grid-template-columns:1fr}.detail-heading{flex-wrap:wrap;gap:12px}}
@media(max-width:720px){.handover{padding:12px}.handover-header{flex-wrap:wrap;gap:12px}.handover-header h1{font-size:21px}.scope-badge{margin-left:0;max-width:100%}.handover-back{padding:8px 10px}.handover-layout{grid-template-columns:1fr}.document-filters{gap:12px}.document-filters label{flex:1}.document-filters select{flex:1;max-width:100%;width:100px}.document-list{max-height:430px}.empty-steps{grid-template-columns:1fr;gap:8px}.empty-steps span{display:flex;align-items:center;gap:12px;padding:12px}.empty-steps b{margin:0}.scan-heading{align-items:start;flex-direction:column}.document-detail{min-height:320px}}
@media print{.document-tools,.scope-badge{display:none!important}.handover{padding:0;background:white}.handover-layout{display:block}.document-detail{min-height:0}}
</style>
<style scoped>
@page material-handover {
  size: A4 landscape;
  margin: 12mm;
  @bottom-right {
    content: "第 " counter(page) " / " counter(pages) " 页";
    color: #364640;
    font: 9pt "Microsoft YaHei", "Noto Sans CJK SC", "PingFang SC", Arial, sans-serif;
  }
}
@media print {
  .handover { page: material-handover; min-height: 0; }
  .handover.has-summary-print:not(.original-print-active) > :not(.handover-summary-print),
  .document-detail .document-fields, .supplier-document-details, .lines, .detail-heading, .line-heading, .code-card { display: none !important; }
}
</style>

<style scoped>
.code-card > div{min-width:0}
.code-card .qr-image{flex-shrink:0}
.code-actions{align-items:flex-end;margin:12px 0 0}
.code-actions label{font-size:13px;gap:4px}
.code-actions select{display:block;width:100%;margin:0;padding-block:7px}
.code-actions :is(button,select,a){min-height:38px;font-size:13px}
.print-download{display:inline-flex;align-items:center;justify-content:center;padding:8px 14px;border:1px solid #cadbd5;border-radius:7px;background:#fff;color:#264d42;text-align:center;text-decoration:none}
.print-download:hover{border-color:#0f766e;color:#0f766e}
.print-preparing{margin:6px 0 0;font-size:13px}
@media screen and (max-width:720px){
  .code-card > div{width:100%}
  .code-actions{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}
  .code-actions :is(button,a){padding-inline:5px}
  .code-actions .code-print{align-self:stretch}
  .code-actions :is(button,a){white-space:normal}
  .code-actions :is(button,select,a){min-height:44px}
}
@media print{
  .handover.original-print-active{page:auto;margin:0!important;padding:0!important;background:white!important}
  .handover.original-print-active>:not(.handover-original-print){display:none!important}
  .handover.original-print-active > .handover-original-print{display:block}
}
</style>

<style scoped>
.document-review-fields {
  display: contents;
}
.supplier-document-heading {
  flex-wrap: wrap;
  gap: 10px 20px;
}
.supplier-document-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px 8px;
}
.supplier-document-title h2 {
  color: var(--foreground);
  font-size: 20px;
  font-weight: 650;
  line-height: 1.4;
  font-variant-numeric: tabular-nums;
}
.supplier-document-title .status-tag,
.supplier-document-progress {
  padding: 2px 7px;
  border-radius: 5px;
  font-size: 12px;
  font-weight: 600;
  line-height: 1.4;
}
.supplier-document-progress {
  color: var(--muted-foreground);
  background: var(--secondary);
}
.detail-heading .supplier-document-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 2px 14px;
  margin: 4px 0 0;
  font-size: 13px;
  font-variant-numeric: tabular-nums;
}
.supplier-document-meta strong {
  color: var(--foreground);
  font-weight: 600;
}
.supplier-document-actions,
.receipt-toolbar-controls {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.supplier-document-actions {
  max-width: 100%;
}
.receipt-secondary-action {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 34px;
  padding: 6px 10px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--card);
  color: var(--primary);
  font-size: 13px;
  line-height: 1.4;
}
.receipt-secondary-action:hover:not(:disabled),
.receipt-secondary-action[aria-expanded="true"] {
  background: var(--accent);
}
.receipt-secondary-action[aria-expanded="true"] svg {
  transform: rotate(180deg);
}
.receipt-secondary-action:focus-visible,
.receipt-card :is(input, select):focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 2px;
}
.supplier-document-details {
  margin: 12px 0;
  padding: 12px;
  min-width: 0;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--card);
}
.supplier-document-note {
  margin: 0 0 8px;
  color: #53665e;
  font-size: 13px;
  overflow-wrap: anywhere;
}
.receipt-card {
  margin-top: 16px;
  padding-top: 14px;
  border-color: var(--border);
}
.receipt-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 16px;
  margin-bottom: 12px;
}
.receipt-toolbar h3 {
  color: var(--foreground);
  font-size: 17px;
  font-weight: 650;
}
.receipt-toolbar p {
  margin: 2px 0 0;
  color: var(--muted-foreground);
  font-size: 13px;
}
.receipt-toolbar .receipt-date {
  flex-direction: row;
  align-items: center;
  gap: 8px;
  font-size: 13px;
}
.receipt-date input {
  min-height: 36px;
  padding: 5px 8px;
  border-radius: 8px;
  font-variant-numeric: tabular-nums;
}
.issue-line { width: 100%; min-width: 0; display: grid; gap: 10px; }
.issue-heading, .issue-picked { display: flex; align-items: center; gap: 8px 20px; flex-wrap: wrap; }
.issue-line .issue-heading .check-label { min-width: 0; flex: 1 1 200px; overflow-wrap: anywhere; font-size: 14px; }
.issue-heading input { flex: none; width: 16px; height: 16px; accent-color: var(--primary); }
.issue-heading strong { color: var(--foreground); }
.issue-due { font-size: 13px; color: var(--muted-foreground); }
.issue-due strong { color: var(--primary); font-size: 16px; font-variant-numeric: tabular-nums; }
.issue-line :deep(.roll-trigger) { color: var(--primary); border-color: color-mix(in srgb, var(--primary) 40%, var(--border)); font-weight: 600; }
.issue-fields { display: grid; grid-template-columns: minmax(0, 1fr) minmax(150px, 22%); gap: 14px; }
.posting-row .issue-fields label:first-child, .issue-fields label { min-width: 0; }
.issue-fields :is(input,select) { width: 100%; min-width: 0; max-width: none; }
.issue-picked { justify-content: space-between; }
.issue-line .issue-bundle { margin: 0; }
@media (max-width: 700px) {
  .issue-fields { grid-template-columns: minmax(0, 1fr); gap: 10px; }
  .issue-line .issue-heading .check-label { flex-basis: 100%; }
  .issue-heading { justify-content: space-between; }
}
.issue-reference { display: block; color: var(--muted-foreground); overflow-wrap: anywhere; }
.posting-row .receipt-packaging { margin: 0; min-width: 0; }
.posting-row :deep(.receipt-packaging-controls input) {
  width: 100%;
  box-sizing: border-box;
  min-height: 40px;
  padding: 8px 10px;
  border: 1px solid color-mix(in srgb, var(--foreground) 45%, var(--border));
  border-radius: 8px;
  background: var(--card);
  color: var(--foreground);
  font-size: 14px;
}
.posting-row :deep(.receipt-packaging-controls input[inputmode="decimal"]) {
  border-color: var(--primary);
  background: color-mix(in srgb, var(--primary) 4%, var(--card));
  font-variant-numeric: tabular-nums;
}
.posting-row :deep(.receipt-packaging-controls input[aria-invalid="true"]) { border-color: var(--destructive); }
.posting-row :deep(.receipt-packaging-controls input:focus) { outline: 2px solid var(--ring); outline-offset: 2px; }
@media (max-width: 720px) {
  .posting-row :deep(.receipt-packaging-controls input) { min-height: 44px; font-size: 16px; }
}
.issue-bundle, .original-packaging { font-size: 13px; color: var(--primary); overflow-wrap: anywhere; }
.posting-row.receipt-line {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 16px;
  padding: 16px;
  margin: 0 0 12px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--card);
}
.receipt-line.receipt-line-selected {
  border-color: #8ac7be;
  box-shadow: inset 3px 0 var(--primary);
}
.receipt-line-heading,
.receipt-line-summary {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 14px;
  min-width: 0;
}
.receipt-line-heading {
  justify-content: space-between;
}
.receipt-line-heading .receipt-material {
  flex: 1 1 180px;
  gap: 10px;
  min-width: 0;
  line-height: 1.35;
  overflow-wrap: anywhere;
}
.receipt-material input {
  width: 16px;
  height: 16px;
  flex-shrink: 0;
  accent-color: var(--primary);
}
.receipt-material strong,
.receipt-material small {
  display: block;
}
.receipt-material strong {
  color: var(--foreground);
  font-size: 14px;
  font-weight: 650;
}
.receipt-material small {
  margin-top: 3px;
  color: var(--muted-foreground);
  font-size: 12px;
}
.receipt-metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 4px clamp(14px, 2.5vw, 36px);
  min-width: 0;
  margin: 0;
}
.receipt-metrics dt {
  color: var(--muted-foreground);
  font-size: 12px;
}
.receipt-metrics dd {
  margin: 0;
  color: var(--foreground);
  font-size: 14px;
  font-weight: 650;
  font-variant-numeric: tabular-nums;
}
.receipt-metric-total dd {
  color: var(--primary);
}
.prior-receipts {
  min-width: 0;
  padding: 10px 12px;
  background: #fff7e8;
  border: 1px solid #eadabb;
  border-radius: 8px;
  overflow-wrap: anywhere;
}
.prior-receipts summary { font-weight: 650; cursor: pointer; }
.prior-receipts ul { list-style: none; margin: 8px 0 0; padding: 0; }
.prior-receipts li {
  display: flex;
  align-items: start;
  justify-content: space-between;
  gap: 8px 12px;
  flex-wrap: wrap;
  padding: 8px 0;
  border-top: 1px solid #eadabb;
}
.prior-receipts small { display: block; color: var(--muted-foreground); }
.prior-receipt-confirm { flex-basis: 100%; }
.prior-receipt-confirm p { margin: 0 0 8px; }
.prior-receipt-confirm button + button { margin-left: 8px; }
.receipt-history-entry { margin: 10px 0; overflow-wrap: anywhere; }
.external-movement { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 16px; }
.receipt-history-entry > p > button { margin-left: 8px; }
.receipt-unlink-form, .rejection-followup-form {
  display: grid;
  gap: 8px;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: 8px;
}
.receipt-unlink-form p { margin: 0; }
.receipt-unlink-form .receipt-unlink-button { background: #a2392d; color: white; border-color: #a2392d; }
.receipt-rejection-overview { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 14px; margin: 8px 0 12px; }
.receipt-rejection-followup { margin: 8px 0 12px; display: grid; gap: 8px; justify-items: start; }
.rejection-followup-form { width: min(100%, 480px); }
.receipt-rejection-followup .rejection-evidence { margin: 0; }
.rejection-followup-form .rejection-save { color: white; background: #0f766e; border-color: #0f766e; }
.receipt-allocations{min-width:0;display:grid;gap:8px}
.receipt-allocation-heading{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px 16px}
.receipt-allocation-heading strong{font-size:13px;font-weight:600;font-variant-numeric:tabular-nums}
.receipt-allocation{min-width:0}
.receipt-allocation + .receipt-allocation { padding-top: 12px; border-top: 1px solid var(--border); }
.receipt-tools { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; min-width: 0; }
.receipt-tools .fabric-roll-paste { background: transparent; border: none; max-width: 100%; }
.receipt-tools :deep(.roll-paste-bar) { padding: 0; }
.receipt-tools :deep(.roll-paste-bar > button) { min-height: 34px; margin: 0; color: var(--primary); font-size: 13px; box-shadow: none; }
.receipt-tools :deep(.roll-paste-heading:not(:has(.roll-paste-total))) { display: none; }
.receipt-tools .fabric-roll-paste:has(.roll-paste-panel, .roll-paste-notice, .roll-paste-total),
.receipt-tools .receipt-packaging[open] { flex-basis: 100%; }
.receipt-tools .receipt-packaging:not([open]) { padding: 6px 10px; min-height: 34px; color: var(--primary); line-height: 1.5; }
.receipt-tools :deep(.receipt-packaging summary) { font-weight: 500; }
.matched-purchase {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 24px;
  padding-top: 12px;
  border-top: 1px solid var(--border);
  font-size: 13px;
  color: var(--muted-foreground);
  overflow-wrap: anywhere;
}
.matched-purchase strong { color: var(--foreground); font-weight: 600; margin-left: 4px; }
.matched-purchase button { margin-left: auto; border: none; padding-inline: 4px; }
.receipt-line .receipt-summary-only { display: contents; }
.receipt-line .receipt-purchase-source select { max-width: 100%; width: 100%; }
@media (max-width: 720px) {
  .receipt-tools > button, .receipt-tools .fabric-roll-paste, .receipt-tools .receipt-packaging:not([open]) {
    flex: 1 1 max(132px, calc(50% - 4px));
    text-align: center;
  }
  .receipt-tools :deep(.roll-paste-bar > button) { min-height: 44px; flex: auto; }
  .receipt-tools .receipt-packaging:not([open]) { min-height: 44px; }
  .receipt-tools .receipt-packaging:not([open]) { padding-block: 11px; }
  .receipt-line .receipt-metrics { justify-content: space-between; gap: 6px; width: 100%; }
  .matched-purchase { gap: 6px 12px; }
}
.receipt-allocation-fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%, 8.5rem),1fr));gap:10px 12px}
.receipt-allocation-heading + .receipt-allocation-fields{margin-top:8px}
.receipt-count-note {
  margin: 4px 0 0;
  color: var(--muted-foreground);
  font-size: 12px;
}
.receipt-count-fields {
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px solid var(--border);
}
.receipt-observation-history article {
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px solid var(--border);
  overflow-wrap: anywhere;
}
.receipt-allocation-fields label,.posting-row .receipt-allocation-fields>label:first-child{min-width:0}
.receipt-allocation-fields :is(input,select){width:100%;max-width:none;min-width:0;min-height:38px;border-radius:8px}
.receipt-quantity input {
  border-color: #83bdb4;
  background: #f2fbf9;
  color: #134e4a;
  font-weight: 650;
  font-variant-numeric: tabular-nums;
}
.receipt-purchase-source{display:grid;gap:8px;flex:1 0 100%;min-width:0;max-width:100%}
.receipt-purchase-source>label:first-child{min-width:0}
.receipt-source-note {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 2px 8px;
  margin: 0;
  color: var(--muted-foreground);
  font-size: 12px;
}
.receipt-source-note strong {
  color: #875a1d;
  font-weight: 650;
}
.purchase-match-message{font-size:12px;line-height:1.6;margin:0}
.line-purchase-references{max-width:100%;font-size:12px;overflow-wrap:anywhere}
.line-purchase-references summary{cursor:pointer;color:#126d5b}
.line-purchase-references fieldset{border:0;padding:0;min-width:0;margin-top:8px}
.line-purchase-references label{display:block;margin-bottom:6px}
.posting-submit{display:flex;align-items:center;justify-content:space-between;gap:12px}
.posting-submit span{font-size:12px;color:#53665e}
@media screen and (min-width: 721px) {
  .document-detail.posting-detail {
    align-self: start;
    min-height: 0;
    padding-block: 24px;
  }
  .posting-detail .posting-card {
    margin-block: 22px 0;
    padding-top: 20px;
  }
  .posting-detail .receipt-toolbar,
  .posting-detail .posting-card > .line-heading { margin-bottom: 18px; }
  .posting-detail .posting-card > p { margin-block: 14px; }
  .posting-detail .posting-row { padding: 20px; margin: 0 0 16px; }
  .posting-detail .posting-row:not(.receipt-line) {
    border: 1px solid var(--border);
    border-radius: 10px;
    background: var(--card);
  }
  .posting-detail .receipt-line, .posting-detail .issue-line { gap: 20px; }
  .posting-detail .posting-submit { padding-block: 4px 20px; }
  .posting-detail > .history { padding-block: 16px; }
}
@media screen and (max-width:720px){
  .supplier-document-heading{flex-wrap:wrap}
  .receipt-line-heading .receipt-material{flex-basis:100%}
  .receipt-line-summary{width:100%;justify-content:space-between}
  .handover-warehouse-mobile{overflow-wrap:anywhere}
  .handover-warehouse-mobile :is(input:not([type="checkbox"],[type="radio"]),select){font-size:16px;min-height:44px;min-width:0;max-width:100%}
  .handover-warehouse-mobile button{min-height:44px;white-space:normal}
  .handover-warehouse-mobile input[type="checkbox"]{width:20px;height:20px;flex-shrink:0}
  .handover-warehouse-mobile .check-label{min-height:44px}
  .handover-warehouse-mobile .line-heading{flex-direction:column;align-items:stretch;gap:12px}
  .handover-warehouse-mobile .lines-scroll{overflow:visible}
  .handover-warehouse-mobile .lines{min-width:0;width:100%;display:block}
  .handover-warehouse-mobile .lines thead{display:none}
  .handover-warehouse-mobile .lines tbody{display:block}
  .handover-warehouse-mobile .lines tr{display:grid;grid-template-columns:minmax(0,1fr);border:1px solid #dce5e1;border-radius:8px;padding:12px;margin-bottom:14px;gap:12px}
  .handover-warehouse-mobile .lines td{display:block;padding:0;border:0;min-width:0}
  .handover-warehouse-mobile .lines td::before{content:attr(data-label);display:block;font-size:12px;color:#53665e;margin-bottom:6px}
  .handover-warehouse-mobile .lines :is(input,select){width:100%;margin:5px 0}
  .handover-warehouse-mobile .posting-row{padding:14px;border:1px solid #dce5e1;border-radius:8px;margin:14px 0;gap:14px}
  .handover-warehouse-mobile .posting-row label:first-child{min-width:0}
  .handover-warehouse-mobile .posting-row :is(input:not([type="checkbox"],[type="radio"]),select){width:100%;max-width:100%}
  .handover-warehouse-mobile .posting-submit{position:sticky;bottom:0;z-index:2;display:grid;gap:8px;background:white;border-top:1px solid #dce5e1;padding:12px 0 max(12px,env(safe-area-inset-bottom))}
  .posting-submit span{font-size:12px;color:#53665e}
@media screen and (min-width: 721px) {
  .document-detail.posting-detail {
    align-self: start;
    min-height: 0;
    padding-block: 24px;
  }
  .posting-detail .posting-card {
    margin-block: 22px 0;
    padding-top: 20px;
  }
  .posting-detail .receipt-toolbar,
  .posting-detail .posting-card > .line-heading { margin-bottom: 18px; }
  .posting-detail .posting-card > p { margin-block: 14px; }
  .posting-detail .posting-row { padding: 20px; margin: 0 0 16px; }
  .posting-detail .posting-row:not(.receipt-line) {
    border: 1px solid var(--border);
    border-radius: 10px;
    background: var(--card);
  }
  .posting-detail .receipt-line, .posting-detail .issue-line { gap: 20px; }
  .posting-detail .posting-submit { padding-block: 4px 20px; }
  .posting-detail > .history { padding-block: 16px; }
}
}
</style>
