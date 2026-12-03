<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute } from 'vue-router'
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogDescription } from 'reka-ui'
import { Button } from '@/components/ui/button'
import { getApiErrorMessage } from '@/lib/http'
import { fabricProcurementApi, type PurchaseDetail, type PurchaseLine } from '@/api/fabricProcurement'
import { fabricMasterApi, type MasterRecord } from '@/api/fabricMaster'
import { fabricReceivingApi as api, materialCategoryLabels, type MaterialCategory, type ReceiptInput, type ReceiveManualRequest, type ReceiveRequest, type FabricReceipt } from '@/api/fabricReceiving'
import { duplicateReceiptSplitMessage, newReceiptRow, quantityText, receiptQuantity, receiptRowDirty, receiptRowPayload, receiptRowTotal, type ReceiptRow } from './receiptQuantities'
import FabricReceiptPriceFields from './FabricReceiptPriceFields.vue'
import type { ReceiptPriceInput } from '@/api/fabricReceiving'
import { warehouseRequestId } from './requestIdentity'
import { matchesLocationCategory } from './fabricLocationZones'
import FabricReceiptLines from './FabricReceiptLines.vue'
import { fabricCustomerLabel, fabricQuantity } from './fabricDisplay'
import { suggestMaterialCategory } from './materialCategorySuggestion'

