<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { homePrismPresentation } from '@/components/portal/homePrismPresentation'
import { cover, homeTarget, vLift } from '@/components/aurora/chrome/art'
import { navigationScope, useAuroraNavigation } from '@/components/aurora/scope'
import { PanelLeftClose, PanelLeftOpen, X } from '@lucide/vue'
import { RouterLink, useRoute } from 'vue-router'
import { shouldShowPageNavigation } from '@/config/pageAccessPolicy'
import { isModuleDepartmentId, navigationGroups, type NavigationItem } from '@/data/enterpriseMock'
import { useAppStore } from '@/stores/app'
import { canOpenShipping } from '@/data/shippingFactories'
import { useAuthStore } from '@/stores/auth'
import { useMessagingStore } from '@/stores/messaging'
import { useWorkCenterStore } from '@/stores/workCenter'
import { useModuleEntryMotion } from '@/features/route-motion/useModuleEntryMotion'
const recordEntry = useModuleEntryMotion()

const aurora = useAuroraNavigation()
const groupLabels: Record<string, string> = {
  MAIN: '工作空间',
  TOOLS: '共享服务',
  'CROSS FACTORY': '跨厂协同',
  CONFIG: '系统管理',
}
const route = useRoute()
const appStore = useAppStore()
const authStore = useAuthStore()
const workCenter = useWorkCenterStore()
const messaging = useMessagingStore()
const workCount = computed(() => workCenter.count > 99 ? '99+' : String(workCenter.count))

const props = withDefaults(
  defineProps<{
    collapsed?: boolean
    mobileOpen?: boolean
  }>(),
  {
    mobileOpen: false,
  },
)

const emit = defineEmits<{
  collapse: []
  close: []
}>()
const sidebarRef = ref<HTMLElement | null>(null)
const mobileCloseButtonRef = ref<HTMLButtonElement | null>(null)

const permittedGroups = computed(() =>
  navigationGroups
    .map((group) => ({
      ...group,
      items: group.items.filter(item => (item.to !== '/messages' || messaging.canViewDirectory)
        && (item.departmentId !== 'shipping' || canOpenShipping(appStore.activeFactoryId, authStore))
        && shouldShowPageNavigation(item.permissions, permission => authStore.can(permission)))
        .map(item => item.to === '/messages' && !messaging.ready ? { ...item, label: '成员目录', to: '/people' } : item),
    }))
    .filter((group) => group.items.length),
)

// Only combine identical destinations after permission filtering. The original shell keeps its groups.
const visibleNavigationGroups = computed(() => {
  if (!aurora.value) return permittedGroups.value
  const seen = new Set<string>()
  return permittedGroups.value
    .map((group) => ({
      ...group,
      items: group.items.filter((item) => {
        const key = JSON.stringify(getNavigationTarget(item))
        if (seen.has(key)) return false
        seen.add(key)
        return true
      }),
    }))
    .filter((group) => group.items.length)
})
function label(item: NavigationItem) {
  if (!aurora.value) return item.label
  if (item.to === '/') return '集团首页'
  if (item.to === '/workbench') return '审批工作台'
  return item.label
}
function hint(item: NavigationItem) {
  if (!aurora.value) return item.label
  if (item.to === '/workbench') return '审批工作台 · 跨厂区审批、异常与预警、流程中心（示例）'
  if (item.to === '/') return '集团首页 · 管理驾驶舱'
  return label(item)
}
function iconKey(item: NavigationItem) {
  return (
    item.departmentId ||
    (
      {
        '/': 'home',
        '/tools': 'tools',
        '/notifications': 'bell',
        '/messages': 'people',
        '/people': 'people',
        '/workbench': 'work',
        '/system/users': 'people',
        '/system/iam/roles': 'key',
      } as Record<string, string>
    )[item.to] ||
    ''
  )
}
const homeScope = computed(() => navigationScope(route))
function isActive(item: NavigationItem, group?: string) {
  if (homeScope.value === 'tools') return item.to === '/tools'
  if (homeScope.value === 'work-center') return item.to === '/notifications'
  if (homeScope.value === 'collaboration') return route.name !== 'my-space' && (item.to === '/messages' || item.to === '/people')
  if (homeScope.value)
    return (
      group === 'MAIN' &&
      (homeScope.value === 'dashboard' ? item.to === '/' : item.departmentId === route.params.department)
    )
  if (route.path === item.to) {
    return true
  }

  if (item.departmentId && route.path.startsWith('/modules')) {
    return item.departmentId === appStore.activeDepartmentId
  }

  return false
}

