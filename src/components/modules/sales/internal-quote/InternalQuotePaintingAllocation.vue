<script setup lang="ts">
import type { ApiInternalQuoteImportPreview, PaintingAllocations } from '@/api/internalQuote'
import InternalQuoteImportAssignment from './InternalQuoteImportAssignment.vue'

const props = defineProps<{ preview: ApiInternalQuoteImportPreview; disabled: boolean }>()
const allocations = defineModel<PaintingAllocations>({ required: true })
function setStyle(quoteId: string, value: string) {
  allocations.value = { ...allocations.value, [quoteId]: value === 'skip' ? null : { style_row: Number(value) } }
}
function styleFor(quoteId: string) {
  return props.preview.painting_options?.find(style => style.row === allocations.value[quoteId]?.style_row)
}
function setComponents(quoteId: string, assignments: Record<string, string>) {
  const selection = allocations.value[quoteId]
  if (selection) allocations.value = { ...allocations.value, [quoteId]: { ...selection, component_assignments: assignments } }
}
</script>

<template>
  <section class="painting-allocation" aria-label="系列喷油报价分配">
    <strong>原表款式</strong>
    <details v-for="style in preview.painting_options" :key="style.row">
      <summary>{{ [style.code, style.name].filter(Boolean).join(' · ') }} · {{ style.detail_count }} 行 · HKD {{ style.total_hkd }}</summary>
      <small>{{ style.sheet_name }} · 第 {{ style.source_row }} 行 · {{ style.image_count }} 张图片</small>
      <ul><li v-for="line in style.lines" :key="line.key">第 {{ line.source_row }} 行 · {{ line.label }}</li></ul>
      <p v-for="warning in style.warnings" :key="warning">{{ warning }}</p>
    </details>
    <strong>分配到产品报价</strong>
    <div v-for="target in preview.painting_targets" :key="target.quote_id">
      <label>
        <span>{{ target.product_name }}<small>{{ target.quote_no }} · {{ target.scenario_name }} {{ target.version_label }}</small></span>
        <select :aria-label="target.product_name + ' 采用的喷油款式'" :disabled="disabled"
          :value="allocations[target.quote_id] === null ? 'skip' : allocations[target.quote_id]?.style_row ?? ''"
          @change="setStyle(target.quote_id, ($event.target as HTMLSelectElement).value)">
          <option value="" disabled>请选择款式</option>
          <option v-for="style in preview.painting_options" :key="style.row" :value="style.row">{{ [style.code, style.name].filter(Boolean).join(' · ') }}（{{ style.sheet_name }} · 第 {{ style.source_row }} 行）</option>
          <option value="skip">本次跳过</option>
        </select>
      </label>
      <InternalQuoteImportAssignment v-if="target.components.length && styleFor(target.quote_id)" :key="allocations[target.quote_id]?.style_row" :components="target.components"
        :rows="styleFor(target.quote_id)?.lines ?? []" :disabled="disabled" :model-value="allocations[target.quote_id]?.component_assignments ?? {}"
        @update:model-value="setComponents(target.quote_id, $event)" />
    </div>
  </section>
</template>
<style scoped>
.painting-allocation { display: grid; gap: 8px; padding: 12px; }
.painting-allocation details, .painting-allocation label { border-bottom: 1px solid var(--border-subtle, #d6e1e2); padding: 6px 0; }
.painting-allocation label { display: flex; flex-wrap: wrap; gap: 8px 16px; align-items: center; justify-content: space-between; }
.painting-allocation small { display: block; color: var(--text-secondary, #475569); }
.painting-allocation select { max-width: 100%; padding: 6px; color: inherit; }
.painting-allocation summary { cursor: pointer; }
</style>
