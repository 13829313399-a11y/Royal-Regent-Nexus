<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { ChevronDown, ChevronRight, Search } from '@lucide/vue'
import { format, lineStatus, plants, time, type Board, type Line } from './model'
import { deliveryDays, orders } from './workflow'
import { deliveryWindow, diagnosis, obstacle } from './attention'
import { delayText } from './delivery'
import ChangeoverHint from './ChangeoverHint.vue'
import { planMark, planTitle, usePace } from './pace'
import PaceBar from './PaceBar.vue'
import type { RunOption } from './changeover'

const props = defineProps<{
  board: Board
  visible: boolean
  busy: boolean
  recent?: Map<string, number>
  riskOnly?: boolean
  nearOnly?: boolean
  initialQuery?: string
  focusLines?: Line[]
  message?: string
}>()
// Preserve the review set while trying a different schedule, even if a save resolves it.
const batch = props.recent
const pace = usePace()
const focusIds = new Set(props.focusLines?.map((r) => r.id))
const station = props.focusLines?.[0]?.machine
const emit = defineEmits<{
  trial: [ids: string[], compare: boolean, run?: RunOption]
  detail: [r: Line]
  failed: [e: unknown]
}>()
const q = ref(props.initialQuery || ''),
  opened = ref(''),
  filter = ref(
    batch
      ? '上批影响'
      : station
        ? '本次查看'
        : props.riskOnly
          ? '交期风险'
          : props.nearOnly
            ? '余量不足'
            : '全部',
  )
const search = ref<HTMLInputElement>()
const table = ref<HTMLDivElement>()
let previous: HTMLElement | null = null
type Group = ReturnType<typeof orders>[number] & ReturnType<typeof diagnosis>
const priority = (g: Group) =>
  g.late ? 0 : g.waiting.length ? 1 : g.unknown ? 2 : g.window ? 3 : g.left ? 4 : 5
const groups = computed(() =>
  orders(props.board.rows)
    .map((g) => ({ ...g, ...diagnosis(g) }))
    .sort(
      (a, b) =>
        priority(a) - priority(b) ||
        b.late - a.late ||
        (a.window?.ms ?? Infinity) - (b.window?.ms ?? Infinity) ||
        (a.due || '~').localeCompare(b.due || '~') ||
        a.bill.localeCompare(b.bill, 'zh-CN', { numeric: true }),
    ),
)
const matches = computed(() => {
  const term = q.value.trim().toLowerCase()
  return !term
    ? groups.value
    : groups.value.filter((g) =>
        g.lines.some((r) =>
          [r.bill, r.mold, r.name, r.sku, r.machine, r.tool].join(' ').toLowerCase().includes(term),
        ),
      )
})
const subsets = computed<Record<string, Group[]>>(() => ({
  ...(batch
    ? {
        上批影响: matches.value.filter((g) => g.lines.some((r) => batch.has(r.id))),
      }
    : {}),
  ...(station
    ? {
        本次查看: matches.value.filter((g) => g.lines.some((r) => focusIds.has(r.id))),
      }
    : {}),
  全部: matches.value,
  交期风险: matches.value.filter((g) => g.late),
  余量不足: matches.value.filter((g) => g.window).sort((a, b) => a.window!.ms - b.window!.ms),
  待排: matches.value.filter((g) => g.waiting.length),
  待核: matches.value.filter((g) => g.unknown > g.waiting.length),
}))
const visibleGroups = computed(() => subsets.value[filter.value] || [])
if (
  (station && visibleGroups.value.length) ||
  ((batch || props.riskOnly || props.nearOnly || q.value.trim()) &&
    visibleGroups.value.length === 1)
)
  opened.value = visibleGroups.value[0]!.key
