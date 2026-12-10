<script setup lang="ts">
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { Bell, Menu, LockKeyhole, LogOut, Ship } from '@lucide/vue'
import { nexusBase, nexusFactoryName } from '../deployment'
import { moduleForPath } from '../auth/permissions'
import { useAuth } from '../auth/useAuth'
import { workspaceMenu } from './workspaceMenu'
import { useMaterialAlerts } from './useMaterialAlerts'
import { useToolbar } from './useToolbar'
import { createActionGuard } from './blockReadOnlyAction'
import ShippingNavigation from './ShippingNavigation.vue'
import IndoDrawer from '../components/ui/IndoDrawer.vue'
import IndoButton from '../components/ui/IndoButton.vue'
const auth = useAuth(),
  route = useRoute(),
  router = useRouter()
const embedded = !!nexusBase() && window.parent !== window
const factory = nexusBase() ? nexusFactoryName() : '独立工作区'
const compact = ref(false),
  drawerOpen = ref(false)
const media = window.matchMedia('(max-width: 767px)')
const narrow = ref(media.matches)
let focusHostOnClose = false
function measure() {
  narrow.value = media.matches
  if (!narrow.value) {
    focusHostOnClose = false
    drawerOpen.value = false
  }
}
onMounted(() => media.addEventListener('change', measure))
onBeforeUnmount(() => media.removeEventListener('change', measure))
const groups = computed(() => workspaceMenu(auth.canAccess))
const readOnly = computed(() => {
  const m = moduleForPath(route.path)
  return !!m && !auth.canEdit(m.key)
})
const canCheck = computed(() => auth.canAccess('purchase'))
const alerts = () => {
  void router.push('/material-alerts')
}
const count = useMaterialAlerts(canCheck, alerts)
const returnHostMenuFocus = useToolbar(embedded, canCheck, count, {
  alerts,
  menu: () => {
    if (narrow.value) {
      focusHostOnClose = true
      drawerOpen.value = !drawerOpen.value
    } else compact.value = !compact.value
  },
})
function restoreNavigationFocus(event: Event) {
  if (focusHostOnClose && !drawerOpen.value && narrow.value && embedded) {
    event.preventDefault()
    returnHostMenuFocus()
  }
  focusHostOnClose = false
}
watch(
  () => route.path,
  () => {
    focusHostOnClose = false
    drawerOpen.value = false
  },
)
const blockReadOnlyAction = createActionGuard(() => ({
  readOnly: readOnly.value,
  nexus: !!auth.session.value?.nexus,
  path: route.fullPath,
}))
// Reka portals live outside the page outlet. Apply the same capture guard to their business content.
function capture(event: MouseEvent) {
  if (event.target instanceof Element && event.target.closest('[data-business-actions]'))
    blockReadOnlyAction(event)
}
onMounted(() => document.addEventListener('click', capture, true))
onBeforeUnmount(() => document.removeEventListener('click', capture, true))
</script>
<template>
  <div class="workbench" :class="{ embedded, 'is-compact': compact }">
    <header v-if="!embedded" class="standalone-bar">
      <button v-if="narrow" class="bar-icon" aria-label="工作区菜单" @click="drawerOpen = !drawerOpen">
        <Menu :size="19" />
      </button>
      <Ship :size="20" />
      <strong>印尼走货明细</strong>
      <span class="factory-tag">{{ factory }}</span>
      <div class="bar-right">
        <IndoButton v-if="canCheck" size="sm" variant="ghost" @click="alerts">
          <Bell :size="15" />
          物料提醒
          <span v-if="count" class="nav-count">{{ count > 99 ? '99+' : count }}</span>
        </IndoButton>
        <span class="account-label" :title="auth.session.value?.displayName">
          {{ auth.session.value?.displayName }}
        </span>
        <IndoButton size="sm" variant="ghost" @click="auth.logout">
          <LogOut :size="14" />
          {{ nexusBase() ? '返回业务部' : '退出登录' }}
        </IndoButton>
      </div>
    </header>
    <div class="work-body">
      <aside v-if="!narrow" class="sea-rail">
        <ShippingNavigation
          :groups="groups"
          :count="count"
          :factory="factory"
          :compact="compact"
          @toggle="compact = !compact"
        />
      </aside>
      <IndoDrawer
        :open="narrow && drawerOpen"
        :business-actions="false"
        title="工作区导航"
        description="选择有权访问的业务页"
        @close-auto-focus="restoreNavigationFocus"
        @update:open="drawerOpen = $event"
      >
        <ShippingNavigation mobile :groups="groups" :count="count" :factory="factory" />
      </IndoDrawer>
      <main class="work-scroll" id="shipping-content">
        <div v-if="readOnly" class="readonly-note">
          <LockKeyhole :size="14" />
          只读权限 · 可以查看和搜索，不能新增、修改或删除数据。
        </div>
        <div data-business-actions>
          <RouterView v-slot="{ Component }">
            <Transition name="page-in" mode="out-in"><component :is="Component" :key="route.path" /></Transition>
          </RouterView>
        </div>
      </main>
    </div>
  </div>
</template>
