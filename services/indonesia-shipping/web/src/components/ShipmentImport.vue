<script setup lang="ts">
import { ref } from 'vue'
import { FileSpreadsheet } from '@lucide/vue'
import { useImportReview } from '../features/shipments/importReview'
import { ImportReviewTable } from '../features/shipments/ImportReviewTable'
import type { ExistingShipmentImportRow, ShipmentImportItem } from '../utils/shipmentImport'
import type { Material } from '../api/client'
import IndoButton from './ui/IndoButton.vue'
import { useNavigationDraft } from '../auth/navigationState'
const p = defineProps<{
  existing: ExistingShipmentImportRow[]
  materials: ReadonlyMap<number, Material>
  onImport: (rows: ShipmentImportItem[], targets: number[], reviewedTargets?: readonly (number | undefined)[]) => boolean | void
}>()
const review = useImportReview(p),
  file = ref<HTMLInputElement>()
useNavigationDraft(
  () => review.rows !== null,
  () => review.busy,
)
function change(e: Event) {
  const input = e.target as HTMLInputElement
  const item = input.files?.[0]
  input.value = ''
  if (item) void review.read(item)
}
</script>
<template>
  <IndoButton size="sm" variant="outline" :loading="review.busy" @click="file?.click()">
    <FileSpreadsheet :size="14" />
    Excel 导入走货资料
  </IndoButton>
  <input
    name="shipment-import-file"
    ref="file"
    type="file"
    accept=".xlsx"
    hidden
    aria-label="选择走货资料 Excel"
    @change="change"
  />
  <ImportReviewTable :review="review" />
</template>
