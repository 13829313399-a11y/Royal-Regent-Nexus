<script setup lang="ts">
import { fabricQuantity } from './fabricDisplay'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRouter } from 'vue-router'
import { FocusScope } from 'reka-ui'
import { Button } from '@/components/ui/button'
import { useAuthStore } from '@/stores/auth'
import { getApiErrorMessage } from '@/lib/http'
import { warehouseOperationsApi as api, type FabricIssuePlan, type FabricIssuePlanLine, type WarehouseDocument, type WarehouseOperationsWorkspace } from '@/api/warehouseOperations'
import { keepGroupCommand, readGroupCommand, type PendingGroupCommand } from './fabricIssueGroupPending'
import { warehouseRequestId } from './requestIdentity'
import { fabricApprovalLink } from './fabricApprovalLinks'
import { quantityText, receiptQuantity } from './receiptQuantities'
import { remaining } from './operations'
import FabricRollSelector from './FabricRollSelector.vue'
import { requestRemainder, rollAllowance, rollCandidates } from './fabricRollIssue'
import { matchesDocument, searchTerm } from './warehouseSearch'

const emit = defineEmits<{ close: []; saved: [] }>()
const auth = useAuthStore(), router = useRouter()
const data = ref<WarehouseOperationsWorkspace>(), groupId = ref(''), manualOrder = ref(''), name = ref(''), selected = ref<string[]>([])
const date = ref(new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date()))
const busy = ref(false), error = ref(''), message = ref(''), plan = ref<FabricIssuePlan>(), lines = ref<FabricIssuePlanLine[]>([])
const acknowledged = ref(false), reason = ref(''), frozen = ref<PendingGroupCommand>(), requestSearch = ref('')
const needsRefresh = ref(false), submittedApproval = ref('')
let generation = 0
const groups = computed(() => data.value?.issue_groups ?? [])
const group = computed(() => groups.value.find(g => g.group_id === groupId.value))
const canOperate = computed(() => !!data.value?.permissions.read && !!data.value.permissions.operate)
const owner = computed(() => auth.currentUser?.id ?? '')
const membership = computed(() => new Map(groups.value.flatMap(g => g.request_ids.map(id => [id, g.group_id] as const))))
const requestOrder = ({ data }: WarehouseDocument) => data.cutting_request?.order_no || data.production_no || ''
const eligibleRequests = computed(() => (data.value?.documents ?? []).filter(r => r.kind === 'REQUEST' && !r.reversed
  && (!membership.value.has(r.id) || membership.value.get(r.id) === groupId.value)
  && (group.value?.request_ids.includes(r.id) || (!r.closed && Number(remaining(r.data.quantity, r.issued_quantity)) > 0))))
const associatedOrder = computed(() => group.value?.order_no || eligibleRequests.value
  .filter(r => selected.value.includes(r.id)).map(requestOrder).find(Boolean) || '')
const orderReadOnly = computed(() => !!associatedOrder.value || !selected.value.length)
const order = computed({
  get: () => associatedOrder.value || manualOrder.value,
  set: value => { if (!orderReadOnly.value) manualOrder.value = value },
})
const requestTerm = computed(() => searchTerm(requestSearch.value))
const requests = computed(() => eligibleRequests.value.filter(r =>
  (!associatedOrder.value || !requestOrder(r) || requestOrder(r) === associatedOrder.value)
  && matchesDocument(r, requestTerm.value)))
const canSaveGroup = computed(() => selected.value.length >= 2 && selected.value.length <= 100
  && !!order.value && !!name.value
  && selected.value.every(id => eligibleRequests.value.some(r => r.id === id) || group.value?.request_ids.includes(id)))
