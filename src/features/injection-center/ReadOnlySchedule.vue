<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { ArrowLeft, ChevronDown, Eye, RefreshCw, Search } from '@lucide/vue'
import { format, lineStatus, plants, queryBoard, type Board, type Line } from './model'

const props = defineProps<{ factory: string; userId: string; userName: string }>()
const board = shallowRef<Board>()
const busy = ref(false)
const error = ref(false)
const term = ref('')
const state = ref('')
const expanded = ref('')
const page = ref(1)
const size = 60
let active = true

async function load() {
  if (busy.value) return
  busy.value = true
  error.value = false
  try {
    const next = await queryBoard(props.factory)
    if (!active) return
    if (next.factory !== props.factory || next.actor !== props.userId) throw new Error('排期范围已变更')
    board.value = next
    if (!states.value.includes(state.value)) state.value = ''
    page.value = Math.min(page.value, pages.value)
  } catch {
    board.value = undefined
    error.value = true
  } finally {
    busy.value = false
  }
}

onMounted(load)
onBeforeUnmount(() => { active = false })
const states = computed(() => Array.from(new Set(board.value?.rows.map(lineStatus))))
const rows = computed(() => {
  const q = term.value.trim().toLowerCase()
  return board.value?.rows.filter(r => (!state.value || lineStatus(r) === state.value)
    && (!q || [r.machine, r.mold, r.tool, r.bill, r.sku, r.name].some(v => v?.toLowerCase().includes(q)))) ?? []
})
const pages = computed(() => Math.max(1, Math.ceil(rows.value.length / size)))
const visible = computed(() => rows.value.slice((page.value - 1) * size, page.value * size))
const shots = computed(() => board.value?.shots.filter(s => s.line === expanded.value) ?? [])
watch([term, state], () => { page.value = 1; expanded.value = '' })
watch(page, () => { expanded.value = '' })

function stock(r: Line) {
  if (r.slot?.blocked) return '待核对'
  return r.slot?.stock?.replace('T', ' ').slice(0, 16) || '—'
}
</script>

<template>
  <main class="schedule">
    <header>
      <RouterLink :to="{ path: '/modules/production', query: { factory } }"><ArrowLeft :size="16" />生产部</RouterLink>
      <h1>注塑排产中枢</h1>
      <span class="badge"><Eye :size="15" />只读</span>
      <span class="identity">{{ plants[factory] }} · {{ userName }}</span>
    </header>
    <section aria-label="本厂排期" :aria-busy="busy">
      <div class="toolbar">
        <label class="search"><Search :size="16" />
          <input v-model="term" type="search" aria-label="查找排期" placeholder="制单、货号、品名、模号或机台" />
        </label>
        <select v-model="state" aria-label="排期状态">
          <option value="">全部状态</option>
          <option v-for="name in states" :key="name">{{ name }}</option>
        </select>
        <button :disabled="busy" @click="load"><RefreshCw :size="15" />{{ busy ? '读取中' : '刷新' }}</button>
      </div>
      <p v-if="error" role="alert">无法读取本厂排期。请核对当前账号和厂区后刷新。</p>
      <p v-else-if="!board" role="status">正在读取本厂排期…</p>
      <template v-else>
        <div class="info" role="status">
          <strong>共 {{ format(rows.length) }} 条明细</strong>
          <span v-if="board.version">当前排期 v{{ board.version }} · {{ board.releases ? '已发布 v' + board.releases : '尚未发布' }}</span>
        </div>
        <p v-if="!rows.length">{{ board.rows.length ? '没有符合筛选条件的排期。' : '本厂暂无排期。' }}</p>
        <div v-else class="scroll" tabindex="0" role="region" aria-label="排期明细">
          <table>
            <thead><tr>
              <th>制单 / 货号</th><th>机台</th><th>模号 / 品名</th><th>状态</th>
              <th class="number">已啤 / 需啤</th><th class="number">欠数</th>
              <th>预计入库</th><th>交期</th><th class="number">单价 / 啤</th><th class="number">剩余产值</th>
            </tr></thead>
            <tbody>
              <template v-for="r in visible" :key="r.id">
                <tr class="record" :class="{ open: expanded === r.id }">
                  <th scope="row">
                    <button class="detail" :aria-expanded="expanded === r.id" @click="expanded = expanded === r.id ? '' : r.id">
                      <ChevronDown :size="15" />{{ r.bill || '无制单号' }}
                    </button>
                    <small>{{ r.sku || '—' }}</small>
                  </th>
                  <td data-label="机台" class="machine">{{ r.machine || '—' }}</td>
                  <td data-label="模号 / 品名" class="mold">{{ r.mold || '—' }}<small>{{ r.name || '—' }}</small></td>
                  <td class="status">{{ lineStatus(r) }}</td>
                  <td class="number" data-label="已啤 / 需啤">{{ format(r.done) }} / {{ format(r.qty) }}</td>
                  <td class="number" data-label="欠数"><strong>{{ format(r.left) }}</strong></td>
                  <td data-label="预计入库">{{ stock(r) }}</td><td data-label="交期">{{ r.due || '—' }}</td>
                  <td class="number" data-label="单价 / 啤">{{ format(r.price) }}</td>
                  <td class="number" data-label="剩余产值">{{ format(r.value) }}</td>
                </tr>
                <tr v-if="expanded === r.id" class="expanded"><td colspan="10">
                  <div class="details">
                    <span>工模 {{ r.tool || '—' }}</span><span>原料 {{ r.material || '—' }}</span>
                    <span>颜色 {{ r.color || '—' }}</span><span>备注 {{ r.note || '—' }}</span>
                    <span v-if="r.slot?.blocked">{{ r.slot.issues.join('、') }}</span>
                  </div>
                  <div class="details"><strong>班产记录</strong><span v-if="!shots.length">暂未报数</span>
                    <span v-for="s in shots" :key="s.id">{{ s.day }} {{ s.shift }} · {{ format(s.qty) }} 啤</span>
                  </div>
                </td></tr>
              </template>
            </tbody>
          </table>
        </div>
        <footer v-if="pages > 1">
          <button :disabled="page <= 1" @click="page--">上一页</button>
          {{ page }} / {{ pages }}
          <button :disabled="page >= pages" @click="page++">下一页</button>
        </footer>
      </template>
    </section>
  </main>
