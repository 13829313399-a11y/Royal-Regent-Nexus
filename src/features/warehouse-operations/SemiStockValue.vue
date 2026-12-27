<script setup lang="ts">
import { ref, watch, onBeforeUnmount } from 'vue'
import { RouterLink } from 'vue-router'
import { Button } from '@/components/ui/button'
import { http, getApiErrorMessage } from '@/lib/http'
import { useAuthStore } from '@/stores/auth'
import { useSemiCommandScope } from './semiCommandScope'
type Row = {
  batch_id: string
  original_id: string
  task_id: string
  task_no: string
  source_no: string
  source_line: string
  item_code: string
  item_name: string
  unit: string
  location: string
  quantity: string
  rate: string | null
  inventory_value: string | null
  price_basis: string
}
type Report = { revision: number; known_value: string; unknown_count: number; rows: Row[] }
const props = defineProps<{ revision: number }>()
const auth = useAuthStore(),
  scope = useSemiCommandScope<{ request_id: string }>('semi-stock-value')
const open = ref(false),
  report = ref<Report>(),
  error = ref(''),
  busy = ref(false)
let epoch = 0
async function load() {
  const t = ++epoch,
    identity = scope.readTicket()
  busy.value = true
  error.value = ''
  try {
    const r = await http.get<Report>('/warehouse-operations/semi/stock-value', { params: { factory_id: 'huakang-c' } })
    if (t === epoch && scope.validRead(identity)) report.value = r.data
  } catch (e) {
    if (t === epoch && scope.validRead(identity)) error.value = getApiErrorMessage(e)
  } finally {
    if (t === epoch) busy.value = false
  }
}
function toggle() {
  open.value = !open.value
  if (open.value) void load()
  else {
    epoch++
    report.value = undefined
    busy.value = false
  }
}
async function download() {
  if (!report.value) return
  const t = scope.readTicket(),
    version = report.value.revision
  try {
    const r = await http.get<Blob>('/warehouse-operations/semi/stock-value/export', {
      params: { factory_id: 'huakang-c', version },
      responseType: 'blob',
    })
    if (!scope.validRead(t) || report.value?.revision !== version) return
    const u = URL.createObjectURL(r.data)
    const a = document.createElement('a')
    a.href = u
    a.download = '委外产物现存原价参考.xlsx'
    a.click()
    setTimeout(() => URL.revokeObjectURL(u), 5000)
  } catch (e) {
    if (scope.validRead(t)) error.value = getApiErrorMessage(e)
  }
}
watch(
  () => props.revision,
  () => {
    if (open.value) void load()
  },
)
watch(scope.identity, () => {
  epoch++
  open.value = false
  report.value = undefined
  busy.value = false
  error.value = ''
})
onBeforeUnmount(() => epoch++)
</script>
<template>
  <section
    class="semi-stock-value"
    v-if="
      auth.can?.('semi_operations:read', 'huakang-c', 'pmc-warehouse') &&
      (auth.can?.('semi_operations:master', 'huakang-c', 'pmc-warehouse') ||
        auth.can?.('semi_operations:correct', 'huakang-c', 'pmc-warehouse'))
    "
  >
    <header>
      <strong>委外产物现存原价参考（独立于应付）</strong
      ><Button size="sm" variant="outline" @click="toggle">{{ open ? '收起' : '查看现存原价参考' }}</Button>
    </header>
    <template v-if="open"
      ><p>仅关联原委外点收的当前实物，不是正式总账估值；原价未核不按0计。此表独立于上方数量筛选。</p>
      <p v-if="error" role="alert">{{ error }}</p>
      <div v-if="report">
        <header>
          <span>已核价现存参考 {{ report.known_value }} 元 · 待核价 {{ report.unknown_count }} 批</span
          ><Button size="sm" :disabled="busy" @click="download">导出原价参考</Button>
        </header>
        <div class="value-scroll" tabindex="0" aria-label="委外产物现存价值">
          <table>
            <thead>
              <tr>
                <th>原委外单 / 原点收</th>
                <th>产品 / 仓位</th>
                <th>现存 / 单位</th>
                <th>原明细价</th>
                <th>金额参考</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="r in report.rows" :key="r.batch_id">
                <td>
                  <RouterLink
                    :to="{
                      path: '/modules/pmc-warehouse/semi-finished-warehouse/receipts',
                      query: {
                        factory: 'huakang-c',
                        view: 'processing',
                        processing_lane: 'returns',
                        record: r.original_id,
                      },
                    }"
                    >{{ r.task_no }} / {{ r.source_no }} {{ r.source_line }}</RouterLink
                  >
                </td>
                <td>{{ r.item_code }} {{ r.item_name }} / {{ r.location }}</td>
                <td>{{ r.quantity }} {{ r.unit }}</td>
                <td>{{ r.rate ?? '待核价' }}</td>
                <td>{{ r.inventory_value ?? '待核价' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </template>
  </section>
</template>
<style scoped>
.semi-stock-value {
  padding: 12px;
  margin: 12px;
  border: 1px solid var(--border);
  border-radius: 8px;
  font-size: 13px;
}
.semi-stock-value header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.value-scroll {
  overflow: auto;
  max-width: 100%;
}
.value-scroll table {
  width: 100%;
  min-width: 620px;
  border-collapse: collapse;
}
.value-scroll td,
.value-scroll th {
  padding: 8px;
  border-bottom: 1px solid var(--border);
  text-align: left;
}
</style>
