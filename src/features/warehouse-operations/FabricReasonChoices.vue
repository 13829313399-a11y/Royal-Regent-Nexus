<script setup lang="ts">
import { useReasonNames } from './fabricCatalog'
const props = defineProps<{
  page: 'single' | 'batch' | 'pending' | 'roll' | 'return' | 'receipt_void' | 'void'
  disabled?: boolean
}>()
const { names, failed, reload } = useReasonNames(() => props.page)
const model = defineModel<string>({ required: true })
function withReason(text: string) {
  const entry = model.value.trim()
  if (!entry) return text
  const [primary] = entry.split(/[,，;；\n]/, 1)
  if (names.value.includes(primary!.trim())) return entry + '，' + text
  return text + '，' + entry
}
function containsReason(text: string) {
  return model.value.split(/[,，;；\n]/).some((part) => part.trim() === text)
}
</script>

<template>
  <span class="quick-reasons" role="group" aria-label="常用原因">
    <button
      v-for="name in names"
      :key="name"
      type="button"
      :disabled="disabled || containsReason(name) || withReason(name).length > 1000"
      @click.prevent="model = withReason(name)"
    >
      {{ name }}
    </button>
    <small v-if="names.length">首项为主因，补充说明用逗号隔开。</small>
    <button v-if="failed" type="button" @click.prevent="reload">常用原因读取失败，重试</button>
  </span>
</template>

<style scoped>
.quick-reasons {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 4px;
}
.quick-reasons small {
  align-self: center;
  font-size: 12px;
  color: var(--muted-foreground);
}
.quick-reasons button {
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 4px 8px;
  background: var(--background);
  font-size: 12px;
  color: var(--primary);
}
.quick-reasons button:hover {
  background: var(--accent);
}
.quick-reasons button:disabled {
  color: var(--muted-foreground);
  opacity: 0.75;
}
</style>
