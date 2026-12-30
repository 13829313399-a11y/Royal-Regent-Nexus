<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowLeft, Bell, BookOpen, ChevronDown, Menu, RefreshCw, TriangleAlert } from '@lucide/vue'
import Button from '@/components/ui/button/Button.vue'
import MaritimeBadge from '@/features/indonesia-shipping/MaritimeBadge.vue'
import ShippingGuide from '@/features/indonesia-shipping/ShippingGuide.vue'
import FactoryConcourse from '@/features/indonesia-shipping/FactoryConcourse.vue'
import ConnectionStage from '@/features/indonesia-shipping/ConnectionStage.vue'
import { factoryContexts, type FactoryContextId } from '@/data/enterpriseMock'
import { http } from '@/lib/http'
import { createRandomUuid } from '@/lib/randomUuid'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import { registerShippingNavigationGuard } from '@/features/indonesia-shipping/navigationGuard'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import {
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogOverlay,
  AlertDialogPortal,
  AlertDialogRoot,
  AlertDialogTitle,
} from 'reka-ui'

const app = useAppStore()
const auth = useAuthStore()
const router = useRouter()
const ready = ref(false)
const loading = ref(false)
const error = ref('')
const revision = ref(0)
const frame = ref<HTMLIFrameElement | null>(null)
const menuTrigger = ref<HTMLButtonElement | null>(null)
let menuFocusRequested = false
const toolbarReady = ref(false)
const alertsEnabled = ref(false)
const alertCount = ref(0)
const revealed = ref(false)
const loaded = ref(false)
let curtainTimer: ReturnType<typeof setTimeout> | undefined
let toolbarId = ''
function sendToolbar(action: 'connect' | 'alerts' | 'menu') {
  if (!ready.value || !frame.value?.contentWindow) return
  if (action === 'menu') menuFocusRequested = true
  frame.value.contentWindow.postMessage(
    { type: 'nexus-shipping-toolbar', action, id: toolbarId, factory: factory.value },
    window.location.origin,
  )
}
const authenticationGeneration = ref(getAuthenticationGeneration())
function sessionBoundary() {
  authenticationGeneration.value = getAuthenticationGeneration()
}
window.addEventListener('auth-session-boundary-changed', sessionBoundary)
let draftState = { dirty: false, pending: false }
const leaveDialog = ref<'dirty' | 'pending' | null>(null)
let leavePromise: Promise<boolean> | null = null
let resolveLeave: ((value: boolean) => void) | null = null
let leaveTrigger: HTMLElement | null = null
function restoreLeaveFocus(event: Event) {
  if (leaveTrigger?.isConnected) {
    event.preventDefault()
    leaveTrigger.focus({ preventScroll: true })
  }
  leaveTrigger = null
}
function finishLeave(value: boolean) {
  leaveDialog.value = null
  resolveLeave?.(value && !draftState.pending)
  resolveLeave = null
  leavePromise = null
}
function canLeave() {
  if (!draftState.pending && !draftState.dirty) return true
  if (leavePromise) return leavePromise
  leaveTrigger = document.activeElement instanceof HTMLElement ? document.activeElement : null
  leaveDialog.value = draftState.pending ? 'pending' : 'dirty'
  leavePromise = new Promise((resolve) => {
    resolveLeave = resolve
  })
  return leavePromise
}
function receiveState(event: MessageEvent) {
  if (
    !ready.value ||
    !event.source ||
    event.origin !== window.location.origin ||
    event.source !== frame.value?.contentWindow
  )
    return
  if (event.data?.type === 'nexus-shipping-navigation') {
    draftState = { dirty: event.data.dirty === true, pending: event.data.pending === true }
    if (leaveDialog.value && draftState.pending) leaveDialog.value = 'pending'
  } else if (ready.value && event.data?.factory === factory.value) {
    if (event.data.type === 'nexus-shipping-toolbar-ready') sendToolbar('connect')
    if (event.data.type === 'nexus-shipping-toolbar-state' && event.data.id === toolbarId) {
      toolbarReady.value = event.data.active !== false
      if (!toolbarReady.value) menuFocusRequested = false
      if (event.data.returnFocus === 'menu' && menuFocusRequested) {
        menuFocusRequested = false
        if (document.activeElement === frame.value || document.activeElement === menuTrigger.value)
          menuTrigger.value?.focus({ preventScroll: true })
      }
      alertsEnabled.value = toolbarReady.value && event.data.alertsEnabled === true
      alertCount.value =
        alertsEnabled.value && Number.isSafeInteger(event.data.count) && event.data.count > 0
          ? event.data.count
          : 0
    }
  }
}
window.addEventListener('message', receiveState)
const unregisterGuard = registerShippingNavigationGuard(canLeave)
onBeforeUnmount(() => {
  ++generation
  clearTimeout(curtainTimer)
  finishLeave(false)
  unregisterGuard()
  window.removeEventListener('message', receiveState)
  window.removeEventListener('auth-session-boundary-changed', sessionBoundary)
})
let generation = 0
const factory = computed(() => app.activeFactoryId)
const frameUrl = computed(() => `/api/indonesia-shipping/${encodeURIComponent(factory.value)}/app/shipments`)
const contextKey = computed(() =>
  JSON.stringify([
    factory.value,
    auth.isAuthenticated,
    auth.currentUser?.id,
    auth.authorizationVersion,
    authenticationGeneration.value,
    auth.currentUser?.identity?.employment_epoch,
    auth.currentUser?.identity?.identity_version,
    auth.currentUser?.identity?.effective_context_key,
  ]),
)

