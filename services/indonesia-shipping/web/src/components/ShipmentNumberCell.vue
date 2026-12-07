<script setup lang="ts">
import { numberDraft, registerCellDraft } from '../features/shipments/drafts'
const p = defineProps<{
  value?: number
  onCommit: (n: number) => boolean | void | Promise<boolean | void>
  integer?: boolean
  precision?: number
  title?: string
}>()
const { draft, pending, reset, commit } = numberDraft(p)
registerCellDraft(commit, () => pending.value)
function input(e: Event) {
  const el = e.target as HTMLInputElement
  draft.value = Number.isFinite(el.valueAsNumber) ? el.valueAsNumber : null
}
function blur() {
  if (draft.value != null && draft.value !== p.value) {
    draft.value = Math.max(
      0,
      p.integer
        ? Math.round(draft.value)
        : p.precision != null
          ? Number(draft.value.toFixed(p.precision))
          : draft.value,
    )
  }
  return commit()
}
</script>
<template>
  <input
    name="shipment-number"
    type="number"
    min="0"
    :step="integer ? 1 : precision == null ? 0.0001 : 10 ** -precision"
    :value="draft ?? ''"
    :title="title"
    @input="input"
    @blur="blur"
    @keydown.esc="reset"
  />
</template>
