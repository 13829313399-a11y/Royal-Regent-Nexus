<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { directoryFactoryLabel } from '@/lib/directoryLabels'
import { Expand, RefreshCw, Radio, Pause, Play } from '@lucide/vue'
import type { PlanningApi } from '@/api/injectionPlanning'
import { failure, shown, stateName } from './dailyTypes'
const props = defineProps<{ api: PlanningApi }>()
interface Job {
  sequence: number
  mold: string
  name: string
  order_no: string
  actual: string
  required: number | null
  completed: number | null
  balance: number | null
  end: string | null
  start: string | null
  locked: boolean
  ready: boolean
  next_setup: string | null
}
interface Board {
  as_of: string
  factory_id: string
  revision: number
  published: string | null
  groups: { machine: string; workshop: string | null; queue: Job[] }[]
}
const board = shallowRef<Board>(),
  error = ref(''),
  el = ref<HTMLElement>(),
  paused = ref(false),
  page = ref(0),
  clock = ref(Date.now()),
  busy = ref(false)
const wall = ref<HTMLElement>()
const width = ref(0)
const height = ref(0)
// One row of cards per page keeps the whole queue visible to an unattended screen.
const cardsPerPage = computed(() => Math.max(1, Math.min(6, Math.floor((width.value + 16) / 432))))
const jobsPerCard = computed(() => Math.max(1, Math.min(4, Math.floor((height.value - 70) / 188))))
watch(
  wall,
  (element, _previous, onCleanup) => {
    if (!element) return
    const measure = () => {
      const rect = element.getBoundingClientRect()
      width.value = rect.width
      height.value = rect.height
    }
    measure()
    const observer = typeof ResizeObserver === 'undefined' ? undefined : new ResizeObserver(measure)
    observer?.observe(element)
    window.addEventListener('resize', measure)
    onCleanup(() => {
      observer?.disconnect()
      window.removeEventListener('resize', measure)
    })
  },
  { flush: 'post' },
)
const pages = computed(() => {
  const all: {
    machine: string
    workshop: string | null
    queue: Job[]
    part: number
    parts: number
  }[] = []
  for (const g of board.value?.groups ?? [])
    for (let i = 0; i < g.queue.length; i += jobsPerCard.value)
      all.push({
        ...g,
        queue: g.queue.slice(i, i + jobsPerCard.value),
        part: Math.floor(i / jobsPerCard.value) + 1,
        parts: Math.ceil(g.queue.length / jobsPerCard.value),
      })
  return all
})
const total = computed(() => Math.max(1, Math.ceil(pages.value.length / cardsPerPage.value)))
const runningMachines = computed(() =>
  (board.value?.groups ?? []).flatMap((group) =>
    group.queue.filter((job) => job.actual === 'running').map((job) => ({ machine: group.machine, job })),
  ),
)
const visibleCards = computed(() => {
  const first = page.value * cardsPerPage.value
  return pages.value.slice(first, first + cardsPerPage.value)
})
watch(total, (count) => {
  page.value = Math.min(page.value, count - 1)
})
const stale = computed(
  () => !!error.value || (!!board.value && clock.value - new Date(board.value.as_of).getTime() > 65000),
)
let timer: ReturnType<typeof setInterval>,
  tick = 0,
  active = true
