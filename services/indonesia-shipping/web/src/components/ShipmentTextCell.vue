<script setup lang="ts">
import { textDraft, registerCellDraft } from '../features/shipments/drafts'
const p = defineProps<{
  value?: string
  onCommit: (s: string) => boolean | void | Promise<boolean | void>
  multiline?: boolean
  format?: (s: string) => string
}>()
const model = textDraft(p)
const { draft } = model
registerCellDraft(
  () => model.commit(),
  () => model.pending.value,
)
const val = (e: Event) => (e.currentTarget as HTMLInputElement).value
</script>
<template>
  <component
    name="shipment-text"
    :is="multiline ? 'textarea' : 'input'"
    :rows="multiline ? 2 : undefined"
    :value="draft"
    @input="model.change(val($event))"
    @compositionstart="model.compositionStart"
    @compositionend="model.compositionEnd(val($event))"
    @blur="model.blur(val($event))"
    @keydown="model.escape"
  />
</template>
