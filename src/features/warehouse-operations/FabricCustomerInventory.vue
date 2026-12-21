<script setup lang="ts">
import { fabricQuantity } from './fabricDisplay'
import { computed, inject, onBeforeUnmount, reactive, ref, shallowRef, watch } from 'vue'
import { Boxes, ChevronDown, Download } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { getApiErrorMessage, getApiErrorMessageAsync } from '@/lib/http'
import { fabricCustomerInventoryApi as api, unassignedCustomer, type CustomerInventoryGroup, type CustomerInventoryQuery,
  type CustomerInventoryReport, type CustomerInventoryBatch, type CustomerInventoryItem } from '@/api/fabricCustomerInventory'
import { warehouseDay } from '@/api/fabricSubcontract'
import { monthlySearchKey } from './inventorySearch'

const headerSearch = inject(monthlySearchKey, undefined)
const localSearch = ref('')
const search = computed({
  get: () => headerSearch?.active.value ? headerSearch.search.value : localSearch.value,
  set: value => {
    if (headerSearch?.active.value) headerSearch.search.value = value
    else localSearch.value = value
  },
})
const filters = reactive({ through: '', customer: '', search, warehouse: '', location: '', currency: '' })
const result = shallowRef<CustomerInventoryReport>()
const loading = ref(false), exporting = ref(false), error = ref(''), exportError = ref('')
const expanded = ref(new Set<string>())
const selected = shallowRef<{ group: CustomerInventoryGroup; item?: CustomerInventoryItem }>()
const detailLimit = ref(40)
const today = warehouseDay()
const locations = computed(() => result.value?.options.locations.filter(place => !filters.warehouse || place.warehouse === filters.warehouse) ?? [])
const batches = computed(() => selected.value?.item?.batches ?? selected.value?.group.items.flatMap(item => item.batches) ?? [])
const totals = computed(() => result.value?.units ?? [])
const nonzero = (quantity: string) => /[1-9]/.test(quantity)
const customerLabel = (name: string) => name || unassignedCustomer
const currencyLabel = (currency: string) => currency || '币种未标明'
const groupKey = (group: CustomerInventoryGroup) => JSON.stringify([group.customer_name, group.currency])
const status = { VALUED: '已核价', UNPRICED: '待核价', CONVERSION: '待换算' }
let request: AbortController | undefined
let applied: CustomerInventoryQuery = {}

