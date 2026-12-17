<script setup lang="ts">
import { computed, ref, shallowRef, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { RouterLink, useRoute, useRouter, onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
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
  FileCheck2,
  ChartGantt,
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
import PlanGrid from './PlanGrid.vue'
import RecordPanel from './RecordPanel.vue'
import Exchange from './Exchange.vue'
import Operations from './Operations.vue'
import './center.css'
const props = defineProps<{ factory: string }>()
const f = props.factory,
  root = api(f),
  route = useRoute(),
  router = useRouter()
const tabs: Mode[] = ['排单', '产量登记', '换模安排', '外发跟踪', '完工归档', '基础资料']
const icons = [Table2, ClipboardPenLine, Wrench, Truck, Archive, Settings2]
const mode = ref<Mode>(route.query.view === 'floor' ? '换模安排' : '排单')
const report = computed(() => mode.value === '产量登记'),
  gridMode = computed(() => ['排单', '产量登记', '完工归档'].includes(mode.value))
const board = shallowRef<Board>(),
  floor = shallowRef<Floor>(),
  error = ref(''),
  info = ref(''),
  busy = ref(false),
  stale = ref(false),
  loading = ref(false)
const panel = ref(''),
  active = ref(''),
  date = ref(''),
  focusTab = ref('详情'),
  selection = ref<string[]>([]),
  entries = ref<Entry[]>([]),
  trial = shallowRef<Trial>(),
  timeline = ref(false)
const filter = ref<Preferences>(prefs()),
  scheme = ref(''),
  views = ref<Record<string, Preferences>>({}),
  actionMenu = ref(''),
  grid = ref<InstanceType<typeof PlanGrid>>()
const shown = shallowRef<Line[]>([])
const key = computed(() => ['ic1', board.value?.actor, f, mode.value].join(':'))
const stats = computed(() => board.value?.rows.filter((r) => r.status !== '已归档') || [])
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
const target = computed(() => byId.value.get(active.value))
const confirmedQty = computed(() => quantities(board.value?.shots || [], date.value))
const dayQty = computed(() =>
  entries.value.length
    ? quantities(board.value?.shots || [], date.value, entries.value)
    : confirmedQty.value,
)
const draft = computed(() => {
  const m: Record<string, number> = {}
  for (const i of entries.value) m[i.id] = (m[i.id] || 0) + i.qty
  return m
})
type Estimate = Pick<Line, 'done' | 'left' | 'slot' | 'kg' | 'value'>
const estimated = shallowRef<Record<string, Estimate>>({})
const estimateMessage = ref('')
watch(
  [entries, () => board.value?.version],
  ([batch, version], _, cleanup) => {
    estimated.value = {}
    estimateMessage.value = ''
    if (!batch.length || version == null) return
    estimateMessage.value = '正在试算完工时间…'
    const controller = new AbortController()
    const delayId = window.setTimeout(async () => {
      try {
        const { data } = await http.post<Record<string, Estimate>>(
          root + '/progress-preview',
          { version, entries: batch },
          { signal: controller.signal },
        )
        if (controller.signal.aborted) return
        estimated.value = data
        const affected = Object.keys(data).filter((id) => !draft.value[id]).length
        estimateMessage.value =
          '未确认试算 · ' + (affected ? '另有 ' + affected + ' 单时间变化' : '后续排期无变化')
      } catch (e) {
        if (!controller.signal.aborted) estimateMessage.value = '未能试算 · ' + getApiErrorMessage(e)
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
  left: sum(shown.value.map((x) => x.left)),
  risk: shown.value.filter((x) => x.slot?.late).length,
  unchecked: shown.value.filter(pending).length,
}))
const filtered = computed(() => {
  const p = filter.value,
    q = p.query.trim().toLowerCase(),
    station = new Map(machines.value.map((m) => [m.id, m]))
  // Keep the paper's row order until the batch is confirmed, including during a preview.
  const confirmed = confirmedQty.value
  return (board.value?.rows || []).filter((r) => {
    if (report.value && !r.machine) return false
    if ((mode.value === '完工归档') !== (r.status === '已归档')) return false
    if ((p.workshop && !station.has(r.machine)) || (p.machine && p.machine !== r.machine)) return false
    const ok =
      p.state === '全部' ||
      (p.state === '待核'
        ? pending(r)
        : p.state === '待排'
          ? !r.machine && !['外发', '等模'].includes(r.status)
          : p.state === '交期风险'
            ? r.slot?.late
            : p.state === '待完工'
              ? r.left <= 0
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
            ? confirmed.get(r.id + (a.field === 'day' ? '白班' : '夜班'))?.reduce((s, q) => s + q, 0)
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
    mode.value === '排单',
)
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
function setupPrefs() {
  views.value = loadPrefs(key.value, {})
  filter.value = filters.get(mode.value) ?? prefs(report.value)
  scheme.value = ''
}
function chooseView() {
  const v = views.value[scheme.value]
  filter.value = v ? JSON.parse(JSON.stringify(v)) : prefs(report.value)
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
  error.value = ''
  panel.value = ''
  actionMenu.value = ''
  trial.value = undefined
}
async function load(silent = false) {
  const id = ++readID
  if (!silent) {
    loading.value = true
    error.value = ''
  }
  try {
    if (mode.value === '换模安排') {
      const reply = await http.get<Floor>(root + '/floor')
      if (id === readID && alive) {
        floor.value = reply.data
        lost.value = false
        lastRead.value = new Date().toLocaleTimeString('zh-CN', { timeZone: 'Asia/Shanghai' })
      }
    } else {
      const data = await queryBoard(f)
      if (!alive || id !== readID) return
      const first = !board.value
      if (silent && (entries.value.length || panel.value || busy.value)) {
        if (data.version !== board.value?.version) stale.value = true
        return
      }
      board.value = data
      if (first) {
        setupPrefs()
        date.value = data.shift.day
      }
      stale.value = false
    }
  } catch (e) {
    if (mode.value === '换模安排') lost.value = true
    if (!silent) fail(e)
  } finally {
    if (id === readID) loading.value = false
  }
}
async function tick() {
  if (!alive || document.hidden || loading.value || busy.value) return
  if (mode.value === '换模安排') return load(true)
  if (!board.value) return
  try {
    const result = await http.get(root + '/revision')
    if (result.data.version !== board.value.version) {
      if (panel.value || entries.value.length || selection.value.length) stale.value = true
      else await load(true)
    } else stale.value = false
  } catch {
    stale.value = true
  }
}
async function changeMode(t: Mode) {
  if (t === mode.value) return
  scroll.set(mode.value, grid.value?.top() || 0)
  focused.set(mode.value, grid.value?.locate())
  filters.set(mode.value, filter.value)
  dismiss()
  selection.value = []
  mode.value = t
  timeline.value = false
  const query = { ...route.query }
  if (t === '换模安排') query.view = 'floor'
  else delete query.view
  if (route.query.view !== query.view) await router.replace({ query })
  if (t === '换模安排') {
    floor.value = undefined
    await load()
  } else {
    setupPrefs()
    if (!board.value || stale.value) await load()
    await nextTick()
    grid.value?.restore(focused.get(t), scroll.get(t) || 0)
  }
}
async function action(kind: string, payload: Record<string, unknown> = {}) {
  if (!board.value || busy.value) return false
  error.value = ''
  if (stale.value) {
    fail('排期已更新，请先刷新核对。')
    return false
  }
  busy.value = true
  const data = { version: board.value.version, kind, ...payload },
    encoded = JSON.stringify(data)
  if (draftContent !== encoded) {
    draftContent = encoded
    draftKey = crypto.randomUUID()
  }
  try {
    await http.post(root + '/actions', { ...data, key: draftKey })
    if (kind === 'progress' && payload.entries === entries.value) entries.value = []
    if (!(kind === 'master' && panel.value === 'record')) dismiss()
    selection.value = []
    draftContent = ''
    await load()
    notice(kind === 'publish' ? '已发布，换模安排已更新' : '已保存 · 版本 ' + board.value.version)
    return true
  } catch (e) {
    fail(e)
    return false
  } finally {
    busy.value = false
  }
}
function detail(r: Line, t = '详情', s = '') {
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
function askAction(k: string) {
  actionMenu.value = k
  panel.value = 'confirm'
}
function confirmAction() {
  const kind = actionMenu.value
  if (kind === 'progress') return action(kind, { entries: entries.value })
  if (kind === 'move') return action(kind, { moves: trial.value?.moves })
  return action(kind, { ids: selection.value })
}
async function simulate(m: Move) {
  if (!board.value || busy.value) return
  error.value = ''
  busy.value = true
  try {
    const result = await http.post<Trial>(
      root + '/simulate',
      { version: board.value.version, ...m },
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
  entries.value.push(...values)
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
function imported() {
  refresh()
  notice('导入完成')
}
function restoreColumns() {
  filter.value.fields = prefs(report.value).fields
  filter.value.widths = {}
}
function refresh() {
  dismiss()
  void load()
}
function protect(e: BeforeUnloadEvent) {
  if (entries.value.length) {
    e.preventDefault()
    e.returnValue = ''
  }
}
function leave() {
  return !entries.value.length || window.confirm('仍有未确认产量，离开会丢失这些输入。确定离开？')
}
onBeforeRouteLeave(leave)
onBeforeRouteUpdate((to, from) => to.query.factory === from.query.factory || leave())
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
watch([filtered, mode], () => {
  selection.value = selection.value.filter((id) => filtered.value.some((r) => r.id === id))
})
const confirms: Record<string, string> = {
  publish: '发布换模安排',
  progress: '核对本批登记',
  archive: '归档已完工订单',
  restore: '恢复归档记录',
  move: '试排影响',
  lock: '切换锁定状态',
}
const changes = computed(
  () =>
    trial.value?.diff
      .slice()
      .sort(
        (a, b) => (b.new?.late || 0) - (b.old?.late || 0) - ((a.new?.late || 0) - (a.old?.late || 0)),
      ) || [],
)
</script>
<template>
  <div class="ic">
    <header class="ic-top">
      <RouterLink
        class="ic-home"
        :to="{ path: '/modules/production', query: { factory: f } }"
        title="返回生产部"
        ><ArrowLeft
      /></RouterLink>
      <div class="ic-mark"><Layers3 /></div>
      <h1>注塑排产中枢</h1>
      <span class="ic-plant">{{ plants[f] }}</span>
      <span class="ic-trial" v-if="mode !== '换模安排' && board?.source">{{
        board.source.split(' · ')[1]
      }}</span>
      <div class="ic-spacer" />
      <template v-if="board && gridMode">
        <button class="ic-btn" @click="panel = '导入'"><Upload />导入</button>
        <button class="ic-btn" @click="panel = '导出'"><Download />导出</button>
        <button class="ic-btn" @click="panel = '打印'"><Printer />打印登记表</button>
        <button v-if="mode === '排单'" class="ic-btn primary" @click="askAction('publish')">
          <Send />发布排期
        </button>
        <button
          v-if="report"
          class="ic-btn primary ic-commit"
          :disabled="!entries.length"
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
      <button v-for="(t, i) in tabs" :key="t" :aria-selected="mode === t" @click="changeMode(t)">
        <component :is="icons[i]" />{{ t
        }}<i v-if="t === '产量登记' && entries.length">{{ entries.length }}</i>
      </button>
      <div class="ic-spacer" />
      <span v-if="board && mode !== '换模安排'" class="ic-version"
        >草稿 V{{ board.version }}　{{ board.releases ? '已发布 V' + board.releases : '尚未发布' }}</span
      >
    </nav>
    <div v-if="lost && mode === '换模安排'" class="ic-alert danger">
      连接中断 · 显示上次读取的安排 {{ lastRead }}，请重新核对。<button @click="load()">重试</button>
    </div>
    <div v-if="stale && mode !== '换模安排'" class="ic-alert">
      其他窗口已更新或连接已中断，刷新后核对再提交。<button @click="refresh">刷新排期</button>
    </div>
    <div v-if="error && !panel" class="ic-alert danger" role="alert">
      {{ error }}<button @click="error = ''">关闭</button>
    </div>
    <div v-if="info" class="ic-toast" role="status"><Check />{{ info }}</div>
    <main v-if="board && gridMode" class="ic-paper">
      <div class="ic-tools" :class="{ report }">
        <label class="ic-search"
          ><Search /><input
            v-model="filter.query"
            placeholder="搜索单号、工模、货号…"
            aria-label="搜索订单"
        /></label>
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
        <select v-if="mode !== '完工归档'" v-model="filter.state" aria-label="状态">
          <option v-for="s in states" :key="s" :value="s">{{ s === '全部' ? '全部状态' : s }}</option>
        </select>
        <button class="ic-btn plain" @click="panel = '筛选'">
          <SlidersHorizontal />筛选{{ filter.filters.length || '' }}
        </button>
        <button class="ic-btn plain" @click="panel = '字段'"><Columns3 />字段</button>
        <button class="ic-btn plain" @click="panel = '视图'">
          <Bookmark />{{ scheme || '我的视图' }}
        </button>
        <div class="ic-spacer" />
        <template v-if="mode === '排单'">
          <button class="ic-btn" @click="newLine"><Plus />新增</button>
          <div class="ic-switch">
            <button :class="{ on: !timeline }" @click="timeline = false"><Table2 />表格</button
            ><button :class="{ on: timeline }" @click="timeline = true"><ChartGantt />时间轴</button>
          </div>
        </template>
        <template v-if="report"
          ><button class="ic-btn" v-if="board.source" @click="date = '2026-11-25'">原表末班</button
          ><label class="ic-date"
            ><CalendarDays />生产日<input type="date" v-model="date" aria-label="生产日" /></label
          ><button
            class="ic-icon"
            :disabled="!entries.length"
            title="撤销上次录入"
            @click="entries.pop()"
          >
            <Undo2 /></button
        ></template>
      </div>
      <div v-if="selection.length" class="ic-selectbar">
        <b>已选 {{ selection.length }} 条</b>
        <button v-if="mode === '排单'" @click="simulate({ machine: '', ids: selection })">
          推荐试排
        </button>
        <button v-if="mode === '排单'" @click="askAction('lock')"><LockKeyhole />切换锁定</button>
        <button v-if="mode === '排单'" @click="detail(byId.get(selection[0]!)!, '外发')">
          随模外发
        </button>
        <button v-if="mode !== '完工归档'" @click="askAction('archive')"><Archive />完工归档</button>
        <button v-else @click="askAction('restore')">恢复订单</button>
        <button @click="selection = []">取消选择</button>
      </div>
      <PlanGrid
        ref="grid"
        :board="board"
        :rows="filtered"
        :machines="machines"
        :report="report"
        :timeline="timeline"
        :day="date"
        :day-qty="dayQty"
        :confirmed-qty="confirmedQty"
        :projection="projection"
        :draft="draft"
        :show-empty="showEmpty"
        :mode="mode"
        :selected="selection"
        :active="active"
        v-model:prefs="filter"
        @select="selection = $event"
        @details="detail"
        @sorted="shown = $event"
        @add="add"
        @move="simulate"
        @error="fail"
      />
      <footer class="ic-bottom">
        <strong>{{ format(summary.count) }} 条明细</strong
        ><button
          v-if="mode === '排单'"
          @click="filter.state = filter.state === '待排' ? '全部' : '待排'"
        >
          待排
          {{ stats.filter((x) => !x.machine && !['等模', '外发'].includes(x.status)).length }}</button
        ><span
          >欠数 <b>{{ format(summary.left) }}</b> 啤</span
        >
        <button class="risk" @click="filter.state = filter.state === '交期风险' ? '全部' : '交期风险'">
          交期风险 {{ summary.risk }}
        </button>
        <button class="warn" @click="filter.state = filter.state === '待核' ? '全部' : '待核'">
          待核 {{ summary.unchecked }}
        </button>
        <div class="ic-spacer" />
        <span v-if="report">{{
          estimateMessage || '输入新增啤数 · Enter 下一行 · 点击累计查看明细'
        }}</span
        ><span v-else-if="mode === '排单'">拖动行首试排 · 双击查看明细</span>
        <button v-if="mode === '排单'" @click="panel = '日历'">
          <Clock3 />排期基准 {{ time(board.at) }}
        </button>
      </footer>
    </main>
    <Operations
      v-else-if="mode === '换模安排' || board"
      :mode="mode"
      :floor="floor"
      :board="board"
      :factory="f"
      :action="action"
      :busy="busy"
      @error="fail"
      @detail="detail"
    />
    <div v-else class="ic-empty">
      {{ loading ? '正在读取排期…' : '暂时无法读取本厂数据' }} <button @click="load()">重新读取</button>
    </div>

    <dialog
      ref="dialog"
      :class="[
        'ic-dialog',
        {
          drawer: panel === 'record',
          wide: ['打印', '导出', '导入'].includes(panel) || actionMenu === 'move',
        },
      ]"
      @cancel.prevent="dismiss"
      @click.self="dismiss"
    >
      <section v-if="panel && board">
        <header>
          <h2>
            {{
              panel === 'record'
                ? target?.name || '新增订单'
                : panel === 'confirm'
                  ? confirms[actionMenu]
                  : panel
            }}
          </h2>
          <div class="ic-spacer" />
          <button class="ic-icon" aria-label="关闭" @click="dismiss"><X /></button>
        </header>
        <div v-if="error" class="ic-alert danger" role="alert">
          {{ error }}<button @click="error = ''">知道了</button>
        </div>
        <RecordPanel
          :entries="entries"
          :day="date"
          :shift="chosenShift"
          v-if="panel === 'record'"
          :key="active"
          :tab="focusTab"
          :line="target"
          :board="board"
          :action="action"
          :busy="busy"
          @move="simulate"
          @error="fail"
          @close="dismiss"
        />
        <Exchange
          v-else-if="['打印', '导出', '导入'].includes(panel)"
          :kind="panel"
          :board="board"
          :rows="printable"
          :selection="selection"
          :pending="entries.length"
          :fields="filter.fields"
          :date="date"
          @error="fail"
          @imported="imported"
        />
        <template v-else-if="panel === '字段'">
          <div class="ic-body">
            <div class="ic-inline">
              <label
                >冻结前
                <input class="ic-small" type="number" min="0" max="5" v-model.number="filter.freeze" />
                列</label
              ><button @click="restoreColumns">还原默认</button>
            </div>
            <p>列标题可拖动排序或拉宽。已选字段按显示次序排列。</p>
            <div class="ic-chips">
              <div v-for="(k, i) in filter.fields" :key="k">
                <button :disabled="i === 0" @click="shiftCol(i, -1)">‹</button>{{ board.labels[k]
                }}<button :disabled="i === filter.fields.length - 1" @click="shiftCol(i, 1)">›</button>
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
                <option v-for="k in choices" :key="k" :value="k">{{ board.labels[k] }}</option>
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
              @click="filter.filters.push({ field: 'material', op: '包含', value: '' })"
            >
              <Plus />添加条件
            </button>
          </div>
          <footer>
            <button class="ic-btn" @click="filter = prefs(report)">清除全部</button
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
                <div v-for="(n, i) in ['时间待核', '迟期订单', '迟期总天数', '换模次数']" :key="n">
                  {{ n
                  }}<b :class="{ risk: trial.next[i]! > trial.previous[i]! }"
                    >{{ trial.previous[i] }} <MoveRight /> {{ trial.next[i] }}</b
                  >
                </div>
              </div>
              <p>
                <b>{{ changes.length }} 条时间或工艺变动</b>　<span class="risk"
                  >新增迟期 {{ changes.filter((d) => d.old?.late === 0 && d.new?.late).length }} 单</span
                >　待核任务暂不计入迟期数
              </p>
              <p v-if="trial.skipped.length" class="warn">
                {{ trial.skipped.length }}
                条暂无可自动安排的组合。请核准机模、补齐工艺参数或检查锁定任务。
              </p>
              <p v-for="m in trial.moves" :key="m.ids[0]">
                {{ m.ids.map((id) => byId.get(id)?.bill).join('、') }} → {{ m.machine }} ·
                {{ m.before ? '插在 ' + byId.get(m.before)?.bill + ' 前' : '排到末尾' }}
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
                      {{ byId.get(d.id)?.bill }}<small>{{ byId.get(d.id)?.mold }}</small
                      >{{ byId.get(d.id)?.machine || '待排' }} →
                      {{
                        trial.moves.find((m) => m.ids.includes(d.id))?.machine || byId.get(d.id)?.machine
                      }}
                    </td>
                    <td>开工<br />完工<br />入库</td>
                    <td v-for="x in [d.old, d.new]" :key="x === d.old ? 'old' : 'new'">
                      {{ time(x?.start) }}<br />{{ time(x?.end) }}<br />{{ time(x?.stock) }}
                    </td>
                    <td :class="{ risk: d.new?.late }">
                      <b>{{ delay(d.old?.end, d.new?.end) }}</b> · {{ lateText(d.old?.late, d.new?.late)
                      }}<small>{{ d.new?.change }} {{ d.new?.setup }} 分钟</small
                      ><small class="warn">{{
                        d.new?.issues.join('、') || d.new?.reasons.join('、')
                      }}</small>
                    </td>
                  </tr>
                </tbody>
              </table>
            </template>
            <template v-else-if="actionMenu === 'progress'"
              ><p>
                共 {{ entries.length }} 笔，新增
                {{ format(sum(entries.map((e) => e.qty))) }} 啤。确认后更新已发布任务进度。
              </p>
              <p class="warn" v-if="estimateMessage">{{ estimateMessage }}</p>
              <div v-for="id in Object.keys(draft)" :key="id" class="ic-line">
                <template v-if="estimated[id]">
                  <span
                    >{{ byId.get(id)?.bill }} · {{ byId.get(id)?.mold
                    }}<small
                      >预计完工 {{ time(byId.get(id)?.slot?.end) }} →
                      {{ estimated[id]!.left <= 0 ? '待完工' : time(estimated[id]!.slot?.end) }}</small
                    ></span
                  >
                  <span
                    >{{ estimated[id]!.left < 0 ? '超啤' : '欠数' }}
                    {{ format(Math.abs(estimated[id]!.left)) }} 啤<small
                      >剩余用料 {{ format(estimated[id]!.kg) }} kg</small
                    ></span
                  >
                </template>
              </div>
              <div v-for="(e, i) in entries" :key="i" class="ic-line">
                <span
                  >{{ byId.get(e.id)?.machine }} · {{ byId.get(e.id)?.bill
                  }}<small>{{ e.day }} {{ e.shift }} · {{ byId.get(e.id)?.mold }}</small></span
                ><strong>+ {{ format(e.qty) }}</strong
                ><button @click="entries.splice(i, 1)"><X /></button></div
            ></template>
            <template v-else-if="actionMenu === 'publish'"
              ><p>
                本次将以{{
                  selection.length ? '选中任务' : '全部有效排机任务'
                }}替换现场清单，先前未选入的任务将撤下。请从每台机的队首连续选择。
              </p>
              <div
                v-for="r in board.rows.filter(
                  (a) => a.slot && (!selection.length || selection.includes(a.id)),
                )"
                :key="r.id"
                class="ic-line"
              >
                <span
                  >{{ r.machine }} · {{ r.bill }}<small>{{ r.mold }}</small></span
                ><span :class="{ warn: pending(r) }">{{
                  r.slot?.issues.join('、') || r.slot?.reasons.join('、') || '可发布'
                }}</span>
              </div></template
            >
            <p v-else>已选择 {{ selection.length }} 条任务。确认后保存本次操作。</p>
          </div>
          <footer>
            <button class="ic-btn" @click="dismiss">取消</button
            ><button
              class="ic-btn primary"
              :disabled="
                busy ||
                (actionMenu === 'move' && !trial?.moves.length) ||
                (actionMenu === 'progress' && !entries.length)
              "
              @click="confirmAction"
            >
              {{ actionMenu === 'move' ? '应用到草稿' : '确认' }}
            </button>
          </footer>
        </template>
      </section>
    </dialog>
  </div>
</template>