const mobileLocation = computed(() => {
  const factory = appStore.activeFactory.shortName
  for (const group of visibleNavigationGroups.value) {
    const current = group.items.find(item => isActive(item, group.label))
    if (current) return factory + ' · ' + label(current)
  }
  return factory
})

function getNavigationTarget(item: NavigationItem) {
  if (item.to === '/') return homeTarget(appStore.activeFactoryId)
  if (!item.departmentId && !item.preserveFactory) {
    return item.to
  }

  return {
    path: item.to,
    query: {
      factory: appStore.activeFactoryId,
    },
  }
}

function handleSelect(item: NavigationItem) {
  if (item.departmentId && isModuleDepartmentId(item.departmentId)) {
    appStore.setActiveDepartment(item.departmentId)
  }

  emit('close')
}

function getMobileFocusableElements() {
  if (!sidebarRef.value) {
    return []
  }

  return Array.from(
    sidebarRef.value.querySelectorAll<HTMLElement>(
      'a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])',
    ),
  ).filter((element) => element.getClientRects().length > 0)
}

function trapMobileFocus(event: KeyboardEvent) {
  if (!props.mobileOpen || event.key !== 'Tab') {
    return
  }

  const focusableElements = getMobileFocusableElements()
  const firstElement = focusableElements[0]
  const lastElement = focusableElements[focusableElements.length - 1]
  if (!firstElement || !lastElement) {
    return
  }

  if (event.shiftKey && document.activeElement === firstElement) {
    event.preventDefault()
    lastElement.focus()
  } else if (!event.shiftKey && document.activeElement === lastElement) {
    event.preventDefault()
    firstElement.focus()
  }
}

watch(
  () => props.mobileOpen,
  (isOpen) => {
    if (isOpen) {
      void nextTick(() => mobileCloseButtonRef.value?.focus())
    }
  },
)
const trackRef = ref<HTMLElement | null>(null)
const indicatorStyle = ref<Record<string, string>>({})
const indicatorReady = ref(false)
const indicatorMoving = ref(false)
let initialFrame = 0
let observer: ResizeObserver | undefined
let frame = 0
let disposed = false
function measure() {
  frame = 0
  const track = trackRef.value
  const active = track?.querySelector<HTMLElement>('[aria-current="page"]')
  if (!homeScope.value || !track || !active) {
    indicatorReady.value = false
    return
  }
  const box = active.getBoundingClientRect()
  const parent = track.getBoundingClientRect()
  indicatorStyle.value = {
    transform: `translate3d(${box.left - parent.left + track.scrollLeft}px, ${box.top - parent.top + track.scrollTop}px, 0)`,
    width: `${box.width}px`,
    height: `${box.height}px`,
  }
  indicatorReady.value = true
  if (!indicatorMoving.value && !initialFrame)
    initialFrame = requestAnimationFrame(() => {
      initialFrame = 0
      indicatorMoving.value = true
    })
}
function scheduleMeasure() {
  if (disposed || !homeScope.value || frame) return
  frame = requestAnimationFrame(measure)
}
function connectIndicator() {
  observer?.disconnect()
  cancelAnimationFrame(frame)
  frame = 0
  sidebarRef.value?.removeEventListener('scroll', scheduleMeasure)
  if (!homeScope.value || route.name === 'my-space') {
    cancelAnimationFrame(initialFrame)
    initialFrame = 0
    indicatorReady.value = false
    indicatorMoving.value = false
    return
  }
  sidebarRef.value?.addEventListener('scroll', scheduleMeasure, { passive: true })
  if (typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(scheduleMeasure)
    if (trackRef.value) observer.observe(trackRef.value)
    if (sidebarRef.value) observer.observe(sidebarRef.value)
  }
  scheduleMeasure()
}
onMounted(() => {
  connectIndicator()
  void document.fonts?.ready.then(scheduleMeasure)
})
watch(
  [() => route.name, () => route.params.department, homeScope, visibleNavigationGroups, () => props.collapsed, () => props.mobileOpen],
  () => void nextTick(connectIndicator),
)
onBeforeUnmount(() => {
  disposed = true
  observer?.disconnect()
  cancelAnimationFrame(frame)
  cancelAnimationFrame(initialFrame)
  sidebarRef.value?.removeEventListener('scroll', scheduleMeasure)
})
</script>

