<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, provide, reactive, ref, useId, watch } from 'vue'
import { RouterView, useRoute, useRouter, onBeforeRouteUpdate } from 'vue-router'
import { LayoutDashboard, ClipboardList, PackageCheck, Boxes, AlertTriangle, CalendarCheck2, Settings2, History } from '@lucide/vue'
import WarehouseWorkbench from '@/features/warehouse-foundation/WarehouseWorkbench.vue'
import { WAREHOUSES, WAREHOUSE_FACTORY, WAREHOUSE_HOME, isWarehouseFactory, warehousePath, type WarehouseWorkspace } from './navigation'
import { guardWarehouseFactory } from './routes'
import WarehouseGuide from './WarehouseGuide.vue'
import './workspace.css'
import './fabric-presentation.css'
import './fabric-mobile.css'
import './semi-presentation.css'
import { purchaseSearchKey } from './purchaseSearch'
import { inventorySearchKey, exceptionSearchKey, activitySearchKey, monthlySearchKey } from './inventorySearch'
import { semiSearchKey } from './semiPresentation'
import type { FabricGuideDestination } from './fabricUsageGuide'

const FabricUsageGuide = defineAsyncComponent(() => import('./FabricUsageGuide.vue'))
const props = defineProps<{ warehouse: WarehouseWorkspace }>()
const route = useRoute()
const router = useRouter()
const semi = computed(() => props.warehouse.id === 'semi-finished-warehouse')
const semiSearch = ref('')
provide(semiSearchKey, semiSearch)
const showSemiSearch = computed(() => {
  if (!semi.value || route.path.endsWith('/overview') || route.path.endsWith('/closing')) return false
  const view = route.query.view ?? (route.path.endsWith('/receipts') ? 'pending' : sectionViews[route.path])
  return !['import-review', 'opening', 'stocktake'].includes(String(view))
})
const purchaseSearch = ref(''), searchSubmitted = ref(0)
const purchaseSearchInput = ref<HTMLInputElement>()
provide(purchaseSearchKey, { search: purchaseSearch, submitted: searchSubmitted, focus: () => purchaseSearchInput.value?.focus() })
const inventorySearchId = 'fabric-inventory-search-' + useId()
const inventorySearch = ref(''), inventorySearchSubmitted = ref(0)
const inventorySearchInput = ref<HTMLInputElement>()
const showInventorySearch = computed(() => props.warehouse.id === 'fabric-warehouse' && route.path.endsWith('/inventory'))
provide(inventorySearchKey, { search: inventorySearch, submitted: inventorySearchSubmitted, active: showInventorySearch,
  focus: () => inventorySearchInput.value?.focus() })
const exceptionSearch = ref(''), exceptionSearchSubmitted = ref(0)
const showExceptionSearch = computed(() => props.warehouse.id === 'fabric-warehouse' && route.path.endsWith('/exceptions'))
provide(exceptionSearchKey, { search: exceptionSearch, submitted: exceptionSearchSubmitted, active: showExceptionSearch })
const activitySearch = ref(''), activitySearchSubmitted = ref(0)
const showActivitySearch = computed(() => props.warehouse.id === 'fabric-warehouse' && route.path.endsWith('/activity'))
provide(activitySearchKey, { search: activitySearch, submitted: activitySearchSubmitted, active: showActivitySearch })
const monthlySearch = ref(''), monthlySearchSubmitted = ref(0)
const showMonthlySearch = computed(() => props.warehouse.id === 'fabric-warehouse' && route.path.endsWith('/closing')
  && (route.query.view ?? sectionViews[route.path]) !== 'customer-inventory')
provide(monthlySearchKey, { search: monthlySearch, submitted: monthlySearchSubmitted, active: showMonthlySearch })
const validFactory = computed(() => isWarehouseFactory(route.query.factory))
const icons = { overview: LayoutDashboard, orders: ClipboardList, receipts: PackageCheck, inventory: Boxes, exceptions: AlertTriangle, closing: CalendarCheck2, master: Settings2, activity: History }
const home = { path: WAREHOUSE_HOME, query: { factory: WAREHOUSE_FACTORY } }
const sectionViews = reactive<Record<string, string>>({})
watch([() => route.path, () => route.query.view ?? (route.path.endsWith('/receipts') ? 'pending' : sectionViews[route.path])], () => {
  if (semi.value) semiSearch.value = ''
})
const showClosingRecordsSearch = computed(() => props.warehouse.id === 'fabric-warehouse' && route.path.endsWith('/closing')
  && (route.query.view === undefined ? sectionViews[route.path] : route.query.view) === 'records')