const props = defineProps<{ source?: PurchaseDetail; canPurchase?: boolean; canPendingPurchase?: boolean; initialMode?: 'ORDER' | 'PENDING' }>()
const emit = defineEmits<{ close: []; saved: [receipt: FabricReceipt]; stale: [message: string]; conflict: [] }>()
const canChoosePurchase = computed(() => !!props.source || !!props.canPurchase)
const mode = ref<'ORDER' | 'PENDING'>(props.initialMode ?? (canChoosePurchase.value ? 'ORDER' : 'PENDING'))
const pickedPurchase = shallowRef(props.source)
const source = computed(() => mode.value === 'ORDER' ? pickedPurchase.value : undefined)
const purchaseSearch = ref(''), purchaseHits = ref<PurchaseLine[]>(), sourceBusy = ref(false), sourceError = ref('')
const materials = ref<MasterRecord[]>([]), suppliers = ref<MasterRecord[]>([]), bins = ref<MasterRecord[]>([])
const materialId = ref(''), supplierId = ref(''), materialSearch = ref(''), supplierSearch = ref(''), pendingReason = ref('')
const manualMaterial = computed(() => materials.value.find(record => record.id === materialId.value))
const manualSupplier = computed(() => suppliers.value.find(record => record.id === supplierId.value))
const locations = computed(() => mode.value === 'ORDER' ? source.value?.available_locations ?? [] : bins.value.map(bin => ({
  id: bin.id, label: `${bin.data.warehouse}／${bin.code}`, category: bin.data.category,
})))
const unit = computed(() => mode.value === 'ORDER' ? source.value?.facts.unit ?? '' : manualMaterial.value?.data.unit ?? '')
function matchedMasters(records: MasterRecord[], query: string, id: string) {
  const search = query.trim().toLocaleLowerCase()
  const matches = records.filter(row => `${row.code} ${row.name}`.toLocaleLowerCase().includes(search)).slice(0, 50)
  const selected = records.find(row => row.id === id)
  return selected && !matches.includes(selected) ? [selected, ...matches] : matches
}
const materialChoices = computed(() => matchedMasters(materials.value, materialSearch.value, materialId.value))
const supplierChoices = computed(() => matchedMasters(suppliers.value, supplierSearch.value, supplierId.value))
const today = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date())
const receiptDate = ref(today), deliveryReference = ref(''), deliveryDate = ref(today)
const sourceCategory = (record?: PurchaseDetail) => record?.material_category || suggestMaterialCategory(record?.facts.unit ?? '')
const initialCategory = sourceCategory(props.source)
const category = ref<MaterialCategory | ''>(initialCategory)
const reason = ref(''), note = ref(''), busy = ref(false), error = ref('')
const unitPrice = ref(''), currency = ref<NonNullable<ReceiptPriceInput['currency']>>('CNY')
const rows = ref([newReceiptRow(1)])
function addRow(sameLot?: ReceiptRow) {
  if (rows.value.length >= 200) return
  const row = newReceiptRow(nextKey++)
  rows.value.push(sameLot ? { ...row, location_id: sameLot.location_id, dye_lot: sameLot.dye_lot } : row)
}
let nextKey = 2, alive = true, saved = false
let requestId = warehouseRequestId()
const needsRefresh = ref(false), refreshed = ref('')
const submitted = ref<{ sourceId: string; input: ReceiveRequest } | { sourceId: null; input: ReceiveManualRequest }>()
let catalogReady = false
function clearPhysicalForSourceChange() {
  if (!rows.value.some(receiptRowDirty) && !unitPrice.value) return true
  if (!window.confirm('更换收料来源会清空实物明细和单价。日期及送货依据会保留，确定更换？')) return false
  rows.value = [newReceiptRow(nextKey++)]; unitPrice.value = ''; reason.value = ''
  return true
}
async function loadMasters() {
  if (sourceBusy.value) return
  sourceBusy.value = true; sourceError.value = ''
  try {
    const [items, parties, places] = await Promise.all([
      fabricMasterApi.list('MATERIAL', '', 'ACTIVE'), fabricMasterApi.list('SUPPLIER', '', 'ACTIVE'), fabricMasterApi.list('LOCATION', '', 'ACTIVE'),
    ])
    if (!alive) return
    materials.value = items.items.filter(row => row.data.category && row.data.unit)
    suppliers.value = parties.items; bins.value = places.items
    category.value = manualMaterial.value?.data.category || ''
    catalogReady = true
  } catch (e) { if (alive) sourceError.value = getApiErrorMessage(e) }
  finally { if (alive) sourceBusy.value = false }
}
function setMode(value: 'ORDER' | 'PENDING') {
  if (mode.value === value || sourceBusy.value || busy.value || submitted.value || !clearPhysicalForSourceChange()) return
  mode.value = value; sourceError.value = ''; error.value = ''
  category.value = value === 'ORDER' ? sourceCategory(pickedPurchase.value) : manualMaterial.value?.data.category || ''
  if (value === 'PENDING' && !catalogReady) void loadMasters()
}
function chooseManualMaterial(event: Event) {
  const select = event.target as HTMLSelectElement
  if (select.value === materialId.value) return
  if (!clearPhysicalForSourceChange()) { select.value = materialId.value; return }
  materialId.value = select.value
  category.value = manualMaterial.value?.data.category || ''
}
async function searchPurchase() {
  if (!purchaseSearch.value.trim() || sourceBusy.value || submitted.value) return
  sourceBusy.value = true; sourceError.value = ''
  try {
    const data = await fabricProcurementApi.lines('PENDING', purchaseSearch.value.trim(), 0, 'OUTSTANDING')
    if (alive) purchaseHits.value = data.items
  } catch (e) { if (alive) sourceError.value = getApiErrorMessage(e) }
  finally { if (alive) sourceBusy.value = false }
}
async function choosePurchase(event: Event) {
  const select = event.target as HTMLSelectElement
  const id = select.value
  select.value = pickedPurchase.value?.id ?? ''
  if (!id || sourceBusy.value || submitted.value) return
  sourceBusy.value = true; sourceError.value = ''
  try {
    const record = await fabricProcurementApi.detail(id)
    if (!alive) return
    if (!record.can_receive) sourceError.value = '该采购明细暂不能入库，请核对采购来源，或选择采购待核对。'
    else if (record.id === pickedPurchase.value?.id || clearPhysicalForSourceChange()) {
      pickedPurchase.value = record; category.value = sourceCategory(record); select.value = record.id
    }
  } catch (e) { if (alive) sourceError.value = getApiErrorMessage(e) }
  finally { if (alive) sourceBusy.value = false }
}
if (mode.value === 'PENDING' && props.canPendingPurchase) void loadMasters()
const quantities = computed(() => receiptRowTotal(rows.value))
const total = computed(() => quantities.value.accepted)
const counted = computed(() => quantities.value.counted)
const duplicate = computed(() => category.value === 'FABRIC' ? duplicateReceiptSplitMessage(rows.value) : undefined)
const ordered = computed(() => receiptQuantity(source.value?.facts.ordered_quantity ?? ''))
const prior = computed(() => receiptQuantity(source.value?.prior_received_quantity ?? ''))
const remaining = computed(() => {
  const record = source.value
  if (!record || record.receipt_quantity_review_required || record.receipt_reconciliation_required) return undefined
  if (record.warehouse_outstanding_quantity != null) return record.warehouse_outstanding_quantity
  const recorded = receiptQuantity(record.warehouse_received_quantity ?? '0')
  if (prior.value === undefined || ordered.value === undefined || recorded === undefined || prior.value > ordered.value) return undefined
  const amount = ordered.value - prior.value - recorded
  return quantityText(amount > 0n ? amount : 0n)
})
const overage = computed(() => {
  const current = receiptQuantity(total.value ?? ''), pending = receiptQuantity(remaining.value ?? '')
  if (pending === undefined || current === undefined) return undefined
  const extra = current - pending
  return extra > 0n ? quantityText(extra) : undefined
})
const sourceReady = computed(() => mode.value === 'ORDER' ? source.value?.can_receive :
  props.canPendingPurchase && manualMaterial.value && manualSupplier.value && (total.value === '0' || pendingReason.value.trim()))
