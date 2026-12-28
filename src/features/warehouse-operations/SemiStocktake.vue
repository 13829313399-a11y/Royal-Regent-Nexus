<script setup lang="ts">
import { shallowRef, useTemplateRef } from 'vue'
import type { DateRange } from 'reka-ui'
import DateRangeFilter from '@/components/DateRangeFilter.vue'
import SemiDecisionDialog from './SemiDecisionDialog.vue'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, toRaw, watch } from 'vue'
import { RouterLink, useRoute, onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { isAxiosError } from 'axios'
import { ClipboardList } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import StatusPill from '@/components/common/StatusPill.vue'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { formatBusinessDateTime } from '@/lib/dateTime'
import { getApiErrorMessage } from '@/lib/http'
import {
  semiInventorySetupApi as api,
  type SemiCount,
  type SemiCountAction,
  type SemiCountCommand,
  type SemiInventorySetup,
} from '@/api/semiInventorySetup'
import type { WarehouseBatch } from '@/api/warehouseOperations'
import { semiBatchSource, semiBatchProduct, semiBatchSearch, semiMatches } from './semiPresentation'
import { remaining } from './operations'
import { bucketName, safeInventoryText as safe, shanghaiToday, countStatusLabels as labels } from './semiInventorySetup'
import { useAuthStore } from '@/stores/auth'
import { semiClosingApi } from '@/api/semiClosing'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { warehouseRequestId } from './requestIdentity'
import './semi-inventory-setup.css'
import SemiAssigneeSelect from './SemiAssigneeSelect.vue'

const today = ref(shanghaiToday())
const route = useRoute(),
  auth = useAuthStore()
const creating = ref(false),
  onlySelected = ref(false),
  historyTerm = ref(''),
  historyStatus = ref('')
const historyDates = shallowRef<DateRange>({ start: undefined, end: undefined })
const historyFrom = computed(() => historyDates.value.start?.toString() || '')
const historyTo = computed(() => historyDates.value.end?.toString() || '')
const historyFiltered = computed(
  () => !!(historyTerm.value || historyStatus.value || historyFrom.value || historyTo.value),
)
function clearHistoryFilters() {
  historyTerm.value = ''
  historyStatus.value = ''
  historyDates.value = { start: undefined, end: undefined }
}
const targetName = ref(''),
  targetId = ref(''),
  actionReason = ref(''),
  pendingReview = ref(false),
  confirmedDefer = ref(false)
type Secondary = 'MENU' | 'CANCEL' | 'HANDOVER' | 'RETURN' | 'DEFER' | 'REVIEW' | 'REFRESH'
const secondary = ref<Secondary>(),
  actionPanel = ref<HTMLElement>(),
  secondaryReasons = ref<Partial<Record<Secondary, string>>>({})
const secondaryReason = computed({
  get: () =>
    secondary.value === 'HANDOVER'
      ? actionReason.value
      : secondary.value
        ? secondaryReasons.value[secondary.value] || ''
        : '',
  set: (v: string) => {
    if (secondary.value === 'HANDOVER') actionReason.value = v
    else if (secondary.value) secondaryReasons.value[secondary.value] = v
  },
})
const secondaryTitle: Record<Secondary, string> = {
  MENU: '其他办理',
  CANCEL: '取消盘点',
  HANDOVER: '转交盘点',
  RETURN: '退回负责人',
  DEFER: '未实盘延期至下月',
  REVIEW: '盘差复核',
  REFRESH: '更新账面并重盘',
}
function openSecondary(mode: Secondary) {
  if (busy.value || commandRetry.value) return
  secondary.value = mode
  formError.value = ''
  if (mode === 'CANCEL' && cancelReason.value === undefined) cancelReason.value = ''
  void nextTick(() => {
    const el = actionPanel.value?.querySelector<HTMLElement>(
      mode === 'MENU' ? 'button' : 'input:not([type=checkbox]),select,textarea,button',
    )
    ;(el || actionPanel.value)?.scrollIntoView?.({ block: 'nearest' })
    ;(el || actionPanel.value)?.focus()
  })
}
function backToCount() {
  const id =
    secondary.value === 'REVIEW'
      ? 'semi-count-review'
      : secondary.value === 'RETURN'
        ? 'semi-count-return'
        : 'semi-count-other-actions'
  secondary.value = undefined
  formError.value = ''
  void nextTick(() => document.getElementById(id)?.focus())
}

const monthUnfinished = ref<string[]>([])
watch(
  () => route.query.count_status,
  (status) => {
    historyStatus.value =
      typeof status === 'string' && ['DRAFT', 'POSTED', 'PENDING', 'CANCELLED', 'REVIEW'].includes(status) ? status : ''
  },
  { immediate: true },
)
function resetBatchFilters() {
  warehouse.value = location.value = process.value = bucket.value = search.value = ''
  withZero.value = false
  onlySelected.value = false
  page.value = 0
}
let disposed = false
type CountLine = SemiCount['lines'][number]
function hasDifference(line: CountLine) {
  const delta = difference(line.actual, line.snapshot)
  return delta !== '—' && Number(delta) !== 0
}
function countSummary(doc: SemiCount) {
  const places = new Set(doc.lines.map((line) => safe(line.snapshot.location_label)))
  const names = new Set(doc.lines.map((line) => safe(semiBatchProduct(line.snapshot))))
  const describe = (values: Set<string>, unit: string) =>
    values.size > 1 ? [...values][0] + ' 等 ' + values.size + unit : [...values][0] || '—'
  return {
    doc,
    scope: describe(places, ' 个仓位'),
    items: describe(names, ' 种产品'),
    search: [
      doc.count_no,
      safe(doc.owner_name || doc.actor_name),
      ...doc.lines.map((line) => semiBatchSearch(line.snapshot)),
    ].join(' '),
    counted: doc.lines.filter((l) => l.actual !== '').length,
    variance: doc.lines.filter(hasDifference).length,
  }
}
const historyIndex = computed(() => state.value?.counts.map(countSummary) ?? [])
const historyRows = computed(() =>
  historyIndex.value.filter(
    ({ doc: d, search }) =>
      (!historyTerm.value || semiMatches(search, historyTerm.value)) &&
      (!historyStatus.value ||
        (historyStatus.value === 'REVIEW' ? d.review_pending : d.status === historyStatus.value)) &&
      (!historyFrom.value || d.business_date >= historyFrom.value) &&
      (!historyTo.value || d.business_date <= historyTo.value) &&
      (route.query.unfinished !== '1' || monthUnfinished.value.includes(d.count_no)),
  ),
)
const conflictNo = computed(() => error.value.match(/PD-\d{8}-\d+/)?.[0] || '')
function openNew() {
  creating.value = true
  selected.value = []
  onlySelected.value = false
  page.value = 0
}
async function openConflict() {
  const no = conflictNo.value,
    id = actor(),
    gen = getAuthenticationGeneration(),
    path = route.fullPath
  if (!(await load()) || !sameScope(id, gen, path)) return
  const d = state.value?.counts.find((x) => x.count_no === no)
  if (d) {
    closeNew()
    show(d)
  }
}
function closeNew() {
  creating.value = false
  selected.value = []
  resetBatchFilters()
}
const actor = () => auth.currentUser?.id || ''
let lastBoundActor = actor()
function sameIdentity(id: string, g: number) {
  return !disposed && actor() === id && getAuthenticationGeneration() === g
}
function sameScope(id: string, g: number, path: string) {
  return sameIdentity(id, g) && route.fullPath === path
}
function clearTarget() {
  targetName.value = ''
  targetId.value = ''
  actionReason.value = ''
}

watch(
  [() => auth.currentUser?.id, () => auth.authorizationVersion],
  () => {
    const hadOwner = !!lastBoundActor
    if (actor()) lastBoundActor = actor()
    loadSequence++
    current.value = undefined
    remoteDoc.value = undefined
    state.value = undefined
    commandRetry.value = undefined
    createRetry.value = undefined
    prefill = []
    clearTarget()
    secondary.value = undefined
    secondaryReasons.value = {}
    cancelReason.value = undefined
    error.value = formError.value = message.value = ''
    linkedCountOpened = hadOwner && typeof route.query.count === 'string' ? route.query.count : ''
    focusAfterClose = undefined
    closedCountNo = ''
    monthUnfinished.value = []
    resetBatchFilters()
    clearHistoryFilters()
    history.replaceState({ ...history.state, semiCountSelection: [], semiCountOwner: '' }, '')
    closeNew()
    busy.value = false
    loading.value = false
    if (actor()) void load()
  },
  { flush: 'sync' },
)
let prefill =
  history.state?.semiCountOwner === actor() && Array.isArray(history.state?.semiCountSelection)
    ? (history.state.semiCountSelection as string[])
    : []

const state = ref<SemiInventorySetup>(),
  current = ref<SemiCount>(),
  remoteDoc = ref<SemiCount>()
const error = ref(''),
  formError = ref(''),
  message = ref(''),
  loading = ref(false),
  busy = ref(false)
const warehouse = ref(''),
  location = ref(''),
  process = ref(''),
  bucket = ref(''),
  search = ref(''),
  withZero = ref(false)
const page = ref(0),
  selected = ref<string[]>([]),
  confirmPosting = ref(false),
  cancelReason = ref<string>()
const reviewReset = ref('')
const commandRetry = ref<SemiCountCommand>(),
  createRetry = ref<{ ids: string[]; requestId: string }>()
const canOperate = computed(() => !!state.value?.permissions.operate)
const canCorrect = computed(() => !!state.value?.permissions.correct)
const editing = computed(
  () =>
    !remoteDoc.value &&
    current.value?.status === 'DRAFT' &&
    current.value.business_date <= today.value &&
    canOperate.value &&
    current.value?.owner_id === actor(),
)
const mayPost = computed(
  () => !remoteDoc.value && canCorrect.value && (editing.value || current.value?.status === 'PENDING'),
)
const maySubmit = computed(() => editing.value && !canCorrect.value)
const reversedLines = computed(() => {
  const ids = new Set(current.value?.reversed_batch_ids || [])
  return current.value?.lines.filter((line) => ids.has(line.batch_id)) ?? []
})
const allReversed = computed(
  () => reversedLines.value.length > 0 && reversedLines.value.length === current.value?.lines.length,
)
const varianceCount = computed(() => current.value?.lines.filter(hasDifference).length ?? 0)
const postingChecked = computed(() => varianceCount.value === 0 || confirmPosting.value)
watch(
  varianceCount,
  (n) => {
    if (!n) pendingReview.value = false
  },
  { flush: 'sync' },
)
const lineProblem = computed(() => {
  const doc = current.value
  if (!doc) return ''
  if (!doc.business_date || doc.business_date > today.value) return '请核对已发生的盘点日期。'
  for (const [i, line] of doc.lines.entries()) {
    if (line.actual === '') return '第 ' + (i + 1) + ' 行尚未盘点，实盘为零请填 0。'
    const delta = difference(line.actual, line.snapshot)
    if (delta === '—') return '第 ' + (i + 1) + ' 行请填非负数量，最多六位小数。'
    if (Number(delta) !== 0 && !line.reason?.trim()) return '第 ' + (i + 1) + ' 行有盈亏，请填写差异原因。'
  }
  return ''
})
const postingHint = computed(() => {
  if (!(mayPost.value || maySubmit.value) || !current.value || busy.value || commandRetry.value) return ''
  if (current.value.changed_batch_ids?.length) return '账面已变化，请先更新账面并重盘，或退回负责人。'
  if (lineProblem.value) return lineProblem.value
  if (mayPost.value && !postingChecked.value) return reviewReset.value || '请最后勾选已核对实盘数量、日期和差异原因。'
  if (!varianceCount.value)
    return '共 ' + current.value.lines.length + ' 批，账实相符。' + (mayPost.value ? '过账不调整库存。' : '')
  return '共 ' + varianceCount.value + ' 批有差异。'
})
const mayManage = computed(
  () =>
    !remoteDoc.value &&
    canCorrect.value &&
    !!current.value &&
    current.value.business_date <= today.value &&
    ['DRAFT', 'PENDING'].includes(current.value.status),
)
const protectedMonth = computed(
  () => !!current.value && !!state.value?.locked_months?.some((m) => current.value!.business_date.slice(0, 7) <= m),
)
const mayReview = computed(() => !remoteDoc.value && canCorrect.value && !!current.value?.review_pending)
const mayOther = computed(() => editing.value || (mayManage.value && current.value?.status === 'DRAFT'))
const mayDefer = computed(
  () =>
    !remoteDoc.value &&
    canCorrect.value &&
    current.value?.status === 'DRAFT' &&
    current.value.business_date <= today.value &&
    !protectedMonth.value &&
    !current.value.ever_counted &&
    !current.value.lines.some((l) => l.actual !== ''),
)
const batches = computed(() => state.value?.batches ?? [])
const options = (values: string[]) =>
  [...new Set(values.filter(Boolean))].sort((a, b) => a.localeCompare(b, 'zh-CN', { numeric: true }))
const warehouses = computed(() => options(batches.value.map((batch) => batch.warehouse_name || '')))
const places = computed(() =>
  options(
    batches.value
      .filter((batch) => !warehouse.value || batch.warehouse_name === warehouse.value)
      .map((batch) => batch.location_label || ''),
  ),
)
const states = computed(() => options(batches.value.map((batch) => batch.process_state || '')))
const filtered = computed(() => {
  const term = search.value.trim()
  return batches.value.filter((batch) =>
    onlySelected.value
      ? selected.value.includes(batch.id)
      : (!warehouse.value || batch.warehouse_name === warehouse.value) &&
        (!location.value || batch.location_label === location.value) &&
        (!process.value || batch.process_state === process.value) &&
        (!bucket.value || batch.batch_bucket === bucket.value) &&
        (withZero.value || Number(batch.quantity) > 0) &&
        (!term || semiMatches(semiBatchSearch(batch), term)),
  )
})
const visible = computed(() => filtered.value.slice(page.value * 30, page.value * 30 + 30))
const invalidSelected = computed(() => selected.value.filter((id) => !batches.value.some((b) => b.id === id)))
const allVisible = computed(
  () => visible.value.length > 0 && visible.value.every((batch) => selected.value.includes(batch.id)),
)
const actionNames = {
  DRAFT: '新建盘点',
  SAVE: '保存实盘',
  REFRESH: '更新账面',
  POST: '确认过账',
  CANCEL: '取消盘点',
  SUBMIT: '提交主管确认',
  HANDOVER: '转交盘点',
  RETURN: '退回盘点',
  REVIEW: '盘差复核',
  DEFER: '未实盘延期',
}
let original = '',
  loadSequence = 0
const originalBusinessDate = ref('')
let focusAfterClose: HTMLElement | undefined
let closedCountNo = ''
let linkedCountOpened = ''
watch(
  () => [route.query.count, state.value?.counts],
  async () => {
    const ref = typeof route.query.count === 'string' ? route.query.count : ''
    if (!ref || linkedCountOpened === ref || !state.value) return
    const doc = state.value.counts.find((item) => item.count_no === ref)
    if (doc) {
      const id = actor(),
        gen = getAuthenticationGeneration(),
        path = route.fullPath
      await nextTick()
      if (!sameScope(id, gen, path) || route.query.count !== ref || linkedCountOpened === ref) return
      const latest = state.value?.counts.find((item) => item.count_no === ref)
      if (latest) {
        linkedCountOpened = ref
        show(
          latest,
          Array.from(document.querySelectorAll<HTMLElement>('[data-count-number]')).find(
            (el) => el.dataset.countNumber === ref,
          ),
        )
      }
    }
  },
  { flush: 'post' },
)
function batchIdentity(batch: WarehouseBatch) {
  const source = safe(semiBatchSource(batch))
  return [
    source === '—' ? '' : source,
    batch.received_on,
    batch.semi_origin?.label_code && '布标 ' + batch.semi_origin.label_code,
  ]
    .filter(Boolean)
    .join(' · ')
}

watch([warehouse, location, process, bucket, search, withZero], () => {
  page.value = 0
})
// Removing the final item on the last selected page must not strand the clerk on an empty page.
watch(
  () => filtered.value.length,
  (n) => {
    page.value = Math.min(page.value, Math.max(0, Math.ceil(n / 30) - 1))
  },
)
watch(warehouse, () => {
  location.value = ''
})

function selectPage(event: Event) {
  const pageIds = new Set(visible.value.map((batch) => batch.id))
  selected.value = (event.target as HTMLInputElement).checked
    ? [...new Set([...selected.value, ...pageIds])]
    : selected.value.filter((id) => !pageIds.has(id))
}
function show(doc: SemiCount, trigger?: HTMLElement, preserveTransfer = false) {
  if (trigger) {
    focusAfterClose = trigger
    message.value = ''
  }
  current.value = structuredClone(toRaw(doc))
  remoteDoc.value = undefined
  original = editSnapshot(current.value)
  originalBusinessDate.value = doc.business_date
  formError.value = ''
  confirmPosting.value = false
  cancelReason.value = undefined
  secondary.value = undefined
  secondaryReasons.value = {}
  if (!preserveTransfer) clearTarget()
  pendingReview.value = false
  confirmedDefer.value = false
  reviewReset.value = ''
}
function editSnapshot(doc: SemiCount) {
  return JSON.stringify([doc.business_date, doc.lines.map((line) => [line.actual, line.reason])])
}
async function acceptRemote() {
  const latest = remoteDoc.value
  if (
    latest &&
    (await decisionPrompt.value?.ask(
      '打开最新盘点记录？',
      '其他人已修改这张盘点单。打开最新记录将丢弃本页未保存内容。',
      '放弃填写并打开',
      '保留本页内容',
    )) &&
    remoteDoc.value === latest
  )
    show(latest)
}
function changedFields() {
  return current.value && editSnapshot(current.value) !== original
}
// Any edit after human review invalidates the confirmation checkbox.
function invalidatePosting(reason: string) {
  if (confirmPosting.value) reviewReset.value = reason
  confirmPosting.value = false
}
watch(
  () => (current.value ? editSnapshot(current.value) : ''),
  () => {
    invalidatePosting('实盘数量、日期或差异原因有变，请重新勾选已核对。')
  },
  { flush: 'sync' },
)
watch(pendingReview, () => invalidatePosting('待复核安排有变，请重新勾选已核对。'), { flush: 'sync' })
watch(
  confirmPosting,
  (checked) => {
    if (checked) reviewReset.value = ''
  },
  { flush: 'sync' },
)

async function leave() {
  if (busy.value || commandRetry.value || createRetry.value) return false
  return (
    !(
      changedFields() ||
      cancelReason.value ||
      actionReason.value ||
      Object.values(secondaryReasons.value).some(Boolean)
    ) ||
    !!(await decisionPrompt.value?.ask(
      '放弃未保存的盘点内容？',
      '本次未保存的实盘数或办理资料会丢失。已有草稿和库存不变。',
    ))
  )
}
async function close() {
  if (secondary.value && !busy.value && !commandRetry.value) {
    backToCount()
    return
  }
  const before = current.value
  if (!(await leave()) || before !== current.value) return
  closedCountNo = current.value?.count_no || ''
  current.value = undefined
  formError.value = ''
}
function returnFocus(event: Event) {
  event.preventDefault()
  const element = focusAfterClose
  if (element?.isConnected && !element.matches(':disabled')) element.focus()
  else document.querySelector<HTMLElement>(`[data-count-number="${closedCountNo}"]`)?.focus()
}
onBeforeRouteLeave(leave)
onBeforeRouteUpdate(leave)
watch(
  () => route.fullPath,
  () => {
    if (route.path.endsWith('/inventory') && route.query.view === 'stocktake' && route.query.factory === 'huakang-c') {
      loadSequence++
      current.value = undefined
      remoteDoc.value = undefined
      state.value = undefined
      linkedCountOpened = ''
      clearTarget()
      loading.value = false
      error.value = formError.value = message.value = ''
      void load()
    }
  },
  { flush: 'sync' },
)
onBeforeUnmount(() => {
  disposed = true
  loadSequence++
})

async function load() {
  const ticket = ++loadSequence,
    owner = actor(),
    generation = getAuthenticationGeneration(),
    path = route.fullPath
  loading.value = true
  error.value = ''
  try {
    const value = await api.workspace('counts')
    const period =
      route.query.unfinished === '1' && typeof route.query.month === 'string'
        ? await semiClosingApi.records(route.query.month)
        : undefined
    if (ticket !== loadSequence || !sameScope(owner, generation, path)) return false
    monthUnfinished.value = (period?.unfinished_counts || []).map((x) => x.count_no)
    today.value = shanghaiToday()
    state.value = value
    if (prefill.length && canOperate.value) {
      creating.value = true
      selected.value = prefill
      prefill = []
      history.replaceState({ ...history.state, semiCountSelection: [], semiCountOwner: '' }, '')
    }
    // Keep invalid carry-over IDs explicit until the clerk removes them; never silently shrink a count.
    page.value = Math.min(page.value, Math.max(0, Math.ceil(filtered.value.length / 30) - 1))
    const openCount = current.value
    if (openCount) {
      const latest = value.counts.find((doc) => doc.count_no === openCount.count_no)
      if (latest && latest.revision === openCount.revision) {
        openCount.changed_batch_ids = latest.changed_batch_ids
        openCount.reversed_batch_ids = latest.reversed_batch_ids
      } else if (latest) {
        if (changedFields()) {
          remoteDoc.value = latest
          confirmPosting.value = false
          formError.value = '盘点单已由其他人更新，未保存填写保留，请确认后打开最新记录。'
        } else {
          show(latest)
          formError.value = '盘点单已由其他人更新，请核对最新记录。'
        }
      }
    }
    return true
  } catch (failure) {
    if (ticket === loadSequence && sameScope(owner, generation, path)) {
      state.value = undefined
      error.value = getApiErrorMessage(failure)
    }
    return false
  } finally {
    if (ticket === loadSequence && sameScope(owner, generation, path)) loading.value = false
  }
}
onMounted(() => void load())
function uncertain(failure: unknown) {
  const status = isAxiosError(failure) ? failure.response?.status : undefined
  return !status || status >= 500 || status === 408
}
async function create(event: MouseEvent) {
  if (!canOperate.value || busy.value || (!selected.value.length && !createRetry.value)) return
  const trigger = event.currentTarget as HTMLElement
  const id = actor(),
    gen = getAuthenticationGeneration(),
    path = route.fullPath
  const command = createRetry.value ?? { ids: [...selected.value], requestId: warehouseRequestId() }
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const result = await api.create(command.ids, command.requestId)
    if (!sameScope(id, gen, path)) return
    createRetry.value = undefined
    closeNew()
    const loaded = await load()
    if (!sameScope(id, gen, path)) return
    await nextTick()
    if (!sameScope(id, gen, path)) return
    const fresh = state.value?.counts.find((doc) => doc.count_no === result.count_no)
    if (loaded && fresh) show(fresh, trigger)
    else message.value = '盘点已建单，请刷新记录并按单号 ' + result.count_no + ' 查询。'
  } catch (failure) {
    if (!sameScope(id, gen, path)) return
    createRetry.value = uncertain(failure) ? command : undefined
    error.value = createRetry.value ? '暂未收到建单结果。请按原批次重试。' : getApiErrorMessage(failure)
  } finally {
    if (sameScope(id, gen, path)) busy.value = false
  }
}
async function act(action: SemiCountAction) {
  if (!current.value || busy.value) return
  if (
    !commandRetry.value &&
    (action === 'POST'
      ? !mayPost.value || !postingChecked.value || !!lineProblem.value || !!current.value.changed_batch_ids?.length
      : action === 'SUBMIT'
        ? !maySubmit.value || !!lineProblem.value || !!current.value.changed_batch_ids?.length
        : ['HANDOVER', 'RETURN'].includes(action)
          ? !mayManage.value
          : action === 'REVIEW'
            ? !mayReview.value
            : action === 'DEFER'
              ? !mayDefer.value || !confirmedDefer.value || !!changedFields()
              : !editing.value)
  )
    return
  const id = actor(),
    gen = getAuthenticationGeneration(),
    countNo = current.value.count_no,
    path = route.fullPath
  if (!commandRetry.value && action === 'HANDOVER' && changedFields()) {
    formError.value = '实盘或原因尚未保存，请先保存实盘草稿，再确认转交。已选对象和转交原因保留。'
    return
  }

  if (!commandRetry.value && action === 'REFRESH' && allReversed.value) return
  const command: SemiCountCommand = commandRetry.value ?? {
    request_id: warehouseRequestId(),
    action,
    expected_revision: current.value.revision,
    ...(action === 'REFRESH' && reversedLines.value.length
      ? { remove_reversed_ids: reversedLines.value.map((l) => l.batch_id) }
      : {}),
    business_date: current.value.business_date,
    lines: ['POST', 'SAVE', 'SUBMIT', 'REFRESH'].includes(action)
      ? current.value.lines.map(({ batch_id, actual, reason }) => ({ batch_id, actual, reason }))
      : [],
    confirmed:
      action === 'SUBMIT' || (action === 'DEFER' ? confirmedDefer.value : action === 'POST' && postingChecked.value),
    reason:
      action === 'CANCEL'
        ? cancelReason.value
        : action === 'HANDOVER'
          ? actionReason.value
          : ['RETURN', 'REVIEW', 'DEFER'].includes(action)
            ? secondaryReasons.value[action as Secondary] || ''
            : '',
    target_id: action === 'HANDOVER' ? targetId.value : '',
    review_pending: action === 'POST' && varianceCount.value > 0 && pendingReview.value,
  }
  busy.value = true
  formError.value = ''
  message.value = ''
  try {
    const result = await api.act(countNo, command)
    if (!sameScope(id, gen, path)) return
    commandRetry.value = undefined
    show(result, undefined, command.action === 'SAVE')
    message.value = {
      SAVE: '已保存实盘草稿。',
      POST: result.lines.some(hasDifference) ? '盘点已过账，库存按差额调整。' : '盘点已过账，账实相符，库存不变。',
      REFRESH: command.remove_reversed_ids?.length
        ? '已移出 ' + command.remove_reversed_ids.length + ' 批已冲销记录，其余未变批次的实盘和原因已保留。'
        : '已更新账面，请重盘变动批次；未变批次填写保留。',
      CANCEL: '盘点单已取消。',
      SUBMIT: '已提交主管确认，库存未调整。',
      HANDOVER: '已转交，保留实盘。',
      RETURN: '已退回负责人。',
      REVIEW: '已补复核结论，库存不变。',
      DEFER: '已延期至下月，原月保留去向；未调整库存。',
    }[command.action]
    await load()
    if (!sameScope(id, gen, path) || current.value?.count_no !== countNo) return
    if (error.value) formError.value = error.value
  } catch (failure) {
    if (!sameScope(id, gen, path)) return
    if (uncertain(failure)) {
      commandRetry.value = command
      formError.value = '暂未收到操作结果，请使用原内容重试。'
    } else {
      commandRetry.value = undefined
      if (action === 'POST' || (isAxiosError(failure) && failure.response?.status === 409)) {
        confirmPosting.value = false
        await load()
      }
      if (!sameScope(id, gen, path) || current.value?.count_no !== countNo) return
      formError.value = getApiErrorMessage(failure)
    }
  } finally {
    if (sameScope(id, gen, path)) busy.value = false
  }
}

