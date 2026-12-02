<script setup lang="ts">
import { computed, ref, onMounted, watch, onBeforeUnmount } from 'vue'
import { BookOpenCheck, Layers3, ListOrdered } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import type { PlanningApi } from '@/api/injectionPlanning'
import axios from 'axios'
import { shanghaiTime } from './display'
const props = defineProps<{ api: PlanningApi; actions: string[] }>()
const emit = defineEmits<{ dirty: [value: boolean] }>()
type Opening = {
  id: string
  demand_id: string
  demand_code?: string
  initial: number
  net: number
  version: number
  cutoff: string
}
type Allocation = {
  id: string
  initial: number
  net: number
  candidate_id: string
  sheet?: string
  row_no?: number
  machine_code?: string
}
type Candidate = {
  id: string
  machine_id: string
  machine_code?: string
  demand_id: string
  demand_code?: string
  sheet?: string
  row_no?: number
  sequence: number
  observed_state: string
}
const rows = ref<Opening[]>([]),
  candidates = ref<Candidate[]>([]),
  selected = ref<Opening>(),
  parts = ref<Allocation[]>([]),
  allocation = ref('')
const selectedAllocation = computed(() => parts.value.find((part) => part.id === allocation.value))
const revision = ref(0),
  selectedRevision = ref(0),
  off = ref(0),
  delta = ref<number>(),
  reason = ref(''),
  error = ref(''),
  lookupError = ref(''),
  listError = ref(''),
  receipt = ref(''),
  busy = ref(false)
const loading = ref(false),
  readingParts = ref(false),
  receiptOpening = ref('')
const dirty = computed(() => !!selected.value && (delta.value != null || !!reason.value))
watch(dirty, (value) => emit('dirty', value))
function canLeave() {
  return !busy.value && (!dirty.value || window.confirm('放弃本笔尚未登记的冲正？'))
}
onBeforeUnmount(() => {
  count++
  selectionRequest++
})
let count = 0,
  selectionRequest = 0,
  op: { key: string; id: string } | undefined
