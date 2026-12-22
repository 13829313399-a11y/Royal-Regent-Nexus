<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  MoveRight,
  ChevronDown,
  Check,
  Undo2,
  SlidersHorizontal,
  RotateCcw,
  ChartGantt,
  Rows3,
  CircleCheck,
} from '@lucide/vue'
import type { Board } from './model'
import { paceDate, paceLabels } from './pace'
import {
  restoredKits,
  type JointChange,
  type JointPick,
  type JointPreview,
  type JointReceipt,
} from './joint'
import JointTracks from './JointTracks.vue'

const p = defineProps<{
  board: Board
  auto?: JointPreview
  plan?: JointPreview
  selection?: JointPick[]
  receipt?: JointReceipt
  more: boolean
  continuing: boolean
  problem: string
  computing: boolean
  stale: boolean
  blocked: boolean
  busy: boolean
  action: (kind: string, payload: Record<string, unknown>) => Promise<boolean>
}>()
const emit = defineEmits<{
  recalculate: [picks?: JointPick[]]
  refresh: []
  close: []
  home: []
  next: []
  previous: []
}>()
const editing = ref(false)
const tracks = ref(false)
const body = ref<HTMLDivElement>()
watch([editing, tracks, () => p.board, () => p.continuing], () => {
  if (body.value) body.value.scrollTop = 0
})
const expanded = ref(new Set<string>())
function toggleKit(bill: string) {
  if (expanded.value.has(bill)) expanded.value.delete(bill)
  else expanded.value.add(bill)
}
const submitted = ref<'adopt' | 'undo'>()
const undone = ref(false)
const rows = computed(() => new Map(p.board.rows.map((r) => [r.id, r])))
const labels = computed(() => paceLabels(p.board.rows))
const name = (id: string) => rows.value.get(id)?.name || rows.value.get(id)?.mold || '未命名胶件'
const unique = (id: string) =>
  [rows.value.get(id)?.bill, name(id), rows.value.get(id)?.mold, labels.value.get(id)]
    .filter(Boolean)
    .join(' · ')
const fmt = (s?: string | null, clock = true) =>
  paceDate(s ?? undefined, p.board.pace?.through || p.board.at, clock)
// The solver may insert the tail first. Share the final queue order across
// views, without changing the server's replay or receipt order.
function byPlacement(a: JointChange, b: JointChange) {
  return a.machine.localeCompare(b.machine, 'zh-CN', { numeric: true }) || a.rank - b.rank
}
function byBill(plan?: JointPreview) {
  if (!plan) return []
  return plan.bills
    .filter((bill) => bill.changed.length)
    .map((bill) => ({
      bill,
      parts: plan.changes.filter((c) => bill.changed.includes(c.id)).sort(byPlacement),
    }))
}
const groups = computed(() => byBill(p.plan))
const changes = computed(() => {
  if (!p.receipt) return groups.value.flatMap((g) => g.parts)
  const bill = (id: string) => rows.value.get(id)?.bill ?? ''
  return [...p.receipt.changes].sort(
    (a, b) => bill(a.id).localeCompare(bill(b.id), 'zh-CN', { numeric: true }) || byPlacement(a, b),
  )
})
const timeline = computed(() => p.plan && { ...p.plan, changes: changes.value })
const options = computed(() => {
  // Keep controls in place while a manual choice triggers recalculation.
  const automatic = byBill(p.auto).flatMap((g) => g.parts)
  const order = new Map(automatic.map((c, n) => [c.id, n]))
  return [...(p.auto?.options ?? [])].sort(
    (a, b) => (order.get(a.id) ?? order.size) - (order.get(b.id) ?? order.size),
  )
})
const selected = computed<JointPick[]>(
  () => p.selection ?? p.auto?.changes.map(({ id }) => ({ id, machine: '' })) ?? [],
)
const pins = computed(() => new Map(selected.value.map((x) => [x.id, x.machine])))
const assigned = computed(() => new Map(p.plan?.changes.map((c) => [c.id, c.machine])))
const canTune = computed(() => options.value.some((x) => x.machines.length))
const ready = computed(() => !p.busy && !p.blocked && !p.computing && !p.stale)
const saved = computed(() => (p.plan ? restoredKits(p.plan) : 0))
const left = computed(() => p.plan?.bills.flatMap((b) => b.remaining) ?? [])
const remaining = computed(() =>
  left.value.map((id) => {
    const days = p.plan?.remainingDays[id]
    const why =
      p.plan?.reasons[id] ||
      (p.selection && !pins.value.has(id)
        ? '未选入本组'
        : options.value.some((o) => o.id === id && o.machines.length)
          ? '未纳入本组，可单独试排'
          : '本轮未找到可用机位')
    return { id, days, why }
  }),
)
const prepared = computed(() => {
  const m = p.plan?.saved ?? 0
  return m ? (m > 0 ? '减少' : '增加') + ' ' + Math.abs(m) + ' 分钟换模换色' : '换模换色总时长不变'
})
watch(
  () => p.board,
  () => {
    expanded.value.clear()
    editing.value = tracks.value = undone.value = false
  },
)
function choose(id: string, machine: string | undefined) {
  const next = new Map(pins.value)
  if (machine === undefined) next.delete(id)
  else next.set(id, machine)
  emit(
    'recalculate',
    Array.from(next, ([id, machine]) => ({ id, machine })),
  )
}
function showTracks() {
  tracks.value = true
  editing.value = false
}
function tune() {
  tracks.value = false
  editing.value = !editing.value
}
async function adopt() {
  if (!ready.value || !p.plan?.offer.length || !p.plan.changes.length) return
  submitted.value = 'adopt'
  undone.value = false
  try {
    await p.action('joint-adopt', {
      through: p.plan.through,
      offer: p.plan.offer,
      ...(p.selection ? { selection: p.selection } : {}),
    })
  } finally {
    submitted.value = undefined
  }
}
async function undo() {
  if (!ready.value || !p.receipt) return
  submitted.value = 'undo'
  try {
    undone.value = await p.action('joint-undo', {
      through: p.receipt.through,
      receipt: p.receipt.changes.map((c) => c.id),
    })
  } finally {
    submitted.value = undefined
  }
}
</script>