const valid = computed(() => !sourceBusy.value && sourceReady.value && total.value !== undefined && counted.value !== undefined && counted.value !== '0' && !duplicate.value && (!unitPrice.value.trim() || (currency.value && receiptQuantity(unitPrice.value) !== undefined)) && rows.value.every(row => locations.value.some(bin => bin.id === row.location_id && matchesLocationCategory(bin, category.value)) && (category.value !== 'FABRIC' || row.dye_lot.trim())) && (!overage.value || reason.value.trim()) && category.value && deliveryReference.value.trim() && receiptDate.value && receiptDate.value <= today)
const dirty = computed(() => unitPrice.value || currency.value !== 'CNY' || rows.value.some(receiptRowDirty) || deliveryReference.value || deliveryDate.value !== today || receiptDate.value !== today || category.value !== initialCategory || reason.value || pendingReason.value || note.value)
function allowLeave() {
  if (busy.value) return false
  return saved || !dirty.value || window.confirm(submitted.value ? '保存结果尚未确认，系统可能已入库。离开后请先查入库记录，避免重复登记。确定离开？' : '本次收料尚未保存，离开会清空填写内容。确定离开？')
}
function close() { if (allowLeave()) emit('close') }
onBeforeRouteLeave(allowLeave)
onBeforeRouteUpdate(allowLeave)
const route = useRoute()
watch(() => route.fullPath, () => emit('close'))
onBeforeUnmount(() => { alive = false })
function removeRow(key: number) {
  const row = rows.value.find(item => item.key === key)
  if (!row || rows.value.length === 1) return
  if (receiptRowDirty(row) && !window.confirm('此项已填写，确定删除？')) return
  rows.value = rows.value.filter(item => item.key !== key)
}
async function refreshConflict() {
  if (busy.value || sourceBusy.value || !needsRefresh.value) return
  busy.value = true
  try {
    if (source.value) {
      const latest = await fabricProcurementApi.detail(source.value.id)
      if (!alive) return
      pickedPurchase.value = latest
      if (!latest.can_receive) { error.value = '此采购明细目前不可收料，请核对来源或权限。'; return }
    } else {
      await loadMasters()
      if (!alive) return
      if (sourceError.value || !manualMaterial.value || !manualSupplier.value) {
        error.value = sourceError.value || '物料或供应商已停用，请重新核对所选资料。'
        return
      }
    }
    needsRefresh.value = false
    error.value = ''
    refreshed.value = '已刷新来源。请核对物料、待收量、仓位和原纸单，再保存入库。'
  } catch (e) {
    if (alive) error.value = getApiErrorMessage(e)
  } finally { if (alive) busy.value = false }
}

