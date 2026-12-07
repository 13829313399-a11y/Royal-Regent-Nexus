<script setup lang="ts">
import { ref, computed } from 'vue'
import { ListFilter } from '@lucide/vue'
import { PopoverRoot, PopoverTrigger, PopoverPortal, PopoverContent } from 'reka-ui'
const props = defineProps<{ label: string; modelValue?: string[]; options: { value: string; text: string }[] }>()
const emit = defineEmits<{ 'update:modelValue': [value: string[]] }>()
const search = ref('')
const options = computed(() =>
  props.options.filter((o) => o.text.toLowerCase().includes(search.value.trim().toLowerCase())),
)
function toggle(value: string) {
  const values = new Set(props.modelValue)
  if (values.has(value)) values.delete(value)
  else values.add(value)
  emit('update:modelValue', [...values])
}
</script>
<template>
  <PopoverRoot>
    <PopoverTrigger class="column-filter" :aria-label="label + '筛选'">
      <ListFilter :size="14" />
      {{ label }}
      <b v-if="modelValue?.length">{{ modelValue.length }}</b>
    </PopoverTrigger>
    <PopoverPortal>
      <PopoverContent
        class="filter-options"
        align="start"
        :collision-padding="12"
        :side-offset="5"
        :aria-label="label + '筛选'"
      >
        <input
          name="column-option-search"
          v-model="search"
          type="search"
          :aria-label="'搜索' + label"
          placeholder="搜索选项"
        />
        <label v-for="o in options" :key="o.value">
          <input
            name="column-selected-values"
            type="checkbox"
            :checked="modelValue?.includes(o.value)"
            @change="toggle(o.value)"
          />
          {{ o.text }}
        </label>
        <button type="button" @click="$emit('update:modelValue', [])">重置</button>
        <span v-if="!options.length" class="small-note">无匹配选项</span>
      </PopoverContent>
    </PopoverPortal>
  </PopoverRoot>
</template>
