<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, shallowRef } from 'vue'
import { useId } from 'vue'
import { customerHistory, materialFields, materials, useOptions } from './fabricCatalog'
import { ClipboardPlus } from '@lucide/vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { Button } from '@/components/ui/button'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { getApiErrorMessage } from '@/lib/http'
import { isAxiosError } from 'axios'
import { materialCategoryLabels } from '@/api/fabricReceiving'
import { fabricProcurementApi, type ManualFabricSource, type ManualFabricSourceResult } from '@/api/fabricProcurement'
import { usageLabels } from './fabricSourceLabels'
import { warehouseRequestId } from './requestIdentity'
import { keepPendingFabricSource, readPendingFabricSource } from './pendingFabricRequests'

const props = defineProps<{ kind: ManualFabricSource['source_type']; actor: string }>()
const emit = defineEmits<{ close: []; saved: [source: ManualFabricSourceResult] }>()
const customer = props.kind === 'CUSTOMER'
const title = customer ? '登记客供来源' : '新增自采单'
const today = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date())
const previous = readPendingFabricSource(props.actor, props.kind)
const draft = reactive<ManualFabricSource>(previous ? { ...previous } : {
  request_id: warehouseRequestId(), source_type: props.kind, usage: 'LOCAL_FACTORY', material_category: 'ACCESSORY',
  supplier: '', material_code: '', material_name: '', unit: '', quantity: '', unit_price: '', currency: 'CNY',
  expected_date: today, document_no: '', note: '',
})
const catalogId = useId()
const { items: names } = useOptions('customers', customerHistory, () => customer)
const { items: records } = useOptions('materials', materials, () => customer)
function chooseMaterial(value: string) {
  if (!customer) return
  const item = records.value.find(row => row.code === value.trim())
  if (item) Object.assign(draft, materialFields(item))
}
const pending = shallowRef<ManualFabricSource | undefined>(previous)
const busy = ref(false), error = ref('')
let saved = false, active = true
onBeforeUnmount(() => { active = false })
const dirty = computed(() => !!(draft.supplier || draft.material_code || draft.material_name || draft.unit ||
  draft.quantity || draft.unit_price || draft.note || draft.document_no || draft.expected_date !== today))
function mayLeave() {
  return saved || (!busy.value && (!dirty.value && !pending.value || window.confirm(pending.value
    ? '建单结果尚未确认。离开前可核对原请求，避免重复建单。确定离开？' : '来源尚未保存。确定离开？')))
}
onBeforeRouteLeave(mayLeave)
onBeforeRouteUpdate(mayLeave)

async function save() {
  if (busy.value) return
  if (!pending.value && !(Number(draft.quantity) > 0)) { error.value = '订货数量须大于零。'; return }
  pending.value ??= { ...draft }
  keepPendingFabricSource(props.actor, props.kind, pending.value)
  busy.value = true
  error.value = ''
  try {
    const result = await fabricProcurementApi.createSource(pending.value)
    if (!active) return
    keepPendingFabricSource(props.actor, props.kind)
    saved = true
    emit('saved', result)
  } catch (failure) {
    if (!active) return
    const status = isAxiosError(failure) ? failure.response?.status : undefined
    if (status && [400, 409, 422].includes(status)) {
      keepPendingFabricSource(props.actor, props.kind)
      pending.value = undefined; draft.request_id = warehouseRequestId()
    }
    error.value = getApiErrorMessage(failure)
  } finally { busy.value = false }
}
</script>

<template>
  <WarehouseDetailDialog :title="title" :icon="ClipboardPlus" close-label="关闭来源建单"
    :description="customer ? '保存后定位交接原单，可登记数量并按零元入库。' : '保存后定位这笔自采单，可继续登记实际入库。'" @close="mayLeave() && emit('close')">
    <form id="fabric-manual-source-form" class="source-draft" @submit.prevent="save">
      <fieldset :disabled="busy || !!pending">
        <label>{{ customer ? '客户' : '供应商' }}<input v-model.trim="draft.supplier" :list="customer ? catalogId : undefined" required maxlength="255" /></label>
        <label>{{ customer ? '原交接凭证号' : '供应商凭证号（选填）' }}<input v-model.trim="draft.document_no" :required="customer" maxlength="128" /></label>
        <datalist v-if="customer" :id="catalogId"><option v-for="name in names" :key="name" :value="name" /></datalist>
        <datalist v-if="customer" :id="catalogId + '-items'"><option v-for="row in records" :key="row.id" :value="row.code">{{ row.name }} · {{ row.data.unit }}</option></datalist>
        <label>物料编号<input v-model.trim="draft.material_code" :list="customer ? catalogId + '-items' : undefined" @change="chooseMaterial(($event.target as HTMLInputElement).value)" :placeholder="customer ? '按编号或名称查找' : undefined" required maxlength="128" /></label>
        <label>物料名称<input v-model.trim="draft.material_name" required maxlength="255" /></label>
        <label>物料分类<select v-model="draft.material_category"><option v-for="(label, value) in materialCategoryLabels" :key="value" :value="value">{{ label }}</option></select></label>
        <label>计量单位<input v-model.trim="draft.unit" required maxlength="32" /></label>
        <label>{{ customer ? '交接数量' : '订货数量' }}<input v-model.trim="draft.quantity" inputmode="decimal" required pattern="[0-9]{1,12}(\.[0-9]{1,6})?" /></label>
        <label>{{ customer ? '备注单价（选填）' : '自采单价' }}<input v-model.trim="draft.unit_price" inputmode="decimal" :required="!customer" pattern="[0-9]{1,12}(\.[0-9]{1,6})?" /></label>
        <label>原币<select v-model="draft.currency"><option value="CNY">人民币 CNY</option><option value="HKD">港币 HKD</option><option value="USD">美元 USD</option><option value="EUR">欧元 EUR</option></select></label>
        <label>预计到货日<input v-model="draft.expected_date" type="date" required /></label>
        <label>用途<select v-model="draft.usage"><option v-for="(label, value) in usageLabels" :key="value" :value="value">{{ label }}</option></select></label>
        <label class="source-note">备注<textarea v-model.trim="draft.note" maxlength="2000" rows="2" /></label>
      </fieldset>
      <p v-if="pending && !busy" role="status">原建单结果待核对。请用原请求查看保存结果。</p>
      <p v-if="error" role="alert">{{ error }}</p>
    </form>
    <template #actions>
      <Button variant="outline" :disabled="busy" @click="mayLeave() && emit('close')">取消</Button>
      <Button type="submit" form="fabric-manual-source-form" :disabled="busy">{{ busy ? '正在保存…' : pending ? '核对原请求' : '保存并定位' }}</Button>
    </template>
  </WarehouseDetailDialog>
</template>

<style scoped>
.source-draft fieldset { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px 16px; border: 0; padding: 0; }
.source-draft label { display: grid; gap: 4px; min-inline-size: 0; font-size: .8125rem; color: var(--foreground); }
.source-draft :is(input, select, textarea) { width: 100%; min-width: 0; min-height: 36px; padding: 5px 9px; border: 1px solid var(--input); border-radius: 6px; background: var(--background); }
.source-note { grid-column: 1 / -1; }
.source-draft [role='alert'] { margin-top: 10px; color: var(--destructive); }
@media (max-width: 420px) { .source-draft fieldset { gap: 9px 8px; } .source-draft :is(input, select, textarea) { min-height: 44px; } }
</style>