async function connect() {
  const current = ++generation
  clearTimeout(curtainTimer)
  revealed.value = false
  loaded.value = false
  ready.value = false
  toolbarId = ''
  menuFocusRequested = false
  toolbarReady.value = false
  alertsEnabled.value = false
  alertCount.value = 0
  finishLeave(false)
  draftState = { dirty: false, pending: false }
  error.value = ''
  loading.value = false
  if (factory.value === 'group' || !auth.isAuthenticated) return
  loading.value = true
  try {
    toolbarId = createRandomUuid()
    await http.get(`/indonesia-shipping/${encodeURIComponent(factory.value)}/status`, { timeout: 20000 })
    if (current === generation) {
      ready.value = true
      revision.value++
      curtainTimer = setTimeout(() => {
        if (current === generation) revealed.value = true
      }, 8000)
    }
  } catch (cause: any) {
    if (current === generation)
      error.value = cause?.response?.data?.detail || '印尼走货工作区暂时无法连接，请稍后重试。'
  } finally {
    if (current === generation) loading.value = false
  }
}
function selectFactory(value: FactoryContextId) {
  return router.replace({ query: { ...router.currentRoute.value.query, factory: value } })
}
async function chooseFactory(event: Event) {
  const select = event.target as HTMLSelectElement
  await selectFactory(select.value as FactoryContextId)
  select.value = factory.value
}
function frameLoaded(event: Event) {
  if (!ready.value || event.target !== frame.value) return
  clearTimeout(curtainTimer)
  loaded.value = true
  revealed.value = true
  sendToolbar('connect')
}
const stateLabel = computed(() =>
  factory.value === 'group'
    ? '待选厂区'
    : loading.value
      ? '核验中'
      : !ready.value
        ? '未连接'
        : toolbarReady.value
          ? '已连接'
          : loaded.value
            ? '已载入'
            : '等待载入',
)
const back = () => router.push({ path: '/modules/sales-business', query: { factory: factory.value } })
async function reconnect() {
  if (await canLeave()) void connect()
}
watch(contextKey, connect, { immediate: true, flush: 'sync' })
</script>

