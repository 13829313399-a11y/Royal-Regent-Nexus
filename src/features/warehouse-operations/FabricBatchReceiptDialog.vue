<script setup lang="ts">
import FabricReasonChoices from './FabricReasonChoices.vue'
import FabricReceiptPeriodHint from './FabricReceiptPeriodHint.vue'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute } from 'vue-router'
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogDescription } from 'reka-ui'
import { Button } from '@/components/ui/button'
import { getApiErrorMessage } from '@/lib/http'
import { fabricProcurementApi, type PurchaseDetail } from '@/api/fabricProcurement'
import { fabricReceivingApi as api, materialCategoryLabels, type MaterialCategory, type ReceiveSourcesRequest, type ReceiveSourcesResult } from '@/api/fabricReceiving'
import { duplicateReceiptSplitMessage, newReceiptRow, quantityText, receiptQuantity, receiptRowDirty, receiptRowPayload, receiptRowTotal, receiptAmount, receiptAmountTotals, receiptValuationSplit, type ReceiptRow } from './receiptQuantities'
import FabricReceiptPriceFields from './FabricReceiptPriceFields.vue'
import { initialReceiptPrice, priceEdited, validIntakePrice } from './purchasePrice'
import { warehouseRequestId } from './requestIdentity'
import { matchesLocationCategory } from './fabricLocationZones'
import FabricReceiptLines from './FabricReceiptLines.vue'
import FabricReceiptPackaging from './FabricReceiptPackaging.vue'
import { newReceiptPackaging, packagingPayload, receiptPackagingDirty, validReceiptPackaging } from './receiptPackaging'
import FabricReceiptRollNotice from './FabricReceiptRollNotice.vue'
import { receiptRollIdentifiers, useReceiptRollCheck } from './useReceiptRollCheck'
import type { ReceiptRollOrigin } from '@/api/fabricReceiving'
import FabricRollPaste from './FabricRollPaste.vue'
import { fabricCustomerLabel, fabricQuantity } from './fabricDisplay'
import { suggestMaterialCategory } from './materialCategorySuggestion'

const props = defineProps<{ sources: PurchaseDetail[] }>()
const emit = defineEmits<{ close: []; saved: [result: ReceiveSourcesResult]; stale: [message: string]; conflict: [] }>()
const today = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date())
const receiptDate = ref(today), deliveryReference = ref(''), deliveryDate = ref(today), note = ref('')
const entries = ref(props.sources.map((source, index) => ({ source, category: (source.material_category || suggestMaterialCategory(source.facts.unit)) as MaterialCategory | '',
  unitPrice: initialReceiptPrice(source), reason: '', packaging: newReceiptPackaging(), rows: [newReceiptRow(index + 1)], rollPasteDirty: false })))
const busy = ref(false), error = ref(''), submitted = ref<ReceiveSourcesRequest>()
let nextKey = props.sources.length + 1, alive = true, saved = false
const nextRowKey = () => nextKey++
let requestId = warehouseRequestId()
const needsRefresh = ref(false), refreshed = ref('')
const progress = computed(() => entries.value.map(entry => {
  const { accepted: total, counted } = receiptRowTotal(entry.rows)
  const remaining = entry.source.warehouse_outstanding_quantity ?? undefined
  const amount = receiptQuantity(total ?? ''), pending = receiptQuantity(remaining ?? '')
  const overage = amount !== undefined && pending !== undefined && amount > pending ? quantityText(amount - pending) : undefined
  const duplicate = entry.category === 'FABRIC' ? duplicateReceiptSplitMessage(entry.rows) : undefined
  const segments = receiptValuationSplit(total, entry.source.facts.ordered_quantity,
    entry.source.quota_occupied_quantity, entry.source.facts.source_type === 'CUSTOMER')
  return { total, counted, remaining, overage, duplicate, segments }
}))
const rollOrigins = computed<ReceiptRollOrigin[]>(() => entries.value.flatMap(entry => {
  if (entry.category !== 'FABRIC') return []
  const rolls = receiptRollIdentifiers(entry.rows)
  return rolls.length ? [{ source_line_id: entry.source.id, rolls }] : []
}))
const { result: rollCheck, unavailable: rollCheckUnavailable, showNewDuplicatesBeforeSave } = useReceiptRollCheck(deliveryReference, rollOrigins)
const splitCount = computed(() => entries.value.reduce((sum, entry) => sum + entry.rows.length, 0))
const amounts = computed(() => entries.value.map((entry, i) => ({ currency: 'CNY' as const,
  amount: previewAmount(entry.source.facts.source_type === 'CUSTOMER' ? '0' : entry.unitPrice, progress.value[i]) })))
