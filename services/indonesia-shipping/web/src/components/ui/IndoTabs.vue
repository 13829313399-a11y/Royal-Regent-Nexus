<script setup lang="ts">
import { TabsRoot, TabsList, TabsTrigger, TabsContent } from 'reka-ui'
defineProps<{ modelValue: string; label: string; tabs: { value: string; label: string }[] }>()
defineEmits<{ 'update:modelValue': [value: string] }>()
</script>
<template>
  <TabsRoot :model-value="modelValue" @update:model-value="$emit('update:modelValue', String($event))">
    <TabsList class="indo-tabs" :aria-label="label">
      <TabsTrigger v-for="tab in tabs" :key="tab.value" :value="tab.value">{{ tab.label }}</TabsTrigger>
    </TabsList>
    <TabsContent v-for="tab in tabs" :key="tab.value" :value="tab.value"><slot :name="tab.value" /></TabsContent>
  </TabsRoot>
</template>