</template>

<style scoped>
.schedule { min-height: 100dvh; background: #f2f5f6; color: #18344a; font-size: 14px; font-variant-numeric: tabular-nums }
header, .toolbar, .info, footer, .details { display: flex; align-items: center; gap: 12px; flex-wrap: wrap }
header { background: #102f42; padding: 14px clamp(14px, 2.4vw, 38px); color: white }
h1 { font-weight: 700; font-size: 19px }
a, .badge, .search, button { display: inline-flex; align-items: center; gap: 6px }
.badge { color: #a5f3db; border: 1px solid #387369; padding: 3px 9px; border-radius: 8px; font-size: 13px }
.identity { margin-left: auto; color: #d9e6ed; overflow-wrap: anywhere }
section { padding: clamp(12px, 2.4vw, 38px); padding-right: max(34px, 2.4vw) }
.search, select, button { min-height: 38px; border: 1px solid #c6d3d9; background: white; border-radius: 8px; padding: 6px 12px }
.search { flex: 0 1 340px; min-width: 0 }
input { min-width: 0; flex: 1; outline: none }
.search:focus-within, :focus-visible:not(input) { outline: 3px solid #199d91; outline-offset: 2px }
button { cursor: pointer; font-weight: 600 }
button:disabled { opacity: .6; cursor: default }
button:hover:enabled { background: #e0f6f1 }
.info, footer { justify-content: space-between; margin: 14px 0; color: #466076 }
.info strong { color: #18344a }
.scroll { overflow: auto; max-height: calc(100dvh - 240px); min-height: 160px; border: 1px solid #dce3e7; border-radius: 10px; background: white }
table { min-width: 100%; text-align: left; border-collapse: separate; border-spacing: 0; white-space: nowrap }
td, th { background: white; border-bottom: 1px solid #e4eaed; padding: 9px 13px }
th { position: sticky; left: 0; background: #fbfdfd }
thead th { top: 0; left: auto; z-index: 1; background: #e5edef; font-weight: 600 }
thead th:first-child { left: 0; z-index: 2 }
th:first-child { border-right: 1px solid #e4eaed; min-width: 155px; max-width: 240px; white-space: normal; overflow-wrap: anywhere }
.open > * { background: #f3fbf9 }
.detail svg { flex: none }
.detail { min-height: 30px; color: #00695e; background: transparent; border: 0; padding: 2px 0; max-width: 100% }
.detail[aria-expanded="true"] svg { transform: rotate(180deg) }
small { display: block; color: #516b7a; font-weight: 400; font-size: 13px }
.number { text-align: right }
.expanded td { background: #ecf9f5; white-space: normal }
.details { position: sticky; left: 12px; max-width: min(80vw, 1100px); padding: 4px 0; overflow-wrap: anywhere }
p { padding: 28px 0; color: #475e70 }
@media (max-width: 700px) {
  header, .toolbar, .info { gap: 8px }
  header { padding-block: 10px }
  .identity { font-size: 13px }
  .search { flex: 1 0 100% }
  .info { font-size: 13px; margin: 10px 0 }
  .scroll { border: 0; background: transparent; max-height: none; overflow: visible }
  table, tbody, .expanded, .expanded td { display: block }
  table { white-space: normal }
  thead { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%) }
  .record {
    display: grid;
    grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr);
    gap: 10px;
    align-items: start;
    padding: 12px;
    background: white;
    border: 1px solid #dce3e7;
    border-radius: 12px;
  }
  .record + .record, .expanded + .record { margin-top: 10px }
  .record.open { border-radius: 12px 12px 0 0; border-color: #97c9be }
  .record th:first-child, .record td {
    min-width: 0;
    max-width: none;
    position: static;
    background: transparent;
    padding: 0;
    border: 0;
    text-align: left;
    overflow-wrap: anywhere;
  }
  .record th { grid-column: 1; grid-row: 1 }
  .detail { font-size: 15px; text-align: left }
  .record .status { grid-column: 2; grid-row: 1; justify-self: end; background: #e4f3f1; color: #00695e; border-radius: 6px; padding: 4px 10px }
  .record .mold { grid-column: 1; grid-row: 2 }
  .record .machine { grid-column: 2; grid-row: 2 }
  td[data-label]::before { display: block; content: attr(data-label); color: #506a7a; font-size: 12px }
  .expanded td { border: 1px solid #97c9be; border-top: 0; border-radius: 0 0 12px 12px }
  .details { position: static; gap: 8px; max-width: 100% }
}
</style>
