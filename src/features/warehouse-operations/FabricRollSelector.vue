<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { ScanLine } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import type { FabricIssuePlanLine, WarehouseBatch } from '@/api/warehouseOperations'
import { fabricQuantity } from './fabricDisplay'
import { requestRemainder } from './fabricRollIssue'
import { quantityText, receiptQuantity } from './receiptQuantities'

const props = defineProps<{
  candidates: { batch: WarehouseBatch; reason: string }[]
  originalId?: string
  disabled?: boolean
  directEntry?: boolean
  due?: bigint
}>()
const selected = defineModel<FabricIssuePlanLine[]>({ required: true })
const query = ref(''), scan = ref(''), scanNotice = ref(''), lot = ref('')
const lots = computed(() => [...new Set(props.candidates.map(row => row.batch.lot))])
const selection = computed(() => new Map(selected.value.map(row => [row.batch_id, row])))
const cutSegments = computed(() => new Map(props.candidates.flatMap(({ batch }) => {
  const picked = selection.value.get(batch.id)
  const quantity = receiptQuantity(picked?.quantity ?? '')
  const segments = batch.valuation_segments
  if (picked?.mode !== 'CUT' || quantity === undefined || !segments) return []
  const priced = receiptQuantity(segments.priced_quantity) ?? 0n
  const free = receiptQuantity(segments.free_quantity) ?? 0n
  if (quantity <= 0n || quantity >= priced + free) return []
  const usedPriced = quantity < priced ? quantity : priced
  const usedFree = quantity - usedPriced
  return [[batch.id, {
    usedPriced: quantityText(usedPriced), usedFree: quantityText(usedFree),
    keptPriced: quantityText(priced - usedPriced), keptFree: quantityText(free - usedFree),
  }] as const]
})))
const visible = computed(() => {
  const search = query.value.trim().toLocaleLowerCase()
  return props.candidates.filter(({ batch }) => (!lot.value || batch.lot === lot.value)
    && [batch.lot, batch.roll_no, batch.item_code, batch.item_name, batch.location].some(value => value.toLocaleLowerCase().includes(search)))
})
function replace(batch: WarehouseBatch, quantity: string, mode: 'WHOLE' | 'CUT') {
  if (props.disabled) return
  selected.value = [...selected.value.filter(row => row.batch_id !== batch.id),
    { batch_id: batch.id, original_id: props.originalId ?? '', quantity, mode }]
}
function remove(batch: WarehouseBatch) {
  if (!props.disabled) selected.value = selected.value.filter(row => row.batch_id !== batch.id)
}
function whole(batch: WarehouseBatch, event: Event) {
  if ((event.target as HTMLInputElement).checked) replace(batch, batch.available_quantity ?? batch.quantity, 'WHOLE')
  else remove(batch)
}
const entered = computed(() => selected.value.reduce((sum, line) => sum + (receiptQuantity(line.quantity) ?? 0n), 0n))
const available = (batch: WarehouseBatch) => receiptQuantity(batch.available_quantity ?? batch.quantity) ?? 0n
const labelFor = (batch: WarehouseBatch) => `${batch.roll_no} · ${batch.location_label || batch.location}`