function difference(actual: string, batch: WarehouseBatch) {
  if (!/^\d+(\.\d{1,6})?$/.test(actual)) return '—'
  const amount = remaining(actual, batch.quantity)
  return Number(amount) > 0 ? '+' + amount : amount
}
const editTable = ref<HTMLElement>()
function countField(index: number, reason = false) {
  return editTable.value?.querySelector<HTMLInputElement>(
    'tbody tr:nth-child(' + (index + 1) + ') ' + (reason ? '.count-reason' : 'input[inputmode=decimal]'),
  )
}
function startCounting(event: Event) {
  if (!editing.value || current.value?.changed_batch_ids?.length || !window.matchMedia?.('(pointer:fine)').matches)
    return
  const index = current.value?.lines.findIndex((l) => l.actual === '') ?? -1
  const input = index < 0 ? null : countField(index)
  if (input) {
    event.preventDefault()
    input.focus()
  }
}
function advance(event: KeyboardEvent, index: number) {
  if (event.isComposing || !current.value || !editing.value) return
  event.preventDefault()
  const line = current.value.lines[index]
  if (!line || difference(line.actual, line.snapshot) === '—') {
    countField(index)?.focus()
    return
  }
  if (hasDifference(line) && !line.reason.trim()) {
    countField(index, true)?.focus()
    return
  }
  const next = countField(index + 1)
  if (next) {
    next.focus()
    next.select()
  }
}
function statusLabel(batch: WarehouseBatch) {
  return [
    bucketName(batch.batch_bucket),
    batch.quality_status === 'HOLD' ? '暂停发料' : batch.quality_status === 'REJECTED' ? '不合格' : '',
  ]
    .filter(Boolean)
    .join(' · ')
}
const decisionPrompt = useTemplateRef<InstanceType<typeof SemiDecisionDialog>>('decisionPrompt')

