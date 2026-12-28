<script setup lang="ts">
import { computed, ref } from 'vue'
import { ScanLine, X } from '@lucide/vue'
import { DialogClose, DialogContent, DialogDescription, DialogOverlay, DialogPortal, DialogRoot, DialogTitle, DialogTrigger } from 'reka-ui'
import { Button } from '@/components/ui/button'
import type { FabricIssuePlanLine, WarehouseBatch } from '@/api/warehouseOperations'
import type { HandoverLine } from '@/api/materialHandover'
import FabricRollSelector from '../warehouse-operations/FabricRollSelector.vue'
import { quantityText, receiptQuantity } from '../warehouse-operations/receiptQuantities'
import { remainingBundles } from '../warehouse-operations/receiptPackaging'
import { fabricQuantity } from '../warehouse-operations/fabricDisplay'

const props = defineProps<{
  line: HandoverLine
  remaining: string
  candidates: { batch: WarehouseBatch; reason: string }[]
  picks: FabricIssuePlanLine[]
  disabled: boolean
}>()
const emit = defineEmits<{ apply: [picks: FabricIssuePlanLine[]] }>()
const open = ref(false)
const body = ref<HTMLElement>()
function focusScanner(event: Event) {
  // Keep touch keyboards closed until the user taps a field.
  if (window.matchMedia?.('(pointer: coarse)').matches) return
  const scan = body.value?.querySelector<HTMLInputElement>('.roll-scan input')
  if (scan) {
    event.preventDefault()
    scan.focus()
  }
}
const draft = ref<FabricIssuePlanLine[]>([])
const total = computed(() => draft.value.reduce((sum, pick) => sum + (receiptQuantity(pick.quantity) ?? 0n), 0n))
const due = computed(() => receiptQuantity(props.remaining) ?? 0n)
const problem = computed(() => {
  const stock = new Map(props.candidates.map(({ batch }) => [batch.id, batch]))
  for (const pick of draft.value) {
    const batch = stock.get(pick.batch_id)
    if (!batch) return '库存已变化，请清空后重新选卷。'
    const amount = receiptQuantity(pick.quantity)
    const available = receiptQuantity(batch.available_quantity ?? batch.quantity) ?? 0n
    if (pick.mode === 'WHOLE' && amount !== available) return '卷余量已变化，请重新选卷。'
    if (pick.mode === 'CUT' && (!amount || amount >= available)) return `${batch.roll_no} 散剪量须大于 0 且小于 ${quantityText(available)} ${batch.unit}`
  }
  if (total.value > due.value) return `超出待发 ${quantityText(total.value - due.value)} ${props.line.unit}，请改为散剪或取消部分卷。`
  return ''
})
function toggle(value: boolean) {
  if (value) draft.value = props.picks.map(pick => ({ ...pick }))
  open.value = value
}
function confirm() {
  if (props.disabled || problem.value || !draft.value.length) return
  emit('apply', draft.value)
  open.value = false
}
</script>

<template>
  <DialogRoot :open="open" @update:open="toggle">
    <DialogTrigger as-child>
      <Button type="button" class="roll-trigger" variant="outline" :disabled="disabled">
        <ScanLine :size="16" aria-hidden="true" />{{ picks.length ? '修改选卷' : '选卷 / 扫码' }}
      </Button>
    </DialogTrigger>
    <DialogPortal>
      <DialogOverlay class="roll-backdrop" />
      <DialogContent class="issue-picker" @open-auto-focus="focusScanner" @interact-outside.prevent>
        <header>
          <div>
            <DialogTitle>选卷发料</DialogTitle>
            <DialogDescription>{{ line.item_name }} · {{ line.item_code }}</DialogDescription>
          </div>
          <div class="roll-due">本单待发<strong>{{ fabricQuantity(remaining) }} {{ line.unit }}</strong></div>
          <DialogClose as-child><Button type="button" size="icon" variant="ghost" aria-label="关闭选卷"><X /></Button></DialogClose>
        </header>
        <div ref="body" class="picker-body">
          <FabricRollSelector v-model="draft" :candidates="candidates" :disabled="disabled">
            <template #quantity="{ batch }">
              <span class="roll-stock">可发 <strong>{{ fabricQuantity(batch.available_quantity ?? batch.quantity) }}</strong> {{ batch.unit }}</span>
              <span class="roll-reference">{{ remainingBundles(batch) }}</span>
            </template>
          </FabricRollSelector>
        </div>
        <footer>
          <div class="picked-total" role="status">
            <span>已选 {{ draft.length }} 卷 · 本次发出 <strong>{{ quantityText(total) }} {{ line.unit }}</strong></span>
            <span v-if="problem" class="picker-error">{{ problem }}</span>
          </div>
          <div class="picker-actions">
            <Button type="button" variant="ghost" :disabled="!draft.length || disabled" @click="draft = []">清空</Button>
            <DialogClose as-child><Button type="button" variant="outline">取消</Button></DialogClose>
            <Button type="button" :disabled="disabled || !draft.length || !!problem" @click="confirm">确认选卷</Button>
          </div>
        </footer>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>

