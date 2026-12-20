<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { ArrowLeft, Check, GripVertical, LockKeyhole, Undo2, ArrowRight, Play } from '@lucide/vue'
import { http, getApiErrorMessage } from '@/lib/http'
import {
  api,
  revision,
  time,
  format,
  pending,
  preparationMinutes,
  rateCode,
  type Action,
  type Board,
  type History,
  type Line,
  type Move,
  type Slot,
  type Trial,
} from './model'
import { deliveryDays, proposal } from './workflow'
import { delayText, lostDays } from './delivery'
import DeliveryComparison from './DeliveryComparison.vue'
import ChangeoverHint from './ChangeoverHint.vue'
import { savedText, trialLabels, type RunOption } from './changeover'
import CatalogPanel from './CatalogPanel.vue'

const p = defineProps<{
  board: Board
  ids: string[]
  compareOnOpen?: boolean
  newImport?: boolean
  initialRun?: RunOption
  stale?: boolean
  busy: boolean
  action: Action
}>()
const emit = defineEmits<{
  close: []
  refresh: [message: string]
  failed: [error: unknown]
}>()
const url = api(p.board.factory) + '/simulate'
const blank = (): Trial => ({
  moves: [],
  skipped: [],
  diff: [],
  previous: [],
  next: [],
})
const plan = shallowRef<Trial>(blank())
const stack: { trial: Trial; manual: boolean }[] = []
const undoCount = ref(0)
const working = ref(false),
  error = ref(''),
  message = ref(''),
  focus = ref(''),
  mid = ref(''),
  before = ref(''),
  dragged = ref(''),
  over = ref('')
const catalog = ref(false),
  comparing = ref(false),
  filter = ref('全部'),
  manual = ref(false)
const ids = computed(() => new Set(p.ids))
const all = computed(() => proposal(p.board, plan.value))
const byId = computed(() => new Map(all.value.map((r) => [r.id, r])))
const rows = computed(() => all.value.filter((r) => ids.value.has(r.id) && r.left > 0))
const marks = computed(() => trialLabels(rows.value))
const extraWaiting = computed(
  () =>
    p.ids.length === 1 &&
    p.board.rows.some(
      (r) => r.id === p.ids[0] && r.supplementOf && !r.machine && r.status === '待排',
    ),
)
const missing = computed(
  () => new Set(rows.value.filter((r) => r.missingMaster).map((r) => r.mold)),
)
const late = computed(() =>
  rows.value.filter((r) => deliveryDays(r)).sort((a, b) => deliveryDays(b)! - deliveryDays(a)!),
)
const unresolved = computed(() => rows.value.filter((r) => !r.machine || !r.slot || pending(r)))
const editing = ref(!p.newImport)
const summary = computed(
  () => !editing.value && !error.value && !unresolved.value.length && !manual.value,
)
const stationCount = computed(() => new Set(rows.value.map((r) => r.machine)).size)
const active = computed(() => byId.value.get(focus.value))
const nextOnMachine = computed(() => {
  const row = active.value
  if (!row?.machine || !row.slot) return undefined
  const queue = all.value.filter((r) => r.machine === row.machine && r.left > 0 && r.slot)
  const pos = queue.findIndex((r) => r.id === row.id)
  return pos < 0 ? undefined : queue[pos + 1]
})
const atCurrentPosition = computed(
  () =>
    !!active.value?.slot &&
    mid.value === active.value?.machine &&
    before.value === (nextOnMachine.value?.id || ''),
)
const bill = computed(() =>
  new Set(rows.value.map((r) => r.owner + '|' + r.bill)).size === 1 ? rows.value[0]?.bill : '',
)
const canCompare = computed(
  () => !!bill.value && late.value.some((r) => !r.locked && r.status === '已排'),
)
const trialBody = ref<HTMLDivElement>()
const starting = ref(true)
const cancel = new AbortController()
onBeforeUnmount(() => cancel.abort())
const options = computed(() => [
  { name: '全部', rows: rows.value },
  { name: '已安排', rows: rows.value.filter((r) => r.slot && !pending(r)) },
  { name: '待处理', rows: unresolved.value },
  { name: '交期风险', rows: late.value },
])
const shown = computed(() => options.value.find((o) => o.name === filter.value)?.rows || [])
const otherImpacts = computed(() => plan.value.diff.filter((d) => !ids.value.has(d.id)))
const changes = computed(() =>
  plan.value.diff
    .filter((d) => d.old || !ids.value.has(d.id))
    .sort((a, b) => lostDays(b) - lostDays(a)),
)
const losses = computed(() => changes.value.filter((d) => lostDays(d) > 0))
const queue = computed(() =>
  all.value.filter((r) => r.machine === mid.value && r.id !== focus.value && r.left > 0 && r.slot),
)
const queueMarks = computed(() => trialLabels(queue.value, { skuVisible: true }))
const machines = computed(() => new Map(p.board.machines.map((m) => [m.id, m])))
const recommendation = shallowRef<{
  options: History['candidates']
  insertion?: NonNullable<Trial['alternatives']>[number]
  top: { machine: string; reason: string; slot: Slot }[]
}>()
const match = computed(() => recommendation.value?.options.find((c) => c.machine === mid.value))
const loading = ref(false),
  choiceError = ref('')
