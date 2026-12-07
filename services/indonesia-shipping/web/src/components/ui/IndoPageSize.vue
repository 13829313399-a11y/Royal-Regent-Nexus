<script setup lang="ts">
import { useId } from 'vue'
defineProps<{ modelValue: number; options: number[] }>()
const emit = defineEmits<{ 'update:modelValue': [value: number] }>()
const id = 'shipping-page-size-' + useId()
</script>

<template>
  <label class="table-page-size" :for="id">
    每页
    <select
      :id="id"
      name="page-size"
      aria-label="每页条数"
      :value="modelValue"
      @change="emit('update:modelValue', Number(($event.target as HTMLSelectElement).value))"
    >
      <option v-for="n in options" :key="n" :value="n">{{ n }}</option>
    </select>
  </label>
</template>
