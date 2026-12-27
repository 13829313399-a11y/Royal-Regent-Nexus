<script setup lang="ts">
import { computed, inject, ref, shallowRef, watch, onMounted, onBeforeUnmount } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import SemiHoldNotice from './SemiHoldNotice.vue'
import SemiStockRowActions from './SemiStockRowActions.vue'
import {
  semiBatchProduct,
  semiBatchSource,
  semiBatchSearch,
  semiMatches,
  semiSearchKey,
  semiVoucher,
} from './semiPresentation'
import { Search, ArrowUpRight, MoveHorizontal, Package, ChevronDown } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import type {
  SemiStockControlKind,
  WarehouseBatch,
  WarehouseDomain,
  WarehouseDocument,
} from '@/api/warehouseOperations'
import { sumQuantities } from './operations'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import DateRangeFilter from '@/components/DateRangeFilter.vue'
import type { DateRange } from 'reka-ui'
import { downloadSemiWorkbook } from './semiTableExport'
import {
  stockLocationKey,
  stockRestricted,
  stockStateMatches,
  sortStockRows,
  type StockSort,
  type StockState,
} from './stockLedger'
const props = defineProps<{
  rows: WarehouseBatch[]
  defectRows?: WarehouseBatch[]
  warehouse: WarehouseDomain
  canOperate: boolean
  canBind?: boolean
  canControl?: boolean
  canCorrectMetadata?: boolean
  loading: boolean
  title?: string
  restrictedOnly?: boolean
  notices?: ReadonlyMap<string, WarehouseDocument>
  focusBatch?: string
  embedded?: boolean
  identity?: string
}>()
const emit = defineEmits<{
  action: [kind: 'ISSUE' | 'TRANSFER' | 'LOCATION_BIND' | 'REWORK_SEND' | SemiStockControlKind, batchId: string]
  refresh: []
  'clear-focus': []
  bulk: [ids: string[]]
}>()
const router = useRouter()
const displayQuantity = (value: string | number | null | undefined) => value
const showOperations = computed(() => props.canOperate)
const showSelection = computed(() => !props.restrictedOnly && showOperations.value)
const semiSearch = inject(semiSearchKey, undefined)
const activeSearch = computed(() => semiSearch)
const useHeaderSearch = computed(() => !!activeSearch.value)
const localSearch = ref('')
const search = computed({
  get: () => activeSearch.value?.value ?? localSearch.value,
  set: (value) => {
    if (activeSearch.value) activeSearch.value.value = value
    else localSearch.value = value
  },
})
const location = ref(''),
  page = ref(0),
  selected = ref<WarehouseBatch>()
const warehouseName = ref(''),
  unit = ref(''),
  counterparty = ref('')
const stockState = ref<StockState | 'DEFECT'>('IN_STOCK'),
  sort = ref<StockSort>('DEFAULT'),
  moreFilters = ref(false)
const compactFilters = ref(false)
const compactCount = computed(
  () =>
    advancedCount.value +
    [
      warehouseName.value,
      location.value,
      restriction.value,
      processState.value,
      stockState.value !== 'IN_STOCK',
      sort.value !== 'DEFAULT',
    ].filter(Boolean).length,
)
const restriction = ref(''),
  processState = ref('')
const allRows = computed(() => {
  if (props.restrictedOnly || !props.defectRows?.length) return props.rows
  const ids = new Set(props.rows.map((row) => row.id))
  return [...props.rows, ...props.defectRows.filter((row) => !ids.has(row.id))]
})
// Ledger totals are authoritative. Only split a total when the visible,
// unreversed issue documents explain it exactly. Repair sends have a
// separate stock counter and are never part of outbound_quantity.
const movementNames = new Map<string, string>([
  ['ISSUE', '领料'],
  ['PROCESS_SEND', '加工发出'],
  ['PACK_SEND', '发包装'],
  ['DEFECT_TO_NORMAL', '转正常'],
  ['DEFECT_SCRAP', '报废'],
])
const stockBreakdown = computed(() => {
  const issues = new Map<string, Map<string, string[]>>()
  for (const doc of props.notices?.values() || []) {
    const batchId = doc.data.batch_id
    const amount = doc.data.quantity
    if (!batchId || !movementNames.has(doc.kind) || doc.reversed || !amount || !/^\d+(?:\.\d+)?$/.test(amount)) continue
    const kinds = issues.get(batchId) || new Map<string, string[]>()
    const quantities = kinds.get(doc.kind) || []
    quantities.push(amount)
    kinds.set(doc.kind, quantities)
    issues.set(batchId, kinds)
  }
  const result = new Map<string, string[]>()
  for (const row of allRows.value) {
    const notes: string[] = []
    if (Number(row.inbound_quantity)) notes.push('入库 ' + row.inbound_quantity)
    if (row.outbound_quantity && Number(row.outbound_quantity)) {
      const kinds = issues.get(row.id)
      const parts = Array.from(movementNames, ([kind, label]) => ({
        label,
        quantity: sumQuantities(kinds?.get(kind) || []),
      })).filter((p) => p.quantity !== '0')
      if (parts.length && sumQuantities(parts.map((p) => p.quantity)) === sumQuantities([row.outbound_quantity])) {
        for (const p of parts) notes.push(p.label + ' ' + p.quantity)
      } else {
        notes.push('出库 ' + row.outbound_quantity)
      }
    }
    if (Number(row.rework_quantity)) notes.push('送修 ' + row.rework_quantity)
    if (Number(row.supplier_returned_quantity)) notes.push('退厂 ' + row.supplier_returned_quantity)
    result.set(row.id, notes)
  }
  return result
})
const isDefect = (row: WarehouseBatch) => row.batch_bucket === 'DEFECT_PENDING'
const processOptions = computed(() => options(allRows.value.map((row) => row.process_state)))
const dates = shallowRef<DateRange>({
  start: undefined,
  end: undefined,
})
const dateFrom = computed(() => dates.value.start?.toString() ?? ''),
  dateTo = computed(() => dates.value.end?.toString() ?? '')
const keyFor = stockLocationKey
const options = (values: string[]) =>
  [...new Set(values.filter(Boolean))].sort((a, b) =>
    a.localeCompare(b, 'zh-CN', {
      numeric: true,
    }),
  )
const warehouses = computed(() => options(allRows.value.map((row) => row.warehouse_name || '')))
const units = computed(() => options(allRows.value.map((row) => row.unit)))
const counterparties = computed(() => options(allRows.value.map((row) => row.counterparty)))
const locations = computed(() =>
  [
    ...new Map(
      allRows.value
        .filter((row) => !warehouseName.value || row.warehouse_name === warehouseName.value)
        .map((row) => [
          keyFor(row),
          {
            id: keyFor(row),
            label: row.location_label || row.location,
          },
        ]),
    ).values(),
  ].sort((a, b) =>
    a.label.localeCompare(b.label, 'zh-CN', {
      numeric: true,
    }),
  ),
)
const issueChecked = ref<string[]>([]),
  countChecked = ref<string[]>([]),
  countMode = ref(false),
  issueRemoved = ref(0)
