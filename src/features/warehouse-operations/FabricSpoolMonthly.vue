<script setup lang="ts">
import { computed, inject, onBeforeUnmount, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { ArrowUpRight, ChevronLeft, ChevronRight, Download, RefreshCw } from '@lucide/vue'
import { isAxiosError } from 'axios'
import Button from '@/components/ui/button/Button.vue'
import { flowApi, type SpoolMonthly } from '@/api/fabricSpoolFlow'
import { getApiErrorMessage } from '@/lib/http'
import { useAuthStore } from '@/stores/auth'
import { monthlySearchKey } from './inventorySearch'
import { vFabricStickyTable } from './fabricStickyTable'

const route = useRoute(), auth = useAuthStore(), header = inject(monthlySearchKey, undefined)
const today = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date())
const month = ref(today.slice(0, 7)), search = computed(() => header?.search.value.trim() ?? '')
const validMonth = computed(() => /^[0-9]{4}-(0[1-9]|1[0-2])$/.test(month.value))
const report = ref<SpoolMonthly>(), loading = ref(false), exporting = ref(false), error = ref('')
const hasRows = computed(() => !!(report.value?.suppliers.rows.length || report.value?.recipients.rows.length))
const groups = [
  { key: 'suppliers', title: '仓库应退给供应商', labels: ['月初应退', '本月净收线', '本月退空筒', '月末应退'] },
  { key: 'recipients', title: '领用方待交回仓库', labels: ['月初待收', '本月净发线', '本月收回空筒', '月末待收'] },
] as const
const fields = ['opening', 'increase', 'decrease', 'closing'] as const
const format = new Intl.NumberFormat('zh-CN').format
let generation = 0, timer: ReturnType<typeof setTimeout> | undefined

function moveMonth(step: number) {
  const date = new Date(month.value + '-01T00:00:00Z')
  date.setUTCMonth(date.getUTCMonth() + step)
  month.value = date.toISOString().slice(0, 7)
}
function invalidate() {
  generation++
  clearTimeout(timer)
  report.value = undefined
  loading.value = exporting.value = false
  error.value = ''
}
async function load() {
  invalidate()
  if (route.query.factory !== 'huakang-c' || !auth.currentUser?.id) return
  if (!validMonth.value) { error.value = '请选择报表月份。'; return }
  const epoch = generation
  loading.value = true
  try {
    const data = await flowApi.monthly('huakang-c', month.value, search.value)
    if (epoch === generation) report.value = data
  } catch (e) {
    if (epoch === generation) error.value = getApiErrorMessage(e)
  } finally {
    if (epoch === generation) loading.value = false
  }
}
async function download() {
  const saved = report.value, epoch = generation
  if (!saved || !hasRows.value || exporting.value) return
  exporting.value = true
  error.value = ''
  try {
    const file = await flowApi.downloadMonth('huakang-c', saved)
    if (epoch !== generation) return
    const link = document.createElement('a'), url = URL.createObjectURL(file)
    link.href = url
    link.download = saved.month + '-线筒月报.xlsx'
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 30000)
  } catch (e) {
    if (epoch === generation) {
      error.value = isAxiosError(e) && e.response?.status === 409 ? '线筒记录已更新，请刷新月报后重新导出。' : getApiErrorMessage(e)
    }
  } finally {
    if (epoch === generation) exporting.value = false
  }
}
watch(search, () => {
  invalidate()
  loading.value = true
  timer = setTimeout(load, 250)
}, { flush: 'sync' })
watch([() => route.query.factory, () => auth.currentUser?.id, () => auth.authorizationVersion], (_, previous) => {
  if (previous.length && header) header.search.value = ''
  void load()
}, { immediate: true, flush: 'sync' })
watch(month, load, { flush: 'sync' })
watch(() => header?.submitted.value, load)
onBeforeUnmount(invalidate)
</script>

