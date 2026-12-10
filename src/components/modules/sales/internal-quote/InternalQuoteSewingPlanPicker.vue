<script setup lang="ts">
import type { ApiInternalQuoteImportPreview } from '@/api/internalQuote'

defineProps<{ options: NonNullable<ApiInternalQuoteImportPreview['sewing_options']>; disabled: boolean }>()
const selected = defineModel<string>()
</script>

<template>
  <fieldset class="sewing-options" :disabled="disabled">
    <legend>{{ options.length > 1 ? '选择一份车缝方案入账' : '车缝方案' }}</legend>
    <label v-for="option in options" :key="option.sheet_name">
      <input v-if="options.length > 1" v-model="selected" type="radio" name="sewing-sheet" :value="option.sheet_name">
      <span>{{ option.sheet_name }}<small>{{ option.sku || '未填货号' }} · {{ option.group_count }} 个部件 · {{ option.row_count }} 行</small></span>
      <strong>HK$ {{ option.total_hkd }}</strong>
    </label>
  </fieldset>
</template>

<style scoped>
.sewing-options { display:grid; gap:6px; min-width:0; padding:10px 0; border:0; font-size:13px }
.sewing-options legend { font-weight:700 }
.sewing-options label { display:flex; flex-wrap:wrap; align-items:center; gap:10px; padding:10px; border:1px solid #cbd5e1; border-radius:8px; background:#fff }
.sewing-options label:has(:checked) { border-color:#0f766e; background:#f0fdfa }
.sewing-options input { accent-color:#0f766e }
.sewing-options span { flex:1 1 180px; overflow-wrap:anywhere }
.sewing-options small { display:block; color:#475569; margin-top:3px }
.sewing-options strong { font-variant-numeric:tabular-nums; color:#115e59 }
</style>
