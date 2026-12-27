<script setup lang="ts">
import { computed, ref } from 'vue'
import type { WarehouseDocument } from '@/api/warehouseOperations'
import { semiMatches, semiVoucher } from './semiPresentation'
import { externalOutputProgress } from './semiProcessingChoices'
const props = defineProps<{
  tasks: WarehouseDocument[]
  documents: WarehouseDocument[]
  selected: string[]
  atLimit: boolean
}>()
const emit = defineEmits<{ select: [id: string, selected: boolean] }>()
const search = ref('')
const rows = computed(() => {
  const q = search.value.trim()
  const sendIds = new Set(
    props.documents.filter((s) => s.kind === 'PROCESS_SEND' && !s.reversed).map((s) => s.data.task_id),
  )
  return props.tasks
    .filter(
      (t) =>
        !t.read_only &&
        sendIds.has(t.id) &&
        (!q ||
          semiMatches(
            [t.data.source_no, t.data.production_no, t.data.item_code, t.data.item_name, t.data.due_date].join(' '),
            q,
          )),
    )
    .map((t) => ({
      t,
      count: props.selected.filter((id) => id === t.id).length,
      progress: externalOutputProgress(t, props.documents),
    }))
})
function choose(event: Event, id: string) {
  const checkbox = event.target as HTMLInputElement
  const value = checkbox.checked
  // Keep the selection bound to real lines, including after cancellation.
  checkbox.checked = !value
  emit('select', id, value)
}
</script>

<template>
  <details v-if="tasks.length > 1" class="group-tasks" open>
    <summary>勾选本趟原单 · 已选 {{ selected.filter(Boolean).length }} 行</summary>
    <input
      v-if="tasks.length > 5"
      v-model.trim="search"
      type="search"
      aria-label="查找本趟原单"
      placeholder="加工单、生产单、产品、应回日期"
    />
    <div class="picker-lines">
      <label v-for="{ t, count, progress } in rows" :key="t.id">
        <input
          type="checkbox"
          :checked="!!count"
          :disabled="count > 1 || (!count && atLimit)"
          :aria-label="'选择原单 ' + t.data.source_no + ' / ' + t.data.source_line"
          @change="choose($event, t.id)"
        />
        <strong
          >{{ semiVoucher(t.data.source_no) }} / {{ t.data.source_line }} · {{ t.data.item_name }}
          {{ t.data.item_code }}</strong
        >
        <span>{{ t.data.production_no || '独立委外' }}{{ t.data.due_date ? ' · 应回 ' + t.data.due_date : '' }}</span>
        <span v-if="count > 1">已分 {{ count }} 行，可在明细内移除</span>
        <span v-else
          >待点 {{ progress.arrived }} {{ t.data.unit }} · 尚未送到 {{ progress.notArrived }} {{ t.data.unit }}</span
        >
      </label>
      <p v-if="!rows.length" role="status">没有匹配的已发料任务</p>
    </div>
  </details>
</template>

<style scoped>
.group-tasks {
  min-width: 0;
  font-size: 13px;
  border-block: 1px solid var(--border);
  padding: 5px 0;
}
.group-tasks summary {
  cursor: pointer;
  min-height: 32px;
  line-height: 32px;
  color: var(--primary);
  font-weight: 600;
}
.group-tasks input[type='search'] {
  max-width: 100%;
  width: 330px;
  min-height: 34px;
  border: 1px solid var(--input);
  border-radius: var(--radius);
  padding: 4px 9px;
}
.picker-lines {
  max-height: 162px;
  overflow: auto;
  overscroll-behavior: contain;
}
.picker-lines label {
  display: grid;
  align-items: center;
  grid-template-columns: auto minmax(170px, 1.35fr) minmax(136px, 1fr) minmax(144px, 1fr);
  gap: 3px 10px;
  padding: 7px 8px;
  min-height: 36px;
  overflow-wrap: anywhere;
  cursor: pointer;
}
.picker-lines label:has(:checked) {
  background: var(--muted);
}
.picker-lines label:focus-within {
  outline: 2px solid var(--ring);
  outline-offset: -2px;
}
.picker-lines label span {
  font-variant-numeric: tabular-nums;
  color: var(--muted-foreground);
}
.picker-lines input[type='checkbox'] {
  width: 17px;
  height: 17px;
  accent-color: var(--primary);
}
@media (max-width: 720px) {
  .picker-lines label {
    grid-template-columns: auto minmax(0, 1fr);
  }
  .picker-lines label span {
    grid-column: 2;
  }
  .picker-lines {
    max-height: 200px;
  }
}
</style>
