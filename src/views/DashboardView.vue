<script setup lang="ts">
import { computed, ref } from 'vue'
import { useInstrument } from '@/components/aurora/instrument/motion'
import { cover, vLift } from '@/components/aurora/chrome/art'
import { LayoutDashboard, Search } from '@lucide/vue'
import PageHeader from '@/components/common/PageHeader.vue'
import LaunchPanel from '@/components/aurora/LaunchPanel.vue'
import FocusPanel from '@/components/aurora/FocusPanel.vue'
import ExamplePanel from '@/components/aurora/ExamplePanel.vue'
import { useCommand } from '@/components/aurora/scope'
import { useHomeAppearance } from '@/composables/useHomeAppearance'
import { useRouteEntryOwnership, useSidebarArtwork } from '@/features/route-motion/useModuleEntryMotion'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import { useWorkCenterStore } from '@/stores/workCenter'
import { departmentMap, isModuleDepartmentId } from '@/data/enterpriseMock'
import { useHomeWelcome } from '@/components/aurora/useHomeWelcome'
import '@/components/aurora/home-welcome.css'

const shortcut = /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘ K' : 'Ctrl K'
const app = useAppStore()
const enabled = import.meta.env.VITE_WORK_CENTER_ENABLED !== 'false'
const workspace = computed(() =>
  app.activeFactoryId === 'group' ? '集团工作台' : app.activeFactory.name + ' 工作台',
)
const { density, effectiveMotion } = useHomeAppearance()
const artwork = ref<HTMLElement>()
const { canvas, aim, leave, lost, arrive } = useInstrument(ref('group'), effectiveMotion, ref(true))
useSidebarArtwork(artwork, arrive)
const auth = useAuthStore()
const center = useWorkCenterStore()
const { board, clock } = useHomeWelcome(
  computed(() => auth.currentUser?.id ?? ''), computed(() => app.activeFactoryId), effectiveMotion, () => arrive(true),
)
const summary = computed(() => {
  const snapshot = center.bell
  const count = enabled && !center.error && snapshot?.health.status === 'fresh' ? snapshot.summary.actionable_total : 0
  const profile = auth.currentUser?.identity ?? auth.currentUser?.profile
  const department = profile?.primary_department ?? ''
  const sameFactory = profile?.primary_factory_id === app.activeFactoryId
  const detail = app.activeFactoryId === 'group' ? '6 个厂区 · 7 个部门'
    : sameFactory && isModuleDepartmentId(department) ? departmentMap[department].name : '华登集团'
  return count > 0 ? `${detail}  ·  全部范围有 ${count} 项待办` : detail
})
const show = useCommand(),
  owned = useRouteEntryOwnership()
</script>

<template>
  <div class="dashboard-page-container" data-yl-help="portal.overview">
    <div
      class="av-page"
      data-home-experience="aurora-v5"
      :data-home-density="density"
      :data-home-motion="effectiveMotion"
      :data-route-entry-owned="owned || undefined"
    >
      <div ref="board" class="st-board">
        <section
          v-lift="true"
          class="st-cover welcome-cover"
          @pointermove.passive="aim"
          @pointerleave="leave"
          @pointercancel="leave"
          data-yl-help="portal.dashboard.header"
        >
          <div class="welcome-halo" aria-hidden="true"></div>
          <div class="st-orbit" aria-hidden="true"><i /><i /><i /><span class="welcome-trace"></span></div>
          <div ref="artwork" class="dn-seal" data-rr-sidebar-artwork aria-hidden="true">
            <img :src="cover('home')" alt="" fetchpriority="high" /><canvas
              ref="canvas"
              width="1"
              height="1"
              @webglcontextlost="lost"
            ></canvas>
          </div>
          <div class="welcome-light" aria-hidden="true"></div>
          <PageHeader
            :title="workspace"
            :motion-icon="LayoutDashboard"
            :eyebrow="clock.caption"
            :description="summary"
          >
            <template #actions>
              <button
                class="st-find"
                aria-haspopup="dialog"
                @click="show($event.currentTarget as HTMLElement)"
              >
                <Search :size="18" />查找业务入口<kbd>{{ shortcut }}</kbd>
              </button>
            </template>
          </PageHeader>
        </section>
        <FocusPanel :enabled="enabled" />
        <LaunchPanel :motion="effectiveMotion" />
      </div>
      <ExamplePanel title="运营指标示例" />
    </div>
  </div>
</template>
<style scoped>
.dashboard-page-container {
  container: dashboard-page / inline-size;
  min-width: 0;
}
</style>
