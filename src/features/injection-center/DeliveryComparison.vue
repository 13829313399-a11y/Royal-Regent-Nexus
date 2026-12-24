<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { ArrowLeft, ArrowRight, CircleCheck, TriangleAlert } from '@lucide/vue'
import { getApiErrorMessage, http } from '@/lib/http'
import { api, plants, revision, time, type Board, type Move, type Line } from './model'
import { delayText, effects, type DeliveryPreview } from './delivery'

const p = defineProps<{
  board: Board
  rows: Line[]
  ids: string[]
  moves: Move[]
  busy: boolean
  bill: string
}>()
const emit = defineEmits<{ back: []; apply: [move: Move]; failed: [error: unknown] }>()
const back = ref<HTMLButtonElement>()
const preview = shallowRef<DeliveryPreview>()
const problem = ref('')
const index = computed(() => new Map(p.rows.map((r) => [r.id, r])))
const base = computed(() => preview.value?.recheck || preview.value)
const choices = computed(
  () =>
    preview.value?.options.map((o) => {
      const focus = o.move.ids[0]!
      const task = index.value.get(focus)
      const before = index.value.get(o.move.before || '')
      const change = o.diff.find((d) => d.id === focus)
      const current = o.recheck?.changes.find((d) => d.id === focus)
      return { o, task, before, change, current, ...effects(o), result: o.recheck || o }
    }) || [],
)
function who(id: string) {
  const r = index.value.get(id)
  return r
    ? [r.owner !== p.board.factory && plants[r.owner], r.bill, r.mold, r.name]
        .filter(Boolean)
        .join(' ')
    : '原有明细'
}
const scale = computed(() =>
  Math.max(1, base.value?.worst || 0, ...choices.value.map((c) => c.result.worst)),
)
const controller = new AbortController()
async function check() {
  problem.value = ''
  try {
    const { data } = await http.post<DeliveryPreview>(
      api(p.board.factory) + '/delivery-preview',
      { ...revision(p.board), ids: p.ids, moves: p.moves },
      { signal: controller.signal, timeout: 60000 },
    )
    if (!controller.signal.aborted) preview.value = data
  } catch (e) {
    if (controller.signal.aborted) return
    problem.value = getApiErrorMessage(e)
    emit('failed', e)
  }
}
onMounted(() => {
  back.value?.focus()
  void check()
})
onBeforeUnmount(() => controller.abort())
</script>

