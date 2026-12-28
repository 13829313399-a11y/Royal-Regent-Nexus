<script setup lang="ts">
import { computed, provide, reactive, ref, useId, watch } from 'vue'
import { RouterView, RouterLink, useRoute, useRouter, onBeforeRouteUpdate } from 'vue-router'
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
import './semi-presentation.css'
import { purchaseSearchKey } from './purchaseSearch'
import { inventorySearchKey, exceptionSearchKey, activitySearchKey, monthlySearchKey } from './inventorySearch'
import { useAuthStore } from '@/stores/auth'
import { hasSemiLog } from './semiLogReturn'
import { semiSearchKey } from './semiPresentation'
const props = defineProps<{ warehouse: WarehouseWorkspace }>()
const route = useRoute()
const router = useRouter()
const sectionViews = reactive<Record<string, string>>({})
const semi = computed(() => props.warehouse.id === 'semi-finished-warehouse')
const auth=useAuthStore()
const deniedSemi = computed(() => semi.value && !auth.can('semi_operations:read', WAREHOUSE_FACTORY, 'pmc-warehouse'))
// A routine session refresh replaces the profile object. Preserve active
// work until the actual operator, grants or effective job context changes.
const semiSearch = ref('')
const semiAccess = computed(() => semi.value ? JSON.stringify([
  auth.currentUser?.id, auth.authorizationVersion, auth.currentUser?.identity?.effective_context_key,
]) : '')
watch(semiAccess, () => { semiSearch.value = '' })
const returnLog=computed(()=>semi.value&&typeof route.query.log_return_row==='string'&&hasSemiLog({
  owner:auth.currentUser?.id,authorization:auth.authorizationVersion,factory:route.query.factory,
  context:auth.currentUser?.identity?.effective_context_key,
}))
provide(semiSearchKey, semiSearch)
const semiSearchView = computed(() => String(route.query.view ?? (route.path.endsWith('/receipts') ? 'pending' : sectionViews[route.path])))
const semiPlaceholder = computed(() => {
  if (route.path.endsWith('/overview')) return '待办原单 / 产品 / 对方'
  if (route.path.endsWith('/activity')) return '原单号 / 产品 / 经办人 / 原因'
  switch (semiSearchView.value) {
    case 'items': return route.query.master_lane === 'states' ? '状态编码 / 状态名称' : '产品编码 / 名称 / 款号 / 部位'
    case 'units': return '单位编码 / 名称 / 别名'
    case 'partners': return route.query.master_lane === 'quotes' && !route.query.master_ids && !route.query.master_unresolved &&
      (auth.can('semi_operations:master', WAREHOUSE_FACTORY, 'pmc-warehouse') || auth.can('semi_operations:correct', WAREHOUSE_FACTORY, 'pmc-warehouse'))
      ? '加工厂 / 产品编码 / 工序 / 状态' : '单位编码 / 名称 / 类型 / 联系人'
    case 'locations': return '仓库 / 仓位 / 编号'
    case 'stock':
    case 'holds': return '仓位 / 批号 / 原单号 / 产品'
    case 'pending-issues': return '领料单号 / 产品 / 生产单 / 领用方'
    case 'rework': return '原单号 / 产品 / 批号 / 仓位'
    case 'differences':
      if (route.query.review_lane === 'reversals' || route.query.record || route.query.record_seq) return '原单号 / 产品 / 原因'
      return route.query.review_lane === 'attributions' ? '原单号 / 产品 / 生产单' : '原单号 / 申请人 / 产品 / 原因'
    case 'processing': return '加工单号 / 产品 / 加工方 / 生产单'
    case 'history': return '入库单号 / 产品 / 生产单 / 交接方'
    case 'movements': return '原单号 / 产品 / 生产单 / 往来方'
    case 'packaging': return '交接单号 / 产品 / 生产单'
    default: return '放产单号 / 产品 / 生产单 / 合同号'
  }
})
const showSemiSearch = computed(() => {
  if (!semi.value || deniedSemi.value || route.path.endsWith('/closing') || (route.query.view==='processing'&&typeof route.query.task_focus==='string'&&!!route.query.task_focus)) return false
  const view = route.query.view ?? (route.path.endsWith('/receipts') ? 'pending' : sectionViews[route.path])
  return !['import-review', 'opening', 'stocktake'].includes(String(view))
})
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
watch([() => route.path, semiSearchView, () => route.query.review_lane, () => route.query.master_lane], () => {
  if (semi.value) semiSearch.value = ''
})
const receiptSearchView = computed(() => {
  if (props.warehouse.id !== 'fabric-warehouse' || !route.path.endsWith('/receipts')) return ''
  const requested = route.query.view === undefined ? sectionViews[route.path] : route.query.view
  const views = props.warehouse.sections.find(section => section.path === 'receipts')?.views ?? []
  const active = views.some(view => view.id === requested) ? requested : 'pending'
  return active === 'history' ? 'history' : active === 'pending' || (active === 'import-review' && ['all', 'returned'].includes(String(route.query.source))) ? 'purchase' : ''
})
const guideOpen = ref(false)
let guideTrigger: HTMLElement | undefined
function openGuide() {
  guideTrigger = document.activeElement instanceof HTMLElement ? document.activeElement : undefined
  guideOpen.value = true
}
watch(guideOpen, open => {
  if (open) return
  if (guideTrigger?.isConnected) guideTrigger.focus({ preventScroll: true })
  guideTrigger = undefined
}, {flush: 'post'})
const masterPlaceholder = computed(() => {
  if (route.query.view === 'customers') return '输入客户名称，回车查找'
  if (route.query.view === 'recipients') return '部门 / 班组 / 实际去向'
  if (route.query.view === 'reasons') return '常用原因 / 分类 / 适用业务'
  return '编码 / 名称 / 规格 / 仓库 / 仓位'
})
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
  <WarehouseWorkbench v-if="validFactory" :class="{ 'semi-warehouse-presentation': semi, 'fabric-warehouse-presentation': warehouse.id === 'fabric-warehouse', 'fabric-receiving-workbench': warehouse.id === 'fabric-warehouse' && (route.path.endsWith('/receipts') || showMasterSearch || showInventorySearch || showExceptionSearch || showActivitySearch || showMonthlySearch) }" :title="warehouse.title" :description="warehouse.summary" factory-label="华康 C" :guide-help-id="warehouse.id === 'fabric-warehouse' ? 'fabric-warehouse.guide' : undefined" :home="home" :active-path="route.path" :sections="deniedSemi ? [] : sections" :workspaces="workspaces" @guide="openGuide">
    <template #search><form v-if="showSemiSearch" class="fabric-header-search" role="search" @submit.prevent><input v-model="semiSearch" type="search" maxlength="128" aria-label="搜索半成品仓" :placeholder="semiPlaceholder" /></form><form v-else-if="showMonthlySearch" class="fabric-header-search" role="search" @submit.prevent="monthlySearchSubmitted++"><input v-model="monthlySearch" type="search" maxlength="128" aria-label="查找月结对账记录" :placeholder="monthlySearchPlaceholder" /></form><form v-else-if="showActivitySearch" class="fabric-header-search" role="search" @submit.prevent="activitySearchSubmitted++"><input v-model="activitySearch" type="search" maxlength="128" aria-label="查找布料仓操作日志" placeholder="物料 / 单据 / 经办人 / 原因" /></form><form v-else-if="showExceptionSearch" class="fabric-header-search" role="search" @submit.prevent="exceptionSearchSubmitted++"><input v-model="exceptionSearch" type="search" maxlength="128" aria-label="查找异常单据与物料" placeholder="物料 / 单据 / 更正原因 / 仓位" /></form><form v-else-if="showInventorySearch" class="fabric-header-search" role="search" @submit.prevent="inventorySearchSubmitted++"><input ref="inventorySearchInput" :id="inventorySearchId" name="inventory_q" v-model="inventorySearch" type="search" maxlength="128" :aria-label="spoolView ? '查找线筒往来与流水' : '查找库存物料与单据'" :placeholder="spoolView ? '供应商 / 领用方 / 物料编号 / 凭证号' : '物料 / 单据 / 来源单位 / 缸号'" /></form><form v-else-if="receiptSearchView || showMasterSearch" class="fabric-header-search" role="search" @submit.prevent="searchSubmitted++"><input ref="purchaseSearchInput" v-model="purchaseSearch" type="search" maxlength="128" :aria-label="showMasterSearch ? '查找基础资料' : receiptSearchView === 'history' ? '查找实际入库记录' : '查找采购明细'" :placeholder="showMasterSearch ? masterPlaceholder : receiptSearchView === 'history' ? '采购单 / 送货依据 / 物料 / 供应商' : '采购单 / 生产单 / 款号 / 物料 / 供应商'" /></form></template>
    <section v-if="deniedSemi" class="semi-access-notice" aria-labelledby="semi-access-title">
      <h1 id="semi-access-title">当前账号无权查看华康 C 半成品仓</h1>
      <p>请核对登录账号和所属厂区。需要查询这里的单据时，请联系仓库主管确认权限。</p>
      <RouterLink :to="home">返回仓管首页</RouterLink>
    </section>
    <template v-else>
    <RouterLink v-if="returnLog" class="semi-source-link" :to="{path:warehousePath(warehouse,'activity'),query:{factory:WAREHOUSE_FACTORY,view:'all'}}">返回操作日志 ↗</RouterLink>
    <RouterView v-slot="{ Component }"><component :is="Component" :key="route.path + semiAccess" :remembered-view="sectionViews[route.path]" @view-change="rememberView" /></RouterView>
    </template>
    <template #overlay><WarehouseGuide v-model:open="guideOpen" :warehouse="warehouse" :remembered-view="sectionViews[route.path]" /></template>
  </WarehouseWorkbench>
</template>
