<script setup lang="ts">
import { computed } from 'vue'
import { labels, type History } from './model'

const p = defineProps<{ logs: History['logs'] }>()
const days = computed(() => {
  const groups = new Map<string, History['logs']>()
  for (const entry of p.logs) {
    const day = entry.stamp.slice(0, 10)
    const group = groups.get(day) ?? []
    group.push(entry)
    groups.set(day, group)
  }
  return Array.from(groups)
})
function operation(entry: History['logs'][number]) {
  if (entry.kind === 'move' && entry.details?.joint === 'adopt') return '采纳联合试排'
  if (entry.kind === 'move' && entry.details?.joint === 'undo') return '撤销联合试排'
  if (entry.kind === 'move' && entry.details?.pace === 'adopt') return '采纳调机建议'
  if (entry.kind === 'move' && entry.details?.pace === 'undo') return '撤销调机建议'
  const status = entry.details?.status
  if (entry.kind === 'status' && typeof status === 'string' && status)
    return status === '恢复' ? '恢复排期' : '改为' + status
  if (entry.kind === 'order' && entry.details?.old === null) return '新增订单'
  return labels[entry.kind] || entry.kind
}
</script>

<template>
  <p v-if="!logs.length" role="status">暂无排期记录</p>
  <div v-for="[day, events] in days" :key="day" class="ic-record-day">
    <h4>{{ day }}</h4>
    <ol>
      <li v-for="entry in events" :key="entry.version">
        <time :datetime="entry.stamp" :title="entry.stamp.replace('T', ' ')">{{
          entry.stamp.slice(11, 16)
        }}</time>
        <span>{{ operation(entry) }}</span>
        <span class="ic-log-actor">{{ entry.actor }}</span>
        <small>V{{ entry.version }}</small>
      </li>
    </ol>
  </div>
</template>

<style scoped>
.ic-record-day h4 {
  font-size: 12px;
  margin: 14px 0 5px;
  color: #536a84;
  font-weight: 600;
}
.ic-record-day ol {
  padding: 0;
  margin: 0;
  list-style: none;
}
.ic-record-day li {
  --time-width: 42px;
  --gap: 10px;
  position: relative;
  display: grid;
  grid-template-columns: var(--time-width) minmax(0, 1.3fr) minmax(0, 1fr) auto;
  column-gap: var(--gap);
  align-items: baseline;
  font-size: 13px;
  line-height: 1.5;
  padding: 7px 0;
  overflow-wrap: anywhere;
}
.ic-record-day time + span {
  padding-left: 19px;
}
.ic-record-day li::before {
  content: '';
  position: absolute;
  top: 14px;
  left: calc(var(--time-width) + var(--gap));
  width: 6px;
  height: 6px;
  background: #8399b2;
  border-radius: 50%;
}
.ic-record-day li:not(:last-child)::after {
  content: '';
  position: absolute;
  left: calc(var(--time-width) + var(--gap) + 2.5px);
  width: 1px;
  background: #d9e2ee;
  top: 23px;
  bottom: -11px;
}
.ic-record-day time,
.ic-record-day small,
.ic-log-actor {
  color: #546b84;
  font-size: 12px;
}
.ic-record-day small {
  min-width: 38px;
  text-align: right;
}
@media (max-width: 480px) {
  .ic-record-day li {
    --time-width: 36px;
    --gap: 8px;
    grid-template-columns: var(--time-width) minmax(0, 1fr) auto;
    row-gap: 1px;
  }
  .ic-log-actor {
    grid-column: 2 / 4;
    grid-row: 2;
    padding-left: 19px;
  }
}
</style>