function turnPage(delta: number) {
  if (!canLeave()) return
  selectionRequest++
  off.value += delta
  selected.value = undefined
  lookupError.value = ''
  void read()
}
async function read() {
  const n = ++count
  loading.value = true
  try {
    const [o, c] = await Promise.all([
      props.api.get<{ data: Opening[]; meta: { factory_revision: number } }>('/opening-balances', {
        offset: off.value,
      }),
      props.actions.includes('read')
        ? props.api.get<{ data: Candidate[] }>('/takeover-candidates', { offset: off.value })
        : { data: [] },
    ])
    if (n !== count) return
    listError.value = ''
    if (selected.value) {
      const current = o.data.find((row) => row.id === selected.value?.id)
      if (!current || current.version !== selected.value.version) {
        if (!canLeave()) {
          listError.value = '本笔期初已变更，已保留原行和未提交的冲正。'
          return
        }
        selectionRequest++
        selected.value = undefined
        readingParts.value = false
      }
    }
    rows.value = o.data
    candidates.value = c.data
    revision.value = o.meta.factory_revision
  } catch {
    if (n === count) listError.value = '账目读取失败，请刷新。'
  } finally {
    if (n === count) loading.value = false
  }
}
async function select(o: Opening) {
  if (!canLeave()) return
  const request = ++selectionRequest
  if (selected.value?.id === o.id && !lookupError.value) {
    selected.value = undefined
    readingParts.value = false
    return
  }
  readingParts.value = true
  selected.value = o
  selectedRevision.value = revision.value
  parts.value = []
  allocation.value = ''
  delta.value = undefined
  reason.value = ''
  op = undefined
  error.value = ''
  lookupError.value = ''
  try {
    const r = await props.api.get<{ data: Allocation[] }>('/opening-balances/' + o.id + '/allocations')
    if (selected.value?.id === o.id && request === selectionRequest) {
      parts.value = r.data
      allocation.value = r.data.length === 1 ? r.data[0]!.id : ''
    }
  } catch {
    if (selected.value?.id === o.id && request === selectionRequest) lookupError.value = '分摊依据读取失败。'
  } finally {
    if (request === selectionRequest) readingParts.value = false
  }
}
async function correct() {
  if (!selected.value || busy.value) return
  const o = selected.value
  const body = {
    allocation_id: allocation.value,
    delta: delta.value,
    reason: reason.value,
    expected_version: o.version,
    expected_revision: selectedRevision.value,
  }
  const key = JSON.stringify([o.id, body])
  if (!op || op.key !== key) op = { key, id: crypto.randomUUID() }
  busy.value = true
  error.value = ''
  try {
    const result = await props.api.post<{ operation_id: string }>(
      '/opening-balances/' + o.id + '/corrections',
      { ...body, operation_id: op.id },
    )
    receiptOpening.value = o.id
    receipt.value = result.operation_id
    selected.value = undefined
    op = undefined
    await read()
  } catch (e) {
    error.value =
      axios.isAxiosError(e) && typeof e.response?.data?.detail === 'string'
        ? e.response.data.detail
        : '冲正未完成，可用相同操作重试。'
  } finally {
    busy.value = false
  }
}
onMounted(read)
</script>
<template>
  <section class="station-page role-desk ledger-desk">
    <header class="role-heading">
      <BookOpenCheck :size="21" />
      <h2>期初与候选</h2>
      <span v-if="revision">厂区修订 {{ revision }}</span>
    </header>
    <p v-if="loading" class="role-status" role="status">正在读取期初和受权队列…</p>
    <div class="ledger-columns">
      <section class="desk-pane ledger-register space-y-3">
        <h2 class="pane-title"><Layers3 :size="17" />已确认期初</h2>
        <p v-if="!loading && !listError && !rows.length" class="text-sm text-muted-foreground">
          本厂暂无已确认期初。
        </p>
        <ul class="divide-y text-sm">
          <li v-for="o in rows" :key="o.id" class="ledger-entry" :data-selected="selected?.id === o.id">
            <button
              class="break-all text-left"
              :aria-pressed="selected?.id === o.id"
              :aria-expanded="selected?.id === o.id"
              @click="select(o)"
            >
              需求 {{ o.demand_code || o.demand_id }} · 当前 {{ o.net }} 啤</button
            ><small class="block text-muted-foreground"
              >截止 {{ shanghaiTime(o.cutoff) }} · 期初 {{ o.initial }} 啤 · v{{ o.version }}</small
            >
            <section v-if="selected?.id === o.id" class="opening-allocation" aria-label="原始分摊依据">
              <h3>原始分摊依据</h3>
              <p v-if="readingParts" role="status">正在读取原始分摊…</p>
              <p v-else-if="lookupError" role="alert">
                {{ lookupError }} <button @click="select(o)">重试</button>
              </p>
              <p v-else-if="!parts.length">本笔尚无可核对的原始分摊。</p>
              <ul v-else>
                <li v-for="a in parts" :key="a.id">
                  <strong>{{ a.machine_code || '机台待核' }}</strong> · {{ a.sheet || '来源表待核' }} 第
                  {{ a.row_no ?? '待核' }} 行 · 原分摊 {{ a.initial }} 啤 · 当前 {{ a.net }} 啤
                </li>
              </ul>
              <form
                v-if="actions.includes('opening_correct')"
                class="ledger-correction grid gap-2 text-sm"
                @submit.prevent="correct"
              >
                <p>冲正需求 {{ o.demand_code || o.demand_id }} · 当前 {{ o.net }} 啤</p>
                <label
                  >原始分摊<select
                    :disabled="busy"
                    required
                    v-model="allocation"
                    class="block w-full rounded border p-2"
                  >
                    <option value="">请选择要冲正的原始分摊</option>
                    <option v-for="a in parts" :key="a.id" :value="a.id">
                      {{ a.sheet }} {{ a.row_no }} 行 · 机台 {{ a.machine_code }} · 原分摊 {{ a.initial }} 啤 ·
                      可冲 {{ a.net }} 啤
                    </option>
                  </select></label
                >
                <p v-if="selectedAllocation" role="status" class="text-sm font-medium">
                  原分摊 {{ selectedAllocation.initial }} 啤 · 本笔可冲 {{ selectedAllocation.net }} 啤
                </p>
                <label
                  >冲正差额（负整数）<input
                    :disabled="busy"
                    required
                    type="number"
                    :min="selectedAllocation ? -selectedAllocation.net : undefined"
                    max="-1"
                    step="1"
                    v-model.number="delta"
                    class="block w-full rounded border p-2"
                /></label>
                <label
                  >冲正原因<input
                    :disabled="busy"
                    required
                    v-model="reason"
                    class="block w-full rounded border p-2" /></label
                ><Button :disabled="busy || !selectedAllocation?.net">确认冲正</Button>
              </form>
              <p v-if="error" role="alert">{{ error }}</p>
            </section>
            <p v-if="receipt && receiptOpening === o.id" role="status" class="break-all">
              冲正回执 {{ receipt }}
            </p>
          </li>
        </ul>

        <div class="flex flex-wrap gap-2">
          <Button size="sm" variant="outline" :disabled="!off" @click="turnPage(-50)">上一页</Button
          ><Button
            size="sm"
            variant="outline"
            :disabled="rows.length < 50 && candidates.length < 50"
            @click="turnPage(50)"
            >下一页</Button
          ><Button size="sm" variant="outline" @click="read">刷新</Button>
        </div>
        <p v-if="listError" role="alert">{{ listError }}</p>
        <p v-if="receipt && !rows.some((row) => row.id === receiptOpening)" role="status" class="break-all">
          冲正回执 {{ receipt }}
        </p>
      </section>
      <section v-if="actions.includes('read')" class="desk-pane candidate-register space-y-3">
        <h2 class="pane-title"><ListOrdered :size="17" />接管候选队列</h2>
        <p v-if="!loading && !listError && !candidates.length" class="text-sm text-muted-foreground">
          本厂暂无已确认接管候选。
        </p>
        <ul class="divide-y text-sm">
          <li v-for="c in candidates" :key="c.id" class="candidate-entry">
            <b class="candidate-rank">#{{ c.sequence }}</b>
            <div>
              {{ c.sheet || '来源' }}第 {{ c.row_no ?? c.sequence }} 行 ·
              {{
                c.observed_state === 'in_machine'
                  ? '已核在机'
                  : c.observed_state === 'waiting'
                    ? '未开工'
                    : '待核实'
              }}<small class="block text-muted-foreground"
                >机台 {{ c.machine_code || c.machine_id }} · 需求 {{ c.demand_code || c.demand_id }}</small
              >
            </div>
          </li>
        </ul>
      </section>
    </div>
  </section>
</template>
<style scoped>
.opening-allocation {
  margin-top: 8px;
  padding: 8px 10px;
  border-left: 2px solid #497e69;
  background: #f9fcfa;
}
.opening-allocation h3 {
  font-size: 12px;
  font-weight: 650;
  color: #315a4c;
}
.opening-allocation ul {
  margin: 4px 0;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
.opening-allocation .ledger-correction {
  margin-top: 8px;
}
</style>
