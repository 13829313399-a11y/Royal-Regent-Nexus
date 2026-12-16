<script setup lang="ts">
import FabricIssueMatch from './FabricIssueMatch.vue'
import { issueMatchPrompt, type HeldIssue } from './fabricIssueMatch'
import type { IssueReview } from '@/api/warehouseOperations'
import FabricReasonChoices from './FabricReasonChoices.vue'
import { computed, onBeforeUnmount, ref, shallowRef } from 'vue'
import { DialogContent, DialogDescription, DialogOverlay, DialogPortal, DialogRoot, DialogTitle } from 'reka-ui'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRouter } from 'vue-router'
import { Button } from '@/components/ui/button'
import { getApiErrorMessage } from '@/lib/http'
import { useId } from 'vue'
import { useRecipients } from './fabricCatalog'
import { useAuthStore } from '@/stores/auth'
import { warehouseOperationsApi as api, type FabricIssuePlanLine, type FabricIssueResult, type FabricRollIssue, type WarehouseOperationsWorkspace } from '@/api/warehouseOperations'
import FabricRollSelector from './FabricRollSelector.vue'
import { fabricQuantity } from './fabricDisplay'
import { quantityText, receiptQuantity } from './receiptQuantities'
import { fabricInventoryPath, fabricRecord, isPhysicalRoll, keepPendingRollIssue, pendingRollIssue, rollAllowance, rollCandidates, rollLot, sameFabricMaterial } from './fabricRollIssue'
import { warehouseRequestId } from './requestIdentity'
import { fabricApprovalLink } from './fabricApprovalLinks'

const props = defineProps<{ workspace: WarehouseOperationsWorkspace; requestId?: string; batchId?: string }>()
const emit = defineEmits<{ close: []; saved: [result: FabricIssueResult]; quantity: [requestId: string, batchId: string] }>()
const router = useRouter()
const owner = useAuthStore().currentUser?.id ?? ''
const identityKey = `${owner}:${props.requestId || props.batchId || 'stock'}`
const pending = shallowRef(pendingRollIssue(identityKey))
const workspace = shallowRef(props.workspace)
const result = shallowRef<FabricIssueResult>()
const items = ref<FabricIssuePlanLine[]>(pending.value?.items.map(item => ({ ...item })) ?? [])
const businessDate = ref(pending.value?.business_date ?? new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date()))
const recipientId = useId()
const { people } = useRecipients(() => !props.requestId, () => props.workspace.documents)
const person = ref(pending.value?.counterparty ?? ''), reason = ref(pending.value?.reason ?? '')
const sourceNo = ref(pending.value?.source_no ?? '')
const destination = ref(pending.value?.destination ?? '')
const message = ref(''), error = ref(''), busy = ref(false), stale = ref(false)
let active = true
onBeforeUnmount(() => { active = false })
const request = computed(() => workspace.value.documents.find(row => row.id === props.requestId && row.kind === 'REQUEST'))
const initial = computed(() => workspace.value.stock.find(row => row.id === props.batchId))
const sameLots = computed(() => new Set(workspace.value.documents.flatMap(record =>
  record.kind === 'ISSUE' && !record.reversed && record.data.original_id === props.requestId && record.batch_snapshot
    ? [rollLot(record.batch_snapshot)] : [])))
const candidates = computed(() => rollCandidates(workspace.value.stock, request.value?.data ?? initial.value, sameLots.value))
const hasUnlabelled = computed(() => {
  const identity = request.value?.data
  return !!identity && workspace.value.stock.some(batch => !isPhysicalRoll(batch)
    && sameFabricMaterial(batch, identity) && batch.location_verified && Number(batch.quantity) > 0
    && batch.quality_status !== 'HOLD' && batch.quality_status !== 'REJECTED')
})
const byId = computed(() => new Map(candidates.value.map(item => [item.batch.id, item.batch])))
const unit = computed(() => request.value?.data.unit ?? initial.value?.unit ?? candidates.value[0]?.batch.unit ?? '')
const sum = computed(() => items.value.reduce((total, item) => total + (receiptQuantity(item.quantity) ?? 0n), 0n))
const partial = computed(() => items.value.filter(item => item.mode !== 'WHOLE' || !byId.value.get(item.batch_id)?.physical_roll)
  .reduce((total, item) => total + (receiptQuantity(item.quantity) ?? 0n), 0n))
