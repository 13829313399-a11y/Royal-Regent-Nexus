<script setup lang="ts">
import { ChevronDown } from '@lucide/vue'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Button } from '@/components/ui/button'

const props = defineProps<{ label: string; options: string[] }>()
const selected = defineModel<string[]>({ required: true })
</script>

<template>
  <Popover>
    <PopoverTrigger as-child>
      <Button size="sm" variant="outline" :aria-label="label + '筛选'" :class="{ chosen: selected.length }">
        {{ label }}<span v-if="selected.length">{{ selected.length }}</span><ChevronDown :size="14" />
      </Button>
    </PopoverTrigger>
    <PopoverContent align="end" :aria-label="label + '多选'" class="w-64 p-3">
      <div class="heading"><strong>{{ label }} · 可多选</strong><button type="button" :disabled="!selected.length" @click="selected=[]">清空</button></div>
      <div class="choices">
        <label v-for="value in props.options" :key="value"><input v-model="selected" type="checkbox" :value="value" />{{ value }}</label>
        <p v-if="!options.length">暂无可选项</p>
      </div>
    </PopoverContent>
  </Popover>
</template>

<style scoped>
.heading, label { display: flex; align-items: center; gap: 9px; font-size: 14px; }
.heading { justify-content: space-between; padding: 4px 6px 8px; border-bottom: 1px solid var(--border); }
.heading button, .chosen { color: var(--primary); }
.heading button:disabled { color: var(--muted-foreground); }
.choices { max-height: min(280px, 42dvh); overflow: auto; margin-top: 5px; }
label, p { padding: 8px 6px; overflow-wrap: anywhere; cursor: pointer; }
label:hover { background: var(--muted); }
input { width: 16px; height: 16px; accent-color: var(--primary); flex-shrink: 0; }
</style>