const changed = computed(() => !!plan.value || !!order.value || !!name.value || selected.value.length > 0)
function resetPlan() { plan.value = undefined; lines.value = []; acknowledged.value = false; needsRefresh.value = false }
function chooseGroup() {
  resetPlan(); manualOrder.value = ''; name.value = group.value?.name ?? ''
  selected.value = [...(group.value?.request_ids ?? [])]; error.value = ''; message.value = ''
}
function selectRequest(id: string, checked: boolean) {
  selected.value = checked ? [...selected.value, id] : selected.value.filter(v => v !== id)
  if (!selected.value.length || associatedOrder.value) manualOrder.value = ''
}
watch(date, resetPlan)
async function load() {
  const ticket = ++generation
  busy.value = true
  try {
    const result = await api.workspace('fabric')
    if (ticket === generation) {
      data.value = result
      selected.value = selected.value.filter(id =>
        eligibleRequests.value.some(r => r.id === id) || group.value?.request_ids.includes(id))
    }
  }
  catch(e) { if (ticket === generation) { data.value = undefined; error.value = getApiErrorMessage(e) } }
  finally { if (ticket === generation) busy.value = false }
  return ticket === generation
}
watch(() => [owner.value, auth.authorizationVersion], () => {
  generation++; busy.value = false; data.value = undefined; resetPlan(); selected.value = []; groupId.value = ''; manualOrder.value = ''; name.value = ''
  requestSearch.value = ''; reason.value = ''; error.value = ''; message.value = ''
  frozen.value = readGroupCommand(owner.value)
  if (owner.value) void load()
}, { immediate: true })
function canLeave() {
  if (busy.value || frozen.value) { error.value = '保存结果待确认，请用原内容重试，避免重复发料。'; return false }
  return !!submittedApproval.value || !changed.value || window.confirm('确定关闭配套发料？未确认的方案不会扣库存。')
}
function close() { if (canLeave()) emit('close') }
onBeforeRouteLeave(canLeave); onBeforeRouteUpdate(canLeave)
function unload(event: BeforeUnloadEvent) { if (changed.value || busy.value || frozen.value) { event.preventDefault(); event.returnValue = '' } }
window.addEventListener('beforeunload', unload)
onBeforeUnmount(() => { generation++; window.removeEventListener('beforeunload', unload) })

