<script setup lang="ts">
import { reactive, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Anchor, ChevronDown, PanelLeftClose, PanelLeftOpen, Route as RouteIcon } from '@lucide/vue'
import { moduleIcons } from './moduleIcons'
import type { workspaceMenu } from './workspaceMenu'
const props = defineProps<{
  groups: ReturnType<typeof workspaceMenu>
  compact?: boolean
  mobile?: boolean
  count: number | null
  factory: string
}>()
defineEmits<{ toggle: [] }>()
const route = useRoute()
const closed = reactive(new Set<string>())
watch(
  () => route.path,
  (path) => {
    const group = props.groups.find((g) => g.children.some((c) => c.path === path))
    if (group) closed.delete(group.key)
  },
  { immediate: true },
)
function toggleGroup(key: string) {
  if (closed.has(key)) closed.delete(key)
  else closed.add(key)
}
</script>
<template>
  <div class="rail-body" :class="{ compact }">
    <div class="rail-brand">
      <span class="rail-anchor"><Anchor :size="22" /></span>
      <span v-if="!compact">
        <small>INDONESIA SHIPPING</small>
        <strong>印尼走货管理</strong>
      </span>
    </div>
    <nav aria-label="印尼走货业务导航">
      <section
        v-for="group in groups"
        :key="group.key"
        class="nav-section"
        :class="{ 'flow-group': group.key === 'orders-shipping' }"
      >
        <button
          v-if="!compact"
          class="nav-group"
          :aria-expanded="!closed.has(group.key)"
          @click="toggleGroup(group.key)"
        >
          <span>{{ group.name }}</span>
          <ChevronDown :size="13" :class="{ folded: closed.has(group.key) }" />
        </button>
        <span v-else class="sr-only">{{ group.name }}</span>
        <ul v-show="compact || !closed.has(group.key)">
          <li v-for="item in group.children" :key="item.path">
            <RouterLink
              :to="item.path"
              :title="compact ? item.name : undefined"
              :aria-label="item.name"
              class="nav-link"
            >
              <component :is="moduleIcons[item.path]" :size="17" aria-hidden="true" />
              <span v-if="!compact">{{ item.name }}</span>
              <b
                v-if="item.path === '/material-alerts' && count"
                class="nav-count tabular-nums"
                :aria-label="count + '项提醒'"
              >
                {{ count > 99 ? '99+' : count }}
              </b>
            </RouterLink>
          </li>
        </ul>
      </section>
    </nav>
    <footer class="rail-foot">
      <span v-if="!compact">
        <RouteIcon :size="15" />
        {{ factory }}
      </span>
      <button
        v-if="!mobile"
        type="button"
        @click="$emit('toggle')"
        :aria-label="compact ? '展开导航' : '折叠导航'"
        :title="compact ? '展开导航' : '折叠导航'"
      >
        <component :is="compact ? PanelLeftOpen : PanelLeftClose" :size="17" />
      </button>
    </footer>
  </div>
</template>
