<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { Search, ChevronRight, Check, Undo2 } from '@lucide/vue'
import { type Action, type Board, type Line, format, time } from './model'
import { gapText, paceDate, paceRows, percent, unknownReason, usePace } from './pace'
import PaceBar from './PaceBar.vue'
import PaceOffer from './PaceOffer.vue'
import DeadlineGuide from './DeadlineGuide.vue'
import TrialQueue from './TrialQueue.vue'
import { trialStations } from './desk'

const props = defineProps<{
  board: Board
  visible: boolean
  station?: string
  labels: Map<string, string>
  action: Action
  busy: boolean
  pending: boolean
}>()
const emit = defineEmits<{ detail: [r: Line]; refresh: [] }>()
const pace = usePace()
const byId = computed(() => new Map(props.board.rows.map((r) => [r.id, r])))
const adopted = computed(() => pace.value?.adopted)
const adjusted = computed(() => adopted.value && byId.value.get(adopted.value.id))
const saving = ref(''),
  undoButton = ref<HTMLButtonElement>()
const blocked = computed(() => !!saving.value || props.busy)
const undone = ref('')
const query = ref(props.station || ''),
  onlyWarnings = ref(false)
const search = ref<HTMLInputElement>(),
  table = ref<HTMLDivElement>()
const matches = computed(() => {
  const focus = props.station && props.station === query.value.trim()
  const source = focus
    ? props.board.rows.filter((r) => r.machine === props.station)
    : props.board.rows
  return paceRows(source, pace.value, query.value, props.labels)
})
const warnings = computed(() => matches.value.filter(({ p }) => p?.estimate?.warning))
const count = computed(() => warnings.value.length)
const rows = computed(() => (onlyWarnings.value ? warnings.value : matches.value))
const hasAdvice = computed(() => rows.value.some(({ p }) => p?.suggestion))
// Put the threshold beside the associated move, once per affected machine.
const guides = computed(() => {
  const picks = new Map<string, string>()
  const d = props.board.deadlines
  if (d && pace.value && !props.pending) {
    for (const { r, p } of warnings.value) {
      if (!d.runs[r.machine]) continue
      if (!picks.has(r.machine) || (p?.suggestion && d.trials[r.id])) picks.set(r.machine, r.id)
    }
  }
  return new Set(picks.values())
})
const compare = ref(!!props.station)
const preview = ref(true)
const pair = computed(() => {
  // Never hide a different warning, or present a match to a partial search as
  // though it were the whole affected queue.
  if (
    !pace.value ||
    props.pending ||
    guides.value.size !== 1 ||
    (query.value.trim() && query.value.trim() !== props.station)
  )
    return
  const options = warnings.value.filter((v) => v.p?.suggestion)
  if (options.length !== 1) return
  const { r, p } = options[0]!
  const suggestion = p?.suggestion,
    estimate = p?.estimate
  const trial = props.board.deadlines?.trials[r.id]
  if (
    !suggestion ||
    !estimate ||
    !trial ||
    warnings.value.some((v) => v.r.id !== r.id && v.r.id !== trial.run.id)
  )
    return
  const queues = trialStations(props.board, r)
  if (queues) return { r, suggestion, estimate, queues }
})
watch([compare, query, onlyWarnings, () => props.board], () => {
  preview.value = true
  if (table.value) table.value.scrollTop = 0
})
async function apply(id: string, undo = false) {
  const current = pace.value
  if (!props.visible || !current || blocked.value || props.pending) return
  const suggestion = current.lines[id]?.suggestion
  if (undo ? current.adopted?.id !== id : !suggestion) return
  saving.value = id
  undone.value = ''
  try {
    const ok = await props.action(undo ? 'pace-undo' : 'pace-adopt', {
      id,
      through: current.through,
      ...(undo ? {} : { suggestion }),
    })
    if (!ok) return
    if (undo) undone.value = id
  } finally {
    saving.value = ''
    await nextTick()
    if (props.visible) {
      const button = Array.from(
        table.value?.querySelectorAll<HTMLButtonElement>('[data-adopt]') ?? [],
      ).find((b) => b.dataset.adopt === id)
      const target = (adopted.value?.id === id ? undoButton.value : button) ?? search.value
      target?.focus({ preventScroll: true })
      target?.scrollIntoView?.({ block: 'nearest' })
    }
  }
}
watch(
  () => props.board,
  () => {
    undone.value = ''
  },
)
let previous: HTMLElement | null = null
function detail(r: Line, event: MouseEvent) {
  previous = event.currentTarget as HTMLElement
  emit('detail', r)
}
function clear() {
  query.value = ''
  onlyWarnings.value = false
  search.value?.focus()
}
watch(count, (n) => {
  if (!n) onlyWarnings.value = false
})
watch([query, onlyWarnings], () => {
  compare.value = false
})
watch(
  () => props.visible,
  async (visible) => {
    if (!visible) return
    await nextTick()
    if (previous?.isConnected) previous.focus({ preventScroll: true })
    else if (!window.matchMedia('(pointer: coarse)').matches) search.value?.focus()
  },
  { immediate: true },
)
</script>