async function save() {
  if (busy.value || needsRefresh.value || (!submitted.value && !valid.value)) return
  if (!submitted.value) {
    const input: ReceiptInput = {
    factory_id: 'huakang-c', request_id: requestId,
    receipt_date: receiptDate.value, delivery_reference: deliveryReference.value.trim(), delivery_note_date: deliveryDate.value || null,
    delivery_quantity: counted.value!,
    material_category: category.value as MaterialCategory, note: note.value.trim(),
    ...(unitPrice.value.trim() ? { unit_price: unitPrice.value.trim(), price_unit: unit.value, currency: currency.value } : {}),
    batches: rows.value.map(row => receiptRowPayload(row, category.value === 'FABRIC', locations.value.find(bin => bin.id === row.location_id)?.label ?? '')),
    confirmed: true,
    }
    const record = source.value
    if (record) submitted.value = { sourceId: record.id, input: { ...input, expected_source_revision: record.revision,
      expected_receipt_count: record.receipt_count ?? 0, difference_reason: overage.value ? reason.value.trim() : '' } }
    else if (manualMaterial.value && manualSupplier.value) submitted.value = { sourceId: null, input: { ...input,
      material_id: manualMaterial.value.id, material_revision: manualMaterial.value.revision,
      supplier_id: manualSupplier.value.id, supplier_revision: manualSupplier.value.revision, procurement_pending_reason: pendingReason.value.trim() } }
    else return
  }
  busy.value = true; error.value = ''
  try {
    const request = submitted.value
    const result = await (request.sourceId === null ? api.receiveManual(request.input) : api.receive(request.sourceId, request.input))
    if (!alive) return
    saved = true; emit('saved', result)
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
    } else if (status === 403 || status === 401 || (submitted.value?.sourceId && status === 404)) { saved = true; emit('stale', error.value) }
    else if (status && status < 500 && status !== 408 && status !== 429) submitted.value = undefined
  } finally { if (alive) busy.value = false }
}
</script>