<template>
  <div ref="body" class="ic-body ij-body">
    <div v-if="stale" class="ij-empty" role="status">
      排期、班次或工模资料已变化，请刷新后核对。
      <button class="ic-btn" :disabled="busy" @click="emit('refresh')">刷新排期</button>
    </div>
    <div v-else-if="blocked" class="ij-empty" role="status">
      请先处理未提交的产量，系统会按确认后的欠数重新试排。
    </div>
    <template v-else-if="receipt">
      <div class="ij-saved" role="status">
        <CircleCheck />
        <div>
          <strong>已将 {{ changes.length }} 条调整写入草稿</strong>
          <span
            >现场仍按已发布排期执行<span v-if="receipt.saved">
              · 预计 {{ receipt.saved }} 单恢复按期齐套</span
            ></span
          >
        </div>
      </div>
      <div class="ij-head ij-grid">
        <span>已调整的胶件</span><span>原机台</span><span></span><span>当前机台</span
        ><span>预计入库</span>
      </div>
      <div v-for="c in changes" :key="c.id" class="ij-row ij-grid">
        <div class="ij-id">
          <b>{{ name(c.id) }}</b
          ><small>{{ rows.get(c.id)?.bill }} · {{ rows.get(c.id)?.mold }}</small
          ><small v-if="labels.get(c.id)">{{ labels.get(c.id) }}</small>
        </div>
        <div class="ij-was">{{ c.from }} · 第 {{ c.fromRank }} 位</div>
        <MoveRight class="ij-arrow" />
        <div class="ij-now">
          <b>{{ c.machine }} · 第 {{ c.rank }} 位</b>
        </div>
        <div class="ij-kit">
          <span>{{ fmt(c.stock) }}</span
          ><small class="ij-ok">按期</small>
        </div>
      </div>
      <p>继续调整或发布前，可一次撤销本组。交班、工模资料或排期更新后请按最新草稿核对。</p>
      <button v-if="more" class="ic-order-link" :disabled="busy" @click="emit('next')">
        继续试排剩余风险 <MoveRight />
      </button>
    </template>
    <template v-else>
      <button v-if="continuing" class="ic-order-link" :disabled="busy" @click="emit('previous')">
        返回上组调整
      </button>
      <div v-if="undone" class="ij-reverted" role="status"><Check /> 已撤销本组，草稿已恢复。</div>
      <div v-if="auto" class="ij-switches">
        <div class="ic-switch" role="group" aria-label="试排对照方式">
          <button :class="{ on: !tracks }" :aria-pressed="!tracks" @click="tracks = false">
            <Rows3 /> 订单对照
          </button>
          <button
            :class="{ on: tracks }"
            :aria-pressed="tracks"
            :disabled="!changes.length"
            @click="showTracks"
          >
            <ChartGantt /> 机台时间轴
          </button>
        </div>
        <button
          v-if="canTune"
          class="ij-tune"
          :class="{ active: editing || selection }"
          :aria-expanded="editing"
          :disabled="busy"
          @click="tune"
        >
          <SlidersHorizontal />{{
            editing ? '收起选择' : selection ? '已选 ' + selection.length + ' 条' : '调整选择'
          }}
        </button>
      </div>
      <div v-if="editing && auto" class="ij-editor">
        <div class="ij-pick-summary">
          <span>只排勾选的明细，未指定机台的自动搭配。每组最多 {{ auto.limit }} 条。</span>
          <button :disabled="busy || !selection" @click="emit('recalculate')">
            <RotateCcw />恢复自动
          </button>
        </div>
        <div class="ij-picks">
          <div v-for="o in options" :key="o.id" class="ij-pick">
            <label>
              <input
                type="checkbox"
                :aria-label="'试排 ' + unique(o.id)"
                :checked="pins.has(o.id)"
                :disabled="
                  busy || !o.machines.length || (!pins.has(o.id) && pins.size >= auto.limit)
                "
                @change="choose(o.id, ($event.target as HTMLInputElement).checked ? '' : undefined)"
              />
              <span
                ><b>{{ name(o.id) }}</b> {{ rows.get(o.id)?.bill }} · {{ rows.get(o.id)?.mold }}
                {{ labels.get(o.id) }}</span
              >
            </label>
            <span>{{ rows.get(o.id)?.machine }} <MoveRight /></span>
            <select
              :aria-label="unique(o.id) + ' 的目标机台'"
              :disabled="busy || !pins.has(o.id)"
              :value="pins.get(o.id) ?? ''"
              @change="choose(o.id, ($event.target as HTMLSelectElement).value)"
            >
              <option value="">
                {{
                  !o.machines.length
                    ? '暂无机位'
                    : assigned.has(o.id) && !pins.get(o.id)
                      ? '自动 · ' + assigned.get(o.id)
                      : '自动选机'
                }}
              </option>
              <option v-for="m in o.machines" :key="m" :value="m">{{ m }}</option>
            </select>
            <button
              :disabled="busy || !o.machines.length"
              :aria-label="'只调 ' + unique(o.id)"
              @click="emit('recalculate', [{ id: o.id, machine: pins.get(o.id) ?? '' }])"
            >
              只调这条
            </button>
          </div>
        </div>
      </div>
      <div v-if="computing" class="ij-empty" role="status">正在核对全厂机台和交期…</div>
      <div v-else-if="problem" class="ij-empty" role="alert">
        {{ problem }}
        <button class="ic-btn" :disabled="busy" @click="emit('recalculate', selection)">
          重新试排
        </button>
      </div>
      <div v-else-if="selection && !changes.length" class="ij-empty" role="status">
        {{
          selection.length
            ? '当前组合未找到能全部按期、且不影响其他明细的排法。可取消指定机台或减少勾选。'
            : '至少选择一条要调整的明细。'
        }}
        <button v-if="!editing" class="ic-btn" :disabled="busy" @click="emit('recalculate')">
          恢复自动
        </button>
      </div>
      <div v-else-if="!plan" class="ij-empty" role="status">最新排期暂无需要联合试排的明细。</div>
      <template v-else>
        <div v-if="changes.length" class="ij-outcome" role="status">
          <strong v-if="saved"
            >预计 <b>{{ saved }}</b> 单恢复按期齐套</strong
          >
          <strong v-else>{{ changes.length }} 条明细可按期，整单仍需跟进</strong>
          <span
            >风险订单 <b>{{ plan.bills.length }}</b> <MoveRight />
            <b>{{ plan.bills.length - saved }}</b> 单</span
          >
          <span>其余 {{ plan.untouched }} 条排期时间不变</span>
          <span>{{ prepared }}</span>
        </div>
        <div v-else class="ij-empty" role="status">
          本次未找到能按期且不影响其他明细的调整方案。
        </div>
        <JointTracks
          v-if="tracks && timeline?.changes.length"
          :plan="timeline"
          :rows="rows"
          :labels="labels"
        />
        <template v-else>
          <div v-if="changes.length" class="ij-head ij-grid">
            <span>订单 / 胶件</span><span>调整前 · 预计入库</span><span></span
            ><span>调整后 · 预计入库</span><span>整单齐套</span>
          </div>
          <div v-for="{ bill, parts } in groups" :key="bill.owner + bill.bill" class="ij-group">
            <div v-for="(c, index) in parts" :key="c.id" class="ij-row ij-grid">
              <div class="ij-id">
                <b>{{ name(c.id) }}</b
                ><span>交期 {{ fmt(rows.get(c.id)?.due, false) }}</span>
                <small>{{ bill.bill }} · {{ rows.get(c.id)?.mold }}</small>
                <small v-if="labels.get(c.id)">{{ labels.get(c.id) }}</small>
              </div>
              <div class="ij-was">
                <div>
                  {{ c.from }} <small>第 {{ c.fromRank }} 位</small>
                </div>
                <div>
                  {{ fmt(c.previous) }} <span>晚 {{ c.late }} 天</span>
                </div>
              </div>
              <MoveRight class="ij-arrow" />
              <div class="ij-now">
                <div>
                  <b>{{ c.machine }}</b> <small>第 {{ c.rank }} 位</small>
                </div>
                <div>{{ fmt(c.stock) }} <span class="ij-ok">按期</span></div>
              </div>
              <div v-if="index === parts.length - 1" class="ij-kit">
                <b v-if="bill.saved" class="ij-ok"><Check />按期齐套</b>
                <b v-else-if="bill.after.late" class="ij-risk">仍晚 {{ bill.after.late }} 天</b>
                <b v-else>齐套待核</b>
                <small v-if="bill.unknown">{{ bill.unknown }} 条入库待核</small>
                <small v-else-if="bill.after.last && bill.count > 1">
                  最后入库 · {{ name(bill.after.last) }}
                </small>
                <small v-else>本单只剩这条</small>
                <small
                  v-if="bill.count > 1 && bill.before.stock && bill.after.stock"
                  class="ij-kit-time"
                >
                  齐套日 {{ fmt(bill.before.stock, false) }} → {{ fmt(bill.after.stock, false) }}
                </small>
                <button
                  v-if="bill.others.length"
                  class="ij-mates-toggle"
                  :aria-label="bill.bill + ' 同单另外 ' + bill.others.length + ' 条明细'"
                  :aria-expanded="expanded.has(bill.bill)"
                  @click="toggleKit(bill.bill)"
                >
                  同单另 {{ bill.others.length }} 条 <ChevronDown />
                </button>
              </div>
            </div>
            <div v-if="bill.others.length && expanded.has(bill.bill)" class="ij-mates">
              <div v-for="o in bill.others" :key="o.id" class="ij-mate">
                <div>
                  <b>{{ name(o.id) }}</b> · {{ rows.get(o.id)?.mold }} {{ labels.get(o.id) }}
                  <small v-if="rows.get(o.id)?.supplementOf">补啤</small>
                </div>
                <span>{{ rows.get(o.id)?.machine || rows.get(o.id)?.status }} · 未调整</span>
                <span>交期 {{ fmt(rows.get(o.id)?.due, false) }}</span>
                <span>{{ o.stock ? '预计入库 ' + fmt(o.stock) : '入库待核' }}</span>
                <b v-if="o.late" class="ij-risk">晚 {{ o.late }} 天</b>
                <b v-else-if="o.late === 0" class="ij-ok">{{
                  bill.after.last === o.id ? '最后入库 · 按期' : '按期'
                }}</b>
                <b v-else>待核</b>
              </div>
            </div>
          </div>
          <div v-if="remaining.length" class="ij-left">
            <b>仍需跟进 · {{ remaining.length }} 条</b>
            <div>
              <div v-for="x in remaining" :key="x.id" class="ij-held">
                <span
                  >{{ rows.get(x.id)?.machine }} {{ name(x.id) }} · {{ rows.get(x.id)?.bill }}
                  {{ labels.get(x.id) }}</span
                >
                <span v-if="x.days" class="ij-risk">晚 {{ x.days }} 天</span>
                <span v-else-if="x.days == null">交期待核</span>
                <span>{{ x.why }}</span>
              </div>
            </div>
          </div>
          <div class="ij-note">
            <span>入库时间取标准排期与班产推算中的较晚值，各胶件按各自交期核对。</span>
            <span v-if="plan.partial"
              >已核对 {{ plan.checked }} 个组合，优先保整单齐套，未穷举。</span
            >
          </div>
        </template>
      </template>
    </template>
  </div>
  <footer class="ij-foot">
    <span v-if="!blocked && receipt">已存草稿 · 尚未发布</span>
    <span v-else-if="!blocked && !stale && changes.length">仅修改草稿，确认发布后现场生效</span>
    <button v-if="receipt && !blocked" class="ic-btn" :disabled="!ready" @click="undo">
      <Undo2 />{{ submitted === 'undo' ? '撤销中…' : '撤销本组' }}
    </button>
    <button
      class="ic-btn"
      :class="{ primary: !!receipt }"
      :disabled="busy"
      @click="receipt ? emit('home') : emit('close')"
    >
      {{ receipt ? '返回排期' : '关闭' }}
    </button>
    <button
      v-if="!blocked && plan?.offer.length && !stale && changes.length"
      class="ic-btn primary"
      :disabled="!ready"
      @click="adopt"
    >
      <Check />{{
        submitted === 'adopt'
          ? '正在复核全厂…'
          : (tracks && changes.length > 1 ? '采纳整组 ' : '采纳 ') + changes.length + ' 条到草稿'
      }}
    </button>
  </footer>
</template>
