<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeftRight, ChevronRight, X } from '@lucide/vue'
import HandoverPanel from './HandoverPanel.vue'
import FloorQueue from './FloorQueue.vue'
import FloorPreparation from './FloorPreparation.vue'
import { allMachines, floorMachine, fromMachineList, pickMachine } from './machineLink'
import { plants, format, time, type Floor } from './model'

const props = defineProps<{ factory: string; floor?: Floor; lost: boolean }>()
const emit = defineEmits<{ retry: [] }>()
const route = useRoute()
const router = useRouter()
const machine = computed(() => floorMachine(route.query.machine))
const step = computed(() => (machine.value ? props.floor?.steps?.[machine.value] : undefined))
const split = computed(() => !!machine.value && fromMachineList(router, props.factory))
const index = ref<HTMLElement>()
const title = ref<HTMLElement>()
const picker = ref<HTMLDialogElement>()
const search = ref('')
const showCompleted = ref(false)
const preparation = ref('')
const focusPreparation = ref('')
const pendingIssue = computed(
  () => new Set(props.floor?.feedback?.filter((x) => !x.closedAt).map((x) => x.machine)),
)
const nearest = computed(() => {
  const map = new Map<string, string>()
  for (const p of props.floor?.preparations ?? [])
    if (!map.has(p.machine)) map.set(p.machine, p.prepare)
  return map
})
const byMachine = computed(() => {
  const map = new Map<string, Floor['rows']>()
  for (const row of props.floor?.rows ?? []) {
    const list = map.get(row.machine) ?? []
    list.push(row)
    map.set(row.machine, list)
  }
  return map
})
type StationRow = Floor['rows'][number]
function station(id: string) {
  const rows = byMachine.value.get(id) || []
  const pending = rows.filter((r) => r.left > 0)
  const state = props.floor?.steps?.[id]
  const installed = state?.tool
  const mounted = rows.find((r) => r.id === state?.currentId)
  const next = rows.find((r) => r.id === state?.nextId)
  const first = mounted ?? next ?? pending[0]
  const second = mounted ? next : pending.find((r) => r !== first)
  const preview: { row: StationRow; label: string }[] = []
  if (first)
    preview.push({
      row: first,
      label: mounted ? '在机' : installed ? '接排' : '首单',
    })
  if (second) preview.push({ row: second, label: '下一单' })
  return {
    id,
    rows,
    pending,
    installed,
    preview,
    current: first?.id,
    next: second?.id,
  }
}
const groups = computed(() => {
  const stations = new Set([
    ...byMachine.value.keys(),
    ...Object.keys(props.floor?.steps || {}),
    ...(props.floor?.held || []),
    ...pendingIssue.value,
  ])
  return new Map([...stations].map((id) => [id, station(id)]))
})
const group = computed(() => (machine.value ? groups.value.get(machine.value) : undefined))
const completeCount = computed(() =>
  group.value?.pending.length ? group.value.rows.length - group.value.pending.length : 0,
)
const held = computed(() =>
  (props.floor?.held ?? []).filter((id) => machine.value === undefined || id === machine.value),
)
const choices = computed(() =>
  [...new Set([...(props.floor?.stations || []), ...groups.value.keys()])]
    .sort((a, b) => a.localeCompare(b, 'zh-CN', { numeric: true }))
    .filter((id) => id.toLowerCase().includes(search.value.trim().toLowerCase())),
)
let prior: HTMLElement | undefined
let top = 0
watch(machine, async (id, was) => {
  if (was === undefined) {
    top = index.value?.scrollTop || 0
    prior = index.value?.contains(document.activeElement)
      ? (document.activeElement as HTMLElement)
      : prior
  }
  showCompleted.value = false
  picker.value?.close()
  await nextTick()
  if (id === undefined && index.value) {
    index.value.scrollTop = top
    if (prior?.isConnected) prior.focus({ preventScroll: true })
    else index.value.querySelector('button')?.focus({ preventScroll: true })
    prior = undefined
  } else title.value?.focus({ preventScroll: true })
})
function openPicker() {
  if (machine.value === undefined) prior = document.activeElement as HTMLElement
  search.value = ''
  picker.value?.showModal()
}
async function select(id?: string, task = '') {
  if (id === undefined) allMachines(router, props.factory)
  else await pickMachine(router, props.factory, id)
  if (machine.value === id) focusPreparation.value = task
  picker.value?.close()
}
</script>
<template>
  <main
    class="ic-paper ic-site"
    :class="{ 'ic-has-station': machine !== undefined, 'ic-together': split }"
  >
    <section
      v-if="machine === undefined || split"
      ref="index"
      class="ic-scroll ic-stations"
      aria-label="全部机台"
    >
      <div class="ic-floor-heading">
        <div>
          <h2>已发布安排</h2>
          <details v-if="floor?.version" class="ic-floor-time">
            <summary>排期及产量更新 {{ time(floor.updated) }}</summary>
            <small>已发布 V{{ floor.version }} · {{ time(floor.stamp) }}</small>
          </details>
        </div>
        <button class="ic-btn" aria-haspopup="dialog" @click="openPicker">
          <ArrowLeftRight />手动选机
        </button>
      </div>
      <FloorPreparation
        v-if="floor"
        :floor="floor"
        :active="machine ? focusPreparation : ''"
        :filter="preparation"
        :lost="lost"
        @filter="preparation = $event"
        @station="select"
      />
      <div v-if="floor && !groups.size && !preparation" class="ic-empty">尚无已发布安排</div>
      <template v-if="!preparation">
        <div
          v-for="item in groups.values()"
          :key="item.id"
          class="ic-station"
          :class="{ chosen: item.id === machine }"
        >
          <button
            class="ic-station-title"
            :aria-label="item.id + ' 机 · 查看交接'"
            :aria-current="item.id === machine ? 'true' : undefined"
            @click="select(item.id)"
          >
            <span class="ic-num"
              >{{ item.id }} 机<small v-if="floor?.held?.includes(item.id)" class="risk"
                >有任务撤下</small
              >
              <small v-else-if="item.installed && !item.preview.some((x) => x.label === '在机')"
                >在机 {{ item.installed }}</small
              >
              <small v-else-if="item.pending.length">{{ item.pending.length }} 条未完</small>
              <small v-if="pendingIssue.has(item.id)" class="ic-feedback-flag">反馈待处理</small>
              <small v-else-if="nearest.has(item.id)" class="ic-prep-flag"
                >{{ time(nearest.get(item.id)) }} 准备</small
              >
            </span>
            <span class="ic-peek">
              <span v-for="{ row: r, label } in item.preview" :key="r.id" class="ic-brief-line">
                <span>{{ label }}</span>
                <span
                  ><b>{{ r.tool }}</b> {{ r.name
                  }}<small>{{
                    [r.bill, r.color, r.material].filter(Boolean).join(' · ')
                  }}</small></span
                >
                <span>{{ r.left > 0 ? '欠 ' + format(r.left) + ' 啤' : '已完工' }}</span>
              </span>
              <span v-if="!item.preview.length">{{
                item.rows.length ? '已完工' : '暂无已发布任务'
              }}</span>
            </span>
            <span class="ic-to-machine">查看交接 <ChevronRight /></span>
          </button>
          <details v-if="item.rows.length">
            <summary>完整安排 · {{ item.rows.length }} 条</summary>
            <FloorQueue :group="item" />
          </details>
        </div>
      </template>
    </section>
    <section
      v-if="machine !== undefined"
      :key="machine || ''"
      class="ic-scroll ic-station-panel"
      aria-label="单机交接"
      @keydown.esc="!picker?.open && select()"
    >
      <div class="ic-floor-heading">
        <div>
          <h2 ref="title" tabindex="-1">
            {{ machine ? machine + ' 机' : '未识别机台' }}
          </h2>
          <details v-if="floor?.version" class="ic-floor-time">
            <summary>排期及产量更新 {{ time(floor.updated) }}</summary>
            <small>已发布 V{{ floor.version }} · {{ time(floor.stamp) }}</small>
          </details>
        </div>
        <button class="ic-btn" aria-haspopup="dialog" @click="openPicker">
          <ArrowLeftRight />切换机台
        </button>
        <button
          v-if="split"
          class="ic-icon ic-close-machine"
          aria-label="关闭单机交接"
          @click="select()"
        >
          <X />
        </button>
      </div>
      <div v-if="machine === null" role="alert" class="ic-alert danger">
        机台链接有误，请重新扫码或手动选机。
      </div>
      <div v-else-if="floor && !group && !step" class="ic-empty" role="status">
        该机台暂无已发布安排，请核对厂区和机号。
      </div>
      <div v-if="held.length" role="alert" class="ic-alert danger">
        机台或工模要求已变更，{{ held.join('、') }}
        的冲突任务及后续安排已撤下，请联系排期员。
      </div>
      <HandoverPanel
        v-if="floor && machine"
        :key="machine"
        :machine="machine"
        :floor="floor"
        :step="step"
        :focus-preparation="focusPreparation"
        :factory="factory"
        :lost="lost"
        @sync="emit('retry')"
      />
      <div v-if="!step && group" class="ic-floor">
        <button
          v-if="completeCount"
          class="ic-completed"
          :aria-expanded="showCompleted"
          @click="showCompleted = !showCompleted"
        >
          {{ showCompleted ? '收起' : '查看' }}已完工的 {{ completeCount }} 单
        </button>
        <FloorQueue
          :group="completeCount && !showCompleted ? { ...group, rows: group.pending } : group"
        />
      </div>
    </section>
    <div v-if="!floor && machine !== null" class="ic-empty ic-loading-site" role="status">
      <template v-if="lost"
        >未能读取现场安排。<button class="ic-btn" @click="emit('retry')">重试</button></template
      >
      <template v-else>读取发布版本…</template>
    </div>
    <dialog
      ref="picker"
      class="ic-dialog"
      aria-labelledby="ic-pick-title"
      @click.self="picker?.close()"
    >
      <section>
        <header>
          <h2 id="ic-pick-title">{{ plants[factory] }} · 选择机台</h2>
          <div class="ic-spacer" />
          <button class="ic-icon" autofocus aria-label="关闭选机" @click="picker?.close()">
            <X />
          </button>
        </header>
        <div class="ic-pick-tools">
          <input v-model="search" type="search" aria-label="查找机台" placeholder="输入机号查找" />
          <button class="ic-btn" @click="select()">查看全部</button>
        </div>
        <div class="ic-body">
          <div class="ic-pick-grid">
            <button
              v-for="id in choices"
              :key="id"
              class="ic-btn"
              :aria-pressed="id === machine"
              @click="select(id)"
            >
              {{ id }}<small v-if="floor?.held?.includes(id)" class="risk">有任务撤下</small>
            </button>
          </div>
          <p v-if="!choices.length" role="status">
            {{ !floor ? '尚未读取现场安排' : '没有符合条件的机台，请核对机号和发布情况。' }}
          </p>
        </div>
      </section>
    </dialog>
  </main>
