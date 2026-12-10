<script setup lang="ts">
import type { ApiInternalQuoteImportPreview } from '@/api/internalQuote'

defineProps<{ preview: ApiInternalQuoteImportPreview; product?: string; disabled: boolean }>()
defineEmits<{ select: [styleRow: number] }>()
</script>

<template>
  <label class="painting-style-picker">
    <span>{{ product || '当前产品' }}采用的喷油款式</span>
    <select aria-label="本款采用的喷油报价" :value="preview.painting_style_row ?? ''" :disabled="disabled" @change="$emit('select', Number(($event.target as HTMLSelectElement).value))">
      <option value="" disabled>请选择喷油款式</option>
      <option v-for="style in preview.painting_options" :key="style.row" :value="style.row">{{ [style.code, style.name].filter(Boolean).join(' · ') }}（{{ style.sheet_name ? style.sheet_name + " · " : "" }}第 {{ style.source_row ?? style.row }} 行）</option>
    </select>
    <small v-if="preview.painting_style_row">所选工序总报价 HKD {{ preview.diff_summary.painting_total_hkd }}，确认后按明细核价。</small>
  </label>
</template>

<style scoped>
.painting-style-picker { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding: 9px 12px; }
.painting-style-picker select { max-width: 100%; background: var(--surface, white); border: 1px solid #94a3b8; border-radius: 6px; padding: 5px 8px; color: inherit; }
</style>