const openLines = computed(() => {
  const lines = visibleGroups.value.find((g) => g.key === opened.value)?.lines || []
  const order = (r: Line) => (r.left <= 0 ? -2 : (deliveryDays(r) ?? 0.5))
  return [...lines].sort(
    (a, b) =>
      (filter.value === '本次查看' ? Number(focusIds.has(b.id)) - Number(focusIds.has(a.id)) : 0) ||
      (filter.value === '上批影响' ? Number(batch?.has(b.id)) - Number(batch?.has(a.id)) : 0) ||
      (filter.value === '余量不足'
        ? (deliveryWindow(a)?.ms ?? Infinity) - (deliveryWindow(b)?.ms ?? Infinity)
        : 0) ||
      order(b) - order(a) ||
      (deliveryWindow(a)?.ms ?? Infinity) - (deliveryWindow(b)?.ms ?? Infinity) ||
      (b.slot?.stock || '').localeCompare(a.slot?.stock || ''),
  )
})
function canPlan(g: Group) {
  return g.lines.some((r) => r.left > 0 && !['外发', '等模', '已归档'].includes(r.status))
}
function canCompare(g: Group) {
  return g.lateLines.some((r) => !r.locked && r.status === '已排')
}
function clearSearch() {
  q.value = ''
  filter.value = '全部'
  search.value?.focus()
}
function remember(e: MouseEvent) {
  previous = e.currentTarget as HTMLElement
}
function trial(g: Group, e: MouseEvent) {
  remember(e)
  emit(
    'trial',
    g.lines.map((r) => r.id),
    canCompare(g),
  )
}
function detail(r: Line, e: MouseEvent) {
  remember(e)
  emit('detail', r)
}
function tryRun(run: RunOption) {
  previous = null
  emit('trial', [...run.move.ids, run.partner], false, run)
}
watch([q, filter], () => {
  if (table.value) table.value.scrollTop = 0
  if (
    q.value.trim() &&
    visibleGroups.value.length === 1 &&
    visibleGroups.value[0]!.bill.toLowerCase() === q.value.trim().toLowerCase()
  )
    opened.value = visibleGroups.value[0]!.key
})
watch(
  () => props.visible,
  async (visible) => {
    if (!visible) return
    await nextTick()
    if (previous?.isConnected && !previous.matches(':disabled')) previous.focus()
    else search.value?.focus()
  },
  { immediate: true },
)
</script>
<template>
  <div class="ic-body ic-order-progress">
    <div class="ic-inline">
      <label class="ic-search"
        ><Search /><input
          ref="search"
          v-model="q"
          type="search"
          placeholder="搜索单号、工模、货号、机台"
          aria-label="查询订单进度"
      /></label>
      <div
        class="ic-switch"
        role="group"
        aria-label="按订单筛选"
        :class="{ 'has-recent': batch || station }"
      >
        <button
          v-for="(items, name) in subsets"
          :key="name"
          :aria-pressed="name === filter"
          :class="{ on: name === filter }"
          @click="filter = name"
        >
          {{ name }} {{ items.length }} 单
        </button>
      </div>
      <div class="ic-spacer"></div>
      <small>排期基准 {{ time(board.at) }}</small>
    </div>
    <small v-if="filter === '余量不足'" class="ic-focus-hint">
      按整单中余量最少的明细排序。预计按期入库，距该条交期次日零点不超过 4 小时，1 小时内重点标记。
    </small>
    <small v-if="filter === '本次查看'" class="ic-focus-hint"
      >{{ station }}机 · 标出所查 {{ focusIds.size }} 条，保留同单明细。完工后 3
      个自然日入库，交期当天入库算按期。</small
    >
    <small v-if="message?.includes('草稿')" class="ic-progress-saved" role="status">{{
      message
    }}</small>
    <ChangeoverHint
      v-if="visible && filter === '全部' && !q.trim() && !batch"
      :board="board"
      :rows="board.rows"
      :busy="busy"
      @apply="tryRun"
      @failed="emit('failed', $event)"
    />
    <div ref="table" class="ic-table-scroll">
      <table class="ic-list" aria-label="各订单生产和交期">
        <thead>
          <tr>
            <th>订单 / 明细</th>
            <th>已啤 / 需啤</th>
            <th>欠数</th>
            <th>预计入库 / 交期</th>
            <th>交期判断</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody v-for="g in visibleGroups" :key="g.key">
          <tr :class="{ 'ic-order-late': g.late }">
            <td>
              <button
                class="ic-order-link"
                :aria-expanded="opened === g.key"
                @click="opened = opened === g.key ? '' : g.key"
              >
                <ChevronDown v-if="opened === g.key" /><ChevronRight v-else />{{ g.bill }}
              </button>
              <small
                >{{ g.lines.length }} 条明细{{
                  g.waiting.length ? ' · ' + g.waiting.length + ' 待排' : ''
                }}<template v-if="g.lines[0]!.owner !== board.factory">
                  ·
                  {{ plants[g.lines[0]!.owner] || g.lines[0]!.owner }}</template
                ></small
              >
            </td>
            <td data-label="已啤 / 需啤">
              {{ format(g.done) }} / {{ format(g.qty) }}
              <div class="ic-bar" aria-hidden="true">
                <i
                  :style="{
                    width: (g.qty ? ((g.qty - g.left) * 100) / g.qty : 0) + '%',
                  }"
                />
              </div>
              <small v-if="g.additional">含补啤 {{ format(g.additional) }} 啤</small>
            </td>
            <td data-label="欠数">{{ format(g.left) }}</td>
            <td data-label="预计入库">
              {{
                !g.left
                  ? '已完工'
                  : g.unknown
                    ? g.waiting.length === g.unknown
                      ? '待排'
                      : '待核'
                    : time(g.stock)
              }}
              <small
                >交期 {{ g.due || '—'
                }}<template v-if="g.due !== g.finalDue"> 至 {{ g.finalDue }}</template></small
              >
            </td>
            <td>
              <template v-if="g.lateLines[0]">
                <strong class="risk">{{ g.lateLines.length }} 条迟交 · 最长 {{ g.late }} 天</strong>
                <small
                  ><template v-if="g.lastPart?.id === g.lateLines[0].id">最后入库 · </template
                  >{{ g.lateLines[0].machine }} · {{ g.lateLines[0].mold }}
                  {{ g.lateLines[0].name }}</small
                >
              </template>
              <span v-else-if="!g.unknown && !g.window">{{
                g.left ? (g.due !== g.finalDue ? '各批按期' : '按期') : '已完工'
              }}</span>
              <small v-if="g.unknown" class="warn">{{ g.unknown }} 条交期未定</small>
              <small v-if="g.window" class="ic-tight" :class="{ critical: g.window.critical }">
                {{ g.window.row.machine }} · {{ g.window.label }}
              </small>
              <small v-if="g.lastPart && g.lastPart.id !== g.lateLines[0]?.id">
                最后入库 · {{ g.lastPart.machine }}
                {{ g.lastPart.name || g.lastPart.mold }}
              </small>
            </td>
            <td>
              <button
                v-if="canPlan(g)"
                class="ic-btn"
                :class="{ primary: canCompare(g) }"
                :disabled="busy"
                @click="trial(g, $event)"
              >
                {{ canCompare(g) ? '比选排法' : '整单试排' }}
              </button>
            </td>
          </tr>
          <template v-if="opened === g.key">
            <tr class="ic-kit">
              <td colspan="6">
                <div>
                  <b>{{
                    !g.left ? '已完工' : g.unknown ? '齐套待核' : '预计齐套 ' + time(g.stock)
                  }}</b>
                  <span>{{ g.lines.length }} 条明细 · {{ g.stations }} 台机</span>
                  <span v-for="block in g.blockers" :key="block.reason" class="ic-block-reason">
                    {{ block.reason }} {{ block.count }} 条
                    <button
                      v-for="[key, row] in block.locations"
                      :key="key"
                      :title="'查看 ' + key + ' · ' + row.mold"
                      @click="detail(row, $event)"
                    >
                      {{ key }}
                    </button>
                  </span>
                  <button
                    v-if="g.lateLines[0]"
                    class="risk"
                    @click="detail(g.lateLines[0], $event)"
                  >
                    最长迟交 {{ g.late }} 天 · {{ g.lateLines[0].mold }}
                  </button>
                  <button
                    v-if="
                      g.lastPart &&
                      g.lastPart.id !== g.window?.row.id &&
                      g.lastPart.id !== g.lateLines[0]?.id
                    "
                    @click="detail(g.lastPart, $event)"
                  >
                    最后入库 · {{ g.lastPart.machine }} {{ g.lastPart.mold }}
                  </button>
                  <button v-if="g.window" @click="detail(g.window.row, $event)">
                    {{ g.lastPart?.id === g.window.row.id ? '最后入库 · ' : '' }}余量最少 ·
                    {{ g.window.row.machine }} {{ g.window.row.mold }} {{ g.window.label }}
                  </button>
                </div>
              </td>
            </tr>
            <tr
              v-for="r in openLines"
              :key="r.id"
              class="ic-order-sub"
              :class="{
                'ic-focus-order': filter === '本次查看' && focusIds.has(r.id),
              }"
            >
              <td>
                {{ r.mold }} · {{ r.name
                }}<small
                  >{{ r.supplementOf ? '补啤 · ' : '' }}{{ r.machine || lineStatus(r)
                  }}{{ r.sku ? ' · ' + r.sku : '' }}</small
                >
              </td>
              <td data-label="已啤 / 需啤" :title="planTitle(r, pace)">
                {{ format(r.done) }} / {{ format(r.qty) }}
                <PaceBar
                  v-if="planMark(r, pace) != null"
                  :actual="r.done"
                  :total="r.qty"
                  :plan="planMark(r, pace)"
                />
              </td>
              <td data-label="欠数">{{ format(Math.max(0, r.left)) }}</td>
              <td data-label="预计入库">
                <small v-if="deliveryDays(r) && r.slot?.end">完工 {{ time(r.slot.end) }}</small>
                {{ deliveryDays(r) == null ? '—' : time(r.slot?.stock)
                }}<small>交期 {{ r.due || '—' }}</small>
              </td>
              <td>
                <small v-if="batch?.has(r.id)">登记前 {{ delayText(batch.get(r.id)) }}</small>
                <span :class="{ risk: deliveryDays(r) }">{{
                  deliveryDays(r) == null
                    ? obstacle(r) || lineStatus(r)
                    : deliveryDays(r)
                      ? '晚 ' + r.slot!.late + ' 天'
                      : deliveryWindow(r)?.label || '按期'
                }}</span
                ><small v-if="r.machine && deliveryDays(r) != null">{{ lineStatus(r) }}</small>
              </td>
              <td>
                <button class="ic-btn plain" @click="detail(r, $event)">查看明细</button>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
      <div v-if="!visibleGroups.length" class="ic-empty">
        暂无匹配的订单
        <button v-if="q || filter !== '全部'" class="ic-order-link" @click="clearSearch">
          查看全部
        </button>
      </div>
    </div>
    <small class="ic-order-note"
      >共 {{ visibleGroups.length }} 张订单 ·
      逐条计算欠数和交期，超啤不抵其他明细。点击单号展开。</small
    >
  </div>
</template>