async function refresh() {
  if (busy.value) return
  busy.value = true
  try {
    const result = await props.api.get<Board>('/board')
    if (!active) return
    board.value = result
    error.value = ''
    page.value = Math.min(page.value, total.value - 1)
  } catch (e) {
    if (!active) return
    error.value = failure(e)
    const status = (e as { response?: { status: number } }).response?.status
    if (status === 403 || status === 401 || status === 503) board.value = undefined
  } finally {
    busy.value = false
  }
}
function fullscreen() {
  if (document.fullscreenElement) void document.exitFullscreen()
  else
    void el.value?.requestFullscreen().catch(() => {
      error.value = '当前设备无法进入全屏'
    })
}
onMounted(() => {
  paused.value = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
  void refresh()
  timer = setInterval(() => {
    clock.value = Date.now()
    tick++
    if (tick % 15 === 0 && !paused.value) page.value = (page.value + 1) % total.value
    if (tick % 20 === 0) void refresh()
  }, 1000)
})
onBeforeUnmount(() => {
  active = false
  clearInterval(timer)
})
</script>
<template>
  <section ref="el" class="shop-floor" aria-labelledby="shop-title">
    <header>
      <div>
        <span class="floor-id"
          ><Radio :size="15" /> {{ board ? directoryFactoryLabel(board.factory_id) : '读取厂区中' }} ·
          生产现场</span
        >
        <h2 id="shop-title">车间生产队列</h2>
      </div>
      <div class="board-meta">
        <b>{{ stale ? '数据已陈旧' : board?.published ? '正式发布' : '等待首次发布' }}</b
        ><span v-if="board">最后同步 {{ shown(board.as_of, 'at') }} · 修订 {{ board.revision }}</span>
      </div>
      <nav aria-label="看板控制">
        <button @click="refresh" aria-label="刷新大屏"><RefreshCw /></button
        ><button v-if="total > 1" @click="paused = !paused" :aria-label="paused ? '继续轮换' : '暂停轮换'">
          <component :is="paused ? Play : Pause" /></button
        ><button @click="fullscreen" aria-label="全屏显示"><Expand /></button>
      </nav>
    </header>
    <p v-if="error" role="alert">{{ error }} <button @click="refresh">重新连接</button></p>
    <p v-if="!board && !error" role="status">正在读取已发布计划…</p>
    <div v-if="board && !board.groups.length" class="board-empty">尚无已发布车间队列</div>
    <aside v-if="runningMachines.length" class="live-machine-strip" aria-label="已发布队列中的在机任务">
      <h3><Radio :size="15" />当前在机</h3>
      <div v-for="entry in runningMachines" :key="entry.machine + entry.job.sequence">
        <b>{{ entry.machine }}</b
        ><span>{{ entry.job.order_no || '单号待核' }}</span
        ><small>欠 {{ shown(entry.job.balance) }} 啤</small>
      </div>
    </aside>
    <div v-if="board?.groups.length" ref="wall" class="machine-wall" :style="{ '--cards': cardsPerPage }">
      <article v-for="g in visibleCards" :key="g.machine + g.part">
        <div class="machine-name">
          <small>{{ g.workshop || '车间待核' }}</small>
          <h3 :title="g.machine">{{ g.machine }}</h3>
          <span>{{ g.parts > 1 ? g.part + ' / ' + g.parts + ' 组' : g.queue.length + ' 项' }}</span>
        </div>
        <ol>
          <li v-for="j in g.queue" :key="j.sequence" :class="{ running: j.actual === 'running' }">
            <div class="board-order">
              #{{ j.sequence }} · {{ stateName[j.actual] || '待核实' }} ·
              {{ j.ready ? '已齐料' : '未确认齐料' }}
            </div>
            <strong :title="[j.mold, j.name].filter(Boolean).join(' · ')"
              >{{ j.mold || '工模待核' }} <span>{{ j.name }}</span></strong
            >
            <div class="job-reference" :title="j.order_no">单号 {{ j.order_no || '待核实' }}</div>
            <div class="board-qty">
              <span
                >订单啤 <b>{{ shown(j.required) }}</b></span
              ><span
                >已啤 <b>{{ shown(j.completed) }}</b></span
              ><span
                >欠啤 <b>{{ shown(j.balance) }}</b></span
              >
            </div>
            <div class="board-times">
              <small v-if="j.next_setup">预计切换 {{ shown(j.next_setup, 'at') }}</small>
              <small>预计完工 {{ shown(j.end, 'end') }}</small>
            </div>
          </li>
        </ol>
      </article>
    </div>
    <footer v-if="board?.groups.length">
      <button :disabled="total === 1" @click="page = (page + total - 1) % total">上一组</button>
      {{ page + 1 }} / {{ total }}
      <button :disabled="total === 1" @click="page = (page + 1) % total">下一组</button>
    </footer>
  </section>
