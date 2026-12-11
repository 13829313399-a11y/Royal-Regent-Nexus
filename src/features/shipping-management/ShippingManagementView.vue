<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import {
  AlertTriangle,
  ArrowLeft,
  BookOpen,
  Building2,
  Factory,
  CalendarClock,
  ClipboardCheck,
  ClipboardList,
  Mail,
  Package,
  RotateCcw,
  Ship,
  Tags,
} from '@lucide/vue'
import AccountMenu from '@/components/layout/AccountMenu.vue'
import { getFactoryScopedRoute } from '@/data/enterpriseMock'
import { useAppStore } from '@/stores/app'
import { openShippingGuide, shippingGuideDownloadUrl } from '@/api/shippingMail'
import { getApiErrorMessage } from '@/lib/http'
import { useAuthStore } from '@/stores/auth'
import ShippingOrderWorkspace from './ShippingOrderWorkspace.vue'
import ShippingEmailImportPanel from './ShippingEmailImportPanel.vue'
import ShippingCodeMappingPanel from './ShippingCodeMappingPanel.vue'
import ShippingSoSchedulePanel from './ShippingSoSchedulePanel.vue'
import ShippingTruckSheetPanel from './ShippingTruckSchedulePanel.vue'
import ShippingSupplementPanel from './ShippingSupplementPanel.vue'
import ShippingCustomsPanel from './ShippingCustomsPanel.vue'
import ShippingProductHistoryPanel from './ShippingProductHistoryPanel.vue'
import ShippingMasterDataPanel from './ShippingMasterDataPanel.vue'
import ShippingFactoryMappingPanel from './ShippingFactoryMappingPanel.vue'
import ShippingBillManagementPanel from './ShippingBillManagementPanel.vue'
import ShippingDownloadLocation from './ShippingDownloadLocation.vue'
import ShippingPalletStatsPanel from './ShippingPalletStatsPanel.vue'
import { isShippingFactory, SHIPPING_FACTORY_IDS, shippingFactoryProfiles, supportsW217 } from './contracts'
import { clearPackingLines } from './packingImportQueue'

type ShippingPage = 'email' | 'orders' | 'so' | 'truck' | 'supplement' | 'customs' | 'codes' | 'master' | 'factory' | 'daily' | 'bills' | 'pallets'
type SoSheet = 'cabinet' | 'w217'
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
  { id: 'pallet', label: '卡板统计', icon: Package, page: 'pallets' },
  { id: 'container', label: '找提单/核对', icon: ClipboardCheck, page: 'bills' },
] as const

const factoryId = computed(() => appStore.activeProductionFactory.id)
const localGuide = ['127.0.0.1', 'localhost', '[::1]'].includes(window.location.hostname)
const canEditGuide = computed(() => localGuide && auth.can('shipping:write', factoryId.value))
const openingGuide = ref(false)
const requestedFactoryId = computed(() => appStore.activeFactory.id)
const profile = computed(() => (isShippingFactory(requestedFactoryId.value) ? shippingFactoryProfiles[requestedFactoryId.value] : null))
const departmentRoute = computed(() => getFactoryScopedRoute('/modules/pmc-warehouse', factoryId.value))