function previewAmount(price: string, row?: typeof progress.value[number]) {
  if (!row || row.segments === 'unavailable') return undefined
  return receiptAmount(row.segments?.priced ?? row.total ?? '', price)
}
const amountTotals = computed(() => receiptAmountTotals(amounts.value))
const unpriced = computed(() => amounts.value.filter(row => row.amount === undefined).length)
const valid = computed(() => !rollCheck.value?.duplicates.length && entries.value.length > 0 && entries.value.length <= 50 && splitCount.value <= 500 &&
  receiptDate.value && receiptDate.value <= today && deliveryReference.value.trim() && entries.value.every((entry, index) =>
    entry.source.can_receive && entry.category && validReceiptPackaging(entry.packaging, entry.category) && progress.value[index]?.total !== undefined && !!progress.value[index]?.counted && progress.value[index]?.counted !== '0' && !progress.value[index]?.duplicate &&
    validIntakePrice(entry.source, entry.unitPrice) &&
    entry.rows.every(row => entry.source.available_locations?.some(bin => bin.id === row.location_id && matchesLocationCategory(bin, entry.category)) && (entry.category !== 'FABRIC' || row.dye_lot.trim())) &&
    (!progress.value[index]?.overage || entry.reason.trim())))
const dirty = computed(() => deliveryReference.value || receiptDate.value !== today || deliveryDate.value !== today || note.value ||
  entries.value.some(entry => entry.rollPasteDirty || receiptPackagingDirty(entry.packaging) || priceEdited(entry.source, entry.unitPrice) || entry.category !== (entry.source.material_category || suggestMaterialCategory(entry.source.facts.unit)) || entry.reason || entry.rows.some(receiptRowDirty)))
function allowLeave() {
  if (busy.value) return false
  return saved || !dirty.value || window.confirm(submitted.value ? '保存结果尚未确认，系统可能已入库。离开后请先查入库记录，避免重复登记。确定离开？' : '本次批量收料尚未保存，离开会清空填写内容。确定离开？')
}
function close() { if (allowLeave()) emit('close') }
onBeforeRouteLeave(allowLeave)
onBeforeRouteUpdate(allowLeave)
const route = useRoute()
watch(() => route.fullPath, () => emit('close'))
onBeforeUnmount(() => { alive = false })
function removeRow(index: number, key: number) {
  const entry = entries.value[index], row = entry?.rows.find(item => item.key === key)
  if (!entry || !row || entry.rows.length === 1) return
  if (receiptRowDirty(row) && !window.confirm('此项已填写，确定删除？')) return
  entry.rows = entry.rows.filter(item => item.key !== key)
}
function addRow(index: number, sameLot?: ReceiptRow) {
  const entry = entries.value[index]
  if (!entry || entry.rows.length >= 200 || splitCount.value >= 500) return
  const row = newReceiptRow(nextKey++)
  entry.rows.push(sameLot ? { ...row, dye_lot: sameLot.dye_lot } : row)
}
async function refreshConflict() {
  if (busy.value || !needsRefresh.value) return
  busy.value = true
  try {
    const latest = await Promise.all(entries.value.map(entry => fabricProcurementApi.detail(entry.source.id)))
    if (!alive) return
    for (const [index, source] of latest.entries()) {
      const entry = entries.value[index]!
      if (entry.source.facts.unit !== source.facts.unit || entry.source.facts.source_type !== source.facts.source_type ||
          !priceEdited(entry.source, entry.unitPrice)) {
        entry.unitPrice = initialReceiptPrice(source)
      }
      entry.source = source
    }
    if (latest.some(source => !source.can_receive)) {
      error.value = '所选明细中有来源目前不可收料，请核对来源或权限。'
      return
    }
    needsRefresh.value = false
    error.value = ''
    refreshed.value = '已刷新全部来源。请逐项核对物料、人民币单价、待收量、仓位和原纸单，再保存入库。'
  } catch (e) {
    if (alive) error.value = getApiErrorMessage(e)
  } finally { if (alive) busy.value = false }
}

