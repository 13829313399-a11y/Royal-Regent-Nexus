<script setup lang="ts">
import FabricReasonChoices from './FabricReasonChoices.vue'
import { fabricQuantity } from './fabricDisplay'
import { computed, onBeforeUnmount, ref } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRouter } from 'vue-router'
import { fabricApprovalsApi } from '@/api/fabricApprovals'
import { fabricApprovalLink } from './fabricApprovalLinks'
import { isAxiosError } from 'axios'
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogDescription } from 'reka-ui'
import { Button } from '@/components/ui/button'
import { fabricReceivingApi as api, type FabricReceipt, type FabricReceiptBlocker, type FabricReceiptReversalPreview, type FabricReceiptReversalRequest } from '@/api/fabricReceiving'
import { getApiErrorMessage } from '@/lib/http'
import { warehouseRequestId } from './requestIdentity'

const props = withDefaults(defineProps<{ record: FabricReceipt; canDirect?: boolean }>(), { canDirect: true })
const router = useRouter()
const emit = defineEmits<{ close: []; saved: [] }>()
const preview = ref<FabricReceiptReversalPreview>(), loading = ref(true), saving = ref(false), error = ref('')
const date = ref(new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date()))
const reason = ref(''), confirmed = ref(false), frozen = ref<FabricReceiptReversalRequest>()
const inventoryPath = '/modules/pmc-warehouse/fabric-warehouse/inventory'
const detailLabels: Record<string, string> = {
  ISSUE: '查看出库', TRANSFER: '查看调仓', SUPPLIER_RETURN: '查看退货', SUB_REWORK: '查看返工', STOCKTAKE: '查看盘点',
}
function blockerLink(item: FabricReceiptBlocker) {
  if (!item.movement_id) return
  if (item.subcontract_order_id) {
    return { label: '查看委外单', to: { path: inventoryPath, query: {
      factory: 'huakang-c', view: 'subcontract', subcontract_id: item.subcontract_order_id, subcontract_record: item.movement_id,
    } } }
  }
  const label = detailLabels[item.kind]
  if (label) return { label, to: { path: inventoryPath, query: { factory: 'huakang-c', view: 'movements', record: item.movement_id } } }
}
const blocked = computed(() => {
  if (!preview.value || preview.value.can_reverse) return
  const [message, ...lines] = preview.value.blocked_reason.split('\n')
  const movements = preview.value.blocked_movements
  const rows = movements?.length ? movements.map(item => ({ label: item.label, link: blockerLink(item) }))
    : lines.map(label => ({ label, link: undefined }))
  return { message, lines: rows.map(({ label, link }) => {
    const [title, ...details] = label.split(' · ')
    return { title, details: details.join(' · '), link }
  }) }
})
let alive = true
function canLeave() { return !saving.value && !frozen.value && (!reason.value || window.confirm('冲销原因尚未提交，确定离开？')) }
function close() { if (canLeave()) emit('close') }
onBeforeRouteLeave(canLeave); onBeforeRouteUpdate(canLeave)
function beforeUnload(event: BeforeUnloadEvent) { if (saving.value || frozen.value || reason.value) { event.preventDefault(); event.returnValue = '' } }
window.addEventListener('beforeunload', beforeUnload)
onBeforeUnmount(() => { alive = false; window.removeEventListener('beforeunload', beforeUnload) })
async function load() {
  loading.value = true; error.value = ''; preview.value = undefined
  try { const result = await api.reversalPreview(props.record.id); if (alive) preview.value = result }
  catch (e) { if (alive) error.value = getApiErrorMessage(e) }
  finally { if (alive) loading.value = false }
}
void load()
async function submit() {
  if (!preview.value?.can_reverse || saving.value || (!frozen.value && (!confirmed.value || !reason.value.trim()))) return
  frozen.value ??= { factory_id: 'huakang-c', request_id: warehouseRequestId(), expected_revision: preview.value.expected_revision,
    business_date: date.value, reason: reason.value.trim(), confirmed: true }
  saving.value = true; error.value = ''
  try {
    const submitted = props.canDirect
      ? (await api.reverse(props.record.id, frozen.value), undefined)
      : await fabricApprovalsApi.post('RECEIPT', props.record.id, frozen.value)
    if (!alive) return
    frozen.value = undefined; reason.value = ''; saving.value = false
    if (submitted) await router.push(fabricApprovalLink('mine', submitted.approval_id, true))
    else emit('saved')
  }
  catch (e) {
    if (!alive) return
    const status = isAxiosError(e) ? e.response?.status : undefined
    error.value = getApiErrorMessage(e)
    if (status === undefined || status === 408 || status >= 500) error.value = '冲销结果待确认，内容已锁定。请用原内容重试，避免重复办理。'
    else { frozen.value = undefined; if (status === 401 || status === 403) preview.value = undefined; if (status === 409) { const message = error.value; await load(); error.value = message } }
  } finally { if (alive) saving.value = false }
}
</script>