<template>
  <main class="indonesia-shipping-workspace">
    <header class="shipping-header">
      <button
        v-if="ready"
        class="helm-btn shipping-menu-toggle"
        ref="menuTrigger"
        aria-label="工作区菜单"
        :disabled="!toolbarReady"
        @click="sendToolbar('menu')"
      >
        <Menu />菜单
      </button>
      <button class="helm-btn helm-back" @click="back"><ArrowLeft />返回业务部</button>
      <div class="shipping-heading">
        <MaritimeBadge />
        <div class="identity">
          <h1>印尼走货明细</h1>
          <div class="subtitle">
            <b>{{ app.activeFactory?.name }}</b
            ><span class="operator" :title="auth.currentUser?.display_name"
              >操作人 · {{ auth.currentUser?.display_name || '未登录' }}</span
            ><span class="link-lamp" :class="{ online: toolbarReady }">{{ stateLabel }}</span>
          </div>
        </div>
        <ShippingGuide :key="contextKey">
          <button type="button" class="helm-btn shipping-guide-trigger"><BookOpen aria-hidden="true" />使用教程</button>
        </ShippingGuide>
      </div>
      <label class="shipping-factory"
        ><span>厂区</span
        ><select id="nexus-shipping-factory" name="factory" :value="factory" aria-label="印尼走货厂区" @change="chooseFactory">
          <option v-for="item in factoryContexts" :key="item.id" :value="item.id">{{ item.name }}</option></select
        ><ChevronDown :size="13"
      /></label>
      <button
        v-if="ready && alertsEnabled"
        class="helm-btn"
        :class="{ 'has-alerts': alertCount > 0 }"
        @click="sendToolbar('alerts')"
      >
        <Bell />物料提醒
        <span v-if="alertCount" class="alert-count" aria-live="polite">{{
          alertCount > 99 ? '99+' : alertCount
        }}</span>
      </button>
      <button class="helm-btn reconnect" :disabled="loading" @click="reconnect">
        <RefreshCw :class="{ spinning: loading }" />重新连接
      </button>
    </header>
    <FactoryConcourse v-if="factory === 'group'" @choose="selectFactory" />
    <ConnectionStage
      v-else-if="!ready"
      :name="app.activeFactory?.name || ''"
      :mode="loading ? 'checking' : 'error'"
      :error="error"
      @retry="reconnect"
      @back="back"
    />
    <div v-else class="frame-port">
      <iframe
        ref="frame"
        :key="`${contextKey}:${revision}`"
        :src="frameUrl"
        class="shipping-frame"
        :class="{ revealed }"
        :inert="revealed ? undefined : true"
        title="印尼走货明细完整工作区"
        referrerpolicy="same-origin"
        @load="frameLoaded"
      />
      <Transition name="curtain"
        ><ConnectionStage v-if="!revealed" class="curtain" mode="mounting" :name="app.activeFactory?.name || ''"
      /></Transition>
    </div>
    <AlertDialogRoot :open="leaveDialog !== null" @update:open="!$event && finishLeave(false)">
      <AlertDialogPortal
        ><AlertDialogOverlay class="shipping-leave-overlay" /><AlertDialogContent
          class="shipping-leave-dialog"
          @close-auto-focus="restoreLeaveFocus"
        >
          <div class="warning-mark"><TriangleAlert :size="22" /></div>
          <AlertDialogTitle>{{
            leaveDialog === 'pending' ? '操作正在提交' : '离开当前工作区？'
          }}</AlertDialogTitle>
          <AlertDialogDescription>{{
            leaveDialog === 'pending'
              ? '请等待当前操作完成后再切换厂区或页面。'
              : '当前有修改或编辑窗口尚未关闭。离开会放弃尚未保存的内容，已经保存的资料会保留。'
          }}</AlertDialogDescription>
          <footer>
            <Button v-if="leaveDialog === 'dirty'" variant="outline" @click="finishLeave(true)"
              >不保存并离开</Button
            >
            <AlertDialogCancel as-child
              ><Button @click="finishLeave(false)">继续留在工作区</Button></AlertDialogCancel
            >
          </footer>
        </AlertDialogContent></AlertDialogPortal
      >
    </AlertDialogRoot>
  </main>
</template>
<style scoped src="../features/indonesia-shipping/host.css"></style>