const checked = computed<string[]>({
  get: () => (countMode.value ? countChecked.value : issueChecked.value),
  set: (ids) => {
    if (countMode.value) countChecked.value = ids
    else issueChecked.value = ids
  },
})
const masterPath = computed(
  () => `/modules/pmc-warehouse/semi-finished-warehouse/master?factory=huakang-c&view=locations`,
)
const inStock = computed(() => filtered.value.filter((row) => Number(row.quantity) > 0))
const materialCount = computed(
  () => new Set(inStock.value.map((row) => JSON.stringify([row.item_code, row.unit, row.process_state]))).size,
)
function semiCommon(row: WarehouseBatch) {
  if (props.focusBatch && row.id !== props.focusBatch) return false
  return (
    (!location.value || location.value === keyFor(row)) &&
    (!warehouseName.value || warehouseName.value === row.warehouse_name) &&
    (!processState.value || processState.value === row.process_state) &&
    (!unit.value || unit.value === row.unit) &&
    (!counterparty.value || counterparty.value === row.counterparty) &&
    (!dateFrom.value || row.received_on >= dateFrom.value) &&
    (!dateTo.value || row.received_on <= dateTo.value) &&
    semiMatches(semiBatchSearch(row), search.value)
  )
}
const matchingDefect = computed(() => inStock.value.filter(isDefect))
const semiTotals = computed(() => {
  const units = new Set(inStock.value.map((r) => r.unit))
  const sum = (rows: WarehouseBatch[], field: 'quantity' | 'available_quantity' = 'quantity') =>
    sumQuantities(rows.map((r) => r[field] || '0'))
  return [...units].map((unit) => {
    const normal = inStock.value.filter((r) => r.unit === unit && !isDefect(r)),
      defects = matchingDefect.value.filter((r) => r.unit === unit)
    return {
      unit,
      normal: sum(normal),
      available: sum(
        normal.filter((r) => r.location_verified && !stockRestricted(r)),
        'available_quantity',
      ),
      held: sum(normal.filter((r) => stockRestricted(r))),
      unverified: sum(normal.filter((r) => !r.location_verified && !stockRestricted(r))),
      defect: sum(defects),
      physical: sum([...normal, ...defects]),
    }
  })
})
const filtered = computed(() =>
  sortStockRows(
    allRows.value.filter((row) => {
      if (
        props.restrictedOnly &&
        (!stockRestricted(row) || (restriction.value && row.quality_status !== restriction.value))
      )
        return false
      const state = stockState.value
      if (state === 'DEFECT') return isDefect(row) && Number(row.quantity) > 0 && semiCommon(row)
      if (state === 'AVAILABLE' && (isDefect(row) || Number(row.available_quantity || 0) <= 0)) return false
      if (state === 'RESTRICTED' && isDefect(row)) return false
      return stockStateMatches(row, state) && semiCommon(row)
    }),
    sort.value,
  ),
)
const hasFilters = computed(
  () =>
    !!(
      props.focusBatch ||
      search.value ||
      location.value ||
      restriction.value ||
      processState.value ||
      warehouseName.value ||
      counterparty.value ||
      unit.value ||
      dateFrom.value ||
      dateTo.value ||
      stockState.value !== 'IN_STOCK' ||
      sort.value !== 'DEFAULT'
    ),
)
const advancedCount = computed(
  () => [unit.value, counterparty.value, dateFrom.value || dateTo.value].filter(Boolean).length,
)
watch(
  () => props.focusBatch,
  () => {
    page.value = 0
    selected.value = undefined
    issueChecked.value = []
    countChecked.value = []
  },
)
function resetFilters() {
  if (props.focusBatch) emit('clear-focus')
  search.value = ''
  location.value = ''
  warehouseName.value = ''
  unit.value = ''
  counterparty.value = ''
  restriction.value = ''
  processState.value = ''
  stockState.value = 'IN_STOCK'
  sort.value = 'DEFAULT'
  dates.value = {
    start: undefined,
    end: undefined,
  }
}
const visible = computed(() => filtered.value.slice(page.value * 30, page.value * 30 + 30))
const pages = computed(() => Math.max(1, Math.ceil(filtered.value.length / 30)))
watch(
  [search, location, processState, warehouseName, unit, counterparty, stockState, sort, dateFrom, dateTo, restriction],
  () => {
    page.value = 0
  },
)
watch(warehouseName, () => {
  if (!locations.value.some((row) => row.id === location.value)) location.value = ''
})
watch(
  () => [props.rows, props.defectRows, props.canOperate],
  () => {
    page.value = Math.min(page.value, pages.value - 1)
    selected.value = undefined
    const kept = issueChecked.value.filter(
      (id) =>
        props.canOperate &&
        props.rows.some(
          (row) =>
            row.id === id &&
            !isDefect(row) &&
            Number(row.available_quantity) > 0 &&
            stockStateMatches(row, 'AVAILABLE'),
        ),
    )
    if (kept.length !== issueChecked.value.length) issueRemoved.value = issueChecked.value.length - kept.length
    issueChecked.value = kept
  },
)
const restricted = stockRestricted
const needsLocation = (row: WarehouseBatch) => !row.location_verified && Number(row.quantity) > 0
const canIssue = (row: WarehouseBatch) =>
  props.canOperate &&
  !isDefect(row) &&
  Number(row.available_quantity) > 0 &&
  row.location_verified &&
  Number(row.quantity) > 0 &&
  !restricted(row) &&
  !props.loading
const canTransfer = (row: WarehouseBatch) =>
  !props.restrictedOnly && props.canOperate && row.location_verified && Number(row.quantity) > 0 && !props.loading
const canControlBatch = (row: WarehouseBatch) =>
  !isDefect(row) &&
  props.canControl &&
  row.location_verified &&
  Number(row.quantity) > 0 &&
  row.quality_status !== 'REJECTED'
const controlKind = (row: WarehouseBatch) =>
  row.quality_status === 'HOLD' ? ('STOCK_RELEASE' as const) : ('STOCK_HOLD' as const)
const controlLabel = (row: WarehouseBatch) => (row.quality_status === 'HOLD' ? '解除暂停' : '暂停发料')
function control(row: WarehouseBatch) {
  if (!canControlBatch(row) || props.loading) return
  selected.value = undefined
  emit('action', controlKind(row), row.id)
}
const canCount = (row: WarehouseBatch) => props.canOperate && row.location_verified && !props.loading
const selectable = computed(() => visible.value.filter((row) => (countMode.value ? canCount(row) : canIssue(row))))
const ledgerElement = ref<HTMLElement>()
let headerResize: ResizeObserver | undefined
onMounted(() => {
  const element = ledgerElement.value
  const header = element
    ?.closest('.semi-warehouse-presentation')
    ?.querySelector<HTMLElement>(':scope > .warehouse-header')
  if (!element || !header) return
  const sync = () => {
    const height = getComputedStyle(header).position === 'sticky' ? header.getBoundingClientRect().height : 0
    element.style.setProperty('--semi-stock-top', Math.ceil(height) + 'px')
  }
  sync()
  if (typeof ResizeObserver === 'undefined') return
  headerResize = new ResizeObserver(sync)
  headerResize.observe(header)
})
onBeforeUnmount(() => headerResize?.disconnect())
const inspectSelection = ref(false)
const otherSelectionCount = computed(() => (countMode.value ? issueChecked.value.length : countChecked.value.length))
const visibleIds = computed(() => new Set(visible.value.map((row) => row.id)))
const stockById = computed(() => new Map(allRows.value.map((row) => [row.id, row])))
const choiceRows = computed(() => checked.value.map((id) => ({ id, row: stockById.value.get(id) })))
const selectedBatches = computed(() => choiceRows.value.flatMap((item) => (item.row ? [item.row] : [])))
watch([() => checked.value.length, showSelection], ([length, allowed]) => {
  if (!length || !allowed) inspectSelection.value = false
})

