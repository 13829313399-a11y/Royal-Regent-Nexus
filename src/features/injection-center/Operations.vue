<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { QrCode } from '@lucide/vue'
import { plants, time, format, rateCode, type Action, type Board, type Line } from './model'
import DataWorkbook from './DataWorkbook.vue'
import CatalogPanel from './CatalogPanel.vue'
const p = defineProps<{
  board?: Board
  factory: string
  mode: string
  action: Action
  busy: boolean
  initialRating?: string
  initialMachine?: string
}>()
const emit = defineEmits<{
  error: [e: unknown]
  detail: [r: Line]
  settle: [id: string]
  labels: [machine: string]
  refresh: [message: string]
}>()
const page = ref('机台'),
  q = ref(''),
  draft = ref<Record<string, string | boolean | null>>({ core: null }),
  initialValues = ref<Record<string, string | boolean | null>>({ core: null }),
  formVersion = ref(p.board?.version),
  picked = ref('')
const batch = ref(false)
const receive = ref<Record<string, number>>({})
// An external line has a separate receipt ledger. Only the sender may
// settle it, once even the earlier shipments for that line are reconciled.
const readyToSettle = computed(() => {
  const board = p.board
  if (!board) return new Set<string>()
  const open = new Set<string>()
  const external = new Set<string>()
  for (const shipment of board.shipments) {
    if (shipment.origin !== p.factory || shipment.state === '已撤回') continue
    if (shipment.target === 'hunan') external.add(shipment.id)
    for (const item of shipment.items) if (item.received !== item.qty) open.add(item.line)
  }
  return new Set(
    board.rows
      .filter(
        (r) =>
          r.shipment &&
          r.status !== '已归档' &&
          !r.loan &&
          !open.has(r.id) &&
          (r.left <= 0 || external.has(r.shipment)),
      )
      .map((r) => r.shipment + ':' + r.id),
  )
})
const dataPages = computed(() => [
  '机台',
  '工模资料',
  '实物模具',
  ...(p.board?.source ? ['原表待核'] : []),
])
const issueFilter = ref('全部')
const issues = computed(() =>
  (p.board?.issues || []).map((a) => ({
    ...a,
    flags: [a.reason, ...(!a.machine && a.reason !== '机号空白' ? ['机号空白'] : [])],
  })),
)
const issueGroups = computed(() =>
  ['全部', '机台区外', '机号空白', '缺需啤数'].map((name) => ({
    name,
    count: issues.value.filter((a) => name === '全部' || a.flags.includes(name)).length,
  })),
)
const matchingIssues = computed(() =>
  issues.value.filter(
    (a) =>
      (issueFilter.value === '全部' || a.flags.includes(issueFilter.value)) &&
      [a.machine, a.bill, a.mold, a.name]
        .join(' ')
        .toLowerCase()
        .includes(q.value.trim().toLowerCase()),
  ),
)

const days = ref(p.board?.daysOff.join('，') || ''),
  anchor = ref(p.board?.anchor || ''),
  rating = ref(p.initialRating || '')
const calendarCode = computed(() => rateCode(rating.value))
const unified = computed(() => calendarCode.value === '10A')
const setup = ref<number>(),
  wash = ref<number>()