<template>
  <div class="ic-body ic-compare" @keydown.esc.stop.prevent="emit('back')">
    <div class="ic-inline ic-compare-head">
      <button ref="back" class="ic-btn plain" @click="emit('back')"><ArrowLeft />返回试排</button>
      <b>{{ bill }} · 比选排法</b>
      <div class="ic-spacer"></div>
      <small v-if="preview"
        >{{ moves.length ? '基于本次试排 · ' : '' }}{{ preview.eligible }} 条参与比选 ·
        {{ preview.partial ? '抽查' : '核对' }}了 {{ preview.checked }} 个位置{{
          preview.options.length ? ' · ' + preview.options.length + ' 个方案' : ''
        }}</small
      >
    </div>
    <div v-if="problem" class="ic-alert danger" role="alert">
      {{ problem }}<button :disabled="busy" @click="check">重试</button>
    </div>
    <div v-else-if="!preview || !base" class="ic-empty" role="status">
      正在逐个核对可用位置和其他订单的交期…
    </div>
    <template v-else>
      <div class="ic-compare-context">
        <strong>{{ preview.recheck ? '从现在复算' : '排期基准' }} {{ time(base.at) }}</strong>
        <span
          >按已确认欠数，{{ base.unknown ? '本单已知' : '本单' }} {{ base.late }} 条预计迟交，最长
          {{ base.worst }} 天</span
        >
        <span v-if="base.unknown" class="warn">另有 {{ base.unknown }} 条交期未定</span>
        <small v-if="preview.recheck"
          >原排期基准 {{ time(preview.at) }} 已过。复算仅供核对，试排和保存仍按原基准。</small
        >
      </div>
      <div v-if="!choices.length" class="ic-empty" role="status">
        <b>{{
          preview.eligible
            ? '本次未找到能改善整单交期的单步调整。'
            : '选中明细里没有可调的迟交任务。'
        }}</b>
        <p>
          {{
            preview.eligible
              ? '可以返回试排，手动调整多道排期后再比选。'
              : '生产中、已锁定或交期未定的任务不会被自动移动。'
          }}
        </p>
        <button class="ic-btn" @click="emit('back')">手动调整</button>
      </div>
      <div v-else class="ic-compare-list">
        <section
          v-for="{ o, task, before, change, current, result, losses, pushed, diff } in choices"
          :key="o.type"
          class="ic-compare-choice"
          :aria-labelledby="'compare-' + o.type"
        >
          <div>
            <h3 :id="'compare-' + o.type" :class="o.type === 'steady' ? 'ic-good' : 'warn'">
              <CircleCheck v-if="o.type === 'steady'" /><TriangleAlert v-else />
              {{
                o.type === 'steady'
                  ? '其他明细的迟交天数不增加'
                  : '有 ' + losses.length + ' 条明细会更晚'
              }}
            </h3>
            <div class="ic-compare-task">
              {{ task?.mold }} {{ task?.name }} <small>{{ task?.sku }}</small>
            </div>
            <div class="ic-compare-position">
              <b
                >{{ task?.machine && task.machine !== o.move.machine ? task.machine + ' → ' : ''
                }}{{ o.move.machine }}</b
              >
              ·
              {{ before ? '插到 ' + before.mold + ' ' + before.name + ' 前' : '排到队尾' }}
              <small v-if="before">{{ before.bill }} {{ before.sku }}</small>
            </div>
          </div>
          <div class="ic-compare-chart">
            <div class="ic-compare-legend">
              <b>本单最长迟交天数</b>
              <span>迟交 {{ base.late }} → {{ result.late }} 条</span>
            </div>
            <div v-for="(n, i) in [base.worst, result.worst]" :key="i" class="ic-compare-measure">
              <span>{{ i ? '调整后' : '调整前' }}</span>
              <div aria-hidden="true"><i :style="{ width: (100 * n) / scale + '%' }" /></div>
              <b>{{ n }} 天</b>
            </div>
            <small v-if="preview.recheck"
              >原基准下，最长 {{ preview.worst }} → {{ o.worst }} 天，迟交 {{ preview.late }} →
              {{ o.late }} 条</small
            >
          </div>
          <div class="ic-compare-cost">
            <div v-if="change">
              {{ task?.name }}<template v-if="preview.recheck">从现在算</template>
              <b v-if="preview.recheck && !current">迟交天数不变</b>
              <b v-else
                >{{ delayText(current?.before ?? change.old?.late) }} →
                {{ delayText(current?.after ?? change.new?.late) }}</b
              >
            </div>
            <div v-for="loss in losses.slice(0, 2)" :key="loss.id" class="warn">
              {{ who(loss.id) }}
              <b v-if="loss.now && loss.now.after > loss.now.before"
                >{{ delayText(loss.now.before) }} → {{ delayText(loss.now.after) }}</b
              >
              <b v-else-if="loss.original"
                >{{ preview.recheck ? '原基准下 ' : '' }}{{ delayText(loss.original.old?.late) }} →
                {{ delayText(loss.original.new?.late) }}</b
              >
            </div>
            <div v-if="losses.length > 2" class="warn">
              另有 {{ losses.length - 2 }} 条迟交增加，展开核对
            </div>
            <div v-if="!losses.length">
              {{
                pushed.length
                  ? '原排期有 ' + pushed.length + ' 条完工后移，迟交天数不增加'
                  : '原排期没有明细推迟完工'
              }}
            </div>
          </div>
          <div class="ic-compare-actions">
            <details>
              <summary>查看排期变化 · {{ diff.length }} 条</summary>
              <div class="ic-compare-effects">
                <div v-for="d in diff" :key="d.id">
                  <b>{{ who(d.id) }}</b>
                  <small v-if="d.old?.setup !== d.new?.setup || d.old?.change !== d.new?.change">
                    准备 {{ d.old?.change }} {{ d.old?.setup }} 分钟 → {{ d.new?.change }}
                    {{ d.new?.setup }} 分钟
                  </small>
                  <small>完工 {{ time(d.old?.end) }} → {{ time(d.new?.end) }}</small>
                  <small>入库 {{ time(d.old?.stock) }} → {{ time(d.new?.stock) }}</small>
                  <small>原基准 {{ delayText(d.old?.late) }} → {{ delayText(d.new?.late) }}</small>
                </div>
                <div v-if="o.recheck?.changes.length">
                  <b>从现在复算的交期变化</b>
                  <small v-for="d in o.recheck.changes" :key="d.id"
                    >{{ who(d.id) }}　{{ delayText(d.before) }} → {{ delayText(d.after) }}</small
                  >
                </div>
              </div>
            </details>
            <button
              class="ic-btn"
              :class="{ primary: o.type === 'steady' || choices.length === 1 }"
              :disabled="busy"
              @click="emit('apply', o.move)"
            >
              放入试排 <ArrowRight />
            </button>
          </div>
        </section>
      </div>
      <small class="ic-order-note"
        >每个方案只移动一条明细，按整张订单比较。放入试排后可撤销，不会自动保存或发布。</small
      >
    </template>
  </div>
</template>