async function command(command: PendingGroupCommand) {
  if (busy.value || !owner.value || !canOperate.value) return
  const user = owner.value, ticket = generation
  const retry = !!frozen.value
  busy.value = true; error.value = ''; keepGroupCommand(user, command)
  try {
    if (command.kind === 'group') {
      const saved = await api.saveIssueGroup(command.body)
      keepGroupCommand(user)
      if (ticket !== generation) return
      frozen.value = undefined
      if (!await load()) return
      groupId.value = saved.group_id; chooseGroup(); message.value = '关联已保存，可生成发料方案。'
    } else {
      const saved = await api.issueGroup(command.body)
      keepGroupCommand(user)
      if (ticket !== generation) return
      frozen.value = undefined; resetPlan(); if (!await load()) return
      submittedApproval.value = saved?.approval?.id ?? ''
      message.value = saved?.approval?.status === 'PENDING' ? '待审批，尚未发料。拟发卷与数量已冻结。'
        : saved?.approval?.status === 'RETURNED' ? `拟发单已退回，尚未发料。${saved.approval.decision_note}`
        : '配套发料已登记，各领料单进度已更新。'
      emit('saved')
      if (saved?.approval?.status === 'PENDING') {
        busy.value = false
        await router.push(fabricApprovalLink('mine', saved.approval.id, true))
      }
    }
  } catch(e) {
    const status = (e as { response?: { status?: number } }).response?.status
    const uncertain = !status || status === 408 || status >= 500 || retry
    if (!uncertain) keepGroupCommand(user)
    if (ticket !== generation) return
    if (uncertain) { frozen.value = command; error.value = '保存结果待确认，原请求已保留，请用原内容重试。' }
    else {
      error.value = getApiErrorMessage(e)
      if (status === 409 && command.kind === 'issue') { needsRefresh.value = true; acknowledged.value = false }
      if (status === 409) await load()
    }
  } finally { if (ticket === generation) busy.value = false }
}
async function saveGroup() {
  if (!data.value || !canSaveGroup.value) return
  await command({ kind: 'group', body: { factory_id: 'huakang-c', request_id: warehouseRequestId(), expected_revision: data.value.revision,
    group_id: groupId.value, order_no: order.value, name: name.value, request_ids: [...selected.value] } })
}
async function recover() {
  if (!frozen.value || busy.value || !data.value?.permissions.read) return
  const ticket = generation, user = owner.value, original = frozen.value
  busy.value = true; error.value = ''
  try {
    const result = await api.recoverIssueGroup(original)
    keepGroupCommand(user)
    if (ticket !== generation) return
    frozen.value = undefined; resetPlan()
    if (!await load()) return
    message.value = result.state === 'committed' ? '原请求已成功，记录已刷新。' : '原未执行请求已停止，请重新生成方案后确认。'
    emit('saved')
  } catch(e) { if (ticket === generation) error.value = getApiErrorMessage(e) }
  finally { if (ticket === generation) busy.value = false }
}
async function generate(preserve = false) {
  if (!groupId.value || busy.value || frozen.value) return
  const ticket = generation
  const chosen = preserve ? lines.value.map(row => ({ ...row })) : undefined
  busy.value = true; error.value = ''
  if (!preserve) { resetPlan(); submittedApproval.value = '' }
  try {
    const result = await api.previewIssueGroup(groupId.value, date.value)
    if (ticket === generation) {
      plan.value = result; lines.value = chosen ?? result.items.map(row => ({ ...row }))
      needsRefresh.value = false; acknowledged.value = false
    }
  } catch(e) { if (ticket === generation) error.value = getApiErrorMessage(e) }
  finally { if (ticket === generation) busy.value = false }
}
function candidates(id: string) {
  const request = plan.value?.demands.find(d => d.request.id === id)?.request.data
  return plan.value?.candidates.filter(b => request && b.item_code === request.item_code && b.item_name === request.item_name
    && b.unit === request.unit && b.process_state === request.process_state && b.material_category === request.material_category) ?? []
}
function assigned(id: string) { return lines.value.filter(l => l.original_id === id).reduce((sum, l) => sum + (receiptQuantity(l.quantity) ?? 0n), 0n) }
function selectedRolls(id: string) { return lines.value.filter(row => row.original_id === id && row.mode) }
function replaceRolls(id: string, value: FabricIssuePlanLine[]) {
  lines.value = [...lines.value.filter(row => row.original_id !== id), ...value]
  acknowledged.value = false
}
const rules = computed(() => (plan.value?.demands ?? []).map(demand => {
  const request = demand.request, id = request.id
  const total = assigned(id)
  const rule = rollAllowance(request.data.quantity, request.issued_quantity ?? '0', total)
  const dayAvailable = receiptQuantity(demand.available_on_date ?? demand.remaining) ?? 0n
  const partial = lines.value.filter(row => row.original_id === id && (row.mode !== 'WHOLE'
    || !plan.value?.candidates.find(batch => batch.id === row.batch_id)?.physical_roll))
    .reduce((total, row) => total + (receiptQuantity(row.quantity) ?? 0n), 0n)
  return { id, ...rule, valid: partial <= rule.due,
    dateBlocked: total > dayAvailable && (rule.over === 0n || dayAvailable < rule.due) }
}))
const anyExtra = computed(() => rules.value.some(rule => rule.over > 0n))
const permissibleExtra = computed(() => anyExtra.value && rules.value.every(rule => rule.valid && !rule.dateBlocked))
const submitReview = computed(() => permissibleExtra.value && !data.value?.permissions.approve_issue && rules.value.some(rule => rule.needsApproval))
function shortage(id: string, need: string) { const value = (receiptQuantity(need) ?? 0n) - assigned(id); return value > 0 ? quantityText(value) : '0' }
function addLine(id: string) { lines.value.push({ original_id: id, batch_id: '', quantity: '' }); acknowledged.value = false }
async function issue() {
  if (!plan.value || !acknowledged.value || needsRefresh.value) return
  const pairs = new Set<string>(), batches = new Map<string, bigint>()
  for (const row of lines.value) {
    const value = receiptQuantity(row.quantity), key = `${row.original_id}:${row.batch_id}`
    if (!row.batch_id || value === undefined || value <= 0n || pairs.has(key)) { error.value = '请填写有效批次和正数数量，同一领料单的同批次请合并。'; return }
    pairs.add(key); batches.set(row.batch_id, (batches.get(row.batch_id) ?? 0n) + value)
  }
  if (rules.value.some(rule => rule.dateBlocked || !rule.valid)) {
    error.value = '累计不能超过所选业务日的可发额度。只有符合条件的整卷尾差可超发。'
    return
  }
  if (!lines.value.length || lines.value.some(row => !candidates(row.original_id).some(batch => batch.id === row.batch_id))
    || anyExtra.value && !reason.value.trim()
    || [...batches].some(([id, q]) => {
      const batch = plan.value!.candidates.find(b => b.id === id)
      return q > (receiptQuantity(batch?.available_quantity ?? batch?.quantity ?? '') ?? 0n)
    })) {
    error.value = '请核对所选卷、日期及可发量。只有整卷尾差可以超发，且须填写原因。'; return
  }
  await command({ kind: 'issue', body: { factory_id: 'huakang-c', group_id: groupId.value, request_id: warehouseRequestId(),
    expected_revision: plan.value.revision, token: plan.value.token, business_date: date.value, confirmed: true,
    reason: reason.value, items: lines.value.map(row => ({ ...row })),
    ...(submitReview.value ? { approval_action: 'SUBMIT' } : {}) } })
}
</script>

