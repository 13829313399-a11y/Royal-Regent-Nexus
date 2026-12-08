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

const shortcut = /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘ K' : 'Ctrl K'
const app = useAppStore()
const enabled = import.meta.env.VITE_WORK_CENTER_ENABLED !== 'false'
const title = computed(() =>
  app.activeFactoryId === 'group' ? '集团工作台' : app.activeFactory.name + ' 工作台',
)
const { density, effectiveMotion } = useHomeAppearance()
const artwork = ref<HTMLElement>()
const { canvas, aim, leave, lost, arrive } = useInstrument(ref('group'), effectiveMotion, ref(true))
useSidebarArtwork(artwork, arrive)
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
      <div class="st-board">
        <section
          v-lift="true"
          class="st-cover"
          @pointermove.passive="aim"
          @pointerleave="leave"
          @pointercancel="leave"
          data-yl-help="portal.dashboard.header"
        >
          <div class="st-orbit" aria-hidden="true"><i /><i /><i /></div>
          <div ref="artwork" class="dn-seal" data-rr-sidebar-artwork aria-hidden="true">
            <img :src="cover('home')" alt="" fetchpriority="high" /><canvas
              ref="canvas"
              width="1"
              height="1"
              @webglcontextlost="lost"
            ></canvas>
          </div>
          <PageHeader
            :title="title"
            :motion-icon="LayoutDashboard"
            eyebrow="Royal Regent Nexus"
            :description="
              app.activeFactoryId === 'group'
                ? '集团总览 · 6 个厂区 · 7 个部门'
                : app.activeFactory.description
            "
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