async function save() {
  if (busy.value || needsRefresh.value || (!submitted.value && !valid.value)) return
  if (!submitted.value) {
    busy.value = true
    const firstDuplicateWarning = await showNewDuplicatesBeforeSave()
    if (!alive) return
    busy.value = false
    if (firstDuplicateWarning) return
  }
  if (!submitted.value) submitted.value = {
    factory_id: 'huakang-c', request_id: requestId, receipt_date: receiptDate.value,
    delivery_reference: deliveryReference.value.trim(), delivery_note_date: deliveryDate.value || null, note: note.value.trim(), confirmed: true,
    items: entries.value.map((entry, index) => ({ source_line_id: entry.source.id, expected_source_revision: entry.source.revision,
      expected_receipt_count: entry.source.receipt_count ?? 0, material_category: entry.category as MaterialCategory,
      difference_reason: progress.value[index]?.overage ? entry.reason.trim() : '',
      delivery_quantity: progress.value[index]!.counted!,
      ...packagingPayload(entry.packaging, entry.category),
      ...(entry.unitPrice.trim() ? { unit_price: entry.unitPrice.trim(), price_unit: entry.source.facts.unit, currency: 'CNY' as const } : {}),
      batches: entry.rows.map(row => receiptRowPayload(row, entry.category === 'FABRIC',
        (entry.source.available_locations ?? []).find(bin => bin.id === row.location_id)?.label ?? '')),
    })),
  }
  busy.value = true; error.value = ''
  try {
    const result = await api.receiveBatch(submitted.value)
    if (alive) { saved = true; emit('saved', result) }
  } catch (e) {
    if (!alive) return
    error.value = getApiErrorMessage(e)
    const status = (e as { response?: { status?: number } }).response?.status
    if (status === 409) {
      submitted.value = undefined
      needsRefresh.value = true
      refreshed.value = ''
      requestId = warehouseRequestId()
      emit('conflict')
    } else if ([401, 403, 404].includes(status ?? 0)) { saved = true; emit('stale', error.value) }
    else if (status && status < 500 && status !== 408 && status !== 429) submitted.value = undefined
  } finally { if (alive) busy.value = false }
}
</script>