<template>
  <Teleport to="body"><div class="kit-overlay fabric-touch-overlay"><FocusScope as-child loop trapped><section class="kit-dialog fabric-touch-dialog" role="dialog" aria-modal="true" aria-label="同订单配套发料" @keydown.esc.prevent="close">
    <header><div><h2>同订单配套发料</h2><p>关联多张领料单，统一选缸；逐单核对后一起发料。</p></div><Button variant="outline" :disabled="busy || !!frozen" @click="close">关闭</Button></header>
    <main>
      <p v-if="error" role="alert" class="kit-error">{{ error }}</p><p v-if="message" role="status">{{ message }}</p>
      <RouterLink v-if="submittedApproval" :to="fabricApprovalLink('mine', submittedApproval)">查看原审批</RouterLink>
      <div v-if="frozen" class="kit-pending"><p>原{{ frozen.kind === 'group' ? '配套关联' : '配套发料' }}请求结果待确认，不能另开新单。</p><Button :disabled="busy || !canOperate" @click="command(frozen)">用原内容重试</Button><Button class="ml-3" variant="outline" :disabled="busy || !data?.permissions.read" @click="recover">核对结果／停止未执行请求</Button></div>
      <fieldset :disabled="busy || !!frozen || !canOperate">
        <label>配套组<select v-model="groupId" aria-label="选择配套组" @change="chooseGroup"><option value="">新建配套组</option><option v-for="g in groups" :key="g.group_id" :value="g.group_id">{{ g.order_no }} · {{ g.name }} · {{ g.request_ids.length }} 张领料单</option></select></label>
        <form class="kit-group" @submit.prevent="saveGroup">
          <div class="kit-fields"><label>订单 / 放产单号<input v-model.trim="order" aria-label="配套订单号" aria-describedby="kit-order-help" required maxlength="128" :readonly="orderReadOnly" /></label><label>配套组名称<input v-model.trim="name" aria-label="配套组名称" required maxlength="128" placeholder="如：衣身与捆条" :disabled="!!group" /></label></div>
          <p id="kit-order-help" role="status">
            {{ group ? '沿用配套组订单号。' : associatedOrder ? '订单号已从领料单带入。' : selected.length ? '所选领料单未带订单号，请填写订单 / 放产单号。' : '先勾选领料单，系统会带入已有订单号。' }}
          </p>
          <details :open="!group"><summary>关联领料单 · 已选 {{ selected.length }} 张</summary><input v-model.trim="requestSearch" type="search" aria-label="查找配套领料单" placeholder="查单号、物料、部件或领用方" />
            <div class="kit-requests"><label v-for="r in requests" :key="r.id" class="kit-check"><input type="checkbox" :checked="selected.includes(r.id)" :disabled="group?.request_ids.includes(r.id)" :aria-label="`关联领料单 ${r.id}`" @change="selectRequest(r.id, ($event.target as HTMLInputElement).checked)" /><span><strong>{{ r.data.source_no }} / {{ r.data.source_line }}</strong> · {{ r.data.counterparty }} · {{ r.data.purpose || '未填部件 / 用途' }}<small>{{ r.data.item_code }} {{ r.data.item_name }} · 待发 {{ fabricQuantity(remaining(r.data.quantity, r.issued_quantity)) }} {{ r.data.unit }} · {{ requestOrder(r) || '未填订单号' }}</small></span></label><p v-if="!requests.length">暂无符合条件的领料单。</p></div>
          </details><Button type="submit" variant="outline" :disabled="!canSaveGroup">{{ group ? '保存追加关联' : '保存配套组' }}</Button>
        </form>
        <div v-if="group" class="kit-generate"><label>发料日期<input v-model="date" type="date" aria-label="配套发料日期" /></label><Button @click="generate(needsRefresh)">{{ needsRefresh ? '刷新并保留选卷' : '生成推荐方案' }}</Button></div>
      </fieldset>
      <section v-if="plan" class="kit-plan"><h3>{{ plan.group.order_no }} · {{ plan.group.name }}</h3><p>优先沿用本组已发缸号，再用共用料；同等级优先满足整组，同缸按入库日期先发老料。不足时按实际可发量配套，方案不占库存。</p>
        <fieldset :disabled="busy || !!frozen || !canOperate" @input="acknowledged = false" @change="acknowledged = false">
          <article v-for="d in plan.demands" :key="d.request.id" class="kit-demand"><div class="kit-demand-title"><div><strong>{{ d.request.data.source_no }} / {{ d.request.data.source_line }} · {{ d.request.data.counterparty }}</strong><small>{{ d.request.data.purpose || '未填部件 / 用途' }} · {{ d.request.data.item_code }} {{ d.request.data.item_name }}</small></div><span>待发 {{ fabricQuantity(d.remaining) }} · 本次 {{ quantityText(assigned(d.request.id)) }} · 尚缺 {{ shortage(d.request.id, d.remaining) }} {{ d.request.data.unit }}</span></div>
            <p v-if="assigned(d.request.id) > (receiptQuantity(d.remaining) ?? 0n)" class="kit-pending" role="status">
              累计超发 {{ requestRemainder(quantityText(assigned(d.request.id)), d.remaining) }} {{ d.request.data.unit }}，占原申请 {{ fabricQuantity(d.request.data.quantity) }} {{ d.request.data.unit }} 的 {{ rules.find(rule => rule.id === d.request.id)?.percentage }}%。{{ submitReview ? '须提交主管。' : '填写原因后办理。' }}
            </p>
            <details v-if="rollCandidates(candidates(d.request.id)).length">
              <summary>选卷或扫码发料</summary>
              <FabricRollSelector :model-value="selectedRolls(d.request.id)" :original-id="d.request.id" :candidates="rollCandidates(candidates(d.request.id))"
                @update:model-value="replaceRolls(d.request.id, $event)" />
            </details>
            <div v-for="(line, index) in lines" :key="index"><div v-if="line.original_id === d.request.id && !line.mode" class="kit-line"><label>批次 / 缸号 / 卷号 / 仓位<select v-model="line.batch_id" :aria-label="`配套批次 ${index + 1}`"><option value="">选择同物料批次</option><option v-for="b in candidates(line.original_id)" :key="b.id" :value="b.id">{{ b.lot || '缸号未知' }} · 卷 {{ b.roll_no || '—' }} · {{ b.location }} · {{ b.counterparty || '来源未知' }} · {{ b.received_on }} · 所选日可发 {{ fabricQuantity(b.available_quantity ?? b.quantity) }} {{ b.unit }}</option></select></label><label>实发数量<input v-model.trim="line.quantity" inputmode="decimal" :aria-label="`配套数量 ${index + 1}`" /></label><Button variant="ghost" @click="lines.splice(index, 1); acknowledged = false">移除</Button></div></div>
            <Button variant="outline" size="sm" :disabled="lines.length >= 500 || !candidates(d.request.id).length" @click="addLine(d.request.id)">添加批次</Button>
          </article><p v-if="!plan.demands.length">组内领料单已发完或已关闭。</p>
          <label>{{ permissibleExtra ? '超发原因（必填）' : '备注（选填）' }}<textarea v-model.trim="reason" :required="permissibleExtra" rows="2" maxlength="1000" /></label>
        </fieldset>

      </section>
    </main>
    <footer v-if="plan" class="kit-submit">
        <label class="kit-check"><input v-model="acknowledged" type="checkbox" :disabled="busy || !!frozen || !canOperate" aria-label="确认配套发料方案" />已核对各部件、领用方、缸号及实发数量，按本方案发料；不足部分保留待发。</label>
        <Button :disabled="busy || !!frozen || !canOperate || !acknowledged || !lines.length || needsRefresh || permissibleExtra && !reason.trim()" @click="issue">{{ submitReview ? '提交主管' : permissibleExtra ? '直接发料' : '确认配套发料' }}</Button>
    </footer>
  </section></FocusScope></div></Teleport>