function toggleSelectionList() {
  onlySelected.value = !onlySelected.value
  page.value = 0
}

function clearSelectionList() {
  selected.value = []
  onlySelected.value = false
  page.value = 0
}
</script>

<template>
  <div class="semi-inventory-setup warehouse-operations-live">
    <SemiDecisionDialog ref="decisionPrompt" />
    <div :class="{ 'semi-flat-records': !creating }">
      <div :class="creating ? 'warehouse-table-heading' : 'semi-setup-toolbar semi-history-actions'">
        <div :class="{ 'sr-only': !creating }">
          <h2>{{ creating ? '新建盘点单' : '库存盘点记录' }}</h2>
          <p v-if="creating">选择本次要盘的批次，切换筛选或翻页会保留已选。</p>
          <p v-else>仓管填写实盘数量，主管核对后按差额过账。</p>
        </div>
        <template v-if="!creating && (state || loading)">
          <div class="semi-count-dates">
            <span>盘点日期</span><DateRangeFilter label="盘点日期范围" v-model="historyDates" />
          </div>
          <label class="semi-count-query"
            >查找盘点单<Input
              v-model="historyTerm"
              type="search"
              aria-label="查找盘点单"
              placeholder="单号 / 负责人 / 产品 / 仓位 / 批号" /></label
          ><label
            >状态<select v-model="historyStatus" aria-label="盘点记录状态">
              <option value="">全部状态</option>
              <option v-for="(label, status) in labels" :key="status" :value="status">{{ label }}</option>
              <option value="REVIEW">待复核</option>
            </select></label
          ><Button variant="ghost" :disabled="!historyFiltered" @click="clearHistoryFilters">清空筛选</Button
          ><span v-if="!loading" class="semi-count-total">{{ historyRows.length }} 张</span>
        </template>
        <div class="flex flex-wrap gap-2 semi-record-actions">
          <RouterLink
            v-if="route.query.return_month"
            :to="{
              path: '/modules/pmc-warehouse/semi-finished-warehouse/closing',
              query: { factory: 'huakang-c', view: 'records', month: route.query.return_month, check_open: '1' },
            }"
            >返回原月结</RouterLink
          ><Button variant="outline" :disabled="busy || loading || !!createRetry" @click="load">刷新</Button
          ><Button v-if="creating" variant="outline" :disabled="busy || !!createRetry" @click="closeNew"
            >返回盘点记录</Button
          ><Button v-else-if="canOperate" :disabled="busy || loading" @click="openNew">新建盘点单</Button>
        </div>
      </div>
    </div>
    <p v-if="error" class="fabric-row-error semi-setup-feedback" role="alert">{{ safe(error) }}</p>
    <p v-if="message && !current" class="fabric-message semi-setup-feedback" role="status">{{ message }}</p>
    <section v-if="canOperate && creating" class="semi-setup-card semi-flat-records" aria-label="选择盘点批次">
      <div class="semi-count-bar">
        <p role="status">
          <strong>已选 {{ selected.length }} 个批次</strong
          ><span v-if="selected.length">
            · 本页 {{ visible.filter((b) => selected.includes(b.id)).length }} · 隐藏
            {{ selected.filter((id) => !visible.some((b) => b.id === id)).length }}</span
          >
        </p>
        <Button
          size="sm"
          variant="outline"
          :disabled="busy || !!createRetry || (!onlySelected && !selected.length)"
          @click="toggleSelectionList"
          >{{ onlySelected ? '返回筛选结果' : '查看已选' }}</Button
        >
        <Button
          size="sm"
          variant="ghost"
          :disabled="busy || !!createRetry || !selected.length"
          @click="clearSelectionList"
          >清空选择</Button
        >
        <Button v-if="conflictNo" size="sm" variant="outline" @click="openConflict">打开冲突原单</Button>
        <Button
          class="ml-auto"
          :disabled="
            busy || loading || (!selected.length && !createRetry) || (!createRetry && !!invalidSelected.length)
          "
          @click="create"
          >{{ createRetry ? '按原批次重试' : '生成盘点单' }}</Button
        >
      </div>
      <p v-if="invalidSelected.length" role="alert">
        {{ invalidSelected.length }} 个带选或已选批次已失效／不再属于可盘范围，整单暂不能生成。<Button
          size="sm"
          variant="outline"
          :disabled="!!createRetry"
          @click="selected = selected.filter((id) => !invalidSelected.includes(id))"
          >明确移除失效批次</Button
        >
      </p>
      <fieldset v-if="!onlySelected" class="semi-setup-toolbar" :disabled="busy || !!createRetry">
        <label
          >查找批次<Input
            v-model="search"
            type="search"
            placeholder="产品 / 部位 / 批号 / 原单"
            aria-label="查找盘点批次"
        /></label>
        <label
          >仓库<select v-model="warehouse" aria-label="盘点仓库">
            <option value="">全部仓库</option>
            <option v-for="name in warehouses" :key="name">{{ name }}</option>
          </select></label
        >
        <label
          >仓位<select v-model="location" aria-label="盘点仓位">
            <option value="">全部仓位</option>
            <option v-for="name in places" :key="name">{{ name }}</option>
          </select></label
        >
        <label
          >加工状态<select v-model="process" aria-label="盘点加工状态">
            <option value="">全部加工状态</option>
            <option v-for="name in states" :key="name">{{ name }}</option>
          </select></label
        >
        <label
          >库存类型<select v-model="bucket" aria-label="盘点库存类型">
            <option value="">全部库存类型</option>
            <option value="NORMAL">正常库存</option>
            <option value="DEFECT_PENDING">待处理不良</option>
          </select></label
        >
        <label class="semi-setup-check"><input v-model="withZero" type="checkbox" />显示零库存</label>
        <Button
          type="button"
          variant="ghost"
          @click="resetBatchFilters"
          :disabled="!(warehouse || location || process || bucket || search || withZero || onlySelected)"
          >清空筛选</Button
        >
      </fieldset>
      <div v-if="visible.length" class="semi-setup-table semi-count-select-table">
        <table>
          <thead>
            <tr>
              <th>
                <label class="semi-count-select-all"
                  ><input
                    type="checkbox"
                    aria-label="选择本页盘点批次"
                    :checked="allVisible"
                    :disabled="busy || !!createRetry"
                    @change="selectPage"
                  /><span class="semi-count-mobile-label">选择本页批次</span></label
                >
              </th>
              <th>产品名称 / 编码</th>
              <th>加工状态</th>
              <th>仓位 / 批号</th>
              <th>库存类型</th>
              <th>账面数量</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="batch in visible" :key="batch.id">
              <td>
                <input
                  v-model="selected"
                  :value="batch.id"
                  type="checkbox"
                  :disabled="busy || !!createRetry"
                  :aria-label="`选择 ${safe(semiBatchProduct(batch))} ${safe(batch.item_code)} ${safe(batch.lot)} ${safe(batch.location_label)} ${batchIdentity(batch)}`"
                />
              </td>
              <td>
                <span class="semi-count-product">{{ safe(semiBatchProduct(batch)) }}</span
                ><small
                  >{{ safe(batch.item_code)
                  }}<template v-if="batch.production_no"> · {{ safe(batch.production_no) }}</template></small
                >
              </td>
              <td data-label="加工状态">{{ safe(batch.process_state) }}</td>
              <td data-label="仓位 / 批号 / 来源">
                <span>{{ safe(batch.location_label) }}</span
                ><span v-if="batch.lot"> · {{ safe(batch.lot) }}</span
                ><small>{{ batchIdentity(batch) }}</small>
              </td>
              <td data-label="库存状态">{{ statusLabel(batch) }}</td>
              <td data-label="账面数量">{{ batch.quantity }} {{ safe(batch.unit) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else class="semi-setup-empty" role="status">暂无符合条件的正式仓位批次。</p>
      <div v-if="filtered.length > 30" class="semi-setup-toolbar">
        <span>共 {{ filtered.length }} 个批次 · 第 {{ page + 1 }} 页</span>
        <Button size="sm" variant="outline" :disabled="!page" @click="page--">上一页</Button>
        <Button size="sm" variant="outline" :disabled="(page + 1) * 30 >= filtered.length" @click="page++"
          >下一页</Button
        >
      </div>
    </section>
    <section v-if="!creating && (state || loading)" class="semi-setup-card semi-flat-records" aria-label="盘点单">
      <p v-if="route.query.unfinished === '1'" class="fabric-message">
        {{ route.query.month }} 未完清单共
        {{ monthUnfinished.length }} 张。以下显示最新进度，原月状态可在月结记录中核对。
      </p>
      <p v-if="loading" class="semi-setup-empty" role="status">正在读取盘点单…</p>
      <div v-else-if="historyRows.length" class="semi-setup-table semi-count-history">
        <table>
          <thead>
            <tr>
              <th>盘点单号</th>
              <th>盘点日期</th>
              <th>负责人</th>
              <th>盘点范围</th>
              <th>实盘进度</th>
              <th>状态</th>
              <th class="semi-layout-row-action">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="{ doc, scope, items, counted, variance } in historyRows" :key="doc.count_no">
              <td data-label="盘点单号">
                <strong>{{ doc.count_no }}</strong>
              </td>
              <td data-label="盘点日期">{{ doc.business_date }}</td>
              <td data-label="负责人">{{ safe(doc.owner_name || doc.actor_name) }}</td>
              <td data-label="盘点范围" class="semi-count-scope">
                {{ scope }}<small>{{ items }}</small>
              </td>
              <td data-label="实盘进度">
                {{ counted }} / {{ doc.lines.length }} 批<small v-if="variance">{{ variance }} 批有差异</small
                ><small v-else-if="counted === doc.lines.length">账实相符</small>
              </td>
              <td data-label="状态">
                <StatusPill
                  :label="doc.status === 'DRAFT' && doc.business_date > today ? '已延期' : labels[doc.status]"
                  :tone="doc.status === 'POSTED' ? 'teal' : doc.status === 'DRAFT' ? 'amber' : 'slate'"
                />
                <small v-if="doc.review_pending">待复核</small
                ><small v-if="doc.changed_batch_ids?.length">{{ doc.changed_batch_ids.length }} 个批次账面已变化</small>
              </td>
              <td data-label="操作" class="semi-layout-row-action">
                <Button
                  size="sm"
                  variant="outline"
                  :data-count-number="doc.count_no"
                  @click="show(doc, $event.currentTarget as HTMLElement)"
                  >{{
                    doc.status === 'DRAFT' && doc.business_date <= today && doc.owner_id === actor() && canOperate
                      ? '续办盘点'
                      : doc.status === 'PENDING' && canCorrect
                        ? '核对盘点'
                        : doc.review_pending && canCorrect
                          ? '复核盘差'
                          : '查看盘点单'
                  }}</Button
                >
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else class="semi-setup-empty" role="status">
        {{ historyFiltered ? '没有符合筛选条件的盘点单。' : '暂无盘点单。' }}
      </p>
    </section>
    <WarehouseDetailDialog
      v-if="current"
      :title="`库存盘点 · ${current.count_no}`"
      :icon="ClipboardList"
      wide
      close-label="关闭盘点单"
      @open-auto-focus="startCounting"
      @close="close"
      @close-auto-focus="returnFocus"
    >
      <template #status
        ><StatusPill
          :label="labels[current.status]"
          :tone="current.status === 'POSTED' ? 'teal' : current.status === 'DRAFT' ? 'amber' : 'slate'"
      /></template>
      <p v-if="message" class="fabric-message mb-3" role="status">{{ message }}</p>
      <div v-if="remoteDoc" class="fabric-row-error" role="alert">
        原单已由其他人更新，暂不可提交。<Button variant="outline" @click="acceptRemote">打开最新记录</Button>
      </div>
      <p v-if="route.query.unfinished === '1' && route.query.month" class="fabric-message" role="status">
        原待核对月份 {{ route.query.month }} · 本单当前 {{ current.business_date }}
        {{ labels[current.status] }}。<template
          v-if="
            current.business_date.slice(0, 7) < String(route.query.month) &&
            ['DRAFT', 'PENDING'].includes(current.status) &&
            monthUnfinished.includes(current.count_no)
          "
          >这是前期未完盘点，请沿本单处理后再回月结检查。</template
        ><template
          v-else-if="
            current.business_date.slice(0, 7) !== route.query.month || !['DRAFT', 'PENDING'].includes(current.status)
          "
          ><template v-if="monthUnfinished.includes(current.count_no)"
            >历史原月仍需核对；不要对已结束原单重复过账或取消。</template
          ><template v-else>原月已无本单待解决事项；请返回原月复查，勿重复过账。</template></template
        >
      </p>
      <p v-if="current.changed_batch_ids?.length" class="fabric-row-error mb-3" role="alert">
        选中的批次账面有变化。{{
          current.status === 'PENDING'
            ? '请主管退回负责人，更新账面重盘后重提。'
            : allReversed
              ? '全部批次已冲销，请核实后从其他办理取消本单。'
              : reversedLines.length
                ? '原收已冲销，请确认移出失效批次后续盘。'
                : '请更新账面并重盘后再过账。'
        }}
      </p>
      <template v-if="!secondary"
        ><p v-if="current.business_date > today" role="status">已安排至下月，实际盘点日期到达后续办。本单尚未过账。</p>
        <div class="semi-setup-toolbar !px-0 !pt-0">
          <label v-if="editing"
            >盘点日期<Input
              v-model="current.business_date"
              type="date"
              :min="originalBusinessDate.slice(0, 7) + '-01'"
              :max="
                today.slice(0, 7) === originalBusinessDate.slice(0, 7)
                  ? today
                  : originalBusinessDate.slice(0, 7) +
                    '-' +
                    String(
                      new Date(
                        Number(originalBusinessDate.slice(0, 4)),
                        Number(originalBusinessDate.slice(5, 7)),
                        0,
                      ).getDate(),
                    ).padStart(2, '0')
              "
              :disabled="busy || !!commandRetry"
              aria-label="盘点日期"
          /></label>
          <p v-else>盘点日期 {{ current.business_date }}</p>
          <span class="text-muted-foreground"
            >负责人 {{ safe(current.owner_name || current.actor_name)
            }}<template v-if="current.owner_name && current.owner_name !== current.actor_name">
              · 建单人 {{ safe(current.actor_name) }}</template
            >
            · {{ formatBusinessDateTime(current.created_at) }}</span
          ><Button
            class="ml-auto"
            size="sm"
            variant="outline"
            :disabled="busy || loading || !!commandRetry"
            @click="load"
            >刷新原单</Button
          >
        </div>
        <div ref="editTable" class="semi-setup-table semi-count-edit-table">
          <table>
            <thead>
              <tr>
                <th>批次 / 仓位</th>
                <th>库存类型</th>
                <th>账面数量</th>
                <th>实盘数量</th>
                <th>差异</th>
                <th>差异原因</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="(line, index) in current.lines"
                :key="line.batch_id"
                :data-changed="current.changed_batch_ids?.includes(line.batch_id)"
              >
                <td>
                  <strong>{{ safe(semiBatchProduct(line.snapshot)) }}</strong
                  ><small>{{
                    [line.snapshot.item_code, line.snapshot.process_state, line.snapshot.lot]
                      .filter(Boolean)
                      .join(' · ')
                  }}</small>
                  <small
                    >{{ safe(line.snapshot.location_label)
                    }}<template v-if="line.snapshot.production_no">
                      · {{ safe(line.snapshot.production_no) }}</template
                    ></small
                  ><small>{{ batchIdentity(line.snapshot) }}</small>
                </td>
                <td data-label="库存状态">
                  {{ statusLabel(line.snapshot)
                  }}<small v-if="current.changed_batch_ids?.includes(line.batch_id)" class="fabric-row-error">{{
                    current.reversed_batch_ids?.includes(line.batch_id) ? '原收已冲销' : '账面已变化'
                  }}</small>
                </td>
                <td data-label="账面数量">{{ line.snapshot.quantity }} {{ safe(line.snapshot.unit) }}</td>
                <td v-if="editing" data-label="实盘数量">
                  <Input
                    v-model.trim="line.actual"
                    @keydown.enter="advance($event, index)"
                    inputmode="decimal"
                    maxlength="32"
                    :aria-label="`第 ${index + 1} 行实盘数量`"
                    :disabled="busy || !!commandRetry"
                  />
                </td>
                <td v-else data-label="实盘数量">
                  {{ line.actual || '—' }}<span class="semi-count-mobile-label"> {{ safe(line.snapshot.unit) }}</span>
                </td>
                <td data-label="差异">
                  {{ difference(line.actual, line.snapshot)
                  }}<span class="semi-count-mobile-label"> {{ safe(line.snapshot.unit) }}</span>
                </td>
                <td v-if="editing" data-label="差异原因">
                  <Input
                    v-if="hasDifference(line) || line.reason"
                    v-model.trim="line.reason"
                    @keydown.enter="advance($event, index)"
                    :aria-required="hasDifference(line)"
                    :placeholder="hasDifference(line) ? '请填写差异原因' : ''"
                    class="count-reason"
                    maxlength="1000"
                    :aria-label="`第 ${index + 1} 行差异原因`"
                    :disabled="busy || !!commandRetry"
                  />
                  <span v-else>{{ difference(line.actual, line.snapshot) === '—' ? '—' : '相符' }}</span>
                </td>
                <td v-else data-label="差异原因">{{ safe(line.reason) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <details class="semi-count-records">
          <summary>办理记录 · {{ current.events.length }} 次</summary>
          <ol class="semi-setup-empty !px-0" aria-label="盘点办理记录">
            <li v-for="(event, index) in current.events" :key="index">
              {{ actionNames[event.action] }} ·
              {{ event.before_status ? labels[event.before_status as keyof typeof labels] + ' → ' : ''
              }}{{ event.after_status ? labels[event.after_status as keyof typeof labels] : '' }} ·
              {{ safe(event.actor_name) }} · {{ formatBusinessDateTime(event.at)
              }}<template v-if="event.reason"> · {{ safe(event.reason) }}</template>
              <small v-for="line in event.removed_lines" :key="line.batch_id"
                >已冲销移出 · {{ semiBatchProduct(line.snapshot) }} · {{ batchIdentity(line.snapshot) }} ·
                {{ line.snapshot.location_label }} · 原实盘
                {{ line.actual === '' ? '未填' : line.actual + line.snapshot.unit }} {{ line.reason }}</small
              >
            </li>
          </ol>
        </details>
        <section v-if="mayPost && varianceCount" class="semi-count-post-review" aria-label="过账前核对">
          <label class="semi-setup-check"
            ><input v-model="pendingReview" type="checkbox" :disabled="busy || !!commandRetry" /><span
              >差因尚未处理完，过账后待复核</span
            ></label
          >
          <label class="semi-setup-check"
            ><input
              v-model="confirmPosting"
              type="checkbox"
              :disabled="!!current.changed_batch_ids?.length || busy || !!commandRetry"
            /><span>已核对实盘数量、日期和差异原因</span></label
          >
        </section>
      </template>
      <section
        v-if="secondary"
        ref="actionPanel"
        tabindex="-1"
        class="semi-count-action-panel"
        :aria-label="secondaryTitle[secondary]"
      >
        <h3>{{ secondaryTitle[secondary] }}</h3>
        <p>
          原盘点单 {{ current.count_no }} · {{ current.business_date }} · {{ labels[current.status] }} ·
          {{ current.lines.length }} 批。<template v-if="secondary === 'MENU'"
            >按本单状态选择下一步，不改变已填实盘。</template
          >
        </p>
        <div v-if="secondary === 'MENU'" class="semi-count-other-options">
          <Button
            v-if="editing && !current.changed_batch_ids?.length"
            variant="outline"
            @click="openSecondary('REFRESH')"
            >更新账面并重盘</Button
          >
          <Button v-if="mayManage && current.status === 'DRAFT'" variant="outline" @click="openSecondary('HANDOVER')"
            >转交盘点</Button
          >
          <Button v-if="mayDefer" variant="outline" @click="openSecondary('DEFER')">未实盘延期至下月</Button>
          <Button v-if="editing" variant="destructive" @click="openSecondary('CANCEL')">取消盘点</Button>
        </div>
        <template v-if="secondary === 'CANCEL'"
          ><p>取消只结束本盘点单，不调整库存。原单及原因留痕。</p>
          <label
            >取消原因（必填）<Input
              v-model.trim="cancelReason"
              aria-label="取消原因"
              :disabled="busy || !!commandRetry" /></label
        ></template>
        <template v-if="secondary === 'REFRESH'"
          ><p>只更新本单原范围内账面；清空已变批次实盘和原因，未变批次的当前填写保留。不调整库存。</p>
          <div v-if="reversedLines.length" class="fabric-row-error">
            <strong>以下 {{ reversedLines.length }} 批原收已冲销，确认后移出本单并保留记录。</strong>
            <p v-for="line in reversedLines" :key="line.batch_id">
              {{ semiBatchProduct(line.snapshot) }} · {{ batchIdentity(line.snapshot) }} ·
              {{ line.snapshot.location_label }} · 原账面 {{ line.snapshot.quantity }} {{ line.snapshot.unit }}
            </p>
            <p v-if="allReversed">没有可续盘批次，请返回并从其他办理取消本单。</p>
          </div>
          <p v-if="(current.changed_batch_ids?.length || 0) > reversedLines.length">
            另有 {{ (current.changed_batch_ids?.length || 0) - reversedLines.length }} 批账面变化，更新后须重新实盘。
          </p></template
        >
        <template v-if="secondary === 'HANDOVER'">
          <p>转交后由新负责人续填，已保存的实盘和原因保留。</p>
          <div v-if="mayManage && current.status === 'DRAFT'" class="semi-setup-toolbar !px-0">
            <SemiAssigneeSelect
              v-model="targetId"
              @selected="targetName = $event"
              label="转交对象"
              :exclude="current.owner_id"
              :lookup="api.assignees"
              :disabled="busy"
              :retry="!!commandRetry"
            />

            <label
              >转交原因（必填）<Input
                v-model.trim="secondaryReason"
                aria-label="办理原因（转交）"
                :disabled="busy || !!commandRetry"
            /></label></div
        ></template>
        <template v-if="secondary === 'RETURN'"
          ><p>待主管确认的盘点退回原负责人；库存不调整。</p>
          <label>退回原因（必填）<Input v-model.trim="secondaryReason" :disabled="busy || !!commandRetry" /></label
        ></template>
        <template v-if="secondary === 'DEFER'"
          ><label class="semi-setup-check"
            ><input
              type="checkbox"
              v-model="confirmedDefer"
              :disabled="busy || !!commandRetry"
            />确认本单确实未实盘，延期至下月（不调整库存）</label
          ><label>延期原因（必填）<Input v-model.trim="secondaryReason" :disabled="busy || !!commandRetry" /></label
        ></template>
        <template v-if="secondary === 'REVIEW'"
          ><p>只补复核结论、保留原已过账数量和签版。</p>
          <label>复核结论（必填）<Input v-model.trim="secondaryReason" :disabled="busy || !!commandRetry" /></label
        ></template>
      </section>
      <p v-if="commandRetry" role="status">
        上次提交 · {{ actionNames[commandRetry.action] }} · {{ commandRetry.business_date
        }}<template v-if="commandRetry.action === 'POST'">
          · {{ commandRetry.review_pending ? '待复核' : '无需复核' }}</template
        ><template v-if="commandRetry.action === 'HANDOVER'">
          · 对象 {{ targetName || '原接收人' }} · {{ commandRetry.reason }}</template
        >
      </p>
      <p v-if="current.review_pending" role="status">
        已过账待复核，库存已调整；{{
          protectedMonth ? '锁后只允许主管追加复核结论，不改签版及实物。' : '不额外占用批次或影响数量月结。'
        }}
      </p>
      <p v-if="current.deferrals?.length && editing" role="status">
        延期月份为计划归属；请确认本次实际盘点日期后提交。
      </p>
      <p v-for="d in current.deferrals" :key="d.from_month">
        延期 {{ d.from_month }} → {{ d.to_month }} · {{ d.reason }} · {{ d.actor_name }}
      </p>
      <p v-if="current.review_conclusion">复核结论：{{ current.review_conclusion }}</p>

      <template v-if="editing || mayPost || mayManage || mayReview || formError || commandRetry" #actions>
        <div class="semi-setup-dialog-actions">
          <p v-if="formError" class="fabric-row-error" role="alert">{{ safe(formError) }}</p>
          <Button v-if="commandRetry" :disabled="busy" @click="act(commandRetry.action)">用原内容重试</Button>
          <template v-else-if="secondary">
            <Button variant="outline" :disabled="busy" @click="backToCount">返回实盘</Button>
            <span v-if="secondary === 'CANCEL' && !cancelReason" role="status">请填写取消原因</span>
            <span
              v-else-if="['HANDOVER', 'RETURN', 'DEFER', 'REVIEW'].includes(secondary) && !secondaryReason"
              role="status"
              >请填写本次办理原因或结论</span
            >
            <Button
              variant="destructive"
              v-if="secondary === 'CANCEL' && editing"
              :disabled="!cancelReason || busy"
              @click="act('CANCEL')"
              >确认取消</Button
            >
            <Button
              variant="destructive"
              v-if="secondary === 'REFRESH' && editing"
              :disabled="busy || allReversed"
              @click="act('REFRESH')"
              >{{ reversedLines.length ? '确认移出已冲销批次并更新账面' : '确认更新账面并重盘' }}</Button
            >
            <Button
              v-if="secondary === 'HANDOVER' && mayManage && current.status === 'DRAFT'"
              :disabled="busy || !targetId || !actionReason"
              @click="act('HANDOVER')"
              >确认转交</Button
            >
            <Button
              variant="destructive"
              v-if="secondary === 'RETURN' && mayManage && current.status === 'PENDING'"
              :disabled="busy || !secondaryReason"
              @click="act('RETURN')"
              >确认退回负责人</Button
            >
            <Button
              variant="destructive"
              v-if="secondary === 'DEFER' && mayDefer"
              :disabled="busy || !secondaryReason || !confirmedDefer"
              @click="act('DEFER')"
              >确认延期至下月</Button
            >
            <Button
              v-if="secondary === 'REVIEW' && mayReview"
              :disabled="busy || !secondaryReason"
              @click="act('REVIEW')"
              >保存复核结论</Button
            >
          </template>
          <template v-else>
            <span v-if="postingHint" class="semi-count-post-hint" role="status">{{ postingHint }}</span>
            <Button
              v-if="mayOther"
              id="semi-count-other-actions"
              variant="outline"
              :disabled="busy"
              @click="openSecondary('MENU')"
              >其他办理</Button
            >
            <Button
              v-if="editing && current.changed_batch_ids?.length && !allReversed"
              variant="outline"
              :disabled="busy"
              @click="openSecondary('REFRESH')"
              >{{ reversedLines.length ? '核对已冲销批次' : '更新账面并重盘' }}</Button
            >
            <Button v-if="editing" variant="outline" :disabled="busy || !current.business_date" @click="act('SAVE')"
              >保存实盘草稿</Button
            >
            <Button
              v-if="mayManage && current.status === 'PENDING'"
              id="semi-count-return"
              variant="destructive"
              @click="openSecondary('RETURN')"
              >退回负责人</Button
            >
            <Button
              v-if="mayPost"
              :disabled="!postingChecked || !!lineProblem || !!current.changed_batch_ids?.length || busy"
              @click="act('POST')"
              >确认过账</Button
            >
            <Button
              v-if="maySubmit"
              :disabled="busy || !!lineProblem || !!current.changed_batch_ids?.length"
              @click="act('SUBMIT')"
              >提交主管确认</Button
            >
            <Button v-if="mayReview" id="semi-count-review" @click="openSecondary('REVIEW')">登记复核结论</Button>
          </template>
        </div>
      </template>
    </WarehouseDetailDialog>
  </div>
</template>

<style scoped>
.semi-count-records {
  margin: 14px 0;
  font-size: 13px;
}
.semi-count-records summary {
  cursor: pointer;
  color: var(--primary);
  font-weight: 550;
}
.semi-count-action-panel {
  padding: 14px;
  border: 1px solid var(--border);
  border-radius: 8px;
  display: grid;
  gap: 12px;
  margin: 10px 0;
  background: var(--card);
  outline: none;
}
.semi-count-action-panel h3 {
  font-weight: 650;
  font-size: 17px;
}
.semi-count-action-panel label {
  display: grid;
  gap: 5px;
}
.semi-count-action-panel .semi-setup-check {
  display: flex;
  align-items: center;
  gap: 8px;
}
.semi-count-post-review {
  display: grid;
  gap: 8px;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--card);
}
.semi-count-post-tip {
  font-size: 13px;
  color: var(--muted-foreground);
  margin: 0;
  line-height: 1.5;
}
.semi-count-post-review .semi-setup-check {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  line-height: 1.5;
  min-width: 0;
}
.semi-count-post-review input[type='checkbox'] {
  flex: 0 0 16px;
  width: 16px;
  height: 16px;
  margin: 2px 0 0;
}
.semi-count-post-review .semi-setup-check span {
  min-width: 0;
  overflow-wrap: anywhere;
}
.semi-count-post-hint {
  flex: 1 1 220px;
  min-width: 0;
  margin-right: auto;
  line-height: 1.4;
  overflow-wrap: anywhere;
  font-size: 13px;
  color: var(--muted-foreground);
}
.semi-count-other-options {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.semi-count-action-panel :is(input, select) {
  scroll-margin: 14px;
}
@media (max-width: 650px) {
  .semi-count-post-hint {
    flex-basis: 100%;
  }
  .semi-count-other-options {
    display: grid;
    grid-template-columns: 1fr;
  }
  .semi-count-action-panel {
    padding: 10px;
  }
}
</style>
