<script setup lang="ts">
import { ref, watch } from 'vue'
import ShippingBulkTruckSheetPanel from './ShippingBulkTruckSheetPanel.vue'
import ShippingGeneratedDocs from './ShippingGeneratedDocs.vue'

const props = defineProps<{ factoryId: string; initialTaskId?: string; initialTaskRevision?: number }>()
const emit = defineEmits<{ notify: [message: string]; back: [] }>()

const seedTaskId = ref('')
const seedHeader = ref<Record<string, unknown> | null>(null)
const seedLines = ref<Array<Record<string, unknown>> | null>(null)

watch([() => props.initialTaskId, () => props.initialTaskRevision], ([taskId]) => {
  if (!taskId) return
  seedTaskId.value = ''
  seedHeader.value = null
  seedLines.value = null
})

function importTruck(payload: { taskId: string; header: Record<string, unknown>; lines: Array<Record<string, unknown>> }) {
  const header = { ...payload.header }
  const line = payload.lines[0] || {}
  header.brandName = header.brandName || header.brandNote || line.brand || line.tradingHouse || ''
  header.contractNo = header.contractNo || line.contract || ''
  header.poNo = header.poNo || line.po || line.cartonMark || ''
  header.bookingNo = header.bookingNo || header.soNo || line.so || ''
  header.filingCode = header.filingCode || line.filingCode || line.product_code || ''
  header.sailingDate = header.sailingDate || header.sheetDate || ''
  seedTaskId.value = payload.taskId
  seedHeader.value = header
  seedLines.value = payload.lines?.length ? [...payload.lines] : null
  emit('notify', '已导入盐田散货 W 车。')
}
</script>

<template>
  <section class="space-y-4" aria-label="车的出货单">
    <ShippingGeneratedDocs :factory-id="factoryId" module="truck" label="车的出货单" heading="邮件信息资料"
      :initial-mail-task-id="initialTaskId" :initial-mail-revision="initialTaskRevision" @import-truck="importTruck" />

    <ShippingBulkTruckSheetPanel :factory-id="factoryId" :initial-task-id="seedTaskId || initialTaskId" :initial-task-revision="initialTaskRevision" :initial-header="seedHeader" :initial-lines="seedLines" @notify="emit('notify', $event)" @back="emit('back')" />
  </section>
</template>
