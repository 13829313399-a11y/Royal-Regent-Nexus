<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ArrowUp, Building2 } from '@lucide/vue'
import PageHeader from '@/components/common/PageHeader.vue'
import { useInstrument } from '@/components/aurora/instrument/motion'
import { poster, scenes } from '@/components/aurora/instrument/scenes'
import ModuleShelf from '@/components/aurora/preview/ModuleShelf.vue'
import { useCheckedModules } from '@/components/aurora/catalog'
import { useIdentityScope } from '@/components/aurora/scope'
import { departmentMap, isModuleDepartmentId, type ModuleDepartmentId } from '@/data/enterpriseMock'
import { homePaletteStyle, homePrismPresentation } from '@/components/portal/homePrismPresentation'
import { useHomeAppearance } from '@/composables/useHomeAppearance'
import { useVisibleModules } from '@/composables/useVisibleModules'
import { useAppStore } from '@/stores/app'
import CuttingAcceptanceNotice from '@/features/cutting-operations/CuttingAcceptanceNotice.vue'
import { useRouteEntryOwnership, useSidebarArtwork } from '@/features/route-motion/useModuleEntryMotion'
const route = useRoute(),
  appStore = useAppStore(),
  identity = useIdentityScope()
const routeEntryOwned = useRouteEntryOwnership()
const scene = computed<ModuleDepartmentId>(() => {
  const id = String(route.params.department ?? '')
  return isModuleDepartmentId(id) ? id : 'engineering'
})
const currentDepartment = computed(() => departmentMap[scene.value])
const cuttingAcceptanceEntry = computed(
  () =>
    scene.value === 'production' &&
    appStore.activeFactoryId === 'huakang-c' &&
    Boolean(import.meta.env.VITE_CUTTING_ACCEPTANCE_RELEASE?.trim()),
)
const { selected, check } = useCheckedModules()
const directory = useVisibleModules(scene)
const visibleModules = computed(() => check(directory.value))
const catalogKey = computed(() =>
  JSON.stringify([identity.value, scene.value, visibleModules.value.map((m) => [m.id, m.route, m.href])]),
)
const { density, effectiveMotion } = useHomeAppearance()
const artwork = ref<HTMLElement>()
const { canvas, aim, leave, lost, arrive } = useInstrument(scene, effectiveMotion, ref(true))
useSidebarArtwork(artwork, arrive)
watch(scene, (id) => appStore.setActiveDepartment(id), { immediate: true })
</script>
<template>
  <div class="rrn-home-container">
    <CuttingAcceptanceNotice v-if="cuttingAcceptanceEntry" />
    <div
      data-yl-help="portal.overview"
      class="av-page av-department"
      data-home-experience="aurora-v5"
      :data-home-motion="effectiveMotion"
      :data-route-entry-owned="routeEntryOwned || undefined"
      :data-home-density="density"
      :data-department="scene"
      :style="homePaletteStyle(scene)"
    >
      <section
        class="st-intro"
        :data-scene="scene"
        @pointerenter.passive="aim"
        @pointermove.passive="aim"
        @pointerleave="leave"
        @pointercancel="leave"
      >
        <div ref="artwork" class="st-banner-art" data-rr-sidebar-artwork aria-hidden="true">
          <svg viewBox="0 0 1200 280" preserveAspectRatio="none" fill="none" focusable="false">
            <defs>
              <linearGradient id="st-beam" x1="0" y1="0" x2="1" y2="0">
                <stop offset="0" stop-color="currentColor" stop-opacity="0" />
                <stop offset=".34" stop-color="currentColor" stop-opacity=".62" />
                <stop offset=".65" stop-color="#fff" />
                <stop offset="1" stop-color="currentColor" stop-opacity=".2" />
              </linearGradient>
            </defs>
            <g stroke="url(#st-beam)" class="st-rays">
              <path
                v-for="i in 26"
                :key="i"
                stroke-width=".8"
                opacity=".36"
                :d="`M 190 ${347 - i * 3} C 505 ${320 - i * 8}, 663 ${54 + i * 7}, 892 142 S 1160 ${182 - i * 10}, 1280 ${10 - i * 7}`"
              />
              <path d="M190 347 C505 320 663 54 892 142 S1160 182 1280 10" stroke-width="2" />
              <path
                class="st-ray-pulse"
                pathLength="100"
                d="M190 347 C505 320 663 54 892 142 S1160 182 1280 10"
                stroke-width="3"
              />
              <path d="M345 310 Q660 105 890 140 T1260 -33" stroke-dasharray="2 6" />
            </g>
          </svg>
          <div :key="scene" class="st-instrument" :style="{ '--poster': `url(${poster(scene)})` }">
            <div class="st-orbit"><i /><i /><i /></div>
            <img class="st-object" :src="poster(scene)" alt="" fetchpriority="high" />
            <canvas ref="canvas" width="1" height="1" @webglcontextlost="lost" />
          </div>
        </div>
        <div class="st-heading">
          <span class="st-kicker" lang="en">{{ scenes[scene].name }}</span>
          <PageHeader :title="currentDepartment.name" :motion-icon="homePrismPresentation[scene].icon" />
          <p v-if="selected" class="st-site">
            <Building2 :size="17" aria-hidden="true" />{{ appStore.activeFactory.name }}
          </p>
          <p v-else class="st-scope-note" role="status">
            <ArrowUp :size="17" aria-hidden="true" />
            {{ appStore.activeFactoryId === 'group' ? '请在顶栏选择厂区' : '请在顶栏确认工作厂区' }}
          </p>
        </div>
      </section>
      <ModuleShelf
        v-if="selected"
        :key="catalogKey"
        :department="scene"
        :modules="visibleModules"
        :motion="effectiveMotion"
      />
    </div>
  </div>
</template>
<style scoped>
.rrn-home-container {
  container: home-page / inline-size;
  min-width: 0;
}
</style>
