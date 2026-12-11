<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref, watch } from 'vue'
import { Activity, Archive, ArrowUpRight, Check, Pin, X } from '@lucide/vue'
import { Button } from '@/components/ui'
import { useWorkCenterStore } from '@/stores/workCenter'
import { workCenterApi } from '@/api/workCenter'
import { formatBusinessDateTime } from '@/lib/dateTime'
import { activityDescription, canArchive, entrySummary, entryTitle, factoryLabel, moduleMeta, recordedProgress, responsibilityLabel, stageLabel } from './metadata'
import { recentActivityTime } from './time'
import { entryRoute } from './routes'
import { useWorkActions } from './useWorkActions'
import WorkIconButton from './WorkIconButton.vue'
import WorkSnoozePopover from './WorkSnoozePopover.vue'
import WorkStageStepper from './WorkStageStepper.vue'
import type { WorkEntry, WorkEvent } from './types'

const props = defineProps<{ entry: WorkEntry; spatial?: boolean; sheet?: boolean }>()
defineEmits<{ close: [] }>()
const center = useWorkCenterStore(),
  actions = useWorkActions()
const timeline = ref<WorkEvent[]>([])
const cursor = ref<string | null>(null),
  historyError = ref(''),
  loading = ref(false)
const title = ref<HTMLElement>()
const viewer = computed(() => center.snapshot?.context.viewer_key)
const activityKey = computed(() => {
  const latest = props.entry.latest_activity
  return latest ? JSON.stringify([latest.occurred_at, latest.kind, latest.actor_name, latest.summary]) : props.entry.updated_at
})
let generation = 0
async function loadHistory(append = false) {
  const seq = ++generation,
    identity = viewer.value,
    id = props.entry.id
  loading.value = true
  historyError.value = ''
  try {
    const next = await workCenterApi.events(id, append ? (cursor.value ?? undefined) : undefined)
    if (seq !== generation || viewer.value !== identity || id !== props.entry.id) return
    timeline.value = append ? [...timeline.value, ...next.items] : next.items
    cursor.value = next.next_cursor
  } catch (error) {
    if (seq !== generation || viewer.value !== identity || id !== props.entry.id || center.accessDenied(error)) return
    const status = (error as { response?: { status?: number } }).response?.status
    if (status === 404 && center.selected?.id === id) {
      timeline.value = []
      center.clearSelection()
      center.detailError = '事项已失效或不在当前可见范围'
      void center.refresh()
      return
    }
    if (status === 409) cursor.value = null
    historyError.value = '经过暂时无法读取'
  } finally {
    if (seq === generation) loading.value = false
  }
}
watch(
  [() => props.entry.id, viewer, activityKey],
  () => {
    timeline.value = []
    cursor.value = null
    void loadHistory()
  },
  { immediate: true },
)
onUnmounted(() => {
  generation++
})
const summary = computed(() => entrySummary(props.entry))
const actionable = computed(() => props.entry.actions.find((action) => action.enabled))
const latest = computed(() => props.entry.latest_activity ?? timeline.value[0])
const recent = computed(() => recentActivityTime(props.entry, center.snapshot?.context.server_time))
const meta = computed(() => moduleMeta(props.entry.module))
const attribution = computed(() =>
  [factoryLabel(props.entry), props.entry.department_label, stageLabel(props.entry)].filter(Boolean).join(' · '),
)
async function markRead(event: MouseEvent) {
  if (center.personalBusy) return
  const button = event.currentTarget
  const id = props.entry.id
  const wasFocused = document.activeElement === button
  await center.patch(props.entry, { observed_content_version: props.entry.content_version })
  await nextTick()
  if (wasFocused && props.entry.id === id && document.activeElement === document.body && title.value?.isConnected) {
    title.value.focus({ preventScroll: true })
  }
}
</script>
<template>
  <section class="nc-detail" aria-label="事项预览">
    <header class="nc-detail-bar">
      <span class="nc-module-label"><span :data-rr-detail-target="spatial ? '' : undefined" class="nc-module-icon" :class="[meta.color, { 'rr-detail-target': spatial }]" aria-hidden="true"><component :is="meta.icon" :size="17" /></span>{{ meta.label }}</span
      ><span class="nc-tools"
        ><WorkIconButton
          :icon="Pin"
          :label="entry.personal.pinned ? '取消置顶' : '置顶'"
          :pressed="entry.personal.pinned"
          :disabled="center.personalBusy"
          @activate="
            center.patch(entry, {
              pinned: !entry.personal.pinned,
              state_version: entry.personal.state_version,
            })
          " /><WorkSnoozePopover
          v-if="entry.can_act_now"
          :entry="entry"
          :server-time="center.snapshot?.context.server_time" />
        <Button
          v-if="entry.personal.read_state === 'unread'"
          type="button"
          size="xs"
          variant="soft"
          :aria-disabled="center.personalBusy"
          @click="markRead"
          ><Check :size="14" />标为已读</Button>
        <WorkIconButton
          v-if="!sheet"
          :icon="X"
          label="关闭预览"
          @activate="$emit('close')"
      /></span>
    </header>
    <div class="nc-detail-body">
      <WorkStageStepper :entry="entry" />
      <h2 ref="title" tabindex="-1">{{ entryTitle(entry) }}</h2>
      <p class="nc-sub">{{ attribution }}</p>
      <p v-if="summary" class="nc-detail-summary">{{ summary }}</p>
      <div v-if="entry.why_me" class="nc-why">
        <div><strong>为什么需要我</strong><span>{{ responsibilityLabel(entry) }}</span></div>
        <p>{{ entry.why_me }}</p>
      </div>
      <section class="nc-latest" aria-label="最新进展">
        <h3><Activity :size="16" />最新进展</h3>
        <p v-if="latest"><strong v-if="latest.actor_name">{{ latest.actor_name }}</strong>{{ latest.actor_name ? ' · ' : '' }}{{ activityDescription(latest.summary, latest.actor_name) }}</p>
        <p v-else>{{ recordedProgress(entry) }}</p>
        <time v-if="latest?.occurred_at" :datetime="latest.occurred_at">{{ formatBusinessDateTime(latest.occurred_at) }}（上海时间）</time>
        <time v-else-if="recent.text" :datetime="recent.dateTime" :title="recent.exact">{{ recent.exact }}</time>
      </section>
      <div v-if="entry.unavailable_reason" class="nc-alert">{{ entry.unavailable_reason }}</div>
      <template v-if="entry.details?.length"
        ><h3>{{ entry.module === 'account_requests' ? '申请详情' : '单据详情' }}</h3>
        <dl class="nc-facts">
          <div v-for="field in entry.details" :key="field.label">
            <dt>{{ field.label }}</dt>
            <dd>{{ field.format === 'datetime' ? formatBusinessDateTime(field.value) : field.value }}</dd>
          </div>
        </dl></template
      >
      <p v-if="entry.due_at" class="nc-sub">业务期限 {{ formatBusinessDateTime(entry.due_at) }}</p>
      <section class="nc-history" :aria-busy="loading">
        <h3>流转经过</h3>
        <ol v-if="timeline.length" class="nc-timeline">
          <li v-for="event in timeline" :key="event.id">
            <span><strong v-if="event.actor_name">{{ event.actor_name }}</strong>{{ event.actor_name ? ' · ' : '' }}{{ activityDescription(event.summary, event.actor_name) }}</span>
            <time v-if="event.occurred_at" :datetime="event.occurred_at">{{ formatBusinessDateTime(event.occurred_at) }}（上海时间）</time>
          </li>
        </ol>
        <p v-else-if="!historyError" class="nc-sub">{{ loading ? '正在读取流转经过…' : '暂无已记录的流转经过' }}</p>
        <Button
          v-if="historyError || cursor"
          variant="ghost"
          size="sm"
          :disabled="loading"
          @click="loadHistory(!!cursor)"
          >{{ historyError ? '经过暂时无法读取 · 重试' : '加载更早经过' }}</Button>
      </section>
    </div>
    <footer class="nc-detail-footer">
      <Button
        v-if="actionable && (actionable.mode === 'refresh_identity' || entryRoute(entry))"
        class="w-full nc-source-action"
        @click="actions.open(entry)"
        >{{ actionable.mode === 'refresh_identity' ? '刷新账户信息' : entry.can_act_now ? '前往办理' : '查看源单据' }}<ArrowUpRight :size="16" /></Button>
      <p v-else class="nc-sub">源业务入口暂不可用</p>
      <div class="nc-tools">
        <Button
          v-if="entry.viewer_relation === 'watcher' && !canArchive(entry)"
          size="sm"
          variant="ghost"
          :disabled="center.personalBusy"
          @click="
            center.patch(entry, {
              following: entry.personal.following === false,
              state_version: entry.personal.state_version,
            })
          "
          >{{ entry.personal.following === false ? '恢复跟进' : '不再跟进' }}</Button
        >
        <Button
          v-if="canArchive(entry)"
          size="sm"
          variant="ghost"
          :disabled="center.personalBusy"
          @click="
            center.patch(entry, {
              archived: !entry.personal.archived_at,
              state_version: entry.personal.state_version,
            })
          "
          ><Archive :size="14" />{{ entry.personal.archived_at ? '取消归档' : '归档' }}</Button
        >
      </div>
    </footer>
  </section>
</template>