const receiptSearchView = computed(() => {
  if (props.warehouse.id !== 'fabric-warehouse' || !route.path.endsWith('/receipts')) return ''
  const requested = route.query.view === undefined ? sectionViews[route.path] : route.query.view
  const views = props.warehouse.sections.find(section => section.path === 'receipts')?.views ?? []
  const active = views.some(view => view.id === requested) ? requested : 'pending'
  return active === 'history' ? 'history' : active === 'pending' || (active === 'import-review' && ['all', 'returned'].includes(String(route.query.source))) ? 'purchase' : ''
})
const guideOpen = ref(false)
let fabricGuideTrigger: HTMLElement | undefined
function openGuide() {
  if (!semi.value) {
    fabricGuideTrigger = document.activeElement instanceof HTMLElement
      && document.activeElement.matches('.warehouse-guide-trigger')
      ? document.activeElement : document.querySelector<HTMLElement>('.fabric-warehouse-presentation .warehouse-guide-trigger') ?? undefined
  }
  guideOpen.value = true
}
async function closeFabricGuide() {
  guideOpen.value = false
  await nextTick()
  fabricGuideTrigger?.focus({ preventScroll: true })
}
async function openFabricGuideDestination(destination: FabricGuideDestination) {
  await closeFabricGuide()
  await router.push({ path: destination.path, query: destination.query })
}
const showMasterSearch = computed(() => props.warehouse.id === 'fabric-warehouse' && route.path.endsWith('/master'))
function sectionTarget(section: string) {
  const path = warehousePath(props.warehouse, section)
  return { path, query: { ...home.query, view: semi.value && section === 'receipts' ? undefined : sectionViews[path] } }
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
  <WarehouseWorkbench v-if="validFactory" :class="{ 'fabric-warehouse-presentation': warehouse.id === 'fabric-warehouse', 'semi-warehouse-presentation': semi, 'fabric-receiving-workbench': warehouse.id === 'fabric-warehouse' && (route.path.endsWith('/receipts') || showMasterSearch || showInventorySearch || showExceptionSearch || showActivitySearch || showMonthlySearch) }" :title="warehouse.title" :description="warehouse.summary" factory-label="华康 C" :home="home" :active-path="route.path" :sections="sections" :workspaces="workspaces" @guide="openGuide">
    <template #search><form v-if="showSemiSearch" class="fabric-header-search" role="search" @submit.prevent><input v-model="semiSearch" type="search" maxlength="128" aria-label="搜索半成品仓" :placeholder="route.path.endsWith('/master') ? '编码 / 名称 / 仓库 / 仓位' : '产品 / 生产单 / 合同号 / 往来方'" /></form><form v-else-if="showClosingRecordsSearch" class="fabric-header-search" role="search" @submit.prevent><input type="search" disabled aria-label="月结记录关键字筛选" placeholder="月结记录搜索 · 待接入" title="月结记录业务数据待接入，搜索暂未启用" /></form><form v-else-if="showMonthlySearch" class="fabric-header-search" role="search" @submit.prevent="monthlySearchSubmitted++"><input v-model="monthlySearch" type="search" maxlength="128" aria-label="查找月结对账记录" placeholder="物料 / 往来方 / 单据" /></form><form v-else-if="showActivitySearch" class="fabric-header-search" role="search" @submit.prevent="activitySearchSubmitted++"><input v-model="activitySearch" type="search" maxlength="128" aria-label="查找布料仓操作日志" placeholder="物料 / 单据 / 经办人 / 原因" /></form><form v-else-if="showExceptionSearch" class="fabric-header-search" role="search" @submit.prevent="exceptionSearchSubmitted++"><input v-model="exceptionSearch" type="search" maxlength="128" aria-label="查找异常单据与物料" placeholder="物料 / 单据 / 更正原因 / 仓位" /></form><form v-else-if="showInventorySearch" class="fabric-header-search" role="search" @submit.prevent="inventorySearchSubmitted++"><input ref="inventorySearchInput" :id="inventorySearchId" name="inventory_q" v-model="inventorySearch" type="search" maxlength="128" aria-label="查找库存物料与单据" placeholder="物料 / 单据 / 来源单位 / 缸号" /></form><form v-else-if="receiptSearchView || showMasterSearch" class="fabric-header-search" role="search" @submit.prevent="searchSubmitted++"><input ref="purchaseSearchInput" v-model="purchaseSearch" type="search" maxlength="128" :aria-label="showMasterSearch ? '查找基础资料' : receiptSearchView === 'history' ? '查找实际入库记录' : '查找采购明细'" :placeholder="showMasterSearch ? '编码 / 名称 / 规格 / 仓库 / 仓位' : receiptSearchView === 'history' ? '采购单 / 送货依据 / 物料 / 供应商' : '采购单 / 生产单 / 款号 / 物料 / 供应商'" /></form></template>
    <RouterView v-slot="{ Component }"><component :is="Component" :key="route.path" :remembered-view="sectionViews[route.path]" @view-change="rememberView" /></RouterView>
    <template #overlay>
      <WarehouseGuide v-if="semi" v-model:open="guideOpen" :warehouse="warehouse" />
      <FabricUsageGuide v-else-if="guideOpen" @close="closeFabricGuide" @navigate="openFabricGuideDestination" />
    </template>
  </WarehouseWorkbench>
</template>