const allowance = computed(() => request.value ? rollAllowance(request.value.data.quantity, request.value.issued_quantity ?? '0', sum.value) : undefined)
const awaiting = computed(() => workspace.value.issue_approvals?.find(item => item.status === 'PENDING' && item.request_ids.includes(props.requestId ?? '')))
const changedRolls = computed(() => items.value.filter(row => {
  const batch = byId.value.get(row.batch_id)
  const amount = receiptQuantity(row.quantity)
  if (!batch) return true
  const available = receiptQuantity(batch.available_quantity ?? batch.quantity)
  if (available === undefined || amount === undefined || amount <= 0n) return true
  return row.mode === 'WHOLE' ? amount !== available : amount >= available
}))
const canSubmit = computed(() => workspace.value.permissions.read && workspace.value.permissions.operate && !busy.value && !stale.value
  && !!businessDate.value && (!props.requestId || !!request.value && !request.value.closed && !!allowance.value?.due && !awaiting.value)
  && (props.requestId || person.value.trim()) && items.value.length > 0 && !changedRolls.value.length
  && (!allowance.value?.over || reason.value.trim() && partial.value <= allowance.value.due))
const review = computed(() => !!allowance.value?.needsApproval && !workspace.value.permissions.approve_issue)
const missing = computed(() => allowance.value && allowance.value.due > sum.value ? allowance.value.due - sum.value : 0n)
const dirty = computed(() => !!items.value.length || !!person.value || !!reason.value || !!destination.value || !!sourceNo.value)
const approvalLink = computed(() => {
  const approval = result.value?.approval ?? awaiting.value
  if (result.value?.approval && approval?.status !== 'APPROVED') return fabricApprovalLink('mine', approval?.id)
  if (approval && workspace.value.permissions.approve_issue) return fabricApprovalLink('review', approval.id)
  if (approval?.status === 'APPROVED') return fabricApprovalLink('audit', approval.id)
  return { path: fabricInventoryPath, query: { factory: 'huakang-c', view: 'pending-issues', record: props.requestId, approval: approval?.id } }
})
function mayClose() {
  if (busy.value || pending.value) {
    error.value = '发料结果尚未确认，请核对原请求。'
    return false
  }
  return !!result.value || !dirty.value || window.confirm('本次选卷尚未保存，确定关闭？')
}
let returnFocus = false
function dismiss() {
  if (!mayClose()) return
  returnFocus = true
  emit('close')
}
function restoreTrigger(event: Event) {
  const key = props.requestId || props.batchId
  if (!returnFocus || !key) return
  const target = document.querySelector<HTMLElement>(`[data-fabric-roll-trigger="${CSS.escape(key)}"]:not(:disabled)`)
  if (!target) return
  event.preventDefault()
  target.focus()
}
onBeforeRouteLeave(mayClose)
onBeforeRouteUpdate(mayClose)
async function refresh() {
  busy.value = true
  try {
    const latest = await api.workspace('fabric')
    if (!active) return
    workspace.value = latest
    error.value = ''
    stale.value = false
    message.value = changedRolls.value.length ? '部分原卷状态已变化，请调整标出的选卷。' : '已刷新库存和申请，请核对选卷与本次实发量后提交。'
  } catch (failure) {
    if (active) error.value = getApiErrorMessage(failure)
  } finally { if (active) busy.value = false }
}
const issueMatch = shallowRef<HeldIssue<FabricRollIssue>>()
async function save(decision?: IssueReview) {
  const held = issueMatch.value
  if (!!held !== !!decision) return
  if (busy.value || result.value || !pending.value && !canSubmit.value) return
  const retry = pending.value
  const command: FabricRollIssue = held ? { ...held.command, issue_review: decision } : retry ?? {
    factory_id: 'huakang-c', request_id: warehouseRequestId(), expected_revision: workspace.value.revision,
    business_date: businessDate.value, counterparty: person.value.trim(), reason: reason.value.trim(),
    items: items.value.map(item => ({ ...item })),
    ...(sourceNo.value ? { source_no: sourceNo.value } : {}),
    ...(destination.value === 'INDONESIA' ? { destination: 'INDONESIA' } : {}),
    ...(review.value ? { approval_action: 'SUBMIT' } : {}),
  }
  issueMatch.value = undefined
  pending.value = command
  keepPendingRollIssue(identityKey, command)
  busy.value = true; error.value = ''; message.value = ''
  try {
    const saved = await api.rollIssue(command)
    keepPendingRollIssue(identityKey)
    if (!active) return
    pending.value = undefined
    result.value = saved
    emit('saved', saved)
    if (saved.approval?.status === 'PENDING') {
      busy.value = false
      await router.push(fabricApprovalLink('mine', saved.approval.id, true))
    }
  } catch (failure) {
    const status = (failure as { response?: { status?: number } }).response?.status
    const definitive = status && status !== 408 && status < 500 && !(retry && [401, 403].includes(status))
    if (definitive) keepPendingRollIssue(identityKey)
    if (!active) return
    const prompt = issueMatchPrompt(failure)
    if (prompt) {
      pending.value = undefined
      issueMatch.value = { prompt, command }
      return
    }
    error.value = getApiErrorMessage(failure)
    if (definitive) {
      pending.value = undefined
      stale.value = status === 409
    }
  } finally { if (active) busy.value = false }
}
</script>

