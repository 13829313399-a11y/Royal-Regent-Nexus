<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, useId, watch } from 'vue'
import { ListPlus } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { matchesLocationCategory } from './fabricLocationZones'
import { appendReceiptRolls, parseRollPaste, reusableRollRow } from './receiptRollPaste'
import { quantityText, receiptQuantity, type ReceiptRow } from './receiptQuantities'

const props = defineProps<{
  rows: ReceiptRow[]
  unit: string
  locations: { id: string; label: string; status?: string; category?: string }[]
  maxRows: number
  requestId: string
  nextKey: () => number
  disabled?: boolean
  label?: string
}>()
const emit = defineEmits<{ 'update:rows': [rows: ReceiptRow[]]; dirty: [dirty: boolean] }>()
const expanded = ref(false)
const text = ref(''), lot = ref(''), location = ref('')
const notice = ref(''), problem = ref('')
const lotInput = ref<HTMLInputElement>(), locationInput = ref<HTMLSelectElement>(), quantityInput = ref<HTMLTextAreaElement>()
const toggleButton = ref<InstanceType<typeof Button>>()
const panelId = useId()
const amountLabel = computed(() => props.unit === '码' ? '每卷码数' : '每卷数量')
const places = computed(() => props.locations.filter(row => (!row.status || row.status === 'ACTIVE') && matchesLocationCategory(row, 'FABRIC')))
const capacity = computed(() => props.maxRows - props.rows.length +
  props.rows.filter(row => reusableRollRow(row, lot.value.trim(), location.value)).length)
const parsed = computed(() => parseRollPaste(text.value, capacity.value))
const registered = computed(() => {
  const amounts = props.rows.flatMap(row => {
    const amount = receiptQuantity(row.counted_quantity)
    return row.roll_no.trim() && amount !== undefined && amount > 0n ? [amount] : []
  })
  return { count: amounts.length, total: quantityText(amounts.reduce((sum, amount) => sum + amount, 0n)) }
})
watch(() => !!text.value.trim(), dirty => emit('dirty', dirty))
watch([lot, location, text], () => { problem.value = ''; notice.value = '' })
onBeforeUnmount(() => emit('dirty', false))

async function toggle() {
  expanded.value = !expanded.value
  if (!expanded.value) return
  const anchor = props.rows.find(row => row.dye_lot.trim() && places.value.some(place => place.id === row.location_id))
  lot.value ||= anchor?.dye_lot ?? props.rows.find(row => row.dye_lot.trim())?.dye_lot ?? ''
  location.value ||= anchor?.location_id ?? ''
  await nextTick()
  if (!lot.value.trim()) lotInput.value?.focus()
  else if (!location.value) locationInput.value?.focus()
  else quantityInput.value?.focus()
}

async function apply() {
  if (props.disabled || !parsed.value.rolls?.length) return
  if (!lot.value.trim()) {
    problem.value = '请先填这一组卷对应的缸号。'
    lotInput.value?.focus()
    return
  }
  if (!places.value.some(row => row.id === location.value)) {
    problem.value = '请为这一组卷选择已启用的布料仓位。'
    locationInput.value?.focus()
    return
  }
  const rolls = parsed.value.rolls
  const existing = new Set(props.rows.filter(row => row.dye_lot.trim() === lot.value.trim() && row.location_id === location.value)
    .map(row => row.roll_no.trim()).filter(Boolean))
  const repeated = rolls.find(roll => roll.rollNo && existing.has(roll.rollNo))
  if (repeated) {
    problem.value = `本缸本仓位已有卷号「${repeated.rollNo}」，请核对码单。`
    quantityInput.value?.focus()
    return
  }
  emit('update:rows', appendReceiptRolls(props.rows, rolls, lot.value.trim(), location.value, props.nextKey, props.requestId))
  expanded.value = false
  text.value = ''
  await nextTick()
  notice.value = `已展开 ${rolls.length} 支，可在下方核对每卷仓位和差异。`
  const button = toggleButton.value?.$el
  if (button instanceof HTMLElement) button.focus()
}
</script>

