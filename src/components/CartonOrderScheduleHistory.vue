<script setup lang="ts">
import { ref, watch } from 'vue'
import { cartonProcurementApi, type CartonScheduleChangeEntry } from '@/api/cartonProcurement'
import type { SchedulePoint } from '@/features/carton-procurement/scheduleSummary'
import { formatBusinessDateTime } from '@/lib/dateTime'
import { getApiErrorMessage } from '@/lib/http'

const props = defineProps<{ factoryId: string; orderNo: string }>()
const emit = defineEmits<{ source: [point: SchedulePoint] }>()
const items = ref<CartonScheduleChangeEntry[]>([])
const loading = ref(false)
const error = ref('')
const retry = ref(0)

watch([() => props.factoryId, () => props.orderNo, retry], async ([factory, order], _, onCleanup) => {
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  items.value = []
  error.value = ''
  loading.value = true
  try {
    const changes = await cartonProcurementApi.orderScheduleChanges(factory, order, controller.signal)
    if (!controller.signal.aborted) items.value = changes
  } catch (cause) {
    if (!controller.signal.aborted) error.value = getApiErrorMessage(cause)
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}, { immediate: true, flush: 'sync' })
</script>

<template>
  <section v-if="loading || error || items.length" aria-label="来源排期与变更记录" class="rounded-xl border border-border px-4 py-3 text-xs">
    <h3 class="font-semibold text-foreground">来源排期与变更记录</h3>
    <p v-if="loading" role="status" class="mt-2 text-muted-foreground">正在读取变更记录…</p>
    <p v-else-if="error" role="alert" class="mt-2 text-amber-800">
      {{ error }} <button type="button" class="ml-2 underline" @click="retry++">重新读取</button>
    </p>
    <ol v-else class="mt-2 max-h-56 space-y-3 overflow-y-auto">
      <li v-for="entry in items" :key="[entry.batch_id, entry.source_sheet, entry.source_row].join(':')" class="border-l-2 border-teal-200 pl-3">
        <p class="text-muted-foreground"><time :datetime="entry.imported_at">{{ formatBusinessDateTime(entry.imported_at) }}</time> · 排期导入<button v-if="entry.source_sheet && entry.source_row" type="button" class="ml-2 font-semibold text-teal-800 underline"
          @click="emit('source', { batch_id: entry.batch_id, source_sheet: entry.source_sheet, source_row: entry.source_row })">{{ entry.source_sheet }} 第 {{ entry.source_row }} 行</button></p>
        <p v-for="(change, changeIndex) in entry.changes" :key="changeIndex" class="mt-1 break-words">
          <template v-if="!change.before && change.after">{{ change.field }}补填为 <strong>{{ change.after }}</strong></template>
          <template v-else>{{ change.field }}：{{ change.before || '未填' }} → <strong>{{ change.after || '未填' }}</strong></template>
        </p>
      </li>
    </ol>
  </section>
</template>
