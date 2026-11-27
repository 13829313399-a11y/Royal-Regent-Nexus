<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import {
  ChartGantt,
  Cpu,
  Box,
  Crosshair,
  ChevronLeft,
  ChevronRight,
  RotateCw,
  Search,
  ScanLine,
  GitCompareArrows,
  CalendarRange,
  LockKeyhole,
  TriangleAlert,
  Layers3,
  ClipboardList,
  Clock3,
  ChevronDown,
} from '@lucide/vue'
import type { PlanningApi } from '@/api/injectionPlanning'
import DayDetail from './DayDetail.vue'
import LocalPlanDesk from './LocalPlanDesk.vue'
import MachineRecommendations from './MachineRecommendations.vue'
import ResourceTimeline from './ResourceTimeline.vue'
import { failure, type DayQuery, type Detail } from './dailyTypes'
import {
  hourMinute,
  fromInput,
  shanghaiDateTime,
  riskName,
  periodName,
  layerName,
  periodKey,
  type Period,
  type Work,
  type Timeline,
} from './assistTypes'
import type { Plan } from './scheduleTypes'
import './assist.css'
const props = defineProps<{
  api: PlanningApi
  actions: string[]
  query: DayQuery
  initial?: string
  initialPlan?: string
}>()
const emit = defineEmits<{
  dirty: [value: boolean]
  draft: [plan: string, demand: string]
  selected: [id: string]
  day: [id: string]
  filter: [search: string, exact: boolean]
}>()
const writable = computed(() => props.actions.includes('plan_write')),
  canDraft = computed(() => writable.value || props.actions.includes('plan_publish'))
const versions = ref<Plan[]>([]),
  version = ref(props.initialPlan || ''),
  versionError = ref('')
const axis = ref<'machine' | 'mold'>('machine'),
  resourceId = ref(''),
  late = ref(false),
  compare = ref(false)
const anchor = new Date()
const defaultDate = shanghaiDateTime(anchor).slice(0, 10) + 'T00:00'
const start = ref(defaultDate),
  end = ref(shanghaiDateTime(new Date(Date.parse(fromInput(defaultDate)) + 3 * 86400000)))
const startEdit = ref(start.value),
  endEdit = ref(end.value),
  search = ref(props.query.search),
  exact = ref(props.query.exact)
const offset = ref(0),
  unknownOffset = ref(0),
  barOffset = ref(0),
  refresh = ref(0)
const selected = ref(props.initial || ''),
  data = shallowRef<Timeline>(),
  loading = ref(false),
  error = ref(''),
  entryError = ref(''),
  poolOpen = ref(false)
const detail = shallowRef<Detail>(),
  detailLoading = ref(false),
  detailError = ref(''),
  detailOpen = ref(false),
  detailRetry = ref(0)
const inspectorTab = ref<'job' | 'machine' | 'occupancy'>('job'),
  target = ref(''),
  before = ref<string | null>(null),
  editOpen = ref(false),
  editKey = ref(0),
  localDirty = ref(false),
  detailDirty = ref(false)
const selectedPeriod = ref<Period>(),
  sourceChoice = ref('')
const inspector = ref<HTMLElement>(),
  adjustButton = ref<HTMLButtonElement>(),
  detailsButton = ref<HTMLButtonElement>(),
  plotRoot = ref<HTMLElement>(),
  previousFocus = ref<HTMLElement>()
const localScope = () => {
  if (localDirty.value && !window.confirm('放弃当前局部方案并更换范围？')) return false
  editOpen.value = false
  localDirty.value = false
  return true
}
watch([localDirty, detailDirty], () => emit('dirty', localDirty.value || detailDirty.value), {
  flush: 'sync',
})
const actualVersion = computed(() => data.value?.plan?.id || null)
const sectionName = (p: Plan) =>
  (({ draft: '草稿', published: '正式', superseded: '历史', discarded: '已撤销' })[p.status] || p.status) +
  ' v' +
  p.version +
  ' · ' +
  p.reason