<template>
  <Transition name="nav-backdrop">
    <button
      v-if="mobileOpen"
      type="button"
      class="fixed inset-0 z-40 bg-slate-950/35 backdrop-blur-[2px] lg:hidden"
      aria-label="关闭全局导航"
      @click="emit('close')"
    />
  </Transition>

  <aside
    v-lift="aurora"
    ref="sidebarRef"
    id="global-navigation"
    class="sidebar-surface sidebar-scrollbar fixed inset-y-0 left-0 z-50 flex h-dvh w-[calc(100vw-2rem)] max-w-[300px] shrink-0 flex-col overflow-y-auto border-r border-slate-200/80 bg-white/98 shadow-2xl shadow-slate-950/15 transition-transform duration-200 ease-out lg:sticky lg:top-[75px] lg:z-20 lg:h-[calc(100vh-75px)] lg:w-[88px] lg:max-w-[88px] lg:self-start lg:translate-x-0 lg:shadow-none 2xl:w-[260px] 2xl:max-w-none"
    :class="mobileOpen ? 'visible translate-x-0' : 'invisible -translate-x-full lg:visible'"
    aria-label="全局导航"
    :data-yl-help="aurora && homeScope === 'department' ? 'portal.departments' : undefined"
    @keydown="trapMobileFocus"
    @keydown.esc="emit('close')"
  >
    <div class="flex items-center justify-between border-b border-slate-100 px-5 py-4 lg:hidden">
      <div>
        <p class="text-sm font-semibold text-slate-950">系统导航</p>
        <p class="mt-0.5 text-xs text-slate-500">
          {{ mobileLocation }}
        </p>
      </div>
      <button
        ref="mobileCloseButtonRef"
        type="button"
        class="flex size-9 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-500 shadow-sm transition hover:border-teal-200 hover:bg-teal-50 hover:text-teal-700"
        aria-label="关闭全局导航"
        @click="emit('close')"
      >
        <X class="size-4" aria-hidden="true" />
      </button>
    </div>

    <div v-if="aurora" class="av-nav-head">
      <button
        type="button"
        :aria-expanded="!collapsed"
        :aria-label="collapsed ? '展开侧栏' : '收起侧栏'"
        :title="collapsed ? '展开侧栏' : '收起侧栏'"
        @click="emit('collapse')"
      >
        <component :is="collapsed ? PanelLeftOpen : PanelLeftClose" :size="18" />
      </button>
    </div>
    <div ref="trackRef" class="home-sidebar-track flex-1 space-y-7 px-4 py-5 lg:px-3 lg:py-7 2xl:px-4">
      <span
        v-if="homeScope"
        class="home-sidebar-indicator"
        :style="indicatorStyle"
        :data-ready="indicatorReady"
        :data-moving="indicatorMoving"
        aria-hidden="true"
        ><i v-if="aurora" :key="route.fullPath" class="dn-arrive"
      /></span>
      <div v-for="group in visibleNavigationGroups" :key="group.label" class="space-y-2">
        <p
          class="sidebar-group-label px-2 text-[10px] font-bold uppercase tracking-[0.16em] text-slate-400 lg:sr-only 2xl:not-sr-only"
        >
          {{ aurora ? (groupLabels[group.label] ?? group.label) : group.label }}
        </p>
        <nav class="space-y-1" :aria-label="aurora ? (groupLabels[group.label] ?? group.label) : undefined">
          <RouterLink
            v-for="item in group.items"
            :key="`${group.label}-${item.label}`"
            :to="getNavigationTarget(item)"
            :data-route-entry-id="`nav:${group.label}:${item.to}`"
            @click.capture="recordEntry($event, { id: item.to, icon: item.icon, source: 'sidebar' }, getNavigationTarget(item))"
            class="sidebar-nav-link group relative flex h-10 items-center gap-3 overflow-hidden rounded-lg px-3 text-sm transition-[color,background-color,box-shadow] duration-150 lg:justify-center lg:px-0 2xl:justify-start 2xl:px-3"
            :class="
              isActive(item, group.label)
                ? 'bg-gradient-to-r from-teal-50 to-teal-50/45 font-semibold text-teal-800 shadow-[inset_0_0_0_1px_rgba(13,148,136,0.08)]'
                : 'text-slate-600 hover:bg-slate-50/90 hover:text-slate-950'
            "
            :aria-label="label(item)"
            :aria-description="item.to === '/notifications' && workCenter.count > 0 ? `待办 ${workCenter.count} 项` : undefined"
            :aria-current="isActive(item, group.label) ? 'page' : undefined"
            :title="hint(item)"
            :style="
              homeScope && item.departmentId && isModuleDepartmentId(item.departmentId)
                ? {
                    '--home-nav-accent': homePrismPresentation[item.departmentId].accent,
                    '--home-nav-soft': homePrismPresentation[item.departmentId].soft,
                  }
                : undefined
            "
            @click="handleSelect(item)"
          >
            <span
              v-if="!homeScope && isActive(item, group.label)"
              class="absolute inset-y-2 left-0 w-0.5 rounded-r-full bg-teal-600"
              aria-hidden="true"
            />
            <span
              data-route-entry-icon
              class="sidebar-nav-icon flex size-7 shrink-0 items-center justify-center rounded-md transition-colors"
              :class="
                isActive(item, group.label)
                  ? 'bg-white/85 text-teal-700 shadow-sm'
                  : 'text-slate-400 group-hover:bg-white group-hover:text-slate-700'
              "
            >
              <img
                v-if="aurora && cover(iconKey(item))"
                :src="cover(iconKey(item))"
                class="dn-mini"
                alt=""
                draggable="false"
              />
              <i
                v-else-if="aurora && ['work', 'people', 'key', 'bell'].includes(iconKey(item))"
                class="dn-mini dn-symbol"
                :data-icon="iconKey(item)"
                aria-hidden="true"
              ></i>
              <component v-else :is="item.icon" class="size-4" aria-hidden="true" />
            </span>
            <span v-if="item.to === '/messages' && messaging.unread" class="sidebar-work-count connect-count" :aria-label="messaging.unread + ' 条私信未读'">{{ messaging.unread > 99 ? '99+' : messaging.unread }}</span>
            <span v-if="item.to === '/notifications' && workCenter.count > 0" class="sidebar-work-count" aria-hidden="true">{{ workCount }}</span>
            <span class="truncate lg:sr-only 2xl:not-sr-only">{{ label(item) }}</span>
          </RouterLink>
        </nav>
      </div>
    </div>

    <div v-if="!aurora" class="p-4 lg:hidden 2xl:block">
      <div class="sidebar-health surface-subtle rounded-xl p-4">
        <div class="mb-2 flex items-center justify-between">
          <p class="font-semibold text-slate-950">系统健康</p>
          <span class="inline-flex items-center gap-1.5 text-xs font-semibold text-teal-700">
            <span
              class="size-1.5 rounded-full bg-teal-500 shadow-[0_0_0_3px_rgba(20,184,166,0.12)]"
              aria-hidden="true"
            />
            在线
          </span>
        </div>
        <p class="text-sm text-slate-600">
          在线服务 23 / 24 <span class="text-xs text-slate-500">· 示例</span>
        </p>
        <div class="mt-3 h-1.5 overflow-hidden rounded-full bg-slate-200/80">
          <div class="h-full w-[88%] rounded-full bg-gradient-to-r from-teal-700 to-teal-500" />
        </div>
      </div>
    </div>
  </aside>
</template>
