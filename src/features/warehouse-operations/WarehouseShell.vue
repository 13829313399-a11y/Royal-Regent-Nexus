<script setup lang="ts">
import { computed, provide, reactive, ref, useId, watch } from 'vue'
import { RouterView, useRoute, useRouter, onBeforeRouteUpdate } from 'vue-router'
import { LayoutDashboard, ClipboardList, PackageCheck, Boxes, AlertTriangle, CalendarCheck2, Settings2, History } from '@lucide/vue'
import WarehouseWorkbench from '@/features/warehouse-foundation/WarehouseWorkbench.vue'
import { WAREHOUSES, WAREHOUSE_FACTORY, WAREHOUSE_HOME, isWarehouseFactory, warehousePath, type WarehouseWorkspace } from './navigation'
import { guardWarehouseFactory } from './routes'
import WarehouseGuide from './WarehouseGuide.vue'
import './workspace.css'
import './fabric-presentation.css'
import './fabric-mobile.css'
import './fabric-workspace.css'
import './fabric-lists.css'
import { purchaseSearchKey } from './purchaseSearch'
import { inventorySearchKey, exceptionSearchKey, activitySearchKey, monthlySearchKey } from './inventorySearch'

const props = defineProps<{ warehouse: WarehouseWorkspace }>()
const route = useRoute()
const router = useRouter()
const sectionViews = reactive<Record<string, string>>({})
const purchaseSearch = ref(''), searchSubmitted = ref(0)
const purchaseSearchInput = ref<HTMLInputElement>()
provide(purchaseSearchKey, { search: purchaseSearch, submitted: searchSubmitted, focus: () => purchaseSearchInput.value?.focus() })
const inventorySearchId = 'fabric-inventory-search-' + useId()
const inventorySearch = ref(''), inventorySearchSubmitted = ref(0)
const inventorySearchInput = ref<HTMLInputElement>()
const spoolView = computed(() => (route.query.view ?? sectionViews[route.path]) === 'spools')
const showInventorySearch = computed(() => props.warehouse.id === 'fabric-warehouse' && route.path.endsWith('/inventory')
  && (route.query.view ?? sectionViews[route.path]) !== 'cutover')
provide(inventorySearchKey, { search: inventorySearch, submitted: inventorySearchSubmitted, active: showInventorySearch,
  focus: () => inventorySearchInput.value?.focus() })
const exceptionSearch = ref(''), exceptionSearchSubmitted = ref(0)
const showExceptionSearch = computed(() => props.warehouse.id === 'fabric-warehouse' && route.path.endsWith('/exceptions'))
provide(exceptionSearchKey, { search: exceptionSearch, submitted: exceptionSearchSubmitted, active: showExceptionSearch })
const activitySearch = ref(''), activitySearchSubmitted = ref(0)
const showActivitySearch = computed(() => props.warehouse.id === 'fabric-warehouse' && route.path.endsWith('/activity'))
provide(activitySearchKey, { search: activitySearch, submitted: activitySearchSubmitted, active: showActivitySearch })
const monthlyView = computed(() => {
  if (props.warehouse.id !== 'fabric-warehouse' || !route.path.endsWith('/closing')) return ''
  const views = props.warehouse.sections.find(section => section.path === 'closing')?.views ?? []
  const requested = route.query.view === undefined ? sectionViews[route.path] : route.query.view
  return views.find(view => view.id === requested)?.id ?? views[0]?.id ?? ''
})
const showMonthlySearch = computed(() => !!monthlyView.value)
const monthlySearchPlaceholder = computed(() => {
  if (monthlyView.value === 'spool-monthly') return '供应商 / 领用方'
  if (monthlyView.value === 'customer-inventory') return '物料编码或名称'
  if (monthlyView.value === 'records') return '客户名称'
  return '物料 / 往来方 / 单据'
})
const monthlySearchDraft = ref(''), monthlySearchSubmitted = ref(0)
watch(monthlyView, () => { monthlySearchDraft.value = '' }, { flush: 'sync' })
const monthlySearch = computed({
  get: () => {
    if (monthlyView.value !== 'records') return monthlySearchDraft.value
    const customer = route.query.customer_search
    return typeof customer === 'string' ? customer : ''
  },
  set: value => {
    if (monthlyView.value === 'records') {
      void router.replace({ path: route.path, query: { ...route.query, customer_search: value || undefined } })
    } else {
      monthlySearchDraft.value = value
    }
  },
})
provide(monthlySearchKey, { search: monthlySearch, submitted: monthlySearchSubmitted, active: showMonthlySearch })
const validFactory = computed(() => isWarehouseFactory(route.query.factory))
const icons = { overview: LayoutDashboard, orders: ClipboardList, receipts: PackageCheck, inventory: Boxes, exceptions: AlertTriangle, closing: CalendarCheck2, master: Settings2, activity: History }
const home = { path: WAREHOUSE_HOME, query: { factory: WAREHOUSE_FACTORY } }
const receiptSearchView = computed(() => {
  if (props.warehouse.id !== 'fabric-warehouse' || !route.path.endsWith('/receipts')) return ''
  const requested = route.query.view === undefined ? sectionViews[route.path] : route.query.view
  const views = props.warehouse.sections.find(section => section.path === 'receipts')?.views ?? []
  const active = views.some(view => view.id === requested) ? requested : 'pending'
  return active === 'history' ? 'history' : active === 'pending' || (active === 'import-review' && ['all', 'returned'].includes(String(route.query.source))) ? 'purchase' : ''
})
const guideOpen = ref(false)
const masterPlaceholder = computed(() => {
  if (route.query.view === 'customers') return '输入客户名称，回车查找'
  if (route.query.view === 'recipients') return '部门 / 班组 / 实际去向'
  if (route.query.view === 'reasons') return '常用原因 / 分类 / 适用业务'
  return '编码 / 名称 / 规格 / 仓库 / 仓位'
})
const showMasterSearch = computed(() => props.warehouse.id === 'fabric-warehouse' && route.path.endsWith('/master'))
function sectionTarget(section: string) {
  const path = warehousePath(props.warehouse, section)
  return { path, query: { ...home.query, view: sectionViews[path] } }
}
function rememberView(path: string, view: string) { sectionViews[path] = view }
const sections = computed(() => props.warehouse.sections.map(section => ({
  title: section.title, path: warehousePath(props.warehouse, section.path), to: sectionTarget(section.path),
  icon: icons[section.path as keyof typeof icons],
})))
const workspaces = computed(() => WAREHOUSES.map(item => ({ title: item.title, active: item.id === props.warehouse.id, to: { path: warehousePath(item), query: home.query } })))
onBeforeRouteUpdate(guardWarehouseFactory)
</script>

