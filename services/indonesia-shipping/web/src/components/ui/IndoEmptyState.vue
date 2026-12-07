<script setup lang="ts">
defineProps<{ title: string; description?: string }>()
</script>
<template>
  <div class="empty-state">
    <svg viewBox="0 0 92 52" width="92" height="52" fill="none" aria-hidden="true">
      <path
        d="m9 32 17-1 6-5h39l-9 13H22Zm19-6V15h11v11m3-2V12h10v12m3 0v-9h10v9"
        stroke="currentColor"
        stroke-width="2"
        stroke-linejoin="round"
      />
      <path
        d="M9 43q7 4 14 0 7 4 14 0 7 4 14 0 7 4 14 0 7 4 14 0M66 8l10 2-6 5"
        stroke="currentColor"
        stroke-dasharray="3 3"
      />
    </svg>
    <h2>{{ title }}</h2>
    <p v-if="description">{{ description }}</p>
    <slot />
  </div>
</template>