// Replacing a line must not count the same roll twice against this request.
function remainingFor(batch: WarehouseBatch) {
  const current = receiptQuantity(selection.value.get(batch.id)?.quantity ?? '') ?? 0n
  const due = (props.due ?? 0n) - (entered.value - current)
  return due > available(batch) ? available(batch) : due
}
function enterQuantity(batch: WarehouseBatch, value: string) {
  const quantity = value.trim()
  if (!quantity) return remove(batch)
  replace(batch, quantity, receiptQuantity(quantity) === available(batch) ? 'WHOLE' : 'CUT')
}
function invalidQuantity(batch: WarehouseBatch) {
  const row = selection.value.get(batch.id)
  if (!row) return ''
  const amount = receiptQuantity(row.quantity)
  if (!amount) return '请输入大于 0 的数量，最多 6 位小数'
  if (amount > available(batch)) return `超过可发量 ${quantityText(available(batch))} ${batch.unit}`
  return ''
}
const entryInputs = new Map<string, HTMLInputElement>()
function bindInput(id: string, el: unknown) {
  if (el instanceof HTMLInputElement) entryInputs.set(id, el)
  else entryInputs.delete(id)
}
async function scanRoll() {
  if (props.disabled) return
  const value = scan.value.trim()
  if (!value) return
  const matches = props.candidates.filter(({ batch }) => batch.roll_no === value || batch.id === value)
  const first = matches[0]?.batch
  if (!first || matches.length !== 1) {
    scanNotice.value = matches.length > 1 ? '卷号对应多笔库存，请按仓位点选原卷。' : '未找到匹配且可发的实体卷。'
    return
  }
  if (!props.directEntry) replace(first, first.available_quantity ?? first.quantity, 'WHOLE')
  lot.value = first.lot
  query.value = ''
  scan.value = ''
  if (!props.directEntry) {
    scanNotice.value = `已选卷 ${first.roll_no}`
    return
  }
  scanNotice.value = `已定位 ${labelFor(first)}，请核对实发数量。`
  await nextTick()
  const input = entryInputs.get(first.id)
  input?.focus()
  input?.select()
}
</script>

