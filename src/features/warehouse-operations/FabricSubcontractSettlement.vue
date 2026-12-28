<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { Button } from '@/components/ui/button'
import { getApiErrorMessage } from '@/lib/http'
import { subcontractApi, subcontractOrderLink, warehouseDay, type Processor, type SettlementPreview, type StatementComparison } from '@/api/fabricSubcontract'

const props = defineProps<{ processor: Processor; revision: number; canConfirm: boolean; locked: boolean }>()
const emit = defineEmits<{ save: [path: string, body: Record<string, unknown>] }>()
const expanded = ref(false), until = ref(''), bill = ref<SettlementPreview>(), working = ref(false)
const error = ref(''), amount = ref(''), evidence = ref('')
const comparison = ref<StatementComparison>(), compareFile = ref<File>(), inputKey = ref(0)
const comparing = ref(false), compareError = ref('')
let compareEpoch = 0
function clearCompare() {
  compareEpoch++
  comparison.value = undefined
  compareFile.value = undefined
  comparing.value = false
  compareError.value = ''
  inputKey.value++
}

function chooseCompareFile(event: Event) {
  const chosen = (event.target as HTMLInputElement).files?.[0]
  compareEpoch++
  comparison.value = undefined
  compareError.value = ''
  comparing.value = false
  compareFile.value = chosen
  if (chosen && (!/\.xlsx$/i.test(chosen.name) || chosen.size < 1 || chosen.size > 5_000_000)) {
    compareFile.value = undefined
    compareError.value = '请选择 5 MB 以内的 .xlsx 文件。'
  }
}
async function compare() {
  if (!bill.value || !compareFile.value || until.value !== bill.value.through || comparing.value) return
  const token = ++compareEpoch, preview = bill.value, file = compareFile.value, processorId = props.processor.id
  comparing.value = true; compareError.value = ''; comparison.value = undefined
  try {
    const result = await subcontractApi.compareStatement(processorId, preview.through, file)
    if (token !== compareEpoch || bill.value !== preview || props.processor.id !== processorId) return
    if (result.preview_hash !== preview.preview_hash) {
      compareError.value = '系统明细已变化，请重新核对该期后再比对。'
      return
    }
    comparison.value = result
  } catch (e) { if (token === compareEpoch) compareError.value = getApiErrorMessage(e) }
  finally { if (token === compareEpoch) comparing.value = false }
}

const labels: Record<string, string> = {
  NORMAL:'正常加工', MINIMUM:'最低消费补差', REWORK:'返工费', REMAKE:'重做费', DEDUCTION:'赔偿扣款', REVERSAL:'原单冲回',
}
type FeeRow = SettlementPreview['lines'][number]
const missingFees = computed(() => {
  const byId = new Map((bill.value?.lines ?? []).map(row => [row.id, row]))
  return (comparison.value?.missing ?? []).map(id => ({ id, row: byId.get(id) }))
})
const orderName = (row: FeeRow) => row.fkb_no?.trim() || row.order_id
const orderTitle = (row: FeeRow) => row.fkb_no?.trim() && row.order_id && row.fkb_no.trim() !== row.order_id
const materialInfo = (row: FeeRow) => [row.item_name, row.item_code, row.article_no && '货号 '+row.article_no].filter(Boolean).join(' · ')
const money = '-?(?:0|[1-9][0-9]{0,17})(?:[.][0-9]{1,2})?'
const ready = computed(() => props.canConfirm && !props.locked && !working.value && !!bill.value?.confirmable
  && bill.value.revision === props.revision && until.value === bill.value.through
  && new RegExp('^'+money+'$').test(amount.value) && !!evidence.value)