<template>
  <WarehouseWorkbench v-if="validFactory" :class="{ 'fabric-warehouse-presentation': warehouse.id === 'fabric-warehouse', 'fabric-receiving-workbench': warehouse.id === 'fabric-warehouse' && (route.path.endsWith('/receipts') || showMasterSearch || showInventorySearch || showExceptionSearch || showActivitySearch || showMonthlySearch) }" :title="warehouse.title" :description="warehouse.summary" factory-label="华康 C" :guide-help-id="warehouse.id === 'fabric-warehouse' ? 'fabric-warehouse.guide' : undefined" :home="home" :active-path="route.path" :sections="sections" :workspaces="workspaces" @guide="guideOpen = true">
    <template #search><form v-if="showMonthlySearch" class="fabric-header-search" role="search" @submit.prevent="monthlySearchSubmitted++"><input v-model="monthlySearch" type="search" maxlength="128" aria-label="查找月结对账记录" :placeholder="monthlySearchPlaceholder" /></form><form v-else-if="showActivitySearch" class="fabric-header-search" role="search" @submit.prevent="activitySearchSubmitted++"><input v-model="activitySearch" type="search" maxlength="128" aria-label="查找布料仓操作日志" placeholder="物料 / 单据 / 经办人 / 原因" /></form><form v-else-if="showExceptionSearch" class="fabric-header-search" role="search" @submit.prevent="exceptionSearchSubmitted++"><input v-model="exceptionSearch" type="search" maxlength="128" aria-label="查找异常单据与物料" placeholder="物料 / 单据 / 更正原因 / 仓位" /></form><form v-else-if="showInventorySearch" class="fabric-header-search" role="search" @submit.prevent="inventorySearchSubmitted++"><input ref="inventorySearchInput" :id="inventorySearchId" name="inventory_q" v-model="inventorySearch" type="search" maxlength="128" :aria-label="spoolView ? '查找线筒往来与流水' : '查找库存物料与单据'" :placeholder="spoolView ? '供应商 / 领用方 / 物料编号 / 凭证号' : '物料 / 单据 / 来源单位 / 缸号'" /></form><form v-else-if="receiptSearchView || showMasterSearch" class="fabric-header-search" role="search" @submit.prevent="searchSubmitted++"><input ref="purchaseSearchInput" v-model="purchaseSearch" type="search" maxlength="128" :aria-label="showMasterSearch ? '查找基础资料' : receiptSearchView === 'history' ? '查找实际入库记录' : '查找采购明细'" :placeholder="showMasterSearch ? masterPlaceholder : receiptSearchView === 'history' ? '采购单 / 送货依据 / 物料 / 供应商' : '采购单 / 生产单 / 款号 / 物料 / 供应商'" /></form></template>
    <RouterView v-slot="{ Component }"><component :is="Component" :key="route.path" :remembered-view="sectionViews[route.path]" @view-change="rememberView" /></RouterView>
    <template #overlay><WarehouseGuide v-model:open="guideOpen" :warehouse="warehouse" /></template>
  </WarehouseWorkbench>
</template>
