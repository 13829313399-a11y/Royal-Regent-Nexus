<script setup lang="ts">
import { ref, computed, onMounted, onBeforeUnmount, nextTick, watch } from 'vue'
import { ArrowLeft, GitCompareArrows, Layers3, LockKeyhole, TriangleAlert, Cpu, ListOrdered } from '@lucide/vue'
import type { PlanningApi } from '@/api/injectionPlanning'
import { type Detail, type DayResponse, shown, failure, stateName } from './dailyTypes'
import { usePlanCommand, shanghaiInput } from './usePlanCommand'
const props = defineProps<{
  api: PlanningApi
  actions: string[]
  initial?: string
  initialPlan?: string
  clipboard?: string
  published?: string | null
}>()
const emit = defineEmits<{ close: []; changed: []; dirty: [value: boolean]; assist:[demand:string,plan:string] }>()
import MachineQueueCompare from './MachineQueueCompare.vue'
import type { Plan, Job, Inspection } from './scheduleTypes'
const plans = ref<Plan[]>([]),
  selected = ref(''),
  data = ref<Inspection>(),
  rev = ref(0),
  edits = ref<Job[]>([])
const anchor = ref(shanghaiInput()),
  reason = ref(''),
  localError = ref(''),
  lookup = ref(''),
  hits = ref<DayResponse['data']>([]),
  machines = ref<{ id: string; code: string }[]>([])
const sources = ref<Record<string, Detail['sources']>>({}),
  molds = ref<{ id: string; code: string }[]>([]),
  processes = ref<{ id: string; code: string }[]>([])
function pickSource(j: Job) {
  const s = sources.value[j.demand_id]?.find((x) => x.id === j.candidate_id)
  if (s) {
    j.machine_id = s.machine_id ?? ''
    j.mold_id = s.mold_id ?? ''
    j.process_version = s.process_version ?? ''
    j.machine = s.machine
    j.mold = s.mold
  }
}
const paste = ref(''),
  pasteOpen = ref(false),
  notice = ref(''),
  waiting = ref(false),
  confirm = ref(''),
  source = ref('')
const { busy, error, receipt, send } = usePlanCommand(props.api)
const editable = computed(() => props.actions.includes('plan_write') && data.value?.plan.status === 'draft')
const compared = ref(false),
  activeId = ref(''),
  queueSearch = ref('')
const editor = ref<HTMLElement>()
let focusedIncoming = false
const compareTrigger = ref<HTMLButtonElement>()
async function closeCompare() {
  compared.value = false
  await nextTick()
  compareTrigger.value?.focus({ preventScroll: true })
}
const indexList = ref<HTMLElement>()
const taskDetail = ref<Detail>(),
  taskDetailError = ref('')
