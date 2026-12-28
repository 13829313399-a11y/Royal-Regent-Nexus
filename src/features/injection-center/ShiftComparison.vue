<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { ChevronLeft, ChevronRight, Search, Sun, Moon } from '@lucide/vue'
import { format, lineStatus, plants, type Board, type Entry, type Line } from './model'
import { activeDay, compareShifts, shiftSummary, type ComparisonLocation } from './shiftComparison'
import { offsetDay } from './productionTime'
import { trialLabels } from './changeover'
import './shiftComparison.css'

const props = defineProps<{
  board: Board
  latestClosed?: Board['shift']
  day: string
  entries: Entry[]
  disabled: boolean
  query: string
  location?: ComparisonLocation
}>()
const emit = defineEmits<{ close: []; locate: [target: ComparisonLocation] }>()
const table = ref<HTMLElement>()
const latest = computed(() => activeDay(props.latestClosed ?? props.board.shift))
const initial = props.location?.through || props.day
const through = ref(initial && initial <= latest.value ? initial : latest.value)
const query = ref(props.location?.query ?? props.query)
const labels = computed(() => trialLabels(props.board.rows))
const matrix = computed(() =>
  compareShifts(props.board, props.entries, through.value, props.latestClosed),
)
const rows = computed(() => {
  const q = query.value.trim().toLowerCase()
  return !q
    ? matrix.value.rows
    : matrix.value.rows.filter(({ line: r }) =>
        [r.machine, r.mold, r.name, r.sku, r.bill, r.color, r.material, labels.value.get(r.id)]
          .join(' ')
          .toLowerCase()
          .includes(q),
      )
})
const totals = computed(() => shiftSummary(rows.value, matrix.value.columns.length))
const mostRecent = computed(() => {
  let day = ''
  for (const s of props.board.shots) {
    if (
      s.factory === props.board.factory &&
      (s.shift === '白班' || s.shift === '夜班') &&
      s.day > day
    )
      day = s.day
  }
  return day
})
function setEnd(value: string) {
  through.value = value && value <= latest.value && value >= '0001-01-01' ? value : latest.value
}
function choose(e: Event) {
  const input = e.target as HTMLInputElement
  setEnd(input.value)
  input.value = through.value
}
watch(
  through,
  async (_date, previous) => {
    await nextTick()
    const root = table.value
    if (!root) return
    root.scrollTop = 0
    root.scrollLeft = root.scrollWidth
    // Remember the reviewed shift even when locating it changed the report date.
    if (previous == null && props.location) {
      const spot = root.querySelector<HTMLElement>('[data-return-cell]')
      spot?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
    }
  },
  { immediate: true },
)

