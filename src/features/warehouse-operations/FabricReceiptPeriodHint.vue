<script setup lang="ts">
import { ref, watch } from 'vue'
import { fabricMonthCloseApi } from '@/api/fabricMonthClose'

const props = defineProps<{ date: string }>()
const period = ref('')
watch(() => props.date, async (day, _, cleanup) => {
  period.value = ''
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return
  const request = new AbortController()
  cleanup(() => request.abort())
  try {
    const month = await fabricMonthCloseApi.periodForReceipt(day, request.signal)
    if (!request.signal.aborted) period.value = month
  } catch {
    // The saved voucher still displays the server-confirmed period.
  }
}, { immediate: true })
</script>

<template>
  <p v-if="period && period !== date.slice(0, 7)" class="fabric-period-hint" role="status">
    已过入库截账日，实收日期仍为 {{ date }}，本笔金额归入 {{ period }}。
  </p>
</template>

<style scoped>
.fabric-period-hint { grid-column: 1 / -1; border-inline-start: 2px solid var(--primary); padding: .35rem .6rem; font-size: .83rem; color: var(--foreground); background: var(--muted); }
</style>