const invalidCount = computed(() => checked.value.filter((id) => !stockById.value.get(id)?.location_verified))
function toggleCountMode() {
  countMode.value = !countMode.value
  page.value = 0
}
watch(
  () => [props.identity, props.warehouse],
  () => {
    compactFilters.value = false
    inspectSelection.value = false
    issueChecked.value = []
    countChecked.value = []
    countMode.value = false
    issueRemoved.value = 0
  },
)
function startCount() {
  if (
    !props.identity ||
    !checked.value.length ||
    selectedBatches.value.length !== checked.value.length ||
    !selectedBatches.value.every(canCount)
  )
    return
  void router.push({
    path: '/modules/pmc-warehouse/semi-finished-warehouse/inventory',
    query: {
      factory: 'huakang-c',
      view: 'stocktake',
    },
    state: {
      semiCountSelection: [...checked.value],
      semiCountOwner: props.identity || '',
    },
  })
}
const hiddenSelectionCount = computed(() => checked.value.filter((id) => !visibleIds.value.has(id)).length)
const partlySelected = computed(
  () =>
    selectable.value.some((row) => checked.value.includes(row.id)) &&
    !selectable.value.every((row) => checked.value.includes(row.id)),
)
function selectVisible(event: Event) {
  const ids = selectable.value.map((row) => row.id)
  checked.value = (event.target as HTMLInputElement).checked
    ? [...new Set([...checked.value, ...ids])]
    : checked.value.filter((id) => !ids.includes(id))
}
function start(kind: 'ISSUE' | 'TRANSFER' | 'LOCATION_BIND', row: WarehouseBatch) {
  if (
    !(kind === 'LOCATION_BIND'
      ? props.canBind && !row.location_verified && Number(row.quantity) > 0
      : kind === 'ISSUE'
        ? canIssue(row)
        : canTransfer(row))
  )
    return
  selected.value = undefined
  emit('action', kind, row.id)
}
function exportFilteredStock() {
  downloadSemiWorkbook(
    [
      '产品编码',
      '产品名称',
      '加工状态',
      '生产单号',
      '批号',
      '来源凭证',
      '来源单位',
      '仓库',
      '仓位',
      '账面数量',
      '可发数量',
      '原单位',
      '状态',
      '入账日期',
      '部位',
      '布标日期码',
      '纸单行号',
      '自动序号',
    ],
    filtered.value.map((r) => [
      r.item_code,
      r.item_name,
      r.process_state,
      r.production_no,
      r.lot,
      semiVoucher(r.source_no),
      r.counterparty,
      r.warehouse_name || '',
      r.location_label || r.location,
      {
        number: r.quantity,
      },
      {
        number: !isDefect(r) && r.location_verified && !stockRestricted(r) ? r.available_quantity || '0' : '0',
      },
      r.unit,
      isDefect(r)
        ? '待处理不良（不可发）'
        : r.quality_status === 'HOLD'
          ? '暂停出库'
          : r.quality_status === 'REJECTED'
            ? '不合格'
            : !r.location_verified
              ? '仓位待核'
              : r.quality_status === 'PENDING_INSPECTION'
                ? '待检'
                : '正常',
      r.received_on,
      r.semi_origin?.part || '',
      r.semi_origin?.label_code || '',
      r.semi_origin?.automatic ? '' : semiVoucher(r.semi_origin?.line),
      r.semi_origin?.automatic ? semiVoucher(r.semi_origin.line) : '',
    ]),
    '筛选库存',
    '半成品-筛选库存',
    {
      name: '按原单位汇总',
      headers: ['原单位', '正常在账', '可发', '受限', '仓位待核', '待处理不良', '实物合计'],
      rows: semiTotals.value.map((t) => [
        t.unit,
        {
          number: t.normal,
        },
        {
          number: t.available,
        },
        {
          number: t.held,
        },
        {
          number: t.unverified,
        },
        {
          number: t.defect,
        },
        {
          number: t.physical,
        },
      ]),
    },
  )
}
const receiptsPath = computed(
  () => `/modules/pmc-warehouse/semi-finished-warehouse/receipts?factory=huakang-c&view=history`,
)

function sendForRework() {
  if (!selected.value) return
  emit('action', 'REWORK_SEND', selected.value.id)
  selected.value = undefined
}
</script>

