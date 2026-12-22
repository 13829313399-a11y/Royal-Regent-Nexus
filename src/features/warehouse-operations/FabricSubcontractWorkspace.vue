<script setup lang="ts">
import FabricApprovalBackLink from './FabricApprovalBackLink.vue'
import { fabricApprovalsApi } from '@/api/fabricApprovals'
import { fabricApprovalLink } from './fabricApprovalLinks'
import { fabricCustomerLabel, fabricQuantity } from './fabricDisplay'
import { computed, inject, nextTick, onBeforeUnmount, ref, useId, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { Button } from '@/components/ui/button'
import { useAuthStore } from '@/stores/auth'
import { getApiErrorMessage } from '@/lib/http'
import { actionLabels, processes, stageLabels, subcontractApi, subcontractOrderLink, subcontractReturnable, type Processor, type Stage, type SubOrder, type SubWorkspace } from '@/api/fabricSubcontract'
import { warehouseOperationsApi, type WarehouseBatch } from '@/api/warehouseOperations'
import { inventorySearchKey } from './inventorySearch'
import { subcontractDispatched } from './operations'
import { purchaseSearchKey } from './purchaseSearch'
import { warehouseRequestId } from './requestIdentity'
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogDescription, DialogTitle } from 'reka-ui'
import FabricSubcontractPrint from './FabricSubcontractPrint.vue'
import FabricSubcontractQuotes from './FabricSubcontractQuotes.vue'
import FabricSubcontractCosts from './FabricSubcontractCosts.vue'
import FabricSubcontractSettlement from './FabricSubcontractSettlement.vue'
import FabricSubcontractIncidents from './FabricSubcontractIncidents.vue'
import FabricSubcontractFlow from './FabricSubcontractFlow.vue'
import FabricSubcontractOrderForm from './FabricSubcontractOrderForm.vue'
import FabricSubcontractActionForm from './FabricSubcontractActionForm.vue'
import FabricSubcontractProgress from './FabricSubcontractProgress.vue'
import FabricSubcontractReport from './FabricSubcontractReport.vue'
import FabricSubcontractLossReview from './FabricSubcontractLossReview.vue'
import { fabricRecord, fabricRollStock } from './fabricRollIssue'
import { quantityText, receiptQuantity } from './receiptQuantities'
import './fabric-subcontract.css'

const props = defineProps<{ mode: 'orders' | 'processors' }>()
const auth = useAuthStore()
const route = useRoute()
const router = useRouter()
const search = inject(inventorySearchKey, undefined), masterSearch = inject(purchaseSearchKey, undefined)
const data = ref<SubWorkspace>(), selected = ref(''), create = ref(false), editor = ref<Processor>(), stage = ref<Stage>(), original = ref('')
const busy = ref(false), loading = ref(false), error = ref(''), notice = ref('')
const touched = ref(false)
const quoteProcessor = ref('')
const quoteOwner = computed(() => data.value?.processors.find(p => p.id === quoteProcessor.value))
const printIds = ref<string[]>([])
const printOrders = computed(() => {
  const ids = new Set(printIds.value)
  return data.value?.orders.filter(o => ids.has(o.id)) ?? []
})
let initiator: HTMLElement | null = null
const titles: Partial<Record<Stage, string>> = {
  SEND:'办理发料', ISSUE:'办理领用', RECEIVE:'办理点收', DELIVER:'登记到货',
}
const instructions: Partial<Record<Stage, string>> = {
  SEND:'核对卷号和实发数量，确认后扣减这批原料的库存。',
  DELIVER:'填写本次送回数量。可当场点收入库，也可以先登记到货。',
  RECEIVE:'按送货单核对实物，填写本次实收和回仓仓位。',
  ISSUE:'按部门来单填写领用数量和实际去向，确认后扣减回仓库存。',
  REWORK:'把已回仓的加工品发回加工厂，确认后扣减该批库存。',
  RAW_RETURN:'按原实发凭证收回剩余原料，确认后增加原料库存。',
  CLOSE:'结单前请先核对实收、余料和返工情况。结单后仍可领用已入库的加工品。',
}
const actionTitle = computed(() => stage.value ? titles[stage.value] ?? actionLabels[stage.value] : '')
const actionForm = ref<InstanceType<typeof FabricSubcontractActionForm>>()
const restrictedReceiptIds = ref<ReadonlySet<string>>()
const content = ref<HTMLElement>()
const order = computed(() => {
  if (selected.value) return data.value?.orders.find(o => o.id === selected.value)
  const stockId = route.query.raw_return_from
  if (props.mode === 'orders' && typeof stockId === 'string') {
    return data.value?.orders.find(o => o.events.some(event => event.kind === 'SEND' && event.stock_id === stockId))
  }
})
const term = computed(() => (props.mode === 'orders' ? search : masterSearch)?.search.value.trim().toLowerCase() || '')
const matchingOrders = computed(() => (data.value?.orders ?? []).filter(o => [o.id,o.processor.name,o.process,o.source_no,o.fkb_no,
  ...o.outputs.map(p => [p.item_code,p.item_name,p.article_no,p.specification].join(' '))].join(' ').toLowerCase().includes(term.value)))
