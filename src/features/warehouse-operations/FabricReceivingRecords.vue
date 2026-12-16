<script setup lang="ts">
import { vFabricStickyTable } from './fabricStickyTable'
import FabricClearFilters from './FabricClearFilters.vue'
import { computed, inject, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { ArrowUpRight, ClipboardList, RefreshCw, Search, X } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import DateRangeFilter from '@/components/DateRangeFilter.vue'
import type { DateRange } from 'reka-ui'
import { purchaseSearchKey } from './purchaseSearch'
import { getApiErrorMessage } from '@/lib/http'
import { useAuthStore } from '@/stores/auth'
import { fabricReceivingApi as api, materialCategoryLabels, type FabricReceipt, type FabricStockBatch, type ReceiptFilters } from '@/api/fabricReceiving'
import FabricReceiptDetail from './FabricReceiptDetail.vue'
import FabricReceiptReversalDialog from './FabricReceiptReversalDialog.vue'
import FabricReceiptPurchaseDialog from './FabricReceiptPurchaseDialog.vue'
import { fabricQuantity, fabricReference } from './fabricDisplay'
import { sourceLabel, usageLabel } from './fabricSourceLabels'
import { purchaseLocation, purchaseLocationId } from './fabricReceiptLinks'

const props = defineProps<{ mode: 'receipts' | 'stock' | 'movements' }>()
const auth = useAuthStore()
const operationsIncluded = ref<boolean>()
const originLabel = (record: FabricReceipt) => record.receipt_origin === 'SUBCONTRACT' ? '委外回仓' : record.receipt_origin === 'HANDOVER' ? '送货单 / 扫码入库' : '手动入库'
const route = useRoute(), router = useRouter()
const locatedPurchase = computed(() => props.mode === 'receipts' ? purchaseLocationId(route.query.purchase_id) : '')
const linkedReceipt = computed(() => props.mode === 'receipts' ? purchaseLocationId(route.query.receipt) : '')
const linkedPackagingGroup = computed(() => linkedReceipt.value ? purchaseLocationId(route.query.packaging_group) : '')
const headerSearch = inject(purchaseSearchKey, undefined)
const search = headerSearch?.search ?? ref(''), appliedSearch = ref(''), offset = ref(0), total = ref<number>(), busy = ref(false), error = ref('')
const defaultFilters = (): ReceiptFilters => ({ channel: '', supplier: '', category: '', state: '', receipt_from: '', receipt_to: '', sort: 'RECEIPT_DESC' })
const filters = ref(defaultFilters()), suppliers = ref<string[]>([])
const purchaseStatus = ref<'' | 'PENDING'>('')
const linkedPending = computed(() => props.mode === 'receipts' && !locatedPurchase.value && !linkedReceipt.value
  && route.query.purchase_status === 'PENDING')
const calendarRange = shallowRef<DateRange>({ start: undefined, end: undefined })
const dates = computed({ get: () => calendarRange.value, set: (range: DateRange) => {
  calendarRange.value = range; filters.value.receipt_from = range.start?.toString() ?? ''; filters.value.receipt_to = range.end?.toString() ?? ''; query()
} })
const hasFilters = computed(() => !!(locatedPurchase.value || linkedReceipt.value || appliedSearch.value || purchaseStatus.value || filters.value.channel || filters.value.supplier || filters.value.category || filters.value.state || filters.value.receipt_from || filters.value.receipt_to))
const canReset = computed(() => hasFilters.value || !!search.value || filters.value.sort !== 'RECEIPT_DESC')
const receipts = ref<FabricReceipt[]>([]), stock = ref<FabricStockBatch[]>([]), selected = ref<FabricReceipt>()
const canReverse = ref(false), canRequestReverse = ref(false), reversing = ref<FabricReceipt>(), notice = ref('')
function canReverseReceipt(record: FabricReceipt) {
  return (canReverse.value || canRequestReverse.value) && !record.subcontract_order_id && record.stock_posted && !record.reversed
}
const canLinkPurchase = ref(false), reviewingPurchase = ref<FabricReceipt>()
const title = computed(() => props.mode === 'receipts' ? '实际入库记录' : props.mode === 'stock' ? '原始入库批次' : '实际入库流水')
const page = computed(() => Math.floor(offset.value / 50) + 1)
const pageCount = computed(() => Math.max(1, Math.ceil((total.value ?? 0) / 50)))
const pendingTarget = { path: '/modules/pmc-warehouse/fabric-warehouse/receipts', query: { factory: 'huakang-c', view: 'pending' } }
const stockTarget = { path: '/modules/pmc-warehouse/fabric-warehouse/inventory', query: { factory: 'huakang-c', view: 'stock' } }
const movementsTarget = { path: '/modules/pmc-warehouse/fabric-warehouse/inventory', query: { factory: 'huakang-c', view: 'movements', kind: 'RECEIPT' } }
function locations(record: FabricReceipt) {
  const names = [...new Set(record.batches.map(batch => batch.location).filter(Boolean))]
  return names.length > 2 ? `${names.slice(0, 2).join(' / ')} 等 ${names.length} 个仓位` : names.join(' / ') || '—'
}
function rollLabel(record: FabricReceipt) {
  if (record.material_category !== 'FABRIC') return ''
  const rolls = [...new Set(record.batches.filter(row => row.dye_lot || row.roll_no)
    .map(row => [row.dye_lot, row.roll_no].filter(Boolean).join(' / ')))]
  return rolls.length > 1 ? `${rolls[0]} 等 ${rolls.length} 项` : rolls[0] ?? ''
}
let sequence = 0
let openedReceipt = ''
let searchTimer: ReturnType<typeof setTimeout> | undefined
async function load(preserveReceipt?: string) {
  const ticket = ++sequence
  canReverse.value = false; canRequestReverse.value = false; canLinkPurchase.value = false; operationsIncluded.value = undefined
  busy.value = true; error.value = ''; total.value = undefined; receipts.value = []; stock.value = []
  if (!preserveReceipt) selected.value = undefined
  try {
    if (props.mode === 'receipts') {
      const result = await api.receipts(appliedSearch.value, offset.value, {
        ...filters.value, ...(purchaseStatus.value ? { purchase_status: purchaseStatus.value } : {}),
        ...(locatedPurchase.value ? { purchase_id: locatedPurchase.value } : {}),
        ...(linkedReceipt.value ? { receipt_id: linkedReceipt.value } : {}),
      })
      if (ticket === sequence) {
        total.value = result.total; receipts.value = result.items; canReverse.value = !!result.can_reverse; canRequestReverse.value = !!result.can_request_reverse
        canLinkPurchase.value = !!result.can_link_purchase; operationsIncluded.value = result.operations_included
        suppliers.value = result.options?.suppliers ?? []
        if (linkedReceipt.value && openedReceipt !== linkedReceipt.value) {
          const exact = result.items.find(row => row.id === linkedReceipt.value)
          if (exact) { openedReceipt = exact.id; selected.value = exact }
        }
      }
      if (ticket === sequence && preserveReceipt && selected.value?.id === preserveReceipt) {
        const updated = result.items.find(row => row.id === preserveReceipt)
          ?? (await api.receipts('', 0, { receipt_id: preserveReceipt })).items.find(row => row.id === preserveReceipt)
        if (ticket === sequence && selected.value?.id === preserveReceipt) selected.value = updated
      }
    } else {
      const result = await api.stock(appliedSearch.value, offset.value)
      if (ticket === sequence) { total.value = result.total; stock.value = result.items }
    }
  } catch (e) { if (ticket === sequence) { error.value = getApiErrorMessage(e); suppliers.value = [] } }
  finally { if (ticket === sequence) busy.value = false }
}
function query() { clearTimeout(searchTimer); appliedSearch.value = search.value.trim(); offset.value = 0; void load() }
function clearSearch() { search.value = ''; query() }
function queryPurchaseStatus() {
  if (linkedPending.value && !purchaseStatus.value) {
    void router.replace({ path: route.path, query: { ...route.query, purchase_status: undefined }, hash: route.hash })
  }
  query()
}
function resetFilters() {
  if (locatedPurchase.value || route.query.receipt) {
    void router.replace({ path: route.path, query: { ...route.query, purchase_id: undefined, receipt: undefined, packaging_group: undefined, purchase_status: undefined }, hash: route.hash })
    return
  }
  filters.value = defaultFilters(); purchaseStatus.value = ''; calendarRange.value = { start: undefined, end: undefined }
  search.value = ''; queryPurchaseStatus()
}
function refresh() { if (search.value.trim() !== appliedSearch.value) query(); else void load() }
function changePage(direction: number) { if (search.value.trim() !== appliedSearch.value) { query(); return }; offset.value += direction * 50; void load() }
function reversed() { reversing.value = undefined; notice.value = '已冲销本笔入库。原单和冲销原因保留。'; void load() }
function metadataSaved() {
  notice.value = '已更正并留痕。库存数量和金额保持原值。'
  void load(selected.value?.id)
}
function purchaseLinked(orderNo: string) {
  reviewingPurchase.value = undefined
  notice.value = orderNo ? `已补关联采购单 ${orderNo}，待收数量已更新。` : '已补关联采购，待收数量已更新。'
  offset.value = 0
  void load()
}
watch([() => props.mode, () => auth.currentUser?.id, () => auth.authorizationVersion, () => route.query.receipt, locatedPurchase], () => {
  openedReceipt = ''
  reversing.value = undefined; reviewingPurchase.value = undefined; notice.value = ''; search.value = ''; appliedSearch.value = ''
  filters.value = defaultFilters(); purchaseStatus.value = linkedPending.value ? 'PENDING' : ''
  calendarRange.value = { start: undefined, end: undefined }
  suppliers.value = []; offset.value = 0; clearTimeout(searchTimer); void load()
}, { immediate: true })
watch(linkedPending, pending => {
  const status = pending ? 'PENDING' : ''
  if (purchaseStatus.value === status) return
  purchaseStatus.value = status
  query()
})
watch(search, () => {
  clearTimeout(searchTimer)
  if (headerSearch) { sequence++; searchTimer = setTimeout(query, 350) }
}, { flush: 'sync' })
if (headerSearch) watch(headerSearch.submitted, query)
onBeforeUnmount(() => { sequence++; clearTimeout(searchTimer) })
</script>

<template>
  <div class="fabric-receiving-records" :aria-busy="busy">
    <header class="receipt-records-heading">
      <div><div class="receipt-records-title"><h2>{{ title }}</h2><span v-if="total !== undefined" class="receipt-records-count">{{ total }} 笔</span></div><p>查询各次实收和原单依据。入库录错时，在原入库记录办理冲销。</p></div>
    </header>
    <div v-if="linkedReceipt" class="receipt-position" role="region" aria-label="入库单定位">
      <div>入库单定位 <strong>{{ fabricReference(linkedReceipt) }}</strong></div>
      <Button type="button" size="sm" variant="outline" @click="resetFilters">查看全部入库记录</Button>
    </div>
    <div v-else-if="locatedPurchase" class="receipt-position" role="region" aria-label="采购入库记录定位">
      <span>采购入库记录 <strong>{{ receipts[0]?.facts.order_no }}</strong></span>
      <div>
        <RouterLink :to="purchaseLocation(locatedPurchase)">返回采购明细</RouterLink>
        <Button type="button" variant="outline" size="sm" @click="resetFilters">查看全部入库记录</Button>
      </div>
    </div>
    <form class="receipt-records-toolbar fabric-filter-surface" aria-label="筛选入库记录" @submit.prevent="query">
      <div v-if="!headerSearch" class="fabric-filter-grid receipt-records-query">
        <div class="fabric-filter-search-field">
          <span>查找入库记录</span>
          <div class="receipt-records-search"><Search :size="17" aria-hidden="true" /><input v-model="search" aria-label="查找实际入库记录" type="search" maxlength="128" placeholder="搜索采购单、送货依据、物料或供应商" :disabled="busy" /><button v-if="search" type="button" aria-label="清空入库搜索" :disabled="busy" @click="clearSearch"><X :size="15" aria-hidden="true" /></button></div>
        </div>
        <Button type="submit" variant="outline" :disabled="busy">查询</Button>
      </div>
      <fieldset class="receipt-records-controls fabric-filter-grid" :disabled="busy">
        <template v-if="mode === 'receipts'">
          <label>
            <span>登记来源</span>
            <select v-model="filters.channel" aria-label="入库登记来源筛选" @change="query">
              <option value="">全部来源</option>
              <option value="SUBCONTRACT">委外回仓</option>
              <option value="MANUAL_ENTRY">手动入库（含采购单）</option>
              <option value="HANDOVER" :disabled="operationsIncluded === false">送货单 / 扫码入库</option>
            </select>
          </label>
          <label>
            <span>供应商</span>
            <select v-model="filters.supplier" aria-label="入库供应商筛选" :title="filters.supplier || undefined" @change="query">
              <option value="">全部供应商</option>
              <option v-for="supplier in suppliers" :key="supplier">{{ supplier }}</option>
            </select>
          </label>
          <div class="fabric-filter-calendar">
            <span>收货日期</span>
            <DateRangeFilter v-model="dates" label="选择收货日期范围" />
          </div>
          <label>
            <span>物料分类</span>
            <select v-model="filters.category" aria-label="入库物料分类筛选" @change="query">
              <option value="">全部分类</option>
              <option v-for="(label, key) in materialCategoryLabels" :key="key" :value="key">{{ label }}</option>
            </select>
          </label>
          <label>
            <span>单据状态</span>
            <select v-model="filters.state" aria-label="入库单据状态筛选" @change="query">
              <option value="">全部状态</option>
              <option value="ACTIVE">未冲销</option>
              <option value="REVERSED">已冲销</option>
            </select>
          </label>
          <label v-if="operationsIncluded !== false">
            <span>采购归属</span>
            <select v-model="purchaseStatus" aria-label="采购归属筛选" @change="queryPurchaseStatus">
              <option value="">全部归属</option>
              <option value="PENDING">待补关联</option>
            </select>
          </label>
          <label class="receipt-sort-field">
            <span>排序</span>
            <select v-model="filters.sort" aria-label="入库记录排序" @change="query">
              <option value="RECEIPT_DESC">收货日期 · 最新在前</option>
              <option value="RECEIPT_ASC">收货日期 · 最早在前</option>
              <option value="RECORDED_DESC">最近登记</option>
              <option value="SUPPLIER">供应商名称</option>
            </select>
          </label>
        </template>
        <div class="receipt-records-toolbar-actions">
          <Button type="button" variant="outline" :disabled="busy" aria-label="刷新入库记录" @click="refresh"><RefreshCw :size="15" :class="{ 'receipt-records-spinning': busy }" aria-hidden="true" />刷新</Button>
          <FabricClearFilters :disabled="busy || !canReset" @click="resetFilters" />
        </div>
      </fieldset>
    </form>
    <p v-if="operationsIncluded === false" class="receipt-records-filter" role="status">当前权限仅展示按采购单登记的入库。查看其余入库需有布料仓收发查询权限。</p><p v-if="notice" role="status" class="receipt-records-filter">{{ notice }}</p>
    <div v-if="appliedSearch && !busy && !error" class="receipt-records-filter">搜索结果：<strong>{{ appliedSearch }}</strong><button type="button" @click="clearSearch">清空搜索</button></div>

    <div v-if="busy" class="receipt-records-state" role="status"><RefreshCw :size="24" class="receipt-records-spinning" aria-hidden="true" /><strong>正在读取入库记录</strong><p>正在核对已登记的实收单据，请稍候。</p></div>
    <div v-else-if="error" class="receipt-records-state receipt-records-error" role="alert"><ClipboardList :size="28" aria-hidden="true" /><strong>入库记录读取失败</strong><p>{{ error }}</p><Button variant="outline" @click="load()">重新加载</Button></div>
    <div v-else-if="total === 0" class="receipt-records-state" role="status"><ClipboardList :size="30" aria-hidden="true" /><strong>{{ hasFilters ? '没有找到匹配的入库记录' : '还没有实际入库记录' }}</strong><p>{{ hasFilters ? '可以调整条件，或清空筛选查看全部入库记录。' : '在待收料中确认本次实收后，单据会出现在这里。' }}</p><FabricClearFilters v-if="hasFilters" @click="resetFilters" /><RouterLink v-else :to="pendingTarget" class="receipt-records-link">前往待收料<ArrowUpRight :size="15" aria-hidden="true" /></RouterLink></div>
    <template v-else-if="total !== undefined">
      <div v-fabric-sticky-table="mode === 'receipts'" class="receipt-records-table-scroll" :class="{ 'receipt-records-desktop': mode === 'receipts' }" tabindex="0" role="region" :aria-label="mode === 'receipts' ? '实际入库记录' : '原始入库明细'">
        <table v-if="mode === 'receipts'" class="receipt-records-table"><caption class="sr-only">已登记实收入库，查看详情可追溯完整单号与批次</caption><colgroup><col style="width:15%" /><col style="width:19%" /><col /><col style="width:12%" /><col style="width:12%" /><col style="width:12%" /><col style="width:calc(8.25rem + 46px)" /></colgroup><thead><tr><th scope="col">收货日期 / 入库单</th><th scope="col">物料</th><th scope="col">采购单 / 供应商</th><th scope="col" class="receipt-records-numeric">本次实收</th><th scope="col">批次 / 仓位</th><th scope="col">送货依据 / 登记人</th><th scope="col" class="receipt-records-action-cell">操作</th></tr></thead><tbody><tr v-for="record in receipts" :key="record.history_key || record.id">
          <td><strong>{{ record.receipt_date }}</strong><span class="receipt-records-id" :title="record.id">{{ fabricReference(record.id, '入库单') }}</span><span class="receipt-records-secondary">{{ originLabel(record) }}</span><span v-if="record.packaging" class="receipt-records-secondary">原收货包装</span><span v-if="record.reversed" class="receipt-records-secondary">已冲销 · 原单保留</span></td>
          <td><strong>{{ record.facts.material_name || '—' }}</strong><span class="receipt-records-secondary"><span class="receipt-records-code">{{ record.facts.material_code || '—' }}</span><span class="receipt-records-tag">{{ materialCategoryLabels[record.material_category] }}</span></span></td>
          <td>
            <strong>{{ record.facts.order_no || '—' }}<span v-if="record.facts.source_category === 'SUPPLEMENT'" class="receipt-records-tag supplement">补数</span></strong>
            <span class="receipt-records-secondary">{{ record.facts.supplier || '—' }}</span>
            <span class="receipt-records-secondary">{{ sourceLabel(record) }} · {{ usageLabel(record) }}</span>
            <div v-if="record.purchase_status" class="receipt-purchase-status">
              <span v-if="record.purchase_status === 'PENDING'" class="purchase-pending-label">待补关联</span>
              <span v-else class="receipt-records-secondary">已补关联采购</span>
              <button v-if="canLinkPurchase && record.operation_id && record.purchase_status === 'PENDING'"
                class="receipt-records-detail-button" type="button" @click="reviewingPurchase = record">补关联采购</button>
            </div>
          </td>
          <td class="receipt-records-numeric"><strong class="receipt-records-quantity">{{ fabricQuantity(record.quantity) }} <small>{{ record.unit }}</small></strong></td>
          <td><strong>{{ record.batches.length }} 项实物</strong><span class="receipt-records-secondary">{{ locations(record) }}</span><span v-if="rollLabel(record)" class="receipt-records-secondary">{{ rollLabel(record) }}</span></td>
          <td><strong>{{ record.delivery_reference || '—' }}</strong><span class="receipt-records-secondary">{{ record.actor_name }}</span><span v-if="record.note" class="receipt-records-secondary truncate" :title="record.note">{{ record.note }}</span></td>
          <td class="receipt-records-action-cell"><div class="fabric-action-slots" data-layout="receipts">
            <button v-if="canReverseReceipt(record)" class="receipt-records-reverse-button fabric-slot-first" type="button" title="冲销这笔入库的实收库存" :aria-label="`${canReverse ? '冲销入库单' : '申请冲销入库单'} ${record.id}`" @click="reversing = record">{{ canReverse ? '冲销' : '申请冲销' }}</button>
            <button class="receipt-records-detail-button fabric-slot-detail" type="button" :aria-label="`查看入库详情 ${record.id}`" @click="selected = record">详情</button>
          </div></td>
        </tr></tbody></table>
        <table v-else class="receipt-records-table receipt-records-legacy"><thead><tr><th scope="col">{{ mode === 'movements' ? '流水 / 入库单' : '批次 / 入库单' }}</th><th scope="col">物料 / 分类</th><th scope="col">采购来源 / 供应商</th><th scope="col">仓位</th><th scope="col">缸号 / 卷号</th><th scope="col">原始入库数量</th><th scope="col">入库时质量</th><th scope="col">收货日期</th><th scope="col">送货依据 / 登记人</th></tr></thead><tbody><tr v-for="batch in stock" :key="batch.id">
          <td><strong :title="mode === 'movements' ? batch.movement_id : batch.id">{{ fabricReference(mode === 'movements' ? batch.movement_id : batch.id) }}</strong><span class="receipt-records-id" :title="batch.receipt_id">{{ fabricReference(batch.receipt_id) }}</span></td><td><strong>{{ batch.facts.material_name }}</strong><span class="receipt-records-secondary">{{ batch.facts.material_code }} · {{ materialCategoryLabels[batch.material_category] }}</span></td><td><strong>{{ batch.facts.order_no }}</strong><span class="receipt-records-secondary">{{ batch.facts.supplier }}</span></td><td>{{ batch.location }}</td><td><template v-if="batch.material_category === 'FABRIC'">{{ batch.dye_lot || '—' }}<span class="receipt-records-secondary">{{ batch.roll_no || '—' }}</span></template><template v-else>—</template></td><td>{{ fabricQuantity(batch.quantity) }} {{ batch.unit }}</td><td>待检</td><td>{{ batch.receipt_date }}</td><td>{{ batch.delivery_reference }}<span class="receipt-records-secondary">{{ batch.actor_name }}</span></td>
        </tr></tbody></table>
      </div>
      <div v-if="mode === 'receipts'" class="receipt-records-mobile" aria-label="入库记录卡片">
        <article v-for="record in receipts" :key="record.history_key || record.id">
          <header><strong>{{ record.receipt_date }}</strong><span>{{ materialCategoryLabels[record.material_category] }}</span></header>
          <h3>{{ record.facts.material_name || record.facts.material_code }}</h3>
          <p>{{ originLabel(record) }}</p><p>{{ sourceLabel(record) }} · {{ usageLabel(record) }}</p><p v-if="record.reversed">已冲销 · 原单保留</p><p>{{ record.facts.material_code }}</p>
          <dl><div><dt>采购单</dt><dd>{{ record.facts.order_no || '—' }}</dd></div><div><dt>供应商</dt><dd>{{ record.facts.supplier || '—' }}</dd></div><div><dt>仓位</dt><dd>{{ locations(record) }} · {{ record.batches.length }} 项</dd></div><div v-if="rollLabel(record)"><dt>缸 / 卷</dt><dd>{{ rollLabel(record) }}</dd></div><div v-if="record.delivery_reference"><dt>送货依据</dt><dd>{{ record.delivery_reference }}</dd></div><div v-if="record.note"><dt>备注</dt><dd class="line-clamp-2">{{ record.note }}</dd></div></dl>
          <div v-if="record.purchase_status" class="receipt-purchase-status">
            <span v-if="record.purchase_status === 'PENDING'" class="purchase-pending-label">待补关联</span>
            <span v-else class="receipt-records-secondary">已补关联采购</span>
            <button v-if="canLinkPurchase && record.operation_id && record.purchase_status === 'PENDING'"
              class="receipt-records-detail-button" type="button" @click="reviewingPurchase = record">补关联采购</button>
          </div>
          <footer>
            <strong>{{ fabricQuantity(record.quantity) }} <small>{{ record.unit }}</small></strong>
            <button v-if="canReverseReceipt(record)" class="receipt-records-reverse-button" type="button" title="冲销这笔入库的实收库存" :aria-label="`${canReverse ? '冲销入库单' : '申请冲销入库单'} ${record.id}`" @click="reversing = record">{{ canReverse ? '冲销' : '申请冲销' }}</button>
            <button class="receipt-records-detail-button" type="button" :aria-label="`查看入库详情 ${record.id}`" @click="selected = record">查看详情</button>
          </footer>
        </article>
      </div>
    </template>
    <footer v-if="total !== undefined" class="receipt-records-footer"><span>共 {{ total }} 笔<template v-if="total"> · 显示 {{ offset + 1 }}–{{ Math.min(offset + 50, total) }} 笔</template></span><div><Button variant="outline" size="sm" :disabled="busy || offset === 0" @click="changePage(-1)">上一页</Button><span>{{ page }} / {{ pageCount }}</span><Button variant="outline" size="sm" :disabled="busy || offset + 50 >= total" @click="changePage(1)">下一页</Button></div></footer>
    <div class="receipt-records-note">每笔记录对应一次实际入库凭证；送货单分批、分项收货分别留痕，扫码只定位单据，不重复记账。期初、退料、调仓和盘点不计入本页。当前结余与质量请查看<RouterLink :to="stockTarget">库存台账</RouterLink>；入库后需退给供应商请到<RouterLink :to="movementsTarget">收发记录</RouterLink>对应入库行办理。</div>
    <FabricReceiptDetail v-if="selected && !reversing" :record="selected" :packaging-group="selected.id === linkedReceipt ? linkedPackagingGroup : undefined" :can-correct="canReverse" :can-request="canRequestReverse" :can-reverse="canReverseReceipt(selected)" @reverse="reversing = selected" @close="selected = undefined" @metadata-saved="metadataSaved" />
    <FabricReceiptReversalDialog v-if="reversing" :record="reversing" :can-direct="canReverse" @close="reversing = undefined" @saved="reversed" />
    <FabricReceiptPurchaseDialog v-if="reviewingPurchase?.operation_id" :operation-id="reviewingPurchase.operation_id"
      :material="reviewingPurchase.facts.material_name || reviewingPurchase.facts.material_code" :category="reviewingPurchase.material_category"
      @close="reviewingPurchase = undefined" @saved="purchaseLinked" />
  </div>
</template>

<style scoped>
.receipt-position { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px 12px; padding: 9px 12px; margin: 0 var(--fabric-page-gutter, 24px) 10px; background: var(--accent); border-inline-start: 3px solid var(--primary); border-radius: 6px; overflow-wrap: anywhere; }
.receipt-position > div { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 12px; }
.receipt-position a { text-decoration: underline; color: var(--primary); }
.receipt-purchase-status { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-top: 6px; }
.purchase-pending-label { color: #92400e; background: #fffbeb; border: 1px solid #fde68a; border-radius: 6px; padding: 2px 6px; font-size: 12px; }
.receipt-records-reverse-button,.receipt-records-detail-button{display:inline-flex;align-items:center;justify-content:center;gap:4px;min-height:32px;padding:5px 10px;border:1px solid var(--border, #e2e8f0);border-radius:7px;background:var(--card, #fff);font-size:13px;font-weight:600;line-height:20px;white-space:nowrap;cursor:pointer;text-decoration:none}.receipt-records-reverse-button{color:#b45309;border-color:#fed7aa;margin-right:8px}.receipt-records-reverse-button:hover{background:#fff7ed;border-color:#fdba74}.receipt-records-detail-button{color:var(--foreground, #0f172a)}.receipt-records-detail-button:hover{background:var(--muted, #f8fafc);border-color:#cbd5e1}.receipt-records-reverse-button:focus-visible,.receipt-records-detail-button:focus-visible{outline:2px solid var(--ring, #14b8a6);outline-offset:2px}
.fabric-receiving-records{color:#0f172a;background:#fff;min-width:0}
.receipt-records-heading{display:flex;align-items:center;justify-content:space-between;gap:20px;padding:24px 24px 20px;flex-wrap:wrap;border-bottom:1px solid #e2e8f0}
.receipt-records-title{display:flex;align-items:center;gap:12px}
.receipt-records-title h2{font-size:20px;line-height:1.4;font-weight:700;letter-spacing:-.3px}
.receipt-records-heading p{font-size:13px;color:#64748b;margin-top:6px}
.receipt-records-count{background:#f1f5f9;border:1px solid #e2e8f0;color:#475569;border-radius:6px;padding:2px 8px;font-size:12px;font-variant-numeric:tabular-nums}
.receipt-records-link{display:inline-flex;align-items:center;justify-content:center;gap:6px;min-height:36px;padding:7px 12px;border-radius:7px;text-decoration:none;font-size:13px;font-weight:600;white-space:nowrap}
.receipt-records-link{color:#0f766e}.receipt-records-link:hover{background:#f0fdfa}
.receipt-records-toolbar{display:flex;align-items:center;flex-wrap:wrap;gap:12px;padding:16px 24px}
.receipt-records-controls { flex: 1 1 100%; min-width: 0; margin: 0; }
.receipt-records-toolbar-actions { display: flex; align-items: center; gap: 8px; }
.receipt-records-search{display:flex;align-items:center;gap:10px;height:40px;max-width:480px;flex:1;min-width:160px;border:1px solid #cbd5e1;border-radius:8px;padding:0 12px;color:#94a3b8;background:#fff;box-shadow:0 1px 2px #0f172a05}
.receipt-records-search:focus-within{border-color:#0d9488;box-shadow:0 0 0 3px #ccfbf180}.receipt-records-search>svg{flex-shrink:0}
.receipt-records-search input{min-width:0;width:100%;height:100%;padding:0;border:0;outline:0;background:transparent;color:#0f172a;font-size:13px}.receipt-records-search input::placeholder{color:#94a3b8}.receipt-records-search input::-webkit-search-cancel-button{display:none}.receipt-records-search button{display:grid;place-items:center;padding:4px;border-radius:4px;color:#64748b}
.receipt-records-order{margin-left:auto;font-size:12px;color:#94a3b8;white-space:nowrap}.receipt-records-filter{display:flex;align-items:center;gap:8px;padding:0 24px 14px;font-size:12px;color:#64748b}.receipt-records-filter strong{overflow-wrap:anywhere;font-weight:500;color:#334155}.receipt-records-filter button{color:#0f766e;white-space:nowrap}
.receipt-records-table-scroll{overflow-x:auto;border-top:1px solid #e2e8f0}
.receipt-records-table-scroll:not(.receipt-records-desktop){max-height:calc(100dvh - 340px);min-height:140px}
.receipt-records-table{width:100%;min-width:1040px;border-collapse:separate;border-spacing:0;table-layout:fixed;text-align:left;font-size:var(--fabric-body-size, 14px);line-height:1.6}
.receipt-records-table th{background:#f8fafc;border-bottom:1px solid #e2e8f0;color:#64748b;font-size:12px;font-weight:500;padding:12px 16px;white-space:nowrap}
.receipt-records-table td{padding:14px 16px;border-bottom:1px solid #f1f5f9;vertical-align:top;overflow-wrap:anywhere}
.receipt-records-table th:first-child,.receipt-records-table td:first-child{padding-left:24px}.receipt-records-table th:last-child,.receipt-records-table td:last-child{padding-right:24px}.receipt-records-table tbody tr:last-child td{border-bottom:0}.receipt-records-table tbody tr:hover{background:#f8fdfc}
.receipt-records-table td>strong{display:block;font-weight:600;color:#1e293b}.receipt-records-secondary{display:block;color:#64748b;font-size:12px;margin-top:4px;line-height:1.6}.receipt-records-code,.receipt-records-id{font-variant-numeric:tabular-nums}.receipt-records-id{display:block;margin-top:4px;color:#64748b;font-size:12px;white-space:nowrap}
.receipt-records-tag{display:inline-block;font-size:12px;font-weight:500;color:#475569;background:#f1f5f9;border:1px solid #e2e8f0;border-radius:4px;padding:0 6px;margin-left:8px;vertical-align:middle;white-space:nowrap}.receipt-records-tag.supplement{color:#9a3412;background:#fff7ed;border-color:#ffedd5}
.receipt-records-table .receipt-records-numeric{text-align:right}.receipt-records-table .receipt-records-quantity{font-size:17px;color:#0f766e;font-weight:600;font-variant-numeric:tabular-nums;white-space:normal}.receipt-records-quantity small{font-size:12px;color:#64748b;font-weight:400}
.receipt-records-table .receipt-records-action-cell{text-align:right;white-space:nowrap}
.receipt-records-legacy{min-width:1450px;table-layout:auto}
.receipt-records-legacy th{position:sticky;top:0;z-index:1}
.receipt-records-state{display:flex;flex-direction:column;align-items:center;gap:12px;padding:52px 24px;text-align:center;border-top:1px solid #e2e8f0;color:#94a3b8}.receipt-records-state strong{font-size:15px;color:#334155;font-weight:600}.receipt-records-state p{max-width:500px;font-size:13px;color:#64748b;overflow-wrap:anywhere}.receipt-records-error>svg{color:#b45309}
.receipt-records-footer{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;border-top:1px solid #e2e8f0;padding:16px 24px;font-size:12px;color:#64748b}.receipt-records-footer>div{display:flex;align-items:center;gap:14px}.receipt-records-footer>div>span{font-variant-numeric:tabular-nums}
.receipt-records-note{border-top:1px solid #f1f5f9;background:#fafcfd;color:#64748b;font-size:12px;line-height:1.8;padding:12px 24px}.receipt-records-note a{color:var(--primary, #0f766e);text-decoration:underline;text-underline-offset:3px;margin-inline:2px}
.receipt-records-mobile{display:none}.receipt-records-spinning{animation:receipt-spin 1s linear infinite}@keyframes receipt-spin{to{transform:rotate(360deg)}}
@media(prefers-reduced-motion:reduce){.receipt-records-spinning{animation:none}}
@media(max-width:760px){.receipt-records-heading{padding:20px 16px 16px;gap:14px}.receipt-records-title h2{font-size:18px}.receipt-records-toolbar{padding:16px;flex-wrap:wrap}.receipt-records-order{display:none}.receipt-records-search{min-width:0;max-width:none;flex-basis:calc(100% - 72px)}.receipt-records-toolbar>button:last-of-type{display:none}.receipt-records-desktop{display:none}.receipt-records-filter{padding:0 16px 12px}.receipt-records-mobile{display:block;border-top:1px solid #e2e8f0}.receipt-records-mobile article{padding:18px 16px;border-bottom:1px solid #e2e8f0}.receipt-records-mobile article:last-child{border-bottom:0}.receipt-records-mobile header,.receipt-records-mobile footer{display:flex;align-items:center;justify-content:space-between;gap:16px}.receipt-records-mobile header{font-size:12px;color:#64748b}.receipt-records-mobile header strong{font-weight:500}.receipt-records-mobile header span{padding:1px 6px;border-radius:4px;background:#f1f5f9}.receipt-records-mobile h3{font-size:15px;font-weight:600;margin-top:12px;overflow-wrap:anywhere}.receipt-records-mobile p{font-size:12px;color:#94a3b8;margin-top:4px}.receipt-records-mobile dl{display:grid;gap:7px;margin-top:14px;font-size:12px}.receipt-records-mobile dl>div{display:grid;grid-template-columns:48px 1fr;gap:12px}.receipt-records-mobile dt{color:#94a3b8}.receipt-records-mobile dd{color:#475569;overflow-wrap:anywhere}.receipt-records-mobile footer{margin-top:12px;justify-content:flex-end;gap:8px;flex-wrap:wrap}.receipt-records-mobile footer strong{margin-right:auto}.receipt-records-mobile .receipt-records-reverse-button{margin-right:0}.receipt-records-mobile footer strong{font-size:19px;color:#0f766e;font-variant-numeric:tabular-nums}.receipt-records-mobile footer small{font-size:12px;font-weight:400;color:#64748b}.receipt-records-footer{padding:14px 16px}.receipt-records-note{padding:12px 16px}.receipt-records-state{padding:40px 16px}}
</style>