const reason = computed(() => {
  const r = active.value
  const options = recommendation.value?.options
  if (!r || !options || recommendation.value?.top.length) return ''
  if (!options.length) return '本厂还没有机台，请先在基础资料登记。'
  if (!r.due || !r.material)
    return '请在订单详情补齐' + [!r.material && '原料', !r.due && '交期'].filter(Boolean).join('、')
  if (r.rating && !p.board.rates[rateCode(r.rating)])
    return r.rating + ' 缺转模、转色时长，请在排期基准补齐。'
  const pass = options.filter((c) => c.level !== '不可接')
  if (pass.some((c) => c.level === '可接'))
    return '队尾暂时无法自动安排，请核对前序任务或手动选位置。'
  const counts = new Map<string, number>()
  for (const c of pass.length ? pass : options)
    for (const note of c.reasons) counts.set(note, (counts.get(note) || 0) + 1)
  return [...counts]
    .sort((a, b) => b[1] - a[1])
    .slice(0, 2)
    .map(([title, count]) => title + '（' + count + ' 台）')
    .join('、')
})
const alternative = computed(
  () =>
    recommendation.value?.insertion ??
    plan.value.alternatives?.find((a) => a.ids.includes(focus.value)),
)
const locked = computed(
  () => !!active.value && (active.value.locked || !['待排', '已排'].includes(active.value.status)),
)
const snapshot = ref(revision(p.board))
const outdated = computed(
  () =>
    p.stale ||
    snapshot.value.version !== p.board.version ||
    snapshot.value.catalogVersion !== (p.board.catalogVersion || 0),
)
const canAct = computed(() => !working.value && !p.busy && !outdated.value)
const moved = computed(() => new Set(plan.value.moves.flatMap((a) => a.ids)).size)
function select(r?: Line) {
  focus.value = r?.id || ''
  mid.value = r?.machine || ''
  syncPosition()
}
function syncPosition() {
  before.value = mid.value === active.value?.machine ? nextOnMachine.value?.id || '' : ''
}
function adjust(r?: Line) {
  editing.value = true
  select(r ?? active.value ?? first())
}
function reviewLate() {
  adjust(late.value[0])
  chooseFilter('交期风险')
}
watch(
  [focus, plan, catalog, comparing, outdated, starting, working, summary],
  async (_, __, cleanup) => {
    const r = active.value
    choiceError.value = ''
    recommendation.value = undefined
    loading.value = false
    if (
      !r ||
      summary.value ||
      starting.value ||
      working.value ||
      comparing.value ||
      r.missingMaster ||
      locked.value ||
      catalog.value ||
      outdated.value
    )
      return
    const abort = new AbortController()
    cleanup(() => abort.abort())
    loading.value = true
    try {
      const { data } = await http.post(
        url,
        { ...snapshot.value, recommendFor: r.id, moves: plan.value.moves },
        { signal: abort.signal, timeout: 60000 },
      )
      if (abort.signal.aborted) return
      recommendation.value = data
      if (!mid.value) mid.value = data.top[0]?.machine || ''
    } catch (e) {
      if (!abort.signal.aborted) {
        choiceError.value = getApiErrorMessage(e)
        emit('failed', e)
      }
    } finally {
      if (!abort.signal.aborted) loading.value = false
    }
  },
)
function chooseFilter(name: string) {
  filter.value = name
  if (!shown.value.some((r) => r.id === focus.value)) select(shown.value[0])
}
function checkpoint() {
  stack.push({ trial: plan.value, manual: manual.value })
  if (stack.length > 40) stack.shift()
  undoCount.value = stack.length
}
function restore() {
  if (!canAct.value || !stack.length) return
  const previous = stack.pop()!
  plan.value = previous.trial
  manual.value = previous.manual
  undoCount.value = stack.length
  filter.value = '全部'
  select(active.value || rows.value[0])
  message.value = '已撤销上一步'
  error.value = ''
}
function reset() {
  checkpoint()
  plan.value = blank()
  manual.value = true
  filter.value = '全部'
  error.value = ''
  select(rows.value[0])
  message.value = '已退回本次试排前，可以逐项选机。'
}
function first() {
  return late.value[0] || unresolved.value[0] || rows.value[0]
}
async function simulate(moves: Move[], auto: boolean, remember = true) {
  if (!canAct.value) return
  error.value = ''
  message.value = ''
  const included = new Set(moves.flatMap((m) => m.ids))
  const targets = auto
    ? rows.value.filter((r) => !included.has(r.id) && (!r.machine || r.detached)).map((r) => r.id)
    : []
  if (!targets.length && !moves.length) {
    select(first())
    return
  }
  working.value = true
  try {
    const { data } = await http.post<Trial>(
      url,
      { ...snapshot.value, ids: targets, moves, suggestions: auto },
      { timeout: 120000, signal: cancel.signal },
    )
    if (cancel.signal.aborted || outdated.value) return
    if (remember) checkpoint()
    plan.value = data
    if (!shown.value.length) filter.value = '全部'
    select(auto ? first() : active.value)
    if (auto) manual.value = false
    if (auto && !targets.length) message.value = '所有任务已有位置，人工安排已保留。'
  } catch (e) {
    if (cancel.signal.aborted) return
    error.value = getApiErrorMessage(e)
    emit('failed', e)
  } finally {
    working.value = false
  }
}
function move(machine: string, anchor = '', id = focus.value) {
  if (!id || !machine || id === anchor) return
  focus.value = id
  void simulate([...plan.value.moves, { ids: [id], machine, before: anchor }], false)
}
function leaveComparison(choice?: Move) {
  if (choice && !canAct.value) return
  comparing.value = false
  if (choice) {
    filter.value = '全部'
    move(choice.machine, choice.before, choice.ids[0])
  }
  void nextTick(() => trialBody.value?.focus({ preventScroll: true }))
}
function startDrag(event: DragEvent, id: string) {
  dragged.value = id
  event.dataTransfer?.setData('text/plain', id)
}
function drop(r: Line) {
  if (dragged.value && r.machine && dragged.value !== r.id) {
    editing.value = true
    move(r.machine, r.id, dragged.value)
  }
  dragged.value = over.value = ''
}
function useInsertion() {
  const a = alternative.value
  if (a) move(a.machine, a.before)
}
async function tryRun(run: RunOption) {
  if (!canAct.value) return
  editing.value = true
  filter.value = '全部'
  focus.value = run.move.ids[0] || ''
  await simulate([...plan.value.moves, run.move], false)
  if (!error.value && !outdated.value && !cancel.signal.aborted) {
    message.value = '已放入连排方案 · ' + savedText(run) + '，可撤销。'
    await nextTick()
    trialBody.value?.focus({ preventScroll: true })
    trialBody.value?.scrollTo(0, 0)
  }
}
async function back() {
  catalog.value = false
  if (outdated.value) {
    snapshot.value = revision(p.board)
    stack.length = undoCount.value = 0
    // Re-validate existing manual choices before filling newly registered rows.
    const previous = plan.value.moves
    plan.value = blank()
    await simulate(previous, !manual.value, false)
  }
}
function problem(r: Line) {
  if (r.inventoryReview) return '库存待核'
  if (r.missingMaster) return '待补工模'
  if (!r.material || !r.due) return !r.material ? '缺原料' : '缺交期'
  if (r.rating && !p.board.rates[rateCode(r.rating)]) return r.rating + ' 缺时长'
  if (r.slot?.blocked || pending(r)) return r.slot?.reasons[0] || r.slot?.issues[0] || '待核'
  if (!r.machine) return manual.value ? '手动选机' : '暂无合适机台'
  if (!r.slot) return r.status
  return r.slot.late ? '晚 ' + r.slot.late + ' 天' : '按期'
}
onMounted(async () => {
  if (p.initialRun) await tryRun(p.initialRun)
  else await simulate([], true, false)
  if (cancel.signal.aborted) return
  starting.value = false
  if (p.compareOnOpen && canCompare.value && !error.value && canAct.value) comparing.value = true
  else trialBody.value?.focus({ preventScroll: true })
})
</script>
<template>
  <template v-if="catalog">
    <div class="ic-body">
      <button class="ic-btn plain ic-return" :disabled="busy" @click="back">
        <ArrowLeft />返回整单试排
      </button>
      <CatalogPanel
        :board="board"
        :bill="bill"
        :action="action"
        :busy="busy"
        pending
        @refresh="emit('refresh', $event)"
      />
    </div>
  </template>
  <DeliveryComparison
    v-else-if="comparing && !outdated"
    :board="board"
    :bill="bill || ''"
    :moves="plan.moves"
    :rows="all"
    :ids="p.ids"
    :busy="!canAct"
    @failed="emit('failed', $event)"
    @back="leaveComparison()"
    @apply="leaveComparison"
  />
  <template v-else>
    <div ref="trialBody" tabindex="-1" class="ic-body ic-order-trial" :aria-busy="working">
      <div v-if="summary && !outdated" class="ic-inline ic-trial-bar ic-fast-plan">
        <div>
          <b>{{ bill || '新订单' }} · {{ rows.length }} 条明细已试排到 {{ stationCount }} 台机</b>
          <small v-if="board.anchor">试排基准 {{ time(board.at) }}</small>
        </div>
        <button
          v-if="late.length"
          class="ic-btn plain risk"
          :disabled="!canAct"
          @click="reviewLate"
        >
          交期风险 {{ late.length }} 条
        </button>
        <div class="ic-spacer" />
        <button class="ic-btn" :disabled="!canAct" @click="adjust()">调整排期</button>
      </div>
      <div v-else-if="!starting" class="ic-inline ic-trial-bar">
        <div>
          <b>{{ bill || '已选任务' }} · {{ rows.length }} 条</b>
          <small v-if="board.anchor">试排基准 {{ time(board.at) }}</small>
        </div>
        <div class="ic-switch">
          <button
            v-for="o in options"
            :key="o.name"
            :class="{ on: filter === o.name }"
            @click="chooseFilter(o.name)"
          >
            {{ o.name }} {{ o.rows.length }}
          </button>
        </div>
        <div class="ic-spacer" />
        <button v-if="canCompare" class="ic-btn" :disabled="!canAct" @click="comparing = true">
          比选排法
        </button>
        <button class="ic-btn plain" :disabled="!canAct || !undoCount" @click="restore">
          <Undo2 />撤销
        </button>
        <button class="ic-btn" :disabled="!canAct || !plan.moves.length" @click="reset">
          从头手排
        </button>
        <button class="ic-btn" :disabled="!canAct" @click="simulate(plan.moves, true)">
          <Play />自动补排
        </button>
      </div>
      <div v-if="working" class="ic-inline ic-trial-hint" role="status">
        正在核对机台、完工和交期…
      </div>
      <div v-else-if="error || outdated" class="ic-alert danger" role="alert">
        {{ outdated ? '排期已变更，请关闭试排并刷新核对。' : error }}
      </div>
      <div v-else-if="losses[0]" class="ic-trial-hint warn" role="status">
        {{ losses.length }} 条迟交增加 · {{ byId.get(losses[0].id)?.bill }}
        {{ byId.get(losses[0].id)?.name }}
        {{ delayText(losses[0].old?.late) }} →
        {{ delayText(losses[0].new?.late) }}，请核对下方变化。
      </div>
      <div v-if="!working && !outdated && !error && missing.size" class="ic-miss-strip">
        <b>{{ missing.size }} 个工模待补</b>其他任务可以先排。<button
          class="ic-btn ic-amber-btn"
          @click="catalog = true"
        >
          补充工模
        </button>
      </div>
      <div
        v-else-if="
          !working &&
          !outdated &&
          !error &&
          !losses.length &&
          (!summary || message || plan.grouped || otherImpacts.length)
        "
        class="ic-trial-hint"
      >
        {{
          message ||
          (plan.grouped && '新单已自动连排 · ' + savedText(plan.grouped)) ||
          (otherImpacts.length
            ? '本次会改变 ' + otherImpacts.length + ' 条原有任务，请核对下方影响。'
            : '保留原排期。拖动到目标行前，或选中任务后指定机台和位置。')
        }}
      </div>
      <ChangeoverHint
        v-if="!starting && !working && !outdated && !error && !losses.length && !missing.size"
        :board="board"
        :ids="p.ids"
        :rows="all"
        :moves="plan.moves"
        :busy="!canAct"
        @apply="tryRun"
        @failed="emit('failed', $event)"
      />
      <div class="ic-trial-layout" :class="{ 'ic-summary-only': summary }">
        <div class="ic-table-scroll">
          <table class="ic-list ic-trial-lines">
            <thead>
              <tr>
                <th>工模 / 单号</th>
                <th>机台</th>
                <th>欠数</th>
                <th>预计完工</th>
                <th>交期</th>
                <th>结果</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="r in shown"
                :key="r.id"
                :class="{ active: !summary && r.id === focus, over: over === r.id }"
                @click="adjust(r)"
                :draggable="
                  canAct && !r.missingMaster && !r.locked && ['待排', '已排'].includes(r.status)
                "
                @dragstart="startDrag($event, r.id)"
                @dragend="dragged = over = ''"
                @dragover.prevent="over = r.machine ? r.id : ''"
                @drop.prevent="drop(r)"
              >
                <td>
                  <button @click.stop="adjust(r)">
                    <LockKeyhole v-if="r.status === '生产中' || r.locked" /><GripVertical
                      v-else
                    /><span
                      >{{ r.supplementOf ? '补啤 · ' : '' }}{{ r.mold
                      }}<template v-if="marks.has(r.id)"> · {{ marks.get(r.id) }}</template
                      ><small>{{
                        [r.name, bill ? '' : r.bill, r.color, r.material]
                          .filter(Boolean)
                          .join(' · ')
                      }}</small></span
                    >
                  </button>
                </td>
                <td>
                  <b>{{ r.machine || '待排' }}</b>
                </td>
                <td>{{ format(r.left) }}</td>
                <td>
                  {{ time(r.slot?.end)
                  }}<small v-if="r.slot?.stock">入库 {{ r.slot.stock.slice(5, 10) }}</small>
                </td>
                <td>{{ time(r.due) }}</td>
                <td
                  :class="{
                    warn: !r.slot || pending(r),
                    risk: r.slot?.late,
                    'ic-good': r.slot && !pending(r) && !r.slot.late,
                  }"
                >
                  {{ problem(r)
                  }}<small v-if="plan.alternatives?.some((a) => a.ids.includes(r.id))"
                    >可插单</small
                  >
                </td>
              </tr>
            </tbody>
          </table>
          <div v-if="!shown.length" class="ic-empty">当前分类没有任务</div>
        </div>
        <aside class="ic-trial-adjust" v-if="active && !summary">
          <h3>
            {{ [active.mold, active.name, marks.get(active.id)].filter(Boolean).join(' · ') }}
          </h3>
          <small v-if="active.supplementOf">补啤 · 塑胶仓{{ active.supplementReason }}</small>
          <small
            >{{ active.color || '未填颜色' }} / {{ active.material || '未填原料' }}　{{
              format(active.left)
            }}
            啤</small
          >
          <small v-if="active.status === '生产中'" aria-live="polite">
            {{ active.machine }} · 生产中，已免计准备时间
          </small>
          <small
            v-else-if="active.slot && preparationMinutes(active.slot) != null"
            aria-live="polite"
          >
            当前试排　{{ active.machine }} ·
            {{
              nextOnMachine
                ? '在 ' +
                  [nextOnMachine.mold, nextOnMachine.name, marks.get(nextOnMachine.id)]
                    .filter(Boolean)
                    .join(' ') +
                  ' 前'
                : '队尾'
            }}
            <br />{{ active.slot.change }} {{ format(active.slot.setup) }} 分钟
          </small>
          <p v-if="active.inventoryReview" class="warn">
            原表标注为库存，请在订单详情确认是否需要生产。
          </p>
          <p v-else-if="active.missingMaster" class="warn">补齐工模资料后再安排机台。</p>
          <p v-else-if="active.status === '生产中'">本单保留在机台队首，可继续安排其他任务。</p>
          <p v-else-if="locked" class="warn">
            当前任务{{ active.locked ? '已锁定' : active.status }}，请先核对任务状态。
          </p>
          <template v-else>
            <label
              >手动选机<select aria-label="试排机台" v-model="mid" @change="syncPosition">
                <option value="">选择机台</option>
                <option
                  v-for="c in recommendation?.options"
                  :key="c.machine"
                  :value="c.machine"
                  :disabled="c.level === '不可接'"
                >
                  {{ c.machine }} · {{ machines.get(c.machine)?.rating }}
                  {{ c.level === '可接' ? '' : c.reasons[0] }}
                </option>
              </select></label
            >
            <small v-if="match?.reasons.length" class="warn">{{ match.reasons.join('、') }}</small>
            <label
              >排期位置<select v-model="before" aria-label="试排位置">
                <option value="">队尾</option>
                <option
                  v-for="r in queue"
                  :key="r.id"
                  :value="r.id"
                  :disabled="r.locked || r.status === '生产中'"
                >
                  插在
                  {{
                    [r.mold, r.name, queueMarks.get(r.id), r.bill, r.sku, r.color, r.material]
                      .filter(Boolean)
                      .join(' · ')
                  }}
                  前
                </option>
              </select></label
            >
            <button
              class="ic-btn"
              :disabled="!canAct || !match || match.level === '不可接' || atCurrentPosition"
              @click="move(mid, before)"
            >
              按此位置试排
            </button>
            <section v-if="alternative" class="ic-insert">
              <b>插单建议 · {{ alternative.machine }}</b>
              <p>
                插在 {{ byId.get(alternative.before || '')?.bill }} 前，预计
                {{ time(alternative.slot.end) }} 完工，{{
                  alternative.slot.late ? '晚 ' + alternative.slot.late + ' 天' : '可按期交货'
                }}。
              </p>
              <small v-for="d in alternative.diff.filter((d) => d.id !== focus)" :key="d.id"
                >{{ byId.get(d.id)?.bill }} · {{ byId.get(d.id)?.mold }}　{{ time(d.old?.end) }} →
                {{ time(d.new?.end) }} {{ d.new?.late ? '晚 ' + d.new.late + ' 天' : '' }}</small
              >
              <button class="ic-btn" :disabled="!canAct" @click="useInsertion">
                采用此插单建议
              </button>
            </section>
            <p v-if="loading">正在比较可选机台…</p>
            <p v-if="choiceError" class="risk">{{ choiceError }}</p>
            <p v-else-if="reason" class="warn">{{ reason }}</p>
            <details
              v-if="recommendation?.top.length"
              :key="focus"
              class="ic-recommend"
              :open="!nextOnMachine"
            >
              <summary>
                {{ nextOnMachine ? '其他选择 · 改排队尾' : '推荐机台 · 队尾完工' }}
              </summary>
              <button
                v-for="opt in recommendation.top"
                :key="opt.machine"
                :disabled="!canAct"
                @click="move(opt.machine)"
              >
                <span
                  >{{ opt.machine }}<small>{{ opt.reason }}</small></span
                ><span class="ic-choice-time"
                  >{{ time(opt.slot.end) }}<small>开啤 {{ time(opt.slot.start) }}</small></span
                ><ArrowRight />
              </button>
            </details>
          </template>
        </aside>
      </div>
      <details v-if="changes.length" :open="!!otherImpacts.length" class="ic-trial-impact">
        <summary>原有排期变化 · {{ changes.length }} 条</summary>
        <div v-for="d in changes" :key="d.id" class="ic-line">
          <b>{{ byId.get(d.id)?.bill }} · {{ byId.get(d.id)?.mold }}</b>
          <span>完工 {{ time(d.old?.end) }} → {{ time(d.new?.end) }}</span>
          <span>入库 {{ time(d.old?.stock) }} → {{ time(d.new?.stock) }}</span>
          <span :class="{ risk: d.new?.late }"
            >{{ d.old ? delayText(d.old.late) + ' → ' : '' }}{{ delayText(d.new?.late) }}</span
          >
        </div>
      </details>
    </div>
    <footer>
      <small :class="{ 'ic-extra-saved': extraWaiting }">{{
        extraWaiting ? '补啤已登记，关闭后保留待排。' : '仅保存到排期草稿，现场仍按已发布安排执行。'
      }}</small>
      <div class="ic-spacer" />
      <button class="ic-btn" @click="emit('close')">
        {{ extraWaiting || newImport ? '稍后排机' : '取消' }}
      </button>
      <button
        class="ic-btn primary"
        :disabled="!canAct || !moved"
        @click="action('move', { moves: plan.moves })"
      >
        <Check />保存 {{ moved }} 条到草稿
      </button>
    </footer>
  </template>
</template>