<template>
  <DialogRoot :open="true" @update:open="value => { if (!value) dismiss() }">
    <DialogPortal>
      <DialogOverlay class="warehouse-guide-overlay" />
      <DialogContent class="fabric-receipt-dialog fabric-touch-dialog fabric-entry-receipt roll-issue"
        @close-auto-focus="restoreTrigger">
        <header class="fabric-intake-header">
          <div>
            <span class="fabric-intake-eyebrow">布料仓 · 出库领用</span>
            <DialogTitle>逐卷发料</DialogTitle>
            <DialogDescription>核对物料和仓位，按卷填写实发数量，再确认发料。</DialogDescription>
          </div>
          <Button type="button" variant="outline" aria-label="关闭逐卷发料" :disabled="busy" @click="dismiss">{{ result ? '关闭回执' : '关闭' }}</Button>
        </header>
        <div v-if="result" class="fabric-intake-body roll-result" :class="{ 'roll-tip': result.approval?.status === 'PENDING' }" role="status">
          <h3>{{ result.approval?.status === 'PENDING' ? '待审批，尚未发料' : result.approval?.status === 'RETURNED' ? '拟发方案已退回' : '已登记实际发料' }}</h3>
          <p v-if="result.approval?.status === 'PENDING'">冻结拟发 {{ items.length }} 支，共 {{ fabricQuantity(quantityText(sum)) }} {{ unit }}。本次未扣库存。</p>
          <p v-else-if="result.approval?.status === 'RETURNED'">{{ result.approval.decision_note }}</p>
          <p v-else>实际发出 {{ fabricQuantity(quantityText(sum)) }} {{ unit }}。</p>
          <RouterLink v-if="result.approval" :to="approvalLink">查看原审批</RouterLink>
          <RouterLink v-for="doc in result.documents" :key="doc.id" :to="fabricRecord(doc.id)">查看发料单 {{ doc.data.roll_no || doc.id }}</RouterLink>
        </div>
        <FabricIssueMatch v-else-if="issueMatch" :prompt="issueMatch.prompt" @back="issueMatch = undefined" @confirm="save" />
        <form v-else id="fabric-roll-issue-form" class="fabric-intake-form" @submit.prevent="save()">
          <div class="fabric-intake-body" role="region" aria-label="逐卷发料正文" tabindex="0">
            <div class="fabric-intake-source">
              <div>
                <span class="fabric-intake-tag">{{ request ? '领料申请' : '库存出库' }}</span>
                <strong>{{ request?.data.item_name || initial?.item_name || '选择要发出的实体卷' }}</strong>
                <p>{{ request?.data.item_code || initial?.item_code }}<template v-if="request"> · {{ request.data.source_no }} · {{ request.data.counterparty }}</template></p>
              </div>
              <div v-if="allowance && request" class="fabric-intake-progress">
                <span>本单待发</span>
                <strong>{{ fabricQuantity(quantityText(allowance.due)) }} <small>{{ unit }}</small></strong>
                <p>申请 {{ fabricQuantity(request.data.quantity) }} {{ unit }} · 已发 {{ fabricQuantity(request.issued_quantity || '0') }} {{ unit }}</p>
              </div>
            </div>
            <div class="fabric-intake-section-heading">
              <h3>逐卷填写实发数量</h3>
              <Button v-if="request && hasUnlabelled" type="button" variant="outline"
                :disabled="busy || !!pending || !!awaiting" @click="mayClose() && emit('quantity', request.id, '')">从无卷号库存按批次发料</Button>
              <Button v-else-if="initial" type="button" variant="outline"
                :disabled="busy || !!pending" @click="mayClose() && emit('quantity', '', initial.id)">按批次填数量和用料分配</Button>
            </div>
            <FabricRollSelector v-model="items" direct-entry :due="allowance?.due" :candidates="candidates"
              :original-id="request?.id" :disabled="busy || !!pending || !!awaiting" />
            <section class="roll-issue-check" aria-label="核对本次发料">
              <div v-if="items.length" class="roll-pick-summary">
                <h3>已选 {{ items.length }} 支</h3>
                <div v-for="row in items" :key="row.batch_id">
                  <span>{{ byId.get(row.batch_id)?.roll_no || '原卷已变化' }} · {{ byId.get(row.batch_id)?.location_label || byId.get(row.batch_id)?.location }} · {{ row.mode === 'CUT' ? '散剪' : '整卷' }}</span>
                  <strong>{{ row.quantity || '待填' }} {{ unit }}</strong>
                  <Button type="button" variant="ghost" size="sm" :disabled="busy || !!pending || !!awaiting"
                    @click="items = items.filter(item => item.batch_id !== row.batch_id)">{{ changedRolls.includes(row) ? '移除并重选' : '移除' }}</Button>
                </div>
              </div>
              <div v-if="awaiting" role="status" class="roll-tip">待审批，尚未发料。<RouterLink :to="approvalLink">查看原审批</RouterLink></div>
              <div v-else-if="allowance?.over && !changedRolls.length" role="status" class="roll-tip">
                累计超发 {{ fabricQuantity(quantityText(allowance.over)) }} {{ unit }}，占原申请 {{ fabricQuantity(request?.data.quantity) }} {{ unit }} 的 {{ allowance.percentage }}%。
                {{ partial > allowance.due ? '散剪或未核实的整卷超出待发，请调整数量。' : review ? '超过 10%，须提交主管。' : allowance.needsApproval ? '超过 10%，本次由主管批准并直接发料。' : '在 10% 以内，填写原因后直接发料。' }}
              </div>
              <fieldset :disabled="busy || !!pending || !!awaiting" class="fabric-receipt-fields roll-issue-fields">
                <label><span>实际发料日期 <b>*</b></span><input v-model="businessDate" type="date" required /></label>
                <label v-if="!request">去向<select v-model="destination"><option value="">本厂领用</option><option value="INDONESIA">发印尼（印尼专员领走打包）</option></select></label>
                <datalist :id="recipientId"><option v-for="name in people" :key="name" :value="name" /></datalist>
                <label v-if="!request">领用对象<input v-model.trim="person" :list="recipientId" placeholder="搜索部门、班组或手填" required maxlength="255" /></label>
                <label>纸单号（选填）<input v-model.trim="sourceNo" maxlength="128" /></label>
                <label class="roll-remark">{{ allowance?.over ? '超发原因（必填）' : '发料备注' }}<textarea v-model.trim="reason" :required="!!allowance?.over" maxlength="1000" rows="1" /><FabricReasonChoices v-if="allowance?.over" :disabled="busy || !!pending || !!awaiting" v-model="reason" group="OVER_ISSUE" /></label>
              </fieldset>
            </section>
          </div>
          <footer class="fabric-intake-footer">
            <div class="fabric-intake-feedback" aria-live="polite">
              <p v-if="message" role="status" class="roll-issue-message">{{ message }}</p>
              <div v-if="error" role="alert" class="roll-issue-error">{{ error }}
                <Button v-if="stale" type="button" variant="outline" size="sm" @click="refresh">刷新并核对</Button>
              </div>
              <p v-if="pending && !busy" role="status">保存结果待核对。使用同一原请求重试可避免重复发料。</p>
              <p v-if="changedRolls.length && !pending" class="fabric-intake-error">请核对所选卷的实发数量和可发库存。</p>
              <div v-else class="roll-total">
                <span>本次拟发 <strong>{{ quantityText(sum) }} {{ unit }}</strong></span>
                <span v-if="allowance?.over" class="roll-over">超发 {{ quantityText(allowance.over) }} {{ unit }} · {{ partial > allowance.due ? '请减少散剪数量' : !reason.trim() ? '请填写超发原因' : review ? '需主管审批' : '已填写原因' }}</span>
                <span v-else-if="allowance">发后还差 {{ quantityText(missing) }} {{ unit }}</span>
              </div>
            </div>
            <div class="fabric-intake-actions">
              <Button type="button" variant="outline" :disabled="busy" @click="dismiss">取消</Button>
              <Button type="submit" :disabled="busy || !pending && !canSubmit">
                {{ busy ? '正在核对…' : pending ? '核对原请求' : review ? '提交主管' : allowance?.over ? '直接发料' : '确认发料' }}
              </Button>
            </div>
          </footer>
        </form>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>

