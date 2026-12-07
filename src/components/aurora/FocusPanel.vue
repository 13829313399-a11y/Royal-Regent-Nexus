<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ArrowRight, ChevronRight, CircleCheck, Clock3, ListChecks, RefreshCw } from '@lucide/vue'
import { useWorkCenterStore } from '@/stores/workCenter'
import { workHealth, workEmptyState } from '@/features/work-center/health'
import { isSnoozed } from '@/features/work-center/time'
import { useWorkActions } from '@/features/work-center/useWorkActions'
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
watch(
  () => items.value[0]?.id,
  () => {
    showRest.value = false
  },
)
function factory(row: WorkEntry) {
  const a = row.source_factory,
    b = row.execution_factory
  return a && b && a.id !== b.id ? a.label + ' → ' + b.label : a?.label || b?.label || '集团'
}
function activate(row: WorkEntry) {
  if (items.value.includes(row)) void actions.open(row)
}
const stamp = computed(() => {
  const at = Date.parse(snap.value?.health.as_of ?? '')
  return Number.isFinite(at)
    ? new Date(at).toLocaleString('zh-CN', {
        month: 'numeric',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      })
    : ''
})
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
      <div v-if="center.error || health" class="av-notice" role="status">
        <strong>{{ center.error || health?.title }}</strong>
        <p>{{ health?.description }}</p>
        <small v-if="stamp">上次同步 {{ stamp }}</small>
        <button :disabled="center.syncing" @click="center.refresh()"><RefreshCw :size="14" />重新同步</button>
      </div>
      <div v-if="!snap && !center.error" role="status" class="av-loading">
        正在同步事项…<i v-for="i in 4" :key="i" />
      </div>
      <ul v-else-if="items.length" id="st-tasks" class="av-tasks" :class="{ 'st-expanded': showRest }">
        <li v-for="(item, index) in items" :key="item.id">
          <button @click="activate(item)">
            <i :data-priority="item.priority" aria-hidden="true" />
            <span v-if="index === 0" class="st-next">优先查看</span>
            <span
              >{{ item.title
              }}<small>{{ factory(item) }} · {{ item.stage_label || item.department_label }}</small></span
            >
            <em v-if="item.priority === 'urgent'" :title="item.priority_reasons.join(' · ')">紧急</em>
            <em v-else-if="item.priority === 'high'" class="av-important">优先</em>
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