<template>
  <div ref="ledgerElement" class="stock-ledger semi-stock-ledger">
    <header v-if="!embedded" class="stock-heading">
      <div>
        <h2>{{ title || '库存台账' }}</h2>
        <p v-if="restrictedOnly">按 QC 或主管通知执行发料限制，调仓保留限制。</p>
        <p v-else class="stock-intro">
          按生产单、批号或仓位查货{{ showSelection ? '，选中库存可批量出库或盘点。' : '，可查看原单和批次详情。 ' }}
        </p>
      </div>
      <div class="stock-heading-actions">
        <RouterLink :to="masterPath">查看仓位 <ArrowUpRight :size="14" /></RouterLink
        ><RouterLink :to="receiptsPath">查看入库记录 <ArrowUpRight :size="14" /></RouterLink>
      </div>
    </header>
    <div v-if="focusBatch" class="stock-selection" role="status">
      <span>仅查看指定批次</span>
      <Button variant="outline" size="sm" @click="resetFilters">查看全部库存</Button>
    </div>
    <div class="stock-totals" aria-label="当前库存概况">
      <div class="stock-batch-count">
        <span>{{ hasFilters ? '筛选内' : '' }}在库批次</span><strong>{{ inStock.length }}<small>批</small></strong
        ><span>{{ materialCount }} 种产品状态</span>
      </div>
      <div class="stock-total-quantity" v-for="item in semiTotals" :key="item.unit">
        <span>{{ restrictedOnly ? '受限' : '实物' }}</span
        ><strong
          >{{ item.physical }}<small>{{ item.unit }}</small></strong
        >
        <template v-if="!restrictedOnly">
          <span
            >可发 <b>{{ item.available }}</b></span
          >
          <span v-if="Number(item.held)" class="stock-warning">受限 {{ item.held }}</span>
          <span v-if="Number(item.unverified)" class="stock-warning">仓位待核 {{ item.unverified }}</span>
          <span v-if="Number(item.defect)" class="stock-warning">不良 {{ item.defect }}</span>
        </template>
      </div>
      <RouterLink
        v-if="!restrictedOnly && matchingDefect.length"
        :to="{
          path: '/modules/pmc-warehouse/semi-finished-warehouse/exceptions',
          query: { factory: 'huakang-c', view: 'rework' },
        }"
        >不良与返修 <ArrowUpRight :size="14"
      /></RouterLink>
    </div>
    <div class="stock-filters" :class="{ 'compact-open': compactFilters }">
      <Button
        variant="outline"
        class="compact-filter-switch"
        aria-controls="stock-filter-fields stock-more-filters"
        :aria-expanded="compactFilters"
        @click="compactFilters = !compactFilters"
        >{{ compactFilters ? '收起筛选' : '筛选与排序' }}{{ compactCount ? '（' + compactCount + '）' : '' }}</Button
      >
      <div id="stock-filter-fields" class="stock-filter-fields">
        <label v-if="!useHeaderSearch" class="stock-search"
          ><span>查找产品</span>
          <div>
            <Search :size="16" /><input
              v-model="search"
              type="search"
              aria-label="查找库存产品"
              :placeholder="'产品、批号、生产单或凭证'"
            /></div
        ></label>
        <label
          ><span>仓库</span
          ><select v-model="warehouseName" aria-label="库存仓库">
            <option value="">全部仓库</option>
            <option v-for="name in warehouses" :key="name" :value="name">{{ name }}</option>
          </select></label
        >
        <label
          ><span>仓位</span
          ><select v-model="location" aria-label="库存仓位">
            <option value="">全部仓位</option>
            <option v-for="value in locations" :key="value.id" :value="value.id">{{ value.label }}</option>
          </select></label
        >
        <label v-if="restrictedOnly"
          ><span>限制类型</span
          ><select v-model="restriction" aria-label="库存限制类型">
            <option value="">全部限制</option>
            <option value="HOLD">暂停</option>
            <option value="REJECTED">不合格</option>
          </select></label
        >
        <label
          ><span>加工状态</span
          ><select v-model="processState" aria-label="库存加工状态">
            <option value="">全部工序</option>
            <option v-for="name in processOptions" :key="name">{{ name }}</option>
          </select></label
        >
        <label
          ><span>库存状态</span
          ><select v-model="stockState" aria-label="库存状态">
            <option value="IN_STOCK">有库存</option>
            <option v-if="!restrictedOnly" value="AVAILABLE">可出库</option>
            <option v-if="!restrictedOnly" value="RESTRICTED">暂停 / 受限</option>
            <option v-if="!restrictedOnly" value="DEFECT">待处理不良</option>
            <option value="UNVERIFIED">仓位待核</option>
            <option value="EMPTY">已清零</option>
            <option value="ALL">全部库存</option>
          </select></label
        >
        <label
          ><span>排序</span
          ><select v-model="sort" aria-label="库存排序">
            <option value="DEFAULT">默认顺序</option>
            <option value="ITEM">产品编码</option>
            <option value="LOCATION">仓库 / 仓位</option>
            <option value="DATE_DESC">最新入账</option>
            <option value="DATE_ASC">最早入账</option>
            <option value="QUANTITY_ASC">同单位数量升序</option>
            <option value="QUANTITY_DESC">同单位数量降序</option>
          </select></label
        >
      </div>
      <Button
        class="stock-advanced-switch"
        variant="outline"
        :aria-expanded="moreFilters"
        aria-controls="stock-more-filters"
        @click="moreFilters = !moreFilters"
        >{{ moreFilters ? '收起筛选' : '更多筛选' }}{{ advancedCount ? '（' + advancedCount + '）' : '' }}</Button
      >
      <Button class="stock-clear-filters" variant="ghost" :disabled="!hasFilters" @click="resetFilters"
        >清空筛选</Button
      >
      <div class="semi-stock-filter-actions">
        <Button variant="outline" :disabled="loading" @click="emit('refresh')">刷新</Button
        ><Button variant="outline" :disabled="loading || !filtered.length" @click="exportFilteredStock"
          >导出筛选库存</Button
        >
      </div>
    </div>
    <div
      :class="{ 'desktop-expanded': moreFilters, 'compact-expanded': compactFilters }"
      id="stock-more-filters"
      class="stock-more-filters fabric-filter-grid fabric-filter-surface"
    >
      <label
        >来源单位<select v-model="counterparty" aria-label="库存来源单位">
          <option value="">全部来源单位</option>
          <option v-for="name in counterparties" :key="name" :value="name">{{ name }}</option>
        </select></label
      >
      <label
        >原单位<select v-model="unit" aria-label="库存原单位">
          <option value="">全部单位</option>
          <option v-for="value in units" :key="value" :value="value">{{ value }}</option>
        </select></label
      >
      <div class="stock-date-filter fabric-filter-calendar">
        <span>入库日期</span><DateRangeFilter v-model="dates" label="库存入库日期范围" />
      </div>
      <small>按本批次原入库日期筛选，调仓不会重置日期。</small>
    </div>
    <div v-if="rows.some((row) => !row.location_verified && Number(row.quantity) > 0)" class="stock-location-notice">
      部分旧记录的仓位尚未核实，数量保留；请先建立仓位，再由有更正权限的人员点击“核实仓位”。
    </div>
    <div class="stock-selection" :class="{ 'with-choice': checked.length && showSelection }">
      <template v-if="checked.length && showSelection">
        <Button
          class="stock-choice-summary"
          variant="outline"
          size="sm"
          @click="inspectSelection = true"
          :aria-label="(countMode ? '盘点' : '出库') + ' · 查看已选 ' + checked.length + ' 项库存'"
        >
          <span
            >{{ countMode ? '盘点' : '出库' }} · <span class="stock-full-label">已选 </span>{{ checked.length }} 项<span
              class="stock-full-label"
              >库存</span
            ></span
          ><ChevronDown :size="14" />
        </Button>
        <span class="stock-selection-warning" v-if="hiddenSelectionCount"
          >其中 {{ hiddenSelectionCount }} 项不在当前页</span
        >
        <Button
          v-if="!countMode"
          size="sm"
          :disabled="
            loading || !canOperate || !selectedBatches.every(canIssue) || selectedBatches.length !== checked.length
          "
          @click="emit('bulk', [...checked])"
          aria-label="登记所选库存出库"
          ><span>登记<span class="stock-full-label">所选库存</span>出库</span></Button
        >
        <Button
          v-else-if="identity"
          size="sm"
          :disabled="loading || !selectedBatches.every(canCount) || !!invalidCount.length"
          @click="startCount"
          aria-label="盘点所选库存"
          ><span>盘点<span class="stock-full-label">所选</span>库存</span></Button
        >
        <Button size="sm" variant="ghost" aria-label="清空选择" @click="checked = []"
          ><span>清空<span class="stock-full-label">选择</span></span></Button
        >
        <template v-if="countMode && invalidCount.length">
          <span role="alert">{{ invalidCount.length }} 项已失效，请核对后明确移除。</span>
          <Button size="sm" variant="outline" @click="checked = checked.filter((id) => !invalidCount.includes(id))"
            >移除失效选中</Button
          >
        </template>
      </template>
      <Button
        v-if="identity && showSelection"
        class="stock-change-mode"
        variant="outline"
        size="sm"
        @click="toggleCountMode"
        :aria-label="countMode ? '切回出库选批' : '切换盘点选批'"
        ><span>{{ countMode ? '切回出库' : '切换盘点' }}<span class="stock-full-label">选批</span></span></Button
      >
      <span v-if="issueRemoved && !countMode && showSelection" role="status"
        >刷新后 {{ issueRemoved }} 项不再可出库，已移出选择。</span
      >
      <span
        v-if="!checked.length || !showSelection"
        class="stock-selection-note"
        :class="{ 'read-only-note': !canOperate }"
        >{{
          restrictedOnly
            ? '受限批次不可出库。在台账调仓后仍保留原限制。'
            : !canOperate
              ? '当前为只读查看，可打开详情追溯批次。'
              : countMode
                ? '勾选正式仓位的可盘批次，盘点不会办理出库。'
                : '勾选可发批次可批量出库。受限和不良批次可切换到盘点选批。'
        }}</span
      >
      <span v-if="otherSelectionCount && showSelection" class="stock-other-count"
        >{{ countMode ? '出库' : '盘点' }}另选 {{ otherSelectionCount }} 项</span
      >
      <span v-if="!checked.length" class="stock-result-count"
        >{{ hasFilters ? '筛选结果' : '当前列表' }} {{ filtered.length }} 批</span
      >
    </div>
    <WarehouseDetailDialog
      v-if="inspectSelection && showSelection && checked.length"
      :title="(countMode ? '盘点' : '出库') + '已选库存 · ' + checked.length + ' 项'"
      :icon="Package"
      close-label="关闭已选库存"
      @close="inspectSelection = false"
    >
      <div class="stock-choice-overview">
        <p>{{ countMode ? '这里只核对盘点范围，出库选择单独保留。' : '核对批次和仓位，实际发料数量在下一步填写。' }}</p>
        <Button
          v-if="hiddenSelectionCount"
          size="sm"
          variant="outline"
          @click="checked = checked.filter((id) => visibleIds.has(id))"
          >仅保留当前页选择</Button
        >
      </div>
      <ul class="stock-choice-list" aria-label="已选库存清单">
        <li v-for="{ id, row } in choiceRows" :key="id">
          <div v-if="row">
            <strong>{{ semiBatchProduct(row) }} · {{ row.item_code }} </strong>
            <span
              >{{ row.location_label || [row.warehouse_name, row.location].filter(Boolean).join('／') }} ·
              {{ countMode ? '账面' : '可发' }} {{ countMode ? row.quantity : row.available_quantity }}
              {{ row.unit }}</span
            >
            <span>{{
              [semiBatchSource(row), row.lot && '批号 ' + row.lot, row.production_no].filter(Boolean).join(' · ')
            }}</span>
            <small v-if="!row.location_verified" class="stock-selection-warning">仓位未核实</small>
            <small v-else-if="!visibleIds.has(id)" class="stock-selection-warning">不在当前页</small>
          </div>
          <strong v-else>批次已失效</strong>
          <Button size="sm" variant="outline" @click="checked = checked.filter((value) => value !== id)"
            >移出选择</Button
          >
        </li>
      </ul>
      <template #actions>
        <Button
          v-if="identity && !countMode"
          variant="outline"
          :disabled="loading || !selectedBatches.every(canCount) || !!invalidCount.length"
          @click="startCount"
          >用这批库存新建盘点</Button
        >
        <Button @click="inspectSelection = false">继续选批</Button>
      </template>
    </WarehouseDetailDialog>
    <div class="stock-table-wrap">
      <table class="stock-table" aria-label="库存物料与仓位">
        <thead>
          <tr>
            <th v-if="showSelection" class="stock-check">
              <input
                type="checkbox"
                :aria-label="countMode ? '选择当前页可盘点库存' : '选择当前页可出库库存'"
                :checked="!!selectable.length && selectable.every((row) => checked.includes(row.id))"
                :indeterminate="partlySelected"
                :disabled="!selectable.length"
                @change="selectVisible"
              />
            </th>
            <th>产品名称 / 编码</th>
            <th>加工状态</th>
            <th class="stock-number">当前库存</th>
            <th>仓位</th>
            <th>批号</th>
            <th>{{ restrictedOnly ? '限制依据' : '入账日期 / 送货依据' }}</th>
            <th class="stock-action-column">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in visible" :key="row.id">
            <td v-if="showSelection" class="stock-check">
              <input
                v-model="checked"
                type="checkbox"
                :value="row.id"
                :disabled="countMode ? !canCount(row) : !canIssue(row)"
                :aria-label="`选择库存 ${semiBatchProduct(row)} ${row.item_code} ${row.location_label || row.location} ${row.lot || row.received_on} ${semiBatchSource(row)}`"
              />
            </td>
            <td :data-label="'产品'" class="stock-material">
              <strong>{{ semiBatchProduct(row) }}</strong
              ><small
                >{{ row.item_code }} <span> · {{ row.production_no || '生产单归属未明' }}</span></small
              >
            </td>
            <td data-label="加工状态">
              {{ row.process_state || '—'
              }}<small v-if="isDefect(row)" class="stock-restriction">待处理不良 · 不可发</small
              ><small v-else-if="restricted(row)" class="stock-restriction">{{
                row.quality_status === 'HOLD' ? '暂停出库' : '不合格，暂不可出库'
              }}</small
              ><small v-else-if="row.quality_status === 'PENDING_INSPECTION'">待检</small>
            </td>
            <td data-label="当前库存" class="stock-number">
              <strong>{{ displayQuantity(row.quantity) }}</strong
              ><span class="stock-unit">{{ row.unit }}</span
              ><small v-if="Number(row.opening_quantity)">期初 {{ displayQuantity(row.opening_quantity) }}</small
              ><small v-if="row.adjustment_quantity && Number(row.adjustment_quantity)"
                >盘点调整 {{ displayQuantity(row.adjustment_quantity) }}</small
              ><small v-if="stockBreakdown.get(row.id)?.length" class="stock-movements"
                ><span v-for="part in stockBreakdown.get(row.id)" :key="part">{{ part }}</span></small
              ><small v-if="row.transfer_quantity && Number(row.transfer_quantity)"
                >调仓净额 {{ displayQuantity(row.transfer_quantity) }}</small
              >
            </td>
            <td data-label="仓位">
              <span class="stock-bin">{{ row.location_label || row.location || '未填仓位' }}</span
              ><small v-if="!row.location_verified" class="stock-restriction">仓位待核实</small
              ><small v-else-if="row.location_status !== 'ACTIVE'">仓位已停用 · 可出不可入</small>
            </td>
            <td :data-label="restrictedOnly ? '批号 / 凭证' : '批号'">
              <span>{{ row.lot || '—' }}</span
              ><small v-if="restrictedOnly">{{ semiBatchSource(row) }}</small>
            </td>
            <td v-if="restrictedOnly" data-label="限制依据">
              <SemiHoldNotice :batch="row" :notices="notices" compact />
            </td>
            <td v-else :data-label="'入账日期 / 送货依据'">
              <span>{{ row.received_on || '日期未记录' }}</span
              ><small>{{ semiBatchSource(row) || '凭证见详情' }}</small>
            </td>
            <td class="stock-actions">
              <Button v-if="countMode" size="sm" variant="outline" @click="selected = row">详情</Button>
              <SemiStockRowActions
                v-else
                :row="row"
                :restricted="!!restrictedOnly"
                :operate="canOperate"
                :bind="!!canBind"
                :control="!!canControlBatch(row)"
                :issue="!!canIssue(row)"
                :transfer="!!canTransfer(row)"
                :busy="loading"
                @detail="selected = row"
                @action="(kind) => emit('action', kind, row.id)"
              />
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-if="!filtered.length" class="stock-empty" role="status">
      <Package :size="28" /><strong>{{
        allRows.length ? '没有符合筛选条件的库存' : restrictedOnly ? '暂无受限库存' : '还没有实际入库记录'
      }}</strong>
      <p>
        {{
          allRows.length
            ? '可清空筛选，或在库存状态中选择“全部库存”。'
            : restrictedOnly
              ? '当前没有历史暂停或不合格批次。'
              : '实际收货保存后，产品和仓位会显示在这里。'
        }}
      </p>
    </div>
    <footer class="stock-footer">
      <span
        >共 {{ filtered.length }} 个批次<span v-if="filtered.length">
          · 显示 {{ page * 30 + 1 }}–{{ Math.min((page + 1) * 30, filtered.length) }}</span
        ></span
      >
      <div>
        <Button size="sm" variant="outline" :disabled="page === 0" @click="page--">上一页</Button
        ><span>{{ page + 1 }} / {{ pages }}</span
        ><Button size="sm" variant="outline" :disabled="page + 1 >= pages" @click="page++">下一页</Button>
      </div>
    </footer>
    <p v-if="!restrictedOnly" class="stock-footnote">
      库存按实际收发、调仓、更正、期初库存及盘点差异汇总。待检批次尚未判定合格，暂停发料按 QC 或主管通知解除。
    </p>
    <WarehouseDetailDialog
      v-if="selected"
      title="库存批次详情"
      :icon="Package"
      :wide="true"
      close-label="关闭库存批次详情"
      @close="selected = undefined"
    >
      <template #status>
        <span v-if="isDefect(selected)" class="fabric-detail-badge" data-tone="warning">待处理不良 · 不可发</span>
        <span v-else-if="restricted(selected)" class="fabric-detail-badge" data-tone="warning">{{
          selected.quality_status === 'HOLD' ? '暂停发料' : '不合格'
        }}</span>
        <span
          v-else-if="!selected.location_verified && Number(selected.quantity) > 0"
          class="fabric-detail-badge"
          data-tone="warning"
          >仓位待核实</span
        >
        <span v-else-if="Number(selected.quantity) === 0" class="fabric-detail-badge">库存已清零</span>
      </template>
      <section class="fabric-detail-overview" aria-label="批次概览">
        <div class="fabric-detail-identity">
          <h3>{{ semiBatchProduct(selected) }}</h3>
          <p>{{ [selected.process_state, selected.item_code].filter(Boolean).join(' · ') }}</p>
        </div>
        <dl class="fabric-detail-metrics">
          <div>
            <dt>当前库存</dt>
            <dd>
              <strong>{{ displayQuantity(selected.quantity) }}</strong> <small>{{ selected.unit }}</small>
            </dd>
          </div>
          <div v-if="!isDefect(selected)">
            <dt>当前可发</dt>
            <dd>{{ selected.available_quantity ?? '0' }} {{ selected.unit }}</dd>
          </div>
          <div>
            <dt>仓位</dt>
            <dd>{{ selected.location_label || selected.location || '未记录' }}</dd>
          </div>
        </dl>
      </section>
      <SemiHoldNotice v-if="restricted(selected)" :batch="selected" :notices="notices" />
      <section class="fabric-detail-section">
        <h3>批次与来源</h3>
        <dl class="fabric-detail-fields">
          <div>
            <dt>期初库存</dt>
            <dd>{{ selected.opening_quantity || '0' }} {{ selected.unit }}</dd>
          </div>
          <div v-if="stockBreakdown.get(selected.id)?.length">
            <dt>累计收发（{{ selected.unit }}）</dt>
            <dd>{{ stockBreakdown.get(selected.id)?.join(' · ') }}</dd>
          </div>
          <div v-if="Number(selected.adjustment_quantity)">
            <dt>盘点调整</dt>
            <dd>{{ selected.adjustment_quantity }} {{ selected.unit }}</dd>
          </div>
          <div v-if="Number(selected.transfer_quantity)">
            <dt>调仓净额</dt>
            <dd>{{ selected.transfer_quantity }} {{ selected.unit }}</dd>
          </div>
          <div>
            <dt>批号</dt>
            <dd>{{ selected.lot || '未记录' }}</dd>
          </div>

          <div>
            <dt>入账日期</dt>
            <dd>{{ selected.received_on || '未记录' }}</dd>
          </div>
          <div v-if="selected.counterparty">
            <dt>来源单位</dt>
            <dd>{{ selected.counterparty }}</dd>
          </div>
          <div v-if="semiVoucher(selected.source_no)">
            <dt>来源凭证</dt>
            <dd>{{ semiBatchSource(selected) }}</dd>
          </div>
          <div v-if="selected.semi_origin?.label_code">
            <dt>布标日期码</dt>
            <dd>{{ selected.semi_origin.label_code }}</dd>
          </div>

          <div v-if="selected.production_no">
            <dt>生产 / 放产单号</dt>
            <dd>{{ selected.production_no }}</dd>
          </div>
          <div v-if="selected.style_no">
            <dt>货号</dt>
            <dd>{{ selected.style_no }}</dd>
          </div>
          <div v-if="selected.customer_name">
            <dt>客户名称</dt>
            <dd>{{ selected.customer_name }}</dd>
          </div>
          <div v-if="selected.material_detail" class="wide">
            <dt>物料明细</dt>
            <dd>{{ selected.material_detail }}</dd>
          </div>
        </dl>
      </section>
      <div v-if="selected.source_document" class="fabric-detail-section">
        <p>{{ selected.release_id ? '已有放产关联' : '未关联电子放产明细' }}</p>
        <RouterLink
          :to="{
            path: '/modules/pmc-warehouse/semi-finished-warehouse/inventory',
            query: { factory: 'huakang-c', view: 'movements', record: selected.source_document },
          }"
          @click="selected = undefined"
          >查看原入账／收发凭证 ↗</RouterLink
        >
      </div>
      <template
        v-if="!countMode && (needsLocation(selected) ? canBind : canOperate || canControlBatch(selected))"
        #actions
      >
        <Button v-if="needsLocation(selected)" :disabled="!canBind || loading" @click="start('LOCATION_BIND', selected)"
          >核实仓位</Button
        >
        <template v-else>
          <Button
            v-if="canOperate && !restrictedOnly"
            variant="outline"
            :disabled="!canTransfer(selected)"
            @click="start('TRANSFER', selected)"
            ><MoveHorizontal :size="16" />调仓</Button
          >
          <Button
            v-if="canControlBatch(selected)"
            :variant="controlKind(selected) === 'STOCK_RELEASE' ? 'destructive' : 'outline'"
            :disabled="loading"
            :data-semi-focus="`${controlKind(selected)}:${selected.id}`"
            @click="control(selected)"
            >{{ controlLabel(selected) }}</Button
          >
          <Button
            v-if="canOperate && selected.location_verified && Number(selected.rework_available_quantity) > 0"
            variant="outline"
            :disabled="loading"
            @click="sendForRework"
            >送修</Button
          >
          <Button
            v-if="canOperate && !restrictedOnly && !countMode"
            :disabled="!canIssue(selected)"
            @click="start('ISSUE', selected)"
            >办理出库</Button
          >
        </template>
      </template>
    </WarehouseDetailDialog>
  </div>
