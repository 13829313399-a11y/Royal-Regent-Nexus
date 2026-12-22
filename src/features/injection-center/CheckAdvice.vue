<script setup lang="ts">
import { ref } from 'vue'
import { CircleHelp } from '@lucide/vue'
import type { Check } from './productionChecks'

defineProps<{ items: Check[]; label: string; busy: boolean }>()
defineEmits<{ select: [index: number] }>()
const expanded = ref(false)
</script>
<template>
  <section v-if="items.length" class="ic-advice" aria-label="建议核对" role="status">
    <div v-for="(item, i) in items.slice(0, expanded ? items.length : 1)" :key="i">
      <CircleHelp aria-hidden="true" />
      <div>
        <b>{{ item.mold }}</b
        >　{{ item.reason }}
      </div>
      <button type="button" :disabled="busy" @click="$emit('select', i)">{{ label }}</button>
    </div>
    <button
      type="button"
      v-if="items.length > 1"
      :aria-expanded="expanded"
      @click="expanded = !expanded"
    >
      {{ expanded ? '收起' : '还有 ' + (items.length - 1) + ' 项建议核对' }}
    </button>
  </section>
</template>