const filters = ['全部', '进行中', '已收齐', '已结单'] as const
type OrderFilter = typeof filters[number]
const activeFilter = ref<OrderFilter>('全部')
const resultsId = useId()
const openOnly = computed(() => props.mode === 'orders' && route.query.subcontract_scope === 'open')
watch(openOnly, () => { activeFilter.value = '全部' })
const orderGroups = computed(() => {
  const groups: Record<OrderFilter, SubOrder[]> = { 全部: matchingOrders.value, 进行中: [], 已收齐: [], 已结单: [] }
  for (const order of matchingOrders.value) groups[orderCategory(order)].push(order)
  return groups
})
const visibleOrders = computed(() => openOnly.value
  ? matchingOrders.value.filter(order => !order.closure)
  : orderGroups.value[activeFilter.value])
const emptyMessage = computed(() => {
  if (term.value && !matchingOrders.value.length) return '没有匹配的委外单。'
  if (openOnly.value) return '当前没有未结案的委外单。'
  if (activeFilter.value === '全部') return '暂无委外单。'
  return term.value ? `没有匹配的${activeFilter.value}委外单。` : `暂无${activeFilter.value}委外单。`
})
const processors = computed(() => (data.value?.processors ?? []).filter(p => [p.code,p.name,...p.processes].join(' ').toLowerCase().includes(term.value)))
const progressSummary = computed(() => {
  const current = order.value
  if (!current) return []
  return [
    { label: '仍在厂', field: 'undelivered' },
    { label: '到厂待点收', field: 'uncounted' },
    { label: '净实收', field: 'received' },
  ] as const
})
function totalOutput(field: 'undelivered' | 'uncounted' | 'received') {
  const current = order.value
  if (!current) return '—'
  const totals = new Map<string, bigint>()
  const dispatched = subcontractDispatched(current)
  for (const row of current.outputs) {
    const quantity = field === 'undelivered' && !dispatched ? 0n : receiptQuantity(row[field]) ?? 0n
    totals.set(row.unit, (totals.get(row.unit) ?? 0n) + quantity)
  }
  return [...totals.entries()].map(([unit, qty]) => `${fabricQuantity(quantityText(qty))} ${unit}`).join(' · ')
}
const movementLabels = { ISSUE:'出库领用', TRANSFER:'调仓', RETURN:'退料', CORRECTION:'冲销' }
type Pending = { path: string; body: Record<string,unknown>; correctionTarget?: string }
const pending = ref<Pending>()
const canRetry = computed(() => ['/processors','/quotes'].includes(pending.value?.path ?? '') ? data.value?.can_manage
  : pending.value?.path === '/settlements' ? data.value?.can_confirm_settlement === true
  : pending.value?.path === '/incidents/void' ? data.value?.can_correct
  : pending.value?.body.decision ? data.value?.can_approve_loss
  : pending.value?.body.kind === 'VOID' && !pending.value.correctionTarget ? data.value?.can_correct : data.value?.can_operate)