const requiredInjection = computed(() => {
  const measurement = taskDetail.value?.process?.quantities?.required_injection
  return measurement?.state === 'confirmed' && measurement.value != null
    ? [measurement.value, measurement.unit].filter(part => part != null && part !== '').join(' ')
    : '待核实'
})
const detailRetry = ref(0)
const activeJob = computed(() => edits.value.find((j) => j.demand_id === activeId.value) ?? edits.value[0])
const queueGroups = computed(() => {
  const byMachine = new Map<string, Job[]>()
  const find = queueSearch.value.trim().toLowerCase()
  for (const j of edits.value) {
    const machine = machines.value.find((m) => m.id === j.machine_id)?.code || j.machine || '待分配'
    if (find && ![j.code, j.mold, machine].some((v) => v?.toLowerCase().includes(find))) continue
    const list = byMachine.get(machine) ?? []
    list.push(j)
    byMachine.set(machine, list)
  }
  for (const group of byMachine.values())
    group.sort((a, b) => a.sequence - b.sequence || a.code.localeCompare(b.code))
  return byMachine
})
const taskDifference = computed(() =>
  data.value?.diff.find(
    (d) => d.demand_id === activeJob.value?.demand_id || d.demand === activeJob.value?.code,
  ),
)
const differences = computed(() => {
  const all = data.value?.diff ?? []
  return taskDifference.value ? [taskDifference.value, ...all.filter((d) => d !== taskDifference.value)] : all
})
function machineName(id: string, fallback = '') {
  return machines.value.find((m) => m.id === id)?.code || fallback || '待指定'
}
const draftSource = computed(() => {
  const job = activeJob.value,
    saved = data.value?.tasks.find((j) => j.demand_id === job?.demand_id)
  if (taskDifference.value) return taskDifference.value.before
  if (!job || !saved) return null
  return { machine: machineName(saved.machine_id, saved.machine), sequence: saved.sequence }
})
const taskIssues = computed(
  () =>
    data.value?.issues.filter(
      (i) => i.demand_id === activeJob.value?.demand_id || i.code === activeJob.value?.code,
    ) ?? [],
)
const defaultAnchor = anchor.value
const recordedReason = ref('')
const editedJobs = computed(() => JSON.stringify(edits.value) !== JSON.stringify(data.value?.tasks ?? []))
const dirty = computed(
  () =>
    editedJobs.value ||
    reason.value !== recordedReason.value ||
    !!paste.value.trim() ||
    !!source.value ||
    anchor.value !== defaultAnchor,
)
function pickJob(id: string, focus = false) {
  activeId.value = id
  void nextTick(() => {
    const list = indexList.value
    const item = list?.querySelector<HTMLElement>('[aria-pressed=true]')
    if (list && item) {
      const distance = item.getBoundingClientRect().top - list.getBoundingClientRect().top
      if (distance < 0 || distance + item.offsetHeight > list.clientHeight)
        list.scrollTop += distance - list.clientHeight / 2
    }
    if (focus) editor.value?.focus({ preventScroll: false })
  })
}
function moveInDraft(id: string, machine: string, sequence: number) {
  const j = edits.value.find((x) => x.demand_id === id)
  if (!editable.value || !j || j.locked || j.remove) return
  j.machine_id = machine
  j.machine = machineName(machine)
  j.sequence = sequence
  notice.value = '拟定队位已更新，请保存并校验。'
}
watch(dirty, (v) => emit('dirty', v))
async function list() {
  try {
    const res = await props.api.get<{ data: Plan[]; revision: number }>('/schedule/drafts')
    plans.value = res.data
    rev.value = res.revision
  } catch (e) {
    localError.value = failure(e)
  }
}
let serial = 0,
  searchRequest = 0
