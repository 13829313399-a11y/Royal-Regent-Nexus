<script setup lang="ts">
const readValue = Reflect.get
import { computed, nextTick, ref, watch } from 'vue'
import { http } from '@/lib/http'
import {
  format,
  capability,
  type CoreRequirement,
  api,
  plants,
  labels,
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
const p = defineProps<{
  line?: Line
  day: string
  shift: string
  entries: Entry[]
  board: Board
  tab: string
  action: Action
  busy: boolean
}>()
const emit = defineEmits<{ move: [m: Move]; error: [e: unknown]; close: [] }>()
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
    initial && x.tool === initial.tool && x.left > 0 && !['已归档', '外发', '等模'].includes(x.status),
)
const ids = ref<string[]>(initial && related.includes(initial) ? [initial.id] : []),
  items = ref<Item[]>([])
const makeItem = (x: Line) => ({ line: x.id, name: x.name, unit: '件', qty: 0, received: 0 })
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
const correcting = ref({ day: p.day, shift: p.shift || p.board.shift.shift, qty: 0, note: '' })
const selectedPeriod = p.day + ' ' + (p.shift || p.board.shift.shift)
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
    a === selectedPeriod ? -1 : b === selectedPeriod ? 1 : b.localeCompare(a),
  )
})
const at = computed(() => p.board.machines.find((m) => m.id === machine.value))
const machineById = computed(() => new Map(p.board.machines.map((m) => [m.id, m])))
const candidates = computed(
  () =>
    history.value?.candidates.filter((c) => choice.value === '全部' || choice.value === c.level) || [],
)
const info = computed(() => history.value?.candidates.find((c) => c.machine === machine.value))
const otherReasons = computed(
  () => info.value?.reasons.filter((x) => x !== at.value?.limits && x !== info.value?.coreIssue) || [],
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
  'bill sku mold tool name pieces sets qty target rating kind arm fixture screw material color powder weight price due ordered setup wash note'.split(
    ' ',
  )
const original: Record<string, string> = Object.fromEntries(
  keys.map((k) => [k, String(initial ? (Reflect.get(initial, k) ?? '') : '')]),
)
const form = ref({ ...original })
const selectedFields = computed(() =>
  !initial?.loan ? keys : ['target', 'rating', 'setup', 'wash', 'note'],
)
const manualTime = ref<string>()
const timeFields = [
  { key: 'setup', label: '转模', index: 0 },
  { key: 'wash', label: '转色', index: 1 },
] as const
const orderFields = computed(() => selectedFields.value.filter((k) => k !== 'setup' && k !== 'wash'))
// Keep automatic values out of the edit payload. The server resolves the
// rate again after changes to the factory calendar or the order's rating.
const rateCode = computed(() => {
  const raw = (form.value.rating || '').trim().toUpperCase()
  // Match the explicit annotations handled by core_pull.rating_code.
  return (
    raw
      .replace(/\s+/g, '')
      .match(/^(\d+(?:\.\d+)?A)(?:模小长\/|模小长\/电热\+|两边|双\+?)?抽芯模?$/)?.[1] ?? raw
  )
})
const timings = computed(() =>
  timeFields.map((field) => {
    const standard = p.board.rates[rateCode.value]?.[field.index]
    const custom = !!form.value[field.key]?.trim()
    return {
      ...field,
      standard,
      custom,
      editable: custom || manualTime.value === field.key || standard == null,
    }
  }),
)
const preparation = computed(() => {
  const slot = r.value?.slot
  if (!slot) return '排机后按实际顺序计时'
  if (
    ['mold', 'tool', 'rating', 'color', 'powder', 'setup', 'wash'].some(
      (k) => form.value[k] !== original[k],
    )
  )
    return '保存后重新计算本单准备时间'
  const missing = slot.issues.filter((x) => x === '缺转模时长' || x === '缺转色时长')
  if (missing.length) return missing.join('、')
  return '本单' + slot.change + ' · ' + format(slot.setup) + ' 分钟'
})
async function toggleTime(key: string, editable: boolean) {
  if (editable) {
    form.value[key] = ''
    manualTime.value = undefined
  } else {
    manualTime.value = key
    await nextTick()
    document.getElementById('ic-time-' + key)?.focus()
  }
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
  () => initial && (initial.locked || ['已归档', '等模', '外发', '生产中'].includes(initial.status)),
)
const tabs = computed(() =>
  initial ? ['详情', '排机', '产量', '编辑', ...(allowed.value ? ['外发'] : [])] : ['编辑'],
)
if (!tabs.value.includes(tab.value)) tab.value = '详情'
watch(
  () => p.board.version,
  async (_, __, cleanup) => {
    if (!initial) return
    const controller = new AbortController()
    cleanup(() => controller.abort())
    history.value = undefined
    try {
      const { data } = await http.get<History>(
        api(p.board.factory) + '/history/' + encodeURIComponent(initial.id),
        { signal: controller.signal },
      )
      if (!controller.signal.aborted) history.value = data
    } catch (e) {
      if (!controller.signal.aborted) emit('error', e)
    }
  },
  { immediate: true },
)
const need = computed(() => r.value?.coreRequirement || '尚未确认')
const corePending = computed(() => need.value === '尚未确认' && at.value && at.value.core !== true)
async function confirmCore(value: CoreRequirement) {
  if (!initial || p.busy) return
  if (
    !window.confirm(
      '确认工模 ' +
        initial.mold +
        ' “' +
        value +
        '”？此选择会保存到' +
        plants[p.board.factory] +
        '的工模资料，重新核对本厂所有同模订单。',
    )
  )
    return
  if (await p.action('master', { mold: initial.mold, values: { coreRequirement: value } }))
    choice.value = '全部'
}
async function save() {
  const values = Object.fromEntries(
    selectedFields.value.filter((k) => form.value[k] !== original[k]).map((k) => [k, form.value[k]]),
  )
  if (!initial && !form.value.tool) values.tool = form.value.mold
  await p.action('order', { id: initial?.id, values })
}
function approve() {
  if (!initial || !at.value) return
  if (
    window.confirm(
      '已核对 ' + machine.value + ' 的设备特性、机安、夹具和材料，确认允许使用 ' + initial.mold + '？',
    )
  )
    void p.action('machine', {
      values: { id: machine.value, allow: [at.value.allow, initial.mold].filter(Boolean).join('，') },
    })
}
function pickMachine(id: string) {
  machine.value = id
  before.value = ''
}
function assign() {
  if (initial) emit('move', { ids: [initial.id], machine: machine.value, before: before.value })
}
</script>
<template>
  <div v-if="r" class="ic-record-id">{{ r.machine || '待排' }}　{{ r.bill }}　{{ r.mold }}</div>
  <div class="ic-switch ic-tabs">
    <button v-for="t in tabs" :key="t" :class="{ on: tab === t }" @click="tab = t">{{ t }}</button>
  </div>
  <div class="ic-body">
    <template v-if="tab === '详情' && r">
      <div class="ic-impact">
        <div v-for="k in ['qty', 'done', 'left', 'target']" :key="k">
          {{ board.labels[k] }}<b>{{ format(readValue(r, k)) }}</b>
        </div>
      </div>
      <h3>订单与工艺</h3>
      <dl class="ic-data">
        <template
          v-for="k in [
            'status',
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
            'kg',
            'value',
            'ordered',
            'due',
            'note',
            'source',
          ]"
          :key="k"
          ><dt>{{ board.labels[k] }}</dt>
          <dd>{{ format(readValue(r, k)) }}</dd></template
        >
      </dl>
      <p v-if="r.coreEvidence">抽芯依据 · {{ r.coreEvidence }}</p>
      <p v-if="r.special">{{ r.special }}</p>
      <details v-if="r.original">
        <summary>查看仓库下单原值 · {{ r.master || '未匹配' }}</summary>
        <dl class="ic-data">
          <template v-for="(x, k) in r.original" :key="k"
            ><dt>{{ board.labels[k] || k }}</dt>
            <dd>{{ format(x) }}</dd></template
          >
        </dl>
      </details>
      <h3>排期记录</h3>
      <div v-for="x in history?.logs" :key="x.version" class="ic-line">
        <b>{{ labels[x.kind] || x.kind }} · V{{ x.version }}</b
        >{{ x.actor }}　{{ time(x.stamp) }}
      </div>
      <p v-if="!history?.logs.length">暂无后续调整记录</p>
      <div v-if="r.status !== '已归档' && !r.locked" class="ic-inline">
        <button
          v-for="s in ['恢复', '生产中', '暂停', '待料', '待通知', '改模']"
          :key="s"
          class="ic-btn"
          :disabled="busy"
          @click="action('status', { ids: [r.id], status: s })"
        >
          {{ s }}
        </button>
      </div>
    </template>
    <template v-if="tab === '排机' && r">
      <h3>选择接单机台</h3>
      <div class="ic-inline">
        <select aria-label="适配等级" v-model="choice">
          <option v-for="s in ['全部', '可接', '待核', '不可接']" :key="s">{{ s }}</option>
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
        <small v-if="r.coreEvidence">{{ r.coreEvidence }}</small>
        <template v-if="need === '尚未确认'">
          <small>确认一次后，本厂同模订单共用这项资料。</small>
          <div class="ic-inline">
            <button class="ic-btn" :disabled="busy" @click="confirmCore('需要抽芯')">
              确认需要抽芯
            </button>
            <button class="ic-btn" :disabled="busy" @click="confirmCore('无需抽芯')">
              确认无需抽芯
            </button>
          </div>
        </template>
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
          :class="{ risk: info.level === '不可接', warn: info.level === '待核' }"
        >
          <b>{{ info.level }}</b
          >　{{ info.coreIssue || otherReasons.join('、') }}
        </p>
        <small v-if="info?.coreIssue && otherReasons.length"
          >其他条件　{{ otherReasons.join('、') }}</small
        >
        <button
          v-if="info?.level === '待核' && info.reasons.includes('机模组合未核准') && !info.coreIssue"
          class="ic-btn"
          @click="approve"
        >
          核准此机模搭配
        </button>
      </div>
      <label
        >插入位置<select v-model="before">
          <option value="">排到机台队尾</option>
          <option
            v-for="o in board.rows.filter(
              (x) => x.machine === machine && x.id !== r?.id && x.status !== '已归档',
            )"
            :value="o.id"
            :key="o.id"
          >
            {{ o.bill }} · {{ o.name }} 前
          </option>
        </select></label
      >
      <p v-if="r.slot?.issues.length && machine === r.machine" class="warn">
        {{ r.slot.issues.join('、') }}。<span v-if="r.slot.issues.some((x) => x.includes('时长'))"
          >在「编辑」内填写本单时长，或在排期基准中设置默认值。</span
        >
      </p>
      <h3>机台适配 · {{ candidates.length }} 台</h3>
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
            risk: m.coreIssue && machineById.get(m.machine)?.core === false && need === '需要抽芯',
          }"
          >{{ capability(machineById.get(m.machine)?.core) }}</span
        ><span>{{ listNotes(m) }}</span
        ><strong :class="{ risk: m.level === '不可接', warn: m.level === '待核' }">{{ m.level }}</strong>
      </button>
    </template>
    <template v-if="tab === '产量' && r">
      <h3>累计 {{ format(r.done) }} 啤 · 剩余 {{ format(r.left) }} 啤</h3>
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
          {{ format(sum(pendingEntries.filter((x) => x.day + ' ' + x.shift === s).map((x) => x.qty))) }}
          啤
        </p>
      </div>
      <p v-if="!groups.length">暂无已确认产量</p>
      <details v-for="([k, a], i) in groups" :open="i === 0" :key="k">
        <summary>
          {{ k }}　{{ parts(a.map((x) => x.qty)) }} = <b>{{ format(sum(a.map((x) => x.qty))) }}</b> 啤
        </summary>
        <div v-for="s in a" :key="s.id" class="ic-line">
          <b>{{ format(s.qty) }} 啤</b
          ><span
            >{{ plants[s.factory] }} · {{ s.actor }}　{{ time(s.stamp)
            }}<small>{{ s.note }}</small></span
          >
        </div>
      </details>
      <h3>补登或更正 · {{ selectedPeriod }}</h3>
      <p>输入增量。补 50 填 50，多记 50 填 -50 并说明原因。</p>
      <div class="ic-form">
        <label>生产日<input type="date" v-model="correcting.day" /></label
        ><label
          >班次<select v-model="correcting.shift">
            <option>白班</option>
            <option>夜班</option>
          </select></label
        >
        <label>本次增减<input type="number" v-model.number="correcting.qty" /></label
        ><label>原因<input v-model="correcting.note" /></label>
      </div>
    </template>
    <template v-if="tab === '编辑'">
      <p v-if="locked" class="warn">当前状态请先解锁、暂停生产或恢复订单。</p>
      <p>
        抽芯要求由工模资料统一维护。<span v-if="r && form.mold === r.mold">当前为「{{ need }}」。</span>
      </p>
      <div class="ic-form ic-order-fields">
        <label v-for="k in orderFields" :key="k"
          >{{ board.labels[k] }}
          <select v-if="k === 'tool' && shelf.length" v-model="form[k]">
            <option v-for="s in shelf" :key="s">{{ s }}</option>
          </select>
          <input
            v-else
            :disabled="!!locked"
            v-model="form[k]"
            :type="['due', 'ordered'].includes(k) ? 'date' : 'text'"
            :placeholder="k === 'tool' ? '默认使用模号' : ''"
        /></label>
      </div>
      <section class="ic-timing" aria-label="转模与转色时间">
        <div class="ic-timing-head">
          <b>{{ rateCode ? '工模机安 ' + rateCode : '机安未填写' }}</b>
          <span aria-live="polite">{{ preparation }}</span>
        </div>
        <div class="ic-form">
          <div v-for="field in timings" :key="field.key" class="ic-timing-field">
            <div>
              <label :for="'ic-time-' + field.key">{{ field.label }}时间（分钟）</label>
              <button
                type="button"
                v-if="!locked && field.standard != null"
                :disabled="busy"
                :aria-label="(field.editable ? '恢复自动' : '调整本单') + field.label + '时间'"
                @click="toggleTime(field.key, field.editable)"
              >
                {{ field.editable ? '恢复自动' : '调整' }}
              </button>
            </div>
            <div class="ic-minutes">
              <input
                v-if="field.editable"
                :id="'ic-time-' + field.key"
                :disabled="!!locked"
                v-model="form[field.key]"
                inputmode="decimal"
                :placeholder="field.standard == null ? '待补时长' : '标准 ' + format(field.standard)"
              />
              <input v-else :id="'ic-time-' + field.key" readonly :value="field.standard" />
              <small :class="{ warn: field.editable }">{{
                field.custom ? '本单临时' : field.editable ? '试算' : '自动'
              }}</small>
            </div>
          </div>
        </div>
        <small v-if="!rateCode">填写工模机安后自动匹配参考时间。</small>
        <small v-else-if="timings.some((x) => x.standard == null)" class="warn"
          >缺少 {{ rateCode }} 的标准时长。可临时填写试算，发布前请补齐「排期基准」。</small
        >
        <small v-else-if="timings.some((x) => x.editable)"
          >调整只用于本单，清空并保存后恢复自动取值。</small
        >
        <small v-else
          >按工模机安自动取值。换模、换色分别计时。模具、颜色和色粉号都不变时，续啤计 0 分钟。</small
        >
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
          {{ x.bill }} · {{ x.name }} <button @click="items.push(makeItem(x))">＋ 胶件</button>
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
  <footer>
    <button class="ic-btn" @click="emit('close')">关闭</button>
    <button v-if="r && tab === '详情'" class="ic-btn primary" @click="tab = '排机'">查看可接机台</button>
    <template v-if="r && tab === '排机'"
      ><button class="ic-btn" :disabled="busy" @click="emit('move', { ids: [r.id], machine: '' })">
        推荐插位</button
      ><button
        class="ic-btn primary"
        :disabled="busy || !machine || !info || info.level === '不可接'"
        @click="assign"
      >
        预览试排
      </button></template
    >
    <button
      v-if="r && tab === '产量'"
      class="ic-btn primary"
      :disabled="busy || !correcting.qty"
      @click="action('progress', { entries: [{ ...correcting, id: r.id }] })"
    >
      确认增减 {{ correcting.qty }} 啤
    </button>
    <button v-if="tab === '编辑'" class="ic-btn primary" :disabled="busy || !!locked" @click="save">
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