<template>
  <DialogRoot :open="true" @update:open="value => { if (!value) close() }"><DialogPortal>
    <DialogOverlay class="warehouse-guide-overlay" />
    <DialogContent class="warehouse-guide fabric-edit-dialog" @escape-key-down="event => { event.preventDefault(); close() }" @interact-outside="event => { event.preventDefault(); close() }">
      <header class="warehouse-guide-heading"><div><DialogTitle>冲销本次入库</DialogTitle><DialogDescription>扣回这笔入库的实收库存，保留原单和原因。原单有误时，先冲销关联出库，再冲销入库。</DialogDescription></div><Button variant="ghost" :disabled="saving || !!frozen" @click="close">关闭</Button></header>
      <form class="warehouse-guide-body" @submit.prevent="submit">
        <p>{{ record.facts.material_name }} · 送货依据 {{ record.delivery_reference }}<template v-if="record.facts.order_no"> · 采购单 {{ record.facts.order_no }}</template></p>
        <p>{{ blocked ? '原入库数量' : '本次扣回' }} <strong>{{ fabricQuantity(preview?.quantity ?? record.quantity) }} {{ preview?.unit ?? record.unit }}</strong>，共 {{ record.batches.length }} 项实物。</p>
        <p v-if="preview?.locations?.length">涉及仓位：{{ preview.locations.join('、') }}</p>
        <p v-if="preview?.can_reverse && preview.affects_purchase">采购待收将按本次冲销量恢复。</p>
        <p v-if="preview?.can_reverse && preview.affects_delivery">对应送货单的已收量将扣回本次数量，其他收货记录保留。</p>
        <p v-if="loading" role="status">正在核对原批次和后续业务…</p>
        <div v-if="blocked" class="reversal-blockers" role="alert">
          <strong>{{ blocked.message }}</strong>
          <ul v-if="blocked.lines.length">
            <li v-for="(line, index) in blocked.lines" :key="index">
              <div><b>{{ line.title }}</b><span v-if="line.details"> · {{ line.details }}</span></div>
              <Button v-if="line.link" as-child variant="outline" size="sm">
                <RouterLink :to="line.link.to">{{ line.link.label }}</RouterLink>
              </Button>
            </li>
          </ul>
        </div>
        <fieldset v-show="!blocked || !!reason" :disabled="loading || saving || !!frozen || !preview?.can_reverse" class="warehouse-operation-fields">
          <label>冲销日期<input v-model="date" type="date" required aria-label="入库冲销日期" /></label>
          <label class="full">冲销原因<textarea v-model="reason" required maxlength="1000" rows="3" aria-label="入库冲销原因" /><FabricReasonChoices v-model="reason" page="receipt_void" /></label>
          <label class="full"><span><input v-model="confirmed" type="checkbox" required aria-label="确认整单冲销入库" /> 已核对原单，确认整单冲销并保留记录</span></label>
        </fieldset>
        <p v-if="error" class="fabric-error" role="alert">{{ error }}</p>
        <div class="fabric-dialog-actions"><Button type="button" variant="outline" :disabled="saving || !!frozen" @click="close">返回</Button><Button v-if="!blocked" type="submit" :disabled="loading || saving || !preview?.can_reverse || (!frozen && (!confirmed || !reason.trim()))">{{ saving ? '正在冲销…' : frozen ? '用原内容重试冲销' : canDirect ? '确认整单冲销' : '提交冲销审批' }}</Button></div>
      </form>
    </DialogContent>
  </DialogPortal></DialogRoot>
</template>

<style scoped>
.reversal-blockers { padding: 12px 14px; border: 1px solid var(--destructive); border-radius: 8px; overflow-wrap: anywhere; font-size: 14px; line-height: 1.6; }
.reversal-blockers strong { color: var(--destructive); }
.reversal-blockers ul { padding: 0; list-style: none; margin: 0; }
.reversal-blockers li { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: 10px; padding-top: 8px; font-variant-numeric: tabular-nums; }
.reversal-blockers li + li { margin-top: 8px; border-top: 1px solid var(--border); }

form.warehouse-guide-body { gap: 10px; }
form.warehouse-guide-body > p { margin: 0; font-size: 13px; }
.reversal-blockers b { font-weight: 650; }
.reversal-blockers span { color: var(--muted-foreground); font-size: 13px; }
.warehouse-operation-fields{display:grid;gap:16px;border:0;padding:12px 0}.warehouse-operation-fields label{display:grid;gap:6px;font-size:13px}.warehouse-operation-fields input[type=date],textarea{padding:8px;border:1px solid #cbd5e1;border-radius:6px}.warehouse-operation-fields input[type=checkbox]{margin-right:6px}
</style>