watch(
  calendarCode,
  (r) => {
    setup.value = p.board?.rates[r]?.[0]
    wash.value = p.board?.rates[r]?.[1]
  },
  { immediate: true },
)
const options: Record<string, string> = {
  id: '机号',
  workshop: '车间（可空）',
  spec: '机台规格',
  rating: '机安',
  kind: '机型',
  arm: '机械手',
  fixture: '夹具',
  screw: '螺杆',
  only: '仅可生产材料',
  ban: '禁用材料',
  reason: '限制原因',
  limits: '机台特性',
  forbid: '禁用模号',
  available: '可用时间',
  tool: '初始在机实物编号',
  color: '初始颜色',
  powder: '初始色粉',
}
const keys = computed<Record<string, string>>(() =>
  page.value === '机台'
    ? options
    : ({ mold: '工模编号', tool: '实物编号（每副唯一）' } as Record<string, string>),
)
const machine = computed(() => p.board?.machines.find((m) => m.id === picked.value))
const checks = computed(() =>
  page.value === '机台'
    ? p.board?.materialChecks?.filter((check) => check.machine === picked.value)
    : [],
)
function listed(resin: string) {
  return String(draft.value.ban || '')
    .normalize('NFKC')
    .toUpperCase()
    .split(/[,、;\n]/)
    .some((x) => x.trim() === resin)
}
function addBan(resin: string) {
  if (listed(resin)) return
  draft.value.ban = [draft.value.ban, resin].filter(Boolean).join('、')
}
const rows = computed(() =>
  p.board?.machines.filter((x) =>
    [x.id, x.workshop, x.kind, x.rating].join(' ').toLowerCase().includes(q.value.toLowerCase()),
  ),
)
const tools = computed(() =>
  Object.entries(p.board?.tools || {}).filter(([k, t]) =>
    (k + ' ' + t.mold).toLowerCase().includes(q.value.toLowerCase()),
  ),
)
// Completion alone is not proof of a physical transfer. When a different
// plant needs an unmounted tool, close all of its old reservations together.
const releasable = computed(() => {
  const board = p.board,
    tool = picked.value
  if (
    !board ||
    page.value !== '实物模具' ||
    !tool ||
    board.tools[tool]?.away ||
    board.tools[tool]?.loan
  )
    return []
  if (board.machines.some((m) => (board.mounted?.[m.id] ?? m).tool === tool)) return []
  const rows = board.rows.filter(
    (r) => r.tool === tool && r.machine && !r.detached && r.status !== '已归档',
  )
  if (rows.some((r) => r.left > 0 || r.loan || r.shipment || r.owner !== p.factory)) return []
  return rows
})
const outstandingRelease = computed(() => {
  const done = new Map(releasable.value.map((r) => [r.id, r.done]))
  return (p.board?.published || []).flatMap((r) => {
    const actual = done.get(r.id)
    if (actual == null || (r.qty != null && r.qty <= actual)) return []
    const gap = r.qty == null ? '数量待核' : '仍欠 ' + format(r.qty - actual) + ' 啤'
    return [r.machine + ' · ' + r.bill + ' ' + gap]
  })
})
async function releaseTool() {
  const rows = releasable.value
  if (!rows.length || p.busy || outdated.value) return
  const warning = outstandingRelease.value.length
    ? '原发布排期与本次完工数量有差异。\n' +
      outstandingRelease.value.join('\n') +
      '\n请核实需求已调整，确认从现场撤下以上任务。原发布记录保留。\n\n'
    : ''
  if (
    !window.confirm(
      warning +
        '确认实物 ' +
        picked.value +
        ' 已离机，可以交给其他厂区？\n将归档本厂 ' +
        rows.length +
        ' 条完工明细并释放排期占用。归档后需恢复记录才能更正班产。',
    )
  )
    return
  if (await p.action('archive', { ids: rows.map((r) => r.id), tool: picked.value })) select('')
}
const outdated = computed(() => formVersion.value !== p.board?.version)
watch(page, () => {
  q.value = ''
  batch.value = false
  select('')
})
watch(
  () => p.board?.version,
  () => {
    if (
      !picked.value &&
      !Object.keys(draft.value).some((k) => draft.value[k] !== initialValues.value[k])
    )
      formVersion.value = p.board?.version
  },
)
function select(code: string) {
  formVersion.value = p.board?.version
  picked.value = code
  draft.value = page.value === '机台' ? { core: null } : {}
  initialValues.value = { ...draft.value }
  if (!code) return
  if (page.value === '机台') {
    const existing = p.board?.machines.find((m) => m.id === code)
    for (const k of [...Object.keys(options), 'core', 'stopped']) {
      const x = existing && Reflect.get(existing, k)
      if (x != null) draft.value[k] = x
    }
  } else if (page.value === '实物模具') draft.value.mold = p.board?.tools[code]?.mold || ''
  initialValues.value = { ...draft.value }
}
async function save() {
  if (outdated.value || p.busy) return
  const { mold, ...values } = draft.value
  for (const k of Object.keys(values)) {
    if (values[k] === initialValues.value[k]) delete values[k]
  }
  if (page.value === '机台') {
    if (
      !picked.value &&
      p.board?.machines.some((m) => m.id === String(draft.value.id || '').trim())
    ) {
      emit('error', '此机号已存在，请在左侧选中后编辑。')
      return
    }
    values.id = draft.value.id
    if (['ban', 'only', 'forbid', 'stopped'].some((k) => k in values))
      values.reason = draft.value.reason || ''
  }
  const ok =
    page.value === '机台'
      ? await p.action('machine', { values })
      : await p.action('tool', { ...values, mold })
  if (ok) select('')
}
if (p.initialMachine) select(p.initialMachine)
function saved(message: string) {
  select('')
  emit('refresh', message)
}
function send(kind: string, ref: string, index = 0) {
  if (window.confirm('确认登记本次交接？'))
    void p.action(kind, { ref, index, qty: receive.value[ref + index] })
}
const changedRate = computed(() => {
  const current = p.board?.rates[calendarCode.value]
  return (
    !unified.value &&
    !!calendarCode.value &&
    (setup.value !== current?.[0] || wash.value !== current?.[1])
  )
})
const rateError = computed(() => {
  if (!changedRate.value) return ''
  if (
    !/^[0-9]{1,4}(?:\.\d{1,2})?A$/.test(calendarCode.value) ||
    !Number.parseFloat(calendarCode.value)
  )
    return '请填写有效机安，例如 12A。'
  if (![setup.value, wash.value].every((n) => n != null && n > 0 && Number.isFinite(n)))
    return '请补齐转模和转色分钟数，两项都应大于 0。'
  return ''
})
function saveCalendar() {
  if (rateError.value) return
  const daysOff = days.value.split(/[，,\s]+/).filter(Boolean)
  void p.action('calendar', {
    daysOff,
    anchor: anchor.value,
    ...(changedRate.value
      ? { rating: calendarCode.value, setup: setup.value, wash: wash.value }
      : {}),
  })
}
</script>
<template>
  <template v-if="mode === '日历' && board"
    ><div class="ic-body">
      <label
        >北京时间排期起点（清空后使用当前时间）<input type="datetime-local" v-model="anchor"
      /></label>
      <label
        >休息生产日（用逗号分隔，08:00 至次日 08:00）<input v-model="days" placeholder="2026-12-25"
      /></label>
      <details :open="!!initialRating">
        <summary>转模与转色标准</summary>
        <div class="ic-form">
          <label
            >机安
            <input v-model="rating" list="ic-ratings" placeholder="选择或输入机安" />
            <datalist id="ic-ratings">
              <option v-for="(_, k) in board.rates" :key="k" :value="k" />
            </datalist>
          </label>
          <template v-if="calendarCode && !unified">
            <label>转模分钟<input v-model.number="setup" type="number" min="0" step="any" /></label>
            <label>转色分钟<input v-model.number="wash" type="number" min="0" step="any" /></label>
          </template>
        </div>
        <p v-if="unified">
          10A 四厂统一，转模 {{ format(setup) }} 分钟，转色 {{ format(wash) }} 分钟。
        </p>
        <p v-else>按工模机安自动计算。只改一单时，在订单编辑中调整准备时间。</p>
      </details>
    </div>
    <footer>
      <small v-if="rateError" role="alert" class="risk">{{ rateError }}</small>
      <button class="ic-btn primary" :disabled="busy || !!rateError" @click="saveCalendar">
        保存并重算
      </button>
    </footer></template
  >
  <main v-else-if="mode === '外发跟踪' && board" class="ic-paper ic-scroll">
    <div class="ic-tools ic-floor-tools">
      <h2>模具交接与收货</h2>
      <small>在排单页点击工模，选择「外发」发起。</small>
    </div>
    <div v-if="!board.shipments.length" class="ic-empty">暂无发出或承接的模具</div>
    <section v-for="s in board.shipments" :key="s.id" class="ic-floor">
      <h3>
        {{ s.tool }}　{{ plants[s.origin] }} → {{ plants[s.target] || '湖南' }}　{{ s.state }}
        <small>发出 {{ time(s.sent) }}　预计交回 {{ s.due || '待定' }}</small>
      </h3>
      <div class="ic-line" v-for="x in s.lines" :key="x.id">
        <b>{{ x.bill }}　{{ x.name }}</b
        ><span>发出时 {{ format(x.left) }} 啤</span
        ><span>{{
          s.target === 'hunan'
            ? '外厂进度未知'
            : s.state === '在途'
              ? '等待接模'
              : '累计已啤 ' +
                format(
                  board.rows.find((r) => r.id === x.id || (r.sourceId === x.id && r.loan === s.id))
                    ?.done,
                )
        }}</span>
        <button
          v-if="readyToSettle.has(s.id + ':' + x.id)"
          class="ic-btn"
          :disabled="busy"
          @click="emit('settle', x.id)"
        >
          结清外发
        </button>
      </div>
      <div class="ic-line" v-for="(item, i) in s.items" :key="i">
        <span>{{ item.name }} · 收回 {{ item.received }} / {{ item.qty }} {{ item.unit }}</span
        ><span v-if="item.received === item.qty">已收齐</span>
        <div
          v-else-if="s.origin === factory && !['在途', '已撤回'].includes(s.state)"
          class="ic-inline"
        >
          <input
            class="ic-small"
            v-model.number="receive[s.id + i]"
            type="number"
            min="1"
            aria-label="实收数量"
          /><button class="ic-btn" :disabled="busy" @click="send('receive', s.id, i)">
            登记收货
          </button>
        </div>
      </div>
      <p v-for="(x, i) in s.receipts" :key="i">
        {{ time(x.stamp) }}　{{ x.actor }} 收到 {{ s.items[x.index]?.name }}
        {{ x.qty }}
        {{ s.items[x.index]?.unit }}
      </p>
      <div class="ic-inline">
        <button
          v-if="factory === s.target && s.state === '在途'"
          class="ic-btn primary"
          @click="send('accept', s.id)"
        >
          确认收到模具
        </button>
        <button
          v-if="factory === s.target && s.state === '已接模'"
          class="ic-btn"
          @click="send('return', s.id)"
        >
          发起还模
        </button>
        <button
          v-if="factory === s.origin && ['外厂', '在途', '归还中'].includes(s.state)"
          class="ic-btn"
          @click="send('arrive', s.id)"
        >
          {{ s.state === '在途' ? '撤回未接交接' : '确认模具已回厂' }}
        </button>
      </div>
    </section>
  </main>
  <main v-else-if="board" class="ic-paper">
    <div class="ic-tools">
      <div class="ic-switch">
        <button v-for="v in dataPages" :key="v" :class="{ on: page === v }" @click="page = v">
          {{ v }}
        </button>
      </div>
      <button
        v-if="page === '机台'"
        class="ic-btn"
        :disabled="!board.machines.length"
        @click="emit('labels', picked)"
      >
        <QrCode />机台二维码
      </button>
      <input
        v-if="page !== '工模资料'"
        v-model="q"
        placeholder="输入机号或模号搜索"
        aria-label="查找基础资料"
      />
    </div>
    <div v-if="page === '工模资料'" class="ic-scroll ic-body">
      <CatalogPanel :board="board" :action="action" :busy="busy" @refresh="saved" />
    </div>
    <div v-if="page === '机台'" class="ic-machine-import" :class="{ expanded: batch }">
      <DataWorkbook type="machines" :board="board" @saved="saved" @preview="batch = $event" />
    </div>
    <div v-if="page === '原表待核'" class="ic-scroll ic-body">
      <div class="ic-inline">
        <div class="ic-switch">
          <button
            v-for="g in issueGroups"
            :key="g.name"
            :class="{ on: g.name === issueFilter }"
            :aria-pressed="g.name === issueFilter"
            @click="issueFilter = g.name"
          >
            {{ g.name }} {{ g.count }}
          </button>
        </div>
        <small>同一行可能有多个问题。缺需啤数的行只供核对，未计入排期。</small>
      </div>
      <p v-if="!matchingIssues.length">没有匹配的原表记录。</p>
      <div class="ic-line ic-issue" v-for="a in matchingIssues" :key="a.row">
        <b>第 {{ a.row }} 行</b
        ><span
          >{{ a.machine || '未填机号' }} · {{ a.bill || '未填单号'
          }}<small>{{ a.mold }} · {{ a.name }}</small></span
        ><span class="warn">{{ a.flags.join('、') }}</span>
        <button
          v-if="a.id"
          class="ic-btn"
          @click="emit('detail', board.rows.find((r) => r.id === a.id)!)"
        >
          核对
        </button>
      </div>
    </div>
    <div v-else-if="page !== '工模资料' && !batch" class="ic-split">
      <aside class="ic-scroll">
        <button class="ic-line" @click="select('')">＋ 新增{{ page }}</button>
        <template v-if="page === '机台'"
          ><button
            v-for="m in rows"
            :key="m.id"
            class="ic-line"
            :class="{ on: picked === m.id }"
            @click="select(m.id)"
          >
            <b>{{ m.id }}</b
            ><span>{{ m.workshop }} · {{ m.rating }}　{{ m.kind }}</span>
          </button></template
        >
        <template v-if="page === '实物模具'"
          ><button
            v-for="[k, t] in tools"
            :key="k"
            class="ic-line"
            :class="{ on: picked === k }"
            @click="select(k)"
          >
            {{ k }}<small>{{ t.away ? '外发中' : t.loan ? '承接' : '本厂' }}</small>
          </button></template
        >
      </aside>
      <div class="ic-body">
        <h3>
          {{ page === '实物模具' ? '登记独立实物或复模' : picked || '新增' + page }}
        </h3>
        <div v-if="outdated" role="alert" class="ic-alert">
          排期版本已更新，当前输入已保留。请重新选择资料，核对最新记录后再保存。
        </div>
        <p v-if="page === '机台'">
          多项材料、模号用逗号分隔。仅可生产材料按完整名称匹配，明确禁用的条件优先。{{
            machine?.changedAt ? '最近调整 ' + machine.changedAt + ' · ' + machine.changedBy : ''
          }}
        </p>
        <div v-for="check in checks" :key="check.resin" class="ic-machine-check">
          <span
            >备注待核 · {{ check.note
            }}<small
              >属实可填入禁用材料，核对限制原因后保存。若为误记，请修正机台特性和限制原因。</small
            ></span
          >
          <button
            type="button"
            class="ic-btn"
            :disabled="busy || outdated || listed(check.resin)"
            @click="addBan(check.resin)"
          >
            {{ listed(check.resin) ? '已填入' : '填入禁用材料' }} {{ check.resin }}
          </button>
        </div>
        <p v-if="machine && board.mounted?.[machine.id]">
          现场在机　<b>{{ board.mounted[machine.id]?.tool || '已下模' }}</b
          >　由换模员确认更新
        </p>
        <div class="ic-form">
          <label v-if="page === '机台'"
            >机台抽芯能力
            <select aria-label="机台抽芯能力" v-model="draft.core">
              <option :value="null">尚未确认</option>
              <option :value="true">有抽芯功能</option>
              <option :value="false">无抽芯功能</option>
            </select>
          </label>
          <label v-for="(label, k) in keys" :key="k"
            >{{ label }}
            <input
              v-model="draft[k]"
              :type="k === 'available' ? 'datetime-local' : 'text'"
              :disabled="
                !!picked &&
                (k === 'id' ||
                  (['tool', 'color', 'powder'].includes(k) &&
                    !!((board.releases && machine?.tool) || board.mounted?.[picked])))
              "
            />
          </label>
        </div>
        <div v-if="page === '机台'" class="ic-inline">
          <label><input v-model="draft.stopped" type="checkbox" />停用机台</label>
        </div>
        <button class="ic-btn primary" :disabled="busy || outdated" @click="save">
          保存{{ page }}
        </button>
        <section v-if="releasable.length">
          <h3>{{ picked }} · 跨厂移交</h3>
          <p>仅在实物已离机、准备交给其他厂区时操作。日常完工无需归档。</p>
          <p v-if="outstandingRelease.length" class="ic-alert" role="alert">
            原发布任务将从现场撤下，请核对数量。{{ outstandingRelease.join('，') }}
          </p>
          <details>
            <summary>本厂有 {{ releasable.length }} 条完工记录占用此实物</summary>
            <div class="ic-line" v-for="r in releasable" :key="r.id">
              <span>{{ r.machine }} · {{ r.bill }} · {{ r.name }}</span>
              <b>已啤 {{ format(r.done) }} 啤</b>
            </div>
          </details>
          <button class="ic-btn" :disabled="busy || outdated" @click="releaseTool">
            归档并释放排期占用
          </button>
        </section>
      </div>
    </div>
  </main>
</template>
