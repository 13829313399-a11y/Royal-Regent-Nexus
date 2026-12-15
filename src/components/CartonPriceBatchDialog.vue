<script setup lang="ts">
import { DialogContent, DialogDescription, DialogOverlay, DialogPortal, DialogRoot, DialogTitle } from 'reka-ui'
import { Button } from '@/components/ui/button'

defineProps<{ modal: boolean; open: boolean; busy: boolean; opener: HTMLElement | null }>()
const emit = defineEmits<{ close: [] }>()
</script>

<template>
  <DialogRoot v-if="modal" :open="open" @update:open="value => { if (!value && !busy) emit('close') }">
    <DialogPortal>
      <DialogOverlay class="fixed inset-0 z-[72] bg-slate-950/45" />
      <DialogContent
        class="fixed left-1/2 top-1/2 z-[73] flex max-h-[90dvh] w-[calc(100%-2rem)] max-w-6xl -translate-x-1/2 -translate-y-1/2 flex-col overflow-hidden rounded-2xl border bg-card shadow-2xl"
        @escape-key-down="busy && $event.preventDefault()"
        @interact-outside="busy && $event.preventDefault()"
        @close-auto-focus="opener?.isConnected && ($event.preventDefault(), opener.focus({ preventScroll: true }))"
      >
        <div class="flex shrink-0 items-center justify-between gap-3 border-b p-4">
          <DialogTitle class="text-lg font-semibold">单价更正批次详情</DialogTitle>
          <DialogDescription class="sr-only">核对所选实收批次的单价及更正记录。</DialogDescription>
          <Button type="button" size="sm" variant="outline" :disabled="busy" @click="emit('close')">关闭批次详情</Button>
        </div>
        <div class="min-h-0 overflow-y-auto p-4"><slot /></div>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
  <slot v-else />
</template>
