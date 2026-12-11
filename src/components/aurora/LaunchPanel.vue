<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ArrowUpRight, ChevronDown, LayoutGrid, Star } from '@lucide/vue'
import { useAuthStore } from '@/stores/auth'
import { useMessagingStore } from '@/stores/messaging'
import { useAppStore } from '@/stores/app'
import { isModuleDepartmentId } from '@/data/enterpriseMock'
import { homePaletteStyle } from '@/components/portal/homePrismPresentation'
import { useModuleEntryMotion } from '@/features/route-motion/useModuleEntryMotion'
import { offices, useCatalog, type Launch } from './catalog'
import { useIdentityScope } from './scope'

import { modelFor } from './preview/models'
import OfficeIcon from '@/components/aurora/chrome/OfficeIcon.vue'
import { cover, hasObject, vLift } from '@/components/aurora/chrome/art'
withDefaults(defineProps<{ motion?: string }>(), { motion: 'off' })
const auth = useAuthStore(),
  app = useAppStore(),
  messages = useMessagingStore()
const record = useModuleEntryMotion()
const { selected, directories, modules, services } = useCatalog()
const filter = ref(''),
  expanded = ref(false)
const identity = useIdentityScope()
const available = computed(() => offices.filter((d) => modules.value.some((m) => m.department === d.id)))
const favorites = computed(() => {
  const primary = auth.currentUser?.profile?.primary_department ?? ''
  if (!isModuleDepartmentId(primary)) return []
  const dept = primary
  if (!messages.ready || messages.capabilities?.owner.user_id !== auth.currentUser?.id) return []
  return [...new Set(messages.preferences?.module_shortcuts ?? [])]
    .slice(0, 6)
    .flatMap((id) => modules.value.filter((item) => item.department === dept && item.id === id))
})
const list = computed(() => {
  if (!selected.value) return [...directories.value, ...services.value.filter((s) => s.id === 'tools')]
  // Shared destinations (e.g. QA and QC inspection) have a distinct object in each department.
  const seen = new Set<string>()
  const ordered: Launch[] = []
  for (const item of [...favorites.value, ...modules.value]) {
    if (filter.value && item.department !== filter.value) continue
    if (seen.has(item.to)) continue
    seen.add(item.to)
    ordered.push(item)
  }
  return ordered
})
const shown = computed(() => (expanded.value || !selected.value ? list.value : list.value.slice(0, 8)))
watch(
  identity,
  () => {
    filter.value = ''
    expanded.value = false
  },
  { flush: 'sync' },
)
watch(filter, () => {
  expanded.value = false
})
watch(available, (items) => {
  if (!items.some((d) => d.id === filter.value)) filter.value = ''
})
function activate(e: MouseEvent, item: Launch) {
  if (!list.value.some((m) => m.key === item.key && m.to === item.to)) {
    e.preventDefault()
    return
  }
  record(e, item, item.to)
}
</script>
<template>
  <section
    v-lift="true"
    class="av-panel av-launch"
    :class="{ 'st-offices': !selected }"
    aria-labelledby="av-launch-title"
  >
    <header class="av-section">
      <h2 id="av-launch-title"><LayoutGrid />{{ selected ? '业务快捷入口' : '部门与工具' }}</h2>
      <span>{{
        selected
          ? app.activeFactory.shortName + ' · ' + list.length + ' 个入口'
          : '在顶栏选厂，查看业务快捷入口'
      }}</span>
    </header>
    <div v-if="selected" class="av-filters" role="group" aria-label="筛选业务入口">
      <button :aria-pressed="!filter" @click="filter = ''">全部</button>
      <button v-for="d in available" :key="d.id" :aria-pressed="filter === d.id" @click="filter = d.id">
        {{ d.shortName }}
      </button>
    </div>
    <div v-if="shown.length" class="av-launch-grid" data-rr-sidebar-shelf>
      <component
        :is="item.to.startsWith('https:') ? 'a' : 'RouterLink'"
        v-for="item in shown"
        :key="item.key"
        v-bind="
          item.to.startsWith('https:')
            ? { href: item.to, target: '_blank', rel: 'noopener noreferrer' }
            : { to: item.to }
        "
        :style="homePaletteStyle(item.department ?? 'dashboard')"
        :data-route-entry-id="item.id"
        data-rr-motion-source="surface"
        class="av-tile"
        :class="{ 'st-saved': selected && favorites.some((m) => m.key === item.key) }"
        @click.capture="activate($event, item)"
      >
        <span class="av-icon" data-route-entry-icon>
          <OfficeIcon
            v-if="(!selected && cover(item.id)) || hasObject(modelFor(item.id, item.department))"
            :key="item.key"
            :kind="modelFor(item.id, item.department)"
            :motion="motion"
          />
          <component v-else :is="item.icon" :size="21" />
        </span>
        <span class="av-tile-label"
          >{{ item.title }}<small>{{ item.note }}</small></span
        >
        <Star
          v-if="favorites.some((m) => m.key === item.key)"
          class="av-star"
          :size="15"
          aria-label="个人常用"
        />
        <ArrowUpRight v-else :size="16" aria-hidden="true" />
      </component>
    </div>
    <p v-else class="av-message">当前厂区没有可直达的入口。可从侧栏浏览部门目录或切换厂区。</p>
    <footer v-if="selected" class="av-foot">
      <RouterLink v-if="filter" :to="directories.find((d) => d.id === filter)?.to ?? '/'"
        >进入部门门户 ↗</RouterLink
      >
      <RouterLink v-else-if="messages.ready" to="/me?section=preferences">管理常用入口 ↗</RouterLink>
      <button v-if="list.length > 8" :aria-expanded="expanded" @click="expanded = !expanded">
        {{ expanded ? '收起' : '查看全部 ' + list.length + ' 个入口' }}<ChevronDown :size="14" />
      </button>
    </footer>
  </section>
</template>
