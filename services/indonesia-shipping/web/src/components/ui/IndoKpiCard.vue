<script setup lang="ts">
import type { Component } from 'vue'
defineProps<{
  label: string
  value: number | string
  hint?: string
  tone?: 'red' | 'amber' | 'blue' | 'emerald' | 'slate'
  icon?: Component
  index?: number
  percent?: number
  pulse?: boolean
}>()
</script>
<template>
  <article class="risk-kpi" :data-tone="tone" :style="{ '--delay': (index || 0) * 40 + 'ms' }">
    <header>
      <span class="risk-signal" :class="{ pulse }" aria-hidden="true" />
      {{ label }}
      <component v-if="icon" :is="icon" :size="17" />
    </header>
    <strong class="tabular-nums">{{ typeof value === 'number' ? value.toLocaleString('zh-CN') : value }}</strong>
    <p v-if="hint">{{ hint }}</p>
    <progress v-if="percent != null" :aria-label="label + '比例'" :value="percent" max="100" />
  </article>
</template>