const storageKey = () => 'fabric-subcontract:huakang-c:'+auth.currentUser?.id+':'+props.mode
const locked = computed(() => busy.value || !!pending.value)
let generation = 0, loadId = 0
async function load() {
  const seq = ++loadId
  loading.value = true
  try {
    const result = props.mode === 'processors' ? await subcontractApi.processors() : await subcontractApi.workspace()
    if (seq === loadId) {
      data.value = result
      restrictedReceiptIds.value = undefined
      if (result.orders.some(o => o.outputs.some(p => Number(p.available) === 0 && Number(p.reworked) > 0 &&
        (o.closure || (Number(p.outstanding) === 0 && Number(p.uncounted) === 0))))) {
        void loadRestrictedReceipts(seq, result.revision)
      }
    }
  } catch(e) { if (seq === loadId) { data.value=undefined; error.value=getApiErrorMessage(e) } }
  finally { if(seq === loadId) loading.value=false }
}
async function loadRestrictedReceipts(seq: number, revision: number) {
  // After the original receipt's rework quota is exhausted, restricted batches only appear in the stock ledger.
  try {
    const ledger = await warehouseOperationsApi.workspace('fabric')
    if (seq !== loadId || ledger.revision !== revision) return
    const roots = new Set<string>()
    for (const batch of ledger.stock as (WarehouseBatch & { original_batch_id?: string })[]) {
      if (batch.original_batch_id && Number(batch.quantity) > 0 &&
        (batch.quality_status === 'HOLD' || batch.quality_status === 'REJECTED')) roots.add(batch.original_batch_id)
    }
    restrictedReceiptIds.value = roots
  } catch {
    // Keep the affected progress node pending until its stock status can be confirmed.
  }
}
function close() { selected.value=''; create.value=false; editor.value=undefined; stage.value=undefined; original.value='' }
function selectOrder(id: string) {
  close()
  selected.value = id
  if (route.query.subcontract_id !== (id || undefined) || route.query.raw_return_from) {
    void router.replace({ path:route.path, query:{...route.query, subcontract_id:id || undefined, raw_return_from:undefined, subcontract_record:undefined} })
  }
}
watch(() => route.query.subcontract_id, id => {
  if (props.mode === 'orders' && selected.value !== (id || '')) {
    close()
    selected.value = typeof id === 'string' ? id : ''
  }
})
watch([() => props.mode, () => auth.currentUser?.id, () => auth.authorizationVersion], () => {
  activeFilter.value = '全部'
  quoteProcessor.value = ''
  printIds.value = []
  generation++; close(); if(props.mode === 'orders' && typeof route.query.subcontract_id === 'string') selected.value=route.query.subcontract_id; data.value=undefined; busy.value=false; notice.value=''; error.value=''; pending.value=undefined
  try { const saved = sessionStorage.getItem(storageKey()); if(saved) pending.value=JSON.parse(saved) } catch { /* storage may be disabled */ }
  void load()
}, {immediate:true, flush:'sync'})
watch([order, () => route.query.raw_return_from], async ([current, stockId]) => {
  if (!current || typeof stockId !== 'string' || !data.value?.can_operate || locked.value) return
  const event = current.events.find(row => row.kind === 'SEND' && row.stock_id === stockId)
  if (current.closure || !event || event.voided || !(Number(subcontractReturnable(event)) > 0)) {
    stage.value=undefined
    error.value='这笔原料实发当前不能退回，请核对委外单状态及可退数量。'
    return
  }
  startStage('RAW_RETURN', event.id)
  await nextTick()
  const form = actionForm.value?.$el as HTMLFormElement | undefined
  form?.scrollIntoView?.({block:'center', behavior:'instant'})
  form?.querySelector<HTMLInputElement>('input[inputmode=decimal]')?.focus({preventScroll:true})
}, {flush:'post'})
watch([order, () => route.query.subcontract_record], async ([current, id]) => {
  if (!current || typeof id !== 'string') return
  await nextTick()
  revealRecord(id)
}, {flush:'post', immediate:true})
function revealRecord(id: string) {
  const target = content.value?.querySelector<HTMLElement>(`[data-subcontract-record="${CSS.escape(id)}"]`)
  if (target instanceof HTMLDetailsElement) target.open = true
  target?.scrollIntoView?.({block:'center', behavior:'instant'})
  target?.focus({preventScroll:true})
}
onBeforeUnmount(() => { generation++; loadId++ })
function remember(value?: Pending) {
  pending.value=value
  try { if(value) sessionStorage.setItem(storageKey(),JSON.stringify(value)); else sessionStorage.removeItem(storageKey()) } catch { /* keep the request in memory */ }
}
async function submit(path: string, body: Record<string,unknown>) {
  if (!data.value || locked.value) return
  if (path === '/settlements' && !data.value.can_confirm_settlement) return
  const correctionTarget = body.kind === 'VOID' && !data.value.can_correct ? order.value?.id : undefined
  remember({path, correctionTarget, body:JSON.parse(JSON.stringify({...body, factory_id:'huakang-c',request_id:warehouseRequestId(),expected_revision:data.value.revision}))})
  await retry(true)
}
async function retry(firstAttempt = false) {
  const command = pending.value
  if (busy.value || !command || !canRetry.value) return
  const epoch=generation
  busy.value=true; error.value=''; notice.value=''
  try {
    if (command.correctionTarget) {
      const submitted = await fabricApprovalsApi.post('SUBCONTRACT', command.correctionTarget, command.body)
      if (epoch !== generation) return
      remember(); stage.value = undefined; busy.value = false
      await router.push(fabricApprovalLink('mine', submitted.approval_id, true))
      return
    }
    const result = await subcontractApi.save(command.path,command.body)
    if(epoch !== generation) return
    remember(); create.value=false; editor.value=undefined; stage.value=undefined
    if (result.approval?.status === 'PENDING' && result.approval.id) {
      busy.value = false
      await router.push(fabricApprovalLink('mine', result.approval.id, true))
      return
    }
    if (command.path === '/orders' && result.id) selectOrder(result.id)
    else if (result.order_id) selectOrder(result.order_id)
    await load()
    if(epoch !== generation || !data.value) return
    notice.value = result.approval?.status === 'PENDING' ? '损耗结案已提交，待审批，欠料继续保留。'
      : result.status === 'APPROVED' ? '已批准损耗结案。'
      : result.status === 'RETURNED' ? '损耗审批已退回，请从原单重新核对。'
      : command.body.kind === 'DELIVER_AND_RECEIVE' ? '已登记送货，实收数量已入库。'
      : command.body.kind === 'DELIVER' ? '已登记到货，到「加工厂送回」按送货单办理点收。'
      : command.body.kind === 'RECEIVE' ? '已点收入库，可按回仓批次办理领用。'
      : command.path === '/quotes' ? '报价已保存。已开单的价格保持不变。'
      : command.path === '/settlements' ? '已确认加工厂应付，未付款。'
      : command.path.endsWith('/price') ? '已补核加工价。回仓数量不变。'
      : command.path === '/orders' ? '委外单已建立，料号和数量已锁定。请在「按单发料」中选卷。'
      : command.body.kind === 'SEND' ? '已发给加工厂，原料库存已扣减。'
      : command.body.kind === 'ISSUE' ? '已登记部门领用，回仓库存已扣减。'
      : command.body.kind === 'CLOSE' ? '委外单已结单。' : '已保存。'
    await nextTick()
    if (result.approval?.id || (result.status && result.id)) {
      revealRecord((result.approval?.id || result.id)!)
      return
    }
    content.value?.querySelector<HTMLElement>('.sub-success')?.scrollIntoView?.({block:'center',behavior:'instant'})
  } catch(e) {
    if(epoch !== generation) return
    const status=(e as { response?: {status:number} }).response?.status
    error.value=getApiErrorMessage(e)
    if (!firstAttempt && status === 403 && command.path === '/settlements') {
      // The earlier request may have succeeded. Refresh rights without discarding its identity.
      await load()
    } else if (status && ([400, 404, 409, 422].includes(status) || (firstAttempt && [401, 403].includes(status)))) {
      remember()
      await load()
    }
  } finally { if(epoch === generation) busy.value=false }
}
function startStage(kind: Stage, target='') {
  if (locked.value || !data.value?.can_operate) return
  initiator = document.activeElement instanceof HTMLElement ? document.activeElement : null
  touched.value=false
  original.value=target
  stage.value=kind
  error.value=''
  notice.value=''
}
function dismissAction() {
  if (locked.value || (touched.value && !window.confirm('已填写的内容尚未保存，确定关闭吗？'))) return
  stage.value=undefined
  error.value=''
}
function restoreActionFocus(event: Event) {
  event.preventDefault()
  if (initiator?.isConnected) initiator.focus({preventScroll:true})
}
function focusAction(event: Event) {
  const form = actionForm.value?.$el as HTMLFormElement | undefined
  const first = form?.querySelector<HTMLInputElement | HTMLSelectElement>('select:not(:disabled),input:not(:disabled)')
  if (!first) return
  event.preventDefault()
  first.focus({preventScroll:true})
  if (first instanceof HTMLInputElement && first.inputMode === 'decimal') first.select()
}
function editProcessor(p?: Processor) {
  if(locked.value) return
  editor.value=p ? {...p, processes:[...p.processes]} : {id:'',code:'',name:'',phone:'',contact:'',active:true,processes:[],cutoff_day:null}
}
function saveProcessor() {
  if(!editor.value) return
  void submit('/processors', {...editor.value, id:editor.value.id || null})
}
function fullyReceived(outputs: SubOrder['outputs']) {
  return outputs.length > 0 && outputs.every(p => Number(p.outstanding) === 0 && Number(p.uncounted) === 0)
}
function orderCategory(order: SubOrder) {
  if (order.closure) return '已结单'
  return fullyReceived(order.outputs) ? '已收齐' : '进行中'
}
function orderState(outputs: SubOrder['outputs']) {
  return fullyReceived(outputs) ? '已收齐' : outputs.some(p => Number(p.received) > 0) ? '部分回仓' : '待回仓'
}
</script>
<template>
  <section ref="content" class="fabric-subcontract" :aria-label="mode === 'orders' ? '布料仓委外加工' : '加工厂资料'">
    <p v-if="error" class="sub-error" role="alert">{{ error }}</p><p v-if="notice" role="status" class="sub-success">{{ notice }}</p>
    <div v-if="pending && !busy" class="sub-card" role="status">
      上次提交结果待核对。
      <Button v-if="canRetry" variant="outline" @click="retry()">按原请求核对</Button>
      <template v-else-if="data && pending.path === '/settlements'">
        当前无权确认应付，请先与仓库主管或经理核对历史确认记录。
        <Button variant="outline" @click="remember()">已核对，清除本机重试提示</Button>
      </template>
    </div>
    <p v-if="loading && !data" role="status">正在读取布料仓资料…</p>
    <Button v-if="!data && !loading" variant="outline" @click="error=''; load()">重新读取</Button>
    <template v-if="data">
      <template v-if="mode === 'processors'">
        <FabricSubcontractQuotes v-if="quoteOwner" :key="quoteOwner.id" :processor="quoteOwner"
          :data="data" :locked="locked" @save="submit" @cancel="quoteProcessor=''; notice=''"/>
        <template v-else>
        <header class="sub-head"><h2>加工厂资料</h2><Button v-if="data.can_manage && !editor" :disabled="locked" @click="editProcessor()">新增加工厂</Button></header>
        <form v-if="editor" class="sub-card" @submit.prevent="saveProcessor"><fieldset :disabled="locked">
          <header class="sub-head"><h3>{{ editor.id ? '编辑加工厂' : '新增加工厂' }}</h3><Button type="button" variant="ghost" @click="editor=undefined">取消</Button></header>
          <div class="sub-grid"><label>加工厂编号<input v-model.trim="editor.code" :readonly="!!editor.id" maxlength="128" required /></label>
            <label>加工厂名称<input v-model.trim="editor.name" maxlength="128" required /></label><label>联系人<input v-model.trim="editor.contact" maxlength="128" /></label>
            <label>电话<input v-model.trim="editor.phone" maxlength="64" /></label>
            <label>加工厂截账日<select v-model="editor.cutoff_day">
              <option :value="null">自然月末</option>
              <option v-for="day in 31" :key="day" :value="day">每月 {{ day }} 日</option>
            </select></label>
            <label>状态<select v-model="editor.active"><option :value="true">启用</option><option :value="false">停用</option></select></label></div>
          <h3>适用工艺</h3><div class="sub-checks"><label v-for="p in processes" :key="p"><input type="checkbox" v-model="editor.processes" :value="p" />{{ p }}</label></div>
          <footer><Button type="submit" :disabled="!editor.processes.length">保存加工厂</Button></footer>
        </fieldset></form>
        <div v-if="processors.length" class="sub-table"><table><thead><tr><th>编号 / 加工厂</th><th>适用工艺</th><th>联系人 / 电话</th><th>截账日</th><th>状态</th><th>操作</th></tr></thead>
          <tbody><tr v-for="p in processors" :key="p.id"><td><strong>{{ p.name }}</strong><small>{{ p.code }}</small></td><td>{{ p.processes.join('、') }}</td><td>{{ p.contact || '—' }} {{ p.phone }}</td><td>{{ p.cutoff_day ? '每月 '+p.cutoff_day+' 日' : '自然月末' }}</td>
            <td>{{ p.active ? '启用':'停用' }}</td><td><div class="sub-processor-buttons">
              <Button v-if="data.can_manage" variant="ghost" :disabled="locked || !!editor" @click="editProcessor(p)">编辑</Button>
              <Button variant="outline" :disabled="locked || !!editor" @click="quoteProcessor=p.id;notice=''">加工报价表</Button>
            </div></td></tr></tbody></table></div>
        <p v-else class="sub-empty">{{ term ? '没有匹配的加工厂。' : '暂无加工厂资料。' }}</p>
        </template>
      </template>
      <FabricSubcontractOrderForm v-else-if="create" :data="data" :locked="locked" @save="submit" @cancel="close" />
      <template v-else-if="order">
        <header class="sub-head sub-detail-head"><div><small>委外单 · {{ order.closure ? '已结单' : orderState(order.outputs) }}</small><h2>{{ order.process }} · {{ order.processor.name }}</h2><p>{{ order.id }}　交期 {{ order.due_date }}　{{ order.requirements ? '工程单' : '来源' }} {{ order.source_no || '手工开单' }}</p><p v-if="order.fkb_no">FKB 全号 {{ order.fkb_no }}</p><small v-if="order.previous_order_id">前序单 {{ order.previous_order_id }}</small><p v-if="order.closure">结单日期 {{ order.closure.business_date }}　确认人 {{ order.closure.actor }}<template v-if="order.closure.reason">　{{ order.closure.reason }}</template></p></div>
          <div class="sub-print-actions">
            <FabricSubcontractPrint v-if="order.outputs.length" :orders="[order]" :locked="locked" />
            <Button variant="outline" :disabled="locked" @click="selectOrder('')">返回台账</Button>
          </div>
        </header>
        <FabricApprovalBackLink class="sub-detail-return" />
        <FabricSubcontractFlow :order="order" :data="data" :locked="locked"
          :restricted-receipt-ids="restrictedReceiptIds" @start="startStage" />
        <DialogRoot v-if="stage && data.can_operate" :open="true" @update:open="value => { if (!value) dismissAction() }">
          <DialogPortal>
            <DialogOverlay class="warehouse-guide-overlay" />
            <DialogContent class="fabric-receipt-dialog fabric-touch-dialog fabric-entry-receipt sub-entry"
              @interact-outside.prevent @open-auto-focus="focusAction" @close-auto-focus="restoreActionFocus">
              <header class="fabric-intake-header">
                <div><span class="fabric-intake-eyebrow">{{ order.process }} · {{ order.processor.name }}</span>
                  <DialogTitle>{{ actionTitle }}</DialogTitle>
                  <DialogDescription>{{ instructions[stage] || order.id }}</DialogDescription>
                </div>
                <Button type="button" variant="outline" :disabled="locked" @click="dismissAction">关闭</Button>
              </header>
              <div class="fabric-subcontract sub-entry-body" @input="touched = true">
                <FabricSubcontractActionForm ref="actionForm" :key="order.id+stage+original" :data="data" :order="order"
                  :stage="stage" :original="original" :locked="locked" @cancel="dismissAction" @save="submit" />
                <p v-if="error" role="alert" class="sub-error">{{ error }}</p>
                <div v-if="pending && !busy" role="status" class="sub-retry">保存结果待核对，请勿重复登记。
                  <Button v-if="canRetry" variant="outline" @click="retry()">按原请求核对</Button>
                </div>
              </div>
            </DialogContent>
          </DialogPortal>
        </DialogRoot>
        <FabricSubcontractCosts v-if="order.fee_version" :key="order.id" :order="order" :data="data"
          :locked="locked" @save="submit" />
        <FabricSubcontractSettlement v-if="order.fee_version" :key="order.processor.id" :processor="order.processor"
          :revision="data.revision" :can-confirm="data.can_confirm_settlement === true" :locked="locked" @save="submit" />
        <FabricSubcontractIncidents v-if="order.fee_version" :key="order.id" :order="order"
          :writable="data.can_operate" :correctable="data.can_correct" :locked="locked" @save="submit" />
        <FabricSubcontractLossReview v-if="order.loss_approvals?.length" :approvals="order.loss_approvals"
          :can-approve="!!data.can_approve_loss" />
        <details class="sub-trace"><summary>查看整体进度和加工产物</summary>
        <dl class="sub-order-totals" aria-label="委外当前实物进度">
          <div v-for="entry in progressSummary" :key="entry.field"><dt>{{ entry.label }}</dt><dd>{{ totalOutput(entry.field) }}</dd></div>
        </dl>
        <section class="sub-products">
          <h3>加工产物</h3>
          <FabricSubcontractProgress v-for="p in order.outputs" :key="p.id" :order="order" :output="p" :restricted-receipt-ids="restrictedReceiptIds" />
        </section>
        </details>
        <section class="sub-card"><h3>单内流水</h3><p v-if="!order.events.length">尚无收发凭证。</p>
          <ol v-else class="sub-history"><li v-for="e in [...order.events].reverse()" :key="e.id" :data-subcontract-record="e.stock_id || e.id" tabindex="-1"><div><strong>{{ stageLabels[e.kind] }}<template v-if="e.quantity"> · {{ fabricQuantity(e.quantity) }} {{ e.unit }}</template></strong><small>{{ e.business_date }}　{{ e.actor }}　{{ e.voided ? '已更正' : '' }}</small></div>
            <p v-if="e.kind !== 'CLOSE'">{{ e.item_name }}<template v-if="order.outputs.find(p => p.id === e.output_id)?.article_no"> · 货号 {{ order.outputs.find(p => p.id === e.output_id)?.article_no }}</template>　凭证 {{ e.voucher }}　{{ e.recipient }} {{ e.destination }} {{ e.location || e.batch?.location }} {{ e.lot || e.batch?.lot }} {{ e.roll_no || e.batch?.roll_no }}</p>
            <small v-if="e.kind === 'RAW_RETURN' || e.kind === 'CUTOVER_RAW_RETURN'">原料实发凭证 {{ order.events.find(r=>r.id===e.target_id)?.voucher }}<template v-if="e.legacy"> · 历史退料</template></small>
            <small v-if="e.kind !== 'VOID' && e.kind !== 'CLOSE' && e.reason">原因 {{ e.reason }}</small>
            <small v-if="e.allocation_basis === 'SAME_MATERIAL_WEIGHTED'">成本分摊：本单同料加权</small>
            <small v-if="e.packaging?.length">包装 {{ e.packaging.map(part => part.count + part.kind + ' × ' + part.quantity_per_package + '码').join('、') }}</small>
            <div v-if="e.stock_id" class="sub-history-links">
              <RouterLink v-if="e.cutover" :to="{ path: route.path, query: { factory: 'huakang-c', view: 'cutover', cutover_batch: e.cutover.import_id } }">查看切账批次</RouterLink>
              <RouterLink v-else :to="fabricRecord(e.stock_id)">查看库存凭证</RouterLink>
              <RouterLink v-if="e.kind === 'RECEIVE' || e.kind === 'RAW_RETURN' || e.kind === 'CUTOVER_RAW_RETURN'" :to="fabricRollStock(e.stock_id)">查看主库存批次</RouterLink>
              <RouterLink v-if="e.kind === 'REWORK' && e.batch" :to="fabricRollStock(e.batch.id)">查看原回仓批次</RouterLink>
            </div>
            <small v-if="e.rework_id"><RouterLink :to="subcontractOrderLink(order.id, order.events.find(row => row.id === e.rework_id)?.stock_id || e.rework_id)">原退修凭证 {{ order.events.find(row => row.id === e.rework_id)?.voucher }}</RouterLink></small>
            <details v-if="e.attribution" class="sub-history-sources">
              <summary>{{ e.kind === 'REWORK' ? '随原卷退修的归属' : '原料与客户分摊' }}</summary>
              <p v-for="share in e.attribution.shares" :key="share.customer_name">{{ fabricCustomerLabel(share.customer_name) }} · {{ fabricQuantity(share.quantity) }} {{ e.unit }}
                <span v-for="(amount, currency) in share.amounts" :key="currency"> · {{ currency }} {{ Number(amount).toLocaleString('zh-CN', {minimumFractionDigits:2,maximumFractionDigits:2}) }}</span></p>
              <p v-for="part in e.allocations" :key="part.send_id"><RouterLink :to="fabricRollStock(part.batch_id)">{{ part.item_code }} · 原批次</RouterLink>
                · 投入 {{ fabricQuantity(part.quantity) }} {{ part.unit }} · 分摊成品 {{ fabricQuantity(part.output_quantity) }} {{ e.unit }}</p>
              <RouterLink v-for="id in e.attribution.sources" :key="id" :to="fabricRecord(id)">查看原实发 {{ id }}</RouterLink>
            </details>
            <small v-if="e.kind==='VOID'">原凭证 {{ order.events.find(r=>r.id===e.target_id)?.voucher }} · {{ e.reason }}</small>
            <template v-if="e.kind === 'CLOSE'">
              <small v-for="line in e.shortfalls" :key="line.output_id">{{ line.item_name }} · 结单少回 {{ fabricQuantity(line.quantity) }} {{ line.unit }}</small>
              <small v-if="e.reason">{{ e.reason }}</small>
              <div v-if="e.approved_by" class="sub-history-links">
                <RouterLink :to="fabricRecord(e.id)">查看损耗出库</RouterLink>
                <RouterLink v-if="e.approval_id && e.approval_id !== 'DIRECT'" :to="fabricApprovalLink('audit', e.approval_id)">查看结案审批</RouterLink>
              </div>
            </template>
            <Button v-if="data.can_operate && !e.voided && !e.cutover && !['SELECT','VOID','SOURCE'].includes(e.kind) && (!order.closure || e.kind === 'CLOSE' || e.kind === 'ISSUE')" variant="outline" :disabled="locked" @click="startStage('VOID', e.id)">{{ data.can_correct ? (e.kind === 'CLOSE' ? '更正结单' : '更正') : '申请更正' }}</Button></li></ol>
        </section>
        <section v-if="order.other_movements.length" class="sub-card"><h3>回仓批次的其他库存流水</h3>
          <ol class="sub-history"><li v-for="m in [...order.other_movements].reverse()" :key="m.id" :data-subcontract-record="m.id" tabindex="-1"><strong>{{ movementLabels[m.kind] }} · {{ fabricQuantity(m.quantity) }} {{ m.unit }}</strong>
            <small>{{ m.business_date }}　{{ m.actor }}　{{ m.reversed ? '已冲销' : '' }}</small><p>{{ m.item_name }}　{{ m.voucher }}　{{ m.recipient }} {{ m.destination }}</p><RouterLink :to="fabricRecord(m.id)">查看库存凭证</RouterLink></li></ol>
        </section>
      </template>
      <template v-else>
        <header class="sub-head sub-orders-head">
          <div class="sub-orders-title"><h2>委外加工</h2><p>{{ openOnly ? '未结案委外单' : '布料仓委外单' }}</p></div>
          <Button v-if="openOnly" as-child variant="outline" size="sm">
            <RouterLink :to="{ path: route.path, query: { ...route.query, subcontract_scope: undefined } }">查看全部委外单</RouterLink>
          </Button>
        </header>
        <div class="sub-order-toolbar">
          <div v-if="!openOnly" class="sub-filters" role="group" aria-label="委外单状态">
            <button v-for="filter in filters" :key="filter" type="button" :aria-controls="resultsId"
              :aria-pressed="activeFilter === filter" @click="activeFilter = filter">
              {{ filter }}<span>{{ orderGroups[filter].length }}</span>
            </button>
          </div>
          <div class="sub-print-actions">
            <FabricSubcontractReport :processors="data.processors" />
            <Button v-if="printOrders.length" variant="ghost" size="sm" @click="printIds=[]">清空选择</Button>
            <FabricSubcontractPrint v-if="data.orders.length" :orders="printOrders" :locked="locked" batch />
            <Button v-if="data.can_operate" class="sub-create-order" :disabled="locked" @click="create=true; notice=''">新建委外单</Button>
          </div>
        </div>
        <div :id="resultsId">
          <ul v-if="visibleOrders.length" class="sub-orders">
            <li v-for="o in visibleOrders" :key="o.id" :data-order-id="o.id">
              <article class="sub-order-group">
                <header class="sub-order-group-head">
                  <div class="sub-order-meta">
                    <label v-if="o.outputs.length" class="sub-print-select">
                      <input type="checkbox" v-model="printIds" :value="o.id" :aria-label="'选择打印委外单 '+o.id" />
                      <strong>{{ o.process }} · {{ o.processor.name }}</strong>
                    </label>
                    <strong v-else>{{ o.process }} · {{ o.processor.name }}</strong>
                    <small>{{ o.id }}</small>
                    <small>交期 {{ o.due_date }}</small>
                    <small v-if="o.customer_name">客户 {{ o.customer_name }}</small>
                    <span v-if="orderCategory(o) !== '进行中'" class="sub-finished-label">{{ o.closure ? '已结单' : openOnly ? '已收齐 · 待结案' : '已收齐' }}</span>
                  </div>
                  <Button variant="outline" size="sm" :disabled="locked" @click="selectOrder(o.id);notice=''">查看委外单</Button>
                </header>
                <FabricSubcontractProgress v-for="line in o.outputs" :key="line.id" :order="o" :output="line" :restricted-receipt-ids="restrictedReceiptIds" />
                <p v-if="!o.outputs.length" class="sub-order-no-outputs">尚未登记加工产物。</p>
              </article>
            </li>
          </ul>
          <p v-else class="sub-empty" role="status">{{ emptyMessage }}</p>
        </div>
      </template>
    </template>
  </section>
</template>
