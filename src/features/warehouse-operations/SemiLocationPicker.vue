<script setup lang="ts">
import { computed, ref, watch } from 'vue'
const value = defineModel<string>({ default: '' })
const props = defineProps<{
  locations: { id: string; label: string; status?: string; warehouse?: string; code?: string }[]
  disabled?: boolean
  label?: string
  required?: boolean
  emptyMessage?: string
}>()
const active = computed(() => props.locations.filter((p) => !p.status || p.status === 'ACTIVE'))
const selected = computed(() => active.value.find((p) => p.id === value.value))
const invalid = computed(() => !!value.value && !selected.value)
const search = ref('')
const options = computed(() => {
  const q = search.value.normalize('NFKC').toLowerCase().trim().split(/\s+/)
  return active.value.filter(
    (p) => p.id === value.value || q.every((w) => p.label.normalize('NFKC').toLowerCase().includes(w)),
  )
})
const select = ref<HTMLSelectElement>()
watch([invalid, select], () => select.value?.setCustomValidity(invalid.value ? '原仓位已停用，请重新选择' : ''), {
  flush: 'post',
})
</script>
<template>
  <span class="semi-location">
    <input
      v-if="active.length > 30"
      type="search"
      :disabled="disabled"
      placeholder="仓库或仓位"
      aria-label="缩小仓位范围"
      v-model="search"
    />
    <select
      ref="select"
      v-model="value"
      :required="required !== false"
      :aria-label="label || '目标仓位'"
      :title="selected?.label"
      :disabled="disabled || !active.length"
      :aria-invalid="invalid"
    >
      <option value="">{{ !active.length ? '暂无可用仓位' : options.length ? '请选择仓位' : '没有匹配仓位' }}</option>
      <option v-if="invalid" disabled :value="value">原仓位不可用</option>
      <option v-for="p in options" :key="p.id" :value="p.id">{{ p.label }}</option>
    </select>
    <span
      v-if="selected"
      class="location-label"
      :class="{ 'long-label': selected.label.length > 12 }"
      aria-hidden="true"
      >{{ selected.label }}</span
    >
    <small v-if="invalid" role="alert">原仓位已停用，请重新选择</small>
    <small v-else-if="!active.length" role="status">{{ emptyMessage || '请先在基础资料建立或启用仓位' }}</small>
  </span>
</template>
<style scoped>
.semi-location {
  container-type: inline-size;
  display: grid;
  gap: 4px;
  min-width: 0;
}
.semi-location select,
.semi-location input {
  min-width: 0;
  max-width: 100%;
  width: 100%;
  border-radius: 6px;
  border: 1px solid var(--input);
  padding: 6px 9px;
  min-height: 36px;
  background: var(--card);
  color: var(--foreground);
  font-size: 14px;
}
.location-label {
  display: none;
  font-size: 12px;
  color: var(--muted-foreground);
  overflow-wrap: anywhere;
}
.location-label.long-label {
  display: block;
}
@container (max-width:149px) {
  .location-label {
    display: block;
  }
}
.semi-location small {
  color: var(--destructive);
}
</style>
