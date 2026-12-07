<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink, RouterView, useRoute, onBeforeRouteUpdate } from 'vue-router'
import { ArrowLeft, Building2, LayoutDashboard, History, CalendarRange, ClipboardCheck, Boxes, CalendarCheck2, Settings2, Calculator } from '@lucide/vue'
import AccountMenu from '@/components/layout/AccountMenu.vue'
import CuttingAcceptanceNotice from './CuttingAcceptanceNotice.vue'
import { Button } from '@/components/ui/button'
import SectionPanel from '@/components/common/SectionPanel.vue'
import { CUTTING_BASE, CUTTING_FACTORY, CUTTING_MAIN_WORKSPACES, cuttingMainWorkspace, isCuttingFactory } from './navigation'
import { guardCuttingFactory } from './routes'
import { cuttingApi, type Access } from './api'
import './workspace.css'
import { trackCuttingWrites } from './workspaceRefresh'
import { scheduleWorkbenchQuery } from './location'
const stopTrackingWrites = trackCuttingWrites()

const route = useRoute()
const planningPath=`${CUTTING_BASE}/planning`
const planningKeyword=ref<string>()
watch(()=>route.fullPath,()=>{planningKeyword.value=undefined},{flush:'sync'})
const planningListeners={'planning-query-applied':(keyword:string)=>{planningKeyword.value=keyword}}
const main=ref<HTMLElement>()
watch(()=>route.path,()=>main.value?.scrollTo?.({top:0,left:0}),{flush:'post'})
const logoUrl = '/brand/huadeng_group_dynamic_logo_topbar.svg'
const samplesAllowed = ref(false)
const samplePermissions = ref<string[]>([])
const validFactory = computed(() => isCuttingFactory(route.query.factory))
const icons = { LayoutDashboard, History, CalendarRange, ClipboardCheck, Boxes, CalendarCheck2, Settings2, Calculator }
const productionRoute = { path: '/modules/production', query: { factory: CUTTING_FACTORY } }
const compactLabels:Record<string,string> = { dashboard:'工作台', materials:'库存', closing:'月结', master:'资料', activity:'日志' }
// Parent beforeEnter does not run for query-only or sibling navigation.
onBeforeRouteUpdate(guardCuttingFactory)
const authorizationEpoch = ref(0), verifying = ref(true), denied = ref(false), authorizationError = ref('')
const authorizationAlert = ref<HTMLElement>(), focusCleanups = new Set<() => void>()
let accessFingerprint: string | undefined, accessGeneration = 0, alive = true
const fingerprint = (value: Access) => JSON.stringify({ ...value, permissions: [...value.permissions].sort() })
async function revalidate(event?: Event) {
  const ticket = ++accessGeneration
  let restoreFocus = event instanceof MouseEvent && event.detail === 0 && event.currentTarget === document.activeElement
  const cancelFocus = () => { restoreFocus = false }
  const cancelOnTab = (e: KeyboardEvent) => { if (e.key === 'Tab') cancelFocus() }
  const cleanupFocus = () => {
    document.removeEventListener('focusin', cancelFocus); document.removeEventListener('pointerdown', cancelFocus); document.removeEventListener('keydown', cancelOnTab)
    focusCleanups.delete(cleanupFocus)
  }
  if (restoreFocus) {
    document.addEventListener('focusin', cancelFocus); document.addEventListener('pointerdown', cancelFocus); document.addEventListener('keydown', cancelOnTab)
    focusCleanups.add(cleanupFocus)
  }
  verifying.value = true; authorizationError.value = ''
  samplesAllowed.value = false
  samplePermissions.value = []
  try {
    const rights = await cuttingApi.access()
    const current = fingerprint(rights)
    if (!alive || ticket !== accessGeneration) return
    if (accessFingerprint !== undefined && current !== accessFingerprint) authorizationEpoch.value++
    accessFingerprint = current; denied.value = false
    samplesAllowed.value = rights.enabled && rights.permissions.includes('read')
    samplePermissions.value = [...rights.permissions]
  } catch (error) {
    if (!alive || ticket !== accessGeneration) return
    const status = (error as { response?: { status?: number } }).response?.status
    if (status === 401 || status === 403) {
      denied.value = true; authorizationEpoch.value++; accessFingerprint = undefined
      authorizationError.value = '当前账号已无权访问裁床工作区，旧表单已清除。请重新登录或联系授权负责人。'
    } else authorizationError.value = denied.value
      ? '暂时无法核验裁床权限，旧工作区已清除，尚未恢复访问。请恢复网络后重试，或联系授权负责人。'
      : accessFingerprint !== undefined
        ? '暂时无法核验裁床权限，填写已保留；重新核验成功后可继续。'
        : '暂时无法核验裁床权限，工作区尚未开放。请恢复网络后重试。'
  } finally {
    if (alive && ticket === accessGeneration) { verifying.value = false; await nextTick() }
    cleanupFocus()
    if (restoreFocus && alive && ticket === accessGeneration && document.activeElement === document.body) {
      const target = authorizationError.value ? authorizationAlert.value?.querySelector<HTMLButtonElement>('button') : main.value
      target?.focus({ preventScroll: true })
    }
  }
}
function sessionBoundary() {
  planningKeyword.value=undefined
  denied.value = true; authorizationEpoch.value++; accessFingerprint = undefined
  void revalidate()
}
onMounted(() => {
  window.addEventListener('authorization-context-changed', revalidate)
  window.addEventListener('cutting-authorization-recheck', revalidate)
  window.addEventListener('auth-session-boundary-changed', sessionBoundary)
  void revalidate()
})
onBeforeUnmount(() => {
  stopTrackingWrites()
  alive = false; accessGeneration++
  for (const cleanup of focusCleanups) cleanup()
  window.removeEventListener('authorization-context-changed', revalidate)
  window.removeEventListener('cutting-authorization-recheck', revalidate)
  window.removeEventListener('auth-session-boundary-changed', sessionBoundary)
})
</script>

