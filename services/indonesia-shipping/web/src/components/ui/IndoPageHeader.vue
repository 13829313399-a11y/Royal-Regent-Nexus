<script setup lang="ts">
import type { Component } from 'vue'
defineProps<{ title: string; subtitle?: string; eyebrow?: string; icon: Component }>()
</script>
<template>
  <header class="page-heading">
    <div class="page-heading-id">
      <span class="page-glyph"><component :is="icon" :size="25" aria-hidden="true" /></span>
      <div>
        <p v-if="eyebrow" class="kicker">{{ eyebrow }}</p>
        <h1>{{ title }}</h1>
        <p v-if="subtitle" class="subcopy">{{ subtitle }}</p>
      </div>
    </div>
    <div v-if="$slots.summary" class="page-summary"><slot name="summary" /></div>
    <div v-if="$slots.actions" class="page-actions"><slot name="actions" /></div>
  </header>
</template>
