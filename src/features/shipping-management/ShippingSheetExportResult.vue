<script setup lang="ts">
defineProps<{ filename: string; failure: string }>()
</script>

<template>
  <p v-if="failure" role="alert" class="break-words text-xs text-rose-700">{{ failure }}</p>
  <p v-else-if="filename" role="status" class="break-all rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-950">
    已生成 <strong>{{ filename }}</strong>，可在下方列表中下载或复制。
  </p>
</template>