async function loadVersions() {
  if (!canDraft.value) return
  try {
    const d = await props.api.get<{ data: Plan[] }>('/schedule/drafts')
    versions.value = d.data.filter((p) => p.status === 'draft' || p.status === 'published')
    versionError.value = ''
  } catch (e) {
    versionError.value = failure(e)
  }
}
onMounted(loadVersions)
let generation = 0
let displayedScope = ''
const displayedPage = ref({ resource: 0, period: 0, waiting: 0 })
onBeforeUnmount(() => generation++)
watch(
  [
    version,
    axis,
    start,
    end,
    resourceId,
    late,
    compare,
    offset,
    unknownOffset,
    barOffset,
    refresh,
    () => props.query,
  ],
  async () => {
    const n = ++generation
    const scopeKey = JSON.stringify([
      version.value,
      axis.value,
      start.value,
      end.value,
      resourceId.value,
      late.value,
      compare.value,
      props.query,
    ])
    const requestedPage = { resource: offset.value, period: barOffset.value, waiting: unknownOffset.value }
    if (scopeKey !== displayedScope) {
      data.value = undefined
      selectedPeriod.value = undefined
    }
    loading.value = true
    error.value = ''
    try {
      const result = await props.api.post<Timeline>('/assist/window', {
        plan_id: version.value || null,
        axis: axis.value,
        start: fromInput(start.value),
        end: fromInput(end.value),
        focus_id: selected.value || null,
        compare_published: compare.value,
        resource_id: resourceId.value || null,
        risk_only: late.value,
        query: { ...props.query, offset: 0 },
        offset: offset.value,
        limit: 12,
        task_offset: barOffset.value,
        unknown_offset: unknownOffset.value,
      })
      if (n === generation) {
        displayedScope = scopeKey
        displayedPage.value = requestedPage
        data.value = result
        const visible = [...result.tasks, ...result.unknown]
        if (
          !editOpen.value &&
          result.focused?.demand_id !== selected.value &&
          !visible.some((x) => x.demand_id === selected.value)
        ) {
          selected.value = visible[0]?.demand_id || ''
        }
        if (
          selectedPeriod.value &&
          !result.bars.some((b) => periodKey(b) === periodKey(selectedPeriod.value!))
        )
          selectedPeriod.value = undefined
        if (!result.bars.length && result.unknown_count) poolOpen.value = true
      }
    } catch (e) {
      if (n === generation) {
        error.value = failure(e)
        if (!editOpen.value) data.value = undefined
      }
    } finally {
      if (n === generation) loading.value = false
    }
  },
  { immediate: true },
)
watch(
  () => props.query.search,
  (v) => (search.value = v),
)
watch(
  () => props.query.exact,
  (v) => (exact.value = v),
)
watch(selected, (id) => {
  sourceChoice.value = ''
  if (id) emit('selected', id)
})
watch(
  [selected, actualVersion, detailRetry],
  async ([id], _, cleanup) => {
    let live = true
    cleanup(() => (live = false))
    detail.value = undefined
    detailError.value = ''
    if (!id) return
    detailLoading.value = true
    try {
      const result = await props.api.get<Detail>('/daily/' + encodeURIComponent(String(id)))
      if (live) detail.value = result
    } catch (e) {
      if (live) detailError.value = failure(e)
    } finally {
      if (live) detailLoading.value = false
    }
  },
  { immediate: true },
)
const work = computed<Work | undefined>(() => {
  const d = data.value
  const item =
    d?.tasks.find((x) => x.demand_id === selected.value) ||
    d?.unknown.find((x) => x.demand_id === selected.value) ||
    (d?.focused?.demand_id === selected.value ? d.focused : null)
  const source = detail.value?.sources?.find((s) => s.id === sourceChoice.value)
  if (item)
    return source
      ? {
          ...item,
          candidate_id: source.id,
          mold_id: source.mold_id || null,
          process_version: source.process_version || null,
          mold: source.mold,
        }
      : item
  const row = detail.value?.row
  if (!editOpen.value || !row || row.id !== selected.value) return
  return {
    demand_id: row.id,
    code: row.demand_code,
    order_no: row.order_no,
    name: row.name,
    machine_id: row.machine_id,
    machine: row.machine,
    mold_id: row.mold_id,
    mold: row.mold,
    process_version: row.process_version,
    sequence: row.sequence ?? null,
    locked: row.locked,
    protected: row.locked ? '人工锁定' : null,
    actual: row.actual,
    risk: 'unknown',
    remaining: row.remaining,
    target: row.target,
    due: row.due,
    stock_in: row.stock_in,
    slack: row.slack,
    start: row.start,
    setup_start: null,
    end: row.end,
    ready: row.ready,
  } as Work
})
function jumpTo(panel?: HTMLElement) {
  panel?.focus({ preventScroll: true })
  panel?.scrollIntoView({ block: 'start' })
}
function pageResources(delta: number) {
  offset.value += delta
  barOffset.value = 0
}
function inspectOccupation(id: string) {
  pick(id)
  inspectorTab.value = 'job'
}
function resetPages() {
  offset.value = 0
  unknownOffset.value = 0
  barOffset.value = 0
}
function updateVersion(e: Event) {
  const select = e.target as HTMLSelectElement
  if (!localScope()) {
    select.value = version.value
    return
  }
  version.value = select.value
  resetPages()
}
function range(a: string, b: string) {
  if (!a || !b || Date.parse(fromInput(a)) >= Date.parse(fromInput(b))) {
    entryError.value = '结束须晚于开始'
    return false
  }
  if (!localScope()) return false
  entryError.value = ''
  start.value = startEdit.value = a
  end.value = endEdit.value = b
  resetPages()
  return true
}
function zoom(hours: number) {
  const midpoint = (Date.parse(fromInput(start.value)) + Date.parse(fromInput(end.value))) / 2
  range(
    shanghaiDateTime(new Date(midpoint - hours * 1800000)),
    shanghaiDateTime(new Date(midpoint + hours * 1800000)),
  )
}
function locate(instant?: string, lane?: string | null) {
  if (!instant) return
  const span = Date.parse(fromInput(end.value)) - Date.parse(fromInput(start.value))
  const at = Date.parse(instant) - span / 5
  if (range(shanghaiDateTime(new Date(at)), shanghaiDateTime(new Date(at + span))) && lane)
    resourceId.value = lane
}
function changeAxis(v: 'machine' | 'mold') {
  if (v === axis.value || !localScope()) return
  axis.value = v
  resourceId.value = ''
  resetPages()
}
function pick(id: string) {
  selectedPeriod.value = undefined
  if (detailDirty.value && !window.confirm('放弃当前作业未登记的操作？')) return
  detailOpen.value = false
  detailDirty.value = false
  selected.value = id
}
function openLocal(id: string, machine = '', beforeId: string | null = null) {
  if (!writable.value || loading.value || !localScope()) return
  previousFocus.value = document.activeElement as HTMLElement
  pick(id)
  target.value = machine
  before.value = beforeId
  editKey.value++
  editOpen.value = true
  void nextTick(() => inspector.value?.scrollIntoView({ block: 'nearest' }))
}
function closeLocal() {
  editOpen.value = false
  localDirty.value = false
  void nextTick(() => (previousFocus.value?.isConnected ? previousFocus.value : adjustButton.value)?.focus())
}
function saved(id: string, demand: string) {
  localDirty.value = false
  editOpen.value = false
  emit('draft', id, demand)
}
function station(id: string) {
  if (!localScope()) return
  resourceId.value = id
  inspectorTab.value = 'occupancy'
  resetPages()
}
function submitSearch() {
  if (!localScope()) return
  resetPages()
  emit('filter', search.value, exact.value)
}
function reload() {
  if (!localScope()) return
  refresh.value++
  void loadVersions()
}
function showDetail() {
  detailOpen.value = true
}
function closeDetail() {
  detailOpen.value = false
  detailDirty.value = false
  void nextTick(() => detailsButton.value?.focus())
}
</script>
<template>
  <section class="p3-desk" aria-label="辅助排产工作台">
    <header class="p3-head">
      <div class="p3-heading">
        <span class="p3-sign"><ChartGantt :size="23" /></span>
        <div>
          <small>生产计划 / 资源时间轴</small>
          <h2>辅助排产</h2>
        </div>
      </div>
      <label class="p3-version"
        ><Layers3 :size="14" /><select aria-label="时间轴计划版本" :value="version" @change="updateVersion">
          <option value="">当前正式计划</option>
          <option v-for="p in versions" :key="p.id" :value="p.id">{{ sectionName(p) }}</option>
        </select></label
      >
      <span v-if="data" class="p3-revision">厂区修订 {{ data.revision }}</span
      ><button class="p3-refresh" aria-label="刷新辅助排产" @click="reload"><RotateCw :size="15" /></button>
    </header>
    <p v-if="versionError" role="alert">
      {{ versionError }} <button @click="loadVersions">重新读取版本</button>
    </p>
    <div class="p3-toolbar">
      <div class="p3-segment">
        <button :aria-pressed="axis === 'machine'" @click="changeAxis('machine')">
          <Cpu :size="14" />机台</button
        ><button :aria-pressed="axis === 'mold'" @click="changeAxis('mold')">
          <Box :size="14" />实体工模
        </button>
      </div>
      <form class="p3-dates" @submit.prevent="range(startEdit, endEdit)">
        <CalendarRange :size="15" /><input
          type="datetime-local"
          aria-label="时窗起点（上海）"
          v-model="startEdit"
        /><span>—</span
        ><input type="datetime-local" aria-label="时窗终点（上海）" v-model="endEdit" /><button>
          应用时窗
        </button>
      </form>
      <button class="p3-now-btn" @click="locate(data?.as_of)"><Crosshair :size="14" />此刻</button>
      <form class="p3-search" @submit.prevent="submitSearch">
        <Search :size="14" /><input
          v-model="search"
          aria-label="查找时间轴作业"
          placeholder="单号、工模或机台"
        /><label><input type="checkbox" v-model="exact" />精确</label><button>查找</button>
      </form>
    </div>
    <p v-if="entryError" role="alert">{{ entryError }}</p>
    <div class="p3-body">
      <section ref="plotRoot" tabindex="-1" class="p3-chart" aria-label="生产甘特图">
        <header class="p3-chart-head">
          <h3><ChartGantt :size="16" />生产甘特图</h3>
          <div class="p3-zoom">
            <button
              v-for="h in [12, 24, 72, 168]"
              :key="h"
              @click="zoom(h)"
              :aria-pressed="Date.parse(fromInput(end)) - Date.parse(fromInput(start)) === h * 3600000"
            >
              {{ h < 48 ? h + '小时' : h / 24 + '天' }}
            </button>
          </div>
          <label
            ><input
              type="checkbox"
              :checked="compare"
              @change="
                localScope() ? (compare = !compare) : (($event.target as HTMLInputElement).checked = compare)
              "
            />对照正式版</label
          >
          <label
            ><input
              type="checkbox"
              :checked="late"
              @change="localScope() ? (late = !late) : (($event.target as HTMLInputElement).checked = late)"
            />交期预警</label
          >
        </header>
        <div v-if="loading && !data" role="status" class="p3-empty">
          正在对齐本厂资源、正式指令与现场实绩…
        </div>
        <div v-else-if="loading" class="p3-updating" role="status">
          正在读取所选页，当前显示上一次完成的结果…
        </div>
        <div v-else-if="error" role="alert" class="p3-empty">
          {{ error }} <button @click="reload">重试</button>
        </div>
        <template v-if="data"
          ><div class="p3-legend">
            <span class="production">生产预测</span><span class="mold">换模</span
            ><span class="color">转色</span><span class="actual">现场实绩</span
            ><span class="downtime">停机</span
            ><span v-if="data.calendar?.length || data.shifts?.length" class="off">非工作时段</span
            ><span v-if="!data.shifts || !data.calendar" class="missing">厂历／班段待核</span
            ><span v-if="selectedPeriod ? selectedPeriod.due : work?.due" class="due"
              >{{ selectedPeriod ? layerName[selectedPeriod.layer] : '所选' }}内部交期</span
            ><span v-if="compare" class="published">正式基线</span><small>上海时间</small>
          </div>
          <div v-if="resourceId" class="p3-scope">
            <b>{{ data.resources[0]?.code || '所选资源' }}</b
            ><button @click="localScope() && ((resourceId = ''), resetPages())">显示全部资源</button>
          </div>
          <button v-if="work" class="p3-mobile-jump" @click="jumpTo(inspector)">查看所选作业 ↓</button>
          <ResourceTimeline
            :data="data"
            :selected="selected"
            :selected-period="selectedPeriod"
            :editable="writable && !loading"
            @pick="pick"
            @inspect="
              (b) => {
                if (b.demand_id === selected) {
                  selectedPeriod = b
                  if (!editOpen) inspectorTab = 'job'
                }
              }
            "
            @move="openLocal"
            @resource="station"
          />
          <div v-if="!data.bars.length" class="p3-empty inline">
            当前时窗无匹配的已知时段。可调整时窗或查看待核作业。
          </div>
          <div class="p3-pager">
            <span
              >{{ data.resource_count }} 个{{ axis === 'machine' ? '机台' : '实体模' }} ·
              {{ data.bar_count }} 个时段</span
            >
            <template v-if="data.resource_count > 12"
              ><button aria-label="上一组资源" :disabled="loading || !offset" @click="pageResources(-12)">
                <ChevronLeft :size="13" /></button
              >{{ displayedPage.resource + 1 }}–{{ Math.min(displayedPage.resource + 12, data.resource_count)
              }}<button
                aria-label="下一组资源"
                :disabled="loading || offset + 12 >= data.resource_count"
                @click="pageResources(12)"
              >
                <ChevronRight :size="13" /></button
            ></template>
            <template v-if="data.bar_count > 350"
              ><button :disabled="loading || !barOffset" @click="barOffset -= 350">上一组时段</button
              >{{ displayedPage.period + 1 }}–{{ Math.min(displayedPage.period + 350, data.bar_count)
              }}<button :disabled="loading || barOffset + 350 >= data.bar_count" @click="barOffset += 350">
                下一组时段
              </button></template
            >
          </div>
          <section class="p3-pool">
            <button class="p3-pool-title" :aria-expanded="poolOpen" @click="poolOpen = !poolOpen">
              <Clock3 :size="15" />待排与时间待核 <b>{{ data.unknown_count }}</b
              ><ChevronDown :size="14" />
            </button>
            <div v-if="poolOpen">
              <p v-if="!data.unknown.length">当前条件下没有待排或缺时作业。</p>
              <button
                v-for="u in data.unknown"
                :key="u.demand_id"
                class="p3-pool-row"
                :aria-pressed="selected === u.demand_id"
                @click="pick(u.demand_id)"
              >
                <b>{{ u.order_no || u.code }}</b
                ><span>{{ u.machine || '待选机' }} · {{ u.reasons?.join('；') }}</span>
              </button>
              <footer v-if="data.unknown_count > 30">
                <button :disabled="loading || !unknownOffset" @click="unknownOffset -= 30">上一页</button>
                {{ displayedPage.waiting + 1 }}–{{ Math.min(displayedPage.waiting + 30, data.unknown_count) }}
                <button
                  :disabled="loading || unknownOffset + 30 >= data.unknown_count"
                  @click="unknownOffset += 30"
                >
                  下一页
                </button>
              </footer>
            </div>
          </section></template
        >
      </section>
      <aside ref="inspector" tabindex="-1" class="p3-inspector" aria-label="作业与方案">
        <button class="p3-mobile-jump" @click="jumpTo(plotRoot)">↑ 返回时间轴</button>
        <template v-if="data">
          <LocalPlanDesk
            v-if="editOpen"
            :key="editKey"
            :api="api"
            :data="data"
            :active="work"
            :target="target"
            :before="before"
            @dirty="localDirty = $event"
            @close="closeLocal"
            @draft="saved"
          />
          <template v-else
            ><div class="p3-tabs">
              <button :aria-pressed="inspectorTab === 'job'" @click="inspectorTab = 'job'">作业</button
              ><button :aria-pressed="inspectorTab === 'machine'" @click="inspectorTab = 'machine'">
                推荐机台</button
              ><button :aria-pressed="inspectorTab === 'occupancy'" @click="inspectorTab = 'occupancy'">
                实体占用
              </button>
            </div>
            <div v-if="inspectorTab === 'occupancy'" class="p3-side-pad">
              <h3><Box :size="17" />现场占用</h3>
              <p v-if="!data.occupancy.length">本组资源未登记在机占用。</p>
              <button
                v-for="o in data.occupancy"
                :key="o.demand_id"
                class="p3-occ"
                @click="inspectOccupation(o.demand_id)"
              >
                <strong>{{ o.mold || '实体待核' }}</strong
                ><span>{{ o.machine }} · {{ o.code }}</span
                ><small>{{ o.at ? hourMinute(o.at) : '接管已见在机，起时待核' }} · 未释放</small>
              </button>
              <p class="p3-hint">切换至实体工模轴可核对同模各机的计划区间。</p>
            </div>
            <template v-else-if="work"
              ><div class="p3-job-head">
                <small>所选作业</small>
                <h3>{{ work.order_no || work.code }}</h3>
                <p>{{ work.name || work.code }}</p>
                <span class="p3-state" :class="work.risk">{{ riskName(work.risk) }}</span
                ><span v-if="work.protected" class="p3-state"
                  ><LockKeyhole :size="11" />{{ work.protected }}</span
                >
              </div>
              <label v-if="detail?.sources?.length && detail.sources.length > 1" class="p3-source-picker"
                >接管来源<select v-model="sourceChoice">
                  <option value="">当前作业依据</option>
                  <option v-for="source in detail.sources" :key="source.id" :value="source.id">
                    {{ source.sheet }} 第{{ source.row_no }}行 · {{ source.machine }} / {{ source.mold }}
                  </option>
                </select></label
              >
              <MachineRecommendations
                v-if="inspectorTab === 'machine'"
                :candidate="work.candidate_id"
                :as-of="data.as_of"
                :api="api"
                :demand="work.demand_id"
                :mold="work.mold_id"
                :process="work.process_version"
                :plan="version || null"
                :revision="data.revision"
                :editable="writable && !loading"
                @choose="(m) => openLocal(work!.demand_id, m)"
              />
              <div v-else class="p3-side-pad">
                <div v-if="selectedPeriod" class="p3-period-card">
                  <strong
                    >{{ layerName[selectedPeriod.layer] }} · {{ periodName[selectedPeriod.kind] }} ·
                    {{
                      selectedPeriod.machine ||
                      data.machines.find((m) => m.id === selectedPeriod?.machine_id)?.code ||
                      '机台待核'
                    }}{{ selectedPeriod.sequence != null ? ' #' + selectedPeriod.sequence : '' }}</strong
                  ><span
                    >{{ hourMinute(selectedPeriod.start) }} →
                    {{ selectedPeriod.end ? hourMinute(selectedPeriod.end) : '未释放' }}</span
                  >
                </div>
                <h4 class="p3-fact-source">
                  {{
                    work.planned === false
                      ? '尚未排入所选计划'
                      : (data.plan.status === 'draft' ? '草稿' : '正式计划') +
                        ' v' +
                        data.plan.version +
                        ' · 当前预测'
                  }}
                </h4>
                <div class="p3-quantities">
                  <div>
                    <small>剩余有效啤</small><b>{{ work.remaining ?? '待核' }} <i>啤</i></b>
                  </div>
                  <div>
                    <small>24h 标准产能</small><b>{{ work.target ?? '待核' }} <i>啤</i></b>
                  </div>
                </div>
                <dl class="p3-facts">
                  <dt>
                    {{
                      work.queue_kind === 'candidate'
                        ? '接管候选机 / 参考位'
                        : data.plan.status === 'draft'
                          ? '草稿机台 / 队位'
                          : '计划机台 / 队位'
                    }}
                  </dt>
                  <dd>{{ work.machine || '待排' }} · {{ work.sequence ?? '—' }}</dd>
                  <dt>实体工模</dt>
                  <dd>{{ work.mold || '待核实' }}</dd>
                  <dt>内部交期</dt>
                  <dd>{{ work.due || '待核实' }}</dd>
                  <dt>预计完工</dt>
                  <dd>{{ hourMinute(work.end) }}</dd>
                  <dt>预计入库</dt>
                  <dd>{{ hourMinute(work.stock_in) }}</dd>
                  <dt>交期差</dt>
                  <dd>{{ work.slack == null ? '待核实' : work.slack + ' 天' }}</dd>
                </dl>
                <p
                  v-if="
                    data.focused?.demand_id === work.demand_id &&
                    !data.tasks.some((t) => t.demand_id === selected)
                  "
                  class="p3-hint"
                >
                  所选作业在当前绘图区外。{{
                    work.start ? '可定位到它的生产时段。' : '生产时段待核，可查看来源记录。'
                  }}
                </p>
                <div v-if="work.reasons?.length" class="p3-evidence-reasons">
                  <b>时段依据</b>
                  <ul>
                    <li v-for="why in work.reasons" :key="why">{{ why }}</li>
                  </ul>
                  <button @click="inspectorTab = 'machine'">查看同厂机台核验</button>
                </div>
                <p v-if="work.conditional" class="p3-alert">
                  <TriangleAlert :size="14" />预测取决于签板或试装放行
                </p>
                <p class="p3-hint">按上海内部交期日末与预计入库比较。</p>
                <button
                  ref="adjustButton"
                  :disabled="loading"
                  v-if="writable"
                  class="p3-primary"
                  @click="openLocal(work.demand_id, work.machine_id || '')"
                >
                  <GitCompareArrows :size="14" />调整队列
                </button>
                <button ref="detailsButton" class="p3-secondary" @click="showDetail">
                  <ClipboardList :size="14" />来源、工程与生产记录
                </button>
                <button
                  v-if="selectedPeriod?.start || work.start"
                  class="p3-secondary"
                  @click="
                    locate(
                      selectedPeriod?.start || work.start || undefined,
                      selectedPeriod?.lane || (axis === 'machine' ? work.machine_id : work.mold_id),
                    )
                  "
                >
                  <ScanLine :size="14" />定位所选时段</button
                ><button class="p3-secondary" @click="emit('day', work.demand_id)">回到日计划</button>
              </div></template
            >
            <p v-else class="p3-empty">
              {{ detailError || '选择机台时段或待排作业，核对工模与交期。' }}
            </p></template
          ></template
        >
      </aside>
    </div>
    <DayDetail
      v-if="detailOpen"
      :api="api"
      :actions="actions.filter((a) => a === 'import_preview')"
      :detail="detail"
      :loading="detailLoading"
      :error="detailError"
      @close="closeDetail"
      @dirty="detailDirty = $event"
      @retry="detailRetry++"
      @changed="reload"
    />
  </section>
</template>
