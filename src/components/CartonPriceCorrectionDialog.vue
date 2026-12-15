<script setup lang="ts">
import { computed, ref } from 'vue'
import { DialogRoot, DialogOverlay, DialogContent, DialogTitle, DialogDescription } from 'reka-ui'
import { Button } from '@/components/ui/button'
import CartonPriceCorrections from './CartonPriceCorrections.vue'
import type { PriceCorrectionBlocker } from '@/api/cartonPriceCorrections'
const props = defineProps<{ open: boolean; readOnly?: boolean; factoryId?: string; factories?: { factory_id: string }[]; internal?: boolean; receiptLineId?: string; viewerKey?: string }>()
const emit = defineEmits<{ 'update:open': [open: boolean]; changed: []; navigate: [blocker: PriceCorrectionBlocker, currency: string] }>()
const workspace = ref<InstanceType<typeof CartonPriceCorrections> | null>(null)
const busy = computed(() => workspace.value?.busy === true)
const directBatch = computed(() => Boolean(props.internal && props.receiptLineId))
function update(open: boolean) { if (!busy.value) emit('update:open', open) }
</script>
<template>
  <DialogRoot :open="open" @update:open="update">
    <DialogOverlay class="fixed inset-0 z-[70] bg-slate-950/45" />
    <DialogContent v-if="open" class="fixed left-1/2 top-1/2 z-[71] flex max-h-[90dvh] w-[calc(100%-2rem)] max-w-6xl -translate-x-1/2 -translate-y-1/2 flex-col overflow-hidden rounded-2xl border bg-card shadow-2xl" @escape-key-down="busy && $event.preventDefault()" @interact-outside="busy && $event.preventDefault()">
      <div class="flex shrink-0 items-start justify-between gap-3 border-b p-4"><div><DialogTitle class="text-lg font-semibold">{{ directBatch ? '单价更正批次详情' : '核价 / 改价' }}</DialogTitle><DialogDescription class="mt-1 text-xs text-muted-foreground">{{ directBatch ? '核对该实收批次的单价及更正记录。' : '按实收批次核定单价，查看改价记录。' }}</DialogDescription></div><Button type="button" variant="outline" size="sm" :disabled="busy" @click="update(false)">关闭价格更正</Button></div>
      <div class="min-h-0 overflow-y-auto p-4"><CartonPriceCorrections :read-only="readOnly" ref="workspace" :factory-id="factoryId" :factories="factories" :internal="internal" :batch-dialog="internal && !directBatch" :detail-only="directBatch" :receipt-line-id="receiptLineId" :viewer-key="viewerKey" @changed="emit('changed')" @navigate="(blocker, currency) => emit('navigate', blocker, currency)" /></div>
    </DialogContent>
  </DialogRoot>
</template>
