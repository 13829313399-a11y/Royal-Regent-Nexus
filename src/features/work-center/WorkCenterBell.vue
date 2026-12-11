<script setup lang="ts">
import { computed, nextTick, ref, watch, type ComponentPublicInstance } from 'vue'
import { Activity, ArrowUpRight, Bell, CheckCheck, Inbox, ListTodo, RefreshCw, Volume2, VolumeX, X } from '@lucide/vue'
import {
  Button,
  Drawer,
  DrawerContent,
  DrawerDescription,
  DrawerTitle,
  DrawerTrigger,
  Popover,
  PopoverContent,
  PopoverTrigger,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from '@/components/ui'
import { useWorkCenterStore } from '@/stores/workCenter'
import { useMediaQuery } from '@/composables/useMediaQuery'
import { workEmptyState } from './health'
import { attentionGroup } from './metadata'
import { isSnoozed, snoozePresets } from './time'
import { useWorkActions } from './useWorkActions'
import WorkEntryRow from './WorkEntryRow.vue'
import WorkCenterHealth from './WorkCenterHealth.vue'
import WorkIconButton from './WorkIconButton.vue'
import type { WorkEntry } from './types'

const center = useWorkCenterStore(),
  actions = useWorkActions()
const mobile = useMediaQuery('(width < 640px)'),
  ringing = ref(false)
const trigger = ref<ComponentPublicInstance>()
const healthOpen = ref(false)
watch(() => center.panelOpen, (opened) => { if (!opened) healthOpen.value = false })
const tab = computed(() => center.panelTab)
const tabs = computed(() => [
  { id: 'todo', label: '待办', icon: ListTodo, count: center.count },
  { id: 'activity', label: '最新进展', icon: Activity, count: center.summary?.recent_activity_total, hint: '过去 24 小时有变动的当前事项' },
  { id: 'info', label: '知会', icon: Inbox, count: center.summary?.info_unread_total },
])
const serverTime = computed(() => center.bell?.context.server_time)
const entries = computed(() => {
  if (tab.value === 'activity') return center.activity
  if (tab.value === 'info') return center.information
  return (center.bell?.items ?? []).filter((entry) => !isSnoozed(entry, serverTime.value))
})
const groups = computed(() =>
  tab.value !== 'todo'
    ? [{ name: '', items: entries.value }]
    : ['逾期 / 紧急', '指派给我', '团队队列']
        .map((name) => ({ name, items: entries.value.filter((e) => attentionGroup(e) === name) }))
        .filter((g) => g.items.length),
)
const syncing = computed(() => center.syncing || (tab.value === 'activity' && center.activityLoading) ||
  (tab.value === 'info' && center.informationLoading))
const loading = computed(() => {
  if (tab.value === 'activity') return syncing.value && !center.activityLoaded
  if (tab.value === 'info') return syncing.value && !center.informationLoaded
  return !center.bell && center.loading
})
const tabError = computed(() => tab.value === 'activity' ? center.activityError : tab.value === 'info' ? center.informationError : '')
const empty = computed(() => {
  if (tab.value === 'todo' && center.bell?.summary.snoozed_total) return '待办已设稍后提醒'
  if (tab.value === 'activity' && center.activityLoaded) return '暂无最新进展'
  return workEmptyState(center.bell, tab.value).title
})
watch(
  () => center.bell,
  (next, previous) => {
    if (
      !next ||
      !previous ||
      next.context.viewer_key !== previous.context.viewer_key ||
      window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches
    )
      return
    const known = new Set(previous.items.map((row) => row.id + '@' + row.attention_version))
    ringing.value = next.items.some(
      (row) => row.personal.read_state === 'unread' && !known.has(row.id + '@' + row.attention_version),
    )
  },
)
function open(value: boolean) {
  center.panelOpen = value
  if (value) void center.refresh(!!center.bell)
}
function changeTab(value: unknown) {
  if (value !== 'todo' && value !== 'activity' && value !== 'info') return
  center.panelTab = value
  if (value !== 'todo') void retryTab()
}
function retryTab() {
  if (tab.value === 'activity') return center.loadActivity()
  if (tab.value === 'info') return center.loadInformation()
  return center.refresh()
}
function restoreMobileFocus(event: Event) {
  if (!mobile.value) return
  event.preventDefault()
  void nextTick(() => trigger.value?.$el.focus({ preventScroll: true }))
}
function closeMobileOnEscape(event: KeyboardEvent) {
  if (!mobile.value || !center.panelOpen) return
  // Close the drawer even when an action's tooltip is the topmost dismissable layer.
  event.preventDefault()
  event.stopPropagation()
  if (healthOpen.value) healthOpen.value = false
  else open(false)
}
async function snooze(entry: WorkEntry) {
  const until = snoozePresets(center.serverNow())[0]?.until
  if (
    until &&
    (await center.patch(entry, { state_version: entry.personal.state_version, snoozed_until: until }))
  )
    center.feedback = '已移至稍后提醒'
}
</script>
<template>
  <component :is="mobile ? Drawer : Popover" :open="center.panelOpen" @update:open="open">
    <component :is="mobile ? DrawerTrigger : PopoverTrigger" as-child
      ><Button
        ref="trigger"
        class="nc-bell glass-chrome"
        variant="ghost"
        size="icon"
        :aria-label="
          '待办与消息，' +
          center.count +
          ' 项可处理，' +
          (center.summary?.info_unread_total ?? 0) +
          ' 条未读知会'
        "
        ><Bell :class="{ 'nc-ring': ringing }" @animationend="ringing = false" :size="20" /><span
          v-if="center.count"
          class="nc-count"
          >{{ center.count > 99 ? '99+' : center.count }}</span
        ><i v-else-if="center.summary?.info_unread_total" class="nc-info-dot" /></Button
    ></component>
    <component
      :is="mobile ? DrawerContent : PopoverContent"
      class="nc-popover"
      :class="{ 'nc-bell-sheet': mobile }"
      v-bind="mobile ? { side: 'bottom', showCloseButton: false } : { align: 'end', sideOffset: 12 }"
      aria-label="待办与消息"
      @close-auto-focus="restoreMobileFocus"
      @keydown.esc.capture="closeMobileOnEscape"
    >
      <span v-if="mobile" class="nc-grip" /><DrawerDescription v-if="mobile" class="sr-only"
        >查看待办、最新进展与知会，打开源单据。</DrawerDescription
      >
      <header class="nc-bell-head">
        <component :is="mobile ? DrawerTitle : 'h2'">待办与消息</component>
        <div class="nc-tools">
          <WorkCenterHealth v-model:open="healthOpen" badge :snapshot="center.bell" :syncing="syncing" /><WorkIconButton
            :icon="RefreshCw"
            label="刷新事项"
            :disabled="syncing"
            @activate="center.refresh()"
          /><WorkIconButton :icon="X" label="关闭通知面板" @activate="open(false)" />
        </div>
      </header>
      <Tabs class="nc-bell-tabs" :model-value="tab" @update:model-value="changeTab">
        <TabsList class="nc-bell-tablist" aria-label="通知类别">
          <TabsTrigger v-for="item in tabs" :key="item.id" :value="item.id" :title="item.hint" :aria-label="item.count ? `${item.label} ${item.count}` : item.label">
            <component :is="item.icon" :size="15" aria-hidden="true" />{{ item.label }}
            <span v-if="item.count" class="nc-bell-tab-count">{{ item.count }}</span>
          </TabsTrigger>
        </TabsList>
        <WorkCenterHealth
          :snapshot="center.bell"
          :syncing="syncing"
          @retry="center.refresh()"
          @navigate="open(false)"
        />
        <div v-if="(center.error && center.bell?.health.status !== 'stale') || tabError" role="alert" class="nc-alert">
          <span>{{ tabError || center.error }}</span>
          <Button size="xs" variant="ghost" @click="tabError ? retryTab() : center.refresh()">重试</Button>
        </div>
        <TabsContent v-for="item in tabs" :key="item.id" :value="item.id" class="nc-bell-list" :aria-busy="tab === item.id && loading">
          <template v-if="tab === item.id">
            <div v-if="loading" class="nc-skeletons" role="status" aria-label="加载事项">
              <i v-for="n in 3" :key="n" class="skeleton-shimmer" />
            </div>
            <template v-else>
              <section v-for="group in groups" :key="group.name">
                <h3 v-if="group.name" class="nc-group-heading">{{ group.name }}</h3>
                <WorkEntryRow
                  v-for="entry in group.items"
                  :key="entry.id"
                  :entry="entry"
                  compact
                  :busy="center.personalBusy"
                  :server-time="serverTime"
                  @open="actions.open(entry, tab)"
                  @preview="actions.preview(entry, tab)"
                  @snooze-hour="snooze"
                  @read="center.patch(entry, { observed_content_version: entry.content_version })"
                />
              </section>
              <p v-if="!entries.length && !center.error && !tabError" class="nc-empty-small">{{ empty }}</p>
            </template>
          </template>
        </TabsContent>
      </Tabs>
      <footer class="nc-bell-footer">
        <WorkIconButton
          :icon="center.preferences.sound_enabled ? Volume2 : VolumeX"
          :label="center.preferences.sound_enabled ? '静音' : '开启声音提醒'"
          :pressed="center.preferences.sound_enabled"
          @activate="center.savePreferences({ sound_enabled: !center.preferences.sound_enabled })"
        /><Button
          v-if="tab === 'info' && entries.some((e) => e.personal.read_state === 'unread')"
          size="sm"
          variant="ghost"
          :disabled="center.personalBusy"
          @click="center.markVisibleRead(entries.filter((e) => e.personal.read_state === 'unread'))"
          ><CheckCheck :size="15" />本页已读</Button
        ><Button as-child variant="link" class="ml-auto"
          ><RouterLink :to="{ name: 'notification-center', query: { view: tab } }" @click="open(false)"
            >打开事项工作台<ArrowUpRight :size="15" /></RouterLink
        ></Button>
      </footer>
    </component>
  </component>
</template>
