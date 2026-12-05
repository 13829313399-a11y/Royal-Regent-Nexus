<script setup lang="ts">
import { computed, defineAsyncComponent, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { useRoute, useRouter, RouterLink, onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import ShopFloor from '@/features/injection-planning/ShopFloor.vue'
import ProductionHistory from '@/features/injection-planning/ProductionHistory.vue'
import DailyWorkspace from '@/features/injection-planning/DailyWorkspace.vue'
import MasterPanel from '@/features/injection-planning/MasterPanel.vue'
import ImportPanel from '@/features/injection-planning/ImportPanel.vue'
import OpeningLedger from '@/features/injection-planning/OpeningLedger.vue'
import {
  ArrowLeft,
  Factory,
  ChevronDown,
  PanelsTopLeft,
  UserRound,
  ShieldCheck,
  Activity,
  RadioTower,
  RefreshCw,
  LockKeyhole,
  CalendarDays,
  ChartGantt,
  Workflow,
  LogOut,
  GitCompareArrows,
  ClipboardList,
  Boxes,
  FileInput,
  BookOpen,
  ListChecks,
  History,
} from '@lucide/vue'
import axios from 'axios'
import { useAuthStore } from '@/stores/auth'
import { useAppStore } from '@/stores/app'
import { planningApi, type Access, type PlanningApi } from '@/api/injectionPlanning'
import {
  availableViews,
  factoryNames,
  isPlanningFactory,
  landingView,
  planningFactories,
  viewTitles,
  type WorkView,
  type DayView,
} from '@/features/injection-planning/navigation'
import '@/features/injection-planning/workstation.css'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { registerFactoryChangeGuard } from '@/lib/factoryChangeGuard'

const ReadinessDesk = defineAsyncComponent(() => import('@/features/injection-planning/ReadinessDesk.vue'))
const OptimizationCenter = defineAsyncComponent(() => import('@/features/injection-planning/OptimizationCenter.vue'))
const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
useAppStore().setActiveDepartment('production')
const raw = computed(() => route.query.factory)
const access = shallowRef<Access>()
const api = shallowRef<PlanningApi>()
const error = ref('')
const loading = ref(false)
const retry = ref(0)
const dirty = ref(false)
const views = computed(() => availableViews(access.value?.actions ?? [], access.value?.optimizer_enabled === true, access.value?.readiness_enabled === true))
const home = computed(() => landingView(views.value, access.value?.actions ?? []))
const activeTab = computed<WorkView | undefined>(() => {
  const view = route.query.view
  if (view === undefined) return home.value
  return views.value.find((tab) => tab === view)
})
const dayView = computed<DayView | undefined>(() => {
  const v = activeTab.value
  return v === 'schedule' || v === 'shifts' || v === 'plan' || v === 'gantt' ? v : undefined
})
const icons = {
  plan: CalendarDays,
  gantt: ChartGantt,
  optimizer: Workflow,
  schedule: GitCompareArrows,
  shifts: ClipboardList,
  master: Boxes,
  imports: FileInput,
  ledger: BookOpen,
  history: History,
  board: RadioTower,
  readiness: ListChecks,
}
const factoryLabel = computed(() => (isPlanningFactory(raw.value) ? factoryNames[raw.value] : '选择厂区'))
const userName = computed(() => auth.currentUser?.display_name || auth.currentUser?.username || '当前账号')
const station = ref<HTMLElement>()
function focusContent() {
  const heading = [...(station.value?.querySelectorAll<HTMLElement>('h2') ?? [])].find(
    (el) => el.getClientRects().length,
  )
  heading?.setAttribute('tabindex', '-1')
  heading?.focus()
}
const factoryMenu = ref<HTMLDetailsElement>()
const accountMenu = ref<HTMLDetailsElement>()
function closeMenus() {
  if (factoryMenu.value) factoryMenu.value.open = false
  if (accountMenu.value) accountMenu.value.open = false
}
watch(() => route.fullPath, closeMenus)
const locationFor = (view: WorkView) => ({ path: route.path, query: { ...route.query, view } })
function switchView(view: WorkView) {
  if (views.value.includes(view)) void router.push(locationFor(view))
}
const optimizerSaving=ref(false)
const discard = () => !optimizerSaving.value && (!dirty.value || window.confirm('放弃本厂尚未保存的修改并离开？'))
const generation = ref(getAuthenticationGeneration())
const sessionBoundary = () => {
  generation.value = getAuthenticationGeneration()
}
window.addEventListener('auth-session-boundary-changed', sessionBoundary)
const removeFactoryGuard = registerFactoryChangeGuard(() => {
  if (!discard()) return false
  dirty.value = false
  return true
})
const loggingOut = ref(false)
async function logout() {
  if (loggingOut.value || !discard()) return
  dirty.value = false
  loggingOut.value = true
  try {
    await auth.logout()
  } catch {
    auth.clearSession()
  } finally {
    await router.replace({ name: 'login', query: { logged_out: '1' } })
    loggingOut.value = false
  }
}
function guardReload(event: BeforeUnloadEvent) {
  if (dirty.value) {
    event.preventDefault()
    event.returnValue = ''
  }
}
window.addEventListener('beforeunload', guardReload)
onBeforeUnmount(() => {
  window.removeEventListener('beforeunload', guardReload)
  window.removeEventListener('auth-session-boundary-changed', sessionBoundary)
  removeFactoryGuard()
})
const accessIdentity = computed(() => {
  const identity = auth.currentUser?.identity
  return JSON.stringify([
    auth.currentUser?.id,
    auth.authorizationVersion,
    auth.authzMode,
    identity?.employment_epoch,
    identity?.identity_version,
    identity?.effective_context_key,
    auth.grants,
    auth.effectiveAccess,
    generation.value,
  ])
})
onBeforeRouteLeave(discard)
onBeforeRouteUpdate((to, from) => {
  if (to.query.factory === from.query.factory && to.query.view === from.query.view) return true
  if (!discard()) return false
  dirty.value = false
  return true
})
watch(
  [raw, accessIdentity, retry],
  async ([factory], _, cleanup) => {
    const controller = new AbortController()
    cleanup(() => controller.abort())
    access.value = undefined
    optimizerSaving.value = false
    dirty.value = false
    api.value = undefined
    error.value = ''
    loading.value = false
    if (!isPlanningFactory(factory)) {
      error.value = '请选择华兴、华康 A、华康 B 或华登的独立入口。'
      return
    }
    if (!auth.currentUser?.id) {
      error.value = '请登录后进入工作区。'
      return
    }
    loading.value = true
    const client = planningApi(factory, controller.signal, () => retry.value++)
    try {
      const result = await client.get<Access>('/access')
      if (controller.signal.aborted) return
      if (result.factory_id !== factory) {
        error.value = '响应厂区不一致，请重新核验。'
        return
      }
      access.value = result
      api.value = client
    } catch (e) {
      if (!controller.signal.aborted)
        error.value =
          axios.isAxiosError(e) && e.response?.status === 403
            ? '当前账号没有本厂查看权限。'
            : '无法读取厂区权限，请重试。'
    } finally {
      if (!controller.signal.aborted) loading.value = false
    }
  },
  { immediate: true, flush: 'sync' },
)
</script>
<template>
  <main ref="station" class="inj-station" aria-labelledby="planning-title" @keydown.esc="closeMenus">
    <a class="station-skip" href="#planning-title" @click.prevent="focusContent">跳到当前工作区</a>
    <header class="station-bar">
      <RouterLink
        class="station-back"
        :to="{ path: '/modules/production', query: isPlanningFactory(raw) ? { factory: raw } : {} }"
        aria-label="返回生产部"
      >
        <ArrowLeft :size="16" /><span>生产部</span>
      </RouterLink>
      <div class="station-brand">
        <span class="station-mark" aria-hidden="true"><i /><i /><i /></span>
        <h1 id="planning-title" data-route-motion-anchor>注塑排产中枢</h1>
      </div>
      <details
        ref="factoryMenu"
        class="station-menu factory-menu"
        @toggle="factoryMenu?.open && accountMenu && (accountMenu.open = false)"
      >
        <summary><Factory :size="15" />{{ factoryLabel }}<ChevronDown :size="13" /></summary>
        <div class="station-pop">
          <strong>生产厂区</strong>
          <RouterLink
            v-for="id in planningFactories"
            :key="id"
            :to="{ path: route.path, query: { factory: id } }"
            :aria-current="raw === id ? 'true' : undefined"
            @click="closeMenus"
            >{{ factoryNames[id] }}</RouterLink
          >
        </div>
      </details>
      <nav v-if="access?.enabled && api" class="station-nav" aria-label="注塑生产工作区">
        <RouterLink
          v-for="v in views"
          :key="v"
          :to="locationFor(v)"
          :aria-current="activeTab === v ? 'page' : undefined"
        >
          <component :is="icons[v]" :size="15" />{{ viewTitles[v] }}
        </RouterLink>
      </nav>
      <details
        ref="accountMenu"
        class="station-menu account-menu"
        @toggle="accountMenu?.open && factoryMenu && (factoryMenu.open = false)"
      >
        <summary :aria-label="userName + '的账号与权限'">
          <UserRound :size="15" /><span>{{ userName }}</span
          ><ChevronDown :size="13" />
        </summary>
        <div class="station-pop account-pop">
          <strong>{{ userName }}</strong
          ><span><ShieldCheck :size="15" /> {{ factoryLabel }}岗位权限</span>
          <p>
            {{
              access?.enabled
                ? views.map((v) => viewTitles[v]).join('、') || '当前无可用视图'
                : '本厂工作区尚不可用'
            }}
          </p>
          <button class="account-exit" :disabled="loggingOut" @click="logout">
            <LogOut :size="14" />{{ loggingOut ? '正在退出…' : '退出登录' }}
          </button>
        </div>
      </details>
    </header>
    <div v-if="loading" role="status" class="station-status">
      <Activity />
      <div>
        <h2>正在核验厂区权限</h2>
        <p>{{ factoryLabel }}</p>
      </div>
    </div>
    <div v-else-if="error" role="alert" class="station-status">
      <LockKeyhole />
      <div>
        <h2>暂时无法进入工作区</h2>
        <p>{{ error }}</p>
        <button @click="retry++"><RefreshCw :size="14" />重新核验</button>
      </div>
    </div>
    <section v-else-if="access && !access.enabled" class="station-status">
      <Factory />
      <div>
        <h2>{{ factoryLabel }} · 待启用</h2>
        <p>本厂接管尚未启用。</p>
      </div>
    </section>
    <template v-else-if="access && api">
      <div v-if="!activeTab" class="station-status" role="alert">
        <PanelsTopLeft />
        <div>
          <h2>此视图不可用</h2>
          <p>请检查链接或选择本厂已授权的视图。</p>
          <button v-if="home" @click="switchView(home)">返回可用工作区</button>
        </div>
      </div>
      <DailyWorkspace
        v-else-if="dayView"
        :api="api"
        :actions="access.actions"
        :view="dayView"
        :initial-plan="dayView === 'schedule' && typeof route.query.draft === 'string' ? route.query.draft : undefined"
        :initial-demand="dayView === 'schedule' && typeof route.query.demand === 'string' ? route.query.demand : undefined"
        @navigate="switchView"
        @dirty="dirty = $event"
      />
      <OptimizationCenter v-else-if="activeTab === 'optimizer'" :api="api" :actions="access.actions"
        @dirty="dirty = $event" @saving="optimizerSaving = $event" @draft="(id,demand) => router.push({ path: route.path, query: { ...route.query, view: 'schedule', draft: id, demand } })" />
      <ReadinessDesk v-else-if="activeTab === 'readiness'" :api="api" :actions="access.actions" :identity="accessIdentity"
        :factory-label="factoryLabel" :template-available="access.readiness_template_available === true"
        @dirty="dirty = $event" @saving="optimizerSaving = $event" />
      <ShopFloor v-else-if="activeTab === 'board'" :api="api" />
      <ProductionHistory v-else-if="activeTab === 'history'" :api="api" :actions="access.actions" />
      <ImportPanel
        v-else-if="activeTab === 'imports'"
        :initial-batch="typeof route.query.batch === 'string' ? route.query.batch : undefined"
        :initial-row="typeof route.query.row === 'string' ? route.query.row : undefined"
        :api="api"
        :actions="access.actions"
        @dirty="dirty = $event"
      />
      <OpeningLedger
        v-else-if="activeTab === 'ledger'"
        :api="api"
        :actions="access.actions"
        @dirty="dirty = $event"
      />
      <MasterPanel
        v-else-if="activeTab === 'master'"
        :initial-kind="typeof route.query.kind === 'string' ? route.query.kind : undefined"
        :initial-id="typeof route.query.source === 'string' ? route.query.source : undefined"
        :initial-version="Number(route.query.ver)||undefined"
        :api="api"
        :actions="access.actions"
        @dirty="dirty = $event"
      />
    </template>
  </main>
</template>
