<script setup lang="ts">
import { computed } from 'vue'
import { parseTargetPrice } from '@/features/internal-quote/priceInputs'
const props = defineProps<{ label: string; inherit?: string }>()
const value = defineModel<string>()
const mode = computed(() => {
  if (value.value === undefined) return 'inherit'
  if (value.value === '无') return '无'
  return /^(USD|HKD|RMB) /.exec(value.value)?.[1] ?? 'text'
})
const amount = computed(() => mode.value === 'text' ? value.value : value.value?.slice(4))
function change(event: Event) {
  const code = (event.target as HTMLSelectElement).value
  const old = value.value ?? props.inherit
  const parsed = parseTargetPrice(old)
  if (code === 'inherit') value.value = undefined
  else if (code === '无') value.value = '无'
  else if (code === 'text') value.value = ''
  else value.value = code + ' ' + (parsed?.amountText ?? '')
}
function input(event: Event) {
  const text = (event.target as HTMLInputElement).value
  value.value = mode.value === 'text' ? text : mode.value + ' ' + text
}
</script>
<template>
  <div class="target-input">
    <span>{{ label }}</span>
    <div>
      <select :value="mode" :aria-label="label + '币种'" @change="change">
        <option v-if="inherit !== undefined" value="inherit">沿用（{{ inherit }}）</option>
        <option value="无">未提供</option>
        <option>USD</option><option>HKD</option><option>RMB</option>
        <option value="text">其他文本</option>
      </select>
      <input v-if="mode !== 'inherit' && mode !== '无'" :aria-label="label" :value="amount" :maxlength="mode === 'text' ? 128 : 124"
        :placeholder="mode === 'text' ? '客户原文' : '例如 1,200.00'" @input="input">
    </div>
    <small v-if="mode !== 'inherit' && mode !== '无' && mode !== 'text' && !parseTargetPrice(value)">请填写有效金额</small>
  </div>
</template>
<style scoped>
.target-input{display:grid;gap:5px;min-width:0;align-content:start;font-size:12px;font-weight:700;color:#334155}
.target-input>div{display:flex;gap:6px;min-width:0}
.target-input select,.target-input input{min-width:0;max-width:100%;width:100%;height:36px;border:1px solid #cbd5e1;background:white;border-radius:7px;padding:0 8px;color:#0f172a;font-size:13px}
.target-input select:has(+input){flex:0 0 96px}
.target-input small{color:#b45309}
</style>
