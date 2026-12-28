<script setup lang="ts">
const readValue = Reflect.get
import { computed, nextTick, ref, watch } from 'vue'
import { ChevronDown, FileText, History as HistoryIcon } from '@lucide/vue'
import { productionHistory, outputChecks } from './productionChecks'
import PaceDetails from './PaceDetails.vue'
import DeadlineGuide from './DeadlineGuide.vue'
import { usePace, paceDate } from './pace'
import { shiftOf } from './desk'
import { http } from '@/lib/http'
import {
  format,
  lineStatus,
  missingDurations,
  rateCode,
  capability,
  api,
  plants,
  time,
  parts,
  sum,
  type Entry,
  type Action,
  type Board,
  type History,
  type Line,
  type Item,
  type Move,
} from './model'
import RecordHistory from './RecordHistory.vue'
import { reportable } from './workflow'
const p = defineProps<{
  line?: Line
  distinction?: string
  day: string
  shift: string
  entries: Entry[]
  board: Board
  tab: string
  action: Action
  busy: boolean
}>()
const emit = defineEmits<{
  move: [m: Move]
  close: []
  catalog: []
  whole: []
  detail: [row: Line]
}>()
const initial = p.line,
  r = computed(() => p.line),
  tab = ref(p.tab),
  history = ref<History>(),
  machine = ref(initial?.machine || ''),
  before = ref(''),
  choice = ref('全部')
const dest = ref(Object.keys(plants).find((x) => x !== p.board.factory)!),
  due = ref(initial?.due || '')
const related = p.board.rows.filter(
  (x) =>
    initial &&
    x.tool === initial.tool &&
    x.left > 0 &&
    !['已归档', '外发', '等模'].includes(x.status),
)
const ids = ref<string[]>(initial && related.includes(initial) ? [initial.id] : []),
  items = ref<Item[]>([])
const makeItem = (x: Line) => ({
  line: x.id,
  name: x.name,
  unit: '件',
  qty: 0,
  received: 0,
})
const pace = usePace()
const deadlineIndex = computed(() => new Map(p.board.rows.map((row) => [row.id, row])))
const reverse = computed(() =>
  r.value && pace.value && !p.entries.length ? p.board.deadlines?.lines[r.value.id] : undefined,
)
const limiting = computed(() => deadlineIndex.value.get(reverse.value?.limit || ''))
watch(
  ids,
  (v) => {
    items.value = items.value.filter((a) => v.includes(a.line))
    for (const id of v) {
      if (!items.value.some((i) => i.line === id))
        items.value.push(makeItem(related.find((x) => x.id === id)!))
    }
  },
  { immediate: true },
)
// A completed line is normally opened to check its last slip. Respect an
// explicit shift chosen on the entry sheet, including an empty shift.
const lastSlip =
  initial && initial.left <= 0 && !p.shift
    ? p.board.shots
        .filter((s) => s.line === initial.id && s.factory === p.board.factory && s.shift !== '期初')
        .sort((a, b) => b.stamp.localeCompare(a.stamp))[0]
    : undefined
const correcting = ref({
  day: lastSlip?.day || p.day,
  shift: lastSlip?.shift || p.shift || p.board.shift.shift,
  qty: '' as number | string,
  note: '',
  mode: 'total',
})
function setEntryMode(mode: 'add' | 'total') {
  if (mode === correcting.value.mode) return
  correcting.value.mode = mode
  correcting.value.qty = ''
}
const urgent = ref(!!initial?.urgent)
const identityLocked = computed(() =>
  Boolean(initial && (initial.machine || initial.done > 0 || initial.supplementOf)),
)
const selectedPeriod = computed(() => correcting.value.day + ' ' + correcting.value.shift)
const pendingEntries = computed(() => p.entries.filter((e) => e.id === initial?.id))
const groups = computed(() => {
  const groups = new Map<string, Board['shots']>()
  for (const x of p.board.shots.filter((s) => s.line === initial?.id)) {
    const k = x.day + ' ' + x.shift
    const l = groups.get(k) || []
    l.push(x)
    groups.set(k, l)
  }
  return Array.from(groups.entries()).sort(([a], [b]) =>
    a === selectedPeriod.value ? -1 : b === selectedPeriod.value ? 1 : b.localeCompare(a),
  )
})
const currentSlips = computed(() => {
  const group = groups.value.find(([k]) => k === selectedPeriod.value)
  return group?.[1].filter((s) => s.factory === p.board.factory) ?? []
})
const currentTotal = computed(() => sum(currentSlips.value.map((s) => s.qty)))
const shiftSummary = computed(() => {
  if (currentSlips.value.length) return '本厂本班已登 ' + format(currentTotal.value) + ' 啤'
  const { day, shift } = correcting.value
  return pendingEntries.value.some((e) => e.day === day && e.shift === shift)
    ? '本厂本班产量待确认'
    : '本厂本班尚未登记'
})
const at = computed(() => p.board.machines.find((m) => m.id === machine.value))
const machineById = computed(() => new Map(p.board.machines.map((m) => [m.id, m])))
const candidates = computed(
  () =>
    history.value?.candidates.filter((c) => choice.value === '全部' || choice.value === c.level) ||
    [],
)
const info = computed(() => history.value?.candidates.find((c) => c.machine === machine.value))
const otherReasons = computed(
  () =>
    info.value?.reasons.filter((x) => x !== at.value?.limits && x !== info.value?.coreIssue) || [],
)
function listNotes(m: History['candidates'][number]) {
  const selected = machineById.value.get(m.machine)
  return m.reasons
    .filter((x) => x !== m.coreIssue)
    .flatMap((x) =>
      x === selected?.limits && selected.core === false
        ? x.split(' · ').filter((note) => !['抽芯不行', '不可抽芯', '抽不了'].includes(note.trim()))
        : [x],
    )
    .join('、')
}
const keys =
  'bill sku mold tool pieces sets qty material color powder price due ordered note kind screw setup wash'.split(
    ' ',
  )
