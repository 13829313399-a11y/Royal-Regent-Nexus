<script setup lang="ts">
import { defineAsyncComponent, nextTick, ref, shallowRef, watch, computed, onBeforeUnmount } from 'vue'
import {
  Search,
  ListFilter,
  Columns3,
  Bookmark,
  Download,
  CalendarDays,
  RefreshCw,
  PanelBottomOpen,
  GitCompareArrows,
  ClipboardList,
  Cpu,
  ChevronDown,
  Layers3,
  Clock3,
} from '@lucide/vue'
import type { PlanningApi } from '@/api/injectionPlanning'
import {
  failure,
  shown,
  stateName,
  type DayResponse,
  type DayQuery,
  type DayRow,
  type Detail,
  type Layout,
  type PrivateView,
  type Rule,
} from './dailyTypes'
import ShiftDesk from './ShiftDesk.vue'
import DraftDesk from './DraftDesk.vue'
import DayGrid from './DayGrid.vue'
import DaySettings from './DaySettings.vue'
import DayDetail from './DayDetail.vue'
import './daily.css'
import type { DayView } from './navigation'
const AssistGantt = defineAsyncComponent(() => import('./AssistGantt.vue'))
const props = defineProps<{ api: PlanningApi; actions: string[]; view?: DayView; initialPlan?: string; initialDemand?: string }>()
const localView = ref<DayView>('plan')
const section = computed(() => props.view ?? localView.value)
function navigate(view: DayView) {
  if (props.view) emit('navigate', view)
  else localView.value = view
}
const grid = ref<InstanceType<typeof DayGrid>>()
const machineMenu = ref<HTMLDetailsElement>()
const focused = ref('')
const detailDirty = ref(false)
function setDetailDirty(value: boolean) {
  detailDirty.value = value
  emit('dirty', value)
}
function releaseDetail() {
  if (detailDirty.value && !window.confirm('放弃未登记的生产操作？')) return false
  if (detailDirty.value) setDetailDirty(false)
  return true
}
const emit = defineEmits<{ dirty: [v: boolean]; navigate: [view: DayView] }>()
const assistSelected = ref(''), assistPlan = ref(''), openDraftId = ref(props.initialPlan ?? '')
const incoming = ref<DayRow>()
const draftInitial = ref(props.initialDemand ?? ''),
  pasteText = ref(''),
  initialShift = ref('')
const applied = ref<DayQuery>()
const page = shallowRef<DayResponse>(),
  query = ref<DayQuery>({
    search: '',
    exact: true,
    filters: [],
    sort: null,
    descending: false,
    offset: 0,
    limit: 100,
  })
const layout = ref<Layout[]>([]),
  views = ref<PrivateView[]>([]),
  search = ref(''),
  mode = ref(''),
  field = ref(''),
  selected = ref(''),
  detail = shallowRef<Detail>()
const loading = ref(false),
  detailLoading = ref(false),
  error = ref(''),
  popupError = ref(''),
  notice = ref(''),
  reload = ref(0),
  detailError = ref('')
let generation = 0,
  detailGeneration = 0
