<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { departments, getDepartmentRoute, isModuleDepartmentId, type ModuleDepartmentId } from '@/data/enterpriseMock'
import { Button } from '@/components/ui/button'
import { canOpenShipping } from '@/data/shippingFactories'
import { useAuthStore } from '@/stores/auth'
import { useAppStore } from '@/stores/app'

import { homePrismPresentation } from '@/components/portal/homePrismPresentation'
import { useModuleEntryMotion } from '@/features/route-motion/useModuleEntryMotion'
const recordEntry = useModuleEntryMotion()

import { RouterLink } from 'vue-router'
import { useAuroraNavigation } from '@/components/aurora/scope'
const aurora = useAuroraNavigation()
const props = defineProps<{ homeExperience?: boolean }>()
const route = useRoute()
const router = useRouter()
const appStore = useAppStore()

const authStore = useAuthStore()
const departmentTabs = computed(() => departments.filter(({ id }) =>
  id !== 'overview' && (id !== 'shipping' || canOpenShipping(appStore.activeFactoryId, authStore)),
))
const activeDepartmentId = computed<ModuleDepartmentId>(() => {
  const routeDepartment = String(route.params.department ?? '')
  return isModuleDepartmentId(routeDepartment) ? routeDepartment : appStore.activeDepartmentId
})

function selectDepartment(departmentId: ModuleDepartmentId, event: MouseEvent) {
  recordEntry(event, { id: departmentId, icon: homePrismPresentation[departmentId].icon }, {
    path: getDepartmentRoute(departmentId), query: { ...route.query, factory: appStore.activeFactoryId },
  })
  appStore.setActiveDepartment(departmentId)
  router.push({
    path: getDepartmentRoute(departmentId),
    query: {
      ...route.query,
      factory: appStore.activeFactoryId,
    },
  })
}

/**
 * 滑动指示器：只做视觉增强。
 * 状态来源始终是路由，指示层不接收点击、不参与状态判断。
 * 首次定位直接落位（`data-ready="false"` 时隐藏），避免从左端穿过所有选项。
 */
const trackRef = ref<HTMLElement | null>(null)
const indicatorRef = ref<HTMLElement | null>(null)
const indicatorReady = ref(false)
const indicatorMoving = ref(false)
let initialFrame = 0
const indicatorStyle = ref<Record<string, string>>({})
let resizeObserver: ResizeObserver | null = null
let frame = 0
let disposed = false

function measureIndicator() {
  const track = trackRef.value
  if (!track) return

  const activeButton = track.querySelector<HTMLElement>(`[data-department-id="${activeDepartmentId.value}"]`)
  if (!activeButton) {
    indicatorReady.value = false
    return
  }

  // 位置相对滚动容器内容计算，窄屏横向滚动时不会追错目标。
  const left = activeButton.offsetLeft
  const width = activeButton.offsetWidth
  const height = activeButton.offsetHeight
  indicatorStyle.value = {
    transform: `translate3d(${left}px, 0, 0)`,
    width: `${width}px`,
    height: `${height}px`,
  }
  indicatorReady.value = true
  if (!indicatorMoving.value && !initialFrame) initialFrame = requestAnimationFrame(() => { initialFrame = 0; indicatorMoving.value = true })
}

async function refreshIndicator() {
  await nextTick()
  scheduleMeasure()
  if (props.homeExperience) {
    const active = trackRef.value?.querySelector<HTMLElement>('[aria-current="page"]')
    const track = trackRef.value
    if (active && track && (active.offsetLeft < track.scrollLeft || active.offsetLeft + active.offsetWidth > track.scrollLeft + track.clientWidth)) track.scrollTo?.({ left: Math.max(0, active.offsetLeft - (track.clientWidth - active.offsetWidth) / 2), behavior: 'instant' })
  }
}

function scheduleMeasure() {
  if (disposed || frame) return
  frame = requestAnimationFrame(() => { frame = 0; measureIndicator() })
}
onMounted(() => {
  void refreshIndicator()
  // 字体就绪后会改变按钮宽度，需要重新量测一次。
  if (typeof document !== 'undefined' && document.fonts?.ready) {
    void document.fonts.ready.then(scheduleMeasure)
  }
  if (typeof ResizeObserver !== 'undefined' && trackRef.value) {
    resizeObserver = new ResizeObserver(scheduleMeasure)
    resizeObserver.observe(trackRef.value)
  }
})

onBeforeUnmount(() => {
  disposed = true
  cancelAnimationFrame(frame)
  cancelAnimationFrame(initialFrame)
  resizeObserver?.disconnect()
  resizeObserver = null
})

watch([activeDepartmentId, departmentTabs], () => {
  void refreshIndicator()
})
</script>

<template>
  <div ref="trackRef" class="portal-tabs" role="navigation" aria-label="部门切换">
    <span
      ref="indicatorRef"
      class="portal-tabs__indicator"
      :data-moving="indicatorMoving"
      :data-ready="indicatorReady ? 'true' : 'false'"
      :style="indicatorStyle"
      aria-hidden="true"
    />
    <component :is="aurora ? RouterLink : Button"
      v-for="department in departmentTabs"
      :key="department.id"
      v-bind="aurora ? {to:{path:getDepartmentRoute(department.id as ModuleDepartmentId), query:{...route.query,factory:appStore.activeFactoryId}}} : {type:'button',size:'lg',variant:department.id === activeDepartmentId ? 'default' : 'ghost'}"
      :class="['portal-tab', { 'portal-tab--current': department.id === activeDepartmentId }]"
      class="min-w-24"
      :data-department-id="department.id"
      data-rr-motion-source="surface"
      :data-route-entry-id="`department:${department.id}`"
      :data-portal-current="department.id === activeDepartmentId ? 'true' : 'false'"
      :aria-current="department.id === activeDepartmentId ? 'page' : undefined"
      @click.capture="aurora ? recordEntry($event, {id:department.id,icon:homePrismPresentation[department.id as ModuleDepartmentId].icon}, {path:getDepartmentRoute(department.id as ModuleDepartmentId),query:{...route.query,factory:appStore.activeFactoryId}}) : selectDepartment(department.id as ModuleDepartmentId, $event)"
    >
      <span v-if="homeExperience" data-route-entry-icon aria-hidden="true" class="inline-flex shrink-0">
        <component :is="homePrismPresentation[department.id as ModuleDepartmentId].icon" :size="18" aria-hidden="true" />
      </span>
      {{ department.name }}
    </component>
  </div>
</template>