function identify(r: Line) {
  return [
    r.machine && '排期机台 ' + r.machine,
    r.bill,
    r.mold,
    r.name,
    r.color,
    r.material,
    labels.value.get(r.id) || r.sku,
    lineStatus(r),
  ]
    .filter(Boolean)
    .join(' · ')
}
type Row = (typeof matrix.value.rows)[number]
function describe(row: Row, i: number) {
  const c = row.cells[i]!
  const col = matrix.value.columns[i]!
  return [
    identify(row.line),
    col.day + ' ' + col.shift,
    c.confirmed != null
      ? '已确认 ' + format(c.confirmed) + ' 啤'
      : c.missing
        ? '上一班待核 · ' + c.missing
        : col.future
          ? '班次未开始'
          : '无已确认记录',
    c.draft != null && '待确认 ' + format(c.draft) + ' 啤',
    !row.editable ? '仅查看' : !col.future && '定位到登记格',
  ]
    .filter(Boolean)
    .join(' · ')
}
function jump(row: Row, i: number) {
  const col = matrix.value.columns[i]!
  if (props.disabled || !row.editable || col.future) return
  emit('locate', {
    id: row.line.id,
    day: col.day,
    shift: col.shift,
    through: through.value,
    query: query.value,
  })
}
function move(e: KeyboardEvent) {
  const target = e.target as HTMLElement
  const dir = ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].indexOf(e.key)
  if (dir < 0 || !target.matches('button[data-cell]')) return
  const col = Number(target.dataset.cell)
  const line = target.closest('tr')!
  let next: Element | null = line
  const at = dir === 0 ? col - 1 : dir === 1 ? col + 1 : col
  do {
    if (dir > 1) next = dir === 2 ? next.previousElementSibling : next.nextElementSibling
    const button = next?.querySelector<HTMLButtonElement>('button[data-cell="' + at + '"]:enabled')
    if (button) {
      e.preventDefault()
      button.focus({ preventScroll: true })
      button.scrollIntoView({ block: 'nearest', inline: 'nearest' })
      break
    }
  } while (next && dir > 1)
}
</script>
<template>
  <div class="ic-compare-tools">
    <label class="ic-search">
      <Search />
      <input
        type="search"
        v-model="query"
        placeholder="机台、工模、单号"
        aria-label="搜索班产明细"
      />
    </label>
    <div class="ic-compare-days">
      <button
        type="button"
        class="ic-icon"
        aria-label="前七天"
        :disabled="matrix.days[0] === '0001-01-01'"
        @click="setEnd(offsetDay(through, -7))"
      >
        <ChevronLeft />
      </button>
      <label
        >{{ matrix.days[0]?.slice(5) }} 至<input
          type="date"
          :max="latest"
          min="0001-01-01"
          :value="through"
          aria-label="对照截止生产日"
          @change="choose"
      /></label>
      <button
        type="button"
        class="ic-icon"
        aria-label="后七天"
        :disabled="through >= latest"
        @click="setEnd(offsetDay(through, 7))"
      >
        <ChevronRight />
      </button>
      <button v-if="through !== latest" type="button" class="ic-btn plain" @click="setEnd(latest)">
        最近七天
      </button>
    </div>
    <div class="ic-compare-kpi" aria-live="polite">
      <span>{{ query.trim() ? '筛选已确认' : '本厂已确认' }}</span>
      <span
        ><Sun />白班 <b>{{ format(totals.white) }}</b></span
      >
      <span
        ><Moon />夜班 <b>{{ format(totals.night) }}</b></span
      >
      <strong>合计 {{ format(totals.total) }} 啤</strong>
    </div>
  </div>
  <div v-if="disabled" class="ic-alert" role="status">
    数据更新中或已过期，关闭对照并刷新后再登记。
  </div>
  <div
    ref="table"
    class="ic-compare-table"
    @keydown="move"
    tabindex="0"
    role="region"
    aria-label="按生产日对照白班夜班产量"
  >
    <table :aria-label="plants[board.factory] + ' · 白班夜班已确认产量（啤）'">
      <colgroup>
        <col class="ic-series-name" />
        <col v-for="c in matrix.columns" :key="c.index" />
      </colgroup>
      <thead>
        <tr>
          <th rowspan="2" scope="col">
            <strong>排期机台 · 工模 / 产品</strong>
            <span>按订单明细统计 · {{ rows.length }} 条</span>
          </th>
          <th
            v-for="(d, i) in matrix.days"
            :key="d"
            colspan="2"
            scope="colgroup"
            :class="{ 'is-end': d === through }"
          >
            <time :datetime="d">{{ d.slice(5) }}</time>
            <strong v-if="totals.byDay[i] != null" :title="d + ' 已确认合计（啤）'"
              >共 {{ format(totals.byDay[i]) }}</strong
            >
          </th>
        </tr>
        <tr>
          <th
            v-for="(col, i) in matrix.columns"
            :key="col.index"
            scope="col"
            :class="{ night: i % 2, current: col.current }"
            :title="col.day + ' ' + col.shift + (col.current ? ' · 本班进行中' : '')"
          >
            <span>{{ col.shift }}</span>
            <b>{{ format(totals.byShift[i]) }}</b>
          </th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="row.line.id" :data-series="row.line.id">
          <th
            scope="row"
            :title="identify(row.line) + ' · 期间已确认 ' + format(row.total) + ' 啤'"
          >
            <strong
              ><b>{{ row.line.machine || '—' }}</b> {{ row.line.mold }}
              <span>{{ row.line.name }}</span></strong
            >
            <span>{{
              [row.line.bill, labels.get(row.line.id), row.line.color, row.line.material]
                .filter(Boolean)
                .join(' · ')
            }}</span>
            <small v-if="!row.editable">{{ lineStatus(row.line) }} · 仅查看</small>
          </th>
          <td
            v-for="(c, i) in row.cells"
            :key="matrix.columns[i]!.index"
            :class="{
              night: i % 2,
              missing: c.missing,
              staged: c.draft != null,
              recorded: c.confirmed != null,
            }"
          >
            <button
              type="button"
              :data-cell="i"
              :data-return-cell="
                location?.id === row.line.id &&
                location.day === matrix.columns[i]!.day &&
                location.shift === matrix.columns[i]!.shift
                  ? ''
                  : undefined
              "
              :title="describe(row, i)"
              :aria-label="describe(row, i)"
              :disabled="!row.editable || disabled || matrix.columns[i]!.future"
              @click="jump(row, i)"
            >
              <span v-if="c.confirmed != null">{{ format(c.confirmed) }}</span>
              <small v-if="c.draft != null">待 {{ format(c.draft) }}</small>
              <span v-else-if="c.missing">待核</span>
              <span v-else-if="c.confirmed == null" class="ic-no-qty">{{
                matrix.columns[i]!.future ? '未到' : '—'
              }}</span>
              <i
                v-if="c.confirmed && totals.max"
                aria-hidden="true"
                :style="{ width: (100 * c.confirmed) / totals.max + '%' }"
              />
            </button>
          </td>
        </tr>
      </tbody>
    </table>
    <div v-if="!rows.length" class="ic-compare-empty">
      <span>{{
        query.trim() ? '这段时间没有匹配的班产明细' : '这段时间没有班产记录或待核明细'
      }}</span>
      <button class="ic-btn" v-if="query.trim()" @click="query = ''">清除搜索</button>
      <button
        class="ic-btn"
        v-else-if="mostRecent && (mostRecent < matrix.days[0]! || mostRecent > through)"
        @click="setEnd(mostRecent)"
      >
        最近有记录 · {{ mostRecent }}
      </button>
    </div>
  </div>
  <footer class="ic-compare-foot">
    <span
      >0 未生产　— 无记录<span v-if="totals.checks">　待核 {{ totals.checks }} 格</span></span
    >
    <span v-if="totals.drafts" class="warn">{{ totals.drafts }} 格待确认，合计只含已确认数</span>
    <span v-else class="ic-scale-hint">短线按表内最高班产等比显示</span>
    <div class="ic-spacer" />
    <span class="ic-cell-hint">点格子回到登记表</span>
    <button class="ic-btn" @click="emit('close')">返回登记</button>
  </footer>
</template>
