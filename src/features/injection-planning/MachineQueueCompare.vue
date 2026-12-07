<script setup lang="ts">
import { ref, computed, onMounted, watch } from 'vue'
import { ArrowRightLeft, LockKeyhole, MoveRight, X, Cpu, GitCompareArrows } from '@lucide/vue'
import type { PlanningApi } from '@/api/injectionPlanning'
import type { Inspection, Job } from './scheduleTypes'
import { failure } from './dailyTypes'

const props = defineProps<{
  api: PlanningApi
  published?: string | null
  planStatus?: string
  saved: Job[]
  jobs: Job[]
  machines: { id: string; code: string }[]
  active?: Job
  editable: boolean
}>()
const emit = defineEmits<{ close: []; place: [id: string, machine: string, position: number] }>()
const panel = ref<HTMLElement>()
onMounted(() => panel.value?.focus({ preventScroll: true }))
const released = ref<Job[]>([]),
  loading = ref(false),
  error = ref(''),
  retry = ref(0)
const left = ref(''),
  right = ref(''),
  position = ref<number>(),
  basis = ref<'edited' | 'released'>('edited')
watch(
  [() => props.published, retry],
  async ([id], _, cleanup) => {
    let valid = true
    cleanup(() => {
      valid = false
    })
    released.value = []
    error.value = ''
    loading.value = !!id
    if (!id) return
    try {
      const response = await props.api.get<Inspection>('/schedule/drafts/' + id)
      if (valid) released.value = response.tasks
    } catch (e) {
      if (valid) error.value = failure(e)
    } finally {
      if (valid) loading.value = false
    }
  },
  { immediate: true },
)
const machineOptions = computed(() => {
  const byId = new Map<string, string>()
  for (const j of [...released.value, ...props.saved]) if (j.machine_id) byId.set(j.machine_id, j.machine)
  for (const m of props.machines) byId.set(m.id, m.code)
  return [...byId]
    .map(([id, code]) => ({ id, code }))
    .sort((a, b) => a.code.localeCompare(b.code, 'zh-CN', { numeric: true }))
})
const isDraft = computed(() => !props.planStatus || props.planStatus === 'draft')
const versionLabel = computed(
  () =>
    ({ published: '所选正式队列', superseded: '所选历史队列', discarded: '已撤销草稿队列' })[
      props.planStatus || ''
    ] || '当前草稿队列',
)
const original = computed(() => props.saved.find((j) => j.demand_id === props.active?.demand_id))
watch(
  () => props.active?.demand_id,
  () => {
    left.value = props.active?.machine_id || original.value?.machine_id || ''
    right.value = props.active?.machine_id !== left.value ? props.active?.machine_id || '' : ''
    position.value = props.active?.sequence
  },
  { immediate: true },
)
const queue = (machine: string) =>
  (basis.value === 'edited' ? props.jobs.filter((j) => !j.remove) : released.value)
    .filter((j) => j.machine_id === machine)
    .sort((a, b) => a.sequence - b.sequence || a.code.localeCompare(b.code))
