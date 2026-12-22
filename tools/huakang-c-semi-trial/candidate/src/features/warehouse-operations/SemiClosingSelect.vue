<script setup lang="ts">
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
defineProps<{ label: string; options: { value: string; label: string }[] }>()
const value = defineModel<string>({ required: true })
</script>

<template>
  <div class="semi-closing-field">
    <span>{{ label }}</span>
    <Select v-model="value">
      <SelectTrigger :aria-label="label"><SelectValue /></SelectTrigger>
      <SelectContent>
        <SelectItem value="any">全部</SelectItem>
        <SelectItem v-for="option in options" :key="option.value" :value="option.value">{{ option.label }}</SelectItem>
      </SelectContent>
    </Select>
  </div>
</template>
