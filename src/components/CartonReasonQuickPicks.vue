<script setup lang="ts">
const props = defineProps<{
  options: readonly string[]
  modelValue: string
  disabled?: boolean
}>()
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()

function isSelected(option: string): boolean {
  return props.modelValue.split(/[；;]/).some(item => item.trim() === option)
}

function select(option: string) {
  if (props.disabled) return
  const value = props.modelValue
  if (!isSelected(option)) {
    emit('update:modelValue', value.trim() ? `${value}；${option}` : option)
    return
  }
  const parts = value.split(/([；;])/)
  for (let index = parts.length - 1; index >= 0; index -= 2) {
    if (parts[index]?.trim() === option) parts.splice(Math.max(0, index - 1), 2)
  }
  emit('update:modelValue', parts.join(''))
}
</script>

<template>
  <div v-if="options.length" class="mt-1.5 flex flex-wrap gap-1.5" role="group" aria-label="常见理由快捷选择">
    <button
      v-for="option in options"
      :key="option"
      type="button"
      :disabled="disabled"
      :aria-pressed="isSelected(option)"
      class="rounded-full border px-2.5 py-1 text-[11px] font-medium transition disabled:cursor-not-allowed disabled:opacity-40"
      :class="isSelected(option)
        ? 'border-teal-500 bg-teal-50 text-teal-800'
        : 'border-slate-200 bg-white text-slate-600 hover:border-teal-300 hover:bg-teal-50/50 hover:text-teal-800'"
      @click="select(option)"
    >
      {{ option }}
    </button>
  </div>
</template>