<template>
  <div v-if="validFactory" class="cutting-shell" :class="{'cutting-shell-stock':cuttingMainWorkspace(route.path)==='materials'}">
    <a class="cutting-skip" href="#cutting-main">跳到工作区内容</a>
    <header class="cutting-header">
      <CuttingAcceptanceNotice :show-samples="samplesAllowed" :permissions="samplePermissions" />
      <div class="cutting-header-identity">
        <Button as-child variant="outline" size="icon-lg" class="cutting-back">
          <RouterLink :to="productionRoute" aria-label="返回生产部" title="返回生产部">
            <ArrowLeft class="size-5" aria-hidden="true" />
          </RouterLink>
        </Button>
        <div class="cutting-brand">
          <img :src="logoUrl" alt="华登集团" />
          <span><strong>裁床部</strong><small>华康 C · 生产管理</small></span>
        </div>
      </div>
      <span class="cutting-factory"><Building2 :size="17" aria-hidden="true" />华康 C</span>
      <AccountMenu compact />
    </header>
    <nav class="cutting-rail" aria-label="裁床工作区导航">
      <RouterLink v-for="workspace in CUTTING_MAIN_WORKSPACES" :key="workspace.path"
        :to="{ path: `${CUTTING_BASE}/${workspace.path}`, query: { factory: CUTTING_FACTORY,
          ...(workspace.path==='dashboard'&&route.path===planningPath?scheduleWorkbenchQuery(route.query,planningKeyword):undefined) } }"
        :aria-label="workspace.title" :aria-current="cuttingMainWorkspace(route.path) === workspace.path ? 'page' : undefined">
        <component :is="icons[workspace.icon]" :size="21" aria-hidden="true" />
        <span class="cutting-rail-label">{{ workspace.short }}</span>
        <span class="cutting-rail-compact" aria-hidden="true">{{ compactLabels[workspace.path] }}</span>
      </RouterLink>
    </nav>
    <main ref="main" id="cutting-main" data-rr-motion-focus class="cutting-main" tabindex="-1">
      <div v-if="verifying || authorizationError" class="cutting-page">
        <SectionPanel class="cutting-content-panel" :title="verifying?'正在核验访问权限':denied?'工作区访问受限':'权限核验暂未完成'">
          <div ref="authorizationAlert" :role="authorizationError?'alert':'status'">
            <p>{{ authorizationError || '正在核验裁床工作区权限…' }}</p>
            <Button v-if="authorizationError" class="mt-4" type="button" variant="outline" :disabled="verifying" @click="revalidate">重新核验权限</Button>
          </div>
        </SectionPanel>
      </div>
      <div v-show="!verifying && !authorizationError">
        <RouterView v-if="!denied" v-slot="{ Component }"><component :is="Component" :key="`${route.path}:${authorizationEpoch}`"
          v-on="route.path===planningPath?planningListeners:{}" /></RouterView>
      </div>
    </main>
  </div>
</template>