<template>
  <DialogRoot :open="true" @update:open="value => { if (!value) close() }"><DialogPortal><DialogOverlay class="warehouse-guide-overlay" /><DialogContent class="fabric-receipt-dialog fabric-touch-dialog fabric-entry-receipt">
    <header class="fabric-intake-header"><div><span class="fabric-intake-eyebrow">布料仓 · 收料入库</span><DialogTitle>登记入库</DialogTitle><DialogDescription>逐卷实点，扣除当场退供应商的不可用量后入库。</DialogDescription></div><Button variant="outline" :disabled="busy" @click="close">关闭</Button></header>
    <form class="fabric-intake-form" @submit.prevent="save">
      <div class="fabric-intake-body">
        <fieldset :disabled="busy || !!submitted" class="fabric-receipt-fields">
          <div v-if="canChoosePurchase && canPendingPurchase" class="fabric-intake-source-choice" role="group" aria-label="采购归属">
            <Button type="button" size="sm" variant="outline" :aria-pressed="mode === 'ORDER'" :disabled="sourceBusy" @click="setMode('ORDER')">关联采购单</Button>
            <Button type="button" size="sm" variant="outline" :aria-pressed="mode === 'PENDING'" :disabled="sourceBusy" @click="setMode('PENDING')">采购待核对</Button>
          </div>
          <div v-if="mode === 'ORDER' && !props.source" class="fabric-intake-source-tools">
            <label>查找采购明细<input v-model="purchaseSearch" aria-label="查找采购明细" placeholder="采购单、合同号、生产单或物料" maxlength="128" @keydown.enter.prevent="searchPurchase" /></label>
            <Button type="button" size="sm" variant="outline" :disabled="sourceBusy || !purchaseSearch.trim()" @click="searchPurchase">查找</Button>
            <label v-if="purchaseHits?.length" class="wide">选择采购明细<select :value="source?.id ?? ''" aria-label="选择采购明细" :disabled="sourceBusy" @change="choosePurchase"><option value="">请选择明细</option><option v-for="line in purchaseHits" :key="line.id" :value="line.id">{{ [line.facts.order_no, line.facts.production_no, line.facts.contract_no, line.facts.material_name, line.facts.supplier, line.facts.ordered_quantity && `下单 ${line.facts.ordered_quantity} ${line.facts.unit}`].filter(Boolean).join(' · ') }}</option></select></label>
            <p v-else-if="purchaseHits" class="wide fabric-intake-alert">没找到待收明细。可换关键词查找，或按「采购待核对」登记。</p>
          </div>
          <div v-if="source" class="fabric-intake-source"><div><span class="fabric-intake-tag">{{ source.facts.source_category === 'SUPPLEMENT' ? '补数追货' : '正常采购' }}</span><strong>{{ source.facts.material_name }}</strong><p>{{ source.facts.material_code }} · {{ source.facts.order_no }}</p><p>{{ source.facts.supplier }}</p></div><div class="fabric-intake-progress"><span>待收数量</span><strong>{{ remaining ?? '待核对' }} <small v-if="remaining !== undefined">{{ unit }}</small></strong><p>本系统已入库 {{ fabricQuantity(source.warehouse_received_quantity ?? '0') }} {{ unit }}</p></div></div>
          <p v-if="source && remaining === undefined" class="fabric-intake-alert" role="note">起始待收量待负责人核对。本次按实物入库，剩余待收暂不计算。</p>
          <template v-if="mode === 'PENDING'">
            <p class="fabric-intake-alert">按实物收料，先保留送货凭证。确认采购单后，到「入库记录」补关联，库存只记一次。</p>
            <div class="fabric-intake-document-fields fabric-intake-manual">
              <label>物料<input v-model="materialSearch" aria-label="搜索入库物料" placeholder="按编码或名称搜索" @keydown.enter.prevent /><select :value="materialId" aria-label="选择入库物料" :disabled="sourceBusy" required @change="chooseManualMaterial"><option value="">选择已启用的物料</option><option v-for="item in materialChoices" :key="item.id" :value="item.id">{{ item.code }} · {{ item.name }} · {{ item.data.unit }}</option></select></label>
              <label>供应商<input v-model="supplierSearch" aria-label="搜索入库供应商" placeholder="按编号或名称搜索" @keydown.enter.prevent /><select v-model="supplierId" aria-label="选择入库供应商" :disabled="sourceBusy" required><option value="">选择已启用的供应商</option><option v-for="item in supplierChoices" :key="item.id" :value="item.id">{{ item.code }} · {{ item.name }}</option></select></label>
            </div>
            <label v-if="total !== '0'" class="fabric-receipt-overage">采购待核对原因<textarea v-model="pendingReason" aria-label="采购待核对原因" placeholder="例如供应商纸单没有采购单号" maxlength="1000" rows="2" required /></label>
          </template>
          <p v-if="sourceBusy" class="fabric-intake-alert" role="status">正在读取收料资料…</p>
          <p v-if="sourceError" class="fabric-intake-error" role="alert">{{ sourceError }} <Button v-if="mode === 'PENDING'" size="sm" type="button" variant="outline" @click="loadMasters">重新读取</Button></p>
          <div class="fabric-entry-document">
            <div class="fabric-intake-document-fields">
              <label><span>送货单号 / 收料依据 <b>*</b></span><input v-model="deliveryReference" aria-label="送货依据编号" placeholder="填写单号" maxlength="128" required /></label>
              <label><span>实际收货日期 <b>*</b></span><input v-model="receiptDate" type="date" aria-label="实际收货日期" :max="today" required /></label>
              <label><span>物料分类 <b>*</b></span><select v-model="category" aria-label="入库物料分类" :disabled="mode === 'PENDING'" required><option value="" disabled>请选择</option><option v-for="(label, value) in materialCategoryLabels" :key="value" :value="value">{{ label }}</option></select><small v-if="source && !source.material_category && suggestMaterialCategory(unit)">已按单位建议分类，可修改。</small></label>
            </div>
            <div class="fabric-intake-extra-fields">
              <label>送货单日期（选填）<input v-model="deliveryDate" type="date" aria-label="送货单日期" /></label>
              <label>收料备注（选填）<textarea v-model="note" aria-label="收料备注" placeholder="其他需要记录的信息" maxlength="2000" rows="1" /></label>
              <p class="fabric-intake-readonly">客户名称 · {{ fabricCustomerLabel(source?.facts.customer_name) }}<small v-if="!source && mode === 'PENDING'">补关联采购后自动同步</small></p>
            </div>
          </div>
          <FabricReceiptLines :retain-unavailable="needsRefresh || !!refreshed" :rows="rows" :category="category" :unit="unit" :locations="locations"
            :disabled="busy || !!submitted" :at-limit="rows.length >= 200" @add="addRow" @remove="removeRow" />
          <p v-if="duplicate" class="fabric-intake-error" role="alert">{{ duplicate }}</p>
          <p v-if="total === '0'" class="fabric-intake-alert" role="status">本次全部不可用，只登记差异，不增加库存</p>
          <FabricReceiptPriceFields v-if="mode === 'PENDING' || source" :key="source?.id ?? mode" v-model:price="unitPrice" v-model:currency="currency" :quantity="total" :unit="unit" :reference="source?.facts.unit_price" :purchase-linked="mode === 'ORDER'" />
          <label v-if="overage" class="fabric-receipt-overage">超出待收数量 {{ overage }} {{ unit }} · 超收说明<textarea v-model="reason" aria-label="超收说明" placeholder="说明本次超收的原因" maxlength="1000" rows="2" required /></label>
        </fieldset>
      </div>
      <footer class="fabric-intake-footer"><div class="fabric-intake-feedback"><p v-if="submitted && !busy" role="status">保存结果尚未确认。填写内容已锁定，重试会查询同一次入库结果。</p><p v-if="error" class="fabric-intake-error" role="alert">{{ error }}</p><p v-if="needsRefresh">草稿已保留。请刷新来源并核对后再提交。</p><p v-else-if="refreshed" role="status">{{ refreshed }}</p><span v-if="!error && !submitted && !refreshed">{{ total === '0' ? '保存后保留差异证据，不增加库存' : '保存后，仅可用入库量计入待检库存；不可用量当场退供应商' }}</span></div><div class="fabric-intake-actions"><Button type="button" variant="outline" :disabled="busy" @click="close">返回待收料</Button><Button v-if="needsRefresh" type="button" variant="outline" :disabled="busy" @click="refreshConflict">刷新最新来源</Button><Button type="submit" :disabled="busy || needsRefresh || (!submitted && !valid)">{{ busy ? '正在保存…' : submitted ? '重试本次入库' : '保存并入库' }}</Button></div></footer>
    </form>
  </DialogContent></DialogPortal></DialogRoot>
</template>

<style src="./fabric-receipt-entry.css"></style>
<style scoped>
@media(min-width: 701px) { .fabric-receipt-dialog { width: min(1280px, calc(100vw - 32px)); } }
.fabric-intake-source-choice { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; }
.fabric-intake-source-choice button[aria-pressed='true'] { border-color: var(--primary); color: var(--primary); }
.fabric-intake-source-tools { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: end; gap: 10px; margin-bottom: 12px; }
.fabric-intake-source-tools .wide { grid-column: 1 / -1; }
.fabric-intake-source-tools label, .fabric-intake-manual label { min-width: 0; }
</style>
