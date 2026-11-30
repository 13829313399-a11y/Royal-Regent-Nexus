<script setup lang="ts">
import type { SpecialRequest } from '@/api/cartonSpecialRequests'
defineProps<{ request: SpecialRequest; disabled?: boolean }>()
const emit = defineEmits<{ action: []; preview: []; 'close-preview': [] }>()
</script>
<template>
  <button type="button" :disabled="disabled" :aria-label="`查看订单 ${request.request_no} 明细`"
    class="rounded-md border border-slate-200 px-3 py-1 text-[13px] text-slate-700"
    @mouseenter="!disabled && emit('preview')" @mouseleave="emit('close-preview')"
    @focus="!disabled && emit('preview')" @blur="emit('close-preview')" @click="emit('action')">{{ request.continuation ? '在办明细' : '历史明细' }}</button>
</template>
