<script setup lang="ts">
import { computed, onMounted, ref, useId } from 'vue'
import { Button } from '@/components/ui/button'
import type { IssueChoice, IssueMatchPrompt, IssueReview } from '@/api/warehouseOperations'
import { quantityText, receiptQuantity } from './receiptQuantities'

const props = defineProps<{ prompt: IssueMatchPrompt }>()
const emit = defineEmits<{ confirm: [IssueReview]; back: [] }>()
const group = useId()
const heading = ref<HTMLElement>()
const selection = ref<Record<number, number>>({})
onMounted(() => heading.value?.focus())

const review = computed(() => {
  const choices: IssueChoice[] = []
  const totals = new Map<string, bigint>()
  const balances = new Map<number, { key: string; remaining: bigint }>()
  for (const row of props.prompt.rows) {
    const position = selection.value[row.index]
    if (position === undefined) continue
    if (position === -1) {
      choices.push({ index: row.index, source: 'DIRECT', document_id: '', line_id: '' })
      continue
    }
    const option = row.options[position]
    if (!option || option.blocked) continue
    const { source, document_id, line_id } = option
    const amount = receiptQuantity(row.quantity), remaining = receiptQuantity(option.remaining)
    if (amount === undefined || remaining === undefined) continue
    const key = JSON.stringify([source, document_id, line_id])
    totals.set(key, (totals.get(key) ?? 0n) + amount)
    balances.set(row.index, { key, remaining })
    choices.push({ index: row.index, source, document_id, line_id })
  }
  const after = new Map<number, bigint>()
  for (const [index, { key, remaining }] of balances) after.set(index, remaining - totals.get(key)!)
  const over = [...after.values()].some(left => left < 0n)
  return { choices, after, ready: !over && choices.length === props.prompt.rows.length }
})
const action = computed(() => {
  const linked = review.value.after.size
  if (!review.value.ready) return '确认出库'
  if (!linked) return props.prompt.total > 1 ? '不关联，确认整单出库' : '不关联，确认出库'
  return linked === props.prompt.total ? '关联并确认出库' : '确认整单出库'
})
function confirm() {
  if (review.value.ready) emit('confirm', { token: props.prompt.token, choices: review.value.choices })
}
</script>

<template>
  <section class="issue-match" aria-label="确认领料单关联">
    <div class="match-body">
      <h3 ref="heading" tabindex="-1">本次出库要关联领料单吗？</h3>
      <p role="status">{{ prompt.message }} 关联后按本次实发抵扣原单待发量。</p>
      <p v-if="prompt.total > prompt.rows.length">另外 {{ prompt.total - prompt.rows.length }} 批未找到匹配单，将随本单直接出库。</p>
      <fieldset v-for="row in prompt.rows" :key="row.index">
        <legend>{{ row.counterparty }} · {{ row.item_name }} · 实发 {{ row.quantity }} {{ row.unit }}</legend>
        <p>第 {{ row.index + 1 }} 批 · {{ row.item_code }} · {{ row.location }}
          <template v-if="row.lot"> · 缸 {{ row.lot }}</template><template v-if="row.roll_no"> · 卷 {{ row.roll_no }}</template>
          · {{ row.batch_id }}</p>
        <label v-for="(option, i) in row.options" :key="i" :class="{ picked: selection[row.index] === i, blocked: option.blocked }">
          <input v-model="selection[row.index]" type="radio" :name="group + row.index" :value="i" :disabled="!!option.blocked" />
          <span>
            <strong>{{ option.source === 'REQUEST' ? '系统领料申请' : '交接领料单' }} · {{ option.source_no || option.document_id }}</strong>
            <small v-if="option.description">{{ option.description }}</small>
            <small>{{ option.business_date }}<template v-if="option.position"> · 第 {{ option.position }} 行</template>
              <template v-if="option.order_no"> · {{ option.order_no }}</template><template v-if="option.task_name"> · {{ option.task_name }}</template>
              <template v-if="option.source_no && option.source_no !== option.document_id"> · {{ option.document_id }}</template></small>
            <small v-if="option.blocked" class="warning">{{ option.blocked }}</small>
          </span>
          <b>待发 {{ option.remaining }} {{ row.unit }}</b>
        </label>
        <label :class="{ picked: selection[row.index] === -1 }">
          <input v-model="selection[row.index]" type="radio" :name="group + row.index" :value="-1" />
          <span><strong>不关联，另外出库</strong><small>只扣库存，以上领料单的待发量保持不变。</small></span>
        </label>
        <template v-if="review.after.has(row.index)">
          <p v-if="review.after.get(row.index)! < 0n" role="alert" class="warning">多批合计已超过该明细待发量，请调整数量或所选原单。</p>
          <p v-else class="balance">本单全部发出后，该明细剩余待发 {{ quantityText(review.after.get(row.index)!) }} {{ row.unit }}</p>
        </template>
      </fieldset>
    </div>
    <div class="match-actions">
      <Button type="button" variant="outline" @click="emit('back')">返回修改</Button>
      <span v-if="prompt.rows.length > 1">已选 {{ review.choices.length }} / {{ prompt.rows.length }} 批</span>
      <Button type="button" :disabled="!review.ready" @click="confirm">{{ action }}</Button>
    </div>
  </section>
</template>

<style scoped>
.issue-match { display:flex; flex-direction:column; min-height:0; max-height:70dvh; color:var(--foreground); background:var(--card); font-size:14px; line-height:1.55; overflow-wrap:anywhere }
.match-body { overflow:auto; padding:20px 24px }
h3,legend,strong,b { font-weight:600 }
h3 { font-size:18px; margin-bottom:4px }
p,small,.match-actions span { color:var(--muted-foreground); font-size:13px }
small { display:block }
fieldset { min-width:0; padding:0; border:0; margin:20px 0 0 }
legend { font-size:15px }
label { display:grid; grid-template-columns:18px minmax(0,1fr) auto; align-items:center; gap:10px; margin-top:8px; border:1px solid var(--border); border-radius:8px; padding:12px; cursor:pointer }
input { width:17px; height:17px; accent-color:var(--primary) }
label:focus-within { outline:2px solid var(--ring); outline-offset:2px }
.picked { border-color:var(--primary); background:var(--accent) }
.blocked { cursor:default; background:var(--muted) }
.warning { color:var(--destructive) }
.balance { color:var(--primary); margin-top:6px }
.match-actions { display:flex; align-items:center; flex-wrap:wrap; gap:12px; border-top:1px solid var(--border); padding:14px 24px }
.match-actions > :first-child { margin-right:auto }
@media(max-width:600px) {
  .match-body,.match-actions { padding:12px }
  label { grid-template-columns:18px minmax(0,1fr); gap:4px 10px }
  b { grid-column:2 }
  .match-actions span { order:-1; width:100% }
}
</style>
