<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  Activity,
  CheckCircle2,
  ChevronDown,
  CircleHelp,
  Clock3,
  Inbox,
  ListTodo,
  RefreshCw,
  Search,
  SlidersHorizontal,
  X,
} from '@lucide/vue'
import { factoryContexts } from '@/data/enterpriseMock'
import {
  Button,
  Checkbox,
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
  Drawer,
  DrawerContent,
  DrawerClose,
  DrawerDescription,
  DrawerTitle,
  Input,
  Popover,
  PopoverContent,
  PopoverTrigger,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Switch,
  Tabs,
  TabsList,
  TabsTrigger,
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '@/components/ui'
import { useWorkCenterStore, defaultWorkQuery } from '@/stores/workCenter'
import { useMediaQuery } from '@/composables/useMediaQuery'
import { useControlFeedback } from '@/features/route-motion/useControlFeedback'
import { useLocalMotion } from '@/features/route-motion/useLocalMotion'
import { useDetailMotion } from '@/features/route-motion/useDetailMotion'
import { useAuthStore } from '@/stores/auth'
import { useAppStore } from '@/stores/app'
import { moduleMeta } from '@/features/work-center/metadata'
import { registerAssistantSelection } from '@/features/assistant/selection'
import WorkEntryRow from '@/features/work-center/WorkEntryRow.vue'
import WorkEntryDetail from '@/features/work-center/WorkEntryDetail.vue'
import WorkCenterHealth from '@/features/work-center/WorkCenterHealth.vue'
import WorkPulseBar from '@/features/work-center/WorkPulseBar.vue'
import { sourceLabel, workEmptyState, verificationCount } from '@/features/work-center/health'
import { attentionGroup, canArchive, normalizeFactory } from '@/features/work-center/metadata'
import { activityGroup, isSnoozed, snoozePresets } from '@/features/work-center/time'
import { useWorkActions } from '@/features/work-center/useWorkActions'
import { useWorkCenterShortcuts } from '@/features/work-center/useWorkCenterShortcuts'
import type { WorkEntry, WorkPreferences, WorkQuery, WorkSort, WorkView } from '@/features/work-center/types'

const center = useWorkCenterStore(),
  actions = useWorkActions(),
  router = useRouter(),
  route = useRoute()
const root = ref<HTMLElement>(),
  compact = useMediaQuery('(width < 1024px)'),
  mobile = useMediaQuery('(width < 640px)'),
  search = ref(''),
  checked = ref<string[]>([])
const localMotion = useLocalMotion(), auth = useAuthStore(), app = useAppStore()
const feedback = useControlFeedback(localMotion)
const handoff = useDetailMotion(localMotion, () => JSON.stringify([center.snapshot?.context.viewer_key,
  auth.currentUser?.id, auth.authorizationVersion, app.activeFactoryId, compact.value]))
const refreshIcon = ref<HTMLElement>()
async function refreshItems() {
  const viewer = center.snapshot?.context.viewer_key
  if (await center.refresh() && viewer && center.snapshot?.context.viewer_key === viewer) {
    feedback.confirm(refreshIcon.value?.querySelector('svg') ?? null)
  }
}
const helpOpen = ref(false),
  showSnoozed = ref(false),
  loadingEntry = ref(false)
const orderedViews = [
  { id: 'todo', label: '待办', count: 'actionable_total' },
  { id: 'activity', label: '最新进展', count: 'recent_activity_total', hint: '过去 24 小时有变动的当前事项' },
  { id: 'waiting', label: '我在等待', count: 'waiting_total' },
  { id: 'info', label: '知会', count: 'info_total' },
  { id: 'history', label: '历史', count: 'history_recent_total', hint: '近 14 天结束的事项' },
] as const
const metrics = [
  { id: 'todo', label: '待我处理', count: 'actionable_total', icon: ListTodo },
  { id: 'activity', label: '今日新进展', count: 'recent_activity_total', icon: Activity, hint: '过去 24 小时有变动的当前事项' },
  { id: 'waiting', label: '我在等待', count: 'waiting_total', icon: Clock3 },
  { id: 'info', label: '未读知会', count: 'info_unread_total', icon: Inbox },
] as const
const sorts = [
  { id: 'smart', label: '智能优先', detail: '到期置顶 + 最新' },
  { id: 'latest', label: '最新变动优先' },
  { id: 'oldest', label: '等待最久优先' },
] as const
const views = new Set<WorkView>([...orderedViews.map(item => item.id), 'assigned', 'team', 'verification'])
const primary = computed(() =>
  ['assigned', 'team'].includes(center.query.view) ? 'todo' : center.query.view,
)
const activeSort = computed(() => primary.value === 'activity' ? 'latest' : center.query.sort)
const sortLabel = computed(() => sorts.find(sort => sort.id === activeSort.value)?.label)
const snap = computed(() => center.snapshot),
  time = computed(() => snap.value?.context.server_time)
const range = computed(() => {
  const name = factoryContexts.find(factory => factory.id === center.query.factory_scope)?.shortName
  return name ? `仅看：${name}` : '全部授权范围'
})
const entryId = computed(() => (typeof route.query.entry === 'string' ? route.query.entry : ''))
const drawerOpen = computed(
  () => compact.value && !!entryId.value && (center.selected?.id === entryId.value || loadingEntry.value),
)
const rows = computed(() => snap.value?.items ?? [])
const active = computed(() => {
  const items = rows.value.filter(item => !isSnoozed(item, time.value))
  if (center.query.sort === 'smart' && primary.value !== 'activity') {
    items.sort((a, b) => Number(b.personal.pinned) - Number(a.personal.pinned))
  }
  return items
})
const deferred = computed(() => rows.value.filter((item) => isSnoozed(item, time.value)))
type Grouping = 'priority' | 'module' | 'time' | 'none'
const chosenGrouping = ref<Grouping>()
watch(primary, () => { chosenGrouping.value = undefined })
const grouping = computed({
  get: () => chosenGrouping.value ?? (primary.value === 'activity' ? 'time' :
    primary.value === 'todo' && center.query.sort === 'smart' ? 'priority' : 'none'),
  set: (value: Grouping) => { chosenGrouping.value = value },
})
const grouped = computed((previous?: { mode: Grouping; groups: [string, WorkEntry[]][] }) => {
  const mode = grouping.value
  if (center.pendingRefresh && previous?.mode === mode) {
    const rowsById = new Map(active.value.map(item => [item.id, item]))
    const groups = previous.groups.map(([name, items]): [string, WorkEntry[]] => [name,
      items.map(item => rowsById.get(item.id)).filter(item => item !== undefined),
    ]).filter(([, items]) => items.length)
    return { mode, groups }
  }
  const collected = new Map<string, WorkEntry[]>()
  for (const item of active.value) {
    const label = mode === 'module' ? item.module :
      mode === 'time' ? activityGroup(item, time.value) :
      mode === 'priority' ? attentionGroup(item) : ''
    const group = collected.get(label) ?? []
    group.push(item)
    collected.set(label, group)
  }
  const rank = mode === 'time' ? ['今天', '近 7 天', '更早', '时间未记录'] :
    ['逾期 / 紧急', '指派给我', '团队队列', '我跟进的', '知会给我']
  return { mode, groups: [...collected].sort(([a], [b]) => rank.indexOf(a) - rank.indexOf(b)) }
})
const groups = computed(() => grouped.value.groups)
const visible = computed(() => [
  ...groups.value.flatMap(([, items]) => items),
  ...(showSnoozed.value ? deferred.value : []),
])
const autoDismissed = ref(false)
const firstId = computed(() => visible.value[0]?.id ?? deferred.value[0]?.id ?? '')
const selected = computed(() => visible.value.filter((item) => checked.value.includes(item.id)))
const allChecked = computed(() => !!visible.value.length && selected.value.length === visible.value.length)
const eligibleArchive = computed(() => !!selected.value.length && selected.value.every(canArchive))
const filtered = computed(
  () =>
    center.query.factory_scope !== 'authorized' ||
    !!center.query.module ||
    !!center.query.q ||
    center.query.due !== 'all' ||
    center.query.unread_only ||
    ['team', 'assigned'].includes(center.query.view),
)
const verification = computed(() => verificationCount(snap.value))
const empty = computed(() => workEmptyState(snap.value, center.query.view))
const unregister = registerAssistantSelection('work-center', () => ({
  selection_id: center.selected?.id || 'work-center-filters',
  resources: center.selected
    ? [{ module_id: 'work-center', resource_type: 'entry', resource_id: center.selected.id }]
    : [],
  filters: {
    factory_id: center.query.factory_scope,
    view: center.query.view,
    sort: center.query.sort,
    module: center.query.module,
    q: center.query.q,
    due: center.query.due,
    unread_only: center.query.unread_only,
  },
}))
let trigger: HTMLElement | null = null,
  lastQuery = '',
  clearingCursor = '',
  currentEntry = '',
  requestedRead = '',
  detailRequest = 0,
  selectionRevision = 0
let debounce: ReturnType<typeof setTimeout> | undefined
let observer: ResizeObserver | undefined,
  frame = 0
function fitFocus() {
  if (frame) return
  frame = requestAnimationFrame(() => {
    frame = 0
    const panel = root.value?.querySelector<HTMLElement>('.nc-focus')
    if (panel)
      panel.style.setProperty('--nc-focus-top', Math.max(88, panel.getBoundingClientRect().top) + 'px')
  })
}
function navigate(values: Record<string, string | undefined>) {
  return router.replace({ query: { ...route.query, entry: undefined, cursor: undefined, ...values } })
}
function clearFilters() {
  return router.replace({ query: { view: primary.value, sort: route.query.sort } })
}
function changeView(view: string, unread?: string) {
  return navigate({ view, unread: view === 'info' ? unread : undefined })
}
function choose(id: string, source?: HTMLElement) {
  requestedRead = id
  const row = rows.value.find(item => item.id === id)
  const glyph = source?.querySelector<HTMLElement>('.nc-module-icon')
  if (row && !compact.value && source?.dataset.workEntry === id && glyph) handoff.select(id, glyph, moduleMeta(row.module).icon)
  else handoff.clear()
  trigger =
    Array.from(root.value?.querySelectorAll<HTMLElement>('[data-work-entry]') ?? []).find(
      (el) => el.dataset.workEntry === id,
    ) ?? (document.activeElement as HTMLElement)
  if (id === entryId.value) {
    if (!center.selected && !loadingEntry.value) currentEntry = ''
    return applyRoute()
  }
  return router.replace({ query: { ...route.query, entry: id } })
}
function restoreFocus() {
  void nextTick(() => {
    if (trigger?.isConnected) trigger.focus({ preventScroll: true })
    else root.value?.querySelector<HTMLElement>('[data-work-search]')?.focus()
  })
}
async function close() {
  const wasDrawerOpen = drawerOpen.value
  if (center.selected && !compact.value) handoff.depart(center.selected.id, root.value?.querySelector<HTMLElement>('[data-rr-detail-target]') ?? null)
  autoDismissed.value = true
  requestedRead = ''
  resetEntry()
  if (entryId.value) await router.replace({ query: { ...route.query, entry: undefined } })
  if (!wasDrawerOpen) restoreFocus()
}
function resetEntry() {
  detailRequest++
  currentEntry = ''
  loadingEntry.value = false
  center.clearSelection()
}
function previewFirst() {
  autoDismissed.value = false
  resetEntry()
  applyRoute()
}
function setChecked(ids: string[]) {
  selectionRevision++
  checked.value = ids
}
function applyRoute() {
  if (route.name !== 'notification-center') return
  const raw = route.query
  if (clearingCursor && raw.cursor === clearingCursor) return
  const factory = normalizeFactory(raw.factory)
  if (raw.factory && factory === 'authorized') {
    void router.replace({ query: { ...raw, factory: undefined } })
    return
  }
  const view = views.has(raw.view as WorkView) ? (raw.view as WorkView) : 'todo'
  const value: WorkQuery = {
    ...defaultWorkQuery(),
    view,
    sort: (sorts.some(sort => sort.id === raw.sort) ? raw.sort : 'smart') as WorkSort,
    factory_scope: factory,
    module: typeof raw.module === 'string' ? raw.module : '',
    q: typeof raw.q === 'string' ? raw.q : '',
    due: ['today', 'overdue', 'none'].includes(String(raw.due)) ? String(raw.due) : 'all',
    unread_only: raw.unread === '1',
    cursor: typeof raw.cursor === 'string' ? raw.cursor : undefined,
  }
  const key = JSON.stringify(value)
  if (lastQuery !== key) {
    lastQuery = key
    clearTimeout(debounce)
    search.value = value.q
    setChecked([])
    showSnoozed.value = false
    autoDismissed.value = false
    requestedRead = ''
    resetEntry()
    void center.setQuery(value)
  }
  const id = entryId.value || (!compact.value && !autoDismissed.value ? firstId.value : '')
  if (!id) {
    if (currentEntry) resetEntry()
    return
  }
  if (!snap.value || center.syncing || center.error) return
  if (id === currentEntry) {
    const item = center.selected
    if (requestedRead === id && item?.id === id) {
      requestedRead = ''
      if (item.personal.read_state !== 'read') void center.patch(item, { observed_content_version: item.content_version }, false)
    }
    return
  }
  const request = ++detailRequest
  currentEntry = id
  loadingEntry.value = true
  const markRead = requestedRead === id
  if (markRead) requestedRead = ''
  void center.selectEntry(id, { markRead }).finally(() => {
    if (request === detailRequest) {
      loadingEntry.value = false
      if (requestedRead === id) applyRoute()
    }
  })
}
function engaged() {
  fitFocus()
  center.workspaceEngaged =
    !!root.value?.querySelector('input:focus') ||
    window.scrollY > 80 ||
    (document.querySelector('.app-shell-content')?.scrollTop ?? 0) > 80
}
function searchFor(value: unknown, immediate = false) {
  search.value = String(value ?? '')
  clearTimeout(debounce)
  if (immediate) void navigate({ q: search.value.trim() || undefined })
  else debounce = setTimeout(() => void navigate({ q: search.value.trim() || undefined }), 280)
}
function tick(entry: WorkEntry) {
  setChecked(checked.value.includes(entry.id)
    ? checked.value.filter((id) => id !== entry.id)
    : [...checked.value, entry.id])
}
function checkPage() {
  setChecked(allChecked.value ? [] : visible.value.map((row) => row.id))
}
async function batch(action: 'read' | 'archive' | 'snooze') {
  const revision = selectionRevision
  const until = action === 'snooze' ? snoozePresets(center.serverNow())[0]?.until : undefined
  const failed = await center.batchPatch(selected.value, action, until)
  if (failed && revision === selectionRevision) {
    const ids = new Set(visible.value.map((item) => item.id))
    setChecked(failed.filter((id) => ids.has(id)))
  }
}
function pin(item: WorkEntry) {
  if (center.personalBusy) return
  void center.patch(item, { state_version: item.personal.state_version, pinned: !item.personal.pinned })
}
function read(item: WorkEntry) {
  void center.patch(item, { observed_content_version: item.content_version })
}
function rowBinding(item: WorkEntry) {
  return {
    entry: item,
    selected: center.selected?.id === item.id,
    selectable: true,
    checked: checked.value.includes(item.id),
    busy: center.personalBusy,
    serverTime: time.value,
  }
}
const rowEvents = { select: choose, open: actions.open, check: tick, pin, read }
function nextEntry(offset: number) {
  if (!visible.value.length) return
  const index = visible.value.findIndex((item) => item.id === (entryId.value || center.selected?.id))
  const row = visible.value[Math.max(0, Math.min(visible.value.length - 1, index < 0 ? 0 : index + offset))]!
  void choose(row.id)
  trigger?.focus({ preventScroll: true })
  trigger?.scrollIntoView?.({
    block: 'nearest',
    behavior: window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches ? 'instant' : 'smooth',
  })
}
const onShortcut = useWorkCenterShortcuts((key) => {
  if (key === 'j' || key === 'ArrowDown') nextEntry(1)
  else if (key === 'k' || key === 'ArrowUp') nextEntry(-1)
  else if (key === '/') root.value?.querySelector<HTMLInputElement>('[data-work-search]')?.focus()
  else if (key === '?') helpOpen.value = !helpOpen.value
  else if (key === 'Escape') {
    if (checked.value.length) setChecked([])
    else if (entryId.value || center.selected) void close()
    else return false
  } else {
    const item = center.selected
    if (!item) return false
    if (key === 'Enter') void actions.open(item)
    else if (key === 'm') read(item)
    else if (key === 'p') pin(item)
    else if (key === 's' && item.can_act_now)
      Array.from(root.value?.querySelectorAll<HTMLButtonElement>('.nc-focus [data-snooze-entry], .nc-row [data-snooze-entry]') ?? [])
        .sort((a, b) => Number(!!b.closest('.nc-focus')) - Number(!!a.closest('.nc-focus')))
        .find((el) => el.dataset.snoozeEntry === item.id)
        ?.click()
    else return false
  }
  return true
})
watch(() => center.selected?.id, (id, previous) => {
  if (previous && previous !== id) handoff.invalidate(previous)
  if (id && !compact.value) handoff.arrive(id, root.value?.querySelector<HTMLElement>('[data-rr-detail-target]') ?? null)
}, { flush: 'post' })
watch(() => route.query, applyRoute)
watch(() => center.query.cursor, (cursor, previous) => {
  if (cursor || !previous || route.query.cursor !== previous || center.error) return
  clearingCursor = previous
  lastQuery = JSON.stringify(center.query)
  void router.replace({ query: { ...route.query, cursor: undefined } }).finally(() => {
    if (clearingCursor === previous) clearingCursor = ''
  })
})
watch([firstId, compact], () => {
  if (!entryId.value && !center.syncing && JSON.stringify(center.query) === lastQuery) applyRoute()
})
watch(visible, (items) => {
  const ids = new Set(items.map((i) => i.id))
  if (checked.value.some((id) => !ids.has(id))) checked.value = checked.value.filter((id) => ids.has(id))
})
watch(
  [() => snap.value?.context.viewer_key, () => center.syncing],
  ([viewer, syncing], [previousViewer]) => {
    if (previousViewer && previousViewer !== viewer) {
      setChecked([])
      resetEntry()
      helpOpen.value = false
    }
    if (viewer && viewer !== previousViewer) lastQuery = JSON.stringify(center.query)
    if (viewer && !syncing && !center.error) applyRoute()
  },
)
onMounted(() => {
  center.workspaceOpen = true
  center.panelOpen = false
  void applyRoute()
  observer = new ResizeObserver(fitFocus)
  root.value?.querySelectorAll('.nc-page-head,.nc-command').forEach((el) => observer?.observe(el))
  window.addEventListener('resize', fitFocus)
  window.addEventListener('scroll', engaged, true)
})
onUnmounted(() => {
  detailRequest++
  clearTimeout(debounce)
  cancelAnimationFrame(frame)
  observer?.disconnect()
  unregister()
  window.removeEventListener('resize', fitFocus)
  window.removeEventListener('scroll', engaged, true)
  center.workspaceOpen = false
  center.workspaceEngaged = false
  center.clearSelection()
})
</script>
<template>
  <div
    ref="root"
    class="app-page nc-workspace"
    data-yl-help="work-center.overview"
    tabindex="-1"
    @keydown="onShortcut"
    @focusin="engaged"
    @focusout="engaged"
  >
    <header class="nc-page-head" data-yl-help="work-center.summary">
      <div class="nc-heading">
        <h1>事项工作台</h1>
        <p>{{ range }}</p>
        <p v-if="center.query.factory_scope !== 'authorized'" class="nc-count-scope">总览计数覆盖全部授权范围</p>
      </div>
      <div class="nc-metrics" role="group" aria-label="事项概览">
        <button
          v-for="metric in metrics"
          :key="metric.id"
          type="button"
          class="nc-metric"
          :title="'hint' in metric ? metric.hint : undefined"
          :aria-pressed="primary === metric.id && (metric.id !== 'info' || center.query.unread_only)"
          @click="changeView(metric.id, metric.id === 'info' ? '1' : undefined)"
        >
          <span class="nc-metric-label"><component :is="metric.icon" :size="15" aria-hidden="true" />{{ metric.label }}</span>
          <span class="nc-metric-value">
            <strong>{{ snap?.summary[metric.count] ?? '—' }}</strong>
            <small v-if="metric.id === 'todo' && snap?.summary.overdue_total">{{ snap.summary.overdue_total }} 逾期</small>
          </span>
        </button>
      </div>
      <div class="nc-tools">
        <WorkCenterHealth badge :snapshot="snap" :syncing="center.syncing" />
        <Popover
          ><PopoverTrigger as-child
            ><Button variant="ghost" size="sm" aria-label="声音与提醒设置"
              ><SlidersHorizontal :size="15" /><span class="nc-head-label">提醒设置</span></Button
            ></PopoverTrigger
          ><PopoverContent align="end" aria-label="提醒设置" class="nc-settings"
            ><h3>提醒设置</h3>
            <label
              >声音提醒<Switch
                aria-label="声音提醒"
                :model-value="center.preferences.sound_enabled"
                @update:model-value="(value) => center.savePreferences({ sound_enabled: value })" /></label
            ><label
              >弹窗范围<Select
                :model-value="center.preferences.toast_level"
                @update:model-value="
                  (value) => center.savePreferences({ toast_level: value as WorkPreferences['toast_level'] })
                "
                ><SelectTrigger aria-label="弹窗范围"><SelectValue /></SelectTrigger
                ><SelectContent
                  ><SelectItem value="assigned">仅指派给我</SelectItem
                  ><SelectItem value="all_tasks">全部待办</SelectItem
                  ><SelectItem value="none">关闭弹窗</SelectItem></SelectContent
                ></Select
              ></label
            ></PopoverContent
          ></Popover
        >
        <Button
          size="sm"
          variant="ghost"
          aria-label="刷新事项"
          :motion="localMotion"
          :disabled="center.syncing"
          @click="refreshItems"
          ><span ref="refreshIcon" data-rr-feedback-icon aria-hidden="true"><RefreshCw :size="15" :class="{ 'nc-spin': center.syncing }" /></span><span class="nc-head-label"
            >刷新</span
          ></Button
        >
        <Popover v-model:open="helpOpen"
          ><PopoverTrigger as-child
            ><Button aria-label="快捷键" variant="ghost" size="icon-sm"
              ><CircleHelp :size="16" /></Button></PopoverTrigger
          ><PopoverContent align="end" aria-label="快捷键"
            ><h3>快捷键</h3>
            <dl class="nc-keymap">
              <template
                v-for="[keys, title] in [
                  ['J / K', '下一条 / 上一条'],
                  ['Enter', '前往办理'],
                  ['M / P / S', '标读 / 置顶 / 稍后'],
                  ['/', '搜索'],
                  ['Esc', '关闭或取消选择'],
                ]"
                :key="keys"
                ><dt>
                  <kbd>{{ keys }}</kbd>
                </dt>
                <dd>{{ title }}</dd></template
              >
            </dl></PopoverContent
          ></Popover
        >
      </div>
    </header>
    <div v-if="center.error && snap?.health.status !== 'stale'" role="alert" class="nc-alert">
      <span>{{ center.error }}</span
      ><Button size="xs" variant="ghost" @click="center.refresh()">重新同步</Button>
    </div>
    <WorkCenterHealth :snapshot="snap" :syncing="center.syncing" @retry="center.refresh()" />
    <section class="nc-command av-panel" aria-label="事项视图与筛选">
      <div class="nc-command-top">
        <Tabs :model-value="primary" @update:model-value="(v) => changeView(String(v))"
          ><TabsList :motion="localMotion" class="nc-tabs" aria-label="事项视图"
            ><TabsTrigger v-for="v in orderedViews" :key="v.id" :value="v.id" :title="'hint' in v ? v.hint : undefined"
              >{{ v.label
              }}<span v-if="snap?.summary[v.count]" class="nc-tab-count">{{
                snap.summary[v.count]
              }}</span></TabsTrigger
            ><TabsTrigger v-if="verification" value="verification"
              >待核对 {{ verification }}</TabsTrigger
            ></TabsList
          ></Tabs
        >
        <WorkPulseBar
          :snapshot="snap"
          :query="center.query"
          mode="pulse"
          @change="navigate"
          @snoozed="showSnoozed = !showSnoozed"
        />
      </div>
      <div data-yl-help="work-center.filters" class="nc-filters">
        <div class="nc-filter-line">
          <label class="nc-search"
            ><Search :size="16" /><Input
              data-work-search
              type="search"
              :model-value="search"
              aria-label="搜索事项"
              placeholder="搜索单号、姓名、产品…"
              @update:model-value="searchFor"
              @keydown.enter.prevent="searchFor(search, true)"
            /><kbd>/</kbd></label
          >
          <Select
            :model-value="activeSort"
            :disabled="primary === 'activity'"
            @update:model-value="(v) => navigate({ sort: v === 'smart' ? undefined : String(v) })"
            ><SelectTrigger class="nc-sort" aria-label="排序" :title="primary === 'activity' ? '最新进展按变动时间倒序' : undefined"><SelectValue>{{ sortLabel }}</SelectValue></SelectTrigger
            ><SelectContent>
              <SelectItem v-for="sort in sorts" :key="sort.id" :value="sort.id">
                {{ sort.label }}<small v-if="'detail' in sort" class="nc-sort-note">（{{ sort.detail }}）</small>
              </SelectItem>
            </SelectContent></Select
          >
          <Select
            :model-value="center.query.due"
            @update:model-value="(v) => navigate({ due: v === 'all' ? undefined : String(v) })"
            ><SelectTrigger class="nc-due" aria-label="期限筛选"><SelectValue /></SelectTrigger
            ><SelectContent
              ><SelectItem value="all">全部期限</SelectItem><SelectItem value="today">今日到期</SelectItem
              ><SelectItem value="overdue">已逾期</SelectItem
              ><SelectItem value="none">无期限</SelectItem></SelectContent
            ></Select
          >
          <label class="nc-unread-filter"
            ><Checkbox
              aria-label="仅看未读"
              :model-value="center.query.unread_only"
              @update:model-value="(v) => navigate({ unread: v === true ? '1' : undefined })"
            />仅未读</label
          >
        </div>
        <WorkPulseBar mode="facets" :snapshot="snap" :query="center.query" @change="navigate" />
      </div>
    </section>
    <div class="nc-layout">
      <section class="av-panel nc-list-panel" data-yl-help="work-center.list" aria-label="事项列表">
        <header class="nc-list-head">
          <Checkbox
            aria-label="全选本页"
            :disabled="!visible.length"
            :model-value="allChecked ? true : selected.length ? 'indeterminate' : false"
            @update:model-value="checkPage"
          />
          <h2>事项列表</h2>
          <span v-if="snap?.query.filtered_total != null" class="nc-sub">{{ snap.query.filtered_total }} 项{{ filtered ? '匹配' : '' }}</span>
          <Select v-model="grouping"
            ><SelectTrigger class="nc-group-select" aria-label="列表分组"><SelectValue /></SelectTrigger
            ><SelectContent
              ><SelectItem value="priority">按优先级</SelectItem><SelectItem value="module">按模块</SelectItem
              ><SelectItem value="time">按时间段</SelectItem
              ><SelectItem value="none">不分组</SelectItem></SelectContent
            ></Select
          >
        </header>
        <Button v-if="center.pendingRefresh" size="sm" variant="soft" @click="center.refresh()"
          >有新事项到达 · 点击刷新</Button
        >
        <div v-if="center.loading && !snap" class="nc-skeletons" role="status" aria-label="正在读取事项">
          <i v-for="n in 4" :key="n" class="skeleton-shimmer" />
        </div>
        <template v-else
          ><section v-for="[name, items] in groups" :key="name">
            <h3 v-if="name" class="nc-group-heading">
              {{ grouping === 'module' ? sourceLabel(name) : name }}
            </h3>
            <WorkEntryRow
              v-for="entry in items"
              :key="entry.id"
              v-bind="rowBinding(entry)"
              v-on="rowEvents"
            />
          </section>
          <Collapsible v-if="deferred.length" v-model:open="showSnoozed"
            ><CollapsibleTrigger as-child
              ><Button variant="ghost"
                ><Clock3 :size="15" />稍后提醒 {{ deferred.length
                }}<ChevronDown :size="14" /></Button></CollapsibleTrigger
            ><CollapsibleContent
              ><WorkEntryRow
                v-for="entry in deferred"
                :key="entry.id"
                v-bind="rowBinding(entry)"
                v-on="rowEvents" /></CollapsibleContent
          ></Collapsible>
          <div v-if="!rows.length && !center.error && snap" class="nc-empty">
            <component :is="filtered ? Search : CheckCircle2" :size="28" />
            <h3>{{ filtered ? '当前筛选无匹配' : empty.title }}</h3>
            <p v-if="filtered && primary === 'todo'">全部待办 {{ snap.summary.actionable_total }} 项</p>
            <Button v-if="filtered" size="sm" variant="soft" @click="clearFilters">清除筛选</Button>
            <div v-else class="nc-tools">
              <Button v-if="primary !== 'activity'" size="sm" variant="ghost" @click="changeView('activity')"
                ><Activity :size="14" />查看最新进展</Button
              ><Button
                v-if="primary !== 'history'"
                size="sm"
                variant="ghost"
                @click="changeView('history')"
                >查看历史</Button
              >
            </div>
          </div>
        </template>
        <footer v-if="snap?.next_cursor || center.query.cursor" class="nc-page-controls">
          <Button
            v-if="center.query.cursor"
            size="sm"
            variant="outline"
            @click="navigate({ cursor: undefined })"
            >回到首页</Button
          ><Button
            v-if="snap?.next_cursor"
            size="sm"
            variant="outline"
            @click="navigate({ cursor: snap.next_cursor })"
            >下一页</Button
          >
        </footer>
      </section>
      <aside v-if="!compact" class="av-panel nc-focus" aria-label="事项详情">
        <WorkEntryDetail v-if="center.selected" :spatial="!!localMotion" :entry="center.selected" @close="close" />
        <div v-else class="nc-empty nc-focus-status">
          <ListTodo :size="28" />
          <h2>{{ loadingEntry || center.loading ? '正在读取事项' : center.detailError || (firstId ? '选择事项查看详情' : '暂无事项可预览') }}</h2>
          <Button v-if="center.detailError || (firstId && autoDismissed)" size="sm" variant="soft" @click="previewFirst">{{ center.detailError ? '重试读取' : '预览首项' }}</Button>
          <Button v-else-if="!firstId && snap && filtered && !center.syncing" size="sm" variant="soft" @click="clearFilters">清除筛选</Button>
          <Button v-else-if="!firstId && snap && !center.syncing" size="sm" variant="soft" @click="changeView(primary === 'activity' ? 'history' : 'activity')">
            {{ primary === 'activity' ? '查看历史' : '查看最新进展' }}
          </Button>
        </div>
      </aside>
    </div>
    <Drawer
      :open="drawerOpen"
      @update:open="
        (v) => {
          if (!v) void close()
        }
      "
      ><DrawerContent
        :motion="localMotion"
        :side="mobile ? 'bottom' : 'right'"
        class="nc-detail-sheet"
        :show-close-button="false"
        @close-auto-focus.prevent="restoreFocus(); feedback.restore(trigger, mobile ? 'bottom' : 'right')"
        >
        <span v-if="mobile" class="nc-grip" />
        <header v-if="localMotion" class="nc-sheet-heading">
          <DrawerTitle>事项预览</DrawerTitle>
          <DrawerClose as-child><Button variant="ghost" size="icon-sm" aria-label="关闭预览"><X :size="17" aria-hidden="true" /></Button></DrawerClose>
        </header>
        <DrawerTitle v-else class="sr-only">事项预览</DrawerTitle>
        <DrawerDescription class="sr-only">业务事实、最近经过与办理入口</DrawerDescription>
        <WorkEntryDetail v-if="center.selected" :sheet="!!localMotion" :entry="center.selected" @close="close" />
        <p v-else-if="localMotion" class="nc-sheet-loading" role="status">正在读取事项…</p>
      </DrawerContent
    ></Drawer>
    <p v-if="compact && center.detailError && !center.selected" role="alert" class="nc-alert">
      {{ center.detailError }}
    </p>
    <Transition name="nc-batch"
      ><div v-if="selected.length" class="nc-batch glass-float" role="toolbar" aria-label="批量操作">
        <strong>已选 {{ selected.length }} 项</strong
        ><Button size="sm" variant="ghost" @click="setChecked(visible.map((i) => i.id))">全选本页</Button
        ><Button size="sm" variant="ghost" :disabled="center.personalBusy" @click="batch('read')"
          >标为已读</Button
        ><Button
          size="sm"
          variant="ghost"
          :disabled="center.personalBusy || !selected.some((i) => i.can_act_now)"
          @click="batch('snooze')"
          >稍后 1 小时</Button
        ><TooltipProvider
          ><Tooltip
            ><TooltipTrigger as-child
              ><span tabindex="0"
                ><Button
                  size="sm"
                  variant="ghost"
                  :disabled="center.personalBusy || !eligibleArchive"
                  @click="batch('archive')"
                  >归档</Button
                ></span
              ></TooltipTrigger
            ><TooltipContent>{{
              eligibleArchive ? '归档所选事项' : '活跃待办需在原业务办理完成后才能结案'
            }}</TooltipContent></Tooltip
          ></TooltipProvider
        ><Button size="sm" variant="ghost" @click="setChecked([])">取消</Button>
      </div></Transition
    >
  </div>
</template>
