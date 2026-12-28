<script setup lang="ts">
import { remainingBundles } from './receiptPackaging'
import { vFabricStickyTable } from './fabricStickyTable'
import { fabricCustomerLabel, fabricQuantity, fabricReference } from './fabricDisplay'
import FabricClearFilters from './FabricClearFilters.vue'
import { computed, inject, ref, shallowRef, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { FocusScope } from 'reka-ui'
import { Search, ArrowUpRight, MoveHorizontal, Package } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { subcontractOrderLink } from '@/api/fabricSubcontract'
import type { WarehouseBatch, WarehouseDocument, WarehouseDomain } from '@/api/warehouseOperations'
import { isSubcontractSend, sumQuantities } from './operations'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import DateRangeFilter from '@/components/DateRangeFilter.vue'
import FabricReceiptMetadataDialog from './FabricReceiptMetadataDialog.vue'
import FabricReceiptMetadataHistory from './FabricReceiptMetadataHistory.vue'
import FabricRollHistory from './FabricRollHistory.vue'
import FabricStockPolicyDialog from './FabricStockPolicyDialog.vue'
import FabricApprovalBackLink from './FabricApprovalBackLink.vue'
import { fabricApprovalLink, stockPolicyReasons, stockStatusLabels } from './fabricApprovalLinks'
import type { FabricStockStatus } from '@/api/fabricApprovals'
import type { DateRange } from 'reka-ui'
import { inventorySearchKey, exceptionSearchKey } from './inventorySearch'
import { stockLocationKey, stockRestricted, stockStateMatches, sortStockRows, type StockSort, type StockState } from './stockLedger'
import FabricSourceFilters from './FabricSourceFilters.vue'
import { sourceLabel, usageLabel } from './fabricSourceLabels'
import { purchaseLocation, purchaseLocationId, receiptHistory } from './fabricReceiptLinks'
import type { FabricSourceType, FabricUsage } from '@/api/fabricSources'

const props = defineProps<{ rows: WarehouseBatch[]; warehouse: WarehouseDomain; canOperate: boolean; canBind?: boolean; canCorrectMetadata?: boolean; loading: boolean; title?: string; restrictedOnly?: boolean; documents?: WarehouseDocument[] }>()
const emit = defineEmits<{ action: [kind: 'ISSUE' | 'TRANSFER' | 'LOCATION_BIND', batchId: string]; stockIssue: [batchId: string, detailTrigger?: HTMLElement]; refresh: []; bulk: [ids: string[]] }>()
const fabric = computed(() => props.warehouse === 'fabric')
const route = useRoute(), router = useRouter()
const receiptStock = computed(() => fabric.value && !props.restrictedOnly ? purchaseLocationId(route?.query?.receipt_stock) : '')
const sourceType = ref<FabricSourceType | ''>(''), usage = ref<FabricUsage | ''>('')
const displayQuantity = (value: string | number | null | undefined) => fabric.value ? fabricQuantity(value) : value
function amounts(values: Record<string, string>) {
  return Object.entries(values).map(([currency, amount]) => (currency === 'CNY' ? '¥' : currency + ' ') + amount).join(' · ') || '待核'
}
function costLabel(cost: NonNullable<WarehouseBatch['processing_cost']>) {
  return cost.pending || amounts(cost.totals)
}
function unitCost(cost: NonNullable<WarehouseBatch['processing_cost']>, unit: string) {
  if (!cost.unit_price) return cost.pending ? '待核' : '分币种核算'
  const price = cost.unit_price.replace(/(\.\d{2}\d*?)0+$/, '$1')
  return amounts({ [cost.currency]: price }) + ' / ' + unit
}
function inventoryStatusLabel(row: WarehouseBatch) {
  const status = row.inventory_status
  // 人工设为无单的批次仍可能保留原放产单号。
  if (status === 'UNASSIGNED' && !row.production_no && !row.procurement_receipt?.source_facts?.release_no
    && !row.subcontract_attribution?.original_release_nos?.some(Boolean)) return '未关联放产单'
  return status ? stockStatusLabels[status] : ''
}
function customerLabel(row: WarehouseBatch) {
  if (row.shared_ownership) return '共用'
  const shares = row.subcontract_attribution?.shares
  return shares && shares.length > 1 ? '按原实发分摊' : fabricCustomerLabel(shares?.[0]?.customer_name ?? row.customer_name)
}
const showSelection = computed(() => !props.restrictedOnly && (!fabric.value || props.canOperate))
const headerSearch = inject(props.restrictedOnly ? exceptionSearchKey : inventorySearchKey, undefined)
const useHeaderSearch = computed(() => fabric.value && headerSearch?.active.value)
const localSearch = ref('')
const search = computed({ get: () => useHeaderSearch.value ? headerSearch!.search.value : localSearch.value, set: value => { if (useHeaderSearch.value) headerSearch!.search.value = value; else localSearch.value = value } })
const location = ref(''), onlyStock = ref(true), page = ref(0), selected = ref<WarehouseBatch>()
const subcontractSends = computed(() => selected.value && fabric.value
  ? props.documents?.filter(row => isSubcontractSend(row) && row.data.batch_id === selected.value?.id) ?? [] : [])
const batchLink = computed(() => fabric.value && !props.restrictedOnly ? purchaseLocationId(route?.query?.batch) : '')
let openedBatch = ''
watch([batchLink, () => props.rows], ([id, rows]) => {
  if (!id) { openedBatch = ''; return }
  const row = id !== openedBatch && rows.find(item => item.id === id)
  if (row) { selected.value = row; openedBatch = id }
}, { immediate: true, flush: 'post' })
const editingMetadata = ref(false)
const policyAction = ref<'PRICE' | 'STATUS'>()
const businessStatus = ref<FabricStockStatus | ''>('')
function policySaved() {
  policyAction.value = undefined
  metadataSaved()
}
let refreshBatch = ''
const metadataAllowed = computed(() => fabric.value && (props.canCorrectMetadata || props.canOperate) && selected.value?.metadata_editable)
function metadataSaved() {
  refreshBatch = selected.value?.id ?? ''
  editingMetadata.value = false
  emit('refresh')
}
const warehouseName = ref(''), category = ref(''), unit = ref(''), counterparty = ref('')
const stockState = ref<StockState>('IN_STOCK'), sort = ref<StockSort>('DEFAULT'), moreFilters = ref(false)
const restriction = ref('')
const dates = shallowRef<DateRange>({ start: undefined, end: undefined })
const dateFrom = computed(() => dates.value.start?.toString() ?? ''), dateTo = computed(() => dates.value.end?.toString() ?? '')
const categoryLabels: Record<string, string> = { FABRIC: '布料', ACCESSORY: '辅料', THREAD: '线' }
const keyFor = stockLocationKey
const options = (values: string[]) => [...new Set(values.filter(Boolean))].sort((a, b) => a.localeCompare(b, 'zh-CN', { numeric: true }))
const warehouses = computed(() => options(props.rows.map(row => row.warehouse_name || '')))
const units = computed(() => options(props.rows.map(row => row.unit)))
const counterparties = computed(() => options(props.rows.map(row => row.counterparty)))
const locations = computed(() => [...new Map(props.rows.filter(row => !warehouseName.value || row.warehouse_name === warehouseName.value).map(row => [keyFor(row), { id: keyFor(row), label: row.location_label || row.location }])).values()].sort((a, b) => a.label.localeCompare(b.label, 'zh-CN', { numeric: true })))
const checked = ref<string[]>([])
const masterPath = computed(() => `/modules/pmc-warehouse/${props.warehouse === 'fabric' ? 'fabric-warehouse' : 'semi-finished-warehouse'}/master?factory=huakang-c&view=locations`)
const inStock = computed(() => (fabric.value ? filtered.value : props.rows).filter(row => Number(row.quantity) > 0))
const materialCount = computed(() => new Set(inStock.value.map(row => JSON.stringify([row.item_code, row.unit, row.process_state]))).size)
const totals = computed(() => [...new Set(inStock.value.map(row => row.unit))].map(unit => ({ unit, quantity: sumQuantities(inStock.value.filter(row => row.unit === unit).map(row => row.quantity)) })))
const filtered = computed(() => {
  if (receiptStock.value) return props.rows.filter(row => (row.receipt_stock_key || row.source_document) === receiptStock.value)
  return sortStockRows(props.rows.filter(row => (fabric.value ? stockStateMatches(row, stockState.value) : !onlyStock.value || Number(row.quantity) > 0)
  && (!props.restrictedOnly || !restriction.value || row.quality_status === restriction.value)
  && (!location.value || location.value === keyFor(row))
  && (!fabric.value || ((!warehouseName.value || row.warehouse_name === warehouseName.value) && (!category.value || row.material_category === category.value)
    && (!sourceType.value || (row.source_type ?? 'PURCHASE') === sourceType.value)
    && (!businessStatus.value || row.inventory_status === businessStatus.value)
    && (!usage.value || (row.usage ?? 'LOCAL_FACTORY') === usage.value)
    && (!unit.value || row.unit === unit.value) && (!counterparty.value || row.counterparty === counterparty.value)
    && (!dateFrom.value || row.received_on >= dateFrom.value) && (!dateTo.value || (!!row.received_on && row.received_on <= dateTo.value))))
  && [row.item_name, row.item_code, row.lot, row.roll_no, row.source_no, row.counterparty, row.production_no, row.id, row.process_state]
    .concat(row.warehouse_name || '', row.location_label || row.location).join(' ').toLocaleLowerCase().includes(search.value.trim().toLocaleLowerCase())), fabric.value ? sort.value : 'DEFAULT')
})
const hasFilters = computed(() => !!(search.value || location.value || restriction.value || (fabric.value ? receiptStock.value || sourceType.value || usage.value || warehouseName.value || category.value || unit.value || counterparty.value || dateFrom.value || dateTo.value || stockState.value !== 'IN_STOCK' || businessStatus.value || sort.value !== 'DEFAULT' : !onlyStock.value)))
const advancedCount = computed(() => [unit.value, counterparty.value, dateFrom.value || dateTo.value].filter(Boolean).length)
function resetFilters() {
  search.value = ''; location.value = ''; warehouseName.value = ''; category.value = ''; unit.value = ''; counterparty.value = ''; restriction.value = ''
  sourceType.value = ''; usage.value = ''; businessStatus.value = ''; stockState.value = 'IN_STOCK'; sort.value = 'DEFAULT'; onlyStock.value = true; dates.value = { start: undefined, end: undefined }
  if (receiptStock.value) void router.replace({ path: route.path, query: { ...route.query, receipt_stock: undefined } })
}
const visible = computed(() => filtered.value.slice(page.value * 30, page.value * 30 + 30))
const pages = computed(() => Math.max(1, Math.ceil(filtered.value.length / 30)))
watch([search, location, onlyStock, warehouseName, category, unit, counterparty, stockState, sort, dateFrom, dateTo, restriction, businessStatus, sourceType, usage, receiptStock], () => { page.value = 0 })
watch(receiptStock, () => { checked.value = []; selected.value = undefined })
watch(warehouseName, () => { if (!locations.value.some(row => row.id === location.value)) location.value = '' })
watch(() => [props.rows, props.canOperate], () => {
  page.value = Math.min(page.value, pages.value - 1)
  const detailId = refreshBatch || (selected.value?.id === batchLink.value ? batchLink.value : '')
  selected.value = fabric.value && detailId ? props.rows.find(row => row.id === detailId) : undefined
  refreshBatch = ''
  checked.value = checked.value.filter(id => props.canOperate && props.rows.some(row => row.id === id && stockStateMatches(row, 'AVAILABLE')))
})
watch(() => selected.value?.id, () => { editingMetadata.value = false })
const restricted = stockRestricted
const needsLocation = (row: WarehouseBatch) => !row.location_verified && Number(row.quantity) > 0
const canIssue = (row: WarehouseBatch) => props.canOperate && row.location_verified && Number(row.quantity) > 0 && !restricted(row) && !props.loading
const canTransfer = (row: WarehouseBatch) => props.canOperate && row.location_verified && Number(row.quantity) > 0 && !props.loading
const canSelect = (row: WarehouseBatch) => fabric.value
  ? props.canOperate && row.location_verified && !props.loading : canIssue(row)
const selectable = computed(() => visible.value.filter(canSelect))
const checkedRows = computed(() => props.rows.filter(row => checked.value.includes(row.id)))
function startCount() {
  if (!fabric.value || !props.canOperate || checked.value.length > 500 || !checkedRows.value.every(canSelect)) return
  void router.push({path: route.path, query: {factory: 'huakang-c', view: 'stocktake'},
    state: { countSelection: [...checked.value] }})
}
const hiddenSelectionCount = computed(() => checked.value.filter(id => !visible.value.some(row => row.id === id)).length)
const partlySelected = computed(() => selectable.value.some(row => checked.value.includes(row.id)) && !selectable.value.every(row => checked.value.includes(row.id)))
function selectVisible(event: Event) { const ids = selectable.value.map(row => row.id); checked.value = (event.target as HTMLInputElement).checked ? [...new Set([...checked.value, ...ids])] : checked.value.filter(id => !ids.includes(id)) }
let detailTrigger: { batchId: string; element: HTMLElement } | undefined
let stockIssueHandoff = false
function openDetail(row: WarehouseBatch, event: MouseEvent) {
  detailTrigger = event.currentTarget instanceof HTMLElement ? { batchId: row.id, element: event.currentTarget } : undefined
  selected.value = row
}
function onDetailCloseFocus(event: Event) {
  if (!stockIssueHandoff) return
  stockIssueHandoff = false
  event.preventDefault()
}
function start(kind: 'ISSUE' | 'TRANSFER' | 'LOCATION_BIND', row: WarehouseBatch, fromDetail = false) {
  if (!(kind === 'LOCATION_BIND' ? props.canBind && !row.location_verified && Number(row.quantity) > 0 : kind === 'ISSUE' ? canIssue(row) : canTransfer(row))) return
  const stockIssue = fabric.value && !props.restrictedOnly && kind === 'ISSUE'
  stockIssueHandoff = stockIssue && fromDetail
  selected.value = undefined
  if (stockIssue) emit('stockIssue', row.id, fromDetail && detailTrigger?.batchId === row.id ? detailTrigger.element : undefined)
  else emit('action', kind, row.id)
}
const receiptsPath = computed(() => `/modules/pmc-warehouse/${props.warehouse === 'fabric' ? 'fabric-warehouse' : 'semi-finished-warehouse'}/receipts?factory=huakang-c&view=history`)
const movementsPath = '/modules/pmc-warehouse/fabric-warehouse/inventory?factory=huakang-c&view=movements'
</script>

<template>
  <div class="stock-ledger" :class="{ 'fabric-stock-ledger': fabric }">
    <header v-if="!receiptStock" class="stock-heading">
      <div><h2>{{ title || '库存台账' }}</h2><p v-if="restrictedOnly">核对历史暂停或不合格批次，可按实物调仓；质量处理由 QC 负责。</p><p v-else>查看已入库的{{ warehouse === 'fabric' ? '物料' : '半成品' }}，选择一行直接出库或调仓。</p></div>
      <div v-if="!fabric" class="stock-heading-actions"><RouterLink :to="masterPath">仓位维护</RouterLink><RouterLink :to="receiptsPath">查看入库记录 <ArrowUpRight :size="14" /></RouterLink><Button variant="outline" :disabled="loading" @click="emit('refresh')">刷新</Button></div>
    </header>
    <div v-if="!receiptStock" class="stock-totals" aria-label="当前库存概况">
      <div><span>{{ fabric && hasFilters ? '筛选内' : '' }}在库{{ warehouse === 'fabric' ? '物料' : '产品状态' }}</span><strong>{{ materialCount }}<small>种</small></strong></div>
      <div><span>在库批次</span><strong>{{ inStock.length }}<small>批</small></strong></div>
      <div class="stock-total-quantity"><span>{{ fabric && hasFilters ? '筛选内库存' : '库存' }}合计 · 按原单位</span><strong v-if="!totals.length">—</strong><strong v-for="total in totals" :key="total.unit">{{ displayQuantity(total.quantity) }}<small>{{ total.unit }}</small></strong></div>
    </div>
    <div v-if="fabric && !restrictedOnly" class="stock-source-toolbar">
      <div v-if="receiptStock" class="stock-receipt-heading">
        <div><h2>本次入库批次</h2><span role="status">{{ filtered.length }} 批</span></div>
        <Button type="button" size="sm" variant="outline" @click="resetFilters">查看全部库存</Button>
      </div>
      <FabricSourceFilters v-else v-model:source="sourceType" v-model:usage="usage" :disabled="loading" />
    </div>
    <div v-if="!receiptStock" class="stock-filters" :class="{ 'fabric-filter-grid fabric-filter-surface': fabric }">
      <label v-if="!useHeaderSearch" class="stock-search"><span>查找物料</span><div><Search :size="16" /><input v-model="search" type="search" aria-label="查找库存物料" placeholder="物料名称、编码、缸号或送货单号" /></div></label>
      <label v-if="fabric"><span>仓库</span><select v-model="warehouseName" aria-label="库存仓库"><option value="">全部仓库</option><option v-for="name in warehouses" :key="name" :value="name">{{ name }}</option></select></label>
      <label><span>仓位</span><select v-model="location" aria-label="库存仓位"><option value="">全部仓位</option><option v-for="value in locations" :key="value.id" :value="value.id">{{ value.label }}</option></select></label>
      <template v-if="fabric">
        <label v-if="restrictedOnly"><span>限制类型</span><select v-model="restriction" aria-label="库存限制类型"><option value="">全部限制</option><option value="HOLD">暂停</option><option value="REJECTED">不合格</option></select></label>
        <label><span>物料分类</span><select v-model="category" aria-label="库存物料分类"><option value="">全部分类</option><option v-for="(label, value) in categoryLabels" :key="value" :value="value">{{ label }}</option></select></label>
        <label v-if="!restrictedOnly"><span>库存归属与状态</span><select v-model="businessStatus" aria-label="库存归属与状态"><option value="">全部业务状态</option><option v-for="(label, key) in stockStatusLabels" :key="key" :value="key">{{ label }}</option></select></label>
        <label><span>库存状态</span><select v-model="stockState" aria-label="库存状态"><option value="IN_STOCK">有库存</option><option v-if="!restrictedOnly" value="AVAILABLE">可出库</option><option value="UNVERIFIED">仓位待核实</option><option v-if="!restrictedOnly" value="RESTRICTED">暂停 / 限制出库</option><option value="EMPTY">已清零</option><option value="ALL">全部库存</option></select></label>
        <label><span>排序</span><select v-model="sort" aria-label="库存排序"><option value="DEFAULT">默认顺序</option><option value="ITEM">物料编码顺序</option><option value="LOCATION">仓库 / 仓位顺序</option><option value="DATE_DESC">入库日期 · 最新在前</option><option value="DATE_ASC">入库日期 · 最早在前</option><option value="QUANTITY_ASC">同单位库存 · 从少到多</option><option value="QUANTITY_DESC">同单位库存 · 从多到少</option></select></label>
        <Button variant="outline" :aria-expanded="moreFilters" aria-controls="stock-more-filters" @click="moreFilters = !moreFilters">{{ moreFilters ? '收起筛选' : '更多筛选' }}{{ advancedCount ? `（${advancedCount}）` : '' }}</Button>
      </template>
      <label v-else class="stock-checkbox"><input v-model="onlyStock" type="checkbox" />只看有库存</label>
      <FabricClearFilters v-if="fabric" :disabled="!hasFilters" @click="resetFilters" />
      <Button v-else-if="hasFilters" variant="ghost" @click="resetFilters">重置筛选</Button>
      <div v-if="fabric" class="fabric-list-actions">
        <Button variant="outline" :disabled="loading" @click="emit('refresh')">刷新</Button>
      </div>
    </div>
    <div v-if="fabric && !receiptStock" v-show="moreFilters" id="stock-more-filters" class="stock-more-filters fabric-filter-grid fabric-filter-surface">
      <label>来源单位<select v-model="counterparty" aria-label="库存来源单位"><option value="">全部来源单位</option><option v-for="name in counterparties" :key="name" :value="name">{{ name }}</option></select></label>
      <label>原单位<select v-model="unit" aria-label="库存原单位"><option value="">全部单位</option><option v-for="value in units" :key="value" :value="value">{{ value }}</option></select></label>
      <div class="stock-date-filter fabric-filter-calendar"><span>入库日期</span><DateRangeFilter v-model="dates" label="库存入库日期范围" /></div>
      <small>按本批次原入库日期筛选，调仓不会重置日期。</small>
    </div>
    <div v-if="(receiptStock ? filtered : rows).some(row => !row.location_verified && Number(row.quantity) > 0)" class="stock-location-notice">部分旧记录的仓位尚未核实，数量保留；请先建立仓位，再由有更正权限的人员点击“核实仓位”。</div>
    <div v-if="!receiptStock || checked.length" class="stock-selection"><template v-if="checked.length || !fabric"><span>已选 <b>{{ checked.length }}</b> 项库存</span><Button v-if="fabric" size="sm" variant="outline" :disabled="loading || !canOperate || checked.length > 500" @click="startCount">盘点所选库存</Button>
      <span v-if="fabric && checked.length > 500" class="stock-selection-warning">每单最多盘点 500 批</span>
      <Button size="sm" :disabled="!checked.length || loading || !canOperate || !checkedRows.every(canIssue)" @click="emit('bulk', checked)">登记所选库存出库</Button><Button size="sm" variant="ghost" :disabled="!checked.length" @click="checked = []">清空选择</Button><template v-if="fabric && hiddenSelectionCount"><span class="stock-selection-warning">其中 {{ hiddenSelectionCount }} 项不在当前页</span><Button size="sm" variant="outline" @click="checked = checked.filter(id => visible.some(row => row.id === id))">仅保留当前页选择</Button></template></template><span v-else>{{ restrictedOnly ? '受限批次不可出库；调仓后仍保留原限制。' : canOperate ? '勾选库存可发起盘点或批量出库。受限及零库存批次只能盘点。' : '当前为只读查看，可打开详情追溯批次。' }}</span><span v-if="fabric" class="stock-result-count">{{ hasFilters ? '筛选结果' : '当前列表' }} {{ filtered.length }} 批</span></div>
    <div v-fabric-sticky-table="fabric" class="stock-table-wrap">
      <table class="stock-table" aria-label="库存物料与仓位">
        <thead><tr><th v-if="showSelection" class="stock-check"><input type="checkbox"  :aria-label="fabric ? '选择当前页有仓位的库存' : '选择当前页可出库库存'" :checked="!!selectable.length && selectable.every(row => checked.includes(row.id))" :indeterminate="partlySelected" :disabled="!selectable.length" @change="selectVisible" /></th><th>物料名称 / 编码</th><th v-if="warehouse === 'semi'">加工状态</th><th class="stock-number">当前库存</th><th>仓位</th><th>缸号 / 卷号</th><th>{{ fabric ? '入库日期 / 来源' : '入账日期 / 送货依据' }}</th><th class="stock-action-column" :class="{ 'fabric-table-action': fabric }">操作</th></tr></thead>
        <tbody><tr v-for="row in visible" :key="row.id">
          <td v-if="showSelection" class="stock-check"><input v-model="checked" type="checkbox" :value="row.id" :disabled="!canSelect(row)" :aria-label="`选择库存 ${row.id}`" /></td>
          <td data-label="物料" class="stock-material"><strong>{{ row.item_name }}</strong><small>{{ row.item_code }} <span v-if="fabric" class="stock-category">{{ categoryLabels[row.material_category] || '分类待核对' }}</span></small><small v-if="fabric">客户 · {{ customerLabel(row) }}<template v-if="row.inventory_status"> · {{ inventoryStatusLabel(row) }}</template></small><small v-if="fabric">{{ sourceLabel(row) }} · {{ usageLabel(row) }}</small></td>
          <td v-if="warehouse === 'semi'" data-label="加工状态">{{ row.process_state || '—' }}</td>
          <td data-label="当前库存" class="stock-number"><span v-if="fabric" class="stock-quantity"><strong>{{ displayQuantity(row.quantity) }}</strong>{{ ' ' }}<span class="stock-unit">{{ row.unit }}</span></span><template v-else><strong>{{ displayQuantity(row.quantity) }}</strong><span class="stock-unit">{{ row.unit }}</span></template><template v-if="fabric && row.processing_cost">
              <small :class="{ 'stock-restriction': row.processing_cost.pending }">成本 {{ costLabel(row.processing_cost) }}</small>
              <small v-if="!row.processing_cost.pending">{{ unitCost(row.processing_cost, row.unit) }}</small>
            </template><small v-if="row.opening_quantity">期初 {{ displayQuantity(row.opening_quantity) }}</small><small v-if="row.adjustment_quantity && Number(row.adjustment_quantity)">盘点调整 {{ displayQuantity(row.adjustment_quantity) }}</small><small>累计入 {{ displayQuantity(row.inbound_quantity ?? '—') }} · 出 {{ displayQuantity(row.outbound_quantity ?? '—') }}</small><small v-if="fabric && Number(row.rework_quantity) > 0">委外退厂返工 {{ displayQuantity(row.rework_quantity) }} {{ row.unit }}</small><small v-if="fabric && Number(row.supplier_returned_quantity) > 0">退供应商 {{ displayQuantity(row.supplier_returned_quantity) }} {{ row.unit }}</small><small v-if="row.transfer_quantity && Number(row.transfer_quantity)">调仓净额 {{ displayQuantity(row.transfer_quantity) }}</small><small v-if="restricted(row)" class="stock-restriction">{{ row.quality_status === 'HOLD' ? '暂停出库' : '不合格，暂不可出库' }}</small></td>
          <td data-label="仓位"><span class="stock-bin">{{ row.location_label || row.location || '未填仓位' }}</span><small v-if="!row.location_verified" class="stock-restriction">仓位待核实</small><small v-else-if="row.location_status !== 'ACTIVE'">仓位已停用 · 可出不可入</small></td>
          <td data-label="缸号 / 卷号">
            <span>{{ row.lot || '—' }}</span><small v-if="row.roll_no">卷号 {{ row.roll_no }}</small>
            <small v-if="fabric && row.material_category === 'FABRIC' && !row.packaging_reversed"
              :title="row.bundle_standard ? '仅按本行库存换算，每捆 ' + row.bundle_standard + ' ' + row.unit : undefined">{{ remainingBundles(row) }}</small>
            <small v-if="fabric && row.receipt_record_id && row.packaging_group_id">
              <RouterLink class="stock-packaging-link" :to="receiptHistory(row.receipt_record_id, row.packaging_group_id)">原收货包装</RouterLink><template v-if="row.packaging_reversed"> · 已冲销</template>
            </small>
          </td>
          <td :data-label="fabric ? '入库日期 / 来源' : '入账日期 / 送货依据'"><span>{{ row.received_on || '日期未记录' }}</span><small v-if="fabric && row.counterparty">{{ row.counterparty }}</small><small :title="fabric ? row.source_no : undefined">{{ fabric ? fabricReference(row.source_no, row.source_no ? '原凭证' : '系统收发单，见详情') : row.source_no || '系统收发单，见详情' }}</small><small v-if="fabric && row.receipt_note" class="line-clamp-2" :title="row.receipt_note">{{ row.receipt_note }}</small></td>
          <td class="stock-actions" :class="{ 'fabric-table-action': fabric }"><div :class="fabric ? 'fabric-action-slots' : 'contents'" :data-layout="fabric ? 'stock' : undefined"><Button class="fabric-slot-first" v-if="needsLocation(row)" v-show="!fabric || canBind" size="sm" :disabled="!canBind || loading" @click="start('LOCATION_BIND', row)">核实仓位</Button><template v-else-if="!fabric || canOperate"><Button class="fabric-slot-first" v-if="!restrictedOnly" size="sm" :disabled="!canIssue(row)" :title="restricted(row) ? '已有暂停或不合格记录，请交 QC 处理' : ''" :data-fabric-roll-trigger="fabric ? row.id : undefined" @click="start('ISSUE', row)">出库</Button><Button class="fabric-slot-main" size="sm" variant="outline" :disabled="!canTransfer(row)" @click="start('TRANSFER', row)">调仓</Button></template><Button class="fabric-slot-detail" size="sm" variant="ghost" @click="openDetail(row, $event)">详情</Button></div></td>
        </tr></tbody>
      </table>
    </div>
    <div v-if="!filtered.length" class="stock-empty" role="status"><Package :size="28" /><strong>{{ rows.length ? '没有符合筛选条件的库存' : restrictedOnly ? '暂无受限库存' : '还没有实际入库记录' }}</strong><p>{{ rows.length ? fabric ? '可以清空筛选，或选择“全部库存”查看已清零批次。' : '清空筛选或取消“只看有库存”后重试。' : restrictedOnly ? '当前没有历史暂停或不合格批次。' : '实际收料保存后，物料和仓位会显示在这里。' }}</p><FabricClearFilters v-if="fabric && hasFilters" @click="resetFilters" /></div>
    <footer class="stock-footer"><span>共 {{ filtered.length }} 个批次<span v-if="filtered.length"> · 显示 {{ page * 30 + 1 }}–{{ Math.min((page + 1) * 30, filtered.length) }}</span></span><div><Button size="sm" variant="outline" :disabled="page === 0" @click="page--">上一页</Button><span>{{ page + 1 }} / {{ pages }}</span><Button size="sm" variant="outline" :disabled="page + 1 >= pages" @click="page++">下一页</Button></div></footer>
    <p class="stock-footnote">数量来自已登记收发、期初库存及盘点差异；尚未导入的历史实物不计入。质检由 QC 模块负责。<template v-if="fabric && !restrictedOnly">车间退料、退给供应商及冲销请到<RouterLink :to="movementsPath">收发记录</RouterLink>办理。</template></p>
    <WarehouseDetailDialog v-if="fabric && selected && !policyAction && !editingMetadata" title="库存批次详情" :icon="Package" close-label="关闭库存批次详情" @close="selected = undefined" @close-auto-focus="onDetailCloseFocus">
      <template #status>
        <span v-if="restricted(selected)" class="fabric-detail-badge" data-tone="warning">{{ selected.quality_status === 'HOLD' ? '暂停发料' : '不合格' }}</span>
        <span v-else-if="!selected.location_verified && Number(selected.quantity) > 0" class="fabric-detail-badge" data-tone="warning">仓位待核实</span>
        <span v-else-if="Number(selected.quantity) === 0" class="fabric-detail-badge">库存已清零</span>
      </template>
      <FabricApprovalBackLink />
      <section class="fabric-detail-overview" aria-label="批次概览">
        <div class="fabric-detail-identity"><h3>{{ selected.item_name }}</h3><p>{{ [categoryLabels[selected.material_category], selected.item_code].filter(Boolean).join(' · ') }}</p></div>
        <dl class="fabric-detail-metrics">
          <div><dt>当前库存</dt><dd><strong>{{ displayQuantity(selected.quantity) }}</strong> <small>{{ selected.unit }}</small></dd></div>
          <div v-if="Number(selected.rework_quantity) > 0"><dt>委外退厂返工</dt><dd>{{ displayQuantity(selected.rework_quantity) }} {{ selected.unit }}</dd></div>
          <div><dt>仓位</dt><dd>{{ selected.location_label || selected.location || '未记录' }}</dd></div>
        </dl>
      </section>
      <section class="fabric-detail-section">
        <h3>批次与来源</h3>
        <dl class="fabric-detail-fields">
          <div v-if="selected.material_category === 'FABRIC' || selected.lot"><dt>缸号 / 批号</dt><dd>{{ selected.lot || '未记录' }}</dd></div>
          <div v-if="selected.roll_no"><dt>卷号</dt><dd>{{ selected.roll_no }}</dd></div>
          <div><dt>入账日期</dt><dd>{{ selected.received_on || '未记录' }}</dd></div>
          <div v-if="selected.counterparty"><dt>来源单位</dt><dd>{{ selected.counterparty }}</dd></div>
          <div v-if="selected.source_no"><dt>来源凭证</dt><dd>{{ selected.source_no }}</dd></div>
          <div v-if="selected.production_no"><dt>生产 / 放产单号</dt><dd>{{ selected.production_no }}</dd></div>
          <div v-if="selected.style_no"><dt>货号</dt><dd>{{ selected.style_no }}</dd></div>
          <div><dt>客户名称</dt><dd>{{ customerLabel(selected) }}</dd></div>
          <div v-if="selected.inventory_status"><dt>库存归属与状态</dt><dd>{{ inventoryStatusLabel(selected) }}</dd></div>
          <div v-if="selected.receipt_note" class="wide"><dt>收料备注</dt><dd>{{ selected.receipt_note }}</dd></div>
          <div v-if="selected.material_detail" class="wide"><dt>物料明细</dt><dd>{{ selected.material_detail }}</dd></div>
        </dl>
      </section>
      <section v-if="selected.processing_cost" class="fabric-detail-section" aria-label="委外结存成本">
        <h3>委外结存成本</h3>
        <dl class="fabric-detail-fields">
          <div><dt>合计成本</dt><dd>{{ costLabel(selected.processing_cost) }}</dd></div>
          <div><dt>成本单价</dt><dd>{{ unitCost(selected.processing_cost, selected.unit) }}</dd></div>
          <div><dt>原料费</dt><dd>{{ amounts(selected.processing_cost.raw) }}</dd></div>
          <div><dt>加工费</dt><dd>{{ selected.processing_cost.fee === null ? '待核价' : '¥' + selected.processing_cost.fee }}</dd></div>
          <div v-if="selected.subcontract_order_id" class="wide"><dt>原委外单</dt><dd>
            <RouterLink :to="subcontractOrderLink(selected.subcontract_order_id, selected.original_batch_id)">{{ selected.subcontract_order_id }}</RouterLink>
          </dd></div>
          <div v-if="selected.processing_cost.exception" class="wide"><dt>待核事项</dt><dd>{{ selected.processing_cost.exception }}</dd></div>
        </dl>
      </section>
      <section v-if="selected.subcontract_attribution?.shares.length" class="fabric-detail-section">
        <h3>{{ selected.shared_ownership ? '共用库存的原实发分摊' : '委外回仓批次当前归属' }}</h3>
        <dl class="fabric-detail-fields">
          <div v-for="share in selected.processing_cost?.shares ?? selected.subcontract_attribution.shares" :key="`${share.customer_name}:${share.inventory_owner || ''}`">
            <dt>{{ fabricCustomerLabel(selected.shared_ownership ? share.customer_name : share.inventory_owner || share.customer_name) }}</dt>
            <dd>现存 {{ fabricQuantity(share.quantity) }} {{ selected.unit }}
              <span v-for="(amount, currency) in share.amounts" :key="currency"> · {{ currency }} {{ Number(amount).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 6 }) }}</span>
            </dd>
          </div>
        </dl>
      </section>
      <section v-if="subcontractSends.length" class="fabric-detail-section">
        <h3>委外实发</h3>
        <ul class="fabric-detail-fields"><li v-for="row in subcontractSends" :key="row.id">
          <RouterLink :to="subcontractOrderLink(row.data.subcontract_order_id!, row.id)">{{ row.data.source_no }}</RouterLink>
          · {{ fabricQuantity(row.data.quantity) }} {{ row.data.unit }}<template v-if="row.reversed"> · 已冲销</template>
        </li></ul>
      </section>
      <section v-if="!restrictedOnly && canOperate && Number(selected.quantity) > 0" class="fabric-detail-section">
        <h3>库存变更</h3>
        <div class="stock-policy-actions">
          <Button size="sm" variant="outline" :disabled="loading" @click="policyAction = 'STATUS'">变更库存状态</Button>
          <Button size="sm" variant="outline" :disabled="loading" @click="policyAction = 'PRICE'">更正库存单价</Button>
        </div>
      </section>
      <section v-if="selected.stock_policy_history?.length" class="fabric-detail-section">
        <h3>库存变更记录</h3>
        <ul class="stock-policy-history"><li v-for="event in selected.stock_policy_history" :key="event.id">
          <strong>{{ event.action === 'PRICE' ? '更正单价' : stockStatusLabels[event.inventory_status!] }} · {{ event.business_date }}</strong>
          <span v-if="event.account_entries?.length || event.original_customer">原客户 {{ event.original_customers?.filter(Boolean).join('、') || event.original_customer || '未记录' }} · 原放产单 {{ event.original_production_no || '未挂单' }}</span>
          <span>{{ event.reason_code ? stockPolicyReasons[event.reason_code] + ' · ' : '' }}{{ event.reason }} · 审批人 {{ event.approved_by }}</span>
          <RouterLink v-if="event.approval_id" :to="fabricApprovalLink('audit', event.approval_id)">查看审批记录</RouterLink>
        </li></ul>
      </section>
      <details class="fabric-detail-section fabric-detail-disclosure">
        <summary>批次追溯</summary>
        <dl class="fabric-detail-fields fabric-detail-disclosure-body">
          <div class="wide"><dt>完整批次编号</dt><dd class="fabric-detail-code">{{ selected.id }}</dd></div>
          <div v-if="selected.source_document" class="wide"><dt>来源记录编号</dt><dd class="fabric-detail-code">{{ selected.source_document }}</dd></div>
        </dl>
      </details>
      <FabricReceiptMetadataHistory v-if="fabric && selected.metadata_history?.length" :events="selected.metadata_history" />
      <FabricRollHistory v-if="selected.material_category === 'FABRIC' && selected.lot" :key="selected.id"
        :batch-id="selected.id" :lot="selected.lot" :unit="selected.unit" />
      <template v-if="selected.subcontract_order_id || selected.receipt_stock_key || metadataAllowed || (needsLocation(selected) ? canBind : canOperate)" #actions>
        <Button v-if="selected.subcontract_order_id" as-child variant="outline"><RouterLink :to="subcontractOrderLink(selected.subcontract_order_id, selected.original_batch_id)">查看原委外单</RouterLink></Button>
        <Button v-if="selected.receipt_stock_key" type="button" variant="outline" as-child>
          <RouterLink :to="receiptHistory(selected.receipt_record_id || selected.source_document, selected.packaging_group_id)">{{ selected.packaging_reversed ? '原收货包装（已冲销）' : selected.packaging_group_id ? '原收货包装' : '查看原入库' }}</RouterLink>
        </Button>
        <Button v-if="selected.procurement_receipt?.source_line_id" variant="outline" as-child><RouterLink :to="purchaseLocation(selected.procurement_receipt.source_line_id)">查看来源单</RouterLink></Button>
        <Button v-if="metadataAllowed" type="button" variant="outline" :disabled="loading" @click="editingMetadata = true">{{ selected.metadata_customer_only ? '更正客户名称' : '更正缸卷号 / 客户' }}</Button>

        <Button v-if="!selected.location_verified && Number(selected.quantity) > 0" :disabled="!canBind || loading" @click="start('LOCATION_BIND', selected)">核实仓位</Button>
        <template v-else-if="canOperate">
          <Button variant="outline" :disabled="!canTransfer(selected)" @click="start('TRANSFER', selected)"><MoveHorizontal :size="16" />调仓</Button>
          <Button v-if="!restrictedOnly" :disabled="!canIssue(selected)" @click="start('ISSUE', selected, true)">办理出库</Button>
        </template>
      </template>
    </WarehouseDetailDialog>
    <FabricStockPolicyDialog v-if="policyAction && selected" :key="selected.id + policyAction" :batch-id="selected.id" :action="policyAction" @close="policyAction = undefined" @saved="policySaved" />
    <FabricReceiptMetadataDialog v-if="editingMetadata && metadataAllowed && selected" :target="{ batch_id: selected.id }" :can-direct="!!canCorrectMetadata"
      @close="editingMetadata = false" @saved="metadataSaved" />

    <Teleport to="body"><div v-if="!fabric && selected" class="stock-detail-overlay" @click.self="selected = undefined"><FocusScope as-child loop trapped><section class="stock-detail" role="dialog" aria-modal="true" aria-label="库存批次详情" @keydown.esc.prevent="selected = undefined">
      <header><div><h2>{{ selected.item_name }}</h2><p>{{ selected.item_code }}</p></div><Button variant="outline" @click="selected = undefined">关闭详情</Button></header>
      <dl><template v-if="warehouse === 'fabric' && (selected.style_no || selected.customer_name || selected.material_detail)"><div><dt>货号</dt><dd>{{ selected.style_no || '未记录' }}</dd></div><div><dt>客户名称</dt><dd>{{ selected.customer_name || '未记录' }}</dd></div><div><dt>物料明细</dt><dd>{{ selected.material_detail || '未记录' }}</dd></div></template><div><dt>当前库存</dt><dd>{{ selected.quantity }} {{ selected.unit }}</dd></div><div><dt>仓位</dt><dd>{{ selected.location_label || selected.location }}</dd></div><div><dt>缸号 / 批号</dt><dd>{{ selected.lot || '—' }}</dd></div><div><dt>卷号</dt><dd>{{ selected.roll_no || '—' }}</dd></div><div v-if="warehouse === 'semi'"><dt>加工状态</dt><dd>{{ selected.process_state }}</dd></div><div><dt>入账日期</dt><dd>{{ selected.received_on }}</dd></div><div><dt>来源单位</dt><dd>{{ selected.counterparty || '—' }}</dd></div><div><dt>送货依据</dt><dd>{{ selected.source_no || '未另填凭证' }}</dd></div><div><dt>生产 / 放产单</dt><dd>{{ selected.production_no || '—' }}</dd></div><div class="full"><dt>完整批次编号</dt><dd>{{ selected.id }}</dd></div><div class="full"><dt>来源记录编号</dt><dd>{{ selected.source_document }}</dd></div></dl>
      <footer><Button variant="outline" :disabled="!canTransfer(selected)" @click="start('TRANSFER', selected)"><MoveHorizontal :size="16" />调仓</Button><Button v-if="!restrictedOnly" :disabled="!canIssue(selected)" @click="start('ISSUE', selected)">办理出库</Button></footer>
    </section></FocusScope></div></Teleport>
  </div>
