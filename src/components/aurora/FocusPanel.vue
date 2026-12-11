<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ArrowRight, ChevronRight, CircleCheck, Clock3, ListChecks, RefreshCw } from '@lucide/vue'
import { useWorkCenterStore } from '@/stores/workCenter'
import { workHealth, workEmptyState } from '@/features/work-center/health'
import { aging, isSnoozed, recentActivityTime } from '@/features/work-center/time'
import { entryProgress, entryTitle, factoryLabel, moduleMeta } from '@/features/work-center/metadata'
import { useWorkActions } from '@/features/work-center/useWorkActions'
import { formatBusinessDateTime } from '@/lib/dateTime'
import type { WorkEntry } from '@/features/work-center/types'
defineProps<{ enabled: boolean }>()
const center = useWorkCenterStore(),
  actions = useWorkActions()
const showRest = ref(false)
const snap = computed(() => center.bell)
const health = computed(() => workHealth(snap.value))
const items = computed(
  () =>
    snap.value?.items
      .filter(
        (row) => row.kind === 'task' && row.can_act_now && !isSnoozed(row, snap.value?.context.server_time),
      )
      .slice(0, 5) ?? [],
)
const rows = computed(() => items.value.map(item => {
  const serverTime = snap.value?.context.server_time
  return {
    item,
    title: entryTitle(item),
    attribution: [...new Set([factoryLabel(item), moduleMeta(item.module).label, item.department_label].filter(Boolean))].join(' · '),
    progress: entryProgress(item),
    updated: recentActivityTime(item, serverTime),
    overdue: aging(item, serverTime).tone === 'overdue',
  }
}))
const shortcuts = computed(() => [
  { label: '今日进展', count: snap.value?.summary.recent_activity_total, query: { view: 'activity' } },
  { label: '未读知会', count: snap.value?.summary.info_unread_total, query: { view: 'info', unread: '1' } },
  { label: '我在等待', count: snap.value?.summary.waiting_total, query: { view: 'waiting' } },
].filter(item => !!item.count))
watch(
  () => items.value[0]?.id,
  () => {
    showRest.value = false
  },
)
function activate(row: WorkEntry) {
  if (items.value.includes(row)) void actions.open(row)
}
const stamp = computed(() => formatBusinessDateTime(snap.value?.health.as_of, { fallback: '' }).slice(5))
</script>
<template>
  <section class="av-panel av-focus" aria-labelledby="av-focus-title">
    <header class="av-section">
      <h2 id="av-focus-title">
        <ListChecks />我的待办 <b v-if="enabled && snap">{{ snap.summary.actionable_total }}</b>
      </h2>
      <span>全部授权范围</span>
    </header>
    <p v-if="!enabled" class="av-message">事项汇总未启用，请从顶栏查看通知。</p>
    <template v-else>
      <nav v-if="shortcuts.length" class="av-focus-shortcuts" aria-label="我的待办快捷视图">
        <RouterLink
          v-for="shortcut in shortcuts"
          :key="shortcut.label"
          :to="{ path: '/notifications', query: shortcut.query }"
          >{{ shortcut.label }} <b>{{ shortcut.count }}</b></RouterLink>
      </nav>
      <div v-if="center.error || health" class="av-notice" role="status">
        <strong>{{ center.error || health?.title }}</strong>
        <p>{{ health?.description }}</p>
        <small v-if="stamp">上次同步 {{ stamp }}</small>
        <button :disabled="center.syncing" @click="center.refresh()"><RefreshCw :size="14" />重新同步</button>
      </div>
      <div v-if="!snap && !center.error" role="status" class="av-loading">
        正在同步事项…<i v-for="i in 4" :key="i" />
      </div>
      <ul v-else-if="rows.length" id="st-tasks" class="av-tasks" :class="{ 'st-expanded': showRest }">
        <li v-for="(row, index) in rows" :key="row.item.id">
          <button @click="activate(row.item)">
            <i :data-priority="row.item.priority" aria-hidden="true" />
            <span v-if="index === 0" class="st-next">优先查看</span>
            <span class="av-task-copy">
              <strong>{{ row.title }}</strong>
              <small>{{ row.attribution }} · {{ row.progress }}<template v-if="row.updated.text"> · <time :datetime="row.updated.dateTime" :title="row.updated.exact">{{ row.updated.text }}</time></template></small>
            </span>
            <em v-if="row.overdue" class="av-overdue" :title="row.item.priority_reasons.join(' · ')">逾期</em>
            <em v-else-if="row.item.priority === 'urgent'" :title="row.item.priority_reasons.join(' · ')">紧急</em>
            <em v-else-if="row.item.priority === 'high'" class="av-important">优先</em>
            <span v-if="index === 0" class="st-open">查看事项 <ArrowRight :size="16" /></span>
            <ChevronRight v-else :size="16" />
          </button>
        </li>
      </ul>
      <p v-else-if="snap && !center.error && !health?.warning" class="av-message" role="status">
        <template v-if="snap.summary.actionable_total"
          ><Clock3 />{{
            snap.summary.snoozed_total
              ? '有事项已设稍后提醒，可查看全部待办。'
              : '暂无优先显示的事项，请进入工作台查看。'
          }}</template
        >
        <template v-else
          ><CircleCheck />{{ workEmptyState(snap, 'todo').title }}
          {{ workEmptyState(snap, 'todo').description }}</template
        >
      </p>
      <button
        v-if="items.length > 1"
        class="st-rest"
        aria-controls="st-tasks"
        :aria-expanded="showRest"
        @click="showRest = !showRest"
      >
        {{ showRest ? '收起待办预览' : '再看 ' + (items.length - 1) + ' 条待办' }}
      </button>
      <footer class="av-foot">
        <span>{{ stamp ? stamp + ' 同步' : '' }}</span
        ><RouterLink to="/notifications">全部事项 <ArrowRight :size="15" /></RouterLink>
      </footer>
    </template>
  </section>
</template>
