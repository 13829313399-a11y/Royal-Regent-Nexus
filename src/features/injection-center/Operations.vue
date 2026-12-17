<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  api,
  plants,
  time,
  format,
  coreOptions,
  type CoreRequirement,
  type Action,
  type Board,
  type Floor,
  type Line,
} from './model'
import { http } from '@/lib/http'
const p = defineProps<{
  board?: Board
  factory: string
  floor?: Floor
  mode: string
  action: Action
  busy: boolean
}>()
const emit = defineEmits<{ error: [e: unknown]; detail: [r: Line] }>()
const page = ref('机台'),
  q = ref(''),
  draft = ref<Record<string, string | boolean | null>>({ core: null }),
  initialValues = ref<Record<string, string | boolean | null>>({ core: null }),
  formVersion = ref(p.board?.version),
  picked = ref(''),
  mst = ref<
    {
      mold: string
      fields: Record<string, Array<string | number>>
      source: string
      coreRequirement: CoreRequirement
      coreEvidence: string
    }[]
  >([])
const receive = ref<Record<string, number>>({})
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
      [a.machine, a.bill, a.mold, a.name].join(' ').toLowerCase().includes(q.value.trim().toLowerCase()),
  ),
)

const days = ref(p.board?.daysOff.join('，') || ''),
  anchor = ref(p.board?.anchor || ''),
  rating = ref('10A')
const setup = ref<number>(),
  wash = ref<number>()
