<script setup lang="ts">
import { examples, type ReasonGroup } from './fabricCatalog'
defineProps<{ group: ReasonGroup; disabled?: boolean }>()
const model = defineModel<string>({ required: true })
function append(text: string) {
  if (!model.value.trim()) model.value = text
  else if (!model.value.includes(text)) model.value += '，' + text
}
</script>

<template>
  <span class="quick-reasons" role="group" aria-label="常用原因">
    <button v-for="name in examples[group]" :key="name" type="button" :disabled="disabled || model.includes(name) || (model.length + name.length + 1 > 1000)" @click.prevent="append(name)">{{ name }}</button>
  </span>
</template>

<style scoped>
.quick-reasons { display:flex; flex-wrap:wrap; gap:6px; margin-top:4px; }
.quick-reasons button { border:1px solid var(--border); border-radius:6px; padding:4px 8px; background:var(--background); font-size:12px; color:var(--primary); }
.quick-reasons button:hover { background:var(--accent); }
.quick-reasons button:disabled { color:var(--muted-foreground); opacity:.75; }
</style>
