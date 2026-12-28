<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch, useId } from 'vue'
import { useRouter } from 'vue-router'
import { fabricApprovalsApi } from '@/api/fabricApprovals'
import { fabricApprovalLink } from './fabricApprovalLinks'
import { PencilLine } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { fabricReceivingApi, type ReceiptMetadataBatch, type ReceiptMetadataPreview, type ReceiptMetadataRequest, type ReceiptMetadataTarget } from '@/api/fabricReceiving'
import { getApiErrorMessage } from '@/lib/http'
import { warehouseRequestId } from './requestIdentity'
import FabricCustomerNameField from './FabricCustomerNameField.vue'

const props = withDefaults(defineProps<{ target: ReceiptMetadataTarget; canDirect?: boolean }>(), { canDirect: true })
const router = useRouter()
const emit = defineEmits<{ close: []; saved: [] }>()
const singleBatch = computed(() => !!props.target.batch_id)
const formId = useId()
const state = shallowRef<ReceiptMetadataPreview>()
const batches = ref<ReceiptMetadataBatch[]>([])
const reference = ref(''), note = ref(''), reason = ref('')
const customerName = ref('')
const error = ref(''), loading = ref(true), saving = ref(false), stale = ref(false), reload = ref(0)
const pending = shallowRef<ReceiptMetadataRequest>()
let alive = true
onBeforeUnmount(() => { alive = false })
watch([() => props.target.receipt_id, () => props.target.batch_id, reload], async (_, __, cleanup) => {
  const controller = new AbortController()
  cleanup(() => controller.abort())
  error.value = ''; state.value = undefined; pending.value = undefined; stale.value = false; loading.value = true
  try {
    const next = await fabricReceivingApi.metadata(props.target, controller.signal)
    if (controller.signal.aborted) return
    state.value = next
    batches.value = next.batches.map(batch => ({ ...batch }))
    reference.value = next.delivery_reference
    note.value = next.note
    customerName.value = next.customer_name ?? ''
    reason.value = ''
  } catch (e) {
    if (!controller.signal.aborted) error.value = getApiErrorMessage(e)
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}, { immediate: true })

const changedBatches = computed(() => batches.value.filter((batch, i) => {
  const original = state.value?.batches[i]
  return batch.dye_lot.trim() !== original?.dye_lot || batch.roll_no.trim() !== original?.roll_no
}))
const changedReference = computed(() => !singleBatch.value && !state.value?.reference_locked && reference.value.trim() !== state.value?.delivery_reference)
const changedNote = computed(() => !singleBatch.value && note.value.trim() !== state.value?.note)
const changedCustomer = computed(() => customerName.value.trim() !== (state.value?.customer_name ?? ''))
const valid = computed(() => !!state.value && !stale.value && !!reason.value.trim()
  && (!changedReference.value || !!reference.value.trim()) && changedBatches.value.every(batch => !!batch.dye_lot.trim())
  && (changedReference.value || changedNote.value || changedCustomer.value || changedBatches.value.length > 0))

async function save() {
  if (saving.value || !state.value || (!pending.value && !valid.value)) return
  pending.value ??= {
    ...props.target, factory_id: 'huakang-c', request_id: warehouseRequestId(),
    expected_revision: state.value.revision, reason: reason.value.trim(),
    ...(changedReference.value ? { delivery_reference: reference.value.trim() } : {}),
    ...(changedNote.value ? { note: note.value.trim() } : {}),
    ...(changedCustomer.value ? { customer_name: customerName.value.trim() } : {}),
    batches: changedBatches.value.map(({ batch_id, dye_lot, roll_no }) => ({ batch_id, dye_lot, roll_no })),
  }
  error.value = ''; saving.value = true
  try {
    if (props.canDirect) {
      await fabricReceivingApi.correctMetadata(pending.value)
      if (alive) emit('saved')
    } else {
      const id = props.target.batch_id || props.target.receipt_id
      if (!id) return
      const result = await fabricApprovalsApi.post('METADATA', id, pending.value)
      if (alive) await router.push(fabricApprovalLink('mine', result.approval_id, true))
    }
  } catch (e) {
    if (!alive) return
    const status = (e as { response?: { status?: number } }).response?.status
    error.value = getApiErrorMessage(e)
    stale.value = status === 409 && error.value.includes('重新打开更正')
    if (status && status < 500 && status !== 408 && status !== 429) pending.value = undefined
  } finally {
    if (alive) saving.value = false
  }
}
function close() { if (!saving.value) emit('close') }
</script>

<template>
  <WarehouseDetailDialog :title="state?.customer_only ? '更正客户名称' : singleBatch ? '更正缸卷号 / 客户' : '更正单号 / 缸卷号 / 客户'" :icon="PencilLine"
    description="仅更正标识并保留原值和经办记录。库存数量、仓位及金额保持原值。" close-label="关闭标识更正" @close="close">
    <p v-if="loading" role="status">正在读取当前入库标识…</p>
    <p v-if="error" class="metadata-error" role="alert">{{ error }}</p>
    <form v-if="state" :id="formId" class="metadata-form" @submit.prevent="save">
      <fieldset :disabled="saving || !!pending || stale">
        <template v-if="!singleBatch && !state.customer_only">
          <label>送货单号 / 收料依据<input v-model="reference" :readonly="state.reference_locked" maxlength="128" required /></label>
          <p v-if="state.reference_locked" class="metadata-hint">该单号由原送货单固定，缸卷号和备注仍可更正。</p>
          <label>收料备注<textarea v-model="note" maxlength="2000" rows="2" /></label>
        </template>
        <p v-if="state.customer_locked" class="metadata-hint">客户归属已随原委外回仓分摊保存。</p>
        <FabricCustomerNameField v-else v-model="customerName" />
        <section v-if="batches.length" class="metadata-batches" aria-label="可更正布料批次">
          <div v-for="(batch, i) in batches" :key="batch.batch_id" class="metadata-batch">
            <p>{{ singleBatch ? '原入库批次' : `第 ${i + 1} 个批次` }} · {{ batch.location }}<small>{{ batch.batch_id }}</small></p>
            <label>缸号 <input v-model="batch.dye_lot" :aria-label="singleBatch ? '缸号' : `批次 ${i + 1} 缸号`" maxlength="128" required /></label>
            <label>卷号（选填）<input v-model="batch.roll_no" :aria-label="singleBatch ? '卷号' : `批次 ${i + 1} 卷号`" maxlength="128" /></label>
          </div>
        </section>
        <label>更正原因<textarea v-model="reason" maxlength="1000" rows="2" required /></label>
      </fieldset>
    </form>
    <template #actions>
      <Button type="button" variant="outline" :disabled="saving" @click="close">取消</Button>
      <Button v-if="stale || (!state && error)" type="button" variant="outline" @click="reload++">重新读取</Button>
      <Button v-else type="submit" :form="formId" :disabled="saving || (!pending && !valid)">{{ saving ? '正在保存…' : pending ? '用原内容重试' : canDirect ? '保存更正' : '提交主管审批' }}</Button>
    </template>
  </WarehouseDetailDialog>
</template>

<style scoped>
.metadata-form fieldset,.metadata-form label,.metadata-batches { display:grid; gap:8px; min-width:0; }
.metadata-form fieldset { gap:12px; }
.metadata-form label,.metadata-hint,.metadata-batch small { font-size:13px; }
.metadata-form :is(input,textarea) { width:100%; min-width:0; border:1px solid var(--border); border-radius:6px; background:var(--card); padding:8px 10px; }
.metadata-form input[readonly] { background:var(--muted); color:var(--muted-foreground); }
.metadata-batch { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px 12px; padding:10px; border:1px solid var(--border); border-radius:8px; }
.metadata-batch p { grid-column:1/-1; }
.metadata-batch small { display:block; color:var(--muted-foreground); overflow-wrap:anywhere; }
.metadata-hint { margin-top:-6px; color:var(--muted-foreground); }
.metadata-error { color:var(--destructive); margin-bottom:10px; }
@media(max-width:700px) { .metadata-form :is(input,textarea) { min-height:44px; font-size:16px; } }
</style>