watch(
  rating,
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
  allow: '核准模号',
  forbid: '禁用模号',
  available: '可用时间',
  tool: '当前实物模具',
  color: '当前颜色',
  powder: '当前色粉',
}
const catalog: Record<string, string> = {
  mold: '模号',
  name: '名称',
  rating: '机安',
  arm: '机械手',
  fixture: '夹具',
  material: '用料',
  weight: '整啤净重(g)',
  price: '单价/啤',
  target: '日产量',
  limits: '工艺备注',
}
const keys = computed<Record<string, string>>(() =>
  page.value === '机台'
    ? options
    : page.value === '工模资料'
      ? catalog
      : { mold: '工模编号', tool: '实物编号（每副唯一）' },
)
const machine = computed(() => p.board?.machines.find((m) => m.id === picked.value))
const selectedMaster = computed(() => mst.value.find((x) => x.mold === picked.value))
const filteredMolds = ref('')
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
const groups = computed(() =>
  [...new Set(p.floor?.rows.map((x) => x.machine))].filter((m) =>
    m.toLowerCase().includes(q.value.toLowerCase()),
  ),
)
const outdated = computed(() => formVersion.value !== p.board?.version)
let seq = 0
async function search() {
  const id = ++seq
  if (page.value === '工模资料')
    try {
      const r = await http.get(api(p.factory) + '/master', {
        params: { q: q.value, core: filteredMolds.value || undefined },
      })
      if (seq === id) mst.value = r.data
    } catch (e) {
      emit('error', e)
    }
}
watch(page, () => {
  q.value = ''
  select('')
  void search()
})
watch([q, filteredMolds], search)
watch(
  () => p.board?.version,
  () => {
    if (
      !picked.value &&
      !Object.keys(draft.value).some((k) => draft.value[k] !== initialValues.value[k])
    )
      formVersion.value = p.board?.version
    mst.value = []
    void search()
  },
)
function select(code: string) {
  formVersion.value = p.board?.version
  picked.value = code
  draft.value =
    page.value === '机台'
      ? { core: null }
      : page.value === '工模资料'
        ? { coreRequirement: '尚未确认' }
        : {}
  initialValues.value = { ...draft.value }
  if (!code) return
  if (page.value === '机台') {
    const existing = p.board?.machines.find((m) => m.id === code)
    for (const k of [...Object.keys(options), 'core', 'stopped']) {
      const x = existing && Reflect.get(existing, k)
      if (x != null) draft.value[k] = x
    }
  } else if (page.value === '工模资料') {
    const row = mst.value.find((x) => x.mold === code)
    draft.value.mold = code
    for (const [k, v] of Object.entries(row?.fields || {}))
      if (v.length === 1) draft.value[k] = String(v[0])
    draft.value.coreRequirement = row?.coreRequirement || '尚未确认'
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
    if (!picked.value && p.board?.machines.some((m) => m.id === String(draft.value.id || '').trim())) {
      emit('error', '此机号已存在，请在左侧选中后编辑。')
      return
    }
    values.id = draft.value.id
    if (['ban', 'only', 'forbid', 'stopped'].some((k) => k in values))
      values.reason = draft.value.reason || ''
  }
  if (page.value === '工模资料') {
    if (
      values.coreRequirement &&
      !window.confirm(
        '将本厂工模 ' +
          mold +
          ' 的抽芯要求设为“' +
          values.coreRequirement +
          '”？同模订单将重新检查机台适配。',
      )
    )
      return
  }
  const ok =
    page.value === '机台'
      ? await p.action('machine', { values })
      : page.value === '工模资料'
        ? await p.action('master', { mold, values })
        : await p.action('tool', draft.value)
  if (ok) {
    select('')
    void search()
  }
}
function send(kind: string, ref: string, index = 0) {
  if (window.confirm('确认登记本次交接？'))
    void p.action(kind, { ref, index, qty: receive.value[ref + index] })
}
function saveCalendar() {
  const daysOff = days.value.split(/[，,\s]+/).filter(Boolean)
  void p.action('calendar', {
    daysOff,
    anchor: anchor.value,
    rating: setup.value || wash.value ? rating.value : '',
    setup: setup.value,
    wash: wash.value,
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
      <h3>默认转模与转色时长</h3>
      <div class="ic-form">
        <label
          >机安<input v-model="rating" list="ic-ratings" /><datalist id="ic-ratings">
            <option v-for="(_, k) in board.rates" :key="k">{{ k }}</option>
          </datalist></label
        >
        <label>转模分钟<input v-model.number="setup" type="number" min="0" /></label
        ><label>转色分钟<input v-model.number="wash" type="number" min="0" /></label>
      </div>
      <p>按需填写同一机安的两项默认值。仅调整一单可到订单编辑中设置。</p>
    </div>
    <footer><button class="ic-btn primary" @click="saveCalendar">保存并重算</button></footer></template
  >
  <main v-else-if="mode === '换模安排'" class="ic-paper ic-scroll">
    <div class="ic-tools ic-floor-tools">
      <h2>现场换模安排</h2>
      <span v-if="floor?.version">已发布 V{{ floor.version }} · {{ time(floor.stamp) }}</span
      ><span v-if="floor?.version">最近确认 {{ time(floor.updated) }}</span>
      <div class="ic-spacer" />
      <input v-model="q" placeholder="查找机台" aria-label="查找机台" />
    </div>
    <div v-if="!floor || !groups.length" class="ic-empty">
      {{ floor?.version ? '没有匹配的安排' : floor ? '尚无已发布安排' : '读取发布版本…' }}
    </div>
    <div v-if="floor?.held?.length" role="alert" class="ic-alert danger">
      机台或工模要求已变更，{{ floor.held.join('、') }} 的冲突任务及后续安排已撤下，请联系排单员。
    </div>
    <section v-for="m in groups" :key="m" class="ic-floor">
      <h3>{{ m }} 机</h3>
      <div
        v-for="(r, i) in floor?.rows.filter((x) => x.machine === m)"
        :key="r.id"
        class="ic-floor-line"
      >
        <strong
          >{{
            r.left <= 0
              ? '已完工'
              : i === floor?.rows.filter((x) => x.machine === m).findIndex((x) => x.left > 0)
                ? '当前'
                : '后续'
          }}
          · {{ r.change }}</strong
        >
        <div>
          <b>{{ r.tool }}　{{ r.name }}</b
          ><small
            >{{ r.bill }} · {{ r.color }} {{ r.powder }} · {{ r.material }}　{{ r.arm }}
            {{ r.fixture }}</small
          ><small v-if="r.coreRequirement === '需要抽芯'" class="warn">需要抽芯</small
          ><small>{{ r.note }}</small>
        </div>
        <div>
          准备 {{ time(r.prepare) }} · {{ r.setup }} 分钟<small
            >开工 {{ time(r.start) }}　完工 {{ time(r.end) }}</small
          >
        </div>
        <div>
          {{ format(r.done) }} / {{ format(r.qty) }} 啤 <small>欠 {{ format(r.left) }} 啤</small>
          <div
            class="ic-bar"
            role="progressbar"
            aria-label="任务生产进度"
            :aria-valuemax="r.qty"
            :aria-valuenow="Math.min(r.qty, r.done)"
          >
            <i :style="{ width: Math.min(100, (r.done * 100) / r.qty) + '%' }" />
          </div>
        </div>
      </div>
    </section>
  </main>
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
      </div>
      <div class="ic-line" v-for="(item, i) in s.items" :key="i">
        <span>{{ item.name }} · 收回 {{ item.received }} / {{ item.qty }} {{ item.unit }}</span
        ><span v-if="item.received === item.qty">已收齐</span>
        <div v-else-if="s.origin === factory && !['在途', '已撤回'].includes(s.state)" class="ic-inline">
          <input
            class="ic-small"
            v-model.number="receive[s.id + i]"
            type="number"
            min="1"
            aria-label="实收数量"
          /><button class="ic-btn" :disabled="busy" @click="send('receive', s.id, i)">登记收货</button>
        </div>
      </div>
      <p v-for="(x, i) in s.receipts" :key="i">
        {{ time(x.stamp) }}　{{ x.actor }} 收到 {{ s.items[x.index]?.name }} {{ x.qty }}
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
      <input v-model="q" placeholder="输入机号或模号搜索" aria-label="查找基础资料" />
      <select v-if="page === '工模资料'" v-model="filteredMolds" aria-label="按抽芯要求筛选">
        <option value="">全部抽芯要求</option>
        <option v-for="v in coreOptions" :key="v">{{ v }}</option>
      </select>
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
    <div v-else class="ic-split">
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
        <template v-if="page === '工模资料'"
          ><button
            v-for="m in mst"
            :key="m.mold"
            class="ic-line"
            :class="{ on: picked === m.mold }"
            @click="select(m.mold)"
          >
            <span
              >{{ m.mold }}<small>{{ m.fields.name?.[0] }}</small></span
            >
            <span
              class="ic-need"
              :class="{
                known: m.coreRequirement === '需要抽芯',
                unknown: m.coreRequirement === '尚未确认',
              }"
              >{{ m.coreRequirement }}</span
            >
          </button>
          <p>最多显示前 100 个匹配模号</p></template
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
        <h3>{{ page === '实物模具' ? '登记独立实物或复模' : picked || '新增' + page }}</h3>
        <div v-if="outdated" role="alert" class="ic-alert">
          排期版本已更新，当前输入已保留。请重新选择资料，核对最新记录后再保存。
        </div>
        <p v-if="page === '机台'">
          车间名称由本厂填写。多项材料、模号用逗号分隔，明确禁用的条件优先。{{
            machine?.changedAt ? '最近调整 ' + machine.changedAt + ' · ' + machine.changedBy : ''
          }}
        </p>
        <p v-if="page === '工模资料'">
          {{ mst.find((x) => x.mold === picked)?.source }}　有多个候选的字段留空保留原值。
        </p>
        <div class="ic-form">
          <label v-if="page === '工模资料'"
            >抽芯要求
            <select aria-label="工模抽芯要求" v-model="draft.coreRequirement">
              <option v-for="v in coreOptions" :key="v">{{ v }}</option>
            </select>
            <small>{{ selectedMaster?.coreEvidence || '没有记录时请保留「尚未确认」。' }}</small>
          </label>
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
              :disabled="!!picked && (k === 'id' || (k === 'mold' && page === '工模资料'))"
            />
            <small v-if="page === '工模资料'">{{
              mst.find((x) => x.mold === picked)?.fields[k]?.join(' / ')
            }}</small></label
          >
        </div>
        <div v-if="page === '机台'" class="ic-inline">
          <label><input v-model="draft.stopped" type="checkbox" />停用机台</label>
        </div>
        <button class="ic-btn primary" :disabled="busy || outdated" @click="save">保存{{ page }}</button>
      </div>
    </div>
  </main>
</template>
