<script setup lang="ts">
import { createRandomUuid } from '@/lib/randomUuid'
import {
  computed,
  provide,
  ref,
  shallowRef,
  watch,
  onMounted,
  onBeforeUnmount,
  nextTick,
  defineAsyncComponent,
} from 'vue'
import {
  RouterLink,
  useRoute,
  useRouter,
  onBeforeRouteLeave,
  onBeforeRouteUpdate,
} from 'vue-router'
import { isAxiosError } from 'axios'
import {
  ArrowLeft,
  Upload,
  Download,
  Printer,
  Send,
  ChevronDown,
  CalendarDays,
  Search,
  SlidersHorizontal,
  Columns3,
  Bookmark,
  Plus,
  RefreshCw,
  Undo2,
  Clock3,
  MoveRight,
  Check,
  X,
  LockKeyhole,
  ArrowUpDown,
  GitCompareArrows,
  FileCheck2,
  FileSpreadsheet,
  ChartGantt,
  ChartNoAxesCombined,
  TableProperties,
  Table2,
  Settings2,
  CheckCheck,
  Archive,
  Layers3,
  Truck,
  ClipboardPenLine,
  Wrench,
} from '@lucide/vue'
import { http, getApiErrorMessage } from '@/lib/http'
import {
  api,
  revision,
  queryBoard,
  plants,
  format,
  time,
  loadPrefs,
  savePrefs,
  prefs,
  pending,
  states,
  matchFilter,
  raw,
  rateCode,
  preparationMinutes,
  sum,
  quantities,
  parts,
  shifts,
  type Mode,
  type Line,
  type Board,
  type Floor,
  type Entry,
  type Preferences,
  type Trial,
  type Move,
} from './model'
import {
  blockers,
  conciseRows,
  confirmedDelays,
  deliveryDays,
  exception,
  needsQueue,
  priorSlot,
  productionImpact,
  recordTotals,
  releaseDiff,
  publicationStatus,
  reportable,
  roster,
  shiftCoverage,
  submission,
  type Estimate,
} from './workflow'
import { delayText } from './delivery'
import OrderTrial from './OrderTrial.vue'
import CheckAdvice from './CheckAdvice.vue'
import { productionHistory, releaseChecks, outputChecks } from './productionChecks'
import CatalogPanel from './CatalogPanel.vue'
import ReviewPanel from './ReviewPanel.vue'
import DeskTasks from './DeskTasks.vue'
import ToolPriority from './ToolPriority.vue'
import QuickShift from './QuickShift.vue'
import ReleaseReview from './ReleaseReview.vue'
import ScheduleReset from './ScheduleReset.vue'
import { lastOutputs, quickBatch, sameTask, type LastOutput } from './desk'
import OrderProgress from './OrderProgress.vue'
import PaceList from './PaceList.vue'
import JointReview from './JointReview.vue'
import { useJointTrial, matchesReceipt, jointHintKey } from './joint'
import { currentPace, paceKey, paceLabels } from './pace'
import { trialLabels, type RunOption } from './changeover'
import PlanGrid from './PlanGrid.vue'
import ShiftComparison from './ShiftComparison.vue'
import ShiftWorkbook from './ShiftWorkbook.vue'
import ShiftReturn from './ShiftReturn.vue'
import CapacityView from './CapacityView.vue'
import { checkSheet, sendSheet, matchesBoard, type SheetBatch } from './shiftSheet'
import type { TimelineView } from './timeline'
import type { ShiftAddress, ComparisonLocation } from './shiftComparison'
import RecordPanel from './RecordPanel.vue'
import Exchange from './Exchange.vue'
import Operations from './Operations.vue'
import FloorSchedule from './FloorSchedule.vue'
import { allMachines, enterFloor, returnToDesk } from './machineLink'
import './center.css'
import './workflow.css'
import './delivery.css'
import './assistance.css'
import './desk.css'
import './overview.css'
import './pace.css'
import './joint.css'
import './attention.css'
const MachineLabels = defineAsyncComponent(() => import('./MachineLabels.vue'))
const props = defineProps<{ factory: string }>()
const f = props.factory,
  root = api(f),
  route = useRoute(),
  router = useRouter()
const tabs: Mode[] = ['排单', '产量登记', '换模安排', '外发跟踪', '已完工', '基础资料']
const icons = [Table2, ClipboardPenLine, Wrench, Truck, Archive, Settings2]
const isFloor = computed(
  () => route.query.view === 'floor' || Object.hasOwn(route.query, 'machine'),
)
const mode = ref<Mode>(isFloor.value ? '换模安排' : '排单')
const machineView = computed(() => mode.value === '换模安排' && route.query.machine !== undefined)
const deskMode = ref<Mode>('排单')
let floorOrigin: Mode | undefined
let requestedDesk: Mode | undefined
const clearDestination = router.afterEach((_to, _from, failure) => {
  if (failure || isFloor.value) requestedDesk = undefined
})
onBeforeUnmount(clearDestination)
const tabName = (t: Mode) => (t === '排单' ? '生产排期' : t === '换模安排' ? '现场换模' : t)
const backLabel = computed(() => (machineView.value ? '全部机台' : tabName(deskMode.value)))
function backFromFloor() {
  if (machineView.value) allMachines(router, f)
  else void changeMode(deskMode.value)
}
const labelMachine = ref('')
const shift = ref('白班'),
  allJobs = ref(false),
  scope = ref('当前及下一单')
const more = ref(false),
  toolsOpen = ref(false)
const chosenRating = ref(''),
  chosenMachine = ref(''),
  catalogQuery = ref(''),
  showPending = ref(false)
const trialIds = ref<string[]>([]),
  initialRun = shallowRef<RunOption>(),
  compareOnOpen = ref(false),
  newImport = ref(false),
  fromOrders = ref(false),
  acknowledged = ref(false)
const undoEntries = shallowRef<Entry[][]>([])
const report = computed(() => mode.value === '产量登记'),
  completed = computed(() => mode.value === '已完工'),
  archived = ref(false),
  gridMode = computed(() => mode.value === '排单' || report.value || completed.value)
const board = shallowRef<Board>(),
  latestClosed = shallowRef<Board['shift']>(),
  floor = shallowRef<Floor>(),
  error = ref(''),
  entryError = ref(''),
  info = ref(''),
  busy = ref(false),
  stale = ref(false),
  loading = ref(false)
const livePace = computed(() => currentPace(board.value, latestClosed.value, stale.value))
provide(paceKey, livePace)
const panel = ref(''),
  active = ref(''),
  date = ref(''),
  focusTab = ref('详情'),
  selection = ref<string[]>([]),
  entries = ref<Entry[]>([]),
  trial = shallowRef<Trial>(),
  timeline = ref(false)
const resetPanel = '清空与恢复排期'
function openJoint() {
  if (panel.value === '订单进度') fromOrders.value = true
  panel.value = '联合试排'
}
const filter = ref<Preferences>(prefs()),
  scheme = ref(''),
  views = ref<Record<string, Preferences>>({}),
  actionMenu = ref(''),
  grid = ref<InstanceType<typeof PlanGrid>>()