<template>
  <section class="fabric-roll-paste" :aria-label="`${label ?? ''}逐卷码单`">
    <div class="roll-paste-bar">
      <div class="roll-paste-heading">
        <ListPlus :size="18" aria-hidden="true" />
        <div><h3>逐卷码单</h3><p v-if="registered.count" class="roll-paste-total">{{ registered.count }} 支 · 实点 {{ registered.total }} {{ unit }}</p></div>
      </div>
      <Button ref="toggleButton" variant="outline" size="sm" type="button" :disabled="disabled"
        :aria-expanded="expanded" :aria-controls="panelId" @click="toggle">{{ expanded ? '收起码单' : '粘贴逐卷码单' }}</Button>
    </div>
    <div v-if="expanded" :id="panelId" class="roll-paste-panel">
      <div class="roll-paste-scope">
        <label>缸号<input ref="lotInput" v-model="lot" :aria-label="`${label ?? ''}码单缸号`" maxlength="128" placeholder="输入实物缸号" :disabled="disabled" @keydown.enter.prevent /></label>
        <label>入库仓位
          <select ref="locationInput" v-model="location" :aria-label="`${label ?? ''}码单仓位`" :disabled="disabled">
            <option value="" disabled>选择布料仓位</option>
            <option v-for="place in places" :key="place.id" :value="place.id">{{ place.label }}</option>
          </select>
        </label>
      </div>
      <div class="roll-paste-editor">
        <label>{{ amountLabel }}<textarea ref="quantityInput" v-model="text" :aria-label="`${label ?? ''}${amountLabel}`" :aria-describedby="`${panelId}-hint`"
          rows="4" maxlength="32768" spellcheck="false" placeholder="50&#10;48.5&#10;2×42" :disabled="disabled" /></label>
        <p :id="`${panelId}-hint`" class="roll-paste-hint">每行一支，也可输入 2×42。已有卷号可粘贴「卷号、数量」两列。</p>
      </div>
      <div class="roll-paste-actions">
        <p v-if="text.trim() && parsed.error" class="roll-paste-error" role="alert">{{ parsed.error }}</p>
        <p v-else-if="parsed.rolls?.length" role="status"><strong>{{ parsed.rolls.length }} 支</strong> · 实点合计 <strong>{{ parsed.total }} {{ unit }}</strong></p>
        <Button size="sm" type="button" :disabled="disabled || !parsed.rolls?.length" @click="apply">展开为逐卷明细</Button>
      </div>
      <p v-if="problem" class="roll-paste-error" role="alert">{{ problem }}</p>
    </div>
    <p v-if="notice" class="roll-paste-notice" role="status">{{ notice }}</p>
  </section>
</template>

<style scoped>
.fabric-roll-paste {
  min-width: 0;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: color-mix(in srgb, var(--accent) 24%, var(--card));
}
.roll-paste-bar, .roll-paste-heading, .roll-paste-actions { display: flex; align-items: center; gap: 10px; }
.roll-paste-bar { justify-content: space-between; flex-wrap: wrap; padding-block: 10px; padding-inline-start: 14px; }
.roll-paste-bar > button { margin-inline: auto -1px; }
.roll-paste-heading { color: var(--primary); }
.roll-paste-heading h3 { margin: 0; color: var(--foreground); font-size: 14px; font-weight: 650; }
.roll-paste-total { margin: 3px 0 0; font-size: 12px; color: var(--muted-foreground); font-variant-numeric: tabular-nums; }
.roll-paste-panel {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.45fr);
  gap: 10px 16px;
  padding: 12px 14px 14px;
  border-block-start: 1px solid var(--border);
}
.roll-paste-scope { display: grid; gap: 9px; align-content: start; }
.roll-paste-panel label { display: grid; min-width: 0; gap: 5px; color: var(--foreground); font-size: 12px; font-weight: 600; }
.roll-paste-panel :is(input, select, textarea) {
  min-width: 0; width: 100%; min-height: 37px;
  padding: 7px 9px; border: 1px solid var(--input); border-radius: 6px;
  background: var(--card); color: var(--foreground); font: inherit; font-size: 14px; font-weight: 400;
}
.roll-paste-panel textarea { resize: vertical; font-variant-numeric: tabular-nums; }
.roll-paste-panel :is(input, select, textarea):focus-visible { outline: 2px solid var(--ring); outline-offset: 2px; }
.roll-paste-actions { grid-column: 1 / -1; justify-content: space-between; flex-wrap: wrap; font-variant-numeric: tabular-nums; }
.roll-paste-actions button { margin-inline-start: auto; }
.roll-paste-actions p, .roll-paste-error { margin: 0; font-size: 13px; }
.roll-paste-error { grid-column: 1 / -1; color: var(--destructive); overflow-wrap: anywhere; }
.roll-paste-hint, .roll-paste-notice { margin: 5px 0 0; color: var(--muted-foreground); font-size: 12px; }
.roll-paste-notice { margin: 0; padding: 0 14px 10px; }
@media (max-width: 700px) {
  .roll-paste-panel { grid-template-columns: minmax(0, 1fr); gap: 10px; }
  .roll-paste-panel :is(input, select, textarea), .roll-paste-bar button, .roll-paste-actions button { min-height: 44px; }
  .roll-paste-panel :is(input, select, textarea) { font-size: 16px; }
}
</style>