function normalizePage(value: unknown): ShippingPage {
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
const preferW217 = ref(activePage.value === 'so' && route.query.sheet === 'w217' && supportsW217(factoryId.value))
const lastSoSheet = ref<SoSheet>(preferW217.value ? 'w217' : 'cabinet')
const editorScope = computed(() => `${auth.currentUser?.id ?? ''}:${factoryId.value}`)
let mailRevision = 0
const w217MailSource = ref<MailSheetSource>()
const initialW217Mail = computed(() => w217MailSource.value?.factoryId === factoryId.value ? w217MailSource.value : undefined)
const mailSheetSource = ref<MailSheetSource & { page: 'so' | 'truck' }>()
const mailScheduleSource = ref<{ factoryId: string; taskIds: string[] }>()
const initialScheduleTaskIds = computed(() => mailScheduleSource.value?.factoryId === factoryId.value
  ? mailScheduleSource.value.taskIds : undefined)
const initialSheetMail = computed(() => mailSheetSource.value?.factoryId === factoryId.value
  && mailSheetSource.value.page === activePage.value ? mailSheetSource.value : undefined)
const feedback = ref('')
let feedbackTimer: ReturnType<typeof setTimeout> | undefined

const activeMenuId = computed(() => {
  if (activePage.value === 'orders' || activePage.value === 'so' || activePage.value === 'truck' || activePage.value === 'supplement' || activePage.value === 'customs') return 'orders'
  if (activePage.value === 'codes') return 'codes'
  if (activePage.value === 'master' || activePage.value === 'factory') return 'vendor'
  if (activePage.value === 'daily') return 'daily'
  if (activePage.value === 'bills') return 'container'
  if (activePage.value === 'pallets') return 'pallet'
  return 'email'
})

function setPage(page: ShippingPage, soSheet: SoSheet = 'cabinet') {
  activePage.value = page
  preferW217.value = page === 'so' && soSheet === 'w217' && supportsW217(factoryId.value)
  if (page === 'so') lastSoSheet.value = preferW217.value ? 'w217' : 'cabinet'
  w217MailSource.value = undefined
  mailSheetSource.value = undefined
  mailScheduleSource.value = undefined
  void router.replace({ query: { ...route.query, tab: page === 'email' ? undefined : page, sheet: preferW217.value ? 'w217' : undefined } })
}

function openMailModule(page: 'so' | 'truck' | 'supplement' | 'customs', taskId?: string) {
  setPage(page)
  if (taskId && (page === 'so' || page === 'truck')) {
    mailSheetSource.value = { factoryId: factoryId.value, page, taskId, revision: ++mailRevision }
  }
}

function openMailSchedule(taskIds: string[]) {
  setPage('orders')
  mailScheduleSource.value = { factoryId: factoryId.value, taskIds }
}

function selectSoSheet(sheet: SoSheet) {
  preferW217.value = sheet === 'w217' && supportsW217(factoryId.value)
  lastSoSheet.value = preferW217.value ? 'w217' : 'cabinet'
  void router.replace({ query: { ...route.query, tab: 'so', sheet: preferW217.value ? 'w217' : undefined } })
}

function openW217(taskId?: string) {
  if (!supportsW217(factoryId.value)) return
  setPage('so', 'w217')
  w217MailSource.value = taskId ? { factoryId: factoryId.value, taskId, revision: ++mailRevision } : undefined
}

function onMenu(id: string) {
  const item = menu.find((entry) => entry.id === id)
  if (!item || !item.page) return
  setPage(item.page)
}

function notify(message: string) {
  feedback.value = message
  clearTimeout(feedbackTimer)
  feedbackTimer = setTimeout(() => { feedback.value = '' }, 5000)
}

async function editGuide() {
  if (!canEditGuide.value || openingGuide.value) return
  openingGuide.value = true
  try {
    const { filename } = await openShippingGuide(factoryId.value)
    notify(`已请求打开《${filename}》，编辑后按 Ctrl+S 保存原文件。`)
  } catch (error) {
    notify(getApiErrorMessage(error))
  } finally {
    openingGuide.value = false
  }
}

watch(factoryId, () => { feedback.value = '' })
watch(editorScope, () => {
  lastSoSheet.value = activePage.value === 'so' && preferW217.value && supportsW217(factoryId.value) ? 'w217' : 'cabinet'
  w217MailSource.value = undefined
  mailSheetSource.value = undefined
  mailScheduleSource.value = undefined
  clearPackingLines()
}, { flush: 'sync' })

/** 船务工作区自带的厂区切换：与全局厂区选择共用 app store，不跨厂合并数据。 */
function switchFactoryById(value: string) {
  if (!isShippingFactory(value) || value === factoryId.value) return
  preferW217.value = false
  w217MailSource.value = undefined
  mailSheetSource.value = undefined
  appStore.setActiveFactory(value)
  void router.replace({ query: { ...route.query, factory: value, sheet: undefined } })
}

function switchFactory(event: Event) {
  switchFactoryById((event.target as HTMLSelectElement).value)
}

watch([() => route.query.tab, () => route.query.sheet], ([tab, sheet]) => {
  activePage.value = normalizePage(tab)
  preferW217.value = activePage.value === 'so' && sheet === 'w217' && supportsW217(factoryId.value)
  if (activePage.value === 'so') lastSoSheet.value = preferW217.value ? 'w217' : 'cabinet'
  if (activePage.value !== 'so') w217MailSource.value = undefined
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
      <div class="mx-auto flex max-w-[1720px] flex-wrap items-center gap-3 px-4 py-2.5 sm:px-5">
        <RouterLink
          :to="departmentRoute"
          class="inline-flex h-9 shrink-0 items-center gap-2 whitespace-nowrap rounded-lg border border-slate-200 bg-white px-3 text-[12px] font-semibold text-slate-600 transition hover:border-slate-300 hover:text-slate-950"
        >
          <ArrowLeft class="size-4" aria-hidden="true" />
          <span class="hidden sm:inline">PMC / 仓管模块</span>
          <span class="sm:hidden">模块中心</span>
        </RouterLink>

        <div class="flex min-w-0 items-center gap-2.5">
          <span class="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-slate-900 text-white">
            <Ship class="size-5" aria-hidden="true" />
          </span>
          <div class="min-w-0">
            <h1 class="truncate text-[19px] font-bold leading-tight">船务管理</h1>
            <div class="truncate text-[11px] text-slate-400">Shipping Operations · 订舱 / 走柜 / 交仓 / 回写</div>
          </div>
        </div>

        <div class="ml-auto flex flex-wrap items-center gap-2">
          <ShippingDownloadLocation v-if="profile" />
          <component
            :is="canEditGuide ? 'button' : 'a'"
            v-if="profile"
            :type="canEditGuide ? 'button' : undefined"
            :href="canEditGuide ? undefined : shippingGuideDownloadUrl(factoryId)"
            :disabled="canEditGuide && openingGuide"
            :title="canEditGuide ? '打开船务指南，编辑后按 Ctrl+S 保存' : '下载最新版船务指南'"
            @click="editGuide"
            class="inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg border border-slate-200 bg-white px-2.5 text-[12px] font-semibold text-slate-700 hover:border-teal-300 hover:text-teal-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-600"
          >
            <BookOpen class="size-4" aria-hidden="true" />
            {{ openingGuide ? '正在打开…' : '船务指南' }}
          </component>
          <label
            v-if="profile"
            class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 text-[12px] font-medium text-slate-600"
          >
            <Building2 class="size-4" aria-hidden="true" />
            <span class="text-slate-500">当前厂区</span>
            <select
              :value="factoryId"
              aria-label="切换厂区"
              class="h-7 cursor-pointer rounded-md bg-transparent pr-1 text-[12px] font-semibold text-slate-800 outline-none focus-visible:ring-2 focus-visible:ring-teal-500/30"
              @change="switchFactory"
            >
              <option v-for="id in SHIPPING_FACTORY_IDS" :key="id" :value="id">
                {{ shippingFactoryProfiles[id].label }}
              </option>
            </select>
          </label>
          <span
            v-else
            class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 text-[12px] font-medium text-slate-600"
          >
            <Building2 class="size-4" aria-hidden="true" />
            当前厂区：{{ appStore.activeFactory.shortName }}
          </span>
          <span v-if="activePage !== 'bills'" class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-amber-200 bg-amber-50 px-2.5 text-[11px] font-semibold text-amber-800">
            <AlertTriangle class="size-3.5" aria-hidden="true" />
            界面预览 · 示例数据
          </span>
          <AccountMenu />
        </div>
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
          <div class="flex items-center gap-2 px-2 py-1.5 text-white">
            <Mail class="size-4" aria-hidden="true" />
            <span class="text-[15px] font-bold">船务管理</span>
          </div>
          <nav class="flex gap-1 overflow-x-auto pb-1 lg:block lg:space-y-0.5 lg:overflow-visible lg:pb-0">
            <button
              v-for="item in menu"
              :key="item.id"
              type="button"
              class="flex shrink-0 items-center gap-2 whitespace-nowrap rounded-lg px-2.5 py-2 text-left text-[12px] font-medium transition lg:w-full"
              :class="activeMenuId === item.id ? 'bg-emerald-200 text-emerald-950' : 'text-emerald-100/80 hover:bg-white/10 hover:text-white'"
              :aria-current="activeMenuId === item.id ? 'page' : undefined"
              @click="onMenu(item.id)"
            >
              <component :is="item.icon" class="size-4 shrink-0" aria-hidden="true" />
              <span class="truncate">{{ item.label }}</span>
            </button>
          </nav>
        </aside>

        <div class="min-w-0 flex-1">
          <KeepAlive :key="editorScope">
            <ShippingSoSchedulePanel v-if="activePage === 'so'" :factory-id="factoryId" :prefer-w217="preferW217" :initial-mail-task-id="initialW217Mail?.taskId" :initial-mail-revision="initialW217Mail?.revision" :initial-cabinet-task-id="initialSheetMail?.taskId" :initial-cabinet-task-revision="initialSheetMail?.revision" @notify="notify" @back="setPage('orders')" @select-sheet="selectSoSheet" />
            <ShippingTruckSheetPanel v-else-if="activePage === 'truck'" :factory-id="factoryId" :initial-task-id="initialSheetMail?.taskId" :initial-task-revision="initialSheetMail?.revision" @notify="notify" @back="setPage('orders')" />
          </KeepAlive>
          <section v-if="activePage === 'email'" aria-label="邮件导入">
            <ShippingEmailImportPanel :key="editorScope" :factory-id="factoryId" @notify="notify" @open-module="openMailModule" @open-w217="openW217" @open-schedule="openMailSchedule" @select-factory="switchFactoryById" />
          </section>
          <section v-else-if="activePage === 'daily'" aria-label="一键出货">
            <ShippingProductHistoryPanel :factory-id="factoryId" @notify="notify" />
          </section>
          <section v-else-if="activePage === 'supplement'" aria-label="补料单">
            <ShippingSupplementPanel :key="editorScope" :factory-id="factoryId" @notify="notify" @back="setPage('orders')" />
          </section>
          <section v-else-if="activePage === 'customs'" aria-label="通关一体化资料">
            <ShippingCustomsPanel :factory-id="factoryId" @notify="notify" @back="setPage('orders')" />
          </section>
          <section v-else-if="activePage === 'bills'" aria-label="提单管理">
            <ShippingBillManagementPanel :key="factoryId" :factory-id="factoryId" @open-mail="setPage('email')" />
          </section>
          <section v-else-if="activePage === 'pallets'" aria-label="卡板统计">
            <ShippingPalletStatsPanel :factory-id="factoryId" @notify="notify" />
          </section>
          <section v-else-if="activePage === 'codes'" aria-label="货号映射">
            <ShippingCodeMappingPanel :key="factoryId" :factory-id="factoryId" @notify="notify" />
          </section>
          <section v-else-if="activePage === 'orders'" aria-label="出货单管理">
            <ShippingOrderWorkspace :key="factoryId" :profile="profile" :initial-task-ids="initialScheduleTaskIds" @notify="notify" @open-so-sheet="setPage('so', lastSoSheet)" @open-truck-sheet="setPage('truck')" @open-supplement="setPage('supplement')" />
          </section>
          <section v-else-if="activePage === 'factory'" aria-label="工厂映射管理">
            <ShippingFactoryMappingPanel :profile="profile" />
          </section>
          <section v-else-if="activePage === 'master'" aria-label="基础资料">
            <ShippingMasterDataPanel :profile="profile" />
          </section>
        </div>
      </div>

      <section v-else class="rounded-xl border border-dashed border-slate-300 bg-white px-6 py-16 text-center">
        <span class="mx-auto flex size-12 items-center justify-center rounded-2xl bg-slate-100 text-slate-500">
          <Ship class="size-6" aria-hidden="true" />
        </span>
        <h2 class="mt-4 text-lg font-semibold text-slate-950">{{ appStore.activeFactory.shortName }} 暂未开通船务管理</h2>
        <p class="mx-auto mt-2 max-w-xl text-[12px] leading-5 text-slate-500">
          船务管理目前只对华兴、华登、华康 A、华康 B、华康 D 开放；其他厂区不显示入口。
          如需开通，请联系船务与系统管理员。
        </p>
        <RouterLink
          :to="departmentRoute"
          class="mt-5 inline-flex h-9 items-center gap-2 rounded-lg bg-teal-700 px-4 text-[12px] font-semibold text-white transition hover:bg-teal-800"
        >
          <ArrowLeft class="size-4" aria-hidden="true" />返回 PMC / 仓管模块中心
        </RouterLink>
      </section>
    </div>
  </main>
</template>
