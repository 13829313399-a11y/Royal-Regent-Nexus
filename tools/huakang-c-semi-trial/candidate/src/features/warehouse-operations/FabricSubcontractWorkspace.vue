<script setup lang="ts">
import { fabricQuantity } from './fabricDisplay'
import { computed, inject, nextTick, onBeforeUnmount, ref, useId, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Button } from '@/components/ui/button'
import { useAuthStore } from '@/stores/auth'
import { getApiErrorMessage } from '@/lib/http'
import { actionLabels, processes, stageLabels, subcontractApi, type Processor, type Stage, type SubOrder, type SubWorkspace } from '@/api/fabricSubcontract'
import { warehouseOperationsApi, type WarehouseBatch } from '@/api/warehouseOperations'
import { inventorySearchKey } from './inventorySearch'
import { purchaseSearchKey } from './purchaseSearch'
import { warehouseRequestId } from './requestIdentity'
import { remaining, sendableSubcontractInputs } from './operations'
import FabricSubcontractOrderForm from './FabricSubcontractOrderForm.vue'
import FabricSubcontractActionForm from './FabricSubcontractActionForm.vue'
import FabricSubcontractProgress from './FabricSubcontractProgress.vue'
import './fabric-subcontract.css'

const props = defineProps<{ mode: 'orders' | 'processors' }>()
const auth = useAuthStore()
const route = useRoute()
const router = useRouter()
const search = inject(inventorySearchKey, undefined), masterSearch = inject(purchaseSearchKey, undefined)
const data = ref<SubWorkspace>(), selected = ref(''), create = ref(false), editor = ref<Processor>(), stage = ref<Stage>(), original = ref('')
const busy = ref(false), loading = ref(false), error = ref(''), notice = ref('')
const actionBar = ref<HTMLElement>()
const actionForm = ref<InstanceType<typeof FabricSubcontractActionForm>>()
const restrictedReceiptIds = ref<ReadonlySet<string>>()
const order = computed(() => {
  if (selected.value) return data.value?.orders.find(o => o.id === selected.value)
  const stockId = route.query.raw_return_from
  if (props.mode === 'orders' && typeof stockId === 'string') {
    return data.value?.orders.find(o => o.events.some(event => event.kind === 'SEND' && event.stock_id === stockId))
  }
})
const term = computed(() => (props.mode === 'orders' ? search : masterSearch)?.search.value.trim().toLowerCase() || '')
const matchingOrders = computed(() => (data.value?.orders ?? []).filter(o => [o.id,o.processor.name,o.process,o.source_no,
  ...o.outputs.map(p => p.item_code+' '+p.item_name)].join(' ').toLowerCase().includes(term.value)))