<template>
  <section class="roll-selector" :class="{ 'roll-entry': directEntry }" aria-label="选择实体卷">
    <div class="roll-scan">
      <label><span>扫码或输入卷号</span>
        <span class="roll-scan-field"><ScanLine :size="16" aria-hidden="true" />
          <input v-model="scan" :disabled="disabled" aria-label="扫码或输入卷号" autocomplete="off" @keydown.enter.prevent="scanRoll" />
        </span>
      </label>
      <Button type="button" variant="outline" :disabled="disabled || !scan.trim()" @click="scanRoll">{{ directEntry ? '定位此卷' : '选中此卷' }}</Button>
    </div>
    <div class="roll-search">
      <label>缸号<select v-model="lot" aria-label="选择缸号"><option value="">全部可发缸</option><option v-for="value in lots" :key="value" :value="value">{{ value }}</option></select></label>
      <label>查找库存卷<input v-model="query" @keydown.enter="directEntry && $event.preventDefault()" aria-label="查找库存卷" placeholder="卷号、缸号或仓位" /></label>
    </div>
    <p v-if="scanNotice" role="status" class="roll-scan-notice">{{ scanNotice }}</p>
    <div v-if="visible.length" class="roll-candidates">
      <article v-for="{ batch, reason } in visible" :key="batch.id" class="roll-candidate" :class="{ picked: selection.has(batch.id) }">
        <div class="roll-candidate-main">
          <strong>{{ batch.roll_no }}</strong>
          <span>{{ batch.lot }} · {{ batch.location_label || batch.location }}</span>
          <small>{{ batch.received_on }} · {{ reason }}</small>
        </div>
        <div class="roll-candidate-qty">
          <slot name="quantity" :batch="batch"><span v-if="directEntry">可发 <strong>{{ fabricQuantity(batch.available_quantity ?? batch.quantity) }}</strong> {{ batch.unit }}</span><template v-else><strong>{{ fabricQuantity(batch.available_quantity ?? batch.quantity) }}</strong> {{ batch.unit }}</template></slot>
          <small v-if="batch.valuation_segments">计价 {{ fabricQuantity(batch.valuation_segments.priced_quantity) }} · 免费 {{ fabricQuantity(batch.valuation_segments.free_quantity) }}</small>
        </div>
        <div v-if="directEntry" class="roll-entry-controls">
          <label class="roll-amount">
            <span>实发数量（{{ batch.unit }}）</span>
            <input :ref="el => bindInput(batch.id, el)" :value="selection.get(batch.id)?.quantity ?? ''"
              :aria-label="`${labelFor(batch)} 实发数量（${batch.unit}）`" :aria-invalid="!!invalidQuantity(batch)"
              :disabled="disabled" inputmode="decimal" autocomplete="off" placeholder="填写数量"
              @keydown.enter.prevent @input="enterQuantity(batch, ($event.target as HTMLInputElement).value)" />
          </label>
          <Button v-if="due !== undefined" type="button" variant="outline" size="sm"
            :aria-label="`按待发 ${labelFor(batch)}`" :disabled="disabled || remainingFor(batch) <= 0n"
            @click="enterQuantity(batch, quantityText(remainingFor(batch)))">按待发</Button>
          <Button type="button" variant="outline" size="sm" :disabled="disabled"
            :aria-label="`整卷 ${labelFor(batch)}`" :aria-pressed="selection.get(batch.id)?.mode === 'WHOLE'"
            @click="enterQuantity(batch, batch.available_quantity ?? batch.quantity)">整卷</Button>
        </div>
        <div v-else class="roll-candidate-action">
          <label><input type="checkbox" :checked="selection.get(batch.id)?.mode === 'WHOLE'" :disabled="disabled"
            :aria-label="`整卷选中 ${batch.roll_no}`" @change="whole(batch, $event)" />整卷</label>
          <Button type="button" variant="ghost" size="sm" :disabled="disabled" :aria-label="`散剪 ${batch.roll_no}`" @click="replace(batch, '', 'CUT')">散剪</Button>
        </div>
        <div v-if="directEntry && selection.has(batch.id)" class="roll-line-status">
          <span v-if="invalidQuantity(batch)" role="alert" class="roll-amount-error">{{ invalidQuantity(batch) }}</span>
          <span v-else-if="selection.get(batch.id)?.mode === 'WHOLE'">整卷发出 · 留架 0 {{ batch.unit }}</span>
          <template v-else>
            <span>散剪 · 留架 {{ requestRemainder(batch.quantity, selection.get(batch.id)?.quantity) }} {{ batch.unit }}</span>
            <small v-if="cutSegments.get(batch.id)">发出计价 {{ cutSegments.get(batch.id)?.usedPriced }} · 免费 {{ cutSegments.get(batch.id)?.usedFree }}　留架计价 {{ cutSegments.get(batch.id)?.keptPriced }} · 免费 {{ cutSegments.get(batch.id)?.keptFree }}</small>
          </template>
          <Button type="button" size="sm" variant="ghost" :disabled="disabled" :aria-label="`清空 ${labelFor(batch)}`" @click="remove(batch)">清空</Button>
        </div>
        <div v-else-if="selection.get(batch.id)?.mode === 'CUT'" class="roll-cut">
          <label>这卷发出 {{ batch.unit }}<input :value="selection.get(batch.id)?.quantity" inputmode="decimal"
            :disabled="disabled" :aria-label="`${batch.roll_no} 本次散剪数量`" @input="replace(batch, ($event.target as HTMLInputElement).value.trim(), 'CUT')" /></label>
          <Button type="button" variant="ghost" size="sm" :disabled="disabled" @click="remove(batch)">取消散剪</Button>
          <div class="roll-cut-balances">
            <div v-if="cutSegments.get(batch.id)">发出 {{ selection.get(batch.id)?.quantity }} {{ batch.unit }}<small>计价 {{ cutSegments.get(batch.id)?.usedPriced }} · 免费 {{ cutSegments.get(batch.id)?.usedFree }}</small></div>
            <div>留架 {{ fabricQuantity(requestRemainder(batch.quantity, selection.get(batch.id)?.quantity)) }} {{ batch.unit }}<small v-if="cutSegments.get(batch.id)">计价 {{ cutSegments.get(batch.id)?.keptPriced }} · 免费 {{ cutSegments.get(batch.id)?.keptFree }}</small></div>
          </div>
        </div>
      </article>
    </div>
    <p v-else class="roll-scan-notice">当前条件下没有可发实体卷。</p>
  </section>
</template>