</template>

<style scoped>
.stock-packaging-link { color: var(--primary); text-decoration: underline; }
.stock-policy-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.stock-policy-history { display: grid; gap: 8px; margin: 0; padding: 0; list-style: none; }
.stock-policy-history li { display: grid; gap: 3px; border-left: 2px solid var(--primary); padding: 5px 10px; overflow-wrap: anywhere; }
.stock-policy-history a { color: var(--primary); width: fit-content; }
.stock-source-toolbar { padding: 8px var(--fabric-page-gutter, 16px); }
.stock-receipt-heading { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; padding-block: 6px; }
.stock-receipt-heading > div { display: flex; align-items: baseline; gap: 8px; }
.stock-receipt-heading h2 { font-size: 1rem; font-weight: 700; }
.stock-receipt-heading span { color: var(--muted-foreground); font-size: .8125rem; }
.stock-selection{display:flex;align-items:center;gap:12px;padding:0 24px 16px;font-size:12px;color:var(--muted-foreground)}.stock-location-notice{margin:0 24px 16px;padding:12px 14px;border:1px solid #fcd34d;border-radius:8px;background:#fffbeb;color:#92400e;font-size:13px}.stock-check{width:38px}.stock-check input{accent-color:var(--primary)}
.stock-ledger{color:var(--foreground);font-size:13px}.stock-heading{display:flex;align-items:center;justify-content:space-between;gap:16px;padding:22px 24px 18px}.stock-heading h2{font-size:18px;font-weight:650}.stock-heading p{color:var(--muted-foreground);margin-top:5px}.stock-heading-actions{display:flex;align-items:center;gap:18px}.stock-heading-actions a{display:flex;align-items:center;gap:4px;color:var(--primary);white-space:nowrap}.stock-totals{display:flex;gap:0;margin:0 24px 20px;padding:16px 0;background:var(--muted);border-radius:8px}.stock-totals>div{padding:0 24px;border-right:1px solid var(--border);min-width:140px}.stock-totals>div:last-child{border:0}.stock-totals span{display:block;color:var(--muted-foreground);font-size:12px;margin-bottom:3px}.stock-totals strong{display:inline-block;font-size:25px;font-weight:650;line-height:1.3;color:var(--primary);margin-right:16px;font-variant-numeric:tabular-nums}.stock-totals small{font-size:12px;font-weight:400;color:var(--muted-foreground);margin-left:6px}.stock-filters{display:flex;align-items:end;flex-wrap:wrap;gap:14px;padding:0 24px 20px}.stock-filters label>span{display:block;margin-bottom:6px;color:var(--muted-foreground);font-size:12px}.stock-search{flex:1;min-width:200px;max-width:540px}.stock-search>div{display:flex;align-items:center;border:1px solid var(--border);border-radius:7px;padding:0 10px;background:var(--card);gap:8px}.stock-search svg{color:var(--muted-foreground);flex-shrink:0}.stock-search input{border:0;outline:none;width:100%;padding:10px 0;background:transparent;font:inherit}.stock-search>div:focus-within{outline:2px solid var(--ring)}.stock-filters select{min-width:145px;background:var(--card);border:1px solid var(--border);border-radius:7px;padding:10px;font:inherit}.stock-checkbox{display:flex;align-items:center;gap:7px;min-height:40px;color:var(--muted-foreground)}.stock-checkbox input{accent-color:var(--primary)}.stock-table-wrap{overflow:auto}.stock-table{width:100%;border-collapse:collapse;text-align:left}.stock-table th{background:var(--muted);font-size:12px;font-weight:500;color:var(--muted-foreground);padding:12px 16px;white-space:nowrap}.stock-table td{padding:18px 16px;border-bottom:1px solid var(--border);vertical-align:middle}.stock-table th:first-child,.stock-table td:first-child{padding-left:24px}.stock-table tr:hover{background:color-mix(in srgb,var(--muted) 45%,transparent)}.stock-material{min-width:170px;max-width:320px}.stock-material strong{display:block;font-size:14px;font-weight:600;overflow-wrap:anywhere}.stock-table small{display:block;color:var(--muted-foreground);font-size:12px;margin-top:5px;overflow-wrap:anywhere}.stock-number{white-space:nowrap;text-align:right}.stock-number strong{font-size:20px;font-weight:650;font-variant-numeric:tabular-nums}.stock-unit{font-size:12px;margin-left:5px;color:var(--muted-foreground)}.stock-bin{background:var(--muted);padding:4px 9px;border-radius:4px;white-space:nowrap}.stock-table .stock-restriction{color:#b45309}.stock-action-column{width:200px}.stock-actions{white-space:nowrap}.stock-actions button+button{margin-left:6px}.stock-footer{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:16px 24px;color:var(--muted-foreground);font-size:12px}.stock-footer>div{display:flex;align-items:center;gap:12px}.stock-footnote{padding:0 24px 18px;font-size:12px;color:var(--muted-foreground)}.stock-empty{display:grid;justify-items:center;gap:8px;padding:36px;color:var(--muted-foreground)}.stock-detail-overlay{position:fixed;inset:0;z-index:90;background:#0f172a80;display:grid;place-items:center;padding:20px}.stock-detail{width:min(680px,100%);max-height:92dvh;overflow:auto;background:var(--card);border-radius:12px;color:var(--foreground)}.stock-detail header,.stock-detail footer{display:flex;align-items:center;justify-content:space-between;padding:20px 24px;gap:16px;border-bottom:1px solid var(--border)}.stock-detail header h2{font-size:18px;font-weight:650}.stock-detail header p,.stock-detail dt{font-size:12px;color:var(--muted-foreground)}.stock-detail dl{display:grid;grid-template-columns:1fr 1fr;gap:20px;padding:24px}.stock-detail dd{margin-top:4px;overflow-wrap:anywhere}.stock-detail .full{grid-column:1/-1}.stock-detail footer{justify-content:flex-end;border-top:1px solid var(--border);border-bottom:0}
@media(max-width:760px){.stock-heading{align-items:start;padding:18px;flex-wrap:wrap}.stock-heading-actions{width:100%;justify-content:space-between}.stock-totals{margin:0 16px 18px;flex-wrap:wrap;gap:12px}.stock-totals>div{min-width:0;padding:0 16px}.stock-totals strong{font-size:22px}.stock-filters{padding:0 16px 16px}.stock-search{flex-basis:100%;max-width:none}.stock-table,.stock-table tbody{display:block}.stock-table thead{display:none}.stock-table tr{display:grid;grid-template-columns:1fr 1fr;margin:0 16px 14px;border:1px solid var(--border);border-radius:8px;padding:14px;gap:12px}.stock-table td,.stock-table td:first-child{display:block;padding:0;border:0;text-align:left;min-width:0}.stock-table td::before{content:attr(data-label);display:block;font-size:11px;color:var(--muted-foreground);margin-bottom:3px}.stock-table .stock-material{grid-column:1/-1;max-width:none}.stock-check::before,.stock-material::before,.stock-actions::before{display:none!important}.stock-table .stock-actions{grid-column:1/-1;display:flex;border-top:1px solid var(--border);padding-top:12px}.stock-actions button{flex:1}.stock-footer{padding:12px 16px;flex-wrap:wrap}.stock-footnote{padding:0 16px 16px}.stock-detail dl{padding:18px;gap:16px}.stock-detail header,.stock-detail footer{padding:18px}}
</style>
<style scoped>
.fabric-stock-ledger .stock-heading{padding:20px 22px 18px;border-bottom:1px solid var(--border)}
.fabric-stock-ledger .stock-totals{margin:16px 22px;padding:14px 0;background:#f8fafc;border:1px solid var(--border)}
.fabric-stock-ledger .stock-totals strong{font-size:23px}
.fabric-stock-ledger .stock-totals > div{min-width:0}
.fabric-stock-ledger .stock-total-quantity{flex:1}
.fabric-stock-ledger .stock-total-quantity strong{display:inline-flex;align-items:baseline;gap:6px;margin-block:2px;white-space:nowrap}
.fabric-stock-ledger .stock-total-quantity small{margin-left:0}
.fabric-stock-ledger .stock-number{min-width:9ch;max-width:19ch;white-space:normal}
.fabric-stock-ledger .stock-number strong{white-space:nowrap}
.fabric-stock-ledger .stock-quantity{white-space:nowrap}
.fabric-stock-ledger .stock-unit{margin-left:0}
.fabric-stock-ledger .stock-filters{padding:14px 22px;gap:12px;align-items:center;border-top:1px solid var(--border);border-bottom:1px solid var(--border)}
.fabric-stock-ledger .stock-filters label{display:flex;align-items:center;gap:8px}
.fabric-stock-ledger .stock-filters label>span{margin:0;white-space:nowrap}
.fabric-stock-ledger .stock-filters select{min-width:108px;max-width:220px;padding:8px 10px;height:36px;font-size:12px;background:#f8fafc}
.fabric-stock-ledger .stock-filters button{height:36px;font-size:12px}
.stock-more-filters{display:flex;flex-wrap:wrap;align-items:center;gap:14px;padding:14px 22px;background:#f8fafc;border-bottom:1px solid var(--border)}
.stock-more-filters label,.stock-date-filter{display:flex;align-items:center;gap:8px;font-size:12px;color:var(--muted-foreground)}
.stock-more-filters select{min-width:115px;max-width:280px;border:1px solid var(--border);border-radius:7px;padding:8px 10px;background:white;color:var(--foreground);font-size:12px;height:36px}
.stock-more-filters small{font-size:11px;color:var(--muted-foreground)}
.fabric-stock-ledger .stock-selection{--stock-selection-control:32px;--stock-selection-padding:12px;padding:var(--stock-selection-padding) 22px;flex-wrap:wrap;min-height:calc(var(--stock-selection-control) + 2 * var(--stock-selection-padding))}
.fabric-stock-ledger .stock-selection button{height:var(--stock-selection-control)}
.stock-selection-warning{color:#b45309}
.stock-result-count{margin-left:auto}
.fabric-stock-ledger .stock-table th{background:#f8fafc}
.fabric-stock-ledger .stock-table td{padding-top:15px;padding-bottom:15px}
.stock-category{font-size:10px;margin-left:6px;padding:2px 5px;border:1px solid var(--border);border-radius:4px;background:#f8fafc}
.fabric-stock-ledger .stock-location-notice{margin:12px 22px 0}
.fabric-stock-ledger .stock-footnote{padding:12px 22px;background:#f8fafc;border-top:1px solid var(--border);font-size:11px}
@media(max-width:760px){.fabric-stock-ledger .stock-heading{padding:18px 16px}.fabric-stock-ledger .stock-totals{margin:14px 16px}.fabric-stock-ledger .stock-filters,.stock-more-filters{padding:12px 16px;gap:12px}.fabric-stock-ledger .stock-filters label{flex:1;min-width:210px;justify-content:space-between}.fabric-stock-ledger .stock-filters select{flex:1;max-width:none;min-width:0}.stock-more-filters label{width:100%;justify-content:space-between}.stock-more-filters select{flex:1;max-width:80%}.fabric-stock-ledger .stock-selection{--stock-selection-control:44px;padding-inline:16px}.stock-result-count{margin-left:0}.fabric-stock-ledger .stock-table td{padding-top:0;padding-bottom:0}}
</style>
