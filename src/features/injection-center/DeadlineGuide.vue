<script setup lang="ts">
import { computed, ref } from 'vue'
import { ArrowRight, ChevronDown } from '@lucide/vue'
import { type Board, type Line, type StockScenarios, format, time } from './model'
import { usePace, paceDate } from './pace'
import { margin } from './desk'

const props = withDefaults(
  defineProps<{
    board: Board
    row: Line
    index: Map<string, Line>
    compare?: boolean
    showForecast?: boolean
    expanded?: boolean
    preview?: boolean | null
  }>(),
  { preview: null, showForecast: true },
)
const pace = usePace()
const sheet = computed(() => (props.showForecast && pace.value ? props.board.deadlines : undefined))
const baseline = computed(() => sheet.value?.runs[props.row.machine])
const trial = computed(() =>
  props.compare && pace.value?.lines[props.row.id]?.suggestion
    ? sheet.value?.trials[props.row.id]
    : undefined,
)
const head = computed(() => baseline.value && props.index.get(baseline.value.id))
const target = computed(() => pace.value?.lines[props.row.id]?.suggestion?.machine)
const usingTrial = ref(true)
const active = computed(() =>
  (props.preview ?? usingTrial.value) && trial.value ? trial.value : undefined,
)
const run = computed(() => active.value?.run ?? baseline.value)
const focus = computed(() =>
  head.value?.id === props.row.id ? props.index.get(baseline.value?.limit ?? '') : props.row,
)
const other = computed(() => (focus.value?.id === head.value?.id ? undefined : focus.value))
const limiting = computed(() => props.index.get(run.value?.limit ?? ''))
const keys = ['usual', 'best', 'goal'] as const
const rows = computed(() => {
  if (!run.value || !head.value || !sheet.value) return []
  const lines = sheet.value.lines
  const rate = run.value
  const a = active.value?.head ?? lines[head.value.id]
  const b = other.value && lines[other.value.id]
  const get = (item: Line, values: StockScenarios | undefined, key: keyof StockScenarios) => {
    const stock = values?.[key]
    return { stock, gap: margin(item.due, stock) }
  }
  const labels = { usual: '近期中位', best: '近期最高', goal: '按期下限' }
  const amounts = { usual: rate.median, best: rate.best, goal: rate.required }
  const current = head.value
  return keys
    .filter((k) => amounts[k] != null)
    .map((key) => ({
      key,
      label: labels[key],
      qty: amounts[key],
      first: get(current, a, key),
      next: other.value ? get(other.value, b, key) : undefined,
    }))
})
const need = (n: number | null) => (n == null ? '工时不足' : format(n))
const gap = computed(() => (run.value?.required == null ? 0 : run.value.required - run.value.best))
const destination = computed(
  () => active.value ?? (other.value && sheet.value?.lines[other.value.id]),
)
const samples = computed(() => head.value && pace.value?.lines[head.value.id]?.samples)
</script>
<template>
  <!-- The offer belongs to the simulated option only, never to the original queue. -->
  <slot v-if="!trial || active" />
  <details v-if="head && run && baseline && sheet" class="ic-deadline" :open="expanded">
    <summary>
      <span class="ic-run-min"
        >{{ row.machine }} · {{ head.name || head.mold }}
        {{ run.required == null ? '' : '每班平均至少' }}
        <span v-if="active" class="ic-min-quantity"
          >{{ need(baseline.required) }}<ArrowRight
        /></span>
        <span class="ic-min-quantity"
          ><b>{{ need(run.required) }}</b
          >{{ run.required != null ? ' 啤' : '' }}</span
        >
      </span>
      <span v-if="run.required == null" class="risk">按当前顺序无法按期入库</span>
      <span v-else-if="gap > 0" class="warn">比近期最高还差 {{ format(gap) }} 啤</span>
      <span class="ic-proof-label">交期反算 <ChevronDown /></span>
    </summary>
    <div class="ic-bound-content">
      <div class="ic-bound-tools">
        <span
          >从 {{ time(sheet.at) }} 起推算入库 · {{ row.machine }} 共 {{ run.count }} 单<span
            v-if="limiting && run.count > 1"
            >，交期最紧的是{{ limiting.name || limiting.mold }}</span
          ></span
        >
        <div
          v-if="trial && preview == null"
          class="ic-switch"
          role="group"
          aria-label="对照调机前后交期"
        >
          <button
            type="button"
            :aria-pressed="!usingTrial"
            :class="{ on: !usingTrial }"
            @click="usingTrial = false"
          >
            原排期
          </button>
          <button
            type="button"
            :aria-pressed="usingTrial"
            :class="{ on: usingTrial }"
            @click="usingTrial = true"
          >
            试放{{ target }}
          </button>
        </div>
      </div>
      <div class="ic-scenarios" :class="{ 'is-pair': other }" aria-live="polite">
        <div class="ic-scen-head">班产（啤）</div>
        <div class="ic-scen-head">
          <b>{{ head.name || head.mold }}</b
          >交期 {{ time(head.due) }}
        </div>
        <div v-if="other" class="ic-scen-head">
          <b>{{ other.name || other.mold }}</b
          >交期 {{ time(other.due) }}
        </div>
        <template v-for="r in rows" :key="r.key">
          <div :class="{ 'is-goal': r.key === 'goal' }">
            {{ r.label }} <b>{{ format(r.qty) }}</b>
          </div>
          <div>
            <span>{{ paceDate(r.first.stock, sheet.at, true) }}</span>
            <strong :class="r.first.gap?.tone">{{ r.first.gap?.label || '待核' }}</strong>
          </div>
          <div v-if="other && !active">
            <span>{{ paceDate(r.next?.stock, sheet.at, true) }}</span>
            <strong :class="r.next?.gap?.tone">{{ r.next?.gap?.label || '待核' }}</strong>
          </div>
        </template>
        <div
          v-if="other && active"
          class="ic-independent"
          :style="{ gridRow: '2 / span ' + rows.length }"
        >
          <b>{{ target }} · {{ paceDate(active.stock, sheet.at, true) }} 入库</b>
          <strong class="ic-good">预计按期</strong>
          <span>预计 {{ paceDate(active.prepare, sheet.at, true) }} 准备</span>
          <span>最晚 {{ paceDate(active.latest, sheet.at, true) }} 开始准备</span>
        </div>
      </div>
      <div class="ic-bound-note">
        <span v-if="other && !active && destination?.latest"
          >{{ other.name || other.mold }}最晚
          {{ paceDate(destination.latest, sheet.at, true) }} 开始准备</span
        >
        <details>
          <summary>班产与反算依据</summary>
          <div>
            {{ head.name || head.mold }}已啤 {{ format(head.done) }} / {{ format(head.qty) }}，尚欠
            {{ format(head.left) }} 啤。<template v-if="samples?.length"
              >近 {{ samples.length }} 个有效整班依次为
              {{ samples.map((s) => format(s.qty)).join('、') }} 啤。</template
            >
          </div>
          <div>
            按每班 12 小时、当前欠数和排期顺序倒推，扣除休息日。后单按标准日产量，含转模转色，完工后
            3 天入库。交期当天入库算按期，未另留停机时间。
          </div>
          <div>按期下限只用于估算，不修改工模标准或排期。</div>
        </details>
      </div>
    </div>
  </details>