let revertingQuery = false
onBeforeUnmount(() => {
  generation++
  detailGeneration++
})
watch(
  [query, reload],
  async () => {
    if (revertingQuery) {
      revertingQuery = false
      return
    }
    const submitted = JSON.parse(JSON.stringify(query.value)) as DayQuery
    if (applied.value && JSON.stringify(submitted) !== JSON.stringify(applied.value) && detailDirty.value) {
      if (!releaseDetail()) {
        revertingQuery = true
        query.value = JSON.parse(JSON.stringify(applied.value)) as DayQuery
        search.value = applied.value.search
        return
      }
      closeDetail(false)
    }
    const n = ++generation
    loading.value = true
    error.value = ''
    try {
      const data = await props.api.post<DayResponse>('/daily/query', submitted)
      if (n !== generation) return
      if (selected.value && !data.data.some((row) => row.id === selected.value)) {
        if (!releaseDetail()) {
          notice.value = '所选作业已移出最新结果，已保留当前画面及未提交的登记。'
          return
        }
        closeDetail(false)
      }
      applied.value = submitted
      page.value = data
      if (!data.data.some((row) => row.id === focused.value)) focused.value = data.data[0]?.id ?? ''
      if (!layout.value.length) {
        const first = ['machine', 'mold', 'order_no', 'required', 'completed', 'balance', 'end', 'slack']
        const order = (key: string) => (first.includes(key) ? first.indexOf(key) : first.length)
        layout.value = [...data.columns]
          .sort((a, b) => order(a.key) - order(b.key))
          .map((c) => ({
            key: c.key,
            visible: true,
            frozen: ['machine', 'mold', 'order_no'].includes(c.key),
            width:
              { machine: 105, name: 178, mold: 120, order_no: 145, note: 170 }[c.key] ??
              (c.type === 'time' ? 140 : 104),
          }))
      }
    } catch (e) {
      if (n === generation) {
        error.value = failure(e)
        if ((e as { response?: { status: number } }).response?.status === 403) page.value = undefined
      }
    } finally {
      if (n === generation) loading.value = false
    }
  },
  { immediate: true, deep: true },
)
const presets: Record<string, string[]> = {
  完整视图: [],
  排期: ['machine', 'mold', 'name', 'order_no', 'target', 'balance', 'start', 'end', 'stock_in', 'slack'],
  生产: ['machine', 'mold', 'name', 'order_no', 'required', 'completed', 'balance', 'day_shots', 'night_shots'],
  物料: [
    'machine',
    'mold',
    'name',
    'order_no',
    'material',
    'pigment',
    'runner_ratio',
    'net_weight',
    'material_kg',
    'warehouse',
  ],
  换模: [
    'machine',
    'mold',
    'name',
    'order_no',
    'color',
    'material',
    'mold_minutes',
    'color_minutes',
    'setup_minutes',
    'start',
  ],
}
function preset(name: string) {
  const keys = presets[name]
  if (!keys) return
  layout.value = layout.value.map((c) => ({
    ...c,
    visible: !keys.length || keys.includes(c.key),
  }))
  mode.value = ''
  notice.value = '已应用' + name + '视图'
}
async function showViews() {
  popupError.value = ''
  mode.value = 'views'
  try {
    views.value = (await props.api.get<{ data: PrivateView[] }>('/views')).data
  } catch (e) {
    popupError.value = failure(e)
  }
}
function filter(key = '') {
  field.value = key
  popupError.value = ''
  mode.value = 'filters'
}
function apply(filters: Rule[], sort: string, descending: boolean) {
  query.value = {
    ...query.value,
    filters,
    sort: sort || null,
    descending,
    offset: 0,
  }
  mode.value = ''
}
let trigger: HTMLElement | null = null
function edit(row: DayRow, k: string) {
  if (['day_shots', 'night_shots'].includes(k) && props.actions.includes('report_write')) {
    initialShift.value = k === 'night_shots' ? '夜班' : '白班'
    void select(row)
    return
  }
  if (['machine', 'mold'].includes(k) && props.actions.includes('plan_write')) {
    draftInitial.value = row.id
    pasteText.value = ''
    navigate('schedule')
    return
  }
  initialShift.value = ''
  void select(row)
}
function pasteQueue(text: string) {
  if (!props.actions.includes('plan_write')) {
    notice.value = '当前岗位仅可复制这些数据'
    return
  }
  draftInitial.value = ''
  pasteText.value = text
  navigate('schedule')
}
function closeDetail(restoreFocus = true) {
  initialShift.value = ''
  if (detailDirty.value) setDetailDirty(false)
  selected.value = ''
  detail.value = undefined
  detailLoading.value = false
  detailGeneration++
  detailError.value = ''
  void nextTick(() => {
    if (restoreFocus) {
      if (trigger?.isConnected) trigger.focus()
      else grid.value?.focusDemand(focused.value)
    }
    trigger = null
  })
}
async function select(row: DayRow) {
  if (selected.value === row.id && detailDirty.value) return
  if (selected.value && selected.value !== row.id && !releaseDetail()) return
  focused.value = row.id
  if (!selected.value) trigger = document.activeElement as HTMLElement
  selected.value = row.id
  detail.value = undefined
  detailError.value = ''
  detailLoading.value = true
  const n = ++detailGeneration
  try {
    const result = await props.api.get<Detail>('/daily/' + row.id)
    if (n === detailGeneration) detail.value = result
  } catch (e) {
    if (n === detailGeneration) detailError.value = failure(e)
  } finally {
    if (n === detailGeneration) detailLoading.value = false
  }
}
async function changed() {
  reload.value++
  if (!selected.value) return
  const n = ++detailGeneration
  try {
    const d = await props.api.get<Detail>('/daily/' + selected.value)
    if (n === detailGeneration) detail.value = d
  } catch (e) {
    if (n === detailGeneration) detailError.value = failure(e)
  }
}
async function save(name: string) {
  try {
    const old = views.value.find((v) => v.name === name)
    const q = { ...(applied.value ?? query.value), offset: 0 }
    await props.api.post('/views', {
      name,
      expected_version: old?.version ?? 0,
      query: q,
      columns: layout.value,
    })
    notice.value = '视图已保存'
    mode.value = ''
  } catch (e) {
    popupError.value = failure(e)
  }
}
function useView(v: PrivateView) {
  if (detailDirty.value) {
    if (!releaseDetail()) return
    closeDetail(false)
  }
  query.value = { ...v.query, offset: 0 }
  layout.value = v.columns
  search.value = v.query.search
  mode.value = ''
  notice.value = '已载入 ' + v.name
}
function openColumns() {
  field.value = ''
  mode.value = 'columns'
}
function openDraft() {
  draftInitial.value = ''
  pasteText.value = ''
  navigate('schedule')
}
function clearQuery() {
  search.value = ''
  query.value = { ...query.value, search: '', filters: [], offset: 0 }
}
function searchNow() {
  query.value = { ...query.value, search: search.value, offset: 0 }
}
async function download() {
  try {
    const csv = await props.api.post<string>('/daily/export', applied.value ?? query.value)
    const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }))
    const a = document.createElement('a')
    a.href = url
    a.download = '本厂生产日计划.csv'
    a.click()
    setTimeout(() => URL.revokeObjectURL(url), 1500)
    notice.value = '已导出当前筛选结果'
  } catch (e) {
    error.value = failure(e)
  }
}
function inspect(row: DayRow) {
  if (selected.value && selected.value !== row.id) {
    if (!releaseDetail()) return
    closeDetail(false)
  }
  focused.value = row.id
}
const focusedRow = computed(() => page.value?.data.find((row) => row.id === focused.value) || (incoming.value?.id === focused.value ? incoming.value : undefined))
function openAssist(demand: string, plan = '') {
  assistSelected.value=demand
  assistPlan.value=plan
  navigate('gantt')
}
async function backFromAssist(id:string){
  focused.value=id
  navigate('plan')
  if(page.value?.data.some(r=>r.id===id)){await nextTick();grid.value?.focusDemand(id);return}
  try{const d=await props.api.get<Detail>('/daily/'+encodeURIComponent(id));if(section.value==='plan'&&focused.value===id){incoming.value=d.row;notice.value='所选作业在当前筛选页外，可在底部检查带核对。'}}catch(e){if(section.value==='plan')error.value=failure(e)}
}
function assistDraft(plan:string,id:string){openDraftId.value=plan;draftInitial.value=id;assistPlan.value=plan;emit('dirty',false);navigate('schedule');reload.value++}
function assistFilter(term:string,precise:boolean){query.value={...query.value,search:term,exact:precise,offset:0};search.value=term}
const visibleMachines = computed(() => [
  ...new Map((page.value?.data ?? []).map((row) => [row.machine_id, row])).values(),
])
function locateMachine(row: DayRow) {
  if (machineMenu.value) machineMenu.value.open = false
  grid.value?.focusMachine(row.machine_id)
}
watch(section, (view, previous) => {
  if (view === 'gantt' && previous === 'plan') assistSelected.value=focused.value
  if (previous === 'schedule') {
    openDraftId.value=''
    draftInitial.value = ''
    pasteText.value = ''
  }
  if (view !== 'plan') {
    closeDetail(false)
    mode.value = ''
  }
})
const selectedRow = computed(() => page.value?.data.find((x) => x.id === selected.value))
</script>
<template>
  <section v-show="section === 'plan'" class="p2-work day-desk" aria-labelledby="day-title">
    <div class="day-command">
      <div class="daily-mast">
        <div class="title-cluster">
          <span class="module-icon"><Layers3 :size="21" /></span>
          <div>
            <h2 id="day-title">生产日计划</h2>
          </div>
        </div>
        <div class="stamp">
          <span class="live-dot"></span>{{ !page ? '读取中' : page.meta.published ? '正式发布' : '接管底账'
          }}<span v-if="page"> · 厂区修订 {{ page.meta.factory_revision }}</span>
        </div>
        <label class="day-date"
          ><CalendarDays :size="15" /><input
            aria-label="班次业务日"
            type="date"
            :value="query.business_date || page?.meta.business_date"
            @change="
              query = {
                ...query,
                business_date: ($event.target as HTMLInputElement).value || undefined,
                offset: 0,
              }
            "
        /></label>
      </div>
      <div class="work-tools day-tools">
        <form @submit.prevent="searchNow">
          <Search :size="16" /><input
            v-model="search"
            aria-label="查单"
            placeholder="单号、货号、工模或机号"
          /><label><input v-model="query.exact" type="checkbox" /> 精确</label><button>查找</button>
        </form>
        <button @click="filter()">
          <ListFilter />筛选 <b v-if="query.filters.length">{{ query.filters.length }}</b></button
        ><button @click="openColumns"><Columns3 />列设置</button
        ><button @click="showViews"><Bookmark />视图</button>
        <button v-if="actions.includes('report_write')" @click="navigate('shifts')">
          <ClipboardList />班次登记</button
        ><button
          v-if="actions.some((a) => ['plan_write', 'plan_publish'].includes(a))"
          class="schedule-action"
          @click="openDraft"
        >
          <GitCompareArrows />手工排程</button
        ><button v-if="actions.includes('export')" :disabled="loading || !!error" @click="download">
          <Download />导出</button
        ><button aria-label="刷新日计划" @click="reload++"><RefreshCw /></button>
      </div>
    </div>
    <div v-if="notice" class="p2-notice" role="status">{{ notice }}</div>
    <div v-if="loading" class="p2-notice" role="status">正在读取本厂日计划…</div>
    <div v-if="error" role="alert" class="p2-error">
      {{ error }} <button @click="reload++">重新读取</button>
      <button v-if="query.filters.length" @click="filter()">修改筛选</button>
    </div>
    <template v-if="page"
      ><div class="table-caption">
        <details ref="machineMenu" class="machine-index">
          <summary><Cpu :size="15" />本页机台<ChevronDown :size="13" /></summary>
          <div>
            <button
              v-for="row in visibleMachines"
              :key="row.machine_id || 'unassigned'"
              @click="locateMachine(row)"
            >
              {{ row.machine || '待分配机台' }}
            </button>
          </div>
        </details>
        <b>{{ query.sort ? '分析排序' : '机台队列' }}</b
        ><span>{{ page.pagination.total }} 条需求</span><span>待核 {{ page.meta.unknown }}</span
        ><span class="asof"
          >上海时间
          {{
            new Date(page.meta.as_of).toLocaleTimeString('zh-CN', {
              timeZone: 'Asia/Shanghai',
              hour12: false,
            })
          }}</span
        >
      </div>
      <DayGrid
        ref="grid"
        v-if="page.data.length"
        :page="page"
        :layout="layout"
        :analysis="!!query.sort"
        :selected="focused"
        @inspect="inspect"
        @select="
          (r) => {
            initialShift = ''
            select(r)
          }
        "
        @edit="edit"
        @paste="pasteQueue"
        @filter="filter"
        @resize="
          (k, w) => {
            const c = layout.find((x) => x.key === k)
            if (c) c.width = w
          }
        "
      />
      <div v-else class="p2-empty">
        <strong>{{ page.meta.source_count ? '没有符合条件的需求' : '本厂尚无生产需求' }}</strong>
        <p>
          {{ page.meta.source_count ? '可修改筛选条件或查询编号。' : '已核实的需求和接管队列将在这里显示。' }}
        </p>
        <button v-if="page.meta.source_count" @click="clearQuery">清除查询</button>
      </div>
      <section v-if="focusedRow" class="job-dock" aria-label="选中作业检查带">
        <div class="dock-id">
          <span>选中单号</span><strong>{{ focusedRow.order_no || focusedRow.demand_code }}</strong>
        </div>
        <div>
          <span>机台 / 实体工模</span><b>{{ shown(focusedRow.machine) }} / {{ shown(focusedRow.mold) }}</b>
        </div>
        <div>
          <span>已啤 / 订单</span
          ><b>{{ shown(focusedRow.completed) }} / {{ shown(focusedRow.required) }} <small>啤</small></b>
        </div>
        <div class="dock-eta">
          <span><Clock3 :size="12" /> 预计完工</span><b>{{ shown(focusedRow.end, 'end') }}</b>
        </div>
        <button v-if="actions.some(a=>['plan_read','plan_write','plan_publish'].includes(a))" @click="openAssist(focusedRow.id)">查看资源时间轴</button>
        <button v-if="!selected" @click="select(focusedRow)"><PanelBottomOpen :size="15" />展开作业检查</button>
        <span v-else class="dock-state">{{ stateName[focusedRow.actual] || '待核实' }}</span>
      </section>
      <DayDetail
        v-if="selected"
        :key="selected"
        :business-date="page?.meta.business_date"
        :initial-shift="initialShift"
        :api="api"
        :actions="actions"
        :detail="detail"
        :loading="detailLoading"
        :error="detailError"
        @dirty="setDetailDirty"
        @close="closeDetail"
        @retry="selectedRow && select(selectedRow)"
        @changed="changed"
      />
      <footer class="day-footer">
        <span
          >已知待生产 <b>{{ page.meta.total_remaining?.toLocaleString() ?? '—' }}</b> 啤 · 超啤
          <b>{{ page.meta.total_excess?.toLocaleString() ?? '—' }}</b> 啤</span
        ><span
          >{{ page.data.length ? query.offset + 1 : 0 }}–{{ query.offset + page.data.length }} /
          {{ page.pagination.total }}</span
        ><button :disabled="!query.offset" @click="query.offset = Math.max(0, query.offset - query.limit)">
          上一页</button
        ><button
          :disabled="query.offset + query.limit >= page.pagination.total"
          @click="query.offset += query.limit"
        >
          下一页
        </button>
      </footer>
      <DaySettings
        :mode="mode"
        :field="field"
        :columns="page.columns"
        :layout="layout"
        :query="query"
        :views="views"
        :error="popupError"
        @close="mode = ''"
        @apply="apply"
        @layout="layout = $event"
        @save="save"
        @load="useView"
        @preset="preset"
      />
    </template>
  </section>
  <AssistGantt v-if="section==='gantt'" :api="api" :actions="actions" :query="query" :initial="assistSelected||focused" :initial-plan="assistPlan" @selected="assistSelected=$event" @filter="assistFilter" @day="backFromAssist" @draft="assistDraft" @dirty="emit('dirty',$event)"/>
  <ShiftDesk
    v-if="section === 'shifts'"
    :business-date="page?.meta.business_date"
    :api="api"
    @close="navigate('plan')"
    @dirty="emit('dirty', $event)"
    @changed="reload++"
  />
  <DraftDesk
    v-if="section === 'schedule'"
    :published="page?.meta.published"
    :initial="draftInitial"
    :initial-plan="openDraftId"
    @assist="openAssist"
    :clipboard="pasteText"
    :api="api"
    :actions="actions"
    @close="navigate('plan')"
    @dirty="emit('dirty', $event)"
    @changed="reload++"
  />
</template>
