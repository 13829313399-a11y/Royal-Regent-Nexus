<script setup lang="ts">
import { ref, watch } from 'vue'
import type { MailReviewTarget } from '@/api/shippingMail'
import ShippingBulkTruckSheetPanel from './ShippingBulkTruckSheetPanel.vue'
import ShippingGeneratedDocs from './ShippingGeneratedDocs.vue'
import type { MailSheetSource } from './mailScheduleChoice'

const props = defineProps<{ factoryId: string; initialTaskId?: string; initialTaskRevision?: number }>()
const emit = defineEmits<{
  notify: [message: string]
  back: []
  'review-mail': [mail: MailReviewTarget]
}>()

const seedTaskId = ref('')
const seedHeader = ref<Record<string, unknown> | null>(null)
const seedLines = ref<Array<Record<string, unknown>> | null>(null)
const pickedSchedule = ref(false)
let confirmChoice: (() => void) | undefined

watch([() => props.initialTaskId, () => props.initialTaskRevision], ([taskId]) => {
  if (!taskId) return
  seedTaskId.value = ''
  seedHeader.value = null
  seedLines.value = null
  pickedSchedule.value = false
  confirmChoice = undefined
})

function importTruck(payload: MailSheetSource, onImported?: () => void) {
  if (payload.sourceFactoryId && payload.sourceFactoryId !== props.factoryId) {
    emit('notify', '请重新选择本厂车单资料')
    return
  }
  const header = { ...payload.header }
  const line = payload.lines[0] || {}
  pickedSchedule.value = !!payload.pickedSchedule
  confirmChoice = onImported
  if (!pickedSchedule.value) {
    header.brandName = header.brandName || header.brandNote || line.brand || line.tradingHouse || ''
    header.poNo = header.poNo || line.po || line.cartonMark || ''
    header.filingCode = header.filingCode || line.filingCode || line.product_code || ''
  }
  header.contractNo = header.contractNo || line.contract || ''
  header.bookingNo = header.bookingNo || header.soNo || line.so || ''
  header.sailingDate = header.sailingDate || header.sheetDate || ''
  seedTaskId.value = payload.taskId
  seedHeader.value = header
  seedLines.value = payload.lines?.length ? [...payload.lines] : null
  if (!pickedSchedule.value) emit('notify', '已导入车单/散货单。')
}

function onChoiceImported() {
  confirmChoice?.()
  confirmChoice = undefined
}
</script>

<template>
  <section class="space-y-4" aria-label="车的出货单">
    <ShippingGeneratedDocs :factory-id="factoryId" module="truck" label="车的出货单" heading="邮件信息资料"
      @review-mail="emit('review-mail', $event)"
      :initial-mail-task-id="initialTaskId" :initial-mail-revision="initialTaskRevision" @import-truck="importTruck" />

    <ShippingBulkTruckSheetPanel :factory-id="factoryId" :initial-task-id="seedTaskId || initialTaskId" :initial-task-revision="initialTaskRevision"
      :initial-header="seedHeader" :initial-lines="seedLines" :picked-schedule="pickedSchedule"
      @choice-imported="onChoiceImported" @notify="emit('notify', $event)" @back="emit('back')" />
  </section>
</template>