<template>
  <div class="ic-body ic-pace-list">
    <div class="ic-pace-tools">
      <label v-if="query || (pace?.release && matches.length)" class="ic-search"
        ><Search /><input
          ref="search"
          v-model="query"
          type="search"
          placeholder="机台、单号、工模"
          aria-label="查询计划对照"
      /></label>
      <button
        v-if="count && !(pair && compare)"
        class="ic-only-warnings"
        :aria-label="'只看预警 ' + count + ' 条'"
        :aria-pressed="onlyWarnings"
        @click="onlyWarnings = !onlyWarnings"
      >
        <span v-if="onlyWarnings" aria-hidden="true">✓</span>只看预警 {{ count }} 条
      </button>
      <button
        v-if="pair"
        type="button"
        class="ic-order-link"
        :disabled="blocked"
        @click="compare = !compare"
      >
        {{ compare ? '查看交班明细' : '对照调机' }}<ChevronRight aria-hidden="true" />
      </button>
      <span
        v-if="pace"
        class="ic-pace-stamp"
        :title="board.shift.day + ' ' + board.shift.shift + '结束'"
        >截至 {{ time(pace.through) }} · {{ board.shift.shift }}交班<span v-if="pace.release">
          · 发布 V{{ pace.release }}</span
        ></span
      >
    </div>
    <div v-if="adopted && pace" class="ic-pace-saved" role="status">
      <Check aria-hidden="true" />
      <span
        ><b>{{ adjusted?.name || adjusted?.mold }}</b
        >（{{ adjusted?.bill }}）已从 {{ adopted.from }} 调至 <b>{{ adopted.machine }}</b> ·
        <strong v-if="adjusted?.slot?.late" class="warn"
          >当前草稿预计晚 {{ adjusted.slot.late }} 天，请核对</strong
        >
        <template v-else
          >采纳时预计 {{ paceDate(adopted.stock, pace.through) }} 入库，预警已解除</template
        >
        · 仅改草稿，未发布
      </span>
      <button
        class="ic-order-link"
        :disabled="blocked || pending"
        ref="undoButton"
        @click="apply(adopted.id, true)"
        title="撤销本次调机，恢复原草稿位置"
      >
        <Undo2 aria-hidden="true" />{{ saving === adopted.id ? '撤销中…' : '撤销' }}
      </button>
    </div>
    <div v-else-if="undone && pace" class="ic-pace-saved" role="status">
      <Check aria-hidden="true" /><span
        >已撤销调机，{{ byId.get(undone)?.name || byId.get(undone)?.mold }}（{{
          byId.get(undone)?.bill
        }}）已回到 {{ byId.get(undone)?.machine }} 原位置。现场排期未变。</span
      >
    </div>
    <small v-if="pending && (hasAdvice || adopted)" class="warn"
      >还有未确认的产量，请先核对，再按最新进度调机。</small
    >
    <div v-if="!board.pace" class="ic-empty">本次排期没有交班对照数据，暂无法判断。</div>
    <div v-else-if="!pace" class="ic-empty" role="status">
      暂无法判断，数据或班次已更新。
      <button class="ic-order-link" :disabled="blocked" @click="emit('refresh')">刷新对照</button>
    </div>
    <div v-else-if="!pace.release" class="ic-empty">
      交班时没有可比的已发布排期，暂无法判断。后续交班会自动对照。
    </div>
    <div v-else-if="!rows.length" class="ic-empty">
      <template v-if="query || onlyWarnings"
        >{{ adopted ? '当前筛选下没有其他对照明细' : '没有匹配的任务' }}
        <button class="ic-order-link" @click="clear">查看全部</button></template
      >
      <template v-else>暂无在制任务。交班后，系统会按已发布排期和确认班产自动对照。</template>
    </div>
    <template v-else>
      <div ref="table" class="ic-pace-scroll" :class="{ 'is-pair': pair && compare }">
        <div v-if="pair && compare" class="ic-pace-focused" :key="board.version">
          <TrialQueue
            v-model="preview"
            :board="board"
            :row="pair.r"
            :queues="pair.queues"
            :busy="blocked"
            :label="labels.get(pair.r.id)"
            :target="pair.suggestion.machine"
          />
          <DeadlineGuide
            :board="board"
            :index="byId"
            :row="pair.r"
            compare
            :preview="preview"
            expanded
          >
            <PaceOffer
              :row="pair.r"
              :through="pace.through"
              :stock="pair.estimate.stock"
              :option="pair.suggestion"
              :previous="byId.get(pair.suggestion.after)"
              :following="byId.get(pair.suggestion.before)"
              :busy="blocked"
              :saving="saving === pair.r.id"
              @adopt="apply(pair.r.id)"
            />
          </DeadlineGuide>
        </div>
        <table v-else class="ic-pace-table" aria-label="交班计划与实际进度，按近期班产推算交期">
          <thead>
            <tr>
              <th>机台 / 工模</th>
              <th>
                交班进度 <span class="ic-pace-key"><i />实际 <b />计划</span>
              </th>
              <th>班产中位数 <small>啤 / 班</small></th>
              <th>推算完工 / 入库</th>
              <th>交期影响</th>
            </tr>
          </thead>
          <tbody>
            <template v-for="{ r, p, chart } in rows" :key="r.id">
              <tr :class="{ 'is-warning': p?.estimate?.warning }">
                <td>
                  <button
                    class="ic-pace-id"
                    :id="'pace-name-' + r.id"
                    :disabled="blocked"
                    :aria-label="
                      ['查看明细', r.machine, r.mold, r.name, r.bill, labels.get(r.id)]
                        .filter(Boolean)
                        .join(' ')
                    "
                    :title="
                      [r.sku && '货号 ' + r.sku, r.tool && '实物 ' + r.tool, r.color, r.material]
                        .filter(Boolean)
                        .join(' · ')
                    "
                    @click="detail(r, $event)"
                  >
                    <span>{{ r.machine }} · {{ r.name || r.mold }}<ChevronRight /></span>
                    <small
                      >{{ r.name ? r.mold + ' · ' : '' }}<span>{{ r.bill }}</span></small
                    >
                    <small v-if="labels.has(r.id)" class="ic-pace-distinction">{{
                      labels.get(r.id)
                    }}</small>
                  </button>
                </td>
                <td class="ic-pace-compare">
                  <template v-if="p?.actual != null && p.planned != null">
                    <div class="ic-pace-numbers">
                      <b>实际 {{ percent(p.actual, r.qty) }}</b>
                      <span>计划 {{ percent(p.planned, r.qty) }}</span>
                    </div>
                    <PaceBar
                      :actual="p.actual"
                      :total="r.qty"
                      :plan="p.planned"
                      :title="'实际 ' + format(p.actual) + ' 啤，计划 ' + format(p.planned) + ' 啤'"
                    />
                    <div class="ic-pace-numbers">
                      <small>{{ format(p.actual) }} / {{ format(r.qty) }}</small
                      ><small>{{ gapText(p) }}</small>
                    </div>
                  </template>
                  <template v-else-if="p?.estimate?.afterRun"
                    ><span>受前单班产影响</span
                    ><small>后单 · {{ format(r.left) }} 啤待生产</small></template
                  >
                  <template v-else
                    >暂无法判断<small
                      >累计已啤 {{ format(r.done) }} / {{ format(r.qty) }}</small
                    ></template
                  >
                </td>
                <template v-if="p?.estimate">
                  <td class="ic-pace-rate">
                    <template v-if="chart">
                      <div class="ic-pace-series" :title="chart.label">
                        <b>{{ format(p.median) }}</b>
                        <span
                          role="img"
                          :aria-label="chart.label"
                          :style="{ '--standard': chart.mark }"
                        >
                          <i
                            v-for="bar in chart.bars"
                            :key="bar.label"
                            :style="{ height: bar.height }"
                          />
                        </span>
                      </div>
                      <small
                        >近 {{ chart.bars.length }} 班<span class="ic-med-label">中位数</span> ·
                        <span>标准 {{ format(chart.standard) }}</span></small
                      >
                    </template>
                    <template v-else
                      >沿用标准班产<small>{{ format(r.target / 2) }} 啤 / 班</small></template
                    >
                  </td>
                  <td class="ic-pace-date">
                    <span>{{ paceDate(p.estimate.end, pace.through, true) }} 完工</span
                    ><small>{{ paceDate(p.estimate.stock, pace.through) }} 入库</small>
                  </td>
                  <td class="ic-pace-delivery">
                    <b>{{ p.estimate.late ? '可能晚 ' + p.estimate.late + ' 天' : '预计按期' }}</b>
                    <small
                      >交期 {{ paceDate(r.due, pace.through)
                      }}<span v-if="p.estimate.late !== r.slot?.late">
                        ·
                        {{ r.slot?.late ? '草稿晚 ' + r.slot.late + ' 天' : '草稿按期' }}</span
                      ></small
                    >
                  </td>
                </template>
                <td v-else colspan="3" class="ic-pace-reason">
                  暂不推算<small>{{ unknownReason(p, pace) }}</small>
                </td>
              </tr>
              <tr
                v-if="p?.estimate?.warning && !pending && (p.suggestion || guides.has(r.id))"
                class="ic-pace-option"
              >
                <td colspan="5">
                  <DeadlineGuide
                    :key="'limits-' + board.version"
                    :board="board"
                    :index="byId"
                    :row="r"
                    :show-forecast="guides.has(r.id)"
                    compare
                    :expanded="guides.size === 1"
                  >
                    <PaceOffer
                      v-if="p.suggestion"
                      :key="board.version"
                      :row="r"
                      :through="pace.through"
                      :stock="p.estimate.stock"
                      :option="p.suggestion"
                      :previous="byId.get(p.suggestion.after)"
                      :following="byId.get(p.suggestion.before)"
                      :busy="blocked"
                      :saving="saving === r.id"
                      @adopt="apply(r.id)"
                    />
                  </DeadlineGuide>
                </td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>
      <small class="ic-pace-note" id="pace-draft">
        按最近 3–5 个有效整班推算，完工后 3 天入库。
        <template v-if="hasAdvice && !pending"
          >采纳只改草稿，可撤销最近一次调整，确认发布后现场生效。</template
        >
        <template v-else>仅提示可能新增或加重的迟交，不自动改排期。</template>
      </small>
    </template>
  </div>
</template>