</template>
<style scoped>
.ic .ic-site small.ic-feedback-flag {
  color: #984d0b;
  font-weight: 600;
}
.ic .ic-site small.ic-prep-flag {
  color: #1855aa;
  font-weight: 500;
}
.ic-floor-heading,
.ic-pick-tools {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.ic-floor-heading {
  position: sticky;
  top: 0;
  z-index: 1;
  padding: 14px 18px;
  background: white;
  border-bottom: 1px solid var(--line);
}
.ic-floor-heading h2 {
  font-size: 21px;
  overflow-wrap: anywhere;
}
.ic .ic-site details {
  padding: 0;
  border: 0;
}
.ic-floor-time {
  color: #49647f;
  font-size: 12px;
}
.ic-floor-time summary {
  cursor: pointer;
  padding-block: 2px;
}
.ic-floor-time small {
  font-size: inherit;
}
.ic-pick-tools {
  padding: 14px 16px 0;
}
.ic-pick-tools input {
  flex: 1;
}
.ic-pick-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(84px, 1fr));
  gap: 8px;
}
.ic .ic-pick-grid button {
  white-space: normal;
  overflow-wrap: anywhere;
  flex-direction: column;
  gap: 0;
  font-size: 16px;
  font-weight: 600;
}
.ic-pick-grid button[aria-pressed='true'] {
  border-color: var(--blue);
  color: #184ebd;
  background: #edf3ff;
}
.ic-floor,
.ic-alert {
  overflow-wrap: anywhere;
}
.ic .ic-completed {
  padding: 0 10px;
  min-height: 40px;
  font-size: 13px;
  color: #315999;
}
.ic .ic-btn,
.ic .ic-icon,
.ic .ic-pick-tools input {
  min-height: 44px;
}
.ic-dialog header {
  justify-content: space-between;
}
@media (max-width: 760px) {
  .ic-floor-heading {
    padding: 12px;
    gap: 8px;
  }
  .ic .ic-pick-tools input {
    font-size: 16px;
  }
}