const pendingCounts = computed(() => !!entries.value.length || !!grid.value?.hasInput)
const joint = useJointTrial(
  computed(() => (mode.value === '排单' && livePace.value ? board.value : undefined)),
  trialFailed,
  pendingCounts,
)
provide(jointHintKey, {
  plan: joint.automatic,
  computing: joint.computing,
  open: openJoint,
})
const shown = shallowRef<Line[]>([])
const key = computed(() => ['ic1', board.value?.actor, f, mode.value].join(':'))
const stats = computed(() => board.value?.rows.filter((r) => r.status !== '已归档') || [])
const hasArchives = computed(() => board.value?.rows.some((r) => r.status === '已归档'))
const shops = computed(
  () => [...new Set(board.value?.machines.map((m) => m.workshop).filter(Boolean))] as string[],
)
const machines = computed(
  () =>
    board.value?.machines.filter(
      (m) => !filter.value.workshop || m.workshop === filter.value.workshop,
    ) || [],
)
const byId = computed(() => new Map(board.value?.rows.map((r) => [r.id, r])))
const identifiers = computed(() => trialLabels(stats.value))
const progressLabels = computed(() => paceLabels(board.value?.rows ?? []))
function taskLabel(id: string) {
  const r = byId.value.get(id)
  return [r?.bill, r?.mold, r?.name, identifiers.value.get(id), r?.color, r?.material]
    .filter(Boolean)
    .join(' ')
}
const target = computed(() => byId.value.get(active.value))
const localShots = computed(() => board.value?.shots.filter((s) => s.factory === f) || [])
const checks = computed(() => new Map(board.value?.shiftChecks?.map((item) => [item.id, item])))
const quick = shallowRef<{
  origin: LastOutput
  actor: string
  day: string
  shift: string
}>()
const quickText = ref('')
const cells = computed(() => board.value && lastOutputs(board.value))
const liveCell = computed(() => {
  const saved = quick.value,
    b = board.value
  if (
    !saved ||
    !b ||
    b.actor !== saved.actor ||
    b.shift.day !== saved.day ||
    b.shift.shift !== saved.shift ||
    latestClosed.value?.day !== saved.day ||
    latestClosed.value?.shift !== saved.shift
  )
    return
  const cell = cells.value?.get(saved.origin.row.id)
  if (cell && sameTask(saved.origin.row, cell.row)) return cell
})
const sheetBatch = shallowRef<SheetBatch>()
const sheetChanged = computed(
  () => !!sheetBatch.value && (!board.value || !matchesBoard(sheetBatch.value, board.value)),
)
function openSheet() {
  dismiss()
  panel.value = '班产表'
}
function stageSheet(batch: SheetBatch) {
  if (
    !report.value ||
    panel.value !== '班产表' ||
    !board.value ||
    !matchesBoard(batch, board.value) ||
    pendingCounts.value
  )
    return
  sheetBatch.value = batch
  askAction('progress')
}
async function retrySheet() {
  const saved = sheetBatch.value
  if (!saved || busy.value || loading.value) return
  error.value = ''
  busy.value = true
  try {
    await load()
    if (!alive || sheetBatch.value !== saved || !board.value || stale.value) return
    if (saved.actor !== board.value.actor || saved.factory !== board.value.factory) return dismiss()
    const next = await checkSheet(saved.file, board.value)
    if (alive && sheetBatch.value === saved && matchesBoard(next, board.value))
      sheetBatch.value = next
  } catch (e) {
    if (alive && !clearDenied(e)) {
      trialFailed(e)
      fail(e)
    }
  } finally {
    busy.value = false
  }
}
const previewBatch = computed(() => {
  if (sheetBatch.value) return sheetChanged.value ? [] : sheetBatch.value.batch
  if (!quick.value) return entries.value
  return board.value && liveCell.value
    ? quickBatch(board.value, liveCell.value, quickText.value)
    : []
})
function quickOutput(row: Line) {
  const b = board.value,
    origin = cells.value?.get(row.id)
  if (!b || !origin || loading.value || busy.value || stale.value) return
  if (entries.value.length || grid.value?.hasInput) {
    notice('请先在产量登记核对未确认的班产')
    return
  }
  quick.value = { origin, actor: b.actor, ...b.shift }
  quickText.value = origin.actual == null ? '' : String(origin.actual)
  panel.value = '核对上一班'
}
function openShiftTask() {
  const missing = board.value?.shiftChecks
  const one = missing?.length === 1 && cells.value?.get(missing[0]!.id)
  if (one && one.pending && !entries.value.length && !grid.value?.hasInput)
    return quickOutput(one.row)
  void reviewShift()
}
function confirmQuick() {
  if (
    !quick.value ||
    !liveCell.value ||
    loading.value ||
    busy.value ||
    !previewReady.value ||
    stale.value
  )
    return
  void action('progress', { entries: submission(previewBatch.value) })
}
const reviewView = shallowRef<{
  prefs: Preferences
  all: boolean
  day: string
  shift: string
}>()
const reviewing = computed(() => !!reviewView.value && report.value)
function endReview(restoreDate = true) {
  const prev = reviewView.value
  if (!prev) return
  reviewView.value = undefined
  filter.value = prev.prefs
  allJobs.value = prev.all
  if (restoreDate) {
    date.value = prev.day
    useShift(prev.shift)
  } else useShift(shift.value)
}
async function reviewShift() {
  if (grid.value?.hasInvalid || stale.value || busy.value || loading.value) return
  if (reviewing.value) return endReview()
  if (!report.value) await changeMode('产量登记')
  const b = board.value
  if (!report.value || !b?.shiftChecks?.length || stale.value) return
  reviewView.value = {
    prefs: filter.value,
    all: allJobs.value,
    day: date.value,
    shift: shift.value,
  }
  allJobs.value = false
  selection.value = []
  filter.value = prefs(true)
  date.value = b.shift.day
  useShift(b.shift.shift)
  await nextTick()
  if (reviewing.value) await grid.value?.nextBlank(b.shift.shift === '白班' ? 'day' : 'night')
}
function otherStation(entry: Entry, row?: Line) {
  if (!row || entry.day !== board.value?.shift.day || entry.shift !== board.value.shift.shift)
    return ''
  const machines = checks.value.get(row.id)?.machines
  return machines && (machines.length > 1 || machines[0] !== row.machine) ? machines.join('、') : ''
}
const confirmedQty = computed(() => quantities(localShots.value, date.value))
const reportedPair = computed(() => {
  const values = shifts.map((name) => {
    const shots = localShots.value.filter((s) => s.day === date.value && s.shift === name)
    return shots.length ? sum(shots.map((s) => s.qty)) : undefined
  })
  return values.some((v) => v != null) ? values : []
})
const shiftRoster = computed(() =>
  board.value ? roster(board.value, date.value, shift.value) : new Set<string>(),
)
const inShift = computed(() =>
  board.value?.rows.some((r) => reportable(r) && shiftRoster.value.has(r.id)),
)
const exceptions = computed(() => (board.value ? blockers(board.value) : []))
const affected = computed(() => new Set(exceptions.value.flatMap((x) => x.rows.map((r) => r.id))))
const riskOnly = ref(false)
const nearOnly = ref(false)
const orderQuery = ref('')
const paceView = ref(false)
const focusDelivery = shallowRef<Line[]>()
function progressByOrder(risks = false, focus?: Line[], pace = false, near = false, query = '') {
  nearOnly.value = near
  orderQuery.value = query
  paceView.value = pace
  focusDelivery.value = focus
  riskOnly.value = risks
  panel.value = '订单进度'
}
function findOrder(event?: KeyboardEvent) {
  const query = filter.value.query.trim()
  if (mode.value === '排单' && query && !event?.isComposing)
    progressByOrder(false, undefined, false, false, query)
}
function showPool() {
  dismiss()
  if (!poolReturn.value) togglePool()
}
const publication = computed(() => board.value && publicationStatus(board.value))
// An isolated preview can label a QR landing page without requesting a planning board.
const demoSite = !!document.querySelector('meta[name="injection-center-demo"][content="synthetic"]')
const sourceLabel = computed(
  () => board.value?.source?.split(' · ')[1] || (demoSite ? '示例数据' : ''),
)
const versionInfo = computed(() =>
  board.value
    ? '草稿 V' +
      board.value.version +
      (board.value.releases ? ' · 已发布 V' + board.value.releases : ' · 尚未发布')
    : '',
)
const activeFilters = computed(() => {
  const p = filter.value
  return [
    p.workshop,
    p.machine,
    p.state === '全部' ? '' : p.state,
    p.filters.length ? p.filters.length + ' 条条件' : '',
    mode.value === '排单' && scope.value === '只看异常' ? '只看异常' : '',
  ]
    .filter(Boolean)
    .join(' · ')
})
function clearFilters() {
  Object.assign(filter.value, {
    workshop: '',
    machine: '',
    state: '全部',
    filters: [],
  })
  if (scope.value === '只看异常') scope.value = '完整排期'
}
const release = computed(() =>
  board.value ? releaseDiff(board.value, selection.value) : undefined,
)
const historyIndex = computed(() => board.value && productionHistory(board.value))
const standards = computed(() =>
  historyIndex.value && release.value
    ? releaseChecks(historyIndex.value, release.value.chosen)
    : [],
)
const unusualOutputs = computed(() =>
  historyIndex.value
    ? outputChecks(historyIndex.value, previewBatch.value).map((c) => ({
        ...c,
        reason:
          c.row.bill +
          ' · ' +
          c.entry.day +
          ' ' +
          c.entry.shift +
          ' 共 ' +
          format(c.total) +
          ' 啤。' +
          c.reason,
      }))
    : [],
)
const lastComparison = shallowRef<ComparisonLocation>()
function returnToQuantity(spot: ComparisonLocation) {
  if (stale.value || loading.value || busy.value || grid.value?.hasInvalid) return
  lastComparison.value = spot
  void locateShift(spot)
}
watch([date, shift, () => board.value?.actor], ([day, crew, actor], prior) => {
  const spot = lastComparison.value
  if (spot && (spot.day !== day || spot.shift !== crew || actor !== prior[2]))
    lastComparison.value = undefined
})
async function revisitOutput(i: number) {
  const e = unusualOutputs.value[i]?.entry
  if (e) await locateShift(e)
}
async function locateShift(e: ShiftAddress) {
  const source = byId.value.get(e.id)
  if (!source || !reportable(source) || busy.value || !board.value || grid.value?.hasInvalid) return
  dismiss()
  if (!report.value) await changeMode('产量登记')
  if (
    reviewing.value &&
    (!checks.value.has(e.id) ||
      e.day !== board.value?.shift.day ||
      e.shift !== board.value?.shift.shift)
  )
    endReview(false)
  date.value = e.day
  useShift(e.shift)
  if (!filtered.value.some((r) => r.id === e.id)) {
    clearFilters()
    filter.value.query = ''
    if (!reviewing.value) allJobs.value = true
  }
  await nextTick()
  await grid.value?.focusQuantity(e.id, e.shift === '夜班' ? 'night' : 'day')
}
const overview = computed(
  () => mode.value === '排单' && scope.value === '当前及下一单' && !timeline.value,
)
const expandedMachines = ref(new Set<string>())
const timeView = ref<TimelineView>({ day: '' })
const poolCount = computed(() => stats.value.filter(needsQueue).length)
const poolReturn = shallowRef<{
  filter: Preferences
  scope: string
  timeline: boolean
  top: number
  version?: number
  checked: string[]
}>()
function togglePool() {
  const saved = poolReturn.value
  if (saved) {
    poolReturn.value = undefined
    filter.value = saved.filter
    scope.value = saved.scope
    timeline.value = saved.timeline
    // A temporary visit must not silently widen a checked publication. Never
    // restore old selections after a draft change or a switch of identity.
    selection.value = board.value?.version === saved.version ? saved.checked : []
    nextTick(() => grid.value?.scroll(saved.top))
  } else {
    poolReturn.value = {
      filter: filter.value,
      scope: scope.value,
      timeline: timeline.value,
      top: grid.value?.top() || 0,
      version: board.value?.version,
      checked: [...selection.value],
    }
    selection.value = []
    filter.value = { ...prefs(), state: '待排' }
    scope.value = '完整排期'
    timeline.value = false
    toolsOpen.value = false
  }
}
function showPlan(name: string) {
  if (poolReturn.value) togglePool()
  scope.value = name
  toolsOpen.value = false
}
const dayQty = computed(() =>
  entries.value.length
    ? quantities(localShots.value, date.value, entries.value)
    : confirmedQty.value,
)
const draft = computed(() => {
  const m: Record<string, number> = {}
  for (const i of sheetBatch.value?.batch ?? entries.value) m[i.id] = (m[i.id] || 0) + i.qty
  return m
})
const coverage = computed(() =>
  shiftCoverage(shown.value, date.value, shift.value, confirmedQty.value, entries.value),
)
const estimated = shallowRef<Record<string, Estimate>>({})
const recentDelays = shallowRef<{
  version: number
  catalog?: number
  actor: string
  rows: Map<string, number>
}>()
const recent = computed(() => {
  const last = recentDelays.value
  const b = board.value
  return last &&
    b &&
    last.actor === b.actor &&
    last.version === b.version &&
    last.catalog === b.catalogVersion &&
    last.rows.size
    ? last.rows
    : undefined
})
const recentOrderCount = computed(
  () =>
    new Set(
      [...(recent.value?.keys() || [])].map((id) => {
        const row = byId.value.get(id)
        return row?.owner + '|' + row?.bill
      }),
    ).size,
)
function reviewBatch() {
  if (!recent.value || entries.value.length || grid.value?.hasInput || stale.value) return
  progressByOrder()
}
const estimateMessage = ref('')
const estimating = ref(false)
const retryEstimate = ref(0)
const previewReady = computed(
  () =>
    !stale.value &&
    !estimating.value &&
    previewBatch.value.length > 0 &&
    previewBatch.value.every((e) => !!estimated.value[e.id]),
)
const impact = computed(() =>
  productionImpact(
    byId.value,
    estimated.value,
    quick.value ? Object.fromEntries(previewBatch.value.map((e) => [e.id, e.qty])) : draft.value,
  ),
)
const impactSummary = computed(() => {
  const d = impact.value
  return (
    [
      d.earlier && d.earlier + ' 条提前',
      d.later && d.later + ' 条推迟',
      d.onTime && d.onTime + ' 条恢复按期',
      d.risk && d.risk + ' 条交期需留意',
    ]
      .filter(Boolean)
      .join(' · ') || d.following.length + ' 条变化'
  )
})
const batchRows = computed(() => {
  const batch = previewBatch.value
  const last = new Map(batch.map((entry, i) => [entry.id, i]))
  return batch.map((entry, i) => {
    const row = byId.value.get(entry.id)
    const result = last.get(entry.id) === i ? estimated.value[entry.id] : undefined
    const from = priorSlot(row, result)?.end,
      to = result?.slot?.end
    const changed = result && result.left > 0 && time(from) !== time(to)
    return { entry, row, result, changed, from, to }
  })
})
watch(
  [
    previewBatch,
    () => board.value?.version,
    () => board.value?.catalogVersion,
    stale,
    retryEstimate,
    () => board.value?.actor,
  ],
  ([batch, version], _, cleanup) => {
    estimated.value = {}
    estimating.value = false
    estimateMessage.value = ''
    if (!batch.length || version == null) return
    if (stale.value) {
      estimateMessage.value = '排期已更新，请刷新后核对产量。'
      return
    }
    estimating.value = true
    estimateMessage.value = '正在试算完工时间…'
    const controller = new AbortController()
    const delayId = window.setTimeout(async () => {
      try {
        const { data } = await http.post<Record<string, Estimate>>(
          root + '/progress-preview',
          {
            version,
            catalogVersion: board.value?.catalogVersion || 0,
            entries: submission(batch),
            withBaseline: true,
          },
          { signal: controller.signal, timeout: 15000 },
        )
        if (controller.signal.aborted) return
        if (!batch.every((e) => data?.[e.id] && typeof data[e.id]!.left === 'number'))
          throw new Error('未收到完整的本批产量结果。')
        estimated.value = data
        const d = impact.value
        estimateMessage.value = [
          '未确认试算',
          d.finished && d.finished + ' 条自动完工',
          d.reopened && d.reopened + ' 条恢复欠数',
          d.following.length ? '另有 ' + d.following.length + ' 条排期变化' : '后续排期无变化',
        ]
          .filter(Boolean)
          .join(' · ')
      } catch (e) {
        if (controller.signal.aborted) return
        trialFailed(e)
        estimateMessage.value = '未能试算 · ' + getApiErrorMessage(e)
      } finally {
        if (!controller.signal.aborted) estimating.value = false
      }
    }, 180)
    cleanup(() => {
      window.clearTimeout(delayId)
      controller.abort()
    })
  },
  { deep: true },
)
const displayRows = computed(() => {
  const rows = board.value?.rows || []
  if (!report.value || !entries.value.length) return rows
  return rows.map((r) => {
    const add = draft.value[r.id]
    const result = estimated.value[r.id]
    if (result) return { ...r, ...result }
    if (add)
      return {
        ...r,
        done: r.done + add,
        left: r.left - add,
        slot: undefined,
        kg: undefined,
        value: undefined,
      }
    return r
  })
})
const projection = computed(() => new Map(displayRows.value.map((r) => [r.id, r])))
const printable = computed(() => shown.value.flatMap((r) => byId.value.get(r.id) ?? []))
const choices = computed(() =>
  Object.keys(board.value?.labels || {}).filter(
    (k) => !['handDay', 'handNight', 'handNote', 'sign', 'id'].includes(k),
  ),
)
const summary = computed(() => ({
  count: shown.value.length,
  done: sum(shown.value.map((x) => x.done)),
  left: sum(shown.value.map((x) => Math.max(0, x.left))),
}))
const filtered = computed(() => {
  const p = filter.value,
    q = p.query.trim().toLowerCase(),
    station = new Map(machines.value.map((m) => [m.id, m]))
  // Keep the paper's row order until the batch is confirmed, including during a preview.
  const confirmed = confirmedQty.value
  const rows = board.value?.rows || []
  // Search every position, including jobs beyond the next changeover.
  const subset =
    mode.value === '排单' &&
    timeline.value &&
    scope.value === '当前及下一单' &&
    !q &&
    !p.filters.length &&
    p.state === '全部'
  return (subset ? conciseRows(rows) : rows).filter((r) => {
    if (completed.value) {
      if (archived.value ? r.status !== '已归档' : r.left > 0 || r.status === '已归档') return false
    } else if (report.value) {
      if (!reportable(r)) return false
      if (reviewing.value) {
        if (!checks.value.has(r.id)) return false
      } else if (!allJobs.value && !q) {
        if (inShift.value && !shiftRoster.value.has(r.id)) return false
        if (r.left <= 0 && !confirmed.has(r.id + shift.value)) return false
      }
    } else if (r.status === '已归档' || r.left <= 0) return false
    if (
      mode.value === '排单' &&
      scope.value === '只看异常' &&
      !exception(r) &&
      !affected.value.has(r.id)
    )
      return false
    if ((p.workshop && !station.has(r.machine)) || (p.machine && p.machine !== r.machine))
      return false
    const ok =
      p.state === '全部' ||
      (p.state === '待核'
        ? pending(r) || !!(r.left > 0 && r.rating && !board.value?.rates[rateCode(r.rating)])
        : p.state === '待排'
          ? needsQueue(r)
          : p.state === '交期风险'
            ? mode.value === '排单'
              ? deliveryDays(r)
              : r.slot?.late
            : p.state === '已排'
              ? r.status === '已排' && r.left > 0 && !r.detached
              : r.status === p.state)
    if (
      !ok ||
      (q &&
        ![r.name, r.bill, r.mold, r.sku, r.machine, r.material, r.note, r.color]
          .join(' ')
          .toLowerCase()
          .includes(q))
    )
      return false
    return p.filters.every((a) =>
      matchFilter(
        a.field === 'workshop'
          ? station.get(r.machine)?.workshop
          : a.field === 'day' || a.field === 'night'
            ? confirmed
                .get(r.id + (a.field === 'day' ? '白班' : '夜班'))
                ?.reduce((s, q) => s + q, 0)
            : raw(r, a.field),
        a,
      ),
    )
  })
})
const showEmpty = computed(
  () =>
    !filter.value.query &&
    !filter.value.filters.length &&
    filter.value.state === '全部' &&
    scope.value !== '只看异常' &&
    mode.value === '排单',
)
const shownStations = computed(() => {
  if (showEmpty.value) return filter.value.machine ? 1 : machines.value.length
  return new Set(shown.value.map((r) => r.machine).filter(Boolean)).size
})
// The last closed shift gives us a server-side production date, including
// during the early hours of the next calendar day.
const oldAnchor = computed(() => board.value && board.value.at.slice(0, 10) < board.value.shift.day)
let alive = true,
  readID = 0,
  timer: number,
  messageTimer: number