let seq = 0
function invalidateBill() {
  seq++
  clearCompare()
  bill.value = undefined
  working.value = false
  error.value = ''; amount.value = ''; evidence.value = ''
}
function changeDate(event: Event) {
  const next = (event.target as HTMLInputElement).value
  if (next === until.value) return
  until.value = next
  invalidateBill()
}
async function load(keepDate = true) {
  if (!expanded.value) return
  invalidateBill()
  const token = seq, processorId = props.processor.id
  working.value = true
  try {
    const next = await subcontractApi.statement(processorId, keepDate ? until.value : '')
    if (token !== seq || processorId !== props.processor.id) return
    bill.value = next
    until.value = next.through
  } catch (e) {
    if (token === seq) error.value = getApiErrorMessage(e)
  } finally { if (token === seq) working.value = false }
}
function toggle() {
  expanded.value = !expanded.value
  if (expanded.value) void load()
  else invalidateBill()
}
watch([() => props.processor.id, () => props.revision], ([processorId], [oldProcessorId]) => {
  if (processorId !== oldProcessorId) until.value = ''
  invalidateBill()
  if (expanded.value) void load(false)
}, { flush:'sync' })
watch(() => props.canConfirm, () => {
  amount.value = ''
  evidence.value = ''
}, { flush: 'sync' })
onBeforeUnmount(invalidateBill)
function confirm() {
  if (!ready.value || !bill.value) return
  emit('save', '/settlements', { processor_id:props.processor.id, through:bill.value.through,
    preview_hash:bill.value.preview_hash, confirmed_amount:amount.value, evidence:evidence.value })
}
async function download(id?: string) {
  if (!bill.value || until.value !== bill.value.through) return
  const token = seq, processorId = props.processor.id
  try {
    const blob = await subcontractApi.statementExport(processorId, bill.value.through, id)
    if (token !== seq || processorId !== props.processor.id) return
    const href = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = href
    link.download = (id || '加工厂对账-'+until.value)+'.xlsx'
    link.click()
    window.setTimeout(() => URL.revokeObjectURL(href), 1000)
  } catch (e) { if (token === seq) error.value = getApiErrorMessage(e) }
}
</script>