onBeforeUnmount(() => {
  serial++
  searchRequest++
})
async function open(id: string) {
  const previousJob = selected.value === id ? activeId.value : ''
  const n = ++serial
  selected.value = id
  searchRequest++
  compared.value = false
  queueSearch.value = ''
  activeId.value = ''
  sources.value = {}
  machines.value = []
  molds.value = []
  processes.value = []
  hits.value = []
  paste.value = ''
  pasteOpen.value = false
  data.value = undefined
  edits.value = []
  confirm.value = ''
  localError.value = ''
  if (!id) return
  try {
    const r = await props.api.get<Inspection>('/schedule/drafts/' + id)
    if (n !== serial) return
    data.value = r
    rev.value = r.revision
    edits.value = structuredClone(r.tasks)
    activeId.value =
      r.tasks.find((j) => j.demand_id === (previousJob || props.initial))?.demand_id ||
      r.tasks[0]?.demand_id ||
      ''
    if (!focusedIncoming && props.initialPlan === id && props.initial && activeId.value === props.initial) {
      focusedIncoming=true
      await nextTick()
      editor.value?.focus()
    }
  } catch (e) {
    if (n === serial) localError.value = failure(e)
  }
}
watch([() => activeJob.value?.demand_id, selected, detailRetry], async ([id], _, cleanup) => {
  let valid = true
  cleanup(() => {
    valid = false
  })
  taskDetail.value = undefined
  taskDetailError.value = ''
  if (!id || !props.actions.includes('plan_write')) return
  try {
    const detail = await props.api.get<Detail>('/daily/' + id)
    if (!valid || activeJob.value?.demand_id !== id) return
    taskDetail.value = detail
    machines.value = detail.machines
    molds.value = detail.molds ?? []
    processes.value = detail.processes ?? []
    sources.value[id] = detail.sources ?? []
  } catch (e) {
    if (valid) taskDetailError.value = failure(e)
  }
})
async function load() {
  await list()
  const id = selected.value || props.initialPlan || plans.value.find((p) => p.status === 'draft')?.id || plans.value[0]?.id
  if (id) await open(id)
}
onMounted(async () => {
  await load()
  if (props.initial && editable.value && !props.initialPlan) await add(props.initial)
  if (props.clipboard) {
    pasteOpen.value = true
    paste.value = props.clipboard
  }
})
function close() {
  if (dirty.value && !window.confirm('放弃还没有保存的手工改动？')) return
  emit('dirty', false)
  emit('close')
}
function choose(event: Event) {
  const el = event.target as HTMLSelectElement
  if (!dirty.value || window.confirm('放弃当前未保存的改动？')) {
    reason.value = ''
    recordedReason.value = ''
    source.value = ''
    anchor.value = defaultAnchor
    notice.value = ''
    receipt.value = ''
    void open(el.value)
  } else el.value = selected.value
}
function reloadPlans() {
  if (!dirty.value || window.confirm('重新读取将放弃未保存的改动，继续？')) void load()
}
async function create() {
  if (!reason.value.trim() || !anchor.value) return
  const r = await send<{ id: string; operation_id: string }>('/schedule/drafts', {
    expected_revision: rev.value,
    anchor: anchor.value + ':00+08:00',
    reason: reason.value,
    ...(source.value ? { from_version: source.value } : {}),
  })
  if (r) {
    recordedReason.value = reason.value
    source.value = ''
    anchor.value = defaultAnchor
    await list()
    await open(r.id)
    notice.value = '草稿已建立'
    emit('changed')
  }
}
async function search() {
  const request = ++searchRequest,
    version = serial
  localError.value = ''
  try {
    const r = await props.api.post<DayResponse>('/daily/query', {
      search: lookup.value,
      exact: false,
      limit: 50,
    })
    if (request === searchRequest && version === serial) hits.value = r.data
  } catch (e) {
    if (request === searchRequest && version === serial) localError.value = failure(e)
  }
}
async function job(id: string) {
  const n = serial
  const d = await props.api.get<Detail>('/daily/' + id)
  if (n !== serial) throw Error('已切换草稿')
  machines.value = d.machines
  sources.value[id] = d.sources
  molds.value = d.molds ?? []
  processes.value = d.processes ?? []
  const row = d.row
  return {
    demand_id: id,
    candidate_id: row.candidate_id,
    machine_id: row.machine_id ?? '',
    mold_id: row.mold_id ?? '',
    process_version: row.process_version ?? '',
    sequence: 1,
    locked: false,
    code: row.demand_code,
    machine: String(row.machine ?? ''),
    mold: String(row.mold ?? ''),
  } satisfies Job
}
async function add(id: string) {
  if (!editable.value) return
  if (edits.value.some((j) => j.demand_id === id)) {
    notice.value = '该需求已在草稿'
    return
  }
  const n = serial
  try {
    const j = await job(id)
    if (n !== serial) return
    j.sequence =
      1 + Math.max(0, ...edits.value.filter((x) => x.machine_id === j.machine_id).map((x) => x.sequence))
    edits.value.push(j)
    pickJob(id)
    hits.value = []
  } catch (e) {
    localError.value = failure(e)
  }
}
async function previewPaste() {
  const token = serial
  localError.value = ''
  waiting.value = true
  try {
    const lines = paste.value.trim().split(/\r?\n/)
    if (!lines.length || lines.length > 100) throw Error('每次请粘贴 1 至 100 行')
    const additions: Job[] = []
    const seen = new Set<string>()
    for (const [i, line] of lines.entries()) {
      const parts = line.split('\t')
      if (parts.length !== 3) throw Error('第 ' + (i + 1) + ' 行需恰好三列，仅允许需求编号、机号、队位')
      const [code, machine, seq] = parts
      const r = await props.api.post<DayResponse>('/daily/query', {
        search: code,
        exact: true,
        limit: 100,
      })
      const match = r.data.filter((x) => x.demand_code === code)
      if (match.length !== 1 || seen.has(match[0]!.id))
        throw Error('第 ' + (i + 1) + ' 行需求缺失、重复或不唯一')
      const j = await job(match[0]!.id)
      const m = machines.value.find((x) => x.code === machine)
      if (!m || !seq || !/^\d+$/.test(seq) || Number(seq) < 1 || Number(seq) > 100000)
        throw Error('第 ' + (i + 1) + ' 行机号或队位无效')
      const old = edits.value.find((x) => x.demand_id === j.demand_id)
      if (old?.locked) throw Error('第 ' + (i + 1) + ' 行任务已锁定')
      seen.add(j.demand_id)
      additions.push({ ...j, machine_id: m.id, machine: m.code, sequence: Number(seq) })
    }
    if (token !== serial) return
    edits.value = [...edits.value.filter((x) => !seen.has(x.demand_id)), ...additions]
    notice.value = '已预览 ' + additions.length + ' 行，核对后保存草稿'
    pasteOpen.value = false
    paste.value = ''
  } catch (e) {
    localError.value = e instanceof Error ? e.message : failure(e)
  } finally {
    waiting.value = false
  }
}
async function save(discard = false) {
  if (!data.value || !reason.value.trim()) return
  const changed = edits.value.filter(
    (j) => JSON.stringify(j) !== JSON.stringify(data.value!.tasks.find((x) => x.demand_id === j.demand_id)),
  )
  const input = changed.map((j) => ({
    demand_id: j.demand_id,
    candidate_id: j.candidate_id,
    machine_id: j.machine_id || null,
    mold_id: j.mold_id || null,
    process_version: j.process_version || null,
    sequence: j.sequence,
    locked: j.locked,
    remove: !!j.remove,
  }))
  const r = await send('/schedule/drafts/' + selected.value + '/commands', {
    expected_revision: rev.value,
    expected_version: data.value.plan.version,
    reason: reason.value,
    discard,
    edits: discard ? [] : input,
  })
  if (r) {
    await list()
    recordedReason.value = reason.value
    await open(selected.value)
    notice.value = discard ? '草稿已撤销' : '草稿已保存，差异与冲突已重算'
    emit('changed')
  }
}
watch(
  [edits, reason],
  () => {
    confirm.value = ''
  },
  { deep: true, flush: 'sync' },
)
async function publish() {
  if (
    !data.value ||
    !reason.value.trim() ||
    confirm.value !== 'publish' ||
    editedJobs.value ||
    data.value.stale ||
    data.value.issues.length ||
    !data.value.tasks.length
  )
    return
  const r = await send('/schedule/drafts/' + selected.value + '/publish', {
    reason: reason.value,
    expected_revision: rev.value,
    expected_version: data.value.plan.version,
  })
  if (r) {
    await list()
    recordedReason.value = reason.value
    await open(selected.value)
    notice.value = '正式计划已发布'
    emit('changed')
  }
}
function keys(e: KeyboardEvent) {
  if ((e.ctrlKey || e.metaKey) && e.key === 's') {
    e.preventDefault()
    if (editable.value) void save()
  }
}
</script>
<template>
  <dialog
    open
    class="station-page sheet-desk draft-desk"
    aria-labelledby="draft-title"
    @cancel.prevent="close"
    @keydown="keys"
  >
    <header class="desk-heading">
      <GitCompareArrows :size="20" />
      <h2 id="draft-title">手工排程</h2>
      <span v-if="data" class="desk-version">{{ stateName[data.plan.status] }} · v{{ data.plan.version }}</span>
      <button aria-label="关闭手工排程" @click="close"><ArrowLeft :size="15" />返回日计划</button>
    </header>
    <div class="draft-content">
      <div class="draft-setup">
        <div class="draft-toolbar">
          <label
            >计划版本<select :disabled="busy" :value="selected" @change="choose($event)">
              <option value="">选择版本</option>
              <option v-for="p in plans" :key="p.id" :value="p.id">
                {{ stateName[p.status] }} · {{ p.reason }} · v{{ p.version }} ·
                {{ shown(p.created_at, 'at') }}
              </option>
            </select></label
          ><button @click="reloadPlans">重新读取</button>
        </div>
        <label
          >操作依据<input v-model.trim="reason" maxlength="600" placeholder="填写本次调整或发布的原因"
        /></label>
        <details v-if="actions.includes('plan_write')" :open="!plans.length">
          <summary>新建排程草稿</summary>
          <div class="draft-toolbar">
            <label>开始基准（上海）<input v-model="anchor" type="datetime-local" /></label
            ><label
              >复制依据<select v-model="source">
                <option value="">当前发布版本</option>
                <option
                  v-for="p in plans.filter((x) => ['published', 'superseded'].includes(x.status))"
                  :key="p.id"
                  :value="p.id"
                >
                  {{ p.reason }} · v{{ p.version }}
                </option>
              </select></label
            ><button :disabled="!reason || busy" @click="create">建立草稿</button>
          </div>
        </details>
      </div>
      <template v-if="data"
        ><div class="table-caption">
          <b>{{ stateName[data.plan.status] }} v{{ data.plan.version }}</b
          ><span>{{ data.tasks.length }} 个已存任务</span
          ><span v-if="data.stale">依据已更新，须重新核对并保存</span>
        </div>
        <div class="draft-panels" :class="{ 'with-compare': compared }">
          <aside class="draft-index">
            <h3>
              <ListOrdered :size="16" />{{ data.plan.status === 'draft' ? '草稿任务' : '版本任务' }}
              <span>{{ edits.length }}</span>
            </h3>
            <input v-model="queueSearch" aria-label="定位草稿任务" placeholder="定位机台、任务或工模" />
            <div ref="indexList" class="draft-index-list">
              <section v-for="[machine, group] in queueGroups" :key="machine">
                <h4>
                  <Cpu :size="14" />{{ machine }}<small>{{ group.length }} 项</small>
                </h4>
                <button
                  v-for="j in group"
                  :key="j.demand_id"
                  :aria-pressed="activeJob?.demand_id === j.demand_id"
                  @click="pickJob(j.demand_id)"
                >
                  <span>#{{ j.sequence }}</span
                  ><strong>{{ j.code }}</strong
                  ><LockKeyhole v-if="j.locked" :size="12" aria-label="已锁定" /><em v-if="j.remove">拟移除</em>
                </button>
              </section>
            </div>
          </aside>
          <section class="draft-edit" ref="editor" tabindex="-1">
            <h3>
              <Layers3 :size="16" />任务与工艺
              <button
                v-if="edits.length"
                ref="compareTrigger"
                @click="compared ? closeCompare() : (compared = true)"
                :aria-expanded="compared"
                aria-controls="compare-workspace"
              >
                <GitCompareArrows :size="15" />双机对照
              </button>
              <button v-if="activeJob" @click="emit('assist',activeJob.demand_id,selected)">查看资源时间轴</button>
            </h3>
            <div v-if="editable" class="draft-toolbar">
              <label
                >加入需求<input
                  v-model.trim="lookup"
                  placeholder="需求、工模或单号"
                  @keydown.enter.prevent="search" /></label
              ><button @click="search">查找需求</button
              ><button @click="pasteOpen = !pasteOpen">粘贴队列</button>
            </div>
            <button v-for="r in hits" :key="r.id" @click="add(r.id)">
              加入 {{ r.demand_code }} · {{ r.name }} · {{ r.mold || '工模待核' }}
            </button>
            <div v-if="pasteOpen">
              <label>需求编号、机号、队位（制表符分列）<textarea v-model="paste" rows="4" /></label
              ><button :disabled="!paste || waiting" @click="previewPaste">检查并预览</button>
            </div>
            <div v-for="j in activeJob ? [activeJob] : []" :key="j.demand_id" class="draft-job">
              <div>
                <strong>{{ j.code }}</strong>
                <span>{{ j.mold || '工模待核' }} {{ j.remove ? ' · 拟移除' : '' }}</span>
              </div>
              <div v-if="editable && (sources[j.demand_id]?.length ?? 0) > 1" class="draft-toolbar">
                <label
                  >接管来源<select v-model="j.candidate_id" :disabled="j.locked" @change="pickSource(j)">
                    <option :value="null">请选择来源行</option>
                    <option v-for="s in sources[j.demand_id]" :value="s.id" :key="s.id">
                      {{ s.sheet }} 第{{ s.row_no }}行 · {{ s.machine }} ·
                      {{ s.mold }}
                    </option>
                  </select></label
                >
              </div>
              <div v-if="editable && !j.candidate_id && !sources[j.demand_id]?.length" class="draft-toolbar">
                <label
                  >实体模<select
                    v-model="j.mold_id"
                    :disabled="j.locked"
                    @change="j.mold = molds.find((m) => m.id === j.mold_id)?.code ?? ''"
                  >
                    <option value="">请选择实体模</option>
                    <option v-for="m in molds" :key="m.id" :value="m.id">
                      {{ m.code }}
                    </option>
                  </select></label
                ><label
                  >工程版本<select v-model="j.process_version" :disabled="j.locked">
                    <option value="">请选择工程版本</option>
                    <option v-for="p in processes" :key="p.id" :value="p.id">
                      {{ p.code }}
                    </option>
                  </select></label
                >
              </div>
              <div class="draft-toolbar">
                <label
                  >机台<select
                    v-model="j.machine_id"
                    :disabled="!editable || j.locked"
                    @change="j.machine = machineName(j.machine_id)"
                  >
                    <option v-if="!machines.length" :value="j.machine_id">
                      {{ j.machine }}
                    </option>
                    <option v-for="m in machines" :key="m.id" :value="m.id">
                      {{ m.code }}
                    </option>
                  </select></label
                >
                <label
                  >队位<input
                    v-model.number="j.sequence"
                    :disabled="!editable || j.locked"
                    min="1"
                    max="100000"
                    type="number" /></label
                ><label><input v-model="j.locked" type="checkbox" :disabled="!editable" /> 锁定</label
                ><button v-if="editable" :disabled="j.locked" @click="j.remove = !j.remove">
                  {{ j.remove ? '保留' : '移出' }}
                </button>
              </div>
              <div class="job-route">
                <span v-if="data.plan.status === 'draft'"
                  >正式机位
                  <b>{{
                    draftSource ? draftSource.machine + ' #' + draftSource.sequence : '未入正式队列'
                  }}</b></span
                >
                <span
                  >{{
                    data.plan.status === 'draft'
                      ? '拟定机位'
                      : data.plan.status === 'published'
                        ? '当前正式机位'
                        : data.plan.status === 'discarded'
                          ? '已撤销草稿机位'
                          : '该历史版本机位'
                  }}
                  <b>{{
                    j.remove ? '移出' : machineName(j.machine_id, j.machine) + ' #' + j.sequence
                  }}</b></span
                >
              </div>
              <div v-if="taskDetail && taskDetail.row.id === j.demand_id" class="task-constraints">
                <b>日计划工程依据 · {{ taskDetail.row.machine || '待指定机台' }}</b>
                <span
                  >料型 {{ shown(taskDetail.process?.material) }} · 所需胶量
                  {{ requiredInjection }}</span
                >
                <span
                  >取件机械手 {{ shown(taskDetail.definition?.robot_arm) }} · 特殊工艺
                  {{
                    Array.isArray(taskDetail.process?.special_requirements)
                      ? taskDetail.process?.special_requirements.join('、') || '无特殊要求'
                      : '待核实'
                  }}</span
                >
              </div>
              <p v-if="taskDetailError" role="alert">
                {{ taskDetailError }} <button @click="detailRetry++">重读工程依据</button>
              </p>
              <p v-for="issue in taskIssues" :key="issue.rule + issue.reason" class="task-issue">
                {{ issue.rule }} · {{ issue.reason }}
              </p>
              <small v-if="editedJobs">本地草稿有改动，预计完工与切换时间须保存后重算。</small>
              <small v-else-if="j.forecast?.end"
                >预计完工 {{ shown(j.forecast.end, 'end') }} · 切换 {{ j.forecast.setup_minutes }} 分钟</small
              ><small v-else>预计完工待核实</small>
            </div>
            <p v-if="!edits.length">
              {{ editable ? '草稿队列为空，可查找需求加入。' : '此版本没有已保存任务。' }}
            </p>
          </section>
          <section class="draft-impact" aria-label="排程变更影响">
            <h3><GitCompareArrows :size="17" />变更影响</h3>
            <p v-if="editedJobs" class="draft-pending">尚有未保存修改。以下为服务端上次校验结果。</p>
            <div v-if="data.issues.length" class="draft-issues">
              <b>{{ data.issues.length }} 项发布阻断</b>
              <button
                v-for="(i, n) in data.issues"
                :key="n"
                @click="pickJob(i.demand_id || edits.find((j) => j.code === i.code)?.demand_id || '', true)"
              >
                <TriangleAlert :size="14" /><b>{{ i.rule }}</b
                ><span>{{ i.code }} · {{ i.reason }}</span>
              </button>
            </div>
            <details v-if="data.diff.length" open>
              <summary>与正式版本的差异 · {{ data.diff.length }}</summary>
              <p
                v-for="x in differences"
                :key="x.demand_id || x.demand"
                :class="{ 'active-diff': x === taskDifference }"
              >
                {{ x.demand }} ·
                {{ x.before ? x.before.machine + ' #' + x.before.sequence : '新增' }}
                → {{ x.after ? x.after.machine + ' #' + x.after.sequence : '移除' }}
                <span v-if="x.before?.locked !== x.after?.locked">
                  · 锁定 {{ shown(x.before?.locked) }} → {{ shown(x.after?.locked) }}</span
                >
                <small v-if="x.before?.start !== x.after?.start"
                  >开机 {{ shown(x.before?.start, 'start') }} → {{ shown(x.after?.start, 'start') }}</small
                >
                <small v-if="x.before?.end !== x.after?.end"
                  >完工 {{ shown(x.before?.end, 'end') }} → {{ shown(x.after?.end, 'end') }}</small
                >
              </p>
            </details>
            <p v-if="!data.issues.length && !data.diff.length">
              {{
                data.plan.status === 'draft'
                  ? '当前保存版本没有已列出的阻断或差异。'
                  : '此版本已归档，可核对队列和预计完工。'
              }}
            </p>
          </section>
          <MachineQueueCompare
            v-if="compared"
            :api="api"
            :plan-status="data.plan.status"
            :published="published ?? plans.find((p) => p.status === 'published')?.id"
            :saved="data.tasks"
            :jobs="edits"
            :machines="machines"
            :active="activeJob"
            :editable="!!editable && !busy"
            @close="closeCompare"
            @place="moveInDraft"
          />
        </div>
        <div v-if="data.plan.status === 'draft'" class="draft-toolbar draft-commands">
          <button v-if="editable" class="action" :disabled="!reason || busy" @click="save()">保存并校验</button
          ><button v-if="editable" :disabled="busy || !reason" @click="confirm = 'discard'">撤销草稿</button>
          <button
            v-if="actions.includes('plan_publish')"
            :disabled="
              busy || editedJobs || !reason || !data.tasks.length || !!data.issues.length || data.stale
            "
            @click="confirm = 'publish'"
          >
            发布计划
          </button>
        </div>
        <div v-if="confirm" class="p2-notice">
          <b>{{ confirm === 'publish' ? '将以本草稿替换车间正式队列' : '将撤销此未发布草稿' }}</b
          ><button :disabled="busy" @click="confirm === 'publish' ? publish() : save(true)">
            确认{{ confirm === 'publish' ? '发布' : '撤销' }}</button
          ><button @click="confirm = ''">返回核对</button>
        </div>
      </template>
      <p v-if="error || localError" role="alert" class="p2-error">
        {{ error || localError }}
      </p>
      <p v-if="notice" role="status">
        {{ notice }} <small v-if="receipt">回执 {{ receipt }}</small>
      </p>
    </div>
  </dialog>
</template>