</template>
<style scoped>
.ic .ic-deadline {
  padding: 0;
  border: 0;
  font-size: 13px;
  line-height: 1.45;
  overflow-wrap: anywhere;
  color: #243e5f;
  container: limit / inline-size;
  font-variant-numeric: tabular-nums;
}
.ic-deadline summary {
  display: flex;
  align-items: center;
  gap: 3px 16px;
  flex-wrap: wrap;
  padding: 10px 3px 4px;
  cursor: pointer;
  list-style: none;
}
.ic-deadline summary::-webkit-details-marker {
  display: none;
}
.ic-run-min {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
  font-weight: 600;
}
.ic-run-min > span {
  font-weight: 500;
  color: #506781;
}
.ic-min-quantity {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  white-space: nowrap;
}
.ic-run-min b {
  font-size: 16px;
  color: #184eb6;
}
.ic-proof-label {
  display: inline-flex;
  gap: 3px;
  color: #194ea6;
  font-size: 12px;
  margin-left: auto;
  align-items: center;
}
.ic-deadline[open] .ic-proof-label svg {
  transform: rotate(180deg);
}
.ic-bound-content {
  padding: 7px 4px 4px;
}
.ic-bound-tools {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  flex-wrap: wrap;
  color: #465c76;
  font-size: 12px;
  margin-bottom: 7px;
}
.ic-bound-tools .ic-switch button {
  font-size: 12px;
  min-height: 28px;
}
.ic-scenarios {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.7fr);
  border-bottom: 1px solid #dce5ef;
}
.ic-scenarios.is-pair {
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.42fr) minmax(0, 1.42fr);
}
.ic-scenarios > div {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 2px 10px;
  flex-wrap: wrap;
  min-width: 0;
  border-top: 1px solid #dce5ef;
  padding: 7px 11px;
}
.ic-scenarios .ic-scen-head {
  background: #f3f7fb;
  font-size: 12px;
  color: #415876;
}
.ic-scenarios strong {
  font-weight: 550;
  font-size: 12px;
}
.ic-scenarios .is-goal {
  font-weight: 600;
  color: #194fae;
}
.ic-scenarios .ic-independent {
  grid-column: 3;
  align-items: center;
  text-align: center;
  justify-content: center;
  flex-direction: column;
  gap: 4px;
  background: #f3faf8;
}
.ic-independent span,
.ic-bound-note {
  color: #4d617e;
  font-size: 12px;
}
.ic-bound-note {
  margin-top: 7px;
  display: flex;
  gap: 2px 8px;
  flex-wrap: wrap;
}
.ic .ic-bound-note details {
  margin-left: auto;
  max-width: 100%;
  padding: 0;
  border: 0;
}
.ic .ic-bound-note summary {
  display: list-item;
  padding: 0;
  color: #31567f;
}
.ic .ic-bound-note details div {
  margin-top: 4px;
}
@container limit (max-width: 770px) {
  .ic-scenarios > div {
    font-size: 12px;
    flex-direction: column;
    align-items: flex-start;
    justify-content: center;
    padding: 6px 7px;
  }
  .ic-scenarios {
    grid-template-columns: minmax(0, 1fr) minmax(0, 1.15fr);
  }
  .ic-bound-note {
    font-size: 11.5px;
  }
}
@container limit (max-width: 440px) {
  .ic-deadline summary {
    font-size: 12px;
    gap: 5px 7px;
  }
  .ic-scenarios > div,
  .ic-scenarios .ic-scen-head,
  .ic-scenarios strong,
  .ic-independent span {
    font-size: 11.5px;
    padding-inline: 3px;
  }
  .ic-bound-content {
    padding-inline: 0;
  }
  .ic-scenarios.is-pair {
    grid-template-columns: minmax(0, 0.82fr) minmax(0, 1.13fr) minmax(0, 1.15fr);
  }
  .ic-bound-tools .ic-switch {
    margin-left: auto;
  }
  .ic-bound-tools .ic-switch button {
    min-height: 33px;
  }
}
</style>
