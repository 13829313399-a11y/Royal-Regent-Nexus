<script setup lang="ts">
const props = withDefaults(
  defineProps<{
    modelValue?: number
    min?: number
    step?: number
    fallback?: number
    label: string
    disabled?: boolean
  }>(),
  { min: 0, fallback: 0 },
)
const emit = defineEmits<{ 'update:modelValue': [value: number] }>()
function change(event: Event) {
  const el = event.target as HTMLInputElement
  const n = el.value === '' ? props.fallback : el.valueAsNumber
  if (Number.isFinite(n)) emit('update:modelValue', Math.max(props.min, n))
}
</script>
<template>
  <input
    :name="label"
    type="number"
    :aria-label="label"
    :value="modelValue"
    :min="min"
    :step="step || 'any'"
    :disabled="disabled"
    @input="change"
    @blur="($event.target as HTMLInputElement).value = String(modelValue ?? fallback)"
  />
</template>