</template>

<style scoped>
.kit-submit{padding:16px 24px;border-top:1px solid var(--border)}
.kit-fields input[readonly]{background:var(--muted)}
.kit-overlay{position:fixed;inset:0;z-index:90;display:grid;place-items:center;padding:20px;background:#0f172a80}.kit-dialog{width:min(1120px,100%);max-height:94dvh;overflow:auto;background:var(--card);color:var(--foreground);border-radius:12px}header{display:flex;justify-content:space-between;align-items:center;padding:20px 24px;border-bottom:1px solid var(--border)}h2{font-size:20px;font-weight:600}h3{font-weight:600}main{padding:24px}fieldset{border:0;padding:0;min-width:0}label{display:flex;flex-direction:column;gap:6px;font-size:13px}input,select,textarea{min-width:0;padding:8px;border:1px solid var(--border);border-radius:6px;background:var(--card);font:inherit}p,small{font-size:12px;color:var(--muted-foreground);line-height:1.7}p{margin:8px 0}small{display:block}.kit-fields{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin:16px 0}.kit-group{padding-bottom:20px;border-bottom:1px solid var(--border)}summary{cursor:pointer;font-size:13px;margin:12px 0}.kit-check{flex-direction:row;align-items:flex-start;gap:10px;margin:12px 0}.kit-check input{margin-top:4px}.kit-requests{max-height:240px;overflow:auto}.kit-generate{display:flex;gap:16px;align-items:end;margin:20px 0}.kit-plan{margin-top:20px}.kit-demand{padding:16px;margin:16px 0;border:1px solid var(--border);border-radius:8px}.kit-demand-title{display:flex;justify-content:space-between;gap:16px;font-size:13px}.kit-line{display:grid;grid-template-columns:minmax(220px,1fr) 140px auto;gap:12px;align-items:end;margin:12px 0}.kit-error{color:#b91c1c}.kit-pending{padding:16px;background:var(--muted)}@media(max-width:700px){.kit-overlay{padding:8px}header,main{padding:16px}.kit-fields,.kit-line{grid-template-columns:1fr}.kit-demand-title{display:block}}
</style>