let draftKey = '',
  draftContent = ''
const scroll = new Map<string, number>(),
  focused = new Map<string, string | undefined>(),
  filters = new Map<string, Preferences>()
const chosenShift = ref(''),
  lost = ref(false),
  lastRead = ref('')
function delay(a?: string, b?: string) {
  if (!a || !b) return '时间待核'
  const delta = Math.round((Date.parse(b + 'Z') - Date.parse(a + 'Z')) / 60000)
  const n = Math.abs(delta)
  return !delta
    ? '完工不变'
    : (delta > 0 ? '推迟 ' : '提前 ') +
        (n >= 60 ? Math.floor(n / 60) + ' 小时 ' : '') +
        (n % 60 ? (n % 60) + ' 分' : '')
}
function lateText(a?: number, b?: number) {
  if (b == null) return '交期待核'
  if (a == null) return b ? '预计晚 ' + b + ' 天' : '预计按期'
  if (a === b && b > 0) return '仍晚 ' + b + ' 天'
  return b === 0
    ? a
      ? '恢复按期'
      : '仍按期'
    : a === 0
      ? '新增迟期 ' + b + ' 天'
      : '晚 ' + a + ' → ' + b + ' 天'
}
function notice(s: string) {
  info.value = s
  window.clearTimeout(messageTimer)
  messageTimer = window.setTimeout(() => (info.value = ''), 3400)
}
function fail(e: unknown) {
  error.value = typeof e === 'string' ? e : getApiErrorMessage(e)
}
function defaultPrefs() {
  const view = prefs(report.value)
  if (completed.value)
    view.fields = ['machine', 'mold', 'bill', 'color', 'qty', 'done', 'due', 'status']
  return view
}
function setupPrefs() {
  views.value = loadPrefs(key.value, {})
  filter.value = filters.get(mode.value) ?? defaultPrefs()
  scheme.value = ''
}
function chooseView() {
  const v = views.value[scheme.value]
  filter.value = v ? JSON.parse(JSON.stringify(v)) : defaultPrefs()
  if (!states.includes(filter.value.state)) filter.value.state = '全部'
  if (report.value) useShift(shift.value)
}
function storeView() {
  const name = window.prompt('视图名称', scheme.value)
  if (name?.trim()) {
    views.value[name] = JSON.parse(JSON.stringify(filter.value))
    savePrefs(key.value, views.value)
    scheme.value = name
    notice('已保存字段、筛选和列宽')
  }
}
function dismiss() {
  if (panel.value === '联合试排') joint.reset()
  sheetBatch.value = undefined
  quick.value = undefined
  quickText.value = ''
  fromOrders.value = compareOnOpen.value = false
  error.value = ''
  panel.value = ''
  actionMenu.value = ''
  trial.value = undefined
  more.value = toolsOpen.value = false
  chosenRating.value = catalogQuery.value = ''
  acknowledged.value = false
}
function closePanel() {
  if (busy.value && panel.value === '共模比选') return
  if (busy.value && panel.value === resetPanel) return
  if (busy.value && panel.value === '联合试排') return
  if (busy.value && quick.value) return
  if (busy.value && panel.value === '订单进度' && paceView.value) return
  if (busy.value && panel.value === 'confirm' && actionMenu.value === 'progress') return
  if (fromOrders.value && ['整单试排', 'record', '联合试排'].includes(panel.value)) {
    if (panel.value === '联合试排') joint.reset()
    fromOrders.value = compareOnOpen.value = false
    error.value = ''
    panel.value = '订单进度'
    return
  }
  dismiss()
}
function showLabels(machine: string) {
  labelMachine.value = machine
  panel.value = '机台二维码'
}
function trialFailed(e: unknown) {
  if (!clearDenied(e) && isAxiosError(e) && e.response?.status === 409) stale.value = true
}
function exchangeFailed(e: unknown) {
  if (!clearDenied(e)) fail(e)
}
function clearDenied(e: unknown) {
  if (!isAxiosError(e) || ![401, 403].includes(e.response?.status || 0)) return false
  dismiss()
  board.value = undefined
  latestClosed.value = undefined
  reviewView.value = undefined
  recentDelays.value = undefined
  floor.value = undefined
  entries.value = []
  undoEntries.value = []
  selection.value = []
  filters.clear()
  expandedMachines.value.clear()
  poolReturn.value = undefined
  fail(e)
  return true
}
async function load(silent = false, reported = false) {
  const id = ++readID
  const readingFloor = mode.value === '换模安排'
  if (!silent) {
    loading.value = true
    error.value = ''
  }
  try {
    if (readingFloor) {
      const reply = await http.get<Floor>(root + '/floor')
      if (id === readID && alive && mode.value === '换模安排') {
        floor.value = reply.data
        if (lost.value) error.value = ''
        lost.value = false
        lastRead.value = new Date().toLocaleTimeString('zh-CN', {
          timeZone: 'Asia/Shanghai',
        })
      }
    } else {
      const data = await queryBoard(f)
      if (!alive || id !== readID) return
      const first = !board.value || board.value.actor !== data.actor
      if (silent && (entries.value.length || grid.value?.hasInput || panel.value || busy.value)) {
        if (
          data.version !== board.value?.version ||
          data.catalogVersion !== board.value?.catalogVersion
        )
          stale.value = true
        return
      }
      if (reported || (board.value?.actor && data.actor !== board.value.actor)) {
        entries.value = []
        undoEntries.value = []
      } else if (entries.value.length && data.version !== board.value?.version) {
        entries.value = recordTotals([], submission(entries.value), data)
        undoEntries.value = []
      }
      const priorShift = board.value?.shift
      const rollover =
        priorShift && (priorShift.day !== data.shift.day || priorShift.shift !== data.shift.shift)
      if (
        reviewing.value &&
        (rollover || !data.shiftChecks?.length || board.value?.actor !== data.actor)
      )
        endReview()
      if (
        (['联合试排', '共模比选', '订单进度', '班产表', '实际产能', '待处理', '换模记录', resetPanel].includes(
          panel.value,
        ) ||
          sheetBatch.value) &&
        board.value?.actor !== data.actor
      )
        dismiss()
      board.value = data
      latestClosed.value = data.shift
      if (quick.value && quick.value.actor !== data.actor) dismiss()
      if (first) {
        timeView.value = { day: '' }
        expandedMachines.value.clear()
        poolReturn.value = undefined
        filters.clear()
        selection.value = []
        setupPrefs()
        date.value = data.shift.day
        shift.value = data.shift.shift
      } else if (
        rollover &&
        priorShift.day === date.value &&
        priorShift.shift === shift.value &&
        !entries.value.length &&
        !grid.value?.hasInput &&
        !panel.value
      ) {
        date.value = data.shift.day
        if (report.value) useShift(data.shift.shift)
        else shift.value = data.shift.shift
      }
      stale.value = false
    }
  } catch (e) {
    if (!alive || id !== readID || readingFloor !== (mode.value === '换模安排')) return
    if (readingFloor) lost.value = true
    else stale.value = !!board.value
    if (clearDenied(e)) return
    if (!silent) {
      if (isAxiosError(e) && e.response?.status === 404) {
        fail('排产服务暂不可用，请联系管理员核对模块是否已开启。')
      } else fail(e)
    }
  } finally {
    if (id === readID) loading.value = false
  }
}
async function tick() {
  if (!alive || document.hidden || loading.value || busy.value) return
  if (mode.value === '换模安排') return load(true)
  if (!board.value) return
  const id = readID
  try {
    const result = await http.get(root + '/revision')
    if (id !== readID || !board.value || !alive || isFloor.value) return
    if (
      result.data.version !== board.value.version ||
      (result.data.catalogVersion || 0) !== (board.value.catalogVersion || 0)
    ) {
      if (panel.value || entries.value.length || grid.value?.hasInput || selection.value.length)
        stale.value = true
      else await load(true)
    } else {
      stale.value = false
      const current = result.data.shift
      // Keep the comparison clock live without relabelling the loaded checks
      // or moving the operator's in-progress entry to another shift.
      if (
        current &&
        (current.day !== latestClosed.value?.day || current.shift !== latestClosed.value?.shift)
      )
        latestClosed.value = current
      if (
        current &&
        (current.day !== board.value.shift.day || current.shift !== board.value.shift.shift) &&
        !panel.value &&
        !entries.value.length &&
        !grid.value?.hasInput &&
        !selection.value.length
      )
        await load(true)
    }
  } catch (e) {
    if (!clearDenied(e)) stale.value = true
  }
}
function goTo(t: Mode) {
  chosenMachine.value = ''
  void changeMode(t)
}
function resetView() {
  timeView.value = { day: '' }
  filter.value = defaultPrefs()
  archived.value = false
  expandedMachines.value.clear()
  scope.value = '当前及下一单'
  timeline.value = false
  if (report.value) useShift(shift.value)
}
function discardEntry(index: number) {
  entries.value = entries.value.filter((_, i) => i !== index)
  undoEntries.value = []
}
async function changeMode(t: Mode) {
  if (mode.value === '排单' && poolReturn.value && t !== '排单') togglePool()
  more.value = toolsOpen.value = false
  if (t === mode.value) {
    if (machineView.value) allMachines(router, f)
    return
  }
  if (grid.value?.hasInvalid) {
    fail('请先修正或放弃标红的产量输入。')
    return
  }
  entryError.value = ''
  const fromFloor = mode.value === '换模安排'
  // Apply the view only after navigation succeeds. Back, Forward and links
  // use the same transition, without pushing a second copy of the page.
  if (t === '换模安排' && !isFloor.value) {
    await enterFloor(router, f)
    return
  }
  if (t !== '换模安排' && isFloor.value) {
    requestedDesk = t
    await returnToDesk(router, f)
    return
  }
  // A visit to the floor should not reset a report in progress or the planner's view.
  const returning = fromFloor && floorOrigin === t
  if (!fromFloor) {
    scroll.set(mode.value, grid.value?.top() || 0)
    focused.set(mode.value, grid.value?.locate())
  }
  if (t === '换模安排') {
    floorOrigin = deskMode.value = mode.value
  } else if (!returning) {
    endReview()
    const prior = fromFloor ? floorOrigin : mode.value
    if (prior) filters.set(prior, filter.value)
    archived.value = false
    timeline.value = false
  }
  dismiss()
  selection.value = []
  mode.value = t
  if (t === '换模安排') {
    floor.value = undefined
    lost.value = false
    await load()
  } else {
    floorOrigin = undefined
    if (!returning) setupPrefs()
    if (!board.value || stale.value || fromFloor) await load()
    if (mode.value !== t) return
    if (report.value) useShift(shift.value)
    await nextTick()
    grid.value?.restore(focused.get(t), scroll.get(t) || 0)
  }
}
async function action(kind: string, payload: Record<string, unknown> = {}) {
  if (!board.value || busy.value) return false
  const resetting = kind === 'schedule-clear' || kind === 'schedule-restore'
  if (resetting && (loading.value || pendingCounts.value || panel.value !== resetPanel))
    return false
  const paceAction = ['pace-adopt', 'pace-undo', 'joint-adopt', 'joint-undo'].includes(kind)
  if (paceAction && (loading.value || entries.value.length || grid.value?.hasInput)) return false
  error.value = ''
  if (stale.value) {
    fail('排期已更新，请先刷新核对。')
    return false
  }
  busy.value = true
  try {
    const data = {
        ...revision(board.value),
        kind,
        ...payload,
        ...(paceAction ? { actor: board.value.actor } : {}),
      },
      encoded = JSON.stringify(data)
    if (draftContent !== encoded) {
      draftKey = createRandomUuid()
      draftContent = encoded
    }
    const prior = byId.value
    const submittingActor = board.value.actor
    const quickPost = kind === 'progress' && !!quick.value
    const batch =
      kind === 'progress' &&
      ((panel.value === 'confirm' && actionMenu.value === 'progress') || quickPost)
    const progressSnapshot = batch ? estimated.value : undefined
    const sheet = kind === 'progress' && batch ? sheetBatch.value : undefined
    if (sheet && !matchesBoard(sheet, board.value)) return false
    const request = { ...data, key: draftKey }
    type Saved = { ids: string[]; version: number }
    const response = sheet
      ? await sendSheet<Saved>(f, sheet.file, request)
      : await http.post<Saved>(root + '/actions', request)
    await load(false, batch)
    if (stale.value || !board.value) {
      if (resetting) dismiss()
      if (batch) {
        entries.value = []
        undoEntries.value = []
        if (quickPost || sheet) dismiss()
      }
      fail('提交已成功，读取最新数据失败。请刷新核对。')
      return !paceAction
    }
    if (paceAction) {
      draftContent = ''
      if (
        board.value.actor !== submittingActor ||
        board.value.version !== response.data.version ||
        (board.value.catalogVersion ?? 0) !== data.catalogVersion ||
        (kind === 'joint-adopt' && !matchesReceipt(board.value.jointAdopted, payload)) ||
        (kind === 'pace-adopt' && board.value.pace?.adopted?.id !== payload.id)
      ) {
        fail('操作已完成，排期或班次又有更新，请按最新草稿核对。')
        return false
      }
      return true
    }
    if (kind === 'move' && panel.value === '整单试排') closePanel()
    else if (!['master', 'resolve'].includes(kind)) dismiss()
    if (!quickPost) selection.value = []
    draftContent = ''
    if (kind === 'tool-priority') {
      notice(board.value.actor === submittingActor && board.value.version === response.data.version
        ? '用模顺序已保存到草稿，尚未发布'
        : '操作已完成，排期又有更新，请核对最新数据')
      return true
    }
    if (resetting) {
      active.value = ''
      filters.clear()
      focused.clear()
      scroll.clear()
      poolReturn.value = undefined
      recentDelays.value = undefined
      undoEntries.value = []
      scheme.value = ''
      resetView()
      if (board.value.actor !== submittingActor || response.data.version !== board.value.version) {
        notice('操作已完成，排期又有更新，请核对最新数据')
      } else {
        notice(
          kind === 'schedule-clear'
            ? '已备份并清空排期，可重新导入订单'
            : '已恢复排期和班产，尚未发布',
        )
      }
      return true
    }
    if (kind === 'supplement') {
      const id = response.data.ids[0]
      const line = id ? byId.value.get(id) : undefined
      if (line && needsQueue(line)) {
        await changeMode('排单')
        openTrial([line.id])
      } else {
        notice(
          line?.status === '等模' ? '补啤已登记，模具回厂后可试排' : '已登记补啤，请在生产排期查看',
        )
      }
      return true
    }
    if (kind === 'progress') {
      const b = board.value
      const sameRevision =
        b.actor === submittingActor &&
        b.version === response.data.version &&
        (b.catalogVersion || 0) === data.catalogVersion
      recentDelays.value =
        progressSnapshot && sameRevision
          ? {
              version: b.version,
              actor: b.actor,
              catalog: b.catalogVersion,
              rows: confirmedDelays(prior, byId.value, progressSnapshot),
            }
          : undefined
      if (!sameRevision) {
        notice('班产已确认，请按最新排期核对进度')
        return true
      }
      const isDone = (r: Line) => r.left <= 0
      const changed = board.value.rows.filter((r) => {
        const original = prior.get(r.id)
        return original && isDone(original) !== isDone(r)
      })
      const finished = changed.filter(isDone).length
      const resumed = changed.length - finished
      notice(
        [
          sheet ? '已登记 ' + sheet.batch.length + ' 笔' : !finished && '班产已确认',
          sheet?.issues.length ? sheet.issues.length + ' 格未纳入' : '',
          finished && finished + ' 条自动完工 · 更多 → 已完工',
          resumed && resumed + ' 条恢复欠数',
        ]
          .filter(Boolean)
          .join(' · '),
      )
      return true
    }
    notice(
      kind === 'resolve'
        ? '处理结果已送回对应机台'
        : kind === 'publish'
          ? '已发布，换模安排已更新'
          : kind === 'move'
            ? '已保存到草稿，确认发布后现场可见'
            : '已保存 · 版本 ' + board.value.version,
    )
    return true
  } catch (e) {
    if (clearDenied(e)) return false
    if (paceAction && isAxiosError(e) && e.response?.status === 409) {
      await load()
      if (!stale.value && board.value)
        fail(
          kind === 'pace-undo' || kind === 'joint-undo'
            ? '排期已变化，未撤销调机。已重新核对最新排期。'
            : '原建议已失效，未调整草稿。已重新核对最新排期。',
        )
      return false
    }
    if (isAxiosError(e) && e.response?.status === 409) stale.value = true
    fail(e)
    return false
  } finally {
    busy.value = false
  }
}
function detail(r: Line, t = '详情', s = '') {
  if (t === '排机' && mode.value === '排单' && needsQueue(r)) return openTrial([r.id])
  if (panel.value === '订单进度') fromOrders.value = true
  chosenShift.value = s
  active.value = r.id
  focusTab.value = t
  panel.value = 'record'
}
function newLine() {
  active.value = ''
  focusTab.value = '编辑'
  panel.value = 'record'
}
async function refreshPublication() {
  const actor = board.value?.actor
  acknowledged.value = false
  await load()
  if (board.value?.actor !== actor) dismiss()
}
function askAction(k: string) {
  if (k === 'publish' && poolReturn.value?.checked.length && !selection.value.length) {
    togglePool()
    if (!selection.value.length) {
      notice('排期已变，请重新核对发布范围')
      return
    }
  }
  actionMenu.value = k
  panel.value = 'confirm'
}
function settleShipment(id: string) {
  selection.value = [id]
  askAction('archive')
}
function confirmAction() {
  const kind = actionMenu.value
  if (kind === 'progress' && (grid.value?.hasInvalid || !previewReady.value)) return
  if (kind === 'progress')
    return action(
      kind,
      sheetBatch.value
        ? { confirm: true, digest: sheetBatch.value.digest, type: 'shift' }
        : { entries: submission(entries.value) },
    )
  if (kind === 'publish')
    return action(kind, {
      ids: selection.value,
      replaceRelease: acknowledged.value ? board.value?.releases : undefined,
    })
  if (kind === 'move') return action(kind, { moves: trial.value?.moves })
  return action(kind, { ids: selection.value })
}
async function simulate(m: Move) {
  if (!board.value || busy.value) return
  info.value = ''
  error.value = ''
  busy.value = true
  try {
    const result = await http.post<Trial>(
      root + '/simulate',
      { ...revision(board.value), ...m },
      { timeout: 60000 },
    )
    trial.value = result.data
    askAction('move')
  } catch (e) {
    fail(e)
  } finally {
    busy.value = false
  }
}
function add(values: Entry[]) {
  if (!board.value || !values.length) return
  entryError.value = ''
  const next = recordTotals(entries.value, values, board.value)
  if (JSON.stringify(next) === JSON.stringify(entries.value)) return
  undoEntries.value = [...undoEntries.value.slice(-59), entries.value]
  entries.value = next
}
function undo() {
  if (!undoEntries.value.length) return
  entries.value = undoEntries.value.at(-1)!
  undoEntries.value = undoEntries.value.slice(0, -1)
}
function chooseShift(value: string) {
  if (value !== shift.value) endReview(false)
  useShift(value)
}
function useShift(value: string) {
  shift.value = value
  const fields = filter.value.fields
  const index = fields.findIndex((k) => ['day', 'night'].includes(k))
  const others = fields.filter((k) => !['day', 'night'].includes(k))
  others.splice(
    index < 0 ? Math.min(5, others.length) : index,
    0,
    value === '夜班' ? 'night' : 'day',
  )
  filter.value.fields = others
}
function nextBlank() {
  if (!date.value || grid.value?.hasInvalid || !coverage.value.blank) return
  const column = shift.value === '夜班' ? 'night' : 'day'
  if (!filter.value.fields.includes(column)) useShift(shift.value)
  void grid.value?.nextBlank(column)
}
function openCatalog(pending = false, query = '') {
  showPending.value = pending
  catalogQuery.value = query
  panel.value = '工模库'
}
function openTrial(ids: string[], compare = false, run?: RunOption, imported = false) {
  trialIds.value = ids.filter((id) => {
    const r = byId.value.get(id)
    return r && r.left > 0 && !['外发', '等模', '已归档'].includes(r.status)
  })
  if (!trialIds.value.length) {
    fail('请选择本厂未完的生产任务。')
    return
  }
  if (panel.value === '订单进度') fromOrders.value = true
  compareOnOpen.value = compare
  newImport.value = imported
  initialRun.value = run
  panel.value = '整单试排'
}
function reviewProblems() {
  const [issue] = exceptions.value
  if (
    issue &&
    exceptions.value.length === 1 &&
    !Object.keys(board.value?.floorIssues || {}).length &&
    (issue.action === '工模库' ||
      issue.action === '日历' ||
      (issue.action === '详情' && issue.rows.length === 1))
  ) {
    return openReview(issue.action, issue.rows, issue.key)
  }
  panel.value = '待处理'
}
function openReview(page: string, rows: Line[], key: string) {
  if (page === '工模库') return openCatalog(true)
  if (page === '发布') return askAction('publish')
  if (page === '日历') {
    chosenRating.value = key
    panel.value = '日历'
    return
  }
  if (page === '机台') {
    chosenMachine.value = key
    void changeMode('基础资料')
    return
  }
  if (page === '试排') return openTrial(rows.map((r) => r.id))
  if (rows[0]) detail(rows[0], page)
}
async function sync(message: string) {
  await load()
  notice(message)
}
function setFields(fields: string[]) {
  if (fields.length) filter.value.fields = fields
}
function shiftCol(i: number, d: number) {
  const fields = [...filter.value.fields]
  fields.splice(i + d, 0, ...fields.splice(i, 1))
  setFields(fields)
}
function chooseField(k: string) {
  const fields = filter.value.fields
  setFields(fields.includes(k) ? fields.filter((x) => x !== k) : [...fields, k])
}
async function imported(ids: string[], revised = 0) {
  dismiss()
  selection.value = []
  await load()
  if (ids.length && ids.every((id) => byId.value.has(id))) {
    if (revised) notice('已更新 ' + revised + ' 条草稿，未发布')
    if (!revised || ids.some((id) => needsQueue(byId.value.get(id)!)))
      openTrial(ids, false, undefined, !revised)
  } else if (!error.value) notice('导入完成')
}
function restoreColumns() {
  filter.value.fields = defaultPrefs().fields
  filter.value.widths = {}
  if (report.value) useShift(shift.value)
}
function refresh() {
  dismiss()
  void load()
}
function protect(e: BeforeUnloadEvent) {
  if (entries.value.length || grid.value?.hasInput || quickDirty.value) {
    e.preventDefault()
    e.returnValue = ''
  }
}
const quickDirty = computed(
  () => !!quick.value && quickText.value !== String(quick.value.origin.actual ?? ''),
)
function leave() {
  return (
    (!entries.value.length && !grid.value?.hasInput && !quickDirty.value) ||
    window.confirm('仍有未确认产量，离开会丢失这些输入。确定离开？')
  )
}
onBeforeRouteLeave(leave)
onBeforeRouteUpdate((to, from) => {
  if (to.query.factory !== from.query.factory) return leave()
  if (isFloor.value || !(to.query.view === 'floor' || to.query.machine !== undefined)) return
  if (busy.value || panel.value) {
    fail('请先完成或关闭当前操作，再进入现场换模。')
    return false
  }
  if (grid.value?.hasInvalid) {
    fail('请先修正或放弃标红的产量输入。')
    return false
  }
})
watch(isFloor, (show) => {
  if (
    route.name === 'injection-scheduling' &&
    route.query.factory === f &&
    show !== (mode.value === '换模安排')
  ) {
    const next = show ? '换模安排' : (requestedDesk ?? deskMode.value)
    requestedDesk = undefined
    void changeMode(next)
  }
})
onMounted(() => {
  void load()
  timer = window.setInterval(tick, 5500)
  window.addEventListener('beforeunload', protect)
})
onBeforeUnmount(() => {
  alive = false
  window.clearInterval(timer)
  window.clearTimeout(messageTimer)
  window.removeEventListener('beforeunload', protect)
})
const dialog = ref<HTMLDialogElement>()
watch(panel, async (v) => {
  await nextTick()
  if (v && dialog.value && !dialog.value.open) dialog.value.showModal()
  else if (!v) dialog.value?.close()
})
// Filtering must never silently turn a partial publication into a full one.
const outsideSelection = computed(() => {
  if (mode.value !== '排单' || !selection.value.length) return 0
  const visible = new Set(filtered.value.map((r) => r.id))
  return selection.value.filter((id) => !visible.has(id)).length
})
function revealSelection() {
  if (!poolReturn.value) {
    clearFilters()
    scope.value = '当前及下一单'
    timeline.value = false
    expandedMachines.value = new Set(selection.value.map((id) => byId.value.get(id)?.machine || ''))
  }
  filter.value.query = ''
}
watch([filtered, mode], () => {
  if (mode.value !== '排单')
    selection.value = selection.value.filter((id) => filtered.value.some((r) => r.id === id))
})
const confirms: Record<string, string> = {
  publish: '核对发布范围',
  progress: '核对本批登记',
  archive: '结清外发明细',
  restore: '恢复归档记录',
  move: '试排影响',
  lock: '切换锁定状态',
}
const changes = computed(
  () =>
    trial.value?.diff
      .slice()
      .sort(
        (a, b) =>
          (b.new?.late || 0) - (b.old?.late || 0) - ((a.new?.late || 0) - (a.old?.late || 0)),
      ) || [],
)
const newDelays = computed(
  () => changes.value.filter((d) => d.old?.late === 0 && d.new?.late).length,
)
</script>
<template>
  <div
    class="ic"
    :class="{ 'ic-machine-view': machineView }"
    @click="more = false"
    @keydown.esc="more = false"
  >
    <header class="ic-top">
      <button
        v-if="mode === '换模安排'"
        class="ic-floor-back"
        :aria-label="'返回' + backLabel"
        @click="backFromFloor"
      >
        <ArrowLeft />{{ backLabel }}
      </button>
      <RouterLink
        v-else
        class="ic-home"
        :to="{ path: '/modules/production', query: { factory: f } }"
        title="返回生产部"
        ><ArrowLeft
      /></RouterLink>
      <div class="ic-mark"><Layers3 /></div>
      <h1>
        <template v-if="machineView">现场换模<span class="ic-floor-suffix">安排</span></template
        ><template v-else>注塑排产中枢</template>
      </h1>
      <span class="ic-plant"
        >{{ plants[f]
        }}<span v-if="sourceLabel === '示例数据'" class="ic-compact-demo"> · 示例</span></span
      >
      <span class="ic-trial" v-if="sourceLabel">{{ sourceLabel }}</span>
      <div class="ic-spacer" />
      <template v-if="board && gridMode">
        <span v-if="mode === '排单'" class="ic-version" :title="versionInfo">{{
          stale ? '请刷新核对' : publication
        }}</span>
        <button v-if="mode === '排单'" class="ic-btn" @click="panel = '导入'">
          <Upload />导入订单
        </button>
        <button
          v-if="report"
          class="ic-btn"
          :disabled="busy || loading"
          title="导出或回导班产表"
          @click="openSheet"
        >
          <FileSpreadsheet />班产表
        </button>
        <button v-if="report" class="ic-btn" @click="panel = '打印'"><Printer />打印登记表</button>
        <button
          v-if="mode === '排单' && board.rows.length"
          class="ic-btn primary"
          @click="askAction('publish')"
        >
          <Send />确认发布
        </button>
        <button
          v-if="report"
          class="ic-btn primary ic-commit"
          :disabled="!entries.length || grid?.hasInvalid"
          @click="askAction('progress')"
        >
          <CheckCheck />确认 {{ entries.length }} 笔
        </button>
      </template>
      <button class="ic-icon" title="刷新" @click="refresh">
        <RefreshCw :class="{ spin: loading || busy }" />
      </button>
    </header>
    <nav class="ic-nav">
      <button
        v-for="(t, i) in tabs.slice(0, 3)"
        :key="t"
        :aria-selected="mode === t"
        @click="changeMode(t)"
      >
        <component :is="icons[i]" />{{ tabName(t)
        }}<i v-if="t === '产量登记' && entries.length">{{ entries.length }}</i>
      </button>
      <div v-if="mode !== '换模安排'" class="ic-more-wrap">
        <button
          type="button"
          :aria-expanded="more"
          :aria-selected="tabs.indexOf(mode) >= 3"
          @click.stop="more = !more"
        >
          {{ tabs.indexOf(mode) >= 3 ? mode : '更多' }}<ChevronDown />
        </button>
        <div v-if="more" class="ic-more-menu">
          <button @click="openCatalog()"><Layers3 />四厂工模库</button>
          <button v-for="(t, i) in tabs.slice(3)" :key="t" @click="goTo(t)">
            <component :is="icons[i + 3]" />{{ t }}
          </button>
          <button @click="panel = '换模记录'"><Clock3 />换模记录</button>
          <button @click="panel = '实际产能'"><ChartNoAxesCombined />实际产能</button>
          <button @click="panel = '日历'"><CalendarDays />排期基准</button>
          <template v-if="gridMode">
            <button v-if="mode === '排单'" @click="newLine"><Plus />手工新增订单</button>
            <button @click="panel = '导出'"><Download />导出排期</button>
            <button v-if="!report" @click="panel = '打印'"><Printer />打印登记表</button>
            <button
              v-if="mode === '排单' && board?.scheduleReset"
              class="ic-reset-link"
              @click="panel = resetPanel"
            >
              <Archive />{{ resetPanel }}
            </button>
          </template>
        </div>
      </div>
      <div class="ic-spacer" />
      <DeskTasks
        v-if="board && mode === '排单'"
        :board="board"
        :issues="exceptions"
        :busy="busy || stale || loading"
        @shift="openShiftTask"
        @delivery="progressByOrder(true)"
        @pace="progressByOrder(false, undefined, true)"
        @review="reviewProblems"
        @agenda="panel = '待处理'"
      />
      <div
        v-if="board && report && reportedPair.length"
        class="ic-shift-pair"
        :title="date + ' · 本厂当日已确认的有效啤数'"
      >
        本厂已确认
        <span v-for="(n, i) in reportedPair" :key="i"
          >{{ shifts[i] }} <b>{{ format(n) }}</b></span
        >
      </div>
      <button
        v-if="board && report"
        type="button"
        class="ic-open-compare"
        :disabled="busy || loading || grid?.hasInvalid"
        title="按生产日对照白班和夜班已确认产量"
        @click="panel = '班产对照'"
      >
        <TableProperties />班产对照
      </button>
      <button v-if="board && mode === '排单'" @click="progressByOrder()">
        <FileCheck2 />订单进度
      </button>
    </nav>
    <div v-if="lost && floor && mode === '换模安排'" class="ic-alert danger" role="alert">
      连接中断 · 显示上次读取的安排 {{ lastRead }}，请重新核对。<button @click="load()">
        重试
      </button>
    </div>
    <div v-if="stale && board && mode !== '换模安排'" class="ic-alert">
      其他窗口已更新或连接已中断，刷新后核对再提交。<button @click="refresh">刷新排期</button>
    </div>
    <div v-if="error && !panel" class="ic-alert danger" role="alert">
      {{ error }}<button @click="error = ''">关闭</button>
    </div>
    <div v-if="entryError && report && !panel" class="ic-alert danger" role="alert">
      {{ entryError }}<button @click="entryError = ''">关闭</button>
    </div>
    <div v-if="info" class="ic-toast" role="status"><Check />{{ info }}</div>
    <main v-if="board && gridMode" class="ic-paper">
      <div class="ic-tools" :class="{ report, 'ic-desk-tools': mode === '排单' }">
        <label class="ic-search"
          ><Search /><input
            v-model="filter.query"
            @keydown.enter="findOrder"
            type="search"
            placeholder="搜索单号、工模、货号、机台"
            aria-label="搜索订单"
        /></label>
        <button v-if="mode === '排单' && filter.query.trim()" class="ic-btn plain" @click="findOrder()">查齐套</button>
        <select
          v-if="completed && (hasArchives || archived)"
          v-model="archived"
          aria-label="记录范围"
          @change="selection = []"
        >
          <option :value="false">完工明细</option>
          <option :value="true">历史归档</option>
        </select>
        <button
          v-if="!poolReturn"
          class="ic-btn plain ic-toggle-tools"
          :aria-expanded="toolsOpen"
          @click="toolsOpen = !toolsOpen"
        >
          <SlidersHorizontal />筛选
        </button>
        <button
          v-if="activeFilters && !poolReturn"
          class="ic-filter-chip"
          :title="'清除筛选 · ' + activeFilters"
          @click="clearFilters"
        >
          <span>{{ activeFilters }}</span
          ><X />
        </button>
        <button
          v-if="mode === '排单' && (poolCount || poolReturn)"
          class="ic-pool-toggle"
          :aria-pressed="!!poolReturn"
          @click="togglePool"
        >
          {{ poolReturn ? '返回排期' : '待排池' }}<b v-if="!poolReturn">{{ poolCount }}</b
          ><X v-else />
        </button>
        <button
          v-if="joint.visible.value && !poolReturn"
          class="ic-joint-trigger"
          :class="{ adopted: !!joint.receipt.value }"
          @click="openJoint"
        >
          <GitCompareArrows />联合试排<span v-if="joint.label.value">{{ joint.label.value }}</span>
        </button>
        <div class="ic-spacer" />
        <template v-if="mode === '排单'">
          <div class="ic-switch">
            <button
              v-for="name in ['当前及下一单', '完整排期']"
              :key="name"
              :class="{ on: scope === name && !poolReturn }"
              :aria-pressed="scope === name && !poolReturn"
              @click="showPlan(name)"
            >
              {{ name }}
            </button>
          </div>
          <button
            class="ic-btn ic-axis-switch"
            :title="timeline ? '切换表格' : '切换时间轴'"
            :aria-label="timeline ? '切换表格' : '切换时间轴'"
            v-if="!poolReturn"
            :aria-pressed="timeline"
            @click="timeline = !timeline"
          >
            <Table2 v-if="timeline" /><ChartGantt v-else />{{ timeline ? '返回表格' : '时间轴' }}
          </button>
        </template>
        <template v-if="report">
          <button
            class="ic-btn"
            v-if="!reviewing && board.source?.includes('2026.11.26')"
            @click="date = '2026-11-25'"
          >
            原表末班
          </button>
          <label class="ic-date"
            ><CalendarDays />生产日<input
              type="date"
              v-model="date"
              aria-label="生产日"
              @change="endReview(false)"
          /></label>
          <div class="ic-switch">
            <button
              v-for="v in shifts"
              :key="v"
              :class="{ on: v === shift }"
              @click="chooseShift(v)"
            >
              {{ v }}
            </button>
          </div>
          <button
            v-if="checks.size"
            class="ic-btn ic-check-shift"
            type="button"
            :aria-pressed="reviewing"
            :disabled="stale || busy || loading || grid?.hasInvalid"
            :title="board.shift.day + ' ' + board.shift.shift + ' · 有发布或交接记录，未确认产量'"
            @click="reviewShift"
          >
            上一班待核 {{ checks.size }}<span v-if="reviewing" aria-hidden="true"> ×</span>
          </button>
          <label v-if="!reviewing" class="ic-inline"
            ><input type="checkbox" v-model="allJobs" />全部可补录</label
          >
          <small v-if="!reviewing && !inShift && !allJobs && !filter.query"
            >本班暂无安排，显示未完任务</small
          >
          <button
            class="ic-icon"
            :disabled="!undoEntries.length"
            title="撤销上次录入"
            @click="undo"
          >
            <Undo2 />
          </button>
        </template>
      </div>
      <div v-show="toolsOpen" class="ic-tools ic-subtools">
        <select
          v-if="shops.length > 1"
          v-model="filter.workshop"
          aria-label="车间"
          @change="filter.machine = ''"
        >
          <option value="">全部车间</option>
          <option v-for="s in shops" :key="s">{{ s }}</option>
        </select>
        <select v-model="filter.machine" aria-label="机台">
          <option value="">全部机台</option>
          <option v-for="m in machines" :key="m.id">{{ m.id }}</option>
        </select>
        <select v-if="!completed" v-model="filter.state" aria-label="状态">
          <option v-for="s in states" :key="s" :value="s">
            {{ s === '全部' ? '全部状态' : s }}
          </option>
        </select>

        <button
          class="ic-btn"
          v-if="mode === '排单'"
          :aria-pressed="scope === '只看异常'"
          @click="scope = scope === '只看异常' ? '完整排期' : '只看异常'"
        >
          只看异常
        </button>
        <button class="ic-btn plain" @click="panel = '筛选'">
          <SlidersHorizontal />高级筛选 {{ filter.filters.length || '' }}
        </button>
        <button v-if="!overview && !timeline" class="ic-btn plain" @click="panel = '字段'">
          <Columns3 />字段
        </button>
        <button v-if="!overview && !timeline" class="ic-btn plain" @click="panel = '视图'">
          <Bookmark />{{ scheme || '我的视图' }}
        </button>
        <button class="ic-btn plain" @click="resetView">重置筛选与视图</button>
      </div>
      <div v-if="selection.length" class="ic-selectbar">
        <b>已选 {{ selection.length }} 条</b>
        <button v-if="outsideSelection" class="warn" @click="revealSelection">
          {{ outsideSelection }} 条未显示 · 查看已选
        </button>
        <button v-if="mode === '排单'" @click="openTrial(selection)">整单试排</button>
        <button v-if="mode === '排单'" @click="askAction('lock')"><LockKeyhole />切换锁定</button>
        <button
          v-if="
            mode === '排单' && !outsideSelection && byId.get(selection[0]!)?.status !== '生产中'
          "
          @click="detail(byId.get(selection[0]!)!, '外发')"
        >
          随模外发
        </button>
        <button v-if="completed && archived" @click="askAction('restore')">恢复归档记录</button>
        <button @click="selection = []">取消选择</button>
      </div>
      <div
        v-if="mode === '排单' && !board.rows.length && board.scheduleReset?.backups.length"
        class="ic-first-use"
      >
        <div>
          <b>排期已清空，已保留 {{ board.machines.length }} 台机</b>
          <small>可重新导入订单。当前有 {{ board.scheduleReset.backups.length }} 份备份。</small>
        </div>
        <button class="ic-btn" @click="panel = resetPanel"><Archive />恢复排期</button>
      </div>
      <div class="ic-first-use" v-else-if="mode === '排单' && !board.machines.length">
        <div>
          <b>本厂还没有机台</b><small>可先导入订单。登记机号和机安后，系统才能推荐机台。</small>
        </div>
        <button class="ic-btn" @click="goTo('基础资料')">登记机台</button>
        <button class="ic-btn plain" @click="openCatalog()">四厂工模库</button>
      </div>
      <PlanGrid
        ref="grid"
        :board="board"
        :rows="filtered"
        :overview="overview"
        v-model:expanded="expandedMachines"
        v-model:time-view="timeView"
        :machines="machines"
        :report="report"
        :shift-checks="reviewing ? checks : undefined"
        :timeline="timeline"
        :day="date"
        :day-qty="dayQty"
        :confirmed-qty="confirmedQty"
        :projection="projection"
        :identifiers="identifiers"
        :draft="draft"
        :show-empty="showEmpty"
        :mode="mode"
        :selected="selection"
        :active="active"
        v-model:prefs="filter"
        @select="selection = $event"
        @details="detail"
        @output="quickOutput"
        @sorted="shown = $event"
        @delivery="progressByOrder(false, $event)"
        @pace="progressByOrder(false, $event, true)"
        @add="add"
        @move="simulate"
        @error="entryError = $event"
      />
      <footer
        v-if="report"
        class="ic-bottom ic-report-coverage"
        :class="{ 'has-recent': recent && !entries.length }"
      >
        <strong title="按当前筛选列表及所选日班次统计">列表 {{ coverage.total }} 条</strong>
        <div v-if="coverage.total" class="ic-coverage-bar" aria-hidden="true">
          <i :style="{ width: (100 * coverage.saved) / coverage.total + '%' }" /><i
            :style="{ width: (100 * coverage.staged) / coverage.total + '%' }"
          />
        </div>
        <span
          >已确认 <b>{{ coverage.saved }}</b></span
        >
        <span
          >待确认 <b>{{ coverage.staged }}</b></span
        >
        <button
          class="ic-jump-blank"
          :disabled="!coverage.blank || !date || grid?.hasInvalid"
          @click="nextBlank"
        >
          {{ coverage.blank ? '下一空白 · ' + coverage.blank : '空白 0' }}
        </button>
        <button
          v-if="recent && !entries.length"
          class="ic-review-batch"
          :disabled="busy || loading || stale || grid?.hasInvalid"
          @click="reviewBatch"
        >
          核对上批交期 · {{ recentOrderCount }} 单
        </button>
        <div class="ic-spacer" />
        <span class="ic-report-tip" :title="estimateMessage">{{
          estimateMessage || '填有效啤数（已扣废品） · 0 表示未生产 · Enter 下一行'
        }}</span>
      </footer>
      <footer v-else class="ic-bottom">
        <strong v-if="overview || timeline">{{ shownStations }} 台机</strong>
        <strong
          >{{ filter.query || activeFilters ? '筛选 ' : ''
          }}{{ format(summary.count) }} 条明细</strong
        >
        <span v-if="completed"
          >累计已啤 <b>{{ format(summary.done) }}</b> 啤</span
        >
        <span v-else
          >欠数 <b>{{ format(summary.left) }}</b> 啤</span
        >
        <div class="ic-spacer" />
        <span v-if="mode === '排单'" class="ic-desk-tip">{{
          timeline
            ? '点机台展开明细 · 拖到任务前插单，拖到机台排队尾'
            : overview
              ? '点机台展开排期 · 点工模或单号看关联'
              : '拖动行首调序 · 双击查看明细'
        }}</span>
        <span v-else-if="completed && !archived">点击工模核对产量或发起补啤</span>
        <button
          v-if="mode === '排单'"
          @click="panel = '日历'"
          :title="oldAnchor ? '当前按历史基准试算，点击核对排期基准' : '核对排期基准'"
        >
          <Clock3 />{{ oldAnchor ? '按原基准试算' : '排期基准' }}
          {{ time(board.at) }}
        </button>
      </footer>
    </main>
    <FloorSchedule
      v-else-if="mode === '换模安排'"
      :floor="floor"
      :factory="f"
      :lost="lost"
      @retry="load()"
    />
    <Operations
      v-else-if="board"
      :mode="mode"
      :board="board"
      :factory="f"
      :action="action"
      :busy="busy"
      @error="fail"
      @detail="detail"
      @labels="showLabels"
      @settle="settleShipment"
      :initial-machine="chosenMachine"
      @refresh="sync"
    />
    <div v-else class="ic-empty">
      {{ loading ? '正在读取排期…' : '暂时无法读取本厂数据' }}
      <button @click="load()">重新读取</button>
    </div>

    <dialog
      ref="dialog"
      :class="[
        'ic-dialog',
        {
          drawer: panel === 'record',
          'ic-comparing': panel === '班产对照' || panel === '实际产能',
          'ic-joint-dialog': panel === '联合试排',
          wide:
            ['打印', '导出', '导入', '机台二维码', '工模库', '整单试排', '订单进度'].includes(
              panel,
            ) || ['move', 'publish'].includes(actionMenu),
          'ic-oversize': panel === '整单试排' || panel === '工模库',
        },
      ]"
      @cancel.prevent="closePanel"
      @click.self="closePanel"
    >
      <section v-if="panel && board">
        <header>
          <h2>
            {{
              panel === 'record'
                ? target?.name || '新增订单'
                : sheetBatch
                  ? '班产回导核对'
                  : panel === 'confirm'
                    ? confirms[actionMenu]
                    : panel === '待处理' ? '今日待处理' : panel
            }}
          </h2>
          <div
            v-if="panel === '订单进度' && !report"
            class="ic-switch ic-progress-switch"
            role="group"
            aria-label="进度视图"
          >
            <button
              :disabled="busy"
              :class="{ on: !paceView }"
              :aria-pressed="!paceView"
              @click="paceView = false"
            >
              订单汇总
            </button>
            <button
              :disabled="busy"
              :class="{ on: paceView }"
              :aria-pressed="paceView"
              @click="paceView = true"
            >
              计划对照
            </button>
          </div>
          <div class="ic-spacer" />
          <button v-if="panel === '班产对照'" class="ic-btn" @click="panel = '实际产能'">
            <ChartNoAxesCombined />实际产能
          </button>
          <button v-if="panel === '实际产能' && report" class="ic-btn" @click="panel = '班产对照'">
            <TableProperties />班产对照
          </button>
          <button
            v-if="panel === '订单进度' && joint.automatic.value?.changes.length"
            class="ic-joint-trigger ic-joint-link"
            :disabled="busy"
            @click="openJoint"
          >
            <GitCompareArrows />联合试排
          </button>
          <button
            class="ic-icon"
            aria-label="关闭"
            :disabled="
              busy &&
              ((panel === '订单进度' && paceView) ||
                !!quick ||
                panel === '联合试排' ||
                panel === '共模比选' ||
                panel === resetPanel)
            "
            @click="closePanel"
          >
            <X />
          </button>
        </header>
        <div v-if="error" class="ic-alert danger" role="alert">
          {{ error }}<button @click="error = ''">知道了</button>
        </div>
        <KeepAlive v-if="panel === '订单进度' || fromOrders">
          <PaceList
            v-if="paceView"
            v-show="panel === '订单进度'"
            :board="board"
            :labels="progressLabels"
            :station="focusDelivery?.[0]?.machine"
            :visible="panel === '订单进度'"
            :action="action"
            :busy="busy || loading"
            :pending="!!entries.length || !!grid?.hasInput"
            @refresh="load()"
            @detail="detail"
          />
          <OrderProgress
            v-else
            :risk-only="riskOnly"
            :near-only="!report && nearOnly"
            :initial-query="report ? '' : orderQuery"
            :focus-lines="report ? undefined : focusDelivery"
            v-show="panel === '订单进度'"
            :recent="report ? recent : undefined"
            :message="info"
            :visible="panel === '订单进度'"
            :board="board"
            :busy="busy || loading || stale"
            @trial="openTrial"
            @failed="trialFailed"
            @detail="detail"
          />
        </KeepAlive>
        <JointReview
          v-if="panel === '联合试排'"
          :board="board"
          :auto="joint.automatic.value"
          :plan="joint.result.value"
          :selection="joint.selection.value"
          :receipt="joint.receipt.value"
          :more="joint.more.value"
          :continuing="joint.continuing.value"
          @next="joint.nextGroup"
          @previous="joint.reset"
          @home="dismiss"
          :problem="joint.problem.value"
          :computing="joint.computing.value"
          :stale="!livePace"
          :blocked="pendingCounts"
          :busy="busy || loading"
          :action="action"
          @recalculate="joint.calculate"
          @refresh="load()"
          @close="closePanel"
        />
        <ToolPriority
          v-if="panel === '共模比选'"
          :key="[board.factory, board.actor].join(':')"
          :board="board"
          :busy="busy || loading"
          :pending="pendingCounts"
          :stale="stale"
          :action="action"
          @failed="trialFailed"
          @refresh="load()"
          @back="panel = '待处理'"
        />
        <ScheduleReset
          v-else-if="panel === resetPanel && board.scheduleReset"
          :key="[board.factory, board.actor, board.version, board.catalogVersion].join(':')"
          :board="board"
          :reset="board.scheduleReset"
          :pending="pendingCounts"
          :stale="stale"
          :busy="busy || loading"
          @submit="action"
          @close="closePanel"
          @refresh="refresh"
        />
        <div class="ic-body" v-else-if="panel === '工模库'">
          <CatalogPanel
            :board="board"
            :action="action"
            :busy="busy"
            :pending="showPending"
            :query="catalogQuery"
            @refresh="sync"
          />
        </div>
        <QuickShift
          v-else-if="quick && panel === '核对上一班'"
          v-model="quickText"
          :cell="liveCell || quick.origin"
          :shift="quick"
          :changed="!!liveCell && liveCell.actual !== quick.origin.actual"
          :invalidated="!liveCell"
          :busy="busy || loading"
          :stale="stale"
          :ready="previewReady"
          :loading="estimating"
          :message="estimateMessage"
          :impact="impact"
          :checks="unusualOutputs.map((c) => c.reason)"
          :result="estimated[quick.origin.row.id]"
          @confirm="confirmQuick"
          @retry="retryEstimate++"
          @refresh="load()"
          @cancel="closePanel"
        />
        <ShiftWorkbook
          v-else-if="panel === '班产表'"
          :board="board"
          :date="date"
          :shift="shift"
          :ids="printable.map((r) => r.id)"
          :pending="pendingCounts"
          :stale="stale || loading"
          @cancel="dismiss"
          @failed="trialFailed"
          @review="stageSheet"
          @refresh="load()"
        />
        <CapacityView
          v-else-if="panel === '实际产能'"
          :board="board"
          :latest="latestClosed"
          :stale="stale"
          :disabled="busy || loading || !!grid?.hasInvalid"
          @failed="trialFailed"
          @refresh="load()"
          @locate="locateShift"
        />
        <ShiftComparison
          v-else-if="panel === '班产对照'"
          :board="board"
          :latest-closed="latestClosed"
          :day="date"
          :entries="entries"
          :query="filter.query"
          :location="lastComparison"
          :disabled="busy || loading || stale || !!grid?.hasInvalid"
          @close="closePanel"
          @locate="returnToQuantity"
        />
        <OrderTrial
          v-else-if="panel === '整单试排'"
          :ids="trialIds"
          :compare-on-open="compareOnOpen"
          :new-import="newImport"
          :initial-run="initialRun"
          :stale="stale"
          @failed="trialFailed"
          :board="board"
          :busy="busy || loading || stale"
          :action="action"
          @close="closePanel"
          @refresh="sync"
        />
        <ReviewPanel
          v-else-if="['待处理', '换模记录'].includes(panel)"
          :mode="panel"
          :board="board"
          :busy="busy || loading"
          :stale="stale"
          @refresh="load()"
          :action="action"
          @open="openReview"
          @detail="detail"
        >
          <DeskTasks
            expanded
            :board="board"
            :issues="exceptions"
            :busy="busy || stale || loading"
            @shift="openShiftTask"
            @delivery="progressByOrder(true)"
            @near="progressByOrder(false, undefined, false, true)"
            @pace="progressByOrder(false, undefined, true)"
            @waiting="showPool"
            @tools="panel = '共模比选'"
            @machine="openReview('机台', [], $event)"
          />
        </ReviewPanel>
        <RecordPanel
          :entries="entries"
          :day="date"
          :shift="chosenShift"
          v-else-if="panel === 'record'"
          @catalog="openCatalog(!!target?.missingMaster, target?.mold)"
          @whole="
            openTrial(
              stats
                .filter((x) => x.bill === target?.bill && x.owner === target?.owner)
                .map((r) => r.id),
            )
          "
          :key="active"
          :tab="focusTab"
          :line="target"
          :distinction="target && progressLabels.get(target.id)"
          @detail="detail"
          :board="board"
          :action="action"
          :busy="busy"
          @move="simulate"
          @close="closePanel"
        />
        <Exchange
          v-else-if="['打印', '导出', '导入'].includes(panel)"
          :stale="stale"
          :kind="panel"
          :board="board"
          :rows="printable"
          :selection="selection"
          :pending="entries.length"
          :fields="filter.fields"
          :date="date"
          @error="exchangeFailed"
          @clear="error = ''"
          @imported="imported"
        />
        <MachineLabels
          v-else-if="panel === '机台二维码'"
          :factory="f"
          :machines="board.machines"
          :initial="labelMachine"
        />
        <template v-else-if="panel === '字段'">
          <div class="ic-body">
            <div class="ic-inline">
              <label
                >冻结前
                <input
                  class="ic-small"
                  type="number"
                  min="0"
                  max="5"
                  v-model.number="filter.freeze"
                />
                列</label
              ><button @click="restoreColumns">还原默认</button>
            </div>
            <p>列标题可拖动排序或拉宽。已选字段按显示次序排列。</p>
            <div class="ic-chips">
              <div v-for="(k, i) in filter.fields" :key="k">
                <button :disabled="i === 0" @click="shiftCol(i, -1)">‹</button>{{ board.labels[k]
                }}<button :disabled="i === filter.fields.length - 1" @click="shiftCol(i, 1)">
                  ›
                </button>
              </div>
            </div>
            <div class="ic-checks">
              <label v-for="k in choices" :key="k"
                ><input
                  type="checkbox"
                  :checked="filter.fields.includes(k)"
                  @change="chooseField(k)"
                />{{ board.labels[k] }}</label
              >
            </div>
          </div>
          <footer>
            <button class="ic-btn" @click="storeView">保存为视图</button
            ><button class="ic-btn primary" @click="dismiss">完成</button>
          </footer>
        </template>
        <template v-else-if="panel === '筛选'">
          <div class="ic-body">
            <p>同时满足以下条件</p>
            <div class="ic-inline" v-for="(a, i) in filter.filters" :key="i">
              <select v-model="a.field">
                <option v-for="k in choices" :key="k" :value="k">
                  {{ board.labels[k] }}
                </option>
              </select>
              <select v-model="a.op">
                <option v-for="op in ['包含', '不含', '等于', '大于', '小于', '为空']" :key="op">
                  {{ op }}
                </option>
              </select>
              <input v-if="a.op !== '为空'" v-model="a.value" placeholder="筛选内容" /><button
                @click="filter.filters.splice(i, 1)"
              >
                <X />
              </button>
            </div>
            <button
              class="ic-btn"
              @click="
                filter.filters.push({
                  field: 'material',
                  op: '包含',
                  value: '',
                })
              "
            >
              <Plus />添加条件
            </button>
          </div>
          <footer>
            <button class="ic-btn" @click="resetView">清除全部</button
            ><button class="ic-btn primary" @click="dismiss">查看 {{ filtered.length }} 条</button>
          </footer>
        </template>
        <template v-else-if="panel === '视图'"
          ><div class="ic-body">
            <p>按当前账号、厂区和工作页保存在这台电脑。</p>
            <select v-model="scheme" @change="chooseView">
              <option value="">默认视图</option>
              <option v-for="(_, name) in views" :key="name">{{ name }}</option>
            </select>
          </div>
          <footer>
            <button class="ic-btn" @click="storeView">保存当前视图</button
            ><button class="ic-btn primary" @click="dismiss">使用视图</button>
          </footer></template
        >
        <Operations
          v-else-if="panel === '日历'"
          :mode="'日历'"
          :initial-rating="chosenRating"
          :board="board"
          :factory="f"
          :action="action"
          :busy="busy"
          @error="fail"
        />
        <template v-else-if="panel === 'confirm'">
          <div class="ic-body">
            <template v-if="actionMenu === 'move' && trial">
              <div class="ic-impact">
                <div v-for="(n, i) in ['时间待核', '迟期明细', '迟期总天数', '换模次数']" :key="n">
                  {{ n
                  }}<b :class="{ risk: trial.next[i]! > trial.previous[i]! }"
                    >{{ trial.previous[i] }} <MoveRight /> {{ trial.next[i] }}</b
                  >
                </div>
              </div>
              <p>
                <b>{{ changes.length }} 条时间或工艺变动</b>　<span :class="{ risk: newDelays }"
                  >新增迟期 {{ newDelays }} 条</span
                >　待核任务暂不计入迟期数
              </p>
              <p v-if="trial.skipped.length" class="warn">
                {{ trial.skipped.length }}
                条暂无可自动安排的组合。请核准机模、补齐工艺参数或检查锁定任务。
              </p>
              <p v-for="m in trial.moves" :key="m.ids[0]">
                {{ m.ids.map(taskLabel).join('、') }} → {{ m.machine }} ·
                {{ m.before ? '插在 ' + taskLabel(m.before) + ' 前' : '排到末尾' }}
              </p>
              <table class="ic-list">
                <thead>
                  <tr>
                    <th>订单 / 工模</th>
                    <th>调整前 → 调整后</th>
                    <th>变化前</th>
                    <th>变化后</th>
                    <th>交期变化</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="d in changes" :key="d.id">
                    <td>
                      {{ byId.get(d.id)?.bill
                      }}<small>{{ byId.get(d.id)?.mold }} {{ identifiers.get(d.id) }}</small
                      >{{ byId.get(d.id)?.machine || '待排' }} →
                      {{
                        trial.moves.find((m) => m.ids.includes(d.id))?.machine ||
                        byId.get(d.id)?.machine
                      }}
                    </td>
                    <td>开工<br />完工<br />入库</td>
                    <td v-for="x in [d.old, d.new]" :key="x === d.old ? 'old' : 'new'">
                      {{ time(x?.start) }}<br />{{ time(x?.end) }}<br />{{ time(x?.stock) }}
                    </td>
                    <td>
                      <b>{{ delay(d.old?.end, d.new?.end) }}</b> ·
                      <span :class="{ risk: d.new?.late }">{{
                        lateText(d.old?.late, d.new?.late)
                      }}</span>
                      <small v-if="preparationMinutes(d.new) != null"
                        >{{ d.new?.change }} {{ d.new?.setup }} 分钟</small
                      ><small class="warn">{{
                        d.new?.issues.join('、') || d.new?.reasons.join('、')
                      }}</small>
                    </td>
                  </tr>
                </tbody>
              </table>
            </template>
            <template v-else-if="actionMenu === 'progress'">
              <ShiftReturn
                v-if="sheetBatch"
                :sheet="sheetBatch"
                :busy="busy || loading"
                :stale="stale || sheetChanged"
                @replace="openSheet"
                @retry="retrySheet"
              />
              <p v-else>
                共 {{ entries.length }} 笔，合计变动
                {{ format(sum(entries.map((e) => e.qty))) }}
                啤。确认后自动更新生产状态和进度。
              </p>
              <CheckAdvice
                :items="unusualOutputs"
                :busy="busy || stale"
                :label="sheetBatch ? '重新选表' : '返回修改'"
                @select="sheetBatch ? openSheet() : revisitOutput($event)"
              />
              <p
                v-if="estimateMessage"
                :class="{ warn: !estimating && !previewReady }"
                role="status"
              >
                {{ estimateMessage }}
                <button
                  v-if="!stale && !estimating && !previewReady && previewBatch.length"
                  class="ic-btn"
                  @click="retryEstimate++"
                >
                  重新试算
                </button>
              </p>
              <details
                v-if="impact.following.length"
                class="ic-progress-impact"
                :open="!!impact.risk"
              >
                <summary :class="{ warn: impact.risk }">后续排期 · {{ impactSummary }}</summary>
                <small class="ic-advance-explain" v-if="impact.finished && impact.later"
                  >完工后下一单接到队首。机台按当前可用时间接排，不能倒排到过去。</small
                >
                <div v-for="d in impact.following" :key="d.row.id" class="ic-progress-delta">
                  <span
                    ><b>{{ d.row.machine }} · {{ d.row.mold }} {{ d.row.name }}</b>
                    <small>{{ d.row.bill }} · 交期 {{ d.row.due || '待核' }}</small>
                  </span>
                  <span v-if="d.change === 0 && d.row.slot?.start !== d.slot?.start"
                    >开啤 {{ time(d.row.slot?.start) }} → {{ time(d.slot?.start) }}</span
                  >
                  <span
                    v-else-if="
                      d.change === 0 &&
                      (d.row.slot?.change !== d.slot?.change || d.row.slot?.setup !== d.slot?.setup)
                    "
                    >{{ d.row.slot?.change }} {{ d.row.slot?.setup }} 分钟 → {{ d.slot?.change }}
                    {{ d.slot?.setup }} 分钟</span
                  >
                  <span v-else>完工 {{ time(d.from) }} → {{ time(d.to) }}</span>
                  <span
                    :class="{
                      risk: d.lost,
                      warn: d.uncertain,
                      'ic-good': d.gained,
                    }"
                  >
                    {{ d.before !== d.after ? delayText(d.before) + ' → ' : ''
                    }}{{ delayText(d.after) }}
                  </span>
                </div>
              </details>
              <div
                v-for="({ entry: e, row, result, changed, from, to }, i) in batchRows"
                :key="i"
                class="ic-line ic-batch-item"
              >
                <span>
                  <b>{{ row?.machine }} · {{ row?.bill }} · {{ row?.mold }}</b>
                  <small
                    >{{ e.day }} {{ e.shift }}　{{
                      [row?.color, row?.material].filter(Boolean).join(' · ')
                    }}</small
                  >
                  <small v-if="otherStation(e, row)" class="warn"
                    >上一班机台 {{ otherStation(e, row) }}，现排
                    {{ row?.machine }}，请按原班记录核对。</small
                  >
                  <small v-if="changed">预计完工 {{ time(from) }} → {{ time(to) }}</small>
                  <small v-if="result?.slot?.change === '生产中' && row?.status !== '生产中'">
                    确认后转为生产中
                  </small>
                  <small
                    v-else-if="
                      result?.slot && result.slot.change !== '生产中' && row?.status === '生产中'
                    "
                  >
                    确认后转为已排
                  </small>
                </span>
                <strong>
                  {{ e.mode === 'total' ? '实报 ' + format(e.actual) : '追加 ' + format(e.qty) }}
                  啤
                  <small v-if="sheetBatch" :class="{ warn: sheetBatch.entries[i]?.before != null }">
                    {{ sheetBatch.entries[i]?.cell }} ·
                    {{
                      sheetBatch.entries[i]?.before != null
                        ? '原 ' + format(sheetBatch.entries[i]?.before) + ' 啤'
                        : '新增'
                    }}
                  </small>
                  <small v-else-if="e.mode === 'total'">变动 {{ format(e.qty) }}</small>
                </strong>
                <span v-if="result">
                  {{
                    result.left <= 0
                      ? row && row.left > 0
                        ? '确认后自动完工'
                        : '已完工'
                      : '欠数 ' + format(result.left) + ' 啤'
                  }}
                  <small v-if="result.left <= 0">累计 {{ format(result.done) }} 啤</small>
                  <small v-else-if="result.kg != null">剩余用料 {{ format(result.kg) }} kg</small>
                </span>
                <button v-if="!sheetBatch" aria-label="移除此笔" @click="discardEntry(i)">
                  <X />
                </button>
              </div>
            </template>
            <template v-else-if="actionMenu === 'publish' && release">
              <div v-if="stale" class="ic-alert warn" role="alert">
                排期已更新，请刷新后重新核对发布范围。
                <button
                  type="button"
                  class="ic-btn"
                  :disabled="busy || loading"
                  @click="refreshPublication"
                >
                  刷新核对
                </button>
              </div>
              <div class="ic-publish-stats">
                <strong>本次发布 {{ release.chosen.length }} 条</strong>
                <span>新增 {{ release.added.length }}</span>
                <span>变更 {{ release.changed.length }}</span>
                <span :class="{ risk: release.removed.length }"
                  >撤下 {{ release.removed.length }}</span
                >
                <small>{{ versionInfo }}</small>
              </div>
              <p class="ic-publish-scope" :class="{ warn: selection.length }">
                {{
                  selection.length
                    ? '已勾选任务将替换本厂整份现场清单。'
                    : '按全部有效排机任务发布，筛选条件不改变发布范围。'
                }}
              </p>
              <p v-if="outsideSelection" class="warn">
                已选 {{ selection.length }} 条中有
                {{ outsideSelection }} 条不在当前视图，仍按勾选范围核对。
              </p>
              <CheckAdvice
                :items="standards"
                :busy="busy || stale"
                label="核对工模"
                @select="openCatalog(false, standards[$event]?.mold)"
              />
              <details v-if="release.late.length" class="ic-release-risk">
                <summary class="risk">预计入库晚于交期 · {{ release.late.length }} 条</summary>
                <div v-for="r in release.late" :key="r.id" class="ic-line">
                  <span
                    >{{ r.machine }} · {{ r.bill }} · {{ r.mold
                    }}<small
                      >{{ [r.sku, r.color, r.material].filter(Boolean).join(' · ') }}　欠
                      {{ format(r.left) }} 啤</small
                    >
                    <small
                      >交期 {{ r.due }}　预计入库 {{ r.slot?.stock?.slice(0, 10) }}</small
                    ></span
                  >
                  <strong class="risk">晚 {{ r.slot?.late }} 天</strong>
                </div>
              </details>
              <div v-if="release.missing.length || !release.chosen.length" class="ic-alert danger">
                请选择已安排机台的有效任务。
              </div>
              <div v-if="release.unready.length" class="ic-alert danger">
                有
                {{ release.unready.length }}
                条暂时不能发布。请先补正或从每台机队首连续选择可发布的任务。
              </div>
              <div v-for="{ row, reason } in release.unready" :key="row.id" class="ic-line">
                <span
                  >{{ row.machine }} · {{ row.bill }} · {{ row.mold
                  }}<small class="risk">{{ reason }}</small></span
                >
                <button class="ic-btn" @click="detail(row, '排机')">核对</button>
              </div>
              <template v-if="release.removed.length">
                <h3 class="risk">以下任务将从现场撤下</h3>
                <div class="ic-line" v-for="r in release.removed" :key="r.id">
                  <b>{{ r.machine }} · {{ r.mold }}</b
                  ><span
                    >{{ r.bill }} · {{ r.name
                    }}<small
                      >{{ [r.sku, r.color, r.material].filter(Boolean).join(' · ') }}　需啤
                      {{ format(r.qty) }}</small
                    ></span
                  >
                </div>
                <label class="ic-inline"
                  ><input v-model="acknowledged" type="checkbox" />已核对并确认撤下这
                  {{ release.removed.length }} 条任务</label
                >
              </template>
              <ReleaseReview :board="board" :release="release" :identifiers="identifiers" />
              <details v-if="board.releases && release.added.length">
                <summary>新增到现场 · {{ release.added.length }} 条</summary>
                <div v-for="r in release.added" :key="r.id" class="ic-line">
                  <span
                    >{{ r.machine }} · {{ r.bill }} · {{ r.mold
                    }}<small
                      >{{ r.name }} {{ identifiers.get(r.id) }} · {{ r.material }} ·
                      {{ r.color }}</small
                    ></span
                  >
                  <span>{{ time(r.slot?.end) }} 完工</span>
                </div>
              </details>
              <details :open="!board.releases">
                <summary>本次现场清单 · {{ release.chosen.length }} 条</summary>
                <div v-for="r in release.chosen" :key="r.id" class="ic-line">
                  <span
                    >{{ r.machine }} · {{ r.bill
                    }}<small>{{ r.mold }} · {{ r.name }} {{ identifiers.get(r.id) }}</small></span
                  >
                  <span
                    >{{ r.color }} · {{ r.material }}<small>{{ r.note }}</small></span
                  >
                  <span :class="{ risk: deliveryDays(r) }"
                    >{{ time(r.slot?.end) }}　{{
                      deliveryDays(r) == null
                        ? '交期待核'
                        : deliveryDays(r)
                          ? '晚 ' + deliveryDays(r) + ' 天'
                          : '预计完工'
                    }}</span
                  >
                </div>
              </details>
            </template>
            <p v-else-if="actionMenu === 'archive'">
              {{ byId.get(selection[0]!)?.bill }} ·
              {{ byId.get(selection[0]!)?.mold }}
              胶件已收齐。结清后归入历史归档，不会代填产量或确认还模。
            </p>
            <p v-else>已选择 {{ selection.length }} 条任务。确认后保存本次操作。</p>
          </div>
          <footer>
            <button class="ic-btn" :disabled="busy && actionMenu === 'progress'" @click="dismiss">
              {{ sheetBatch && !previewBatch.length ? '关闭' : '取消' }}</button
            ><button
              v-if="!sheetBatch || previewBatch.length"
              class="ic-btn primary"
              :disabled="
                busy ||
                (actionMenu === 'move' && !trial?.moves.length) ||
                (actionMenu === 'progress' && !previewReady) ||
                (actionMenu === 'publish' &&
                  (stale ||
                    loading ||
                    !release?.chosen.length ||
                    release.unready.length > 0 ||
                    release.missing.length > 0 ||
                    (!!release.removed.length && !acknowledged)))
              "
              @click="confirmAction"
            >
              {{
                actionMenu === 'move'
                  ? '应用到草稿'
                  : actionMenu === 'publish'
                    ? '确认发布'
                    : actionMenu === 'progress'
                      ? sheetBatch
                        ? '确认登记 ' + previewBatch.length + ' 笔'
                        : '确认本批产量'
                      : '确认'
              }}
            </button>
          </footer>
        </template>
      </section>
    </dialog>
  </div>
</template>
