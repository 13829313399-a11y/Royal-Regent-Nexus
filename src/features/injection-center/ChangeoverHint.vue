<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { isAxiosError } from 'axios'
import { http } from '@/lib/http'
import { api, format, revision, time, type Board, type Line, type Move } from './model'
import { delayText } from './delivery'
import { savedText, runPositions, trialLabels, type RunResult, type RunOption } from './changeover'

const p = defineProps<{
  board: Board
  rows: Line[]
  ids?: string[]
  moves?: Move[]
  busy: boolean
}>()
const emit = defineEmits<{ apply: [run: RunOption]; failed: [e: unknown] }>()
const response = shallowRef<RunResult>()
const offer = computed(() => response.value?.option)
const open = ref(false)
const byId = computed(() => new Map(p.rows.map((r) => [r.id, r])))
const marks = computed(() => trialLabels(p.rows))
const task = computed(() => byId.value.get(offer.value?.move.ids[0] || ''))
const mate = computed(() => byId.value.get(offer.value?.partner || ''))
const positions = computed(() => (offer.value ? runPositions(p.rows, offer.value) : []))
watch(
  [() => p.board, () => p.moves, () => p.ids, () => p.busy],
  (_, __, cleanup) => {
    response.value = undefined
    open.value = false
    if (p.busy || p.rows.length < 2) return
    const cancel = new AbortController()
    const timer = window.setTimeout(async () => {
      try {
        const { data } = await http.post<RunResult>(
          api(p.board.factory) + '/changeover-preview',
          {
            ...revision(p.board),
            ids: p.ids,
            moves: p.moves,
          },
          { signal: cancel.signal, timeout: 30000 },
        )
        if (!cancel.signal.aborted) response.value = data
      } catch (e) {
        // A background optimization should never interrupt ordinary scheduling.
        if (
          !cancel.signal.aborted &&
          isAxiosError(e) &&
          [401, 403, 409].includes(e.response?.status || 0)
        )
          emit('failed', e)
      }
    }, 180)
    cleanup(() => {
      clearTimeout(timer)
      cancel.abort()
    })
  },
  { immediate: true },
)
</script>
<template>
  <div v-if="offer && task && mate && response" class="ic-run">
    <div class="ic-run-head">
      <button class="ic-run-summary" :aria-expanded="open" @click="open = !open">
        <strong>{{ offer.sameTool ? '同模连排' : '同色连排' }}</strong>
        <b
          ><span v-for="part in savedText(offer).split(' · ')" :key="part">{{ part }}</span></b
        >
        <span>{{ open ? '收起' : '看影响' }} {{ open ? '▴' : '▾' }}</span>
      </button>
      <button class="ic-btn" :disabled="busy" @click="emit('apply', offer)">试排连排方案</button>
    </div>
    <div class="ic-run-short">
      <span
        >{{ offer.move.machine }} · {{ task.mold }} {{ task.name }} · {{ task.bill }} 与
        {{ mate.bill === task.bill ? mate.sku || mate.mold : mate.bill }}
        连排</span
      >
      <span>{{ offer.pushed ? offer.pushed + ' 条完工后移，' : '' }}迟交天数不增加</span>
    </div>
    <div v-if="open" class="ic-run-body">
      <div class="ic-run-intro">
        <b>{{ task.bill }} · {{ task.mold }} {{ task.name }}</b>
        <span>{{ [task.material, task.color, task.powder].filter(Boolean).join(' · ') }}</span>
        <span
          >相关任务准备合计 {{ format(offer.before.minutes) }} →
          {{ format(offer.after.minutes) }} 分钟</span
        >
      </div>
      <div v-for="row in positions" :key="row.mid" class="ic-run-queue">
        <div v-for="(items, n) in [row.old, row.next]" :key="n">
          <small>{{ row.mid }} {{ n ? '连排' : '原排' }}</small>
          <span v-if="!items.length">—</span>
          <template v-for="(r, i) in items" :key="r.id">
            <span v-if="i" aria-hidden="true">→</span>
            <span class="ic-run-task" :class="{ moved: task.id === r.id }">{{
              [r.name || r.mold, r.bill, marks.get(r.id)].filter(Boolean).join(' · ')
            }}</span>
          </template>
        </div>
      </div>
      <small>仅列相关明细，按 {{ time(response.at) }} 排期基准核对</small>
      <div class="ic-run-row" v-for="d in offer.diff" :key="d.id">
        <span
          >{{ byId.get(d.id)?.bill }} · {{ byId.get(d.id)?.mold }} {{ byId.get(d.id)?.name }}</span
        >
        <span>{{
          d.old?.change === d.new?.change ? d.new?.change : d.old?.change + ' → ' + d.new?.change
        }}</span>
        <span>完工 {{ time(d.old?.end) }} → {{ time(d.new?.end) }}</span>
        <span>{{
          d.old?.late === d.new?.late
            ? delayText(d.new?.late)
            : delayText(d.old?.late) + ' → ' + delayText(d.new?.late)
        }}</span>
      </div>
      <small v-if="offer.recheck"
        >从 {{ time(offer.recheck.at) }} 复算，预计省 {{ format(offer.recheck.minutes) }} 分钟，{{
          offer.recheck.pushed
        }}
        条完工后移，迟交天数不增加。</small
      >
      <small v-if="response.partial"
        >本次核对了 {{ response.checked }} 个位置，未遍历全部组合。</small
      >
    </div>
  </div>
</template>