const showFinished = ref(false)
const finishedToggle = ref<InstanceType<typeof Button>>()
const resultsId = useId()
const finishedCount = computed(() => matchingOrders.value.filter(isFinished).length)
const hiddenCount = computed(() => showFinished.value ? 0 : finishedCount.value)
const visibleOrders = computed(() => showFinished.value ? matchingOrders.value : matchingOrders.value.filter(o => !isFinished(o)))
const processors = computed(() => (data.value?.processors ?? []).filter(p => [p.code,p.name,...p.processes].join(' ').toLowerCase().includes(term.value)))
const moreOpen = ref(false)
const sendableInputs = computed(() => sendableSubcontractInputs(order.value?.inputs ?? [], data.value?.stock ?? []))
const hasNewInput = computed(() => data.value?.stock.some(batch => !order.value?.inputs.some(input => input.id === batch.id)))
const dailyActions = computed<Stage[]>(() => {
  const current = order.value
  if (!current) return []
  if (current.closure) return current.batches.length ? ['ISSUE'] : []
  const actions: Stage[] = []
  if (current.outputs.some(line => Number(line.uncounted) > 0)) actions.push('RECEIVE')
  if (sendableInputs.value.length) actions.push('SEND')
  else if (hasNewInput.value && ((!current.inputs.length && current.outputs.every(line => Number(line.delivered) === 0))
    || current.inputs.some(line => Number(remaining(line.planned, line.net_sent ?? line.sent)) > 0))) actions.push('SELECT')
  if (current.batches.some(batch => Number(batch.available) > 0)) actions.push('ISSUE')
  if (current.outputs.some(line => Number(line.undelivered) > 0)) actions.push('DELIVER')
  return actions
})
const otherActions = computed<Stage[]>(() => {
  const current = order.value
  if (!current) return []
  if (current.closure) return current.source_no ? [] : ['SOURCE']
  const actions: Stage[] = []
  if (!dailyActions.value.includes('SELECT') && hasNewInput.value) actions.push('SELECT')
  if (current.inputs.length) actions.push('ADD_INPUT')
  if (current.events.some(event => event.kind === 'SEND' && !event.voided && Number(event.returnable) > 0)) actions.push('RAW_RETURN')
  if (current.rework_batches?.some(batch => Number(batch.rework_limit) > 0)) actions.push('REWORK')
  if (current.events.some(event => event.kind === 'SEND' && !event.voided && Number(event.remaining) > 0)) actions.push('SIGN')
  if (!current.source_no) actions.push('SOURCE')
  return actions
})
const movementLabels = { ISSUE:'出库领用', TRANSFER:'调仓', RETURN:'退料', CORRECTION:'冲销' }
type Pending = { path: string; body: Record<string,unknown> }
const pending = ref<Pending>()
const canRetry = computed(() => pending.value?.path === '/processors' ? data.value?.can_manage
  : pending.value?.body.kind === 'VOID' ? data.value?.can_correct : data.value?.can_operate)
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
function close() { selected.value=''; create.value=false; editor.value=undefined; stage.value=undefined; original.value=''; moreOpen.value=false }
function selectOrder(id: string) {
  close()
  selected.value = id
  if (route.query.subcontract_id !== (id || undefined) || route.query.raw_return_from) {
    void router.replace({ path:route.path, query:{...route.query, subcontract_id:id || undefined, raw_return_from:undefined} })
  }
}
watch(() => route.query.subcontract_id, id => {
  if (props.mode === 'orders' && selected.value !== (id || '')) {
    close()
    selected.value = typeof id === 'string' ? id : ''
  }
})
watch([() => props.mode, () => auth.currentUser?.id, () => auth.authorizationVersion], () => {
  showFinished.value = false
  generation++; close(); if(props.mode === 'orders' && typeof route.query.subcontract_id === 'string') selected.value=route.query.subcontract_id; data.value=undefined; busy.value=false; notice.value=''; error.value=''; pending.value=undefined
  try { const saved = sessionStorage.getItem(storageKey()); if(saved) pending.value=JSON.parse(saved) } catch { /* storage may be disabled */ }
  void load()
}, {immediate:true, flush:'sync'})
watch([order, () => route.query.raw_return_from], async ([current, stockId]) => {
  if (!current || typeof stockId !== 'string' || !data.value?.can_operate || locked.value) return
  const event = current.events.find(row => row.kind === 'SEND' && row.stock_id === stockId)
  if (current.closure || !event || event.voided || !(Number(event.returnable) > 0)) {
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
onBeforeUnmount(() => { generation++; loadId++ })
function remember(value?: Pending) {
  pending.value=value
  try { if(value) sessionStorage.setItem(storageKey(),JSON.stringify(value)); else sessionStorage.removeItem(storageKey()) } catch { /* keep the request in memory */ }
}
async function submit(path: string, body: Record<string,unknown>) {
  if (!data.value || locked.value) return
  remember({path, body:JSON.parse(JSON.stringify({...body, factory_id:'huakang-c',request_id:warehouseRequestId(),expected_revision:data.value.revision}))})
  await retry()
}
async function retry() {
  const command = pending.value
  if (busy.value || !command || !canRetry.value) return
  const epoch=generation
  busy.value=true; error.value=''; notice.value=''
  try {
    const result = await subcontractApi.save(command.path,command.body)
    if(epoch !== generation) return
    remember(); create.value=false; editor.value=undefined; stage.value=undefined
    if (command.path === '/orders' && result.id) selectOrder(result.id)
    else if (result.order_id) selectOrder(result.order_id)
    await load()
    if(epoch !== generation || !data.value) return
    notice.value = command.body.kind === 'DELIVER_AND_RECEIVE' ? '已登记送货，实收数量已入库。'
      : command.body.kind === 'DELIVER' ? '已登记到货，可在「点收已到货」办理入库。'
      : command.body.kind === 'CLOSE' ? '委外单已结单。' : '已保存。'
    await nextTick()
    const bar = actionBar.value
    if (bar && (bar.getBoundingClientRect().top < 130 || bar.getBoundingClientRect().bottom > window.innerHeight)) {
      bar.scrollIntoView?.({ block:'center', behavior:'instant' })
    }
  } catch(e) {
    if(epoch !== generation) return
    const status=(e as { response?: {status:number} }).response?.status
    error.value=getApiErrorMessage(e)
    if(status && [400,401,403,404,409,422].includes(status)) { remember(); await load() }
  } finally { if(epoch === generation) busy.value=false }
}
function startStage(kind: Stage, target='') { original.value=target; stage.value=kind; error.value=''; notice.value='' }
function editProcessor(p?: Processor) {
  if(locked.value) return
  editor.value=p ? {...p, processes:[...p.processes]} : {id:'',code:'',name:'',phone:'',contact:'',active:true,processes:[]}
}
function saveProcessor() {
  if(!editor.value) return
  void submit('/processors', {...editor.value, id:editor.value.id || null})
}
function fullyReceived(outputs: SubOrder['outputs']) {
  return outputs.length > 0 && outputs.every(p => Number(p.outstanding) === 0 && Number(p.uncounted) === 0)
}
function isFinished(order: SubOrder) {
  return Boolean(order.closure) || fullyReceived(order.outputs)
}
function orderState(outputs: SubOrder['outputs']) {
  return fullyReceived(outputs) ? '已收齐' : outputs.some(p => Number(p.received) > 0) ? '部分回仓' : '待回仓'
}
async function revealFinished() {
  showFinished.value = true
  await nextTick()
  const toggle = finishedToggle.value?.$el as HTMLButtonElement | undefined
  toggle?.focus()
}
</script>
<template>
  <section class="fabric-subcontract" :aria-label="mode === 'orders' ? '布料仓委外加工' : '加工厂资料'">
    <p v-if="error" class="sub-error" role="alert">{{ error }}</p><p v-if="notice" role="status" class="sub-success">{{ notice }}</p>
    <div v-if="pending && !busy" class="sub-card" role="status">上次提交结果待核对。<Button v-if="canRetry" variant="outline" @click="retry">按原请求核对</Button></div>
    <p v-if="loading && !data" role="status">正在读取布料仓资料…</p>
    <Button v-if="!data && !loading" variant="outline" @click="error=''; load()">重新读取</Button>
    <template v-if="data">
      <template v-if="mode === 'processors'">
        <header class="sub-head"><h2>加工厂资料</h2><Button v-if="data.can_manage && !editor" :disabled="locked" @click="editProcessor()">新增加工厂</Button></header>
        <form v-if="editor" class="sub-card" @submit.prevent="saveProcessor"><fieldset :disabled="locked">
          <header class="sub-head"><h3>{{ editor.id ? '编辑加工厂' : '新增加工厂' }}</h3><Button type="button" variant="ghost" @click="editor=undefined">取消</Button></header>
          <div class="sub-grid"><label>加工厂编号<input v-model.trim="editor.code" :readonly="!!editor.id" maxlength="128" required /></label>
            <label>加工厂名称<input v-model.trim="editor.name" maxlength="128" required /></label><label>联系人<input v-model.trim="editor.contact" maxlength="128" /></label>
            <label>电话<input v-model.trim="editor.phone" maxlength="64" /></label>
            <label>状态<select v-model="editor.active"><option :value="true">启用</option><option :value="false">停用</option></select></label></div>
          <h3>适用工艺</h3><div class="sub-checks"><label v-for="p in processes" :key="p"><input type="checkbox" v-model="editor.processes" :value="p" />{{ p }}</label></div>
          <footer><Button type="submit" :disabled="!editor.processes.length">保存加工厂</Button></footer>
        </fieldset></form>
        <div v-if="processors.length" class="sub-table"><table><thead><tr><th>编号 / 加工厂</th><th>适用工艺</th><th>联系人 / 电话</th><th>状态</th><th v-if="data.can_manage">操作</th></tr></thead>
          <tbody><tr v-for="p in processors" :key="p.id"><td><strong>{{ p.name }}</strong><small>{{ p.code }}</small></td><td>{{ p.processes.join('、') }}</td><td>{{ p.contact || '—' }} {{ p.phone }}</td><td>{{ p.active ? '启用':'停用' }}</td><td v-if="data.can_manage"><Button variant="outline" :disabled="locked" @click="editProcessor(p)">编辑</Button></td></tr></tbody></table></div>
        <p v-else class="sub-empty">{{ term ? '没有匹配的加工厂。' : '暂无加工厂资料。' }}</p>
      </template>
      <FabricSubcontractOrderForm v-else-if="create" :data="data" :locked="locked" @save="submit" @cancel="close" />
      <template v-else-if="order">
        <header class="sub-head"><div><small>委外单 · {{ order.closure ? '已结单' : orderState(order.outputs) }}</small><h2>{{ order.process }} · {{ order.processor.name }}</h2><p>{{ order.id }}　交期 {{ order.due_date }}　来源 {{ order.source_no || '手工开单' }}</p><small v-if="order.previous_order_id">前序单 {{ order.previous_order_id }}</small><p v-if="order.closure">结单日期 {{ order.closure.business_date }}　确认人 {{ order.closure.actor }}<template v-if="order.closure.reason">　{{ order.closure.reason }}</template></p></div><Button variant="outline" :disabled="locked" @click="selectOrder('')">返回台账</Button></header>
        <section class="sub-products">
          <h3>加工产物</h3>
          <FabricSubcontractProgress v-for="p in order.outputs" :key="p.id" :order="order" :output="p" :restricted-receipt-ids="restrictedReceiptIds" />
        </section>
        <div v-if="data.can_operate" ref="actionBar" class="sub-actions" role="group" aria-label="单内操作">
          <Button v-for="(action, index) in dailyActions" :key="action" :variant="index === 0 ? 'default' : 'outline'" :disabled="locked" @click="startStage(action)">{{ actionLabels[action] }}</Button>
          <Button v-if="!order.closure" variant="outline" :disabled="locked" @click="startStage('CLOSE')">手动结单</Button>
          <Button v-if="otherActions.length" variant="ghost" :aria-expanded="moreOpen" :disabled="locked" @click="moreOpen = !moreOpen">其他操作</Button>
          <div v-if="moreOpen && otherActions.length" class="sub-extra-actions">
            <Button v-for="action in otherActions" :key="action" variant="outline" :disabled="locked" @click="startStage(action)">{{ actionLabels[action] }}</Button>
          </div>
        </div>
        <FabricSubcontractActionForm v-if="stage && (stage === 'VOID' ? data.can_correct : data.can_operate)" ref="actionForm" :key="order.id+stage+original" :data="data" :order="order" :stage="stage" :original="original" :locked="locked" @cancel="stage=undefined" @save="submit" />
        <section class="sub-card"><h3>投入原料</h3><p v-if="!order.inputs.length">尚未选入本仓原料。</p><ul v-else><li v-for="b in order.inputs" :key="b.id">{{ b.item_code }} · {{ b.item_name }} · {{ b.location }} {{ b.lot }} {{ b.roll_no }}　计划 {{ fabricQuantity(b.planned) }} {{ b.unit }}，已发 {{ fabricQuantity(b.sent) }} {{ b.unit }}<template v-if="Number(b.returned) > 0">，已退 {{ fabricQuantity(b.returned) }} {{ b.unit }}，净发 {{ fabricQuantity(b.net_sent) }} {{ b.unit }}</template><template v-if="!order.closure && Number(remaining(b.planned, b.net_sent ?? b.sent)) > 0">，当前可发 {{ sendableInputs.find(line => line.batch.id === b.id)?.max ?? '0' }} {{ b.unit }}</template></li></ul></section>
        <section class="sub-card"><h3>单内流水</h3><p v-if="!order.events.length">尚无收发凭证。</p>
          <ol v-else class="sub-history"><li v-for="e in [...order.events].reverse()" :key="e.id"><div><strong>{{ stageLabels[e.kind] }}<template v-if="e.quantity"> · {{ fabricQuantity(e.quantity) }} {{ e.unit }}</template></strong><small>{{ e.business_date }}　{{ e.actor }}　{{ e.voided ? '已更正' : '' }}</small></div>
            <p v-if="e.kind !== 'CLOSE'">{{ e.item_name }}　凭证 {{ e.voucher }}　{{ e.recipient }} {{ e.destination }} {{ e.location || e.batch?.location }} {{ e.lot || e.batch?.lot }} {{ e.roll_no || e.batch?.roll_no }}</p>
            <small v-if="e.kind === 'RAW_RETURN'">原料实发凭证 {{ order.events.find(r=>r.id===e.target_id)?.voucher }}<template v-if="e.legacy"> · 历史退料</template></small>
            <small v-if="e.kind !== 'VOID' && e.kind !== 'CLOSE' && e.reason">原因 {{ e.reason }}</small>
            <small v-if="e.stock_id">库存凭证 {{ e.stock_id }}</small><small v-if="e.kind==='VOID'">原凭证 {{ order.events.find(r=>r.id===e.target_id)?.voucher }} · {{ e.reason }}</small>
            <template v-if="e.kind === 'CLOSE'"><small v-for="line in e.shortfalls" :key="line.output_id">{{ line.item_name }} · 结单少回 {{ fabricQuantity(line.quantity) }} {{ line.unit }}</small><small v-if="e.reason">{{ e.reason }}</small></template>
            <Button v-if="data.can_correct && !e.voided && !['SELECT','VOID','SOURCE'].includes(e.kind) && (!order.closure || e.kind === 'CLOSE' || e.kind === 'ISSUE')" variant="outline" :disabled="locked" @click="startStage('VOID', e.id)">{{ e.kind === 'CLOSE' ? '更正结单' : '更正' }}</Button></li></ol>
        </section>
        <section v-if="order.other_movements.length" class="sub-card"><h3>回仓批次的其他库存流水</h3>
          <ol class="sub-history"><li v-for="m in [...order.other_movements].reverse()" :key="m.id"><strong>{{ movementLabels[m.kind] }} · {{ fabricQuantity(m.quantity) }} {{ m.unit }}</strong>
            <small>{{ m.business_date }}　{{ m.actor }}　{{ m.reversed ? '已冲销' : '' }}</small><p>{{ m.item_name }}　{{ m.voucher }}　{{ m.recipient }} {{ m.destination }}</p><small>库存凭证 {{ m.id }}</small></li></ol>
        </section>
      </template>
      <template v-else>
        <header class="sub-head sub-orders-head">
          <div class="sub-orders-title"><h2>委外加工</h2><p>布料仓委外单</p></div>
          <Button ref="finishedToggle" class="sub-finished-toggle" type="button" variant="outline" size="sm"
            :aria-expanded="showFinished" :aria-controls="resultsId" @click="showFinished = !showFinished">
            {{ showFinished ? '收起' : '显示' }}已收齐 / 已结单（{{ finishedCount }}）
          </Button>
          <Button v-if="data.can_operate" class="sub-create-order" :disabled="locked" @click="create=true; notice=''">新建委外单</Button>
        </header>
        <div :id="resultsId">
          <div v-if="hiddenCount && (term || !visibleOrders.length)" class="sub-hidden-notice" :class="{ 'sub-empty': !visibleOrders.length }">
            <div role="status">
              <p v-if="!visibleOrders.length" class="sub-hidden-title">{{ term ? '没有匹配的进行中委外单。' : '当前无进行中委外单。' }}</p>
              <p>另有 {{ hiddenCount }} 张{{ term ? '匹配的' : '' }}已收齐 / 已结单委外单已隐藏。</p>
            </div>
            <Button type="button" variant="outline" size="sm" @click="revealFinished">展开查看</Button>
          </div>
          <ul v-if="visibleOrders.length" class="sub-orders">
            <li v-for="o in visibleOrders" :key="o.id" :data-order-id="o.id">
              <article class="sub-order-group">
                <header class="sub-order-group-head">
                  <div class="sub-order-meta">
                    <strong>{{ o.process }} · {{ o.processor.name }}</strong>
                    <small>{{ o.id }}</small>
                    <small>交期 {{ o.due_date }}</small>
                    <small v-if="o.customer_name">客户 {{ o.customer_name }}</small>
                    <span v-if="isFinished(o)" class="sub-finished-label">{{ o.closure ? '已结单' : '已收齐' }}</span>
                  </div>
                  <Button variant="outline" size="sm" :disabled="locked" @click="selectOrder(o.id);notice=''">查看委外单</Button>
                </header>
                <FabricSubcontractProgress v-for="line in o.outputs" :key="line.id" :order="o" :output="line" :restricted-receipt-ids="restrictedReceiptIds" />
                <p v-if="!o.outputs.length" class="sub-order-no-outputs">尚未登记加工产物。</p>
              </article>
            </li>
          </ul>
          <p v-else-if="!hiddenCount" class="sub-empty">{{ term ? '没有匹配的委外单。' : '暂无委外单。' }}</p>
        </div>
      </template>
    </template>
  </section>
</template>