<template>
  <section class="sub-card settlement" aria-label="加工厂对账">
    <header class="sub-head">
      <div><h3>加工厂对账</h3><p>{{ processor.name }} · 按该加工厂汇总，不限当前委外单。</p></div>
      <Button type="button" variant="outline" :aria-expanded="expanded" @click="toggle">{{ expanded ? '收起对账' : '打开加工厂对账' }}</Button>
    </header>
    <template v-if="expanded">
      <form class="sub-grid" aria-label="核对截止日" @submit.prevent="load()">
        <label>实际截止日<input :value="until" type="date" @input="changeDate" required /></label>
        <div><Button type="submit" variant="outline" :disabled="working || !until">核对明细</Button>
          <Button type="button" variant="ghost" :disabled="working" @click="load(false)">恢复建议日期</Button></div>
      </form>
      <p v-if="working" role="status">正在核算加工厂应付…</p>
      <p v-if="error" role="alert" class="sub-error">{{ error }}</p>
      <p v-if="!bill && !working && !error" role="status">请选择截止日后重新核对本期明细。</p>
      <template v-if="bill">
        <p>{{ bill.start }} 至 {{ bill.through }} · <strong>应付 {{ bill.payable == null ? '待核价' : bill.payable+' 元' }}</strong>
          <Button type="button" variant="outline" :disabled="until !== bill.through" @click="download()">下载本次明细</Button></p>
        <div v-if="bill.lines.length" class="sub-table">
          <table><thead><tr><th>原单 / 原凭证</th><th>项目</th><th>业务日</th><th>数量</th><th>金额（元）</th></tr></thead>
            <tbody><tr v-for="row in bill.lines" :key="row.id">
              <td class="settlement-order">
                <RouterLink v-if="row.order_id" :to="subcontractOrderLink(row.order_id, row.receipt_id)">{{ orderName(row) }}</RouterLink>
                <strong v-else>{{ orderName(row) || '原单未识别' }}</strong>
                <small v-if="orderTitle(row)">内部单 {{ row.order_id }}</small>
                <small v-if="row.voucher">凭证 {{ row.voucher }}</small>
              </td>
              <td>{{ labels[row.kind] || row.kind }}</td><td>{{ row.business_date }}<small v-if="row.carried">前期转入</small></td>
              <td>{{ row.quantity ?? '待核' }} {{ row.unit }}</td><td>{{ row.amount ?? '待核价' }}</td></tr></tbody>
          </table>
        </div>
        <p v-else>当前截止日无待确认费用。</p>
        <p v-if="bill.payable == null" role="status">有待核费用。请从原单补核，不能按零元确认。</p>
        <p v-else-if="bill.through > warehouseDay()">截止日晚于今天，可预览，不能确认。</p>
        <section class="sub-card" aria-label="Excel 只读比对">
          <h4>核对加工厂 Excel（只读）</h4>
          <p>不改账、不确认应付。可选系统导出或有明确表头的 Excel 账单；无法辨认的费用行请人工核对。</p>
          <form class="sub-grid" @submit.prevent="compare">
            <label>选择账单（.xlsx）<input :key="inputKey" type="file" accept=".xlsx" @change="chooseCompareFile" :disabled="until !== bill.through" /></label>
            <div><Button type="submit" variant="outline" :disabled="!compareFile || comparing || until !== bill.through">只读比对</Button></div>
          </form>
          <p v-if="comparing" role="status">正在比对本期费用…</p>
          <p v-if="compareError" role="alert" class="sub-error">{{ compareError }}</p>
          <template v-if="comparison">
            <p role="status">共 {{ comparison.checks.length }} 行，{{ comparison.checks.filter(row => row.issues.length).length }} 行需核对，系统未匹配 {{ comparison.missing.length }} 笔。</p>
            <div class="sub-table"><table>
              <thead><tr><th>Excel 行</th><th>账单金额</th><th>系统匹配金额</th><th>比对</th></tr></thead>
              <tbody><tr v-for="row in comparison.checks" :key="row.row"><td>{{ row.row }} · {{ row.scope }}</td>
                <td>{{ row.supplier.amount }}</td><td>{{ row.system ?? '—' }}</td><td>{{ row.issues.join('；') || '相符' }}</td>
              </tr></tbody>
            </table></div>
            <details v-if="missingFees.length" class="settlement-missing"><summary>系统未匹配费用（{{ missingFees.length }} 笔）</summary>
              <ul>
                <li v-for="{ id, row } in missingFees" :key="id">
                  <template v-if="row">
                    <div class="missing-head">
                      <div class="settlement-order">
                        <RouterLink v-if="row.order_id" :to="subcontractOrderLink(row.order_id, row.receipt_id)">{{ orderName(row) }}</RouterLink>
                        <strong v-else>{{ orderName(row) || '原单未识别' }}</strong>
                        <small v-if="orderTitle(row)">内部单 {{ row.order_id }}</small>
                      </div>
                      <strong>{{ labels[row.kind] || row.kind }} · {{ row.amount == null ? '待核价' : row.amount + ' 元' }}</strong>
                    </div>
                    <p v-if="row.voucher">凭证 {{ row.voucher }}<template v-if="row.business_date"> · {{ row.business_date }}</template></p>
                    <p v-if="materialInfo(row)">{{ materialInfo(row) }}</p>
                  </template>
                  <p v-else>未识别到原单 · 内部费用编号 {{ id }}</p>
                </li>
              </ul>
            </details>
          </template>
        </section>
        <p v-if="bill.confirmable && !canConfirm" role="status">核对无误后，请仓库主管或经理按同一截止日确认应付。</p>
        <form v-if="canConfirm && bill.confirmable" @submit.prevent="confirm">
          <fieldset class="sub-grid" :disabled="locked">
            <label>双方确认金额（人民币元）<input v-model.trim="amount" inputmode="decimal" :pattern="money" required /></label>
            <label>双方核对凭证或备注<input v-model.trim="evidence" maxlength="255" required /></label>
            <Button type="submit" :disabled="!ready">确认应付（不付款）</Button>
          </fieldset>
        </form>
        <ul v-if="bill.history.length" class="sub-history" aria-label="历史确认">
          <li v-for="row in [...bill.history].reverse()" :key="row.id">
            {{ row.id }} · {{ row.start }} 至 {{ row.through }} · {{ row.payable }} 元
            <Button type="button" variant="outline" @click="download(row.id)">下载已确认明细</Button>
          </li>
        </ul>
      </template>
    </template>
  </section>
</template>

<style scoped>
.settlement { min-width: 0; }
.settlement-order, .settlement-missing li { overflow-wrap: anywhere; }
.settlement-order small { display: block; }
.settlement-order a { font-weight: 650; text-decoration: underline; text-underline-offset: .18em; }
.settlement-missing summary { cursor: pointer; font-weight: 600; padding: .6rem 0; }
.settlement-missing ul { display: grid; gap: .5rem; margin-top: .4rem; }
.settlement-missing li { min-width: 0; padding: .75rem; border: 1px solid var(--border); border-radius: .65rem; }
.missing-head { display: flex; flex-wrap: wrap; align-items: start; justify-content: space-between; gap: .35rem 1.2rem; margin-bottom: .25rem; }
.settlement-missing li p { margin: .2rem 0 0; }
@media (max-width: 540px) {
  .settlement .sub-grid, .settlement .sub-head { min-width: 0; }
  .settlement input { max-width: 100%; min-width: 0; }
  .missing-head { display: grid; }
}
</style>
