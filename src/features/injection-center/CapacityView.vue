<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { ChevronDown, Search, RotateCw } from '@lucide/vue'
import { getApiErrorMessage, http } from '@/lib/http'
import { api, revision, format, type Board } from './model'
import { buildCapacity, percent, reason, type CapacityReport } from './capacity'
import { reportable } from './workflow'
import type { ShiftAddress } from './shiftComparison'
import './capacity.css'

const p = defineProps<{
  board: Board
  latest?: Board['shift']
  stale: boolean
  disabled: boolean
}>()
const emit = defineEmits<{
  failed: [e: unknown]
  refresh: []
  locate: [address: ShiftAddress]
}>()
const report = shallowRef<CapacityReport>()
const loading = ref(false),
  error = ref(''),
  attempt = ref(0),
  query = ref(''),
  lower = ref(false),
  expanded = ref(''),
  limit = ref(45)
const facts = computed(() => (report.value ? buildCapacity(report.value) : undefined))
const rows = computed(
  () =>
    facts.value?.rows.filter(
      (r) =>
        (!lower.value || (r.delta !== null && r.delta < 0)) &&
        r.query.includes(query.value.trim().toLocaleLowerCase()),
    ) ?? [],
)
const eligible = computed(
  () => new Map(p.board.rows.filter(reportable).map((r) => [r.id, r.machine])),
)
const omitted = computed(() =>
  Object.values(report.value?.omitted ?? {}).reduce((a, b) => a + b, 0),
)
watch([query, lower], () => {
  limit.value = 45
})
watch(
  [
    () => p.board.actor,
    () => p.board.version,
    () => p.board.catalogVersion,
    () => p.latest?.day,
    () => p.latest?.shift,
    () => p.stale,
    attempt,
  ],
  async (_, __, cleanup) => {
    const c = new AbortController()
    cleanup(() => c.abort())
    loading.value = false
    error.value = ''
    if (p.stale) return
    loading.value = true
    try {
      const { data } = await http.post<CapacityReport>(
        api(p.board.factory) + '/capacity-preview',
        revision(p.board),
        { signal: c.signal, timeout: 20000 },
      )
      if (!c.signal.aborted) {
        report.value = data
        if (!facts.value?.lower) lower.value = false
      }
    } catch (e) {
      if (!c.signal.aborted) {
        error.value = getApiErrorMessage(e)
        emit('failed', e)
      }
    } finally {
      if (!c.signal.aborted) loading.value = false
    }
  },
  { immediate: true },
)
</script>
<template>
  <div class="ic-capacity ic-body">
    <div v-if="stale || error" class="ic-alert warn" role="alert">
      {{ stale ? '排期或班产有更新，刷新后再核对产能。' : error }}
      <button class="ic-btn" :disabled="disabled" @click="stale ? emit('refresh') : attempt++">
        <RotateCw />重新读取
      </button>
    </div>
    <div v-else-if="loading" class="ic-empty" role="status">正在核对本厂已结束的班次…</div>
    <template v-else-if="report && facts">
      <div class="ic-cap-tools">
        <label class="ic-search"
          ><Search /><input
            type="search"
            v-model="query"
            placeholder="机台、工模、单号、原料"
            aria-label="搜索实际产能"
        /></label>
        <div v-if="facts.lower" class="ic-switch" role="group" aria-label="产能筛选">
          <button :class="{ on: !lower }" :aria-pressed="!lower" @click="lower = false">
            全部 {{ facts.rows.length }}
          </button>
          <button :class="{ on: lower }" :aria-pressed="lower" @click="lower = true">
            低于标准 {{ facts.lower }}
          </button>
        </div>
        <span>截至 {{ report.through.slice(0, 16).replace('T', ' ') }} 交班</span>
      </div>
      <div class="ic-cap-key">
        <b>有效整班中位数 · 啤 / 班</b>
        <span><i></i>白班</span><span><i class="night"></i>夜班</span
        ><span><i class="line"></i>标准班产</span>
        <span>空位表示无有效样本</span>
      </div>
      <div class="ic-cap-table" v-if="rows.length">
        <div class="ic-cap-row ic-cap-head" aria-hidden="true">
          <span>机台 / 实物模具</span><span>品名 / 用料</span> <span>标准班产</span
          ><span>前 7 天</span><span>近 7 天</span><span>较标准</span>
          <span
            >近 14 班 · {{ facts.slots[14]!.day.slice(5) }} 至
            {{ facts.slots.at(-1)!.day.slice(5) }}</span
          >
        </div>
        <div v-for="r of rows.slice(0, limit)" :key="r.key" class="ic-cap-group">
          <button
            class="ic-cap-row"
            :aria-expanded="expanded === r.key"
            @click="expanded = expanded === r.key ? '' : r.key"
          >
            <span class="ic-cap-id"
              ><b>{{ r.machine }} 机</b><small>{{ r.tool }}</small></span
            >
            <span class="ic-cap-job"
              >{{ r.name
              }}<small>{{
                [r.color, r.powder, r.material].filter(Boolean).join(' · ')
              }}</small></span
            >
            <span class="ic-cap-standard"><em>标准</em>{{ format(r.standard) }}</span>
            <span
              ><em>前 7 天</em>{{ reason(r.prior)
              }}<small v-if="r.prior.count">{{ r.prior.count }} 班</small></span
            >
            <span class="ic-cap-now"
              ><em>近 7 天</em><b>{{ reason(r.recent) }}</b
              ><small v-if="r.recent.count">{{ r.recent.count }} 班</small></span
            >
            <span class="ic-cap-gap" :class="{ below: r.allBelow }">
              <em>较标准</em>{{ r.delta == null ? '—' : percent(r.delta)
              }}<small v-if="r.allBelow">各班均低</small>
            </span>
            <span v-if="r.standard" class="ic-cap-series" aria-hidden="true">
              <i
                v-for="slot of r.series.slice(-14)"
                :key="slot.index"
                :class="{ night: slot.shift === '夜班', empty: !slot.sample }"
                :style="{
                  '--size': ((slot.ratio ?? 0) * 100) / facts.ceiling + '%',
                }"
                :title="
                  slot.day +
                  ' ' +
                  slot.shift +
                  ' · ' +
                  (slot.sample ? format(slot.sample.qty) + ' 啤' : '无有效样本')
                "
              ></i>
              <span :style="{ bottom: 100 / facts.ceiling + '%' }"></span>
            </span>
            <span v-else class="ic-cap-nostd">标准待核</span>
            <ChevronDown />
          </button>
          <div v-if="expanded === r.key" class="ic-cap-expanded">
            <div>
              <b>{{ r.mold }} · {{ r.name }}</b>
              <span v-if="r.recent.median && r.standard">{{
                r.recent.median === r.standard
                  ? '与标准一致'
                  : '每班比标准' +
                    (r.recent.median > r.standard ? '多 ' : '少 ') +
                    format(Math.abs(r.recent.median - r.standard)) +
                    ' 啤'
              }}</span>
              <span v-if="r.trend != null">较前 7 天 {{ percent(r.trend) }}</span>
              <span v-if="!r.recent.median">近 7 天{{ reason(r.recent) }}，暂不比较。</span>
            </div>
            <div
              class="ic-cap-samples"
              v-for="(label, idx) of ['近 7 天', '前 7 天']"
              :key="label"
              v-show="idx ? r.prior.count : r.recent.count"
            >
              <b>{{ label }}</b>
              <div>
                <button
                  v-for="s of r.series.slice(idx ? 0 : 14, idx ? 14 : 28)"
                  :key="s.index"
                  :class="{ night: s.shift === '夜班' }"
                  :disabled="disabled || !s.sample || eligible.get(s.sample.id) !== r.machine"
                  :title="
                    s.sample
                      ? s.sample.bill +
                        (eligible.get(s.sample.id) === r.machine ? ' · 查看班产' : ' · 历史记录')
                      : '无有效整班样本'
                  "
                  :aria-label="
                    s.day +
                    s.shift +
                    (s.sample ? ' ' + s.sample.bill + ' ' + s.sample.qty + ' 啤' : ' 无有效样本')
                  "
                  @click="s.sample && emit('locate', s.sample)"
                >
                  <small>{{ s.day.slice(5) }} {{ s.shift[0] }}</small
                  >{{ format(s.sample?.qty) }}
                </button>
              </div>
            </div>
          </div>
        </div>
        <button v-if="limit < rows.length" class="ic-btn" @click="limit += 45">
          继续查看 · 剩余 {{ rows.length - limit }} 组
        </button>
      </div>
      <div v-else class="ic-empty" role="status">
        {{
          facts.rows.length
            ? '没有符合筛选的机台或工模'
            : '近 14 天暂无可确认的有效整班。班产确认并交班后自动更新。'
        }}
      </div>
      <details class="ic-cap-note">
        <summary>
          按机台、实物模具、原料和颜色分别对照 ·
          {{ omitted ? '未计入 ' + omitted + ' 笔班产' : '查看取样依据' }}
        </summary>
        <div v-if="omitted">
          <span v-for="(n, k) in report.omitted" :key="k">{{ k }} {{ n }}</span>
        </div>
        <p>
          每期 14
          个已结束班次。按本厂已确认的有效总啤数取样，整班须有相符的发布安排，按实报更正后的净数计算。未登记和未结束班次均不作零产。
        </p>
        <p>
          每期至少 3 个有效整班，且至少四分之三在中位数的 65% 至 150%
          之间才比较。标准班产取当前工模标准日产量的一半。对照仅供核实，不改变标准或排期。
        </p>
      </details>
    </template>
  </div>
</template>