<style scoped>
.roll-selector{display:grid;gap:10px}.roll-scan,.roll-search{display:flex;gap:10px;align-items:end}.roll-selector label{min-width:0;font-size:.8rem}.roll-scan label,.roll-search label{flex:1}.roll-selector input:not([type=checkbox]),.roll-selector select{background:var(--card);border:1px solid var(--input);border-radius:7px;min-height:36px;padding:5px 9px;width:100%;margin-top:4px}.roll-scan-field{display:flex;align-items:center;gap:6px}.roll-scan-field svg{flex:none;color:var(--muted-foreground)}.roll-scan-notice{font-size:.8125rem;color:var(--muted-foreground)}.roll-candidates{display:grid;gap:6px;max-height:26rem;overflow:auto;overscroll-behavior:contain}.roll-candidate{display:grid;grid-template-columns:minmax(0,1fr) auto auto;gap:8px 14px;align-items:center;border:1px solid var(--border);border-radius:8px;padding:10px 12px;background:var(--card);font-size:.875rem}.roll-candidate.picked{border-color:var(--primary);background:color-mix(in srgb,var(--primary) 5%,var(--card))}.roll-candidate-main,.roll-candidate-qty{display:grid;gap:2px;min-width:0;overflow-wrap:anywhere}.roll-candidate small{font-size:.75rem;color:var(--muted-foreground)}.roll-candidate-qty{text-align:right;font-variant-numeric:tabular-nums}.roll-candidate-qty strong{font-size:1.125rem}.roll-candidate-action{display:flex;align-items:center;gap:3px}.roll-candidate-action label{display:flex;align-items:center;gap:5px;min-height:34px;white-space:nowrap}.roll-candidate-action input{accent-color:var(--primary)}.roll-cut{grid-column:1 / -1;display:flex;gap:10px;align-items:end}.roll-cut label{flex:1;max-width:13rem}
.roll-cut{flex-wrap:wrap}.roll-cut-balances{display:flex;gap:10px;align-self:center}.roll-cut-balances small{display:block}
@media(max-width:520px){.roll-candidate{grid-template-columns:minmax(0,1fr) auto}.roll-candidate-action{grid-column:1 / -1;justify-content:flex-end}.roll-candidate-action label,.roll-candidate-action button,.roll-scan button,.roll-cut button{min-height:44px}.roll-candidate-action label{padding:0 7px}.roll-selector input:not([type=checkbox]),.roll-selector select{min-height:44px}.roll-candidates{max-height:none}.roll-cut-balances{flex-basis:100%}}

.roll-entry { grid-template-columns:repeat(2,minmax(0,1fr)); column-gap:16px; align-items:end; }
.roll-entry :is(.roll-candidates,.roll-scan-notice) { grid-column:1/-1; }
.roll-entry .roll-scan button, .roll-entry-controls button { min-height:38px; }
.roll-entry .roll-candidates { gap:0; border:1px solid var(--border); border-radius:9px; max-height:21rem; }
.roll-entry .roll-candidate { border:0; border-radius:0; gap:6px 24px; padding:12px 16px; }
.roll-entry .roll-candidate + .roll-candidate { border-top:1px solid var(--border); }
.roll-entry .picked { box-shadow:inset 3px 0 var(--primary); }
.roll-entry .roll-candidate-main span { font-size:13px; }
.roll-entry .roll-candidate-qty { font-size:13px; }
.roll-entry .roll-candidate-qty strong { font-size:18px; }
.roll-entry :is(input,select) { font-size:14px; }
.roll-entry input:not([type=checkbox]), .roll-entry select { min-height:38px; }
.roll-entry-controls { display:flex; align-items:end; gap:8px; }
.roll-entry-controls button[aria-pressed=true] { color:var(--primary); border-color:var(--primary); background:var(--accent); }
.roll-amount { width:9.5rem; }
.roll-amount input { font-variant-numeric:tabular-nums; }
.roll-amount input[aria-invalid=true] { border-color:var(--destructive); }
.roll-line-status { grid-column:1/-1; display:flex; align-items:center; gap:4px 16px; flex-wrap:wrap; color:var(--primary); font-size:13px; }
.roll-line-status button { margin-left:auto; }
.roll-amount-error { color:var(--destructive); }
@media (max-width:900px) {
  .roll-entry { grid-template-columns:minmax(0,1fr); gap:10px; }
  .roll-entry .roll-candidate { grid-template-columns:minmax(0,1fr) auto; gap:8px; padding:12px; }
  .roll-entry-controls { grid-column:1/-1; }
  .roll-amount { flex:1; width:auto; }
  .roll-entry .roll-candidates { max-height:none; }
}
@media (max-width:480px) {
  .roll-entry-controls { display:grid; grid-template-columns:1fr 1fr; }
  .roll-amount { grid-column:1/-1; }
  .roll-entry .roll-candidate-qty { max-width:7rem; }
}
</style>
