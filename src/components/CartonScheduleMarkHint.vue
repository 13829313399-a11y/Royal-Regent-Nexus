<script setup lang="ts">
import { computed } from 'vue'
import type { ScheduleMarkHint, ScheduleMarkPreview } from '@/features/carton-procurement/useScheduleMarks'

const props = defineProps<{ hint: ScheduleMarkHint; allowed: boolean; contract: string; item: string }>()
const emit = defineEmits<{ open: [preview: ScheduleMarkPreview] }>()
const preview = computed<ScheduleMarkPreview | null>(() => {
  const { batch, row, policy } = props.hint
  if (!props.allowed || !row?.source_fingerprint || row.status === 'RESTRICTED') return null
  return { contract: props.contract, policy, context: { source: 'SCHEDULE', kind: 'SCHEDULE', id: batch,
    sheet: row.source_sheet, row: row.source_row, fingerprint: row.source_fingerprint } }
})
const label = computed(() => {
  const { row, policy, loading, error } = props.hint
  if (!props.allowed) return '无查看权限'
  if (loading) return '读取中…'
  if (error) return '读取失败'
  if (row?.status === 'RESTRICTED') return '无客户权限'
  if (policy === 'ASSET_V1' && row?.status_label) return row.status_label
  if (row?.status === 'UPLOADED') return `已确认（${row.asset_ids.length}）`
  if (row?.status === 'MISSING') return '暂无已确认箱唛'
  return row?.status === 'REVIEW' ? '关联待核' : '未读取'
})
const tone = computed(() => {
  if (!props.allowed || props.hint.loading) return 'border-slate-200 bg-slate-50 text-slate-600'
  if (props.hint.error) return 'border-red-200 bg-red-50 text-red-700'
  return props.hint.row?.status === 'UPLOADED'
    ? 'border-teal-200 bg-teal-50 text-teal-800' : 'border-amber-200 bg-amber-50 text-amber-800'
})
</script>

<template>
  <component :is="preview ? 'button' : 'span'" :type="preview ? 'button' : undefined"
    :aria-label="`${preview ? '查看排期箱唛' : '排期箱唛状态'} ${contract} ${item}`"
    :title="hint.error ? '读取失败，可刷新重试，不影响下单' : '箱唛 · ' + label"
    class="mt-1 block w-fit max-w-full truncate rounded-md border px-1.5 py-0.5 text-[11px] font-semibold"
    :class="[tone, { 'hover:underline': preview }]" @click="preview && emit('open', preview)">
    箱唛 · {{ label }}
  </component>
</template>