function query(): CustomerInventoryQuery {
  return { through: filters.through || undefined, customer: filters.customer ? filters.customer.slice(2) : undefined,
    search: filters.search.trim() || undefined, warehouse: filters.warehouse || undefined, location_key: filters.location || undefined,
    currency: filters.currency ? filters.currency.slice(2) : undefined }
}
async function load() {
  request?.abort()
  const current = new AbortController()
  request = current
  const next = query()
  error.value = ''; exportError.value = ''; loading.value = true
  try {
    const response = await api.report(next, current.signal)
    if (current.signal.aborted) return
    result.value = response; applied = next; expanded.value.clear(); selected.value = undefined
  } catch (e) {
    if (!current.signal.aborted) error.value = getApiErrorMessage(e)
  } finally {
    if (!current.signal.aborted) loading.value = false
  }
}
function reset() {
  Object.assign(filters, { through: '', customer: '', search: '', warehouse: '', location: '', currency: '' })
  void load()
}
function toggle(group: CustomerInventoryGroup) {
  const key = groupKey(group)
  if (expanded.value.has(key)) expanded.value.delete(key)
  else expanded.value.add(key)
}
function open(group: CustomerInventoryGroup, item?: CustomerInventoryItem) {
  selected.value = { group, item }; detailLimit.value = 40
}
function inputChanged() { return JSON.stringify(query()) !== JSON.stringify(applied) }
async function download() {
  if (!result.value || exporting.value || loading.value || error.value || inputChanged()) return
  exporting.value = true; exportError.value = ''
  try {
    const data = await api.export(applied, result.value.version)
    const url = URL.createObjectURL(data)
    const anchor = document.createElement('a')
    anchor.href = url; anchor.download = '华康C布料仓-客户库存汇总.xlsx'; anchor.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (e) { exportError.value = await getApiErrorMessageAsync(e) }
  finally { exporting.value = false }
}
function price(row: CustomerInventoryBatch) {
  return row.unit_price === null ? '未记录单价' : `${row.unit_price} ${row.currency || '币种未标明'}${row.price_unit ? ` / ${row.price_unit}` : ' · 计价单位未标明'}`
}
if (headerSearch) watch(headerSearch.submitted, () => {
  if (headerSearch.active.value) void load()
})
void load()
onBeforeUnmount(() => request?.abort())
</script>

<template>
  <section class="customer-inventory" aria-label="客户库存汇总">
    <header class="customer-heading">
      <div><h2>客户库存汇总</h2><p>库存按实际结余和原入库凭据核算。金额按币种合计，数量按原单位列示。</p></div>

    </header>
    <div v-if="!loading && result && !error" class="customer-totals" aria-label="按原单位汇总">
      <strong>{{ applied.through ? `截至 ${applied.through}` : '实时库存' }} · {{ result.batch_count }} 批</strong>
      <div v-for="total in totals" :key="total.unit"><b>{{ fabricQuantity(total.quantity) }} {{ total.unit }}</b>
        <span v-if="nonzero(total.unpriced_quantity)">待核价 {{ fabricQuantity(total.unpriced_quantity) }} {{ total.unit }}</span>
        <span v-if="nonzero(total.conversion_quantity)">待换算 {{ fabricQuantity(total.conversion_quantity) }} {{ total.unit }}</span>
      </div>
    </div>
    <form class="customer-filters" aria-label="客户库存筛选" @submit.prevent="load">
      <label>截止日期<input v-model="filters.through" type="date" :max="today" aria-label="库存截止日期" /><small>留空显示实时结余</small></label>
      <label>客户名称<select v-model="filters.customer" aria-label="客户筛选"><option value="">全部客户</option><option v-for="name in result?.options.customers" :key="name" :value="`c:${name}`">{{ customerLabel(name) }}</option></select></label>
      <label v-if="!headerSearch?.active.value">物料<input v-model="filters.search" type="search" maxlength="255" aria-label="物料关键字" placeholder="物料编码或名称" /></label>
      <label>仓库<select v-model="filters.warehouse" aria-label="仓库筛选" @change="filters.location = ''"><option value="">全部仓库</option><option v-for="warehouse in result?.options.warehouses" :key="warehouse">{{ warehouse }}</option></select></label>
      <label>仓位<select v-model="filters.location" aria-label="仓位筛选"><option value="">全部仓位</option><option v-for="place in locations" :key="place.key" :value="place.key">{{ place.label }}</option></select></label>
      <label>币种<select v-model="filters.currency" aria-label="币种筛选"><option value="">全部币种</option><option v-for="currency in result?.options.currencies" :key="currency" :value="`c:${currency}`">{{ currencyLabel(currency) }}</option></select></label>
      <div class="filter-buttons"><Button type="submit" :disabled="loading">查询</Button><Button type="button" variant="ghost" :disabled="loading" @click="reset">重置</Button></div>
      <div class="fabric-list-actions">
        <Button type="button" variant="outline" :disabled="!result?.batch_count || loading || exporting || !!error || inputChanged()" @click="download"><Download :size="16" aria-hidden="true" />{{ exporting ? '导出中…' : '导出 Excel' }}</Button>
      </div>
    </form>
    <p v-if="error || exportError" class="customer-feedback error" role="alert">{{ error || exportError }}</p>
    <p v-if="loading" class="customer-feedback" role="status">正在核对库存结余…</p>
    <template v-else-if="result && !error">
      <div v-if="!result.groups.length" class="customer-empty"><Boxes :size="26" aria-hidden="true" /><p>当前筛选没有在库批次。</p></div>
      <ul v-else class="customer-groups">
        <li v-for="group in result.groups" :key="groupKey(group)" class="customer-group">
          <div class="group-row">
            <div class="customer-ident"><button type="button" class="customer-name" @click="open(group)">{{ customerLabel(group.customer_name) }}</button><small>{{ currencyLabel(group.currency) }} · {{ group.batch_count }} 批</small></div>
            <div class="group-amount"><small>已核价库存金额</small><strong>{{ group.amount === null ? '—' : `${group.amount} ${group.currency}` }}</strong></div>
            <div class="group-quantities">
              <div v-for="total in group.units" :key="total.unit"><b>{{ fabricQuantity(total.quantity) }} {{ total.unit }}</b>
                <small v-if="nonzero(total.unpriced_quantity) || nonzero(total.conversion_quantity)">
                  <span v-if="nonzero(total.unpriced_quantity)">待核价 {{ fabricQuantity(total.unpriced_quantity) }} {{ total.unit }}</span>
                  <span v-if="nonzero(total.conversion_quantity)">待换算 {{ fabricQuantity(total.conversion_quantity) }} {{ total.unit }}</span>
                </small>
              </div>
            </div>
            <div class="group-actions">
              <Button type="button" variant="outline" size="sm" @click="open(group)">在库批次</Button>
              <Button type="button" variant="ghost" size="sm" :aria-expanded="expanded.has(groupKey(group))" @click="toggle(group)">
                <ChevronDown :size="15" aria-hidden="true" />{{ expanded.has(groupKey(group)) ? '收起物料' : '展开物料' }}
              </Button>
            </div>
          </div>
          <table v-if="expanded.has(groupKey(group))" class="customer-items">
            <thead><tr><th scope="col">物料</th><th scope="col">结余数量</th><th scope="col">缺价结余</th><th scope="col">单位待换算</th><th scope="col">已核价库存金额</th></tr></thead>
            <tbody><tr v-for="item in group.items" :key="`${item.item_code}:${item.unit}`">
              <td><button type="button" class="customer-name" @click="open(group, item)">{{ item.item_name || item.item_code }}</button><small>{{ item.item_code }}</small></td>
              <td data-label="结余">{{ fabricQuantity(item.quantity) }} {{ item.unit }}</td>
              <td data-label="缺价">{{ fabricQuantity(item.unpriced_quantity) }} {{ item.unit }}</td>
              <td data-label="待换算">{{ fabricQuantity(item.conversion_quantity) }} {{ item.unit }}</td>
              <td data-label="已核价金额">{{ item.amount === null ? '—' : `${item.amount} ${group.currency}` }}</td>
            </tr></tbody>
          </table>
        </li>
      </ul>
    </template>
    <WarehouseDetailDialog v-if="selected" wide title="客户在库批次" close-label="关闭客户在库批次" :icon="Boxes"
      :description="`${customerLabel(selected.group.customer_name)} · ${currencyLabel(selected.group.currency)}${selected.item ? ` · ${selected.item.item_name}` : ''} · ${batches.length} 批`"
      @close="selected = undefined">
      <ul class="customer-batches">
        <li v-for="row in batches.slice(0, detailLimit)" :key="row.id">
          <header><div><strong>{{ row.item_name }}</strong><small>{{ row.item_code }}</small></div><span>{{ status[row.status] }}</span></header>
          <dl><div><dt>库存结余</dt><dd>{{ fabricQuantity(row.quantity) }} {{ row.unit }}</dd></div><div><dt>仓位</dt><dd>{{ row.location || '未记录' }}</dd></div>
            <div><dt>原入库单号</dt><dd>{{ row.source_no || '未记录' }}</dd></div><div><dt>原入库日期</dt><dd>{{ row.receipt_date }}</dd></div>
            <div><dt>原批次单价</dt><dd>{{ price(row) }}</dd></div><div><dt>已核价库存金额</dt><dd>{{ row.amount ?? '—' }} {{ row.amount === null ? '' : row.currency }}</dd></div>
            <div class="batch-proof"><dt>单价依据</dt><dd>{{ row.price_basis || '未记录' }}</dd></div>
            <div class="batch-proof"><dt>库存批次</dt><dd>{{ row.id }}</dd></div></dl>
        </li>
      </ul>
      <Button v-if="detailLimit < batches.length" type="button" variant="outline" @click="detailLimit += 40">再看 {{ Math.min(40, batches.length - detailLimit) }} 批</Button>
    </WarehouseDetailDialog>
  </section>
</template>

<style scoped>
.customer-inventory{font-size:14px;color:var(--foreground);min-width:0}
.customer-heading,.customer-filters,.customer-totals,.customer-feedback{padding:14px 20px;border-bottom:1px solid var(--border)}
.customer-heading{display:flex;justify-content:space-between;align-items:center;gap:16px}
.customer-heading h2{font-size:20px;font-weight:650}.customer-heading p,.customer-inventory small,.customer-batches small,.customer-batches dt{color:var(--muted-foreground);font-size:12px}
.customer-heading p{margin-top:5px}.customer-heading button{flex:none}
.customer-filters{display:grid;grid-template-columns:repeat(6,minmax(0,1fr)) auto;gap:12px;align-items:start;background:var(--muted)}
.customer-filters label{display:grid;gap:4px;color:var(--muted-foreground);min-width:0;font-size:13px}
.customer-filters :is(input,select){min-width:0;width:100%;height:38px;border-radius:7px;border:1px solid var(--border);padding:0 8px;background:var(--card);color:var(--foreground)}
.filter-buttons{display:flex;gap:4px;margin-top:23px}.customer-feedback.error{color:var(--destructive)}
.customer-totals{display:flex;flex-wrap:wrap;gap:8px 20px;align-items:center;font-variant-numeric:tabular-nums}
.customer-totals div,.group-quantities small{display:flex;flex-wrap:wrap;gap:4px 10px}.customer-totals span,.group-quantities small{color:#92400e;font-size:12px}
.customer-groups{margin:0;padding:0 20px 16px}.customer-group{list-style:none;border-bottom:1px solid var(--border)}
.group-row{display:grid;grid-template-columns:minmax(0,1.15fr) minmax(0,.85fr) minmax(0,1.35fr) auto;gap:12px;padding:14px 0;align-items:center}
.customer-ident,.group-amount,.group-quantities{min-width:0;overflow-wrap:anywhere}.customer-ident small,.group-amount small,.customer-items small{display:block;margin-top:3px}
.customer-name{color:var(--primary);font-weight:650;text-align:left;text-decoration:underline;text-underline-offset:3px;overflow-wrap:anywhere}
.group-amount strong,.group-quantities b{font-variant-numeric:tabular-nums}.group-actions{display:flex;gap:4px;flex-wrap:wrap}
.customer-items{width:100%;table-layout:fixed;text-align:left;margin-bottom:12px}.customer-items th{font-size:12px;color:var(--muted-foreground);background:var(--muted)}
.customer-items :is(td,th){padding:9px 10px;border-bottom:1px solid var(--border);overflow-wrap:anywhere}.customer-items td:not(:first-child){font-variant-numeric:tabular-nums}
.customer-empty{padding:42px 20px;display:grid;justify-items:center;gap:8px;color:var(--muted-foreground)}
.customer-batches{display:grid;gap:10px;padding:0;margin:0 0 12px}.customer-batches li{list-style:none;border:1px solid var(--border);border-radius:8px;padding:12px}
.customer-batches header{display:flex;justify-content:space-between;gap:8px;align-items:start}.customer-batches header span{color:var(--primary);font-size:12px;flex:none}.customer-batches small{display:block}
.customer-batches dl{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:9px;margin-top:10px}.customer-batches dd{overflow-wrap:anywhere;font-variant-numeric:tabular-nums}.batch-proof{grid-column:1/-1}
@media(max-width:1070px){.customer-filters{grid-template-columns:repeat(3,minmax(0,1fr))}.filter-buttons{margin-top:0}}
@media(max-width:700px){
  .customer-heading,.customer-filters,.customer-totals,.customer-feedback{padding:12px}.customer-heading{flex-wrap:wrap;align-items:start;gap:8px}
  .customer-filters{grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}.customer-filters :is(input,select){height:44px;font-size:16px}
  .filter-buttons button,.group-actions button,.customer-heading button{min-height:44px}.customer-groups{padding:0 12px 12px}
  .group-row{grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}.group-actions{grid-column:1/-1}.group-amount{justify-self:end;text-align:right}
  .group-quantities{grid-column:1/-1}.customer-items,.customer-items tbody{display:block}.customer-items thead{display:none}
  .customer-items tr{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));border-bottom:1px solid var(--border);background:var(--muted);padding:5px 0}
  .customer-items td{display:block;border:0;padding:4px 8px}.customer-items td:first-child{grid-column:1/-1}.customer-items td[data-label]::before{content:attr(data-label);display:block;color:var(--muted-foreground);font-size:12px}
  .customer-batches dl{grid-template-columns:repeat(2,minmax(0,1fr))}
}
</style>