<style scoped>
.roll-trigger { display: inline-flex; gap: 6px; align-items: center; justify-content: center; white-space: nowrap; }
.roll-stock { white-space: nowrap; color: var(--muted-foreground); font-size: 13px; }
.roll-stock strong { color: var(--foreground); font-size: 18px; }
.roll-reference { font-size: 12px; color: var(--primary); }
.roll-backdrop { position: fixed; inset: 0; z-index: 140; background: rgb(7 31 44 / 48%); }
.issue-picker {
  position: fixed; z-index: 150; inset: 0; margin: auto; width: min(880px, calc(100vw - 32px));
  height: min(744px, calc(100dvh - 48px)); display: grid; grid-template-rows: auto minmax(0, 1fr) auto;
  background: var(--card); color: var(--foreground); border-radius: 16px; box-shadow: 0 20px 80px #0003;
  overflow: hidden; font-size: 14px; font-variant-numeric: tabular-nums;
}
header, footer, .picker-actions { display: flex; align-items: center; gap: 12px; }
header, footer { padding: 16px 22px; }
header { border-bottom: 1px solid var(--border); }
header > div:first-child { min-width: 0; overflow-wrap: anywhere; }
header :deep(h2) { font-size: 18px; font-weight: 650; }
header :deep(p), .roll-due { color: var(--muted-foreground); font-size: 13px; }
.roll-due { margin-inline-start: auto; text-align: right; white-space: nowrap; }
.roll-due strong, .picked-total strong { font-size: 18px; color: var(--primary); }
.roll-due strong { display: block; }
.picker-body { overflow: auto; overscroll-behavior: contain; padding: 16px 22px; }
.picker-body :deep(.roll-selector) { grid-template-columns: minmax(0, 1.3fr) minmax(0, 1fr); gap: 14px 20px; }
.picker-body :deep(.roll-scan-field) { position: relative; }
.picker-body :deep(.roll-scan-field svg) { position: absolute; left: 10px; top: 14px; }
.picker-body :deep(.roll-scan-field input) { padding-left: 34px; }
.picker-body :deep(.roll-search) { grid-row: 1; grid-column: 2; }
.picker-body :deep(.roll-candidates), .picker-body :deep(.roll-scan-notice) { grid-column: 1 / -1; }
.picker-body :deep(.roll-candidates) { max-height: none; overflow: visible; gap: 0; }
.picker-body :deep(.roll-candidate) {
  grid-template-columns: minmax(0, 1fr) minmax(190px, .9fr) auto;
  padding: 12px; border-radius: 0; border-width: 1px 0 0; border-color: var(--border);
}
.picker-body :deep(.roll-candidate.picked) { box-shadow: inset 3px 0 var(--primary); }
.picker-body :deep(.roll-candidate-main strong) { font-size: 15px; }
.picker-body :deep(.roll-candidate-qty) { justify-items: end; }
.picker-body :deep(.roll-candidate-action) { gap: 10px; padding-inline-start: 6px; }
.picker-body :deep(.roll-candidate-action button) { color: var(--primary); border: 1px solid var(--border); }
.picker-body :deep(.roll-candidate-action input) { width: 16px; height: 16px; }
.picker-body :deep(.roll-cut) { padding-top: 6px; }
.picker-body :deep(:is(input,select):focus-visible) { outline: 2px solid var(--ring); outline-offset: 1px; }
footer { justify-content: space-between; border-top: 1px solid var(--border); }
.picked-total { display: grid; gap: 2px; overflow-wrap: anywhere; }
.picker-error { color: var(--destructive); font-size: 13px; }
@media (max-width: 760px) {
  .picker-body :deep(.roll-selector) { grid-template-columns: minmax(0, 1fr); }
  .picker-body :deep(.roll-search) { grid-row: auto; grid-column: 1; }
  .picker-body :deep(.roll-candidate) { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); padding: 12px 8px; gap: 8px; }
  .picker-body :deep(.roll-candidate-action) { grid-column: 1 / -1; justify-content: end; }
  .picker-body :deep(.roll-cut-balances) { flex-wrap: wrap; }
}
@media (max-width: 600px) {
  .roll-trigger { min-height: 44px; }
  .issue-picker { width: 100%; height: 100dvh; border-radius: 0; }
  header, footer, .picker-body { padding: 12px 16px; }
  footer { flex-direction: column; align-items: stretch; gap: 8px; padding-bottom: max(12px, env(safe-area-inset-bottom)); }
  .picker-actions { justify-content: end; gap: 8px; }
  .picker-actions button:first-child { margin-right: auto; }
  .issue-picker :deep(button) { min-height: 44px; }
  .picker-body :deep(.roll-scan-field svg) { top: 18px; }
  .picker-body :deep(.roll-selector input:not([type=checkbox])), .picker-body :deep(.roll-selector select) { min-height: 44px; font-size: 16px; }
}
</style>