.ic-site {
  position: relative;
  flex-direction: row;
  background: #f7f9fd;
}
.ic-stations,
.ic-station-panel {
  container-type: inline-size;
  min-width: 0;
  flex: 1;
  background: white;
}
.ic-station-panel {
  background: #f6f9fc;
}
.ic-station-panel h2:focus {
  outline: none;
}
.ic-floor-heading > div:first-child {
  flex: 1;
  min-width: 0;
}
.ic-station {
  border-bottom: 1px solid var(--line);
  padding-bottom: 3px;
}
.ic-station.chosen {
  background: #eff5ff;
  box-shadow: inset 3px 0 var(--blue);
}
.ic-station-title {
  display: flex;
  align-items: center;
  width: 100%;
  padding: 12px 18px 5px;
  text-align: left;
  gap: 20px;
  overflow-wrap: anywhere;
}
.ic-station-title:hover {
  background: #f4f8ff;
}
.ic-station summary {
  color: #426084;
  padding: 5px 18px;
  font-size: 12px;
  cursor: pointer;
  width: fit-content;
}
.ic-station details[open] {
  background: #f8fafc;
}
.ic-num {
  min-width: 95px;
  max-width: 27%;
  font-size: 17px;
  font-weight: 650;
  color: #133e70;
}
.ic-site .ic-num small,
.ic-brief-line small {
  display: block;
  font-weight: 400;
  font-size: 12px;
  margin-top: 2px;
  color: #4d6681;
}
.ic-site .ic-num small.risk {
  color: #af3429;
}
.ic-peek {
  flex: 1;
  min-width: 0;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}