</template>
<style scoped>
.shop-floor {
  --wall: #102c30;
  --line: #416165;
  --mint: #88ead3;
  background: var(--wall);
  color: #f3fbfb;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  height: 100%;
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: clamp(10px, 1.4vw, 24px);
  border-radius: 0;
}
.shop-floor:fullscreen {
  height: 100dvh;
  min-height: 0;
  overflow: auto;
  border-radius: 0;
}
.shop-floor header,
.machine-name,
.shop-floor nav,
.floor-id,
.shop-floor footer,
.board-qty {
  display: flex;
  align-items: center;
  gap: 12px;
}
.shop-floor header {
  flex-wrap: wrap;
  border-bottom: 1px solid var(--line);
  padding-bottom: 16px;
}
.floor-id,
.board-order {
  color: var(--mint);
  font-size: 13px;
  font-weight: 650;
}
.shop-floor h2 {
  font-size: clamp(24px, 2.5vw, 44px);
  font-weight: 650;
}
.board-meta {
  margin-left: auto;
  display: grid;
  color: #c6d9d9;
}
.board-meta b {
  color: var(--mint);
}
.shop-floor button {
  padding: 8px;
  border: 1px solid var(--line);
  border-radius: 6px;
}
.machine-wall {
  display: grid;
  flex: 1 1 0;
  min-height: 0;
  grid-template-columns: repeat(var(--cards, 1), minmax(0, 1fr));
  grid-template-rows: minmax(0, 1fr);
  align-items: start;
  gap: 16px;
  margin-top: 18px;
}
.machine-wall article {
  container-type: inline-size;
  border: 1px solid var(--line);
  background: #19383c;
  border-radius: 8px;
  overflow: hidden;
}
.machine-name {
  background: #28484b;
  padding: 10px 14px;
}
.machine-name h3 {
  font-size: 26px;
  font-weight: 750;
}
.machine-name span {
  margin-left: auto;
}
.machine-wall li {
  padding: 9px 14px;
  line-height: 1.25;
  border-top: 1px solid var(--line);
}
.machine-wall li.running {
  box-shadow: inset 4px 0 var(--mint);
}
.machine-wall li strong {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: clamp(19px, 1.5vw, 28px);
  line-height: 1.25;
}
.machine-wall li strong span {
  font-size: 0.75em;
  color: #d8e8e7;
}
.board-qty {
  font-variant-numeric: tabular-nums;
  flex-wrap: wrap;
  margin: 5px 0;
}
.board-qty b {
  font-size: 1.35em;
}
.board-empty {
  padding: 40px;
  text-align: center;
}
.shop-floor footer {
  justify-content: center;
  margin: 15px;
}
.shop-floor small {
  color: #c9dada;
}
.machine-name h3,
.machine-name small,
.job-reference {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.machine-name span {
  flex-shrink: 0;
}
.job-reference {
  color: #d8e8e7;
  font-variant-numeric: tabular-nums;
}
.board-times {
  display: flex;
  flex-wrap: wrap;
  gap: 0 12px;
}
.shop-floor footer {
  flex-shrink: 0;
  margin: 10px 0 0;
}
@container (max-width: 345px) {
  .machine-name {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    grid-template-areas: 'workshop part' 'machine machine';
    gap: 2px 6px;
    padding: 7px 10px;
  }
  .machine-name small {
    grid-area: workshop;
  }
  .machine-name span {
    grid-area: part;
  }
  .machine-name h3 {
    grid-area: machine;
    white-space: normal;
    overflow-wrap: anywhere;
    line-height: 1.15;
  }
}
.shop-floor button:disabled {
  opacity: 0.55;
}
.shop-floor {
  background: linear-gradient(105deg, #0e282e 0%, #15383d 85%);
}
.shop-floor header {
  padding-bottom: 9px;
}
.floor-id {
  letter-spacing: 0.08em;
}
.shop-floor h2 {
  line-height: 1.18;
  letter-spacing: -0.03em;
}
.live-machine-strip {
  display: flex;
  align-items: stretch;
  overflow: auto;
  flex: none;
  margin-top: 10px;
  border-block: 1px solid #4e7572;
  background: #1b4142;
}
.live-machine-strip h3,
.live-machine-strip > div {
  display: flex;
  align-items: center;
  gap: 9px;
  white-space: nowrap;
  padding: 7px 13px;
}
.live-machine-strip h3 {
  color: #a9f1d8;
  font-size: 13px;
}
.live-machine-strip > div {
  border-left: 1px solid #496968;
}
.live-machine-strip b {
  font-family: var(--station-mono);
}
.machine-wall {
  margin-top: 10px;
  gap: 12px;
}
.machine-wall article {
  border-radius: 3px;
  border-color: #436366;
}
.machine-name {
  border-top: 3px solid #80c4ab;
  background: #254c50;
}
.machine-wall li.running {
  background: #244e49;
}
.job-reference {
  font: 650 clamp(16px, 1.3vw, 24px)/1.18 var(--station-mono);
  color: #fff;
}
.machine-wall li strong {
  font-size: clamp(16px, 1.15vw, 23px);
  color: #d9e9e4;
}
@media (max-width: 640px) {
  .shop-floor {
    padding: 8px;
  }
  .shop-floor header {
    gap: 5px 10px;
  }
  .shop-floor h2 {
    font-size: 24px;
  }
  .board-meta {
    font-size: 11px;
  }
  .shop-floor nav {
    margin-left: auto;
  }
  .live-machine-strip {
    margin-top: 5px;
  }
  .live-machine-strip h3,
  .live-machine-strip > div {
    padding: 4px 7px;
    font-size: 11px;
    gap: 4px;
  }
  .machine-wall {
    margin-top: 5px;
  }
}
</style>