<template>
  <DialogRoot :open="true" @update:open="value => { if (!value) close() }"><DialogPortal><DialogOverlay class="warehouse-guide-overlay" /><DialogContent class="fabric-receipt-dialog fabric-batch-receipt fabric-touch-dialog fabric-entry-receipt">
    <header class="fabric-intake-header"><div><span class="fabric-intake-eyebrow">布料仓 · 收料入库</span><DialogTitle>批量登记入库 · {{ sources.length }} 项物料</DialogTitle><DialogDescription>共用收货日期和收料依据，每项按实物填写。全部核对通过后一起入库。</DialogDescription></div><Button variant="outline" :disabled="busy" @click="close">关闭</Button></header>
    <form class="fabric-intake-form" @submit.prevent="save"><div class="fabric-intake-body"><fieldset :disabled="busy || !!submitted" class="fabric-receipt-fields">
      <div class="fabric-entry-document">
        <div class="fabric-intake-document-fields fabric-entry-document-batch">
          <label><span>送货单号 / 收料依据 <b>*</b></span><input v-model="deliveryReference" aria-label="批量送货依据编号" placeholder="送货单号或本批手工收料编号" maxlength="128" required /></label>
          <label><span>实际收货日期 <b>*</b></span><input v-model="receiptDate" type="date" aria-label="批量收货日期" :max="today" required /><FabricReceiptPeriodHint :date="receiptDate" /></label>
        </div>
        <div class="fabric-intake-extra-fields">
          <label>送货单日期（选填）<input v-model="deliveryDate" type="date" aria-label="批量送货单日期" /></label>
          <label>收料备注（选填）<textarea v-model="note" aria-label="批量收料备注" maxlength="2000" rows="1" /></label>
        </div>
      </div>
      <section v-for="(entry, itemIndex) in entries" :key="entry.source.id" class="fabric-batch-item" :aria-label="`第${itemIndex + 1}项物料 ${entry.source.facts.order_no}`">
        <div class="fabric-batch-item-heading"><div><span class="fabric-intake-tag">{{ itemIndex + 1 }} · {{ entry.source.facts.source_category === 'SUPPLEMENT' ? '补数' : '正常采购' }}</span><h3>{{ entry.source.facts.material_name }}</h3><p>{{ entry.source.facts.order_no }} · {{ entry.source.facts.material_code }} · {{ entry.source.facts.supplier }}</p><p>剩余待收 {{ fabricQuantity(progress[itemIndex]?.remaining ?? '待核对') }} {{ entry.source.facts.unit }} · 本系统已入库 {{ fabricQuantity(entry.source.warehouse_received_quantity ?? '0') }} {{ entry.source.facts.unit }}</p></div><label>物料分类<select v-model="entry.category" :aria-label="`第${itemIndex + 1}项物料分类`" required><option value="" disabled>请选择</option><option v-for="(label, value) in materialCategoryLabels" :key="value" :value="value">{{ label }}</option></select><small v-if="!entry.source.material_category && suggestMaterialCategory(entry.source.facts.unit)">已按单位建议分类，可修改。</small></label></div>
        <p v-if="progress[itemIndex]?.remaining === undefined" class="fabric-intake-alert" role="note">起始数量待核对，本次可按实物入库。</p>
        <p class="fabric-intake-readonly">客户名称 · {{ fabricCustomerLabel(entry.source.facts.customer_name) }}</p>
        <FabricRollPaste v-if="entry.category === 'FABRIC'" v-model:rows="entry.rows" :label="`第${itemIndex + 1}项`" :unit="entry.source.facts.unit"
          :locations="entry.source.available_locations ?? []" :max-rows="Math.min(200, 500 - splitCount + entry.rows.length)"
          :request-id="requestId" :next-key="nextRowKey" :disabled="busy || !!submitted" @dirty="entry.rollPasteDirty = $event" />
        <FabricReceiptLines :retain-unavailable="needsRefresh || !!refreshed" :rows="entry.rows" :category="entry.category" :unit="entry.source.facts.unit"
          :locations="entry.source.available_locations ?? []" :item="itemIndex + 1" :disabled="busy || !!submitted"
          :at-limit="entry.rows.length >= 200 || splitCount >= 500" @add="row => addRow(itemIndex, row)" @remove="key => removeRow(itemIndex, key)" />
        <FabricReceiptPackaging v-if="entry.category === 'FABRIC'" v-model="entry.packaging" :rows="entry.rows"
          :unit="entry.source.facts.unit" :locations="entry.source.available_locations ?? []" :label="`第${itemIndex + 1}项`" :disabled="busy || !!submitted" />
        <p v-if="progress[itemIndex]?.duplicate" class="fabric-intake-error" role="alert">{{ progress[itemIndex]?.duplicate }}</p>
        <p v-if="progress[itemIndex]?.total === '0' && progress[itemIndex]?.counted !== '0'" class="fabric-intake-alert" role="status">本项全部不可用，只登记差异，不增加库存</p>
        <FabricReceiptPriceFields v-model:price="entry.unitPrice" :quantity="progress[itemIndex]?.total"
          :segments="progress[itemIndex]?.segments" :unit="entry.source.facts.unit" :reference="entry.source.facts.unit_price" :reference-currency="entry.source.facts.currency"
          :default-price="initialReceiptPrice(entry.source)" :from-prior="entry.source.receipt_price_default?.from_prior"
          :customer-supply="entry.source.facts.source_type === 'CUSTOMER'" :label="`第${itemIndex + 1}项`" purchase-linked />
        <label v-if="progress[itemIndex]?.overage" class="fabric-receipt-overage">超出待收 {{ progress[itemIndex]?.overage }} {{ entry.source.facts.unit }} · 超收说明<textarea v-model="entry.reason" :aria-label="`第${itemIndex + 1}项超收说明`" maxlength="1000" rows="2" required /><FabricReasonChoices v-model="entry.reason" page="batch" /></label>
      </section>
      <div class="fabric-intake-totals"><strong v-for="amount in amountTotals" :key="amount.currency">本批已填写金额合计：{{ amount.amount }} {{ amount.currency }}</strong><span v-if="unpriced">{{ unpriced }} 项金额待补，不按零价计入合计</span></div>
    </fieldset></div><footer class="fabric-intake-footer"><div class="fabric-intake-feedback">
        <FabricReceiptRollNotice v-if="!submitted && (!error || rollCheck?.duplicates.length)" :check="rollCheck" :unavailable="rollCheckUnavailable" />
        <p v-if="submitted && !busy" role="status">保存结果尚未确认。填写内容已锁定，重试会查询同一次入库结果。</p><p v-if="error" class="fabric-intake-error" role="alert">{{ error }}</p><p v-if="needsRefresh">草稿已保留。请刷新来源并核对后再提交。</p><p v-else-if="refreshed" role="status">{{ refreshed }}</p><span v-if="!error && !submitted && !refreshed && !rollCheckUnavailable && !rollCheck?.duplicates.length && !rollCheck?.warnings.length">{{ sources.length }} 项物料 · {{ splitCount }} 项实物明细，保存后计入待检库存</span></div><div class="fabric-intake-actions"><Button type="button" variant="outline" :disabled="busy" @click="close">返回待收料</Button><Button v-if="needsRefresh" type="button" variant="outline" :disabled="busy" @click="refreshConflict">刷新最新来源</Button><Button type="submit" :disabled="busy || needsRefresh || (!submitted && !valid)">{{ busy ? '正在保存…' : submitted ? '重试本次入库' : '保存全部并入库' }}</Button></div></footer></form>
  </DialogContent></DialogPortal></DialogRoot>
</template>

<style src="./fabric-receipt-entry.css"></style>
