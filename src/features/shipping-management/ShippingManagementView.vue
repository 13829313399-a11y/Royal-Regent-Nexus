<script setup lang="ts">
import { computed, defineAsyncComponent, h, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import {
  AlertTriangle,
  ArrowLeft,
  Building2,
  Factory,
  CalendarClock,
  ClipboardCheck,
  ClipboardList,
  FileText,
  Mail,
  Package,
  RotateCcw,
  Ship,
  Tags,
} from '@lucide/vue'
import AccountMenu from '@/components/layout/AccountMenu.vue'
import { getFactoryScopedRoute } from '@/data/enterpriseMock'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import ShippingOrderWorkspace from './ShippingOrderWorkspace.vue'
import ShippingLinks from './ShippingLinks.vue'
import type { LinkedMail, ShipmentModule } from '@/api/shippingMail'
import ShipmentManagementPanel from './ShipmentManagementPanel.vue'
import ShippingEmailImportPanel from './ShippingEmailImportPanel.vue'
import ShippingCodeMappingPanel from './ShippingCodeMappingPanel.vue'
import ShippingSoSchedulePanel from './ShippingSoSchedulePanel.vue'
import ShippingTruckSheetPanel from './ShippingTruckSchedulePanel.vue'
import ShippingProductHistoryPanel from './ShippingProductHistoryPanel.vue'
import ShippingFactoryMappingPanel from './ShippingFactoryMappingPanel.vue'
import ShippingGuideActions from './ShippingGuideActions.vue'
import { isShippingFactory, SHIPPING_FACTORY_IDS, shippingFactoryProfiles } from './contracts'
import { clearPackingLines } from './packingImportQueue'

type ShippingPage = 'email' | 'orders' | 'shipments' | 'so' | 'truck' | 'supplement' | 'customs' | 'codes' | 'master' | 'factory' | 'daily' | 'bills' | 'pallets'
type MailSheetSource = { factoryId: string; taskId: string; revision: number }

const route = useRoute()
const router = useRouter()
const appStore = useAppStore()
const auth = useAuthStore()

const menu = [
  { id: 'email', label: '邮件导入', icon: Mail, page: 'email' },
  { id: 'orders', label: '工厂排期单', icon: ClipboardList, page: 'orders' },
  { id: 'codes', label: '货号映射', icon: Tags, page: 'codes' },
  { id: 'vendor', label: '工厂映射', icon: Factory, page: 'factory' },
  { id: 'shipments', label: '出货单管理', icon: FileText, page: 'shipments' },
  { id: 'pallet', label: '卡板统计', icon: Package, page: 'pallets' },
  { id: 'container', label: '找提单/核对', icon: ClipboardCheck, page: 'bills' },
] as const

// An unsupported context must never inherit a production factory's editor, data or drafts.
const factoryId = computed(() => appStore.activeFactory.id)
const visibleMenu = computed(() => menu.filter(item => item.page !== 'shipments' || factoryId.value === 'huaxing'))
const authorizedFactories = computed(() => SHIPPING_FACTORY_IDS.filter(id => auth.can('shipping:read', id)))
const profile = computed(() => {
  const id = factoryId.value
  return isShippingFactory(id) && authorizedFactories.value.includes(id) ? shippingFactoryProfiles[id] : null
})
const departmentRoute = computed(() =>
  getFactoryScopedRoute(profile.value ? '/modules/shipping' : '/', factoryId.value),
)

function normalizePage(value: unknown): ShippingPage {
  if (value === 'shipments' && factoryId.value === 'huaxing') return 'shipments'
  if (value === 'orders' || value === 'tasks') return 'orders'
  if (value === 'so' || value === 'loading' || value === 'zuru') return 'so'
  if (value === 'truck') return 'truck'
  if (value === 'supplement') return 'supplement'
  if (value === 'customs') return 'customs'
  if (value === 'codes') return 'codes'
  if (value === 'master') return 'master'
  if (value === 'factory') return 'factory'
  if (value === 'daily') return 'daily'
  if (value === 'bills') return 'bills'
  if (value === 'pallets') return 'pallets'
  return 'email'
}

const activePage = ref<ShippingPage>(normalizePage(route.query.tab))
const editorScope = computed(() => `${auth.currentUser?.id ?? ''}:${factoryId.value}`)

// Loading a direct SO link must not wait for unrelated tabs. Retry only the
// selected panel so an open cabinet or truck draft stays in KeepAlive.
const panelAttempt = ref(0)
const panelKey = computed(() => `${editorScope.value}:${panelAttempt.value}`)
const panelOptions = {
  timeout: 15000,
  loadingComponent: () => h('p', { role: 'status', class: 'p-4 text-slate-600' }, '正在加载船务资料…'),
  errorComponent: () => h('div', { role: 'alert', class: 'flex flex-wrap items-center gap-3 rounded-xl bg-white p-4' }, [
    '当前页面加载失败，请重试。',
    h('button', {
      type: 'button', class: 'rounded-lg bg-emerald-800 px-3 py-2 text-white',
      onClick: () => { panelAttempt.value++ },
    }, '重新加载当前页'),
  ]),
}
const ShippingSupplementPanel = defineAsyncComponent({ ...panelOptions, loader: () => import('./ShippingSupplementPanel.vue') })
const ShippingCustomsPanel = defineAsyncComponent({ ...panelOptions, loader: () => import('./ShippingCustomsPanel.vue') })
const ShippingMasterDataPanel = defineAsyncComponent({ ...panelOptions, loader: () => import('./ShippingMasterDataPanel.vue') })
const ShippingBillManagementPanel = defineAsyncComponent({ ...panelOptions, loader: () => import('./ShippingBillManagementPanel.vue') })
const ShippingPalletStatsPanel = defineAsyncComponent({ ...panelOptions, loader: () => import('./ShippingPalletStatsPanel.vue') })
let mailRevision = 0
const mailSheetSource = ref<MailSheetSource & { page: 'so' | 'truck' }>()
const mailScheduleSource = ref<{ factoryId: string; taskIds: string[] }>()
const initialScheduleTaskIds = computed(() => mailScheduleSource.value?.factoryId === factoryId.value
  ? mailScheduleSource.value.taskIds : undefined)
const initialSheetMail = computed(() => mailSheetSource.value?.factoryId === factoryId.value
  && mailSheetSource.value.page === activePage.value ? mailSheetSource.value : undefined)
const links = ref<InstanceType<typeof ShippingLinks>>()
const mailPanel = ref<InstanceType<typeof ShippingEmailImportPanel>>()
const orderPanel = ref<InstanceType<typeof ShippingOrderWorkspace>>()
const shipmentPanel = ref<InstanceType<typeof ShipmentManagementPanel>>()

function showScheduleStart() {
  if (window.scrollY || window.scrollX) window.scrollTo({ top: 0, left: 0, behavior: 'instant' })
}

// Reset on entry, before the rows arrive. Searching and refreshing keep the reader's position.
watch(orderPanel, panel => {
  if (panel) showScheduleStart()
}, { flush: 'post' })

async function openLinkedMail(mail: Pick<LinkedMail, 'batchId' | 'id'> & { factoryId?: string }) {
  if (mail.factoryId && mail.factoryId !== factoryId.value) return
  const scope = editorScope.value
  if (activePage.value !== 'email') setPage('email')
  await nextTick()
  if (scope === editorScope.value) await mailPanel.value?.openBatch(mail.batchId, mail.id)
}
async function openLinkedShipment(id: string, module: ShipmentModule) {
  const scope = editorScope.value
  if (activePage.value !== 'shipments') setPage('shipments')
  await nextTick()
  if (scope === editorScope.value) shipmentPanel.value?.focusShipment(id, module)
}
const feedback = ref('')
let feedbackTimer: ReturnType<typeof setTimeout> | undefined

const activeMenuId = computed(() => {
  if (activePage.value === 'shipments') return 'shipments'
  if (activePage.value === 'orders' || activePage.value === 'so' || activePage.value === 'truck' || activePage.value === 'supplement' || activePage.value === 'customs') return 'orders'
  if (activePage.value === 'codes') return 'codes'
  if (activePage.value === 'master' || activePage.value === 'factory') return 'vendor'
  if (activePage.value === 'daily') return 'daily'
  if (activePage.value === 'bills') return 'container'
  if (activePage.value === 'pallets') return 'pallet'
  return 'email'
})

function setPage(page: ShippingPage) {
  activePage.value = page
  mailSheetSource.value = undefined
  mailScheduleSource.value = undefined
  void router.replace({ query: { ...route.query, tab: page === 'email' ? undefined : page, sheet: undefined } })
}

function openMailModule(page: 'so' | 'truck' | 'supplement' | 'customs', taskId?: string) {
  setPage(page)
  if (taskId && (page === 'so' || page === 'truck')) {
    mailSheetSource.value = { factoryId: factoryId.value, page, taskId, revision: ++mailRevision }
  }
}

function openMailSchedule(taskIds: string[]) {
  if (activePage.value === 'orders' && orderPanel.value) {
    orderPanel.value.focusSchedules(taskIds)
    showScheduleStart()
    return
  }
  setPage('orders')
  mailScheduleSource.value = { factoryId: factoryId.value, taskIds }
}

function onMenu(id: string) {
  const item = visibleMenu.value.find((entry) => entry.id === id)
  if (!item || !item.page) return
  if (item.page === 'orders' && activePage.value === 'orders') showScheduleStart()
  setPage(item.page)
}

function notify(message: string) {
  feedback.value = message
  clearTimeout(feedbackTimer)
  feedbackTimer = setTimeout(() => { feedback.value = '' }, 5000)
}

watch(factoryId, () => { feedback.value = '' })
watch(editorScope, () => {
  mailSheetSource.value = undefined
  mailScheduleSource.value = undefined
  clearPackingLines()
}, { flush: 'sync' })

/** 船务工作区自带的厂区切换：与全局厂区选择共用 app store，不跨厂合并数据。 */
function switchFactoryById(value: string) {
  if (!isShippingFactory(value) || !authorizedFactories.value.includes(value) || value === factoryId.value) return
  // The router commits the factory after navigation guards. editorScope then clears the old draft links.
  const tab = activePage.value === 'shipments' ? undefined : route.query.tab
  void router.replace({ query: { ...route.query, factory: value, tab, sheet: undefined } })
}

function switchFactory(event: Event) {
  const select = event.target as HTMLSelectElement
  switchFactoryById(select.value)
  select.value = profile.value ? factoryId.value : ''
}

watch(factoryId, () => {
  if (activePage.value === 'shipments' || route.query.tab === 'shipments') {
    activePage.value = normalizePage(route.query.tab)
  }
})

watch(() => route.query.tab, tab => {
  activePage.value = normalizePage(tab)
  if (mailSheetSource.value?.page !== activePage.value) mailSheetSource.value = undefined
  if (activePage.value !== 'orders') mailScheduleSource.value = undefined
})

onBeforeUnmount(() => {
  clearTimeout(feedbackTimer)
  clearPackingLines()
})
</script>

<template>
  <main class="min-h-screen bg-[#eef4ef] text-[13px] leading-relaxed text-slate-900">
    <header class="sticky top-0 z-40 border-b border-slate-200 bg-white/95 backdrop-blur">
      <div class="mx-auto flex max-w-[1720px] flex-wrap items-center gap-2 px-4 py-2.5 sm:px-5 lg:gap-3">
        <RouterLink
          :to="departmentRoute"
          class="inline-flex h-9 shrink-0 items-center gap-2 whitespace-nowrap rounded-lg border border-slate-200 bg-white px-3 text-[12px] font-semibold text-slate-600 transition hover:border-slate-300 hover:text-slate-950"
        >
          <ArrowLeft class="size-4" aria-hidden="true" />
          <span>{{ profile ? '船务部' : '首页' }}</span>
        </RouterLink>

        <div class="flex min-w-0 items-center gap-2.5 max-md:flex-1">
          <span class="hidden h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-slate-900 text-white min-[360px]:flex">
            <Ship class="size-5" aria-hidden="true" />
          </span>
          <div class="min-w-0">
            <h1 class="truncate text-[19px] font-bold leading-tight">船务管理</h1>
            <div class="truncate text-[11px] text-slate-600"><span class="hidden lg:inline">Shipping Operations · </span>订舱 / 排期 / 单证</div>
          </div>
        </div>

        <div class="ml-auto flex flex-wrap items-center gap-2 max-md:order-last max-md:w-full max-sm:justify-between max-sm:gap-1">
          <ShippingGuideActions v-if="profile" :key="editorScope" :factory-id="factoryId" @notify="notify" />
          <label
            v-if="isShippingFactory(factoryId) && authorizedFactories.length"
            class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-1.5 text-[12px] font-medium text-slate-600 lg:px-2.5"
          >
            <Building2 class="size-4" aria-hidden="true" />
            <span class="sr-only lg:not-sr-only lg:text-slate-500">当前厂区</span>
            <select
              :value="profile ? factoryId : ''"
              aria-label="切换厂区"
              class="h-7 cursor-pointer rounded-md bg-transparent pr-1 text-[12px] font-semibold text-slate-800 outline-none focus-visible:ring-2 focus-visible:ring-teal-700"
              @change="switchFactory"
            >
              <option v-if="!profile" value="" disabled>选择授权厂区</option>
              <option v-for="id in authorizedFactories" :key="id" :value="id">
                {{ shippingFactoryProfiles[id].label }}
              </option>
            </select>
          </label>
          <span
            v-else
            class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-1.5 text-[12px] font-medium text-slate-600 lg:px-2.5"
          >
            <Building2 class="size-4" aria-hidden="true" />
            当前厂区：{{ appStore.activeFactory.shortName }}
          </span>
          <span v-if="profile && activePage !== 'bills' && activePage !== 'shipments'" class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-amber-200 bg-amber-50 px-1.5 text-[11px] font-semibold text-amber-800 lg:px-2.5">
            <AlertTriangle class="hidden size-3.5 min-[380px]:block" aria-hidden="true" />
            含示例数据
          </span>
        </div>
        <AccountMenu />
      </div>
    </header>

    <div class="mx-auto max-w-[1720px] px-4 pb-12 pt-4 sm:px-5">
      <div
        v-if="feedback"
        class="mb-4 flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-[12px] font-semibold text-emerald-900"
        role="status"
        aria-live="polite"
      >
        <RotateCcw class="size-4 shrink-0" aria-hidden="true" />{{ feedback }}
      </div>

      <div v-if="profile" class="flex flex-col gap-3 lg:flex-row lg:items-start">
        <aside class="shrink-0 rounded-xl bg-[#04291f] p-2 text-emerald-100/80 lg:sticky lg:top-20 lg:h-[calc(100vh-6rem)] lg:w-[220px] lg:overflow-y-auto" aria-label="船务系统菜单">
          <div class="mb-1 hidden items-center justify-center gap-2 px-2 py-2 text-white lg:flex">
            <Mail class="size-5" aria-hidden="true" />
            <span class="text-xl font-bold">船务管理</span>
          </div>
          <nav class="grid grid-cols-2 gap-1 min-[380px]:grid-cols-3 sm:grid-cols-4 lg:block lg:space-y-0.5" aria-label="船务功能">
            <button
              v-for="item in visibleMenu"
              :key="item.id"
              type="button"
              class="flex min-w-0 items-center justify-center gap-1 whitespace-nowrap rounded-lg px-1 py-2 text-left text-[12px] font-medium transition focus-visible:outline-2 focus-visible:outline-white lg:w-full lg:justify-start lg:gap-2 lg:px-2.5"
              :class="[
                activeMenuId === item.id ? 'bg-emerald-200 text-emerald-950' : 'text-emerald-100/80 hover:bg-white/10 hover:text-white',
                visibleMenu.length % 2 === 1 && 'max-sm:last:col-span-full',
              ]"
              :aria-current="activeMenuId === item.id ? 'page' : undefined"
              @click="onMenu(item.id)"
            >
              <component :is="item.icon" class="size-4 shrink-0" aria-hidden="true" />
              <span class="truncate">{{ item.label }}</span>
            </button>
          </nav>
        </aside>

        <!-- 切厂或切换账号时，同时销毁所有草稿、已选文件和历史列表。 -->
        <div :key="editorScope" class="min-w-0 flex-1">
          <ShippingLinks v-if="['email', 'orders'].includes(activePage)" ref="links" :key="editorScope + activePage"
            :factory-id="factoryId" :show-issues="false"
            @mail="openLinkedMail" @schedule="openMailSchedule" @shipment="openLinkedShipment" />
          <KeepAlive :key="editorScope">
            <ShippingSoSchedulePanel v-if="activePage === 'so'" :factory-id="factoryId" :initial-cabinet-task-id="initialSheetMail?.taskId" :initial-cabinet-task-revision="initialSheetMail?.revision" @review-mail="openLinkedMail" @notify="notify" @back="setPage('orders')" />
            <ShippingTruckSheetPanel v-else-if="activePage === 'truck'" :factory-id="factoryId" :initial-task-id="initialSheetMail?.taskId" :initial-task-revision="initialSheetMail?.revision" @review-mail="openLinkedMail" @notify="notify" @back="setPage('orders')" />
          </KeepAlive>
          <section v-if="activePage === 'email'" aria-label="邮件导入">
            <ShippingEmailImportPanel ref="mailPanel" :key="editorScope" @view-links="links?.open($event)"
              :factory-id="factoryId" :authorized-factories="authorizedFactories"
              @notify="notify" @open-module="openMailModule" @open-schedule="openMailSchedule" @select-factory="switchFactoryById" />
          </section>
          <section v-else-if="activePage === 'daily'" aria-label="一键出货">
            <ShippingProductHistoryPanel :factory-id="factoryId" @notify="notify" />
          </section>
          <section v-else-if="activePage === 'supplement'" aria-label="补料单">
            <ShippingSupplementPanel :key="panelKey" :factory-id="factoryId" :can-rename="auth.can('shipping:write', factoryId) && auth.can('shipping:read', factoryId)" @notify="notify" @back="setPage('orders')" />
          </section>
          <section v-else-if="activePage === 'customs'" aria-label="通关一体化资料">
            <ShippingCustomsPanel :key="panelKey" :factory-id="factoryId" @notify="notify" @back="setPage('orders')" />
          </section>
          <section v-else-if="activePage === 'bills'" aria-label="提单管理">
            <ShippingBillManagementPanel :key="panelKey" :factory-id="factoryId" @open-mail="setPage('email')" />
          </section>
          <section v-else-if="activePage === 'pallets'" aria-label="卡板统计">
            <ShippingPalletStatsPanel :key="panelKey" :factory-id="factoryId" :authorized-factories="authorizedFactories" @notify="notify" />
          </section>
          <section v-else-if="activePage === 'codes'" aria-label="货号映射">
            <ShippingCodeMappingPanel :key="factoryId" :factory-id="factoryId" @notify="notify" />
          </section>
          <ShipmentManagementPanel ref="shipmentPanel" v-else-if="activePage === 'shipments' && factoryId === 'huaxing'" :key="editorScope" :factory-id="factoryId" @notify="notify" />
          <section v-else-if="activePage === 'orders'" aria-label="工厂排期单">
            <ShippingOrderWorkspace ref="orderPanel" :key="editorScope" @view-links="links?.open($event)" :profile="profile" :initial-task-ids="initialScheduleTaskIds"
              :mapping-user-id="auth.can('shipping:read', factoryId) && auth.can('shipping:write', factoryId) ? auth.currentUser?.id : undefined"
              @notify="notify" @open-so-sheet="setPage('so')" @open-truck-sheet="setPage('truck')" @open-supplement="setPage('supplement')" />
          </section>
          <section v-else-if="activePage === 'factory'" aria-label="工厂映射管理">
            <ShippingFactoryMappingPanel :key="editorScope" :profile="profile" @notify="notify" />
          </section>
          <section v-else-if="activePage === 'master'" aria-label="基础资料">
            <ShippingMasterDataPanel :key="panelKey" :profile="profile" />
          </section>
        </div>
      </div>

      <section v-else class="rounded-xl border border-dashed border-slate-300 bg-white px-6 py-16 text-center">
        <span class="mx-auto flex size-12 items-center justify-center rounded-2xl bg-slate-100 text-slate-500">
          <Ship class="size-6" aria-hidden="true" />
        </span>
        <template v-if="isShippingFactory(factoryId)">
          <h2 class="mt-4 text-lg font-semibold text-slate-950">当前账号没有{{ appStore.activeFactory.shortName }}的船务权限</h2>
          <p class="mt-2 text-[12px] text-slate-500">{{ authorizedFactories.length ? '请在上方切换到已授权的厂区。' : '请联系管理员核对船务职位及授权厂区。' }}</p>
        </template>
        <template v-else>
          <h2 class="mt-4 text-lg font-semibold text-slate-950">{{ appStore.activeFactory.shortName }} 暂未开通船务管理</h2>
          <p class="mx-auto mt-2 max-w-xl text-[12px] leading-5 text-slate-500">
            船务管理目前仅对华兴、华登、华康 A、华康 B、华康 D 开放。
          </p>
        </template>
        <RouterLink
          :to="departmentRoute"
          class="mt-5 inline-flex h-9 items-center gap-2 rounded-lg bg-teal-700 px-4 text-[12px] font-semibold text-white transition hover:bg-teal-800"
        >
          <ArrowLeft class="size-4" aria-hidden="true" />返回首页
        </RouterLink>
      </section>
    </div>
  </main>
</template>