const lanes = computed(() => [queue(left.value), queue(right.value)])
const destination = computed(() => machineOptions.value.find((m) => m.id === right.value)?.code)
const occupied = computed(() =>
  props.jobs.filter(
    (j) =>
      !j.remove &&
      j.machine_id === right.value &&
      j.sequence === position.value &&
      j.demand_id !== props.active?.demand_id,
  ),
)
const moldClaims = computed(() =>
  props.active?.mold_id
    ? props.jobs.filter(
        (j) =>
          !j.remove &&
          j.demand_id !== props.active?.demand_id &&
          j.mold_id === props.active?.mold_id &&
          j.machine_id !== right.value,
      )
    : [],
)
const valid = computed(
  () =>
    isDraft.value &&
    props.editable &&
    !!props.active &&
    !props.active.locked &&
    !props.active.remove &&
    left.value === props.active.machine_id &&
    basis.value === 'edited' &&
    !!right.value &&
    Number.isInteger(position.value) &&
    position.value! >= 1 &&
    position.value! <= 100000,
)
function place() {
  if (props.active && valid.value) emit('place', props.active.demand_id, right.value, position.value!)
}
function flip() {
  const old = left.value
  left.value = right.value
  right.value = old
}
</script>
<template>
  <section
    ref="panel"
    id="compare-workspace"
    class="queue-comparison"
    aria-labelledby="compare-title"
    tabindex="-1"
    @keydown.esc.stop.prevent="emit('close')"
  >
    <header>
      <div>
        <GitCompareArrows :size="18" />
        <h3 id="compare-title">双机队列对照</h3>
      </div>
      <label
        >队列依据<select v-model="basis">
          <option value="edited">{{ versionLabel }}</option>
          <option value="released">正式发布队列</option>
        </select></label
      >
      <button aria-label="关闭双机对照" @click="emit('close')"><X :size="16" /></button>
    </header>
    <div class="compare-selectors">
      <label
        >来源机台<select v-model="left">
          <option value="">选择机台</option>
          <option v-for="m in machineOptions" :key="m.id" :value="m.id">{{ m.code }}</option>
        </select></label
      >
      <button aria-label="交换来源和目标机台" @click="flip"><ArrowRightLeft :size="16" /></button>
      <label
        >目标机台<select v-model="right">
          <option value="">选择机台</option>
          <option v-for="m in machineOptions" :key="m.id" :value="m.id">{{ m.code }}</option>
        </select></label
      >
    </div>
    <p v-if="basis === 'released' && loading" role="status">正在读取完整发布队列…</p>
    <p v-else-if="basis === 'released' && error" role="alert">
      {{ error }} <button @click="retry++">重试</button>
    </p>
    <p v-else-if="basis === 'released' && !published" role="status">本厂尚无正式发布队列。</p>
    <div v-else class="compare-lanes">
      <section v-for="(jobsInLane, i) in lanes" :key="i" class="compare-lane">
        <h4>
          <Cpu :size="15" />{{ i === 0 ? '来源队列' : '目标队列'
          }}<span v-if="i === 0 ? left : right">{{ jobsInLane.length }} 项</span>
        </h4>
        <p v-if="!(i === 0 ? left : right)">请选择{{ i === 0 ? '来源' : '目标' }}机台。</p>
        <p v-else-if="!jobsInLane.length">该机台在所选版本中没有任务。</p>
        <ol v-else :aria-label="i === 0 ? '完整来源队列' : '完整目标队列'">
          <li
            v-for="j in jobsInLane"
            :key="j.demand_id"
            :class="{
              'is-current': j.demand_id === active?.demand_id,
              'is-position': basis === 'edited' && isDraft && i === 1 && j.sequence === position,
            }"
          >
            <span class="queue-rank">#{{ j.sequence }}</span>
            <div>
              <strong>{{ j.code }}</strong
              ><small>{{ j.mold || '工模待核' }} · {{ j.locked ? '已锁定' : '未锁定' }}</small>
            </div>
            <LockKeyhole v-if="j.locked" aria-label="已锁定" :size="13" />
          </li>
        </ol>
      </section>
    </div>
    <p v-if="basis === 'released' && published" class="released-note">
      只读正式队列 · 拟移入位置和校验在当前草稿中查看。
    </p>
    <div v-if="active && basis === 'edited' && isDraft" class="compare-placement">
      <div>
        <strong>{{ active.code }}</strong
        ><span>{{ active.mold || '工模待核' }} · {{ active.locked ? '已锁定' : '未锁定' }}</span>
      </div>
      <p v-if="left !== active.machine_id && basis === 'edited'">
        所选需求来自 {{ active.machine || '待指定机台' }}。<button @click="left = active.machine_id">
          定位到来源机台
        </button>
      </p>
      <label
        >拟移入位置<input
          type="number"
          v-model.number="position"
          min="1"
          max="100000"
          :disabled="!editable || active.locked"
      /></label>
      <button class="action" :disabled="!valid" @click="place"><MoveRight :size="15" />应用到草稿</button>
      <p v-if="right && occupied.length" class="compare-warning">
        拟定队位已被 {{ occupied.map((j) => j.code).join('、') }} 占用。
      </p>
      <p v-if="right && moldClaims.length">
        同一实体模在其他机台还有 {{ moldClaims.length }} 项任务，保存后按时段校验占用。
      </p>
      <p v-if="destination">
        目标 {{ destination }} #{{ position || '—' }} · 服务端保存校验后更新预计完工与变更影响。
      </p>
    </div>
  </section>
</template>
<style scoped>
.queue-comparison {
  min-width: 0;
  border-block: 2px solid #287261;
  background: #f0f6f4;
}
.queue-comparison header,
.queue-comparison header > div,
.compare-lane h4,
.compare-selectors,
.compare-placement {
  display: flex;
  align-items: center;
  gap: 8px;
}
.queue-comparison header {
  padding: 10px 12px;
  background: #183b42;
  color: white;
  flex-wrap: wrap;
}
.queue-comparison header > div {
  margin-right: auto;
}
.queue-comparison h3,
.compare-lane h4 {
  font-weight: 650;
}
.queue-comparison header select {
  color: #183b42;
}
.queue-comparison header label {
  font-size: 12px;
}
.compare-selectors {
  align-items: end;
  padding: 9px 12px;
}
.compare-selectors label {
  flex: 1;
  min-width: 0;
}
.compare-lanes {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  border-top: 1px solid #cadbd5;
}
.compare-lane {
  min-width: 0;
}
.compare-lane + .compare-lane {
  border-left: 1px solid #b8cdc6;
}
.compare-lane h4 {
  padding: 7px 9px;
  background: #e2ece8;
  font-size: 12px;
}
.compare-lane h4 span {
  margin-left: auto;
}
.compare-lane p {
  color: #506861;
  padding: 10px;
  font-size: 12px;
}
.compare-lane ol {
  max-height: 38dvh;
  overflow: auto;
}
.compare-lane li {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 6px 8px;
  border-bottom: 1px solid #d7e3de;
}
.compare-lane li strong,
.queue-rank {
  font-family: var(--station-mono);
  font-size: 12px;
  overflow-wrap: anywhere;
}
.compare-lane li small,
.compare-placement span {
  display: block;
  font-size: 11px;
  color: #42635c;
  overflow-wrap: anywhere;
}
.compare-lane .is-current {
  background: #d5ebe1;
}
.compare-lane .is-position {
  box-shadow: inset 3px 0 #a46c2c;
}
.compare-placement {
  flex-wrap: wrap;
  padding: 10px 12px;
  border-top: 1px solid #b6cdc3;
}
.compare-placement > div {
  margin-right: auto;
}
.compare-placement input {
  width: 72px;
}
.compare-placement p {
  width: 100%;
  font-size: 12px;
  color: #48655b;
}
.compare-placement p.compare-warning {
  color: #88491d;
}
@media (max-width: 520px) {
  .compare-lane li {
    gap: 3px;
    padding-inline: 4px;
  }
  .queue-rank {
    font-size: 10px;
  }
  .compare-placement {
    padding-inline: 7px;
  }
}
.queue-comparison header label {
  color: #e3f3ec;
}
.released-note {
  padding: 8px 12px;
  border-top: 1px solid #b6cdc3;
  color: #365b50;
  font-size: 12px;
}
</style>