<template>
  <section class="spool-monthly" aria-label="线筒月报" :aria-busy="loading">
    <header>
      <div>
        <h2>线筒月报</h2>
        <p>按业务日期汇总筒数，月末结余自动带入下月。</p>
      </div>

    </header>
    <div class="period">
      <div class="picker">
        <span>报表月份</span>
        <Button variant="ghost" size="icon" aria-label="上个月" :disabled="!validMonth || month <= '0001-01'" @click="moveMonth(-1)"><ChevronLeft :size="16" /></Button>
        <input v-model="month" type="month" aria-label="线筒月报月份" min="0001-01" max="9999-12" />
        <Button variant="ghost" size="icon" aria-label="下个月" :disabled="!validMonth || month >= '9999-12'" @click="moveMonth(1)"><ChevronRight :size="16" /></Button>
      </div>
      <Button v-if="month !== today.slice(0, 7)" variant="ghost" size="sm" @click="month = today.slice(0, 7)">回到本月</Button>
      <Button v-if="header && search" variant="outline" size="sm" @click="header.search.value = ''">清除筛选</Button>
      <RouterLink :to="{ path: '/modules/pmc-warehouse/fabric-warehouse/inventory', query: { factory: 'huakang-c', view: 'spools' } }">去线筒借还<ArrowUpRight :size="15" /></RouterLink>
      <div class="actions fabric-list-actions">
        <Button variant="outline" :disabled="loading" @click="load"><RefreshCw :size="14" />刷新</Button>
        <Button :disabled="!hasRows || exporting" @click="download"><Download :size="14" />{{ exporting ? '正在导出…' : '导出月报' }}</Button>
      </div>
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="loading" role="status">正在汇总线筒数量…</p>
    <div v-else-if="report && !hasRows" class="empty" role="status">
      <strong>{{ search ? '没有匹配的供应商或领用方' : '本月没有线筒往来或结余' }}</strong>
      <p>{{ search ? '请更换关键词或清除筛选。' : '启用回收后的收发和空筒交接会自动汇总。手工旧账请到「线筒借还 → 旧账查询」查看。' }}</p>
    </div>
    <template v-else-if="report">
      <section v-for="group in groups" :key="group.key" class="ledger" :aria-label="group.title">
        <div class="heading">
          <h3>{{ group.title }}</h3>
          <span>{{ search ? '筛选结果 · ' : '' }}单位为筒</span>
        </div>
        <div v-if="report[group.key].rows.length" v-fabric-sticky-table class="scroll" tabindex="0" role="region" :aria-label="group.title + '明细'">
          <table :aria-label="group.title">
            <thead><tr>
              <th v-if="group.key === 'recipients'" scope="col">领用方</th>
              <th scope="col">供应商</th>
              <th v-for="label in group.labels" :key="label" scope="col" class="count">{{ label }}</th>
            </tr></thead>
            <tbody><tr v-for="row in report[group.key].rows" :key="row.account">
              <td v-if="group.key === 'recipients'">{{ row.recipient }}</td>
              <td>{{ row.supplier }}</td>
              <td v-for="(key, i) in fields" :key="key" class="count" :data-label="group.labels[i]" :class="{ negative: row[key] < 0 }">{{ format(row[key]) }}</td>
            </tr></tbody>
            <tfoot><tr>
              <th scope="row" :colspan="group.key === 'recipients' ? 2 : 1">{{ search ? '筛选合计' : '合计' }}</th>
              <td v-for="(key, i) in fields" :key="key" class="count" :data-label="group.labels[i]">{{ format(report[group.key].totals[key]) }}</td>
            </tr></tfoot>
          </table>
        </div>
        <p v-else>{{ search ? '没有匹配的记录' : '本月没有往来或结余' }}</p>
      </section>
      <footer>净收线含补回、扣除带线退供，净发线已扣带线退料。冲销在发生月份扣减，负数表示净扣回。两表余额不相加，手工旧账另查。</footer>
    </template>
  </section>
</template>

<style scoped>
.spool-monthly { --inset: 24px; color: var(--foreground); font-size: var(--fabric-body-size, 14px); }
header, .actions, .period, .picker, a, .heading { display: flex; align-items: center; gap: 8px; }
header, .period, .heading { flex-wrap: wrap; padding-inline: var(--inset); }
header { justify-content: space-between; padding-block: 20px; gap: 16px; }
h2 { font-size: 20px; font-weight: 600; }
p, footer, .heading span, .picker span { color: var(--muted-foreground); font-size: 13px; line-height: 1.65; }
header p, .empty p { margin-top: 5px; }
.period { padding-block: 10px; border-block: 1px solid var(--border); background: var(--muted); }
.picker { gap: 4px; }
.picker span { margin-right: 6px; }
input { min-width: 0; height: 36px; border: 1px solid var(--border); border-radius: 7px; padding-inline: 10px; background: var(--background); font-size: 14px; }
a { margin-left: auto; font-weight: 500; color: var(--primary); font-size: 13px; gap: 3px; }
a:hover { text-decoration: underline; }
.heading { padding-block: 18px 10px; justify-content: space-between; }
h3, .empty strong { font-size: 16px; font-weight: 600; }
.empty { text-align: center; padding: 52px var(--inset); }
[role="alert"], p[role="status"], .ledger > p, footer { padding: 16px var(--inset); }
[role="alert"] { color: var(--destructive); }
.scroll { overflow: auto; }
table { width: 100%; min-width: 660px; border-collapse: collapse; text-align: left; }
th, td { padding: 11px var(--inset); border-bottom: 1px solid var(--border); overflow-wrap: anywhere; }
thead th { font-size: 13px; font-weight: 500; background: var(--muted); color: var(--muted-foreground); }
.count { width: 15%; text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.count:last-child { color: var(--primary); font-weight: 600; }
.negative { color: var(--destructive); }
tfoot { background: color-mix(in srgb, var(--primary) 6%, var(--background)); font-weight: 600; }
:global(#warehouse-main .spool-monthly table tfoot th) { background: transparent; color: var(--foreground); font-weight: 600; }
tbody tr:hover { background: var(--muted); }
footer { font-size: 12px; }
@media (max-width: 760px) {
  .spool-monthly { --inset: 16px; }
  .picker { width: 100%; }
  input { flex: 1; }
  .picker span { flex-shrink: 0; }
  table, tbody, tfoot { display: block; min-width: 0; }
  thead { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  tr { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; padding: 12px var(--inset); border-bottom: 1px solid var(--border); }
  th, td { padding: 0; border: none; grid-column: span 2; }
  td.count { grid-column: span 1; width: auto; text-align: left; white-space: normal; }
  td.count::before { display: block; content: attr(data-label); font-size: 12px; font-weight: 400; color: var(--muted-foreground); margin-bottom: 4px; }
  tr > :first-child:nth-last-child(5) { grid-column: 1 / -1; }
  tr > td:nth-child(2):not(.count) { text-align: right; color: var(--muted-foreground); }
}
@media (max-width: 450px) {
  tr { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  tr > td:not(.count) { grid-column: span 1; }
  tr > td:first-child:nth-last-child(5) { grid-column: 1 / -1; }
}
</style>