</template>

<style scoped>
.stock-selection {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 20px;
  font-size: 12px;
  color: var(--muted-foreground);
}
.semi-stock-ledger .stock-selection.with-choice {
  position: sticky;
  top: var(--semi-stock-top, 0px);
  z-index: 5;
  background: var(--card);
  gap: 6px 10px;
  padding: 8px var(--semi-gutter, 20px);
  border-block: 1px solid var(--border);
  box-shadow: 0 2px 5px rgb(0 0 0 / 6%);
}
.stock-choice-summary {
  color: var(--primary);
  font-weight: 600;
}
.with-choice .stock-change-mode {
  margin-left: auto;
}
.stock-choice-overview,
.stock-choice-list li {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding-block: 12px;
  border-bottom: 1px solid var(--border);
  font-size: 13px;
}
.stock-choice-overview,
.stock-choice-list li div {
  color: var(--muted-foreground);
}
.stock-choice-list li div {
  display: grid;
  gap: 4px;
  min-width: 0;
  overflow-wrap: anywhere;
}
.stock-choice-list li strong {
  color: var(--foreground);
}
.stock-choice-list li button {
  flex-shrink: 0;
}
.semi-stock-ledger .stock-check input {
  scroll-margin-block: calc(102px + var(--semi-stock-top, 0px)) 50px;
}
@media (max-width: 760px) {
  .semi-stock-ledger .stock-selection.with-choice {
    gap: 4px;
    padding: 6px 10px;
  }
  .with-choice .stock-full-label {
    display: none;
  }
  .with-choice button {
    padding-inline: 7px;
    font-size: 12px;
    min-height: 34px;
  }
  .with-choice .stock-change-mode {
    margin-left: 0;
  }
  .with-choice .stock-selection-warning {
    order: 1;
  }
  .stock-choice-overview {
    flex-wrap: wrap;
  }
}
.stock-location-notice {
  margin: 10px 20px 0;
  padding: 12px 14px;
  border: 1px solid #fcd34d;
  border-radius: 8px;
  background: #fffbeb;
  color: #92400e;
  font-size: 13px;
}
.stock-check {
  width: 38px;
}
.stock-check input {
  accent-color: var(--primary);
}
.stock-ledger {
  color: var(--foreground);
  font-size: 13px;
}
.stock-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 12px 20px;
}
.stock-heading h2 {
  font-size: 18px;
  font-weight: 650;
}
.stock-heading p {
  color: var(--muted-foreground);
  margin-top: 5px;
}
.stock-heading-actions {
  display: flex;
  align-items: center;
  gap: 18px;
}
.stock-heading-actions a {
  display: flex;
  align-items: center;
  gap: 4px;
  color: var(--primary);
  white-space: nowrap;
}
.stock-heading > div:first-child {
  display: flex;
  align-items: baseline;
  gap: 2px 16px;
  flex-wrap: wrap;
}
.stock-heading > div p {
  margin-top: 0;
}
.stock-heading .stock-heading-actions {
  gap: 16px;
}
.stock-totals {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  padding: 10px 20px;
  gap: 6px 0;
  border-block: 1px solid var(--border);
  font-size: 12px;
  color: var(--muted-foreground);
  font-variant-numeric: tabular-nums;
}
.stock-totals > div {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 0 10px;
  padding-right: 18px;
}
.stock-totals > div + div {
  border-left: 1px solid var(--border);
  padding-left: 18px;
}
.stock-totals span,
.stock-totals strong {
  white-space: nowrap;
}
.stock-totals strong {
  font-size: 20px;
  font-weight: 650;
  line-height: 1.35;
  color: var(--primary);
}
.stock-totals b {
  font-size: 14px;
  color: var(--foreground);
}
.stock-totals small {
  font-size: 12px;
  font-weight: 400;
  color: var(--muted-foreground);
  margin-left: 5px;
}
.stock-totals a {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  margin-left: auto;
  color: var(--primary);
  font-size: 13px;
}
.stock-warning {
  color: #92400e;
}
.stock-filters {
  display: flex;
  align-items: end;
  flex-wrap: wrap;
  gap: 8px;
  padding: 12px 20px;
  background: color-mix(in srgb, var(--muted) 42%, var(--card));
  border-bottom: 1px solid var(--border);
}
.stock-filters label > span {
  display: block;
  margin-bottom: 6px;
  color: var(--muted-foreground);
  font-size: 12px;
}
.stock-search {
  flex: 1;
  min-width: 200px;
  max-width: 540px;
}
.stock-search > div {
  display: flex;
  align-items: center;
  border: 1px solid var(--border);
  border-radius: 7px;
  padding: 0 10px;
  background: var(--card);
  gap: 8px;
}
.stock-search svg {
  color: var(--muted-foreground);
  flex-shrink: 0;
}
.stock-search input {
  border: 0;
  outline: none;
  width: 100%;
  padding: 10px 0;
  background: transparent;
  font: inherit;
}
.stock-search > div:focus-within {
  outline: 2px solid var(--ring);
}
.stock-filters select {
  min-width: 145px;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 7px;
  padding: 10px;
  font: inherit;
}
.stock-checkbox {
  display: flex;
  align-items: center;
  gap: 7px;
  min-height: 40px;
  color: var(--muted-foreground);
}
.stock-checkbox input {
  accent-color: var(--primary);
}
.stock-table-wrap {
  overflow: auto;
}
.stock-table {
  width: 100%;
  border-collapse: collapse;
  text-align: left;
}
.stock-table th {
  background: color-mix(in srgb, var(--muted) 42%, var(--card));
  border-block: 1px solid var(--border);
  font-size: 12px;
  font-weight: 500;
  color: var(--muted-foreground);
  padding: 12px 16px;
  white-space: nowrap;
}
.stock-table td {
  padding: 18px 16px;
  border-bottom: 1px solid var(--border);
  vertical-align: middle;
}
.stock-table th:first-child,
.stock-table td:first-child {
  padding-left: 24px;
}
.stock-table tr:hover {
  background: color-mix(in srgb, var(--muted) 45%, transparent);
}
.stock-material {
  min-width: 170px;
  max-width: 320px;
}
.stock-material strong {
  display: block;
  font-size: 14px;
  font-weight: 600;
  overflow-wrap: anywhere;
}
.stock-table small {
  display: block;
  color: var(--muted-foreground);
  font-size: 12px;
  margin-top: 5px;
  overflow-wrap: anywhere;
}
.stock-number {
  white-space: nowrap;
  text-align: right;
}
.stock-table .stock-movements {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 0 0.65em;
}
.stock-movements span {
  white-space: nowrap;
}
.stock-number strong {
  font-size: 20px;
  font-weight: 650;
  font-variant-numeric: tabular-nums;
}
.stock-unit {
  font-size: 12px;
  margin-left: 5px;
  color: var(--muted-foreground);
}
.stock-bin {
  background: var(--muted);
  padding: 4px 9px;
  border-radius: 4px;
  white-space: nowrap;
}
.stock-table .stock-restriction {
  color: #b45309;
}
.stock-action-column {
  width: 200px;
}
.stock-actions {
  white-space: nowrap;
}
.stock-actions button + button {
  margin-left: 6px;
}
.stock-footer {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  padding: 16px 24px;
  color: var(--muted-foreground);
  font-size: 12px;
}
.stock-footer > div {
  display: flex;
  align-items: center;
  gap: 12px;
}
.stock-footnote {
  padding: 0 24px 18px;
  font-size: 12px;
  color: var(--muted-foreground);
}
.stock-empty {
  display: grid;
  justify-items: center;
  gap: 8px;
  padding: 36px;
  color: var(--muted-foreground);
}
@media (max-width: 760px) {
  .stock-heading {
    align-items: start;
    padding: 18px;
    flex-wrap: wrap;
  }
  .stock-heading-actions {
    width: 100%;
    justify-content: space-between;
  }
  .stock-totals {
    padding: 10px 16px;
    gap: 4px 0;
  }
  .stock-totals > div,
  .stock-totals > div + div {
    width: 100%;
    border: none;
    padding: 0;
    gap: 2px 8px;
  }
  .stock-totals strong {
    font-size: 17px;
  }
  .stock-filters {
    padding: 12px 16px;
  }
  .stock-selection {
    padding-inline: 16px;
  }
  .stock-search {
    flex-basis: 100%;
    max-width: none;
  }
  .stock-table,
  .stock-table tbody {
    display: block;
  }
  .stock-table thead {
    display: none;
  }
  .stock-table tr {
    display: grid;
    grid-template-columns: 1fr 1fr;
    margin: 0 16px 14px;
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 14px;
    gap: 12px;
  }
  .stock-table td,
  .stock-table td:first-child {
    display: block;
    padding: 0;
    border: 0;
    text-align: left;
    min-width: 0;
  }
  .stock-table td::before {
    content: attr(data-label);
    display: block;
    font-size: 11px;
    color: var(--muted-foreground);
    margin-bottom: 3px;
  }
  .stock-table .stock-material {
    grid-column: 1/-1;
    max-width: none;
  }
  .stock-check::before,
  .stock-material::before,
  .stock-actions::before {
    display: none !important;
  }
  .stock-table .stock-actions {
    grid-column: 1/-1;
    display: flex;
    border-top: 1px solid var(--border);
    padding-top: 12px;
  }
  .stock-actions button {
    flex: 1;
  }
  .stock-footer {
    padding: 12px 16px;
    flex-wrap: wrap;
  }
  .stock-footnote {
    padding: 0 16px 16px;
  }
}
@media (max-width: 760px) {
  .semi-stock-ledger .stock-table .stock-actions {
    flex-wrap: wrap;
    gap: 0.375rem;
  }
  .semi-stock-ledger .stock-actions button + button {
    margin-left: 0;
  }
}
.stock-more-filters {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 14px;
  padding: 12px 24px;
  background: #f8fafc;
  border-bottom: 1px solid var(--border);
}
.stock-more-filters label,
.stock-date-filter {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: var(--muted-foreground);
}
.stock-more-filters select {
  min-width: 115px;
  max-width: 280px;
  border: 1px solid var(--border);
  border-radius: 7px;
  padding: 8px 10px;
  background: white;
  color: var(--foreground);
  font-size: 13px;
  height: 36px;
}
.stock-more-filters small {
  font-size: 12px;
  color: var(--muted-foreground);
}
.stock-selection-warning {
  color: #b45309;
}
.stock-result-count {
  margin-left: auto;
}
.stock-category {
  font-size: 12px;
  margin-left: 6px;
  padding: 1px 6px;
  border: 1px solid var(--border);
  border-radius: 4px;
  background: #f8fafc;
}
@media (max-width: 760px) {
  .stock-more-filters {
    padding: 12px 16px;
    gap: 12px;
  }
  .stock-more-filters label {
    width: 100%;
    justify-content: space-between;
  }
  .stock-more-filters select {
    flex: 1;
    max-width: 80%;
  }
  .stock-result-count {
    margin-left: 0;
  }
}
.semi-stock-ledger .stock-filters select {
  min-width: 110px;
  max-width: 180px;
  padding: 8px;
}
.semi-stock-filter-actions {
  margin-left: auto;
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.semi-stock-ledger .stock-selection {
  flex-wrap: wrap;
  padding-bottom: 12px;
}
.semi-stock-ledger .stock-table td {
  padding-top: 10px;
  padding-bottom: 10px;
}
.semi-stock-ledger .stock-result-count {
  margin-left: auto;
}
@media (max-width: 760px) {
  .semi-stock-ledger .stock-filters label {
    min-width: 0;
    flex: 1 1 135px;
  }
  .semi-stock-ledger .stock-filters select {
    min-width: 0;
    max-width: 100%;
    width: 100%;
  }
  .semi-stock-filter-actions {
    margin-left: 0;
  }
  .semi-stock-ledger .stock-table td {
    padding-top: 0;
    padding-bottom: 0;
  }
}

.stock-filter-fields {
  display: contents;
}
.compact-filter-switch {
  display: none;
}
@media (min-width: 761px) {
  .stock-more-filters:not(.desktop-expanded) {
    display: none;
  }
}
@media (max-width: 760px) {
  .semi-stock-ledger .stock-heading {
    padding: 10px var(--semi-gutter);
    gap: 6px 10px;
    align-items: center;
  }
  .semi-stock-ledger .stock-heading .stock-heading-actions {
    width: auto;
    gap: 10px;
    flex-wrap: wrap;
  }
  .semi-stock-ledger .stock-intro,
  .semi-stock-ledger .stock-selection-note:not(.read-only-note) {
    display: none;
  }
  .semi-stock-ledger .stock-totals {
    padding: 8px var(--semi-gutter);
    gap: 3px;
  }
  .semi-stock-ledger .stock-totals > div {
    width: auto;
    border: 0;
    padding: 0;
    gap: 3px 6px;
  }
  .semi-stock-ledger .stock-totals > .stock-total-quantity {
    flex: 1 1 140px;
  }
  .semi-stock-ledger .stock-totals > .stock-batch-count {
    order: -2;
    flex: 1 1 auto;
  }
  .semi-stock-ledger .stock-totals > a {
    order: -1;
  }
  .semi-stock-ledger .stock-total-quantity:has(.stock-warning) {
    flex-basis: 100%;
  }
  .semi-stock-ledger .stock-selection {
    padding: 8px var(--semi-gutter);
    gap: 6px;
  }
  .semi-stock-ledger .stock-table tr {
    position: relative;
    margin: 0 10px 12px;
    padding: 12px;
    gap: 9px;
  }
  .semi-stock-ledger .stock-table .stock-check {
    position: absolute;
    top: 5px;
    left: 6px;
    display: grid;
    place-items: center;
    width: 32px;
    height: 34px;
  }
  .semi-stock-ledger .stock-check + .stock-material {
    padding-left: 32px;
  }
  .semi-stock-ledger .stock-table td {
    overflow-wrap: anywhere;
  }
  .semi-stock-ledger .stock-table td.stock-actions {
    padding-top: 10px;
  }
  .stock-filter-fields,
  .semi-stock-ledger .stock-advanced-switch,
  .stock-more-filters:not(.compact-expanded),
  .stock-clear-filters:disabled {
    display: none;
  }
  .semi-stock-ledger .compact-filter-switch {
    display: inline-flex;
  }
  .semi-stock-ledger .stock-filters {
    gap: 6px;
    padding: 8px var(--semi-gutter);
    align-items: center;
  }
  .semi-stock-ledger .stock-filters.compact-open .stock-filter-fields {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    order: 3;
    flex: 1 0 100%;
    min-width: 0;
    gap: 8px;
  }
  .semi-stock-ledger .stock-filters .stock-filter-fields .stock-search {
    grid-column: 1/-1;
  }
  .semi-stock-ledger .stock-filters button {
    padding-inline: 9px;
  }
  .semi-stock-ledger .semi-stock-filter-actions {
    margin-left: auto;
    gap: 4px;
  }
  .semi-stock-ledger .stock-more-filters.compact-expanded {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 8px;
    min-width: 0;
    padding: 8px var(--semi-gutter);
  }
  .semi-stock-ledger .stock-more-filters.compact-expanded label {
    min-width: 0;
    display: grid;
    gap: 5px;
    justify-content: stretch;
  }
  .semi-stock-ledger .stock-more-filters.compact-expanded select {
    width: 100%;
    min-width: 0;
    max-width: 100%;
  }
  .semi-stock-ledger .stock-more-filters.compact-expanded .stock-date-filter {
    flex-wrap: wrap;
  }
  .semi-stock-ledger .stock-more-filters.compact-expanded .stock-date-filter button {
    padding-inline: 8px;
    min-width: 0;
    max-width: 100%;
  }
  .semi-stock-ledger .stock-more-filters.compact-expanded :is(.stock-date-filter, small) {
    grid-column: 1/-1;
  }
}
</style>