.ic-brief-line {
  display: flex;
  gap: 12px;
  align-items: center;
  min-width: 0;
}
.ic-brief-line > span:first-child {
  font-size: 12px;
  color: #285791;
  background: #e9f1fe;
  border-radius: 4px;
  padding: 3px 6px;
  white-space: nowrap;
}
.ic-brief-line > span:last-child {
  font-variant-numeric: tabular-nums;
  font-size: 13px;
  color: #314967;
  margin-left: auto;
  white-space: nowrap;
}
.ic-to-machine {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  color: #1b56ba;
  font-size: 13px;
  white-space: nowrap;
}
.ic .ic-loading-site {
  position: absolute;
  top: 30%;
  left: 5%;
  right: 5%;
}
.ic-close-machine,
.ic-has-station .ic-stations {
  display: none;
}
@media (min-width: 960px) {
  .ic-together .ic-stations {
    display: block;
  }
  .ic-together .ic-stations .ic-floor-heading .ic-btn,
  .ic-together .ic-station-panel .ic-floor-time {
    display: none;
  }
  .ic-together .ic-station-panel {
    flex: 0 0 clamp(415px, 39%, 610px);
    border-left: 1px solid var(--line);
  }
  .ic .ic-close-machine {
    display: grid;
  }
}
@container (max-width: 1020px) {
  .ic-station-title {
    gap: 12px;
  }
  .ic-peek {
    grid-template-columns: minmax(0, 1fr);
    gap: 6px;
  }
  .ic-brief-line {
    gap: 8px;
  }
}
@container (max-width: 620px) {
  .ic-station-title {
    display: grid;
    grid-template-columns: 1fr auto;
    gap: 8px;
    padding: 10px 12px 4px;
  }
  .ic-num {
    max-width: none;
    display: flex;
    align-items: baseline;
    flex-wrap: wrap;
    gap: 5px 10px;
  }
  .ic-to-machine {
    grid-row: 1;
    grid-column: 2;
  }
  .ic-peek {
    grid-column: 1/-1;
  }
  .ic-station summary {
    padding-left: 12px;
  }
  .ic-floor-heading {
    gap: 6px;
    padding: 8px 12px;
  }
  .ic-floor-heading .ic-btn {
    flex-shrink: 0;
    padding-inline: 8px;
  }
}
</style>
