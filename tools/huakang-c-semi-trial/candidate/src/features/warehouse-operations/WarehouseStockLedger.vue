<script setup lang="ts">
import { fabricCustomerLabel, fabricQuantity } from './fabricDisplay'
import FabricClearFilters from './FabricClearFilters.vue'
import { computed, inject, ref, shallowRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import SemiStockRowActions from './SemiStockRowActions.vue'
import { semiMatches, semiSearchKey, semiVoucher } from './semiPresentation'
import { Search, ArrowUpRight, MoveHorizontal, Package } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import type { SemiStockControlKind, WarehouseBatch, WarehouseDomain } from '@/api/warehouseOperations'
import { sumQuantities } from './operations'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import FabricReceiptMetadataDialog from './FabricReceiptMetadataDialog.vue'
import FabricReceiptMetadataHistory from './FabricReceiptMetadataHistory.vue'
import DateRangeFilter from '@/components/DateRangeFilter.vue'
import type { DateRange } from 'reka-ui'
import { inventorySearchKey, exceptionSearchKey } from './inventorySearch'
import { downloadSemiWorkbook } from './semiTableExport'
import { stockLocationKey, stockRestricted, stockStateMatches, sortStockRows, type StockSort, type StockState } from './stockLedger'

const props = defineProps<{ rows: WarehouseBatch[]; defectRows?: WarehouseBatch[]; warehouse: WarehouseDomain; canOperate: boolean; canBind?: boolean; canControl?: boolean; canCorrectMetadata?: boolean; loading: boolean; title?: string; restrictedOnly?: boolean; embedded?: boolean }>()
const emit = defineEmits<{ action: [kind: 'ISSUE' | 'TRANSFER' | 'LOCATION_BIND' | 'REWORK_SEND' | SemiStockControlKind, batchId: string]; refresh: []; bulk: [ids: string[]] }>()
const fabric = computed(() => props.warehouse === 'fabric')
const displayQuantity = (value: string | number | null | undefined) => fabric.value ? fabricQuantity(value) : value
const showOperations = computed(() => props.canOperate)
const showSelection = computed(() => !props.restrictedOnly && showOperations.value)
const headerSearch = inject(props.restrictedOnly ? exceptionSearchKey : inventorySearchKey, undefined)
const semiSearch = inject(semiSearchKey, undefined)
const activeSearch = computed(() => fabric.value ? headerSearch?.active.value ? headerSearch.search : undefined : semiSearch)
const useHeaderSearch = computed(() => !!activeSearch.value)
const localSearch = ref('')
const search = computed({ get: () => activeSearch.value?.value ?? localSearch.value, set: value => { if (activeSearch.value) activeSearch.value.value = value; else localSearch.value = value } })
const location = ref(''), onlyStock = ref(true), page = ref(0), selected = ref<WarehouseBatch>()
const editingMetadata = ref(false)
let refreshBatch = ''
const metadataAllowed = computed(() => fabric.value && props.canCorrectMetadata && selected.value?.metadata_editable)
function metadataSaved() {
  refreshBatch = selected.value?.id ?? ''
  editingMetadata.value = false
  emit('refresh')
}
const warehouseName = ref(''), category = ref(''), unit = ref(''), counterparty = ref('')
const stockState = ref<StockState>('IN_STOCK'), sort = ref<StockSort>('DEFAULT'), moreFilters = ref(false)
const restriction = ref(''), processState = ref('')
const allRows = computed(()=>!fabric.value&&!props.restrictedOnly ? [...props.rows,...(props.defectRows||[]).filter(d=>!props.rows.some(r=>r.id===d.id))] : props.rows)
const isDefect = (row: WarehouseBatch) => !fabric.value && row.batch_bucket==='DEFECT_PENDING'
const processOptions = computed(()=>options(allRows.value.map(row=>row.process_state)))
const dates = shallowRef<DateRange>({ start: undefined, end: undefined })
const dateFrom = computed(() => dates.value.start?.toString() ?? ''), dateTo = computed(() => dates.value.end?.toString() ?? '')
const categoryLabels: Record<string, string> = { FABRIC: '布料', ACCESSORY: '辅料', THREAD: '线' }
const keyFor = stockLocationKey
const options = (values: string[]) => [...new Set(values.filter(Boolean))].sort((a, b) => a.localeCompare(b, 'zh-CN', { numeric: true }))
const warehouses = computed(() => options(allRows.value.map(row => row.warehouse_name || '')))
const units = computed(() => options(allRows.value.map(row => row.unit)))
const counterparties = computed(() => options(allRows.value.map(row => row.counterparty)))
const locations = computed(() => [...new Map(allRows.value.filter(row => !warehouseName.value || row.warehouse_name === warehouseName.value).map(row => [keyFor(row), { id: keyFor(row), label: row.location_label || row.location }])).values()].sort((a, b) => a.label.localeCompare(b.label, 'zh-CN', { numeric: true })))
const checked = ref<string[]>([])
const masterPath = computed(() => `/modules/pmc-warehouse/${props.warehouse === 'fabric' ? 'fabric-warehouse' : 'semi-finished-warehouse'}/master?factory=huakang-c&view=locations`)
const inStock = computed(() => filtered.value.filter(row => Number(row.quantity) > 0))
const materialCount = computed(() => new Set(inStock.value.map(row => JSON.stringify([row.item_code, row.unit, row.process_state]))).size)
const totals = computed(() => [...new Set(inStock.value.map(row => row.unit))].map(unit => ({ unit, quantity: sumQuantities(inStock.value.filter(row => row.unit === unit).map(row => row.quantity)) })))
function semiCommon(row: WarehouseBatch) {
  return (!location.value || location.value===keyFor(row)) && (!warehouseName.value || warehouseName.value===row.warehouse_name)
    && (!processState.value || processState.value===row.process_state) && (!unit.value || unit.value===row.unit)
    && (!counterparty.value || counterparty.value===row.counterparty) &&
    (!dateFrom.value || row.received_on>=dateFrom.value) && (!dateTo.value || row.received_on<=dateTo.value)
    && matchesStockSearch([row.item_name,row.item_code,row.lot,semiVoucher(row.source_no),row.production_no,row.process_state,row.counterparty,row.warehouse_name,row.location_label||row.location].join(' '))
}
const matchingDefect = computed(() => inStock.value.filter(isDefect))
const semiTotals = computed(() => {
  const units = new Set([...inStock.value,...matchingDefect.value].map(r=>r.unit))
  const sum = (rows: WarehouseBatch[], field:'quantity'|'available_quantity'='quantity')=>sumQuantities(rows.map(r=>r[field]||'0'))
  return [...units].map(unit=>{
    const normal=inStock.value.filter(r=>r.unit===unit&&!isDefect(r)),defects=matchingDefect.value.filter(r=>r.unit===unit)
    return {unit,normal:sum(normal),available:sum(normal,'available_quantity'),
      held:sum(normal.filter(r=>stockRestricted(r))),unverified:sum(normal.filter(r=>!r.location_verified&&!stockRestricted(r))),
      defect:sum(defects),physical:sum([...normal,...defects])}
  })
})
const filtered = computed(() => sortStockRows(allRows.value.filter(row => (fabric.value ? stockStateMatches(row, stockState.value) : (!onlyStock.value || Number(row.quantity) > 0) && stockStateMatches(row, stockState.value) && (stockState.value!=='AVAILABLE'||Number(row.available_quantity)>0))
  && (fabric.value || !isDefect(row) || ['IN_STOCK','ALL','EMPTY'].includes(stockState.value))
  && (!props.restrictedOnly || ((!restriction.value || row.quality_status === restriction.value) && (fabric.value || stockRestricted(row))))
  && (!location.value || location.value === keyFor(row))
  && (fabric.value || semiCommon(row))
  && (!fabric.value || ((!warehouseName.value || row.warehouse_name === warehouseName.value) && (!category.value || row.material_category === category.value)
    && (!unit.value || row.unit === unit.value) && (!counterparty.value || row.counterparty === counterparty.value)
    && (!dateFrom.value || row.received_on >= dateFrom.value) && (!dateTo.value || (!!row.received_on && row.received_on <= dateTo.value))))
  && matchesStockSearch([row.item_name, row.item_code, row.lot, fabric.value ? row.roll_no : '', fabric.value ? row.source_no : semiVoucher(row.source_no), row.counterparty, row.production_no, fabric.value ? row.id : '', row.process_state]
    .concat(row.warehouse_name || '', row.location_label || row.location).join(' '))), sort.value))
function matchesStockSearch(text: string) {
  return fabric.value ? text.toLocaleLowerCase().includes(search.value.trim().toLocaleLowerCase()) : semiMatches(text, search.value)
}
const hasFilters = computed(() => !!(search.value || location.value || restriction.value || (fabric.value ? warehouseName.value || category.value || unit.value || counterparty.value || dateFrom.value || dateTo.value || stockState.value !== 'IN_STOCK' || sort.value !== 'DEFAULT' : !onlyStock.value || processState.value || warehouseName.value || counterparty.value || unit.value || dateFrom.value || dateTo.value || stockState.value !== 'IN_STOCK' || sort.value !== 'DEFAULT')))
const advancedCount = computed(() => [unit.value, counterparty.value, dateFrom.value || dateTo.value].filter(Boolean).length)
function resetFilters() { search.value = ''; location.value = ''; warehouseName.value = ''; category.value = ''; unit.value = ''; counterparty.value = ''; restriction.value = ''; processState.value = ''; stockState.value = 'IN_STOCK'; sort.value = 'DEFAULT'; onlyStock.value = true; dates.value = { start: undefined, end: undefined } }
const visible = computed(() => filtered.value.slice(page.value * 30, page.value * 30 + 30))
const pages = computed(() => Math.max(1, Math.ceil(filtered.value.length / 30)))
watch([search, location, onlyStock, processState, warehouseName, category, unit, counterparty, stockState, sort, dateFrom, dateTo, restriction], () => { page.value = 0 })
watch(warehouseName, () => { if (!locations.value.some(row => row.id === location.value)) location.value = '' })
watch(() => [props.rows, props.canOperate], () => {
  page.value = Math.min(page.value, pages.value - 1)
  selected.value = fabric.value && refreshBatch ? props.rows.find(row => row.id === refreshBatch) : undefined
  refreshBatch = ''
  checked.value = checked.value.filter(id => props.canOperate && props.rows.some(row => row.id === id && stockStateMatches(row, 'AVAILABLE')))
})
watch(() => selected.value?.id, () => { editingMetadata.value = false })
const restricted = stockRestricted
const needsLocation = (row: WarehouseBatch) => !row.location_verified && Number(row.quantity) > 0
const canIssue = (row: WarehouseBatch) => props.canOperate && !isDefect(row) && (fabric.value || Number(row.available_quantity)>0) && row.location_verified && Number(row.quantity) > 0 && !restricted(row) && !props.loading
const canTransfer = (row: WarehouseBatch) => props.canOperate && row.location_verified && Number(row.quantity) > 0 && !props.loading
const canControlBatch = (row: WarehouseBatch) => !fabric.value && !isDefect(row) && props.canControl && row.location_verified
  && Number(row.quantity) > 0 && row.quality_status !== 'REJECTED'
const controlKind = (row: WarehouseBatch) => row.quality_status === 'HOLD' ? 'STOCK_RELEASE' as const : 'STOCK_HOLD' as const
const controlLabel = (row: WarehouseBatch) => row.quality_status === 'HOLD' ? '解除暂停' : '暂停发料'
function control(row: WarehouseBatch) {
  if (!canControlBatch(row) || props.loading) return
  selected.value = undefined
  emit('action', controlKind(row), row.id)
}
const selectable = computed(() => visible.value.filter(canIssue))
const hiddenSelectionCount = computed(() => checked.value.filter(id => !visible.value.some(row => row.id === id)).length)
const partlySelected = computed(() => selectable.value.some(row => checked.value.includes(row.id)) && !selectable.value.every(row => checked.value.includes(row.id)))
function selectVisible(event: Event) { const ids = selectable.value.map(row => row.id); checked.value = (event.target as HTMLInputElement).checked ? [...new Set([...checked.value, ...ids])] : checked.value.filter(id => !ids.includes(id)) }
function start(kind: 'ISSUE' | 'TRANSFER' | 'LOCATION_BIND', row: WarehouseBatch) {
  if (!(kind === 'LOCATION_BIND' ? props.canBind && !row.location_verified && Number(row.quantity) > 0 : kind === 'ISSUE' ? canIssue(row) : canTransfer(row))) return
  selected.value = undefined
  emit('action', kind, row.id)
}
function exportFilteredStock() {
  downloadSemiWorkbook(['产品编码','产品名称','加工状态','生产单号','批号','来源凭证','来源单位','仓库','仓位','账面数量','可发数量','原单位','状态','入账日期'],
    filtered.value.map(r=>[r.item_code,r.item_name,r.process_state,r.production_no,r.lot,semiVoucher(r.source_no),r.counterparty,r.warehouse_name||'',r.location_label||r.location,
      {number:r.quantity},{number:r.available_quantity||'0'},r.unit,isDefect(r)?'待处理不良（不可发）':stockRestricted(r)?'受限':r.location_verified?'正常':'仓位待核',r.received_on]),'筛选库存','半成品-筛选库存', {name:'按原单位汇总',headers:['原单位','正常在账','可发','受限','仓位待核','待处理不良','实物合计'],rows:semiTotals.value.map(t=>[t.unit,{number:t.normal},{number:t.available},{number:t.held},{number:t.unverified},{number:t.defect},{number:t.physical}])})
}
const receiptsPath = computed(() => `/modules/pmc-warehouse/${props.warehouse === 'fabric' ? 'fabric-warehouse' : 'semi-finished-warehouse'}/receipts?factory=huakang-c&view=history`)
const movementsPath = '/modules/pmc-warehouse/fabric-warehouse/inventory?factory=huakang-c&view=movements'
</script>

<template>
  <div class="stock-ledger" :class="fabric ? 'fabric-stock-ledger' : 'semi-stock-ledger'">
    <header v-if="!embedded" class="stock-heading">
      <div><h2>{{ title || '库存台账' }}</h2><p v-if="restrictedOnly">{{ fabric ? '核对历史暂停或不合格批次，可按实物调仓；质量处理由 QC 负责。' : '按 QC 或主管通知执行发料限制，调仓保留限制。' }}</p><p v-else>查看已入库的{{ warehouse === 'fabric' ? '物料' : '半成品' }}，选择一行直接出库或调仓。</p></div>
      <div class="stock-heading-actions"><RouterLink v-if="!fabric" :to="masterPath">查看仓位</RouterLink><RouterLink v-if="!fabric" :to="receiptsPath">查看入库记录 <ArrowUpRight :size="14" /></RouterLink><Button v-if="fabric || restrictedOnly" variant="outline" :disabled="loading" @click="emit('refresh')">刷新</Button></div>
    </header>
    <div class="stock-totals" aria-label="当前库存概况">
      <div><span>{{ hasFilters ? '筛选内' : '' }}在库{{ warehouse === 'fabric' ? '物料' : '产品状态' }}</span><strong>{{ materialCount }}<small>种</small></strong></div>
      <div><span>{{ !fabric && hasFilters ? '筛选内' : '' }}在库批次</span><strong>{{ inStock.length }}<small>批</small></strong></div>
      <div v-if="fabric || restrictedOnly" class="stock-total-quantity"><span>{{ hasFilters ? '筛选内库存' : '库存' }}合计 · 按原单位</span><strong v-if="!totals.length">—</strong><strong v-for="total in totals" :key="total.unit">{{ displayQuantity(total.quantity) }}<small>{{ total.unit }}</small></strong></div>
      <div v-if="!fabric && !restrictedOnly" class="stock-total-quantity"><span>{{hasFilters?'筛选内':'当前'}}正常在账／可发／限制 · 按原单位</span><p v-for="item in semiTotals" :key="item.unit"><strong>{{item.normal}}<small>{{item.unit}}</small></strong> · 可发 {{item.available}} · 受限 {{item.held}} · 仓位待核 {{item.unverified}}</p><span v-if="!semiTotals.length">—</span></div>
      <div v-if="!fabric && !restrictedOnly" class="stock-total-quantity"><span>待处理不良（不参与正常出库）</span><p v-for="item in semiTotals" :key="item.unit">{{item.defect}} {{item.unit}} · 实物共 {{item.physical}} {{item.unit}}</p><RouterLink :to="{path:'/modules/pmc-warehouse/semi-finished-warehouse/exceptions',query:{factory:'huakang-c',view:'rework'}}">查看不良与返修 ↗</RouterLink></div>
    </div>
    <div class="stock-filters"  :class="{ 'fabric-filter-grid fabric-filter-surface': fabric }">
      <label v-if="!useHeaderSearch" class="stock-search"><span>查找物料</span><div><Search :size="16" /><input v-model="search" type="search" aria-label="查找库存物料" :placeholder="fabric ? '物料名称、编码、缸号或送货单号' : '产品、批号、生产单或凭证'" /></div></label>
      <label><span>仓库</span><select v-model="warehouseName" aria-label="库存仓库"><option value="">全部仓库</option><option v-for="name in warehouses" :key="name" :value="name">{{ name }}</option></select></label>
      <label><span>仓位</span><select v-model="location" aria-label="库存仓位"><option value="">全部仓位</option><option v-for="value in locations" :key="value.id" :value="value.id">{{ value.label }}</option></select></label>
      <template v-if="fabric">
        <label v-if="restrictedOnly"><span>限制类型</span><select v-model="restriction" aria-label="库存限制类型"><option value="">全部限制</option><option value="HOLD">暂停</option><option value="REJECTED">不合格</option></select></label>
        <label><span>物料分类</span><select v-model="category" aria-label="库存物料分类"><option value="">全部分类</option><option v-for="(label, value) in categoryLabels" :key="value" :value="value">{{ label }}</option></select></label>
        <label><span>库存状态</span><select v-model="stockState" aria-label="库存状态"><option value="IN_STOCK">有库存</option><option v-if="!restrictedOnly" value="AVAILABLE">可出库</option><option value="UNVERIFIED">仓位待核实</option><option v-if="!restrictedOnly" value="RESTRICTED">暂停 / 限制出库</option><option value="EMPTY">已清零</option><option value="ALL">全部库存</option></select></label>
        <label><span>排序</span><select v-model="sort" aria-label="库存排序"><option value="DEFAULT">默认顺序</option><option value="ITEM">物料编码顺序</option><option value="LOCATION">仓库 / 仓位顺序</option><option value="DATE_DESC">入库日期 · 最新在前</option><option value="DATE_ASC">入库日期 · 最早在前</option><option value="QUANTITY_ASC">同单位库存 · 从少到多</option><option value="QUANTITY_DESC">同单位库存 · 从多到少</option></select></label>
        <Button variant="outline" :aria-expanded="moreFilters" aria-controls="stock-more-filters" @click="moreFilters = !moreFilters">{{ moreFilters ? '收起筛选' : '更多筛选' }}{{ advancedCount ? `（${advancedCount}）` : '' }}</Button>
      </template>
      <template v-else>
        <label v-if="restrictedOnly"><span>限制类型</span><select v-model="restriction" aria-label="库存限制类型"><option value="">全部限制</option><option value="HOLD">暂停</option><option value="REJECTED">不合格</option></select></label>
        <label><span>加工状态</span><select v-model="processState" aria-label="库存加工状态"><option value="">全部工序</option><option v-for="name in processOptions" :key="name">{{name}}</option></select></label>
        <label><span>库存状态</span><select v-model="stockState" aria-label="库存状态" @change="onlyStock=stockState!=='ALL'&&stockState!=='EMPTY'"><option value="IN_STOCK">有库存</option><option v-if="!restrictedOnly" value="AVAILABLE">可出库</option><option value="RESTRICTED">暂停 / 受限</option><option value="UNVERIFIED">仓位待核</option><option value="EMPTY">已清零</option><option value="ALL">全部库存</option></select></label>
        <label><span>排序</span><select v-model="sort" aria-label="库存排序"><option value="DEFAULT">默认顺序</option><option value="ITEM">产品编码</option><option value="LOCATION">仓库 / 仓位</option><option value="DATE_DESC">最新入账</option><option value="DATE_ASC">最早入账</option><option value="QUANTITY_ASC">同单位数量升序</option><option value="QUANTITY_DESC">同单位数量降序</option></select></label>
        <Button variant="outline" :aria-expanded="moreFilters" aria-controls="stock-more-filters" @click="moreFilters=!moreFilters">{{moreFilters?'收起筛选':'更多筛选'}}{{advancedCount?'（'+advancedCount+'）':''}}</Button>
      </template>
      <FabricClearFilters v-if="fabric" :disabled="!hasFilters" @click="resetFilters" />
      <template v-else><Button variant="ghost" :disabled="!hasFilters" @click="resetFilters">重置筛选</Button><div class="semi-stock-filter-actions"><Button variant="outline" :disabled="loading" @click="emit('refresh')">刷新</Button><Button variant="outline" :disabled="loading||!filtered.length" @click="exportFilteredStock">导出筛选库存</Button></div></template>
    </div>
    <div v-show="moreFilters" id="stock-more-filters" class="stock-more-filters fabric-filter-grid fabric-filter-surface">
      <label>来源单位<select v-model="counterparty" aria-label="库存来源单位"><option value="">全部来源单位</option><option v-for="name in counterparties" :key="name" :value="name">{{ name }}</option></select></label>
      <label>原单位<select v-model="unit" aria-label="库存原单位"><option value="">全部单位</option><option v-for="value in units" :key="value" :value="value">{{ value }}</option></select></label>
      <div class="stock-date-filter fabric-filter-calendar"><span>入库日期</span><DateRangeFilter v-model="dates" label="库存入库日期范围" /></div>
      <small>按本批次原入库日期筛选，调仓不会重置日期。</small>
    </div>
    <div v-if="rows.some(row => !row.location_verified && Number(row.quantity) > 0)" class="stock-location-notice">部分旧记录的仓位尚未核实，数量保留；请先建立仓位，再由有更正权限的人员点击“核实仓位”。</div>
    <div class="stock-selection"><template v-if="checked.length && showSelection"><span>已选 <b>{{ checked.length }}</b> 项库存</span><Button size="sm" :disabled="!checked.length || loading || !canOperate" @click="emit('bulk', checked)">登记所选库存出库</Button><Button size="sm" variant="ghost" :disabled="!checked.length" @click="checked = []">清空选择</Button><template v-if="hiddenSelectionCount"><span class="stock-selection-warning">其中 {{ hiddenSelectionCount }} 项不在当前页</span><Button size="sm" variant="outline" @click="checked = checked.filter(id => visible.some(row => row.id === id))">仅保留当前页选择</Button></template></template><span v-else>{{ restrictedOnly ? '受限批次不可出库；调仓后仍保留原限制。' : canOperate ? '勾选库存可批量出库；也可在行内办理出库或调仓。' : '当前为只读查看，可打开详情追溯批次。' }}</span><span class="stock-result-count">{{ hasFilters ? '筛选结果' : '当前列表' }} {{ filtered.length }} 批</span></div>
    <div class="stock-table-wrap">
      <table class="stock-table" aria-label="库存物料与仓位">
        <thead><tr><th v-if="showSelection" class="stock-check"><input type="checkbox" aria-label="选择当前页可出库库存" :checked="!!selectable.length && selectable.every(row => checked.includes(row.id))" :indeterminate="partlySelected" :disabled="!selectable.length" @change="selectVisible" /></th><th>{{ fabric ? '物料名称 / 编码' : '产品名称 / 编码' }}</th><th v-if="warehouse === 'semi'">加工状态</th><th class="stock-number">当前库存</th><th>仓位</th><th>{{ fabric ? '缸号 / 卷号' : '批号' }}</th><th>{{ fabric ? '入库日期 / 来源' : '入账日期 / 送货依据' }}</th><th class="stock-action-column">操作</th></tr></thead>
        <tbody><tr v-for="row in visible" :key="row.id">
          <td v-if="showSelection" class="stock-check"><input v-model="checked" type="checkbox" :value="row.id" :disabled="!canIssue(row)" :aria-label="fabric ? `选择库存 ${row.id}` : `选择库存 ${row.item_name} ${row.location_label || row.location} ${row.lot || row.received_on} ${semiVoucher(row.source_no)}`" /></td>
          <td :data-label="fabric ? '物料' : '产品'" class="stock-material"><strong>{{ row.item_name }}</strong><small>{{ row.item_code }} <span v-if="!fabric"> · {{row.production_no||'生产单归属未明'}}</span><span v-if="fabric" class="stock-category">{{ categoryLabels[row.material_category] || '分类待核对' }}</span></small><small v-if="fabric">客户 · {{ fabricCustomerLabel(row.customer_name) }}</small></td>
          <td v-if="warehouse === 'semi'" data-label="加工状态">{{ row.process_state || '—' }}</td>
          <td data-label="当前库存" class="stock-number"><strong>{{ displayQuantity(row.quantity) }}</strong><span class="stock-unit">{{ row.unit }}</span><small v-if="row.opening_quantity">期初 {{ displayQuantity(row.opening_quantity) }}</small><small v-if="row.adjustment_quantity && Number(row.adjustment_quantity)">盘点调整 {{ displayQuantity(row.adjustment_quantity) }}</small><small>累计入 {{ displayQuantity(row.inbound_quantity ?? '—') }} · 出 {{ displayQuantity(row.outbound_quantity ?? '—') }}</small><small v-if="fabric && Number(row.rework_quantity) > 0">委外退厂返工 {{ displayQuantity(row.rework_quantity) }} {{ row.unit }}</small><small v-if="fabric && Number(row.supplier_returned_quantity) > 0">退供应商 {{ displayQuantity(row.supplier_returned_quantity) }} {{ row.unit }}</small><small v-if="row.transfer_quantity && Number(row.transfer_quantity)">调仓净额 {{ displayQuantity(row.transfer_quantity) }}</small><small v-if="isDefect(row)" class="stock-restriction">待处理不良 · 不可发</small><small v-else-if="restricted(row)" class="stock-restriction">{{ row.quality_status === 'HOLD' ? '暂停出库' : '不合格，暂不可出库' }}</small></td>
          <td data-label="仓位"><span class="stock-bin">{{ row.location_label || row.location || '未填仓位' }}</span><small v-if="!row.location_verified" class="stock-restriction">仓位待核实</small><small v-else-if="row.location_status !== 'ACTIVE'">仓位已停用 · 可出不可入</small></td>
          <td :data-label="fabric ? '缸号 / 卷号' : '批号'"><span>{{ row.lot || '—' }}</span><small v-if="fabric && row.roll_no">卷号 {{ row.roll_no }}</small></td>
          <td :data-label="fabric ? '入库日期 / 来源' : '入账日期 / 送货依据'"><span>{{ row.received_on || '日期未记录' }}</span><small v-if="fabric && row.counterparty">{{ row.counterparty }}</small><small>{{ fabric ? row.source_no || '系统收发单，见详情' : semiVoucher(row.source_no) || '凭证见详情' }}</small><small v-if="fabric && row.receipt_note" class="line-clamp-2" :title="row.receipt_note">{{ row.receipt_note }}</small></td>
          <td v-if="!fabric" class="stock-actions">
            <SemiStockRowActions :row="row" :restricted="!!restrictedOnly" :operate="canOperate" :bind="!!canBind" :control="!!canControlBatch(row)"
              :issue="!!canIssue(row)" :transfer="!!canTransfer(row)" :busy="loading" @detail="selected = row" @action="kind => emit('action', kind, row.id)" />
          </td>
          <td v-else class="stock-actions">
            <template v-if="needsLocation(row)">
              <Button v-if="canBind" size="sm" :disabled="!canBind || loading" @click="start('LOCATION_BIND', row)">核实仓位</Button>
            </template>
            <template v-else-if="showOperations">
              <Button v-if="!restrictedOnly" size="sm" :disabled="!canIssue(row)" :title="restricted(row) ? '已有暂停或不合格记录，请交 QC 处理' : ''" @click="start('ISSUE', row)">出库</Button>
              <Button size="sm" variant="outline" :disabled="!canTransfer(row)" @click="start('TRANSFER', row)">调仓</Button>
            </template>
            <Button size="sm" variant="ghost" @click="selected = row">详情</Button>
          </td>
        </tr></tbody>
      </table>
    </div>
    <div v-if="!filtered.length" class="stock-empty" role="status"><Package :size="28" /><strong>{{ rows.length ? '没有符合筛选条件的库存' : restrictedOnly ? '暂无受限库存' : '还没有实际入库记录' }}</strong><p>{{ rows.length ? fabric ? '可以清空筛选，或选择“全部库存”查看已清零批次。' : '清空筛选或取消“只看有库存”后重试。' : restrictedOnly ? '当前没有历史暂停或不合格批次。' : '实际收料保存后，物料和仓位会显示在这里。' }}</p><FabricClearFilters v-if="fabric && hasFilters" @click="resetFilters" /></div>
    <footer class="stock-footer"><span>共 {{ filtered.length }} 个批次<span v-if="filtered.length"> · 显示 {{ page * 30 + 1 }}–{{ Math.min((page + 1) * 30, filtered.length) }}</span></span><div><Button size="sm" variant="outline" :disabled="page === 0" @click="page--">上一页</Button><span>{{ page + 1 }} / {{ pages }}</span><Button size="sm" variant="outline" :disabled="page + 1 >= pages" @click="page++">下一页</Button></div></footer>
    <p class="stock-footnote">{{ fabric ? '数量来自已登记收发、期初库存及盘点差异；尚未导入的历史实物不计入。质检由 QC 模块负责。' : '库存按实际收发、调仓、更正、期初库存及盘点差异汇总。暂停发料按 QC 或主管通知解除。' }}<template v-if="fabric && !restrictedOnly">车间退料、退给供应商及冲销请到<RouterLink :to="movementsPath">收发记录</RouterLink>办理。</template></p>
    <WarehouseDetailDialog v-if="selected" title="库存批次详情" :icon="Package" :wide="!fabric" close-label="关闭库存批次详情" @close="selected = undefined">
      <template #status>
        <span v-if="restricted(selected)" class="fabric-detail-badge" data-tone="warning">{{ selected.quality_status === 'HOLD' ? '暂停发料' : '不合格' }}</span>
        <span v-else-if="!selected.location_verified && Number(selected.quantity) > 0" class="fabric-detail-badge" data-tone="warning">仓位待核实</span>
        <span v-else-if="Number(selected.quantity) === 0" class="fabric-detail-badge">库存已清零</span>
      </template>
      <section class="fabric-detail-overview" aria-label="批次概览">
        <div class="fabric-detail-identity"><h3>{{ selected.item_name }}</h3><p>{{ [fabric ? categoryLabels[selected.material_category] : selected.process_state, selected.item_code].filter(Boolean).join(' · ') }}</p></div>
        <dl class="fabric-detail-metrics">
          <div><dt>当前库存</dt><dd><strong>{{ displayQuantity(selected.quantity) }}</strong> <small>{{ selected.unit }}</small></dd></div>
          <div v-if="Number(selected.rework_quantity) > 0"><dt>{{ fabric ? '委外退厂返工' : '已送修' }}</dt><dd>{{ displayQuantity(selected.rework_quantity) }} {{ selected.unit }}</dd></div>
          <div><dt>仓位</dt><dd>{{ selected.location_label || selected.location || '未记录' }}</dd></div>
        </dl>
      </section>
      <p v-if="!fabric && selected.quality_status === 'HOLD'" class="stock-footnote">按 QC 或主管通知解除暂停后可发料。</p>
      <section class="fabric-detail-section">
        <h3>批次与来源</h3>
        <dl class="fabric-detail-fields">
          <div v-if="!fabric || selected.material_category === 'FABRIC' || selected.lot"><dt>{{ fabric ? '缸号 / 批号' : '批号' }}</dt><dd>{{ selected.lot || '未记录' }}</dd></div>
          <div v-if="fabric && selected.roll_no"><dt>卷号</dt><dd>{{ selected.roll_no }}</dd></div>
          <div><dt>入账日期</dt><dd>{{ selected.received_on || '未记录' }}</dd></div>
          <div v-if="selected.counterparty"><dt>来源单位</dt><dd>{{ selected.counterparty }}</dd></div>
          <div v-if="fabric ? selected.source_no : semiVoucher(selected.source_no)"><dt>来源凭证</dt><dd>{{ selected.source_no }} <RouterLink v-if="!fabric && selected.source_document" :to="{path:'/modules/pmc-warehouse/semi-finished-warehouse/inventory',query:{factory:'huakang-c',view:'movements',record:selected.source_document}}">追溯原凭证 ↗</RouterLink></dd></div>
          <div v-if="fabric && selected.receipt_note" class="wide"><dt>收料备注</dt><dd>{{ selected.receipt_note }}</dd></div>
          <div v-if="selected.production_no"><dt>生产 / 放产单号</dt><dd>{{ selected.production_no }}</dd></div>
          <div v-if="selected.style_no"><dt>货号</dt><dd>{{ selected.style_no }}</dd></div>
          <div v-if="fabric || selected.customer_name"><dt>客户名称</dt><dd>{{ fabric ? fabricCustomerLabel(selected.customer_name) : selected.customer_name }}</dd></div>
          <div v-if="selected.material_detail" class="wide"><dt>物料明细</dt><dd>{{ selected.material_detail }}</dd></div>
        </dl>
      </section>
      <details v-if="fabric" class="fabric-detail-section fabric-detail-disclosure">
        <summary>{{ fabric ? '批次追溯' : '单据追溯' }}</summary>
        <dl class="fabric-detail-fields fabric-detail-disclosure-body">
          <div class="wide"><dt>完整批次编号</dt><dd class="fabric-detail-code">{{ selected.id }}</dd></div>
          <div v-if="selected.source_document" class="wide"><dt>来源记录编号</dt><dd class="fabric-detail-code">{{ selected.source_document }}</dd></div>
        </dl>
      </details>
      <FabricReceiptMetadataHistory v-if="fabric && canCorrectMetadata && selected.metadata_history?.length" :events="selected.metadata_history" />
      <template v-if="metadataAllowed || (needsLocation(selected) ? canBind : canOperate || canControlBatch(selected))" #actions>
        <Button v-if="metadataAllowed" type="button" variant="outline" :disabled="loading" @click="editingMetadata = true">{{ selected.metadata_customer_only ? '更正客户名称' : '更正缸卷号 / 客户' }}</Button>
        <Button v-if="needsLocation(selected)" :disabled="!canBind || loading" @click="start('LOCATION_BIND', selected)">核实仓位</Button>
        <template v-else>
          <Button v-if="canOperate" variant="outline" :disabled="!canTransfer(selected)" @click="start('TRANSFER', selected)"><MoveHorizontal :size="16" />调仓</Button>
          <Button v-if="canControlBatch(selected)" variant="outline" :disabled="loading" :data-semi-focus="`${controlKind(selected)}:${selected.id}`" @click="control(selected)">{{ controlLabel(selected) }}</Button>
          <Button v-if="!fabric && canOperate && selected.location_verified && Number(selected.rework_available_quantity) > 0" variant="outline" :disabled="loading" @click="emit('action', 'REWORK_SEND', selected.id); selected = undefined">送修</Button>
          <Button v-if="canOperate && !restrictedOnly" :disabled="!canIssue(selected)" @click="start('ISSUE', selected)">办理出库</Button>
        </template>
      </template>
    </WarehouseDetailDialog>
    <FabricReceiptMetadataDialog v-if="editingMetadata && metadataAllowed && selected" :target="{ batch_id: selected.id }"
      @close="editingMetadata = false" @saved="metadataSaved" />

  </div>
</template>

<style scoped>
.stock-selection{display:flex;align-items:center;gap:12px;padding:0 24px 16px;font-size:12px;color:var(--muted-foreground)}.stock-location-notice{margin:0 24px 16px;padding:12px 14px;border:1px solid #fcd34d;border-radius:8px;background:#fffbeb;color:#92400e;font-size:13px}.stock-check{width:38px}.stock-check input{accent-color:var(--primary)}
.stock-ledger{color:var(--foreground);font-size:13px}.stock-heading{display:flex;align-items:center;justify-content:space-between;gap:16px;padding:22px 24px 18px}.stock-heading h2{font-size:18px;font-weight:650}.stock-heading p{color:var(--muted-foreground);margin-top:5px}.stock-heading-actions{display:flex;align-items:center;gap:18px}.stock-heading-actions a{display:flex;align-items:center;gap:4px;color:var(--primary);white-space:nowrap}.stock-totals{display:flex;gap:0;margin:0 24px 20px;padding:16px 0;background:var(--muted);border-radius:8px}.stock-totals>div{padding:0 24px;border-right:1px solid var(--border);min-width:140px}.stock-totals>div:last-child{border:0}.stock-totals span{display:block;color:var(--muted-foreground);font-size:12px;margin-bottom:3px}.stock-totals strong{display:inline-block;font-size:25px;font-weight:650;line-height:1.3;color:var(--primary);margin-right:16px;font-variant-numeric:tabular-nums}.stock-totals small{font-size:12px;font-weight:400;color:var(--muted-foreground);margin-left:6px}.stock-filters{display:flex;align-items:end;flex-wrap:wrap;gap:14px;padding:0 24px 20px}.stock-filters label>span{display:block;margin-bottom:6px;color:var(--muted-foreground);font-size:12px}.stock-search{flex:1;min-width:200px;max-width:540px}.stock-search>div{display:flex;align-items:center;border:1px solid var(--border);border-radius:7px;padding:0 10px;background:var(--card);gap:8px}.stock-search svg{color:var(--muted-foreground);flex-shrink:0}.stock-search input{border:0;outline:none;width:100%;padding:10px 0;background:transparent;font:inherit}.stock-search>div:focus-within{outline:2px solid var(--ring)}.stock-filters select{min-width:145px;background:var(--card);border:1px solid var(--border);border-radius:7px;padding:10px;font:inherit}.stock-checkbox{display:flex;align-items:center;gap:7px;min-height:40px;color:var(--muted-foreground)}.stock-checkbox input{accent-color:var(--primary)}.stock-table-wrap{overflow:auto}.stock-table{width:100%;border-collapse:collapse;text-align:left}.stock-table th{background:var(--muted);font-size:12px;font-weight:500;color:var(--muted-foreground);padding:12px 16px;white-space:nowrap}.stock-table td{padding:18px 16px;border-bottom:1px solid var(--border);vertical-align:middle}.stock-table th:first-child,.stock-table td:first-child{padding-left:24px}.stock-table tr:hover{background:color-mix(in srgb,var(--muted) 45%,transparent)}.stock-material{min-width:170px;max-width:320px}.stock-material strong{display:block;font-size:14px;font-weight:600;overflow-wrap:anywhere}.stock-table small{display:block;color:var(--muted-foreground);font-size:12px;margin-top:5px;overflow-wrap:anywhere}.stock-number{white-space:nowrap;text-align:right}.stock-number strong{font-size:20px;font-weight:650;font-variant-numeric:tabular-nums}.stock-unit{font-size:12px;margin-left:5px;color:var(--muted-foreground)}.stock-bin{background:var(--muted);padding:4px 9px;border-radius:4px;white-space:nowrap}.stock-table .stock-restriction{color:#b45309}.stock-action-column{width:200px}.stock-actions{white-space:nowrap}.stock-actions button+button{margin-left:6px}.stock-footer{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:16px 24px;color:var(--muted-foreground);font-size:12px}.stock-footer>div{display:flex;align-items:center;gap:12px}.stock-footnote{padding:0 24px 18px;font-size:12px;color:var(--muted-foreground)}.stock-empty{display:grid;justify-items:center;gap:8px;padding:36px;color:var(--muted-foreground)}
@media(max-width:760px){.stock-heading{align-items:start;padding:18px;flex-wrap:wrap}.stock-heading-actions{width:100%;justify-content:space-between}.stock-totals{margin:0 16px 18px;flex-wrap:wrap;gap:12px}.stock-totals>div{min-width:0;padding:0 16px}.stock-totals strong{font-size:22px}.stock-filters{padding:0 16px 16px}.stock-search{flex-basis:100%;max-width:none}.stock-table,.stock-table tbody{display:block}.stock-table thead{display:none}.stock-table tr{display:grid;grid-template-columns:1fr 1fr;margin:0 16px 14px;border:1px solid var(--border);border-radius:8px;padding:14px;gap:12px}.stock-table td,.stock-table td:first-child{display:block;padding:0;border:0;text-align:left;min-width:0}.stock-table td::before{content:attr(data-label);display:block;font-size:11px;color:var(--muted-foreground);margin-bottom:3px}.stock-table .stock-material{grid-column:1/-1;max-width:none}.stock-check::before,.stock-material::before,.stock-actions::before{display:none!important}.stock-table .stock-actions{grid-column:1/-1;display:flex;border-top:1px solid var(--border);padding-top:12px}.stock-actions button{flex:1}.stock-footer{padding:12px 16px;flex-wrap:wrap}.stock-footnote{padding:0 16px 16px}}
@media (max-width: 760px) {
  .semi-stock-ledger .stock-table .stock-actions { flex-wrap: wrap; gap: .375rem; }
  .semi-stock-ledger .stock-actions button + button { margin-left: 0; }
}
 .semi-stock-ledger .stock-totals {padding:10px 0;margin-bottom:12px;align-items:center;flex-wrap:wrap;gap:6px}.semi-stock-ledger .stock-totals>div {padding:0 15px;min-width:0}.semi-stock-ledger .stock-totals strong {font-size:21px;margin-right:6px}.semi-stock-ledger .stock-filters {gap:8px;padding-bottom:12px;align-items:flex-end}.semi-stock-ledger .stock-filters select {min-width:110px;max-width:180px;padding:8px}.semi-stock-filter-actions{margin-left:auto;display:flex;flex-wrap:wrap;gap:8px}.semi-stock-ledger .stock-selection{flex-wrap:wrap;padding-bottom:12px}.semi-stock-ledger .stock-table td{padding-top:10px;padding-bottom:10px}.semi-stock-ledger .stock-result-count{margin-left:auto}
@media(max-width:760px){.semi-stock-ledger .stock-totals>div{flex:1 1 120px}.semi-stock-ledger .stock-filters label{min-width:0;flex:1 1 135px}.semi-stock-ledger .stock-filters select{min-width:0;max-width:100%;width:100%}.semi-stock-filter-actions{margin-left:0}.semi-stock-ledger .stock-table td{padding-top:0;padding-bottom:0}}
</style>
<style scoped>
.fabric-stock-ledger .stock-heading{padding:18px 24px;border-bottom:1px solid var(--border)}
.fabric-stock-ledger .stock-totals{margin:16px 24px;padding:14px 0;background:#f8fafc;border:1px solid var(--border)}
.fabric-stock-ledger .stock-totals strong{font-size:23px;font-weight:600}
.fabric-stock-ledger .stock-filters{padding:12px 24px;gap:12px;align-items:center;border-top:1px solid var(--border);border-bottom:1px solid var(--border)}
.fabric-stock-ledger .stock-filters label{display:flex;align-items:center;gap:8px}
.fabric-stock-ledger .stock-filters label>span{margin:0;white-space:nowrap}
.fabric-stock-ledger .stock-filters select{min-width:108px;max-width:220px;padding:8px 10px;height:36px;font-size:13px;background:#f8fafc}
.fabric-stock-ledger .stock-filters button{height:36px;font-size:13px}
.stock-more-filters{display:flex;flex-wrap:wrap;align-items:center;gap:14px;padding:12px 24px;background:#f8fafc;border-bottom:1px solid var(--border)}
.stock-more-filters label,.stock-date-filter{display:flex;align-items:center;gap:8px;font-size:13px;color:var(--muted-foreground)}
.stock-more-filters select{min-width:115px;max-width:280px;border:1px solid var(--border);border-radius:7px;padding:8px 10px;background:white;color:var(--foreground);font-size:13px;height:36px}
.stock-more-filters small{font-size:12px;color:var(--muted-foreground)}
.fabric-stock-ledger .stock-selection{padding:12px 24px;flex-wrap:wrap;min-height:44px;font-size:13px}
.stock-selection-warning{color:#b45309}
.stock-result-count{margin-left:auto}
.fabric-stock-ledger .stock-table th{background:#f8fafc}
.fabric-stock-ledger .stock-table td{padding-top:14px;padding-bottom:14px}
.fabric-stock-ledger .stock-number strong{font-weight:600}
.stock-category{font-size:12px;margin-left:6px;padding:1px 6px;border:1px solid var(--border);border-radius:4px;background:#f8fafc}
.fabric-stock-ledger .stock-location-notice{margin:12px 24px 0}
.fabric-stock-ledger .stock-footnote{padding:12px 24px;background:#f8fafc;border-top:1px solid var(--border);font-size:12px}
.fabric-stock-ledger .stock-footnote a{color:var(--primary);text-decoration:underline;margin-inline:2px}
@media(max-width:760px){.fabric-stock-ledger .stock-heading{padding:18px 16px}.fabric-stock-ledger .stock-totals{margin:14px 16px}.fabric-stock-ledger .stock-filters,.stock-more-filters{padding:12px 16px;gap:12px}.fabric-stock-ledger .stock-filters label{flex:1;min-width:210px;justify-content:space-between}.fabric-stock-ledger .stock-filters select{flex:1;max-width:none;min-width:0}.stock-more-filters label{width:100%;justify-content:space-between}.stock-more-filters select{flex:1;max-width:80%}.fabric-stock-ledger .stock-selection{padding:12px 16px}.stock-result-count{margin-left:0}.fabric-stock-ledger .stock-table td{padding-top:0;padding-bottom:0}}
 .semi-stock-ledger .stock-totals {padding:10px 0;margin-bottom:12px;align-items:center;flex-wrap:wrap;gap:6px}.semi-stock-ledger .stock-totals>div {padding:0 15px;min-width:0}.semi-stock-ledger .stock-totals strong {font-size:21px;margin-right:6px}.semi-stock-ledger .stock-filters {gap:8px;padding-bottom:12px;align-items:flex-end}.semi-stock-ledger .stock-filters select {min-width:110px;max-width:180px;padding:8px}.semi-stock-filter-actions{margin-left:auto;display:flex;flex-wrap:wrap;gap:8px}.semi-stock-ledger .stock-selection{flex-wrap:wrap;padding-bottom:12px}.semi-stock-ledger .stock-table td{padding-top:10px;padding-bottom:10px}.semi-stock-ledger .stock-result-count{margin-left:auto}
@media(max-width:760px){.semi-stock-ledger .stock-totals>div{flex:1 1 120px}.semi-stock-ledger .stock-filters label{min-width:0;flex:1 1 135px}.semi-stock-ledger .stock-filters select{min-width:0;max-width:100%;width:100%}.semi-stock-filter-actions{margin-left:0}.semi-stock-ledger .stock-table td{padding-top:0;padding-bottom:0}}
</style>