<style src="./fabric-receipt-entry.css"></style>
<style scoped>
@media (min-width:701px) {
  .roll-issue { width:min(1280px, calc(100vw - 32px)); }
}
.roll-issue .fabric-intake-section-heading { margin:18px 0 10px; }
.roll-issue .fabric-intake-source p { overflow-wrap:anywhere; }
.roll-issue-check { display:grid; gap:14px; margin-top:16px; min-width:0; }
.roll-pick-summary { display:grid; font-size:13px; }
.roll-pick-summary h3 { font-size:14px; font-weight:600; }
.roll-pick-summary > div { display:grid; grid-template-columns:minmax(0,1fr) auto auto; gap:10px; align-items:center; border-bottom:1px solid var(--border); overflow-wrap:anywhere; }
.roll-pick-summary strong { font-variant-numeric:tabular-nums; }
.roll-issue-fields { grid-template-columns:repeat(2,minmax(0,1fr)); align-items:start; }
.roll-issue-fields b,.roll-issue-error { color:var(--destructive); }
.roll-issue-fields textarea { resize:vertical; }
.roll-tip { font-size:13px; padding:10px 12px; line-height:1.6; border-left:3px solid var(--color-amber-600); background:var(--color-amber-50); color:var(--color-amber-900); }
.roll-total { display:flex; align-items:baseline; flex-wrap:wrap; gap:2px 18px; font-size:13px; font-variant-numeric:tabular-nums; }
.roll-total strong { font-size:18px; color:var(--primary); }
.roll-over { color:var(--color-amber-800); }
.roll-result { display:grid; gap:10px; }
.roll-result a,.roll-tip a { color:var(--primary); font-weight:600; text-decoration:underline; }
@media (min-width:901px) {
  .roll-issue-fields { grid-template-columns:1fr 1fr 2fr; }
  .roll-remark:nth-child(5) { grid-column:2 / -1; }
}
@media (max-width:900px) {
  .roll-remark { grid-column:1 / -1; }
}
@media (max-width:540px) {
  .roll-issue-fields { grid-template-columns:minmax(0,1fr); }
  .roll-pick-summary > div { gap:6px; }
}
</style>