const original: Record<string, string> = Object.fromEntries(
  keys.map((k) => [k, String(initial ? (Reflect.get(initial, k) ?? '') : '')]),
)
const form = ref({ ...original })
const selectedFields = computed(() => (!initial?.loan ? keys : ['setup', 'wash', 'note']))
const editingTime = ref(false)
const timeFields = [
  { key: 'setup', label: '转模', index: 0 },
  { key: 'wash', label: '转色', index: 1 },
] as const
const orderFields = computed(() =>
  selectedFields.value.filter((k) => k !== 'setup' && k !== 'wash'),
)
// Keep automatic values out of the edit payload. The server resolves the
// rate again after changes to the factory calendar or the order's rating.
const rating = computed(() => rateCode(form.value.mold === r.value?.mold ? r.value?.rating : ''))
const timings = computed(() =>
  timeFields.map((field) => {
    const standard = p.board.rates[rating.value]?.[field.index]
    const value = form.value[field.key]?.trim()
    return {
      ...field,
      standard,
      custom: !!value,
      minutes: value ? Number(value) : standard,
      invalid:
        !!value &&
        (!/^(?:\d+\.?\d*|\.\d+)$/.test(value) || !(Number(value) > 0 && Number(value) <= 10080)),
    }
  }),
)
const invalidTime = computed(() => timings.value.some((field) => field.invalid))
const customTime = computed(() => timings.value.some((field) => field.custom))
const missingTime = computed(
  () => !!rating.value && timings.value.some((field) => field.standard == null),
)
const timeChanged = computed(() =>
  ['mold', 'tool', 'color', 'powder', 'setup', 'wash'].some((k) => form.value[k] !== original[k]),
)
const preparation = computed(() => {
  const slot = r.value?.slot
  if (invalidTime.value) return '请核对调整时长'
  if (!slot) return '排机后自动计算'
  if (timeChanged.value) return '保存后自动重算'
  const missing = missingDurations(slot)
  if (missing.length) return missing.join('、')
  return format(slot.setup) + ' 分钟'
})
const timeDetail = computed(() => {
  const slot = r.value?.slot
  if (!slot || timeChanged.value || missingDurations(slot).length) return ''
  if (slot.change !== '转模转色') return slot.change
  return timings.value.map((field) => field.label + ' ' + format(field.minutes)).join(' + ')
})
async function toggleTime() {
  editingTime.value = !editingTime.value
  if (!editingTime.value) return
  await nextTick()
  const first = document.getElementById('ic-time-setup')
  first?.focus()
  first?.closest('.ic-timing')?.scrollIntoView?.({ block: 'nearest' })
}
async function resetTime(key: string) {
  form.value[key] = ''
  await nextTick()
  document.getElementById('ic-time-' + key)?.focus()
}
const allowed = computed(
  () =>
    initial &&
    related.some((x) => x.id === initial.id) &&
    !initial.loan &&
    !p.board.tools[initial.tool]?.away,
)
const shelf = computed(() =>
  Object.keys(p.board.tools).filter((k) => p.board.tools[k]?.mold === form.value.mold),
)
const locked = computed(
  () =>
    r.value && (r.value.locked || ['已归档', '等模', '外发', '生产中'].includes(r.value.status)),
)
const running = computed(() => r.value?.status === '生产中')
const finished = computed(() => !!r.value && r.value.left <= 0)
const canSupplement = computed(
  () =>
    !!r.value &&
    finished.value &&
    r.value.owner === p.board.factory &&
    !r.value.loan &&
    !r.value.supplementOf &&
    !r.value.inventoryReview,
)
const origin = computed(() =>
  r.value?.supplementOf ? p.board.rows.find((x) => x.id === r.value?.supplementOf) : undefined,
)
const supplements = computed(() =>
  p.board.rows.filter((x) => initial && x.supplementOf === initial.id),
)
const extra = ref({
  qty: '' as number | string,
  reason: '',
  due: initial?.due || '',
})
const validExtra = computed(() =>
  Boolean(
    extra.value.reason &&
    Number.isInteger(extra.value.qty) &&
    Number(extra.value.qty) > 0 &&
    Number(extra.value.qty) <= 1_000_000_000,
  ),
)
const quantityField = ref<HTMLInputElement>()
const projectedDone = computed(() => {
  const q = correcting.value.qty
  if (!r.value || typeof q !== 'number' || !Number.isInteger(q)) return
  const change = correcting.value.mode === 'total' ? q - currentTotal.value : q
  if (currentTotal.value + change >= 0) return r.value.done + change
})
const localHistory = computed(() => productionHistory(p.board))
const outputNote = computed(() => {
  const { day, shift, qty, note, mode } = correcting.value
  if (!r.value || typeof qty !== 'number' || projectedDone.value == null) return
  return outputChecks(localHistory.value, [
    {
      id: r.value.id,
      day,
      shift,
      qty,
      note,
      mode: mode === 'total' ? 'total' : 'add',
    },
  ])[0]
})
// The fixed preview can grow when a warning or a completion estimate appears.
watch(
  projectedDone,
  () => {
    if (quantityField.value && document.activeElement === quantityField.value)
      quantityField.value.scrollIntoView?.({
        block: 'nearest',
        inline: 'nearest',
      })
  },
  { flush: 'post' },
)
const tabs = computed(() => {
  if (!initial) return ['编辑']
  if (finished.value || initial.status === '已归档')
    return ['详情', '产量', ...(canSupplement.value ? ['补啤'] : [])]
  if (running.value) return ['详情', '产量']
  return ['详情', '排机', '产量', '编辑', ...(allowed.value ? ['外发'] : [])]
})
if (!tabs.value.includes(tab.value)) tab.value = '详情'
const expanded = ref<'status' | 'source' | 'history'>()
const statusOptions = computed(() => {
  const row = r.value
  if (
    !row ||
    row.left <= 0 ||
    row.locked ||
    row.inventoryReview ||
    ['外发', '等模', '已归档'].includes(row.status)
  )
    return []
  const holds = ['暂停', '待料', '待通知', '改模']
  const options = holds.filter((item) => item !== row.status)
  if (holds.includes(row.status) || row.status === '待核') options.unshift('恢复')
  return options
})
const extras = ref<HTMLElement>()
watch([tab, () => p.line?.id, () => p.board.factory, () => p.board.actor], () => {
  expanded.value = undefined
})
async function toggleSection(section: NonNullable<typeof expanded.value>) {
  expanded.value = expanded.value === section ? undefined : section
  if (expanded.value && section !== 'status') {
    await nextTick()
    extras.value?.scrollIntoView?.({ block: 'start' })
  }
}
// History and machine compatibility share one endpoint. Plain order details,
// editing and shift entry should not wait on either of them.
const wantsHistory = computed(() => tab.value === '排机' || expanded.value === 'history')
const historyFailed = ref(false)
const retry = ref(0)
const historyKey = computed(() =>
  JSON.stringify([
    p.board.factory,
    p.board.actor,
    p.line?.id,
    p.board.version,
    p.board.catalogVersion,
  ]),
)
let loadedKey = ''
watch(
  [historyKey, wantsHistory, retry],
  async ([key, wanted], _, cleanup) => {
    if (loadedKey !== key) history.value = undefined
    historyFailed.value = false
    if (!p.line || !wanted || history.value) return
    const controller = new AbortController()
    cleanup(() => controller.abort())
    try {
      const { data } = await http.get<History>(
        api(p.board.factory) + '/history/' + encodeURIComponent(p.line.id),
        { signal: controller.signal },
      )
      if (controller.signal.aborted) return
      history.value = data
      loadedKey = key
    } catch {
      if (!controller.signal.aborted) historyFailed.value = true
      return
    }
    await nextTick()
    if (expanded.value === 'history' && extras.value?.contains(document.activeElement)) {
      extras.value.scrollIntoView?.({ block: 'start' })
    }
  },
  { immediate: true },
)
const need = computed(() => r.value?.coreRequirement || '尚未确认')
const corePending = computed(() => need.value === '尚未确认' && at.value && at.value.core !== true)
async function save() {
  const values = Object.fromEntries(
    selectedFields.value
      .filter((k) => form.value[k] !== original[k])
      .map((k) => [k, form.value[k]]),
  )
  if (!initial && !form.value.tool) values.tool = form.value.mold
  await p.action('order', {
    id: initial?.id,
    values: {
      ...values,
      ...(urgent.value !== !!initial?.urgent ? { urgent: urgent.value } : {}),
    },
  })
}
function pickMachine(id: string) {
  machine.value = id
  before.value = ''
}
function assign() {
  if (initial)
    emit('move', {
      ids: [initial.id],
      machine: machine.value,
      before: before.value,
    })
}
</script>
<template>
  <div v-if="r" class="ic-record-id">
    {{ r.machine || (finished ? '已完工' : '待排') }}　{{ r.bill }}　{{ r.mold
    }}{{ r.supplementOf ? '　补啤' : '' }}
    <span v-if="distinction" class="ic-pace-distinction"> · {{ distinction }}</span>
  </div>
  <div class="ic-switch ic-tabs">
    <button v-for="t in tabs" :key="t" :class="{ on: tab === t }" @click="tab = t">
      {{ t }}
    </button>
  </div>
  <div class="ic-body">
    <template v-if="tab === '详情' && r">
      <div class="ic-impact">
        <div v-for="k in ['qty', 'done', 'left', 'target']" :key="k">
          {{ k === 'left' && r.left < 0 ? '多啤数' : board.labels[k]
          }}<b>{{
            k === 'target' && r.missingMaster
              ? '待补'
              : format(k === 'left' ? Math.abs(r.left) : readValue(r, k))
          }}</b>
        </div>
      </div>
      <PaceDetails :r="r" />
      <div v-if="reverse?.latest && pace" class="ic-ready-limit">
        <b>最晚 {{ paceDate(reverse.latest, pace.through, true) }} 开始准备</b>
        <span>{{ shiftOf(reverse.latest)?.label }} · {{ r.slot?.change }}</span>
        <small v-if="limiting && limiting.id !== r.id"
          >按原顺序保住后单 {{ limiting.name || limiting.mold }}（{{ limiting.bill }}）交期</small
        >
        <small v-else>按当前顺序与标准产量反算，未预留停机时间</small>
      </div>
      <DeadlineGuide
        v-if="reverse && r.status === '生产中'"
        :key="r.id"
        :board="board"
        :row="r"
        :index="deadlineIndex"
      />
      <div v-if="origin || supplements.length" class="ic-linked-production">
        <button v-if="origin" class="ic-record-link" @click="emit('detail', origin)">
          查看原单 · {{ origin.bill }} · {{ origin.mold }}
        </button>
        <button
          v-for="s in supplements"
          :key="s.id"
          class="ic-record-link"
          @click="emit('detail', s)"
        >
          补啤 {{ format(s.qty) }} 啤 · {{ s.supplementReason }} ·
          {{ lineStatus(s) }}
        </button>
      </div>
      <div v-if="r.inventoryReview" class="ic-miss-strip">
        <b>原表机号标注为库存</b>确认有生产需求后才会进入待排，不扣库存。
        <button
          class="ic-btn"
          :disabled="busy"
          @click="
            action('status', {
              ids: [r.id],
              status: '恢复',
              confirmDemand: true,
            })
          "
        >
          确认需要生产
        </button>
      </div>
      <h3>订单与工艺</h3>
      <dl class="ic-data ic-order-facts">
        <dt>{{ board.labels.status || '状态' }}</dt>
        <dd>
          <span :class="{ 'ic-good': running }">{{ lineStatus(r) }}</span>
          <button
            v-if="statusOptions.length"
            class="ic-record-link ic-state-toggle"
            type="button"
            :aria-expanded="expanded === 'status'"
            @click="toggleSection('status')"
          >
            调整状态<ChevronDown aria-hidden="true" />
          </button>
        </dd>
        <dt>{{ board.labels.due || '交货日期' }}</dt>
        <dd>{{ format(r.due) }}</dd>
      </dl>
      <section
        v-if="expanded === 'status' && statusOptions.length"
        class="ic-state-actions"
        aria-label="调整生产状态"
      >
        <small>选择后立即更新草稿，不会启停机台或发布排期。</small>
        <div class="ic-inline">
          <button
            v-for="s in statusOptions"
            :key="s"
            type="button"
            class="ic-btn"
            :disabled="busy"
            @click="action('status', { ids: [r.id], status: s })"
          >
            {{ s === '恢复' ? '恢复排期' : s }}
          </button>
        </div>
        <small v-if="running"
          >已确认本机产量，本次准备时间为 0 分钟。如需调机，请先暂停，再恢复排期。</small
        >
        <small v-else-if="statusOptions.includes('恢复')"
          >恢复后先排队，确认新的产量后自动判断是否在生产。</small
        >
        <small>暂停、待料、待通知和改模期间，这单暂不占排期。</small>
      </section>
      <dl class="ic-data ic-order-facts">
        <template
          v-for="k in [
            'tool',
            'sku',
            'pieces',
            'sets',
            'rating',
            'coreRequirement',
            'arm',
            'fixture',
            'material',
            'color',
            'powder',
            'weight',
            'price',
            'ordered',
            'kg',
            'value',
            'limits',
            'note',
          ]"
          :key="k"
          ><dt>{{ board.labels[k] }}</dt>
          <dd>{{ format(readValue(r, k)) }}</dd></template
        >
      </dl>
      <p v-if="r.special">{{ r.special }}</p>
      <div ref="extras" class="ic-record-tools">
        <button v-if="!r.loan && r.status !== '已归档'" class="ic-btn" @click="emit('catalog')">
          {{ r.missingMaster ? '补充工模资料' : '查看工模资料' }}
        </button>
        <div class="ic-record-links">
          <button
            class="ic-record-link"
            type="button"
            :aria-expanded="expanded === 'source'"
            @click="toggleSection('source')"
          >
            <FileText aria-hidden="true" />资料来源与原单
          </button>
          <button
            class="ic-record-link"
            type="button"
            :aria-expanded="expanded === 'history'"
            @click="toggleSection('history')"
          >
            <HistoryIcon aria-hidden="true" />排期记录
          </button>
        </div>
      </div>
      <section v-if="expanded === 'source'" aria-label="资料来源与原单">
        <p>{{ r.source }}</p>
        <p v-if="r.coreEvidence">抽芯依据 · {{ r.coreEvidence }}</p>
        <dl class="ic-data">
          <template v-for="(x, k) in r.reference" :key="k"
            ><dt>{{ k }}</dt>
            <dd>{{ format(x) }}</dd></template
          >
          <template v-for="(x, k) in r.original" :key="k"
            ><dt>{{ board.labels[k] || k }}</dt>
            <dd>{{ format(x) }}</dd></template
          >
        </dl>
      </section>
      <section v-if="expanded === 'history'" aria-label="排期记录">
        <p v-if="historyFailed" role="alert">
          排期记录加载失败。<button type="button" class="ic-btn plain" @click="retry++">
            重试
          </button>
        </p>
        <p v-else-if="!history" role="status">正在读取排期记录…</p>
        <RecordHistory v-else :logs="history.logs" />
      </section>
    </template>
    <template v-if="tab === '排机' && r">
      <h3>选择接单机台</h3>
      <p v-if="historyFailed" role="alert">
        机台适配加载失败。<button type="button" class="ic-btn plain" @click="retry++">重试</button>
      </p>
      <p v-else-if="!history" role="status">正在核对机台适配…</p>
      <div class="ic-inline">
        <select aria-label="适配等级" v-model="choice">
          <option v-for="s in ['全部', '可接', '待核', '不可接']" :key="s">
            {{ s }}
          </option>
        </select>
        <select v-model="machine" @change="before = ''" aria-label="目标机台">
          <option value="">请选择机台</option>
          <option v-for="m in candidates" :key="m.machine" :value="m.machine">
            {{ m.machine }} · {{ m.level }}
          </option>
        </select>
      </div>
      <section class="ic-core" :class="{ pending: corePending }" aria-label="工模抽芯要求">
        <div class="ic-core-summary">
          <span
            >工模抽芯要求 <b>{{ need }}</b></span
          >
          <span v-if="at">{{ at.id }} · {{ capability(at.core) }}</span>
        </div>
        <button
          v-if="r.missingMaster || need === '尚未确认'"
          class="ic-btn"
          @click="emit('catalog')"
        >
          补充工模资料
        </button>
        <small v-else-if="need === '需要抽芯' && at && at.core == null"
          >请到基础资料核实这台机的抽芯能力。</small
        >
      </section>
      <div v-if="at" class="ic-callout">
        <b>{{ at.workshop }} {{ at.id }} · {{ at.rating }} {{ at.kind }} {{ at.arm }}</b>
        <small v-if="at.limits || at.ban" class="ic-original"
          >机台备注　{{ at.limits }} {{ at.ban ? '禁用 ' + at.ban : '' }}</small
        >
        <p
          v-if="info"
          aria-live="polite"
          :class="{
            risk: info.level === '不可接',
            warn: info.level === '待核',
          }"
        >
          <b>{{ info.level }}</b
          >　{{ info.coreIssue || otherReasons.join('、') }}
        </p>
        <small v-if="info?.coreIssue && otherReasons.length"
          >其他条件　{{ otherReasons.join('、') }}</small
        >
      </div>
      <label
        >插入位置<select v-model="before">
          <option value="">排到机台队尾</option>
          <option
            v-for="o in board.rows.filter((x) => x.machine === machine && x.id !== r?.id && x.slot)"
            :value="o.id"
            :key="o.id"
          >
            {{ o.bill }} · {{ o.name }} 前
          </option>
        </select></label
      >
      <p v-if="r.slot?.issues.length && machine === r.machine" class="warn">
        {{ r.slot.issues.join('、') }}。<span v-if="r.slot.issues.some((x) => x.includes('时长'))"
          >请在排期基准补齐标准，或到「编辑」调整本单时长试算。</span
        >
      </p>
      <details>
        <summary>查看全部机台适配 · {{ candidates.length }} 台</summary>
        <button
          class="ic-line ic-candidate"
          v-for="m in candidates"
          :key="m.machine"
          :aria-pressed="machine === m.machine"
          :title="m.reasons.join('、')"
          @click="pickMachine(m.machine)"
        >
          <b>{{ m.machine }}</b
          ><span
            class="ic-cap"
            :class="{
              risk:
                m.coreIssue && machineById.get(m.machine)?.core === false && need === '需要抽芯',
            }"
            >{{ capability(machineById.get(m.machine)?.core) }}</span
          ><span>{{ listNotes(m) }}</span
          ><strong :class="{ risk: m.level === '不可接', warn: m.level === '待核' }">{{
            m.level
          }}</strong>
        </button>
      </details>
    </template>
    <template v-if="tab === '产量' && r">
      <h3>
        累计 {{ format(r.done) }} 啤 ·
        {{ finished ? '已完工' : '剩余 ' + format(r.left) + ' 啤' }}
      </h3>
      <div v-if="pendingEntries.length" class="ic-callout">
        <b>待确认 · 批量核对后计入正式进度</b>
        <p
          v-for="s in [
            ...new Set([selectedPeriod, ...pendingEntries.map((x) => x.day + ' ' + x.shift)]),
          ].filter((s) => pendingEntries.some((e) => e.day + ' ' + e.shift === s))"
          :key="s"
        >
          {{ s }}　{{
            parts(pendingEntries.filter((x) => x.day + ' ' + x.shift === s).map((x) => x.qty))
          }}
          =
          {{
            format(sum(pendingEntries.filter((x) => x.day + ' ' + x.shift === s).map((x) => x.qty)))
          }}
          啤
        </p>
      </div>
      <PaceDetails v-if="!pendingEntries.length" :r="r" compact />
      <p v-if="!groups.length && !reportable(r)">暂无已确认产量</p>
      <details v-for="([k, a], i) in groups" :open="i === 0" :key="k">
        <summary>
          {{ k }}　{{ parts(a.map((x) => x.qty)) }} =
          <b>{{ format(sum(a.map((x) => x.qty))) }}</b> 啤
        </summary>
        <div v-for="s in a" :key="s.id" class="ic-line">
          <b>{{ format(s.qty) }} 啤</b
          ><span
            >{{ plants[s.factory] }} · {{ s.actor }}　{{ time(s.stamp)
            }}<small>{{ s.note }}</small></span
          >
        </div>
      </details>
      <template v-if="reportable(r)">
        <h3>补登或更正 · {{ selectedPeriod }}</h3>
        <div class="ic-switch">
          <button :class="{ on: correcting.mode === 'total' }" @click="setEntryMode('total')">
            实际班产</button
          ><button :class="{ on: correcting.mode === 'add' }" @click="setEntryMode('add')">
            追加或扣减
          </button>
        </div>
        <p>
          {{ shiftSummary }}。{{
            correcting.mode === 'total'
              ? '填写本班扣除废品后的有效啤数。'
              : '扣减填负数并说明原因。'
          }}
        </p>
        <p v-if="pendingEntries.length" class="warn">此任务还有待确认的班产，请先核对批量登记。</p>
        <div class="ic-form">
          <label>生产日<input type="date" v-model="correcting.day" /></label
          ><label
            >班次<select v-model="correcting.shift">
              <option>白班</option>
              <option>夜班</option>
            </select></label
          >
          <label
            >{{ correcting.mode === 'total' ? '本班有效啤数' : '本次增减'
            }}<input
              type="number"
              ref="quantityField"
              :min="correcting.mode === 'total' ? 0 : undefined"
              v-model.number="correcting.qty" /></label
          ><label>原因<input v-model="correcting.note" /></label>
        </div>
      </template>
    </template>
    <template v-if="tab === '补啤' && r && canSupplement">
      <h3>塑胶仓反馈</h3>
      <div class="ic-switch ic-shortage-reason" aria-label="补啤原因">
        <button
          v-for="reason in ['不良', '少件']"
          :key="reason"
          type="button"
          :class="{ on: extra.reason === reason }"
          :aria-pressed="extra.reason === reason"
          @click="extra.reason = reason"
        >
          {{ reason }}
        </button>
      </div>
      <div class="ic-form">
        <label
          >需补啤数<input
            type="number"
            min="1"
            max="1000000000"
            step="1"
            inputmode="numeric"
            v-model.number="extra.qty"
            placeholder="按啤填写"
        /></label>
        <label>补啤交期<input type="date" v-model="extra.due" /></label>
      </div>
      <p>补啤单独排期，原单已啤 {{ format(r.done) }} 啤保持不变。</p>
      <p v-if="pendingEntries.length" class="warn">请先核对这条明细待确认的班产。</p>
      <div v-if="supplements.length" class="ic-linked-production">
        <h3>本单已有补啤</h3>
        <button
          v-for="s in supplements"
          :key="s.id"
          class="ic-record-link"
          @click="emit('detail', s)"
        >
          {{ s.supplementReason }} · {{ format(s.qty) }} 啤 ·
          {{ lineStatus(s) }}
        </button>
      </div>
    </template>
    <template v-if="tab === '编辑'">
      <label v-if="!r?.loan" class="ic-inline"
        ><input type="checkbox" v-model="urgent" :disabled="!!locked" />急单</label
      >
      <p v-if="locked" class="warn">当前状态请先解锁、暂停生产或恢复订单。</p>
      <p>
        抽芯要求由工模资料统一维护。<span v-if="r && form.mold === r.mold"
          >当前为「{{ need }}」。</span
        >
      </p>
      <div class="ic-form ic-order-fields">
        <label v-for="k in orderFields" :key="k"
          >{{ board.labels[k] }}
          <select
            v-if="k === 'tool' && shelf.length"
            :disabled="!!locked || identityLocked"
            v-model="form[k]"
          >
            <option v-for="s in shelf" :key="s">{{ s }}</option>
          </select>
          <input
            v-else
            :disabled="!!locked || (identityLocked && ['mold', 'bill', 'tool', 'sku'].includes(k))"
            v-model="form[k]"
            :type="['due', 'ordered'].includes(k) ? 'date' : 'text'"
            :placeholder="k === 'tool' ? '默认使用模号' : ''"
        /></label>
      </div>
      <section class="ic-timing" aria-label="生产准备时间">
        <div class="ic-timing-head">
          <div class="ic-timing-result" aria-live="polite">
            <span>生产准备时间</span>
            <strong :class="{ warn: missingTime || invalidTime }">{{ preparation }}</strong>
            <span v-if="timeDetail">{{ timeDetail }}</span>
            <small v-if="customTime" class="warn">{{
              missingTime ? '本单试算' : '本单调整'
            }}</small>
            <small v-else-if="timeDetail && !missingTime">自动计算</small>
          </div>
          <button
            v-if="!locked"
            class="ic-btn plain"
            type="button"
            :aria-expanded="editingTime"
            :aria-label="editingTime ? '收起时长调整' : '调整本单准备时间'"
            :disabled="busy || invalidTime"
            @click="toggleTime"
          >
            {{ editingTime ? '收起' : '调整' }}
          </button>
        </div>
        <small v-if="missingTime" class="warn">
          {{ rating }} 标准时长待补。可调整本单试算，发布前请补齐「排期基准」。
        </small>
        <template v-if="editingTime && !locked">
          <div class="ic-form">
            <div v-for="field in timings" :key="field.key" class="ic-timing-field">
              <div>
                <label :for="'ic-time-' + field.key">{{ field.label }}时间（分钟）</label>
                <button
                  type="button"
                  v-if="field.custom"
                  :disabled="busy"
                  :aria-label="'恢复自动' + field.label + '时间'"
                  @click="resetTime(field.key)"
                >
                  恢复自动
                </button>
              </div>
              <input
                :id="'ic-time-' + field.key"
                :disabled="busy"
                v-model="form[field.key]"
                inputmode="decimal"
                :aria-invalid="field.invalid"
                :aria-describedby="field.invalid ? 'ic-time-error' : 'ic-time-help'"
                :placeholder="
                  field.standard == null ? '仅供试算' : '自动 ' + format(field.standard)
                "
              />
            </div>
          </div>
          <small v-if="invalidTime" id="ic-time-error" class="risk" role="alert">
            请输入大于 0 且不超过 10,080 的分钟数，或清空恢复自动。
          </small>
          <small id="ic-time-help">
            {{
              rating ? '工模机安 ' + rating + '。' : ''
            }}调整仅对本单生效，留空按标准。续啤不计准备时间。
          </small>
        </template>
      </section>
    </template>
    <template v-if="tab === '外发' && r">
      <div class="ic-form">
        <label
          >承接厂<select v-model="dest">
            <option
              v-for="(name, k) in { ...plants, hunan: '湖南' }"
              :disabled="k === board.factory"
              :value="k"
              :key="k"
            >
              {{ name }}
            </option>
          </select></label
        >
        <label>预计交回<input type="date" v-model="due" /></label>
      </div>
      <h3>随模订单 · {{ r.tool }}</h3>
      <p>选中订单的全部余量随模移交。未选中的同模订单停止排机，等模具回厂。</p>
      <label class="ic-line" v-for="x in related" :key="x.id"
        ><input type="checkbox" v-model="ids" :value="x.id" />{{ x.bill }}　{{ x.name
        }}<b>余 {{ format(x.left) }} 啤</b></label
      >
      <h3>约定收货明细</h3>
      <template v-for="x in related.filter((x) => ids.includes(x.id))" :key="x.id">
        <div class="ic-line">
          {{ x.bill }} · {{ x.name }}
          <button @click="items.push(makeItem(x))">＋ 胶件</button>
        </div>
        <div
          v-for="item in items.filter((a) => a.line === x.id)"
          :key="items.indexOf(item)"
          class="ic-inline"
        >
          <input v-model="item.name" aria-label="胶件名称" /><input
            class="ic-small"
            v-model.number="item.qty"
            type="number"
            min="1"
            aria-label="收货数量"
          /><select v-model="item.unit">
            <option>件</option>
            <option>套</option></select
          ><button @click="items.splice(items.indexOf(item), 1)">移除</button>
        </div>
      </template>
    </template>
  </div>
  <div
    v-if="tab === '产量' && r && reportable(r) && projectedDone != null && !pendingEntries.length"
    class="ic-slip-preview"
    role="status"
  >
    <span>{{ selectedPeriod }}</span>
    <span class="ic-check-note" v-if="outputNote"
      >请核对本班 {{ format(outputNote.total) }} 啤。{{ outputNote.reason }}</span
    >
    <strong
      >确认后累计 {{ format(projectedDone) }} / {{ format(r.qty) }} 啤 ·
      {{
        projectedDone >= r.qty
          ? finished
            ? '已完工'
            : '自动完工'
          : (finished ? '恢复欠数 ' : '还欠 ') + format(r.qty - projectedDone) + ' 啤'
      }}</strong
    >
  </div>
  <footer>
    <button class="ic-btn" @click="emit('close')">关闭</button>
    <button
      v-if="tab === '详情' && r && (running || (finished && reportable(r)))"
      class="ic-btn primary"
      @click="tab = '产量'"
    >
      核对产量
    </button>
    <button
      v-else-if="r && !finished && r.status !== '已归档' && tab === '详情'"
      class="ic-btn primary"
      @click="tab = '排机'"
    >
      查看可接机台
    </button>
    <template v-if="r && tab === '排机'"
      ><button class="ic-btn" :disabled="busy || !!locked || r.left <= 0" @click="emit('whole')">
        整单试排
      </button>
      <button
        class="ic-btn primary"
        :disabled="busy || !!locked || !machine || !info || info.level === '不可接'"
        @click="assign"
      >
        预览试排
      </button></template
    >
    <button
      v-if="r && tab === '产量' && reportable(r)"
      class="ic-btn primary"
      :disabled="
        busy ||
        !!pendingEntries.length ||
        !correcting.day ||
        projectedDone == null ||
        (correcting.mode === 'add' && !correcting.qty)
      "
      @click="action('progress', { entries: [{ ...correcting, id: r.id }] })"
    >
      确认{{ correcting.mode === 'total' ? '班产' : '增减' }} {{ correcting.qty }} 啤
    </button>
    <button
      v-if="tab === '补啤' && r && canSupplement"
      class="ic-btn primary"
      :disabled="busy || !validExtra || !!pendingEntries.length"
      @click="action('supplement', { id: r.id, ...extra })"
    >
      {{ board.tools[r.tool]?.away ? '登记补啤' : '登记并试排' }}
    </button>
    <button
      v-if="tab === '编辑'"
      class="ic-btn primary"
      :disabled="busy || !!locked || invalidTime"
      @click="save"
    >
      保存订单
    </button>
    <button
      v-if="r && tab === '外发'"
      class="ic-btn primary"
      :disabled="busy || !ids.length || items.some((i) => i.qty <= 0)"
      @click="action('ship', { tool: r.tool, target: dest, due, items, ids })"
    >
      确认发出 · {{ ids.length }} 单
    </button>
  </footer>
</template>
