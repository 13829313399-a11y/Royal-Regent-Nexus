<script setup lang="ts">
import { vFabricStickyTable } from './fabricStickyTable'
import { fabricCustomerLabel, fabricQuantity } from './fabricDisplay'
import FabricClearFilters from './FabricClearFilters.vue'
import { computed, inject, nextTick, onBeforeUnmount, ref, useId, watch } from 'vue'
import { parseDate } from '@internationalized/date'
import type { DateRange } from 'reka-ui'
import DateRangeFilter from '@/components/DateRangeFilter.vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import { fabricApprovalsApi } from '@/api/fabricApprovals'

import FabricApprovalBackLink from './FabricApprovalBackLink.vue'
import { isAxiosError } from 'axios'
import { Download, Upload, ClipboardCheck, Plus, RefreshCw } from '@lucide/vue'
import { fabricInventorySetupApi as api, type OpeningPreview, type OpeningRecord, type CountDocument, type CountAction, type SetupWorkspace } from '@/api/fabricInventorySetup'
import { warehouseOperationsApi, type WarehouseOperationsWorkspace } from '@/api/warehouseOperations'
import { useAuthStore } from '@/stores/auth'
import { getApiErrorMessage } from '@/lib/http'
import { warehouseRequestId } from './requestIdentity'
import { inventorySearchKey, exceptionSearchKey } from './inventorySearch'
import { remaining } from './operations'
import { receiptQuantity } from './receiptQuantities'
import { matchesBatch, matchesCount, matchesOpening } from './warehouseSearch'
import LegacyStockPreviewDialog from './LegacyStockPreviewDialog.vue'

import { useReasonNames } from './fabricCatalog'
const reasonListId = useId()
const props = defineProps<{ mode: 'opening' | 'stocktake'; traceOnly?: boolean; reviewsOnly?: boolean }>()
const { names: countReasons } = useReasonNames(() => props.mode === 'stocktake' ? 'count' : '')
const auth = useAuthStore(), route = useRoute(), router = useRouter()
const legacyPreviewOpen = ref(false), creatingCount = ref(false)
const setupHeading = ref<HTMLElement>()
watch([() => props.mode, () => auth.currentUser?.id, () => auth.authorizationVersion], () => { legacyPreviewOpen.value = false; creatingCount.value = false })
const header = inject(props.reviewsOnly ? exceptionSearchKey : inventorySearchKey, undefined)
const query = computed(() => header?.search.value.trim().toLocaleLowerCase() ?? '')
const data = ref<SetupWorkspace>(), stock = ref<WarehouseOperationsWorkspace>()
const loading = ref(false), busy = ref(false), error = ref(''), success = ref(''), frozen = ref(false)
const today = () => new Intl.DateTimeFormat('sv-SE', {timeZone:'Asia/Shanghai'}).format(new Date())
const cutoff = ref(today()), sourceNo = ref(''), file = ref<File>(), preview = ref<OpeningPreview>(), acknowledged = ref(false)
const openedImport = ref<OpeningRecord>(), doc = ref<CountDocument>(), initialDoc = ref(''), remoteDoc = ref<CountDocument>()
const countDate = ref(today()), postingConfirmed = ref(false), actionReason = ref(''), createReason = ref('日常库存盘点')
const warehouse = ref(''), location = ref(''), showZero = ref(false), selected = ref<string[]>([]), page = ref(0), historyStatus = ref('')
const historyFrom = ref(''), historyTo = ref('')
function clearStocktakeFilters() {
  warehouse.value = ''
  location.value = ''
  showZero.value = false
  showSelected.value = false
  if (header) header.search.value = ''
}
function clearHistoryFilters() {
  historyStatus.value = ''
  historyFrom.value = ''
  historyTo.value = ''
  if (header) header.search.value = ''
}
const historyDates = computed<DateRange>({
  get: () => ({ start: historyFrom.value ? parseDate(historyFrom.value) : undefined, end: historyTo.value ? parseDate(historyTo.value) : undefined }),
  set: value => { historyFrom.value = value.start?.toString() ?? ''; historyTo.value = value.end?.toString() ?? '' },
})
let generation = 0
let retry: (() => Promise<void>) | undefined
const canOperate = computed(() => !!data.value?.permissions.operate)
const canPost = computed(() => !!data.value?.permissions.correct)
const handoverTo = ref(''), conclusion = ref(''), showSelected = ref(false)
const locked = computed(() => busy.value || frozen.value || loading.value || !!remoteDoc.value)
const owns = (record: CountDocument) => (record.owner_id ?? record.created_by) === auth.currentUser?.id
const needsReview = (record: CountDocument) => record.status === 'POSTED' && record.assessment?.has_difference && !record.review
const editable = computed(() => !!doc.value && owns(doc.value) && doc.value.status === 'DRAFT' && canOperate.value && !busy.value && !frozen.value && !loading.value && !remoteDoc.value)
const countFieldId = useId()
const countSection = ref<HTMLElement>()
const countLines = computed(() => (doc.value?.lines ?? []).map(line => {
  const raw = line.actual.trim()
  const ungrouped = /^\d{1,3}(,\d{3})+(\.\d+)?$/.test(raw) ? raw.replaceAll(',', '') : raw
  const normalized = ungrouped.replace(/^[+-]/, '').replace(/^0+(?=\d)/, '')
  const quantity = receiptQuantity(normalized)
  const valid = quantity !== undefined && (!ungrouped.startsWith('-') || quantity === 0n)
  const difference = valid ? remaining(normalized, line.snapshot.quantity) : undefined
  return { ...line, raw, difference, reasonMissing: difference !== undefined && Number(difference) !== 0 && !line.reason.trim() }
}))
const uncheckedCount = computed(() => countLines.value.filter(line => line.difference === undefined).length)
const missingReasonCount = computed(() => countLines.value.filter(line => line.reasonMissing).length)
const canConfirmCount = computed(() => editable.value && !!doc.value && !!countDate.value && !doc.value.stale && !uncheckedCount.value && !missingReasonCount.value && canOperate.value && !busy.value && !frozen.value && !loading.value && !remoteDoc.value)
const dirty = computed(() => !!doc.value && doc.value.status === 'DRAFT' && JSON.stringify(doc.value.lines) !== initialDoc.value)
const warehouses = computed(() => [...new Set(stock.value?.locations?.map(row=>row.warehouse) ?? [])])
const locations = computed(() => stock.value?.locations?.filter(row=>!warehouse.value || row.warehouse===warehouse.value) ?? [])
const selectedRows = computed(() => (stock.value?.stock ?? []).filter(row => selected.value.includes(row.id)))
const available = computed(() => showSelected.value ? selectedRows.value : (stock.value?.stock ?? []).filter(row=>row.location_verified && (showZero.value || Number(row.quantity)>0) && (!warehouse.value || row.warehouse_name===warehouse.value) && (!location.value || row.location_id===location.value) && matchesBatch(row, query.value)))
const visible = computed(() => available.value.slice(page.value*50,page.value*50+50))
const allVisible = computed(() => !!visible.value.length && visible.value.every(row=>selected.value.includes(row.id)))
const history = computed(() => (data.value?.counts ?? []).filter(row => {
  if (props.reviewsOnly && (!row.assessment?.has_difference || row.status !== 'POSTED')) return false
  const status = historyStatus.value
  if (status === 'REVIEW' ? !needsReview(row) : status === 'DONE' ? !row.review : status && row.status !== status) return false
  return (!historyFrom.value || row.business_date >= historyFrom.value)
    && (!historyTo.value || row.business_date <= historyTo.value) && matchesCount(row, query.value)
}))
const imports = computed(() => (data.value?.openings ?? []).filter(row => props.traceOnly ? row.id === route.query.opening : matchesOpening(row, query.value)))
const stateNames = {PENDING:'待审批',DRAFT:'待盘点',POSTED:'已入账',CANCELLED:'已取消'}
const actionNames: Record<string,string> = {CREATE:'生成盘点单',SAVE:'保存实盘',REFRESH:'更新变动批次',HANDOVER:'负责人变更',REVIEW:'复核盘差',SUBMIT:'提交审批',APPROVED:'批准',INVALIDATED:'需重新核对',RETURNED:'退回重盘',POST:'确认入账',CANCEL:'取消盘点'}
function accept(result:CountDocument) { doc.value=JSON.parse(JSON.stringify(result)); remoteDoc.value=undefined; initialDoc.value=JSON.stringify(result.lines); postingConfirmed.value=false; actionReason.value=''; handoverTo.value=''; conclusion.value=''; countDate.value=result.submitted_date || today() }
function openLatest() {
  if (!remoteDoc.value || busy.value || frozen.value || loading.value) return
  if (dirty.value && !window.confirm('打开最新盘点单会丢弃本页未保存的实盘填写，请先记录需要保留的内容。确定打开吗？')) return
  accept(remoteDoc.value); error.value=''; success.value='已打开最新盘点单，请按最新账面重新核对。'
}
function changed() { postingConfirmed.value=false }
function leave() {
  if (busy.value || frozen.value) { error.value='本次操作结果尚未确认，请先使用原请求重试。'; return false }
  return !dirty.value || window.confirm('实盘数量尚未保存，确定离开并丢弃本次填写吗？')
}
onBeforeRouteLeave(leave); onBeforeRouteUpdate(leave)
function beforeUnload(event:BeforeUnloadEvent) { if(dirty.value||busy.value||frozen.value) {event.preventDefault();event.returnValue=''} }
window.addEventListener('beforeunload',beforeUnload)
onBeforeUnmount(()=>{generation++;window.removeEventListener('beforeunload',beforeUnload)})
let prefill = props.mode === 'stocktake' && !props.reviewsOnly && !route.query.count
  ? (window.history.state?.countSelection as string[] | undefined) : undefined
async function load(clearError=true) {
  const ticket=++generation
  loading.value=true;if(clearError)error.value=''
  try {
    const [records,batches]=await Promise.all([api.workspace(),warehouseOperationsApi.workspace('fabric')])
    if(ticket!==generation)return
    data.value=records;stock.value=batches
    if (prefill?.length && records.permissions.operate) {
      const ids = prefill
      prefill = undefined
      if (ids.every(id => batches.stock.some(row => row.id === id && row.location_verified))) {
        creatingCount.value = true
        focusSetupHeading()
        selected.value = ids
        showSelected.value = true
      } else error.value = '所选库存或仓位已变动，请返回台账重新核对。'
    }
    openLinkedCount()
    const current = records.counts.find(row => row.id === doc.value?.id)
    if (current && doc.value) {
      if (current.revision > doc.value.revision || current.revision === doc.value.revision && (current.status !== doc.value.status || current.status === 'PENDING' || current.return_note !== doc.value.return_note)) {
        postingConfirmed.value=false
        if (dirty.value || frozen.value) remoteDoc.value=current
        else accept(current)
      } else if (current.revision === doc.value.revision) {
        doc.value.stale=current.stale; doc.value.changed_batch_ids=current.changed_batch_ids; doc.value.legacy_scope=current.legacy_scope
        if(current.stale)postingConfirmed.value=false
      }
    }
    selected.value=selected.value.filter(id=>batches.stock.some(row=>row.id===id && row.location_verified))
  } catch(e) {if(ticket===generation){data.value=undefined;stock.value=undefined;error.value=getApiErrorMessage(e)}}
  finally {if(ticket===generation)loading.value=false}
}
function openLinkedCount() {
  if (props.reviewsOnly || props.mode !== 'stocktake' || typeof route?.query.count !== 'string' || doc.value?.id === route.query.count) return
  const found = data.value?.counts.find(row => row.id === route.query.count)
  if (found) {
    creatingCount.value = false
    accept(found)
    void nextTick(() => countSection.value?.scrollIntoView?.({ block: 'start' }))
  }
}
watch(() => route?.query.count, openLinkedCount)
watch([() => route?.query.opening, data], ([id]) => {
  if (props.mode === 'opening' && typeof id === 'string') openedImport.value = data.value?.openings.find(row => row.id === id)
})
watch(()=>auth.currentUser?.id,()=>{generation++;doc.value=undefined;remoteDoc.value=undefined;preview.value=undefined;data.value=undefined;stock.value=undefined;selected.value=[];frozen.value=false;retry=undefined;void load()},{immediate:true})
watch(()=>auth.authorizationVersion,()=>{
  preview.value=undefined;acknowledged.value=false;postingConfirmed.value=false;data.value=undefined;stock.value=undefined
  if(retry)frozen.value=true
  void load()
})
watch([warehouse,location,showZero,query],()=>{page.value=0;showSelected.value=false})
watch(showSelected,()=>{ page.value=0 })
watch(selected,ids=>{ if (!ids.length) showSelected.value=false
  if (showSelected.value) page.value=Math.min(page.value,Math.max(0, Math.ceil(ids.length/50)-1))
})
watch(warehouse,()=>{location.value=''})
watch([cutoff,sourceNo,file],()=>{preview.value=undefined;acknowledged.value=false;openedImport.value=undefined})
function chooseFile(event:Event) {file.value=(event.target as HTMLInputElement).files?.[0];error.value='';success.value=''}
function form() {const body=new FormData();body.set('factory_id','huakang-c');body.set('cutoff',cutoff.value);body.set('source_no',sourceNo.value.trim());if(file.value)body.set('file',file.value);return body}
async function download() {
  busy.value=true;error.value=''
  try {const blob=await api.template();const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='布料仓期初库存模板.xlsx';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}
  catch(e){error.value=getApiErrorMessage(e)}finally{busy.value=false}
}
async function inspectFile() {
  if(!file.value||!sourceNo.value.trim()||!cutoff.value)return
  const ticket=generation;busy.value=true;error.value='';preview.value=undefined;acknowledged.value=false
  try {const result=await api.preview(form());if(ticket===generation)preview.value=result}
  catch(e){if(ticket===generation)error.value=getApiErrorMessage(e)}finally{busy.value=false}
}
async function mutate<T>(operation:()=>Promise<T>, completed:(result:T)=>void) {
  if(busy.value)return
  const ticket=generation;busy.value=true;error.value='';retry=()=>mutate(operation,completed)
  try {const result=await operation();if(ticket!==generation)return;frozen.value=false;retry=undefined;completed(result);void load()}
  catch(e){if(ticket!==generation)return;const status=isAxiosError(e)?e.response?.status:undefined
    if(status===undefined||status===408||status>=500){frozen.value=true;retry=()=>mutate(operation,completed);error.value='结果尚未确认，已锁定原内容。请使用原请求重试，避免重复入账。'}
    else{frozen.value=false;retry=undefined;error.value=getApiErrorMessage(e);if(status===409){preview.value=undefined;acknowledged.value=false;postingConfirmed.value=false;if(doc.value)await load(false)}if(status===403||status===401){doc.value=undefined;remoteDoc.value=undefined;data.value=undefined;stock.value=undefined}}
  }finally{busy.value=false}
}
function applyOpening() {
  if(!preview.value||preview.value.error_count||!acknowledged.value||!canPost.value)return
  const body=form();body.set('token',preview.value.token);body.set('request_id',warehouseRequestId());body.set('confirmed','true')
  void mutate(()=>api.apply(body),result=>{success.value=`期初导入完成：入账 ${result.posted_count} 行，重复跳过 ${result.skipped_count} 行。`;preview.value=undefined;file.value=undefined;openedImport.value=result;acknowledged.value=false})
}
function selectVisible(checked:boolean) {selected.value=checked?[...new Set([...selected.value,...visible.value.map(row=>row.id)])]:selected.value.filter(id=>!visible.value.some(row=>row.id===id))}
function showCount(record: CountDocument) {
  accept(record)
  if (record.status !== 'DRAFT' || route.query.count === record.id) return
  // Reload the saved document instead of replaying the ledger's initial batch selection.
  void router.replace({
    query: { ...route.query, view: 'stocktake', count: record.id },
    state: { countSelection: null },
  })
}
function createCount() {
  if(!creatingCount.value||!selected.value.length||!createReason.value.trim()||!canOperate.value)return
  const body={factory_id:'huakang-c' as const,request_id:warehouseRequestId(),batch_ids:[...selected.value],reason:createReason.value.trim()}
  void mutate(()=>api.create(body),result=>{creatingCount.value=false;showCount(result);success.value='已生成盘点单。逐批填写实盘，未清点的批次请留空。';selected.value=[]})
}
function act(action:CountAction['action'], note=actionReason.value) {
  const record = doc.value
  if (!record || locked.value) return
  const special = action === 'HANDOVER' || action === 'REVIEW'
  if (special ? !canPost.value || !note?.trim() : !editable.value) return
  if (action === 'POST' && (!canConfirmCount.value || !postingConfirmed.value)) return
  if (action === 'REFRESH' && !window.confirm('仅重盘变动批次，已冲销的批次将从本单移除并留痕，其他实盘和原因保留。确定更新账面吗？')) return
  if (action === 'POST' && !window.confirm('确认实盘数量、截止日期及差异原因无误？符合条件直接入账，需要主管审批时自动送审。')) return
  if (action === 'HANDOVER' && (dirty.value || !window.confirm('确定将本单交给账号 ' + note.trim() + ' 继续盘点？'))) return
  const body: CountAction = {
    factory_id: 'huakang-c', request_id: warehouseRequestId(), expected_revision: record.revision, action,
    business_date: special || action === 'CANCEL' ? today() : countDate.value || today(),
    confirmed: action === 'POST' && postingConfirmed.value, reason: note.trim(),
    lines: special ? [] : record.lines.map(line=>({batch_id:line.batch_id,actual:line.actual.trim(),reason:line.reason.trim()})),
  }
  if (action === 'POST') {
    void mutate(() => api.submit(record.id, body), result => {
      initialDoc.value = JSON.stringify(record.lines)
      postingConfirmed.value = false
      success.value = result.status === 'PENDING' ? '已提交待主管审核' : result.status === 'APPROVED' ? '盘点已入账' : '请核对最新审批结果'
    })
    return
  }
  const messages = {REFRESH:'账面已更新，请重新清点变动批次。',
    CANCEL:'盘点已取消，未改变库存。', HANDOVER:'盘点负责人已更新。', REVIEW:'复核结论已保存。', SAVE:'实盘草稿已保存。'}
  void mutate(()=>api.act(record.id,body),result=>{accept(result);success.value=messages[action]})
}
function decide(action:'APPROVE'|'RETURN') {
  const id = doc.value?.approval_id
  if (!id || locked.value || !canPost.value || doc.value?.status !== 'PENDING') return
  if (action === 'RETURN' ? !conclusion.value.trim() : !window.confirm('按本单已核差额调整当前库存，确认入账？')) return
  const note = action === 'RETURN' ? conclusion.value.trim() : ''
  void mutate(()=>fabricApprovalsApi.decide(id,action,note),result=>{
    if (result.status === 'INVALIDATED') success.value = '已退回核对，原因见原单。'
    else success.value = result.status === 'APPROVED' ? '盘点已入账' : '已退回重盘'
  })
}
const conflict = computed(() => creatingCount.value && error.value
  ? data.value?.counts.find(record=>error.value.includes(record.id) && ['DRAFT','PENDING'].includes(record.status)) : undefined)
function openConflict() {
  const record = conflict.value
  if (!record) return
  creatingCount.value = false
  selected.value = []
  openCount(record)
}
function openCount(record:CountDocument){
  if (props.reviewsOnly) {
    void router.push({path:'/modules/pmc-warehouse/fabric-warehouse/inventory',query:{factory:'huakang-c',view:'stocktake',count:record.id,from_review:'1'}})
    return
  }
  if (!leave()) return
  showCount(record)
  error.value = ''
  success.value = ''
}
function focusSetupHeading() { void nextTick(() => setupHeading.value?.focus()) }
function openNewCount() {
  if (!canOperate.value || loading.value || !leave()) return
  creatingCount.value = true
  showSelected.value = false
  selected.value = []
  createReason.value = '日常库存盘点'
  success.value = ''
  focusSetupHeading()
}
function closeNewCount() {
  if (!leave()) return
  creatingCount.value = false
  selected.value = []
  focusSetupHeading()
}
async function closeCount() {
  if (route.query.from_review === '1') {
    await router.push({path:'/modules/pmc-warehouse/fabric-warehouse/exceptions',query:{factory:'huakang-c',view:'count-reviews'}})
    return
  }
  if (typeof route.query.count === 'string') {
    const failure = await router.replace({ query: { ...route.query, count: undefined } })
    if (failure) return
  } else if (!leave()) return
  doc.value = undefined
  focusSetupHeading()
}
</script>

<template>
  <div class="inventory-setup">
    <datalist :id="reasonListId"><option v-for="entry in countReasons" :key="entry" :value="entry" /></datalist>
    <LegacyStockPreviewDialog v-if="legacyPreviewOpen" @close="legacyPreviewOpen=false" />
    <header v-if="mode === 'opening' || !doc" class="setup-heading">
      <div>
        <h2 ref="setupHeading" tabindex="-1">{{ mode === 'opening' ? '期初库存' : reviewsOnly ? '盘差复核' : creatingCount ? '新建盘点单' : '盘点记录' }}</h2>
        <p v-if="reviewsOnly">打开已入账的盘点单，核对差异并填写结论。复核不再调整库存。</p>
        <p v-else-if="traceOnly">仅查看原始导入凭证。</p>
        <p v-else-if="mode === 'opening'">导入尚未登记的历史实物结余，先预览核对，再确认入账。</p>
        <p v-else-if="creatingCount">按仓位选取要清点的库存批次。</p>
      </div>
      <div v-if="mode === 'opening' || creatingCount || !data" class="setup-actions">
        <template v-if="mode === 'opening' && !traceOnly">
          <button :disabled="busy||frozen||loading||!data?.permissions.read" @click="legacyPreviewOpen=true">旧库存表预检</button>
          <button :disabled="busy||frozen||loading" @click="download"><Download :size="16"/>下载期初模板</button>
        </template>
        <button v-if="mode === 'stocktake' && creatingCount" :disabled="busy||frozen" @click="closeNewCount">返回盘点列表</button>
        <button :disabled="busy||frozen||loading" @click="load()"><RefreshCw :size="15"/>刷新</button>

      </div>
    </header>
    <p v-if="error" class="setup-error" role="alert">{{ error }}
      <button v-if="conflict && !busy" @click="openConflict">打开进行中的盘点单</button>
    </p><p v-if="success" class="setup-success" role="status">{{ success }}</p>
    <div v-if="frozen" class="setup-warning"><button :disabled="busy" @click="retry?.()">{{busy?'正在核对…':'用原请求重试'}}</button><span>确认结果前不能更换文件、修改内容或离开。</span></div>
    <p v-if="loading&&!data" class="setup-empty">正在加载库存资料…</p>
    <template v-if="data&&mode==='opening'">
      <template v-if="!traceOnly">
      <ol class="setup-steps"><li>1 下载并填写模板</li><li>2 预览检查</li><li>3 确认期初入账</li></ol>
      <fieldset class="setup-filters" :disabled="busy||frozen||!canPost"><label>库存截止日<input v-model="cutoff" type="date" :max="today()" aria-label="库存截止日"/></label><label>原始清单编号<input v-model="sourceNo" maxlength="128" placeholder="例如：上线盘点-01" aria-label="原始清单编号"/></label><label class="setup-file">期初库存文件<input type="file" accept=".xlsx" aria-label="期初库存文件" @change="chooseFile"/></label><button class="primary" :disabled="!file||!cutoff||!sourceNo.trim()" @click="inspectFile"><Upload :size="16"/>预览导入</button></fieldset>
      <p class="setup-note">只导入未在本系统记过的历史结余。已入库实物用盘点核对，不能重复补为期初；不会增加采购实收或供应商本期进货。每次最多 1000 行。</p>
      <p v-if="!canPost" class="setup-note">当前账号可查看记录和下载模板；确认期初入账需要布料仓库存更正权限。</p>
      <section v-if="preview" class="setup-preview"><div class="setup-summary"><strong>待入账 {{preview.new_count}} 行</strong><span>重复跳过 {{preview.skip_count}} 行</span><span :class="{'error-text':preview.error_count}">待修正 {{preview.error_count}} 行</span><span v-for="(value,unit) in preview.totals" :key="unit">{{value}} {{unit}}</span></div>
        <div class="setup-table"><table><thead><tr><th>行 / 来源编号</th><th>物料</th><th>货号 / 客户 / 物料明细</th><th>仓位 / 缸号 / 卷号</th><th>期初数量</th><th>检查结果</th></tr></thead><tbody><tr v-for="row in preview.rows" :key="row.row_number"><td>{{row.row_number}} / {{row.source_line}}</td><td><strong>{{row.item_name}}</strong><small>{{row.item_code}}</small></td><td>{{row.style_no || '未记录'}}<small>{{fabricCustomerLabel(row.customer_name)}}</small><small>{{row.material_detail || '未记录'}}</small></td><td>{{row.location||`${row.warehouse} / ${row.location_code}`}}<small>{{row.lot||'—'}} / {{row.roll_no||'—'}}</small></td><td>{{ fabricQuantity(row.quantity) }} {{row.unit}}</td><td :class="{'error-text':row.action==='ERROR'}">{{row.action==='NEW'?'可入账':row.action==='SKIP'?'已导入，将跳过':row.errors.join('；')}}</td></tr></tbody></table></div>
        <div class="setup-footer"><label><input v-model="acknowledged" type="checkbox" :disabled="busy||frozen||!!preview.error_count"/>已核对截止日、仓位与实物，本清单不含已登记的库存</label><button class="primary" :disabled="busy||frozen||!acknowledged||!!preview.error_count||!preview.new_count" @click="applyOpening">确认导入期初库存</button></div>
      </section>
      </template>
      <section class="setup-history"><h3>期初导入记录 <span>{{imports.length}} 笔</span></h3><p v-if="!imports.length" class="setup-empty">暂无期初导入记录</p><div v-else class="setup-table"><table><thead><tr><th>截止日 / 清单</th><th>原文件</th><th>入账 / 跳过</th><th>经办人</th><th>操作</th></tr></thead><tbody><tr v-for="row in imports" :key="row.id"><td>{{row.business_date}}<small>{{row.source_no}}</small></td><td>{{row.filename}}</td><td>{{row.posted_count}} / {{row.skipped_count}}</td><td>{{row.actor_name}}</td><td><button :disabled="busy||frozen" @click="openedImport=openedImport?.id===row.id?undefined:row">{{openedImport?.id===row.id?'收起':'详情'}}</button></td></tr></tbody></table></div>
        <div v-if="openedImport" class="setup-table setup-details"><h4>{{openedImport.source_no}} · 原始导入明细</h4><FabricApprovalBackLink /><table><thead><tr><th>来源行</th><th>物料</th><th>货号 / 客户 / 物料明细</th><th>仓位 / 缸号 / 卷号</th><th>数量</th><th>结果</th></tr></thead><tbody><tr v-for="row in openedImport.rows" :key="row.source_line"><td>{{row.source_line}}</td><td>{{row.item_name}}<small>{{row.item_code}}</small></td><td>{{row.style_no || '未记录'}}<small>{{fabricCustomerLabel(row.customer_name)}}</small><small>{{row.material_detail || '未记录'}}</small></td><td>{{row.location}}<small>{{row.lot}} / {{row.roll_no}}</small></td><td>{{ fabricQuantity(row.quantity) }} {{row.unit}}</td><td>{{row.action==='NEW'?'已入账':'重复跳过'}}</td></tr></tbody></table><p class="setup-note">期初记录保留原始依据；数量有误请生成盘点单核对并按差额调整。</p></div>
      </section>
    </template>
    <template v-if="data&&mode==='stocktake'">
      <template v-if="!doc && creatingCount"><div class="setup-filters fabric-filter-grid fabric-filter-surface"><label>仓库<select v-model="warehouse" aria-label="盘点仓库"><option value="">全部仓库</option><option v-for="name in warehouses" :key="name">{{name}}</option></select></label><label>仓位<select v-model="location" aria-label="盘点仓位"><option value="">全部仓位</option><option v-for="place in locations" :key="place.id" :value="place.id">{{place.label}}</option></select></label><label class="fabric-filter-check"><input v-model="showZero" type="checkbox"/>包含零库存批次</label><FabricClearFilters :disabled="!(warehouse || location || showZero || query)" @click="clearStocktakeFilters" /><span>查找物料请使用顶部搜索</span></div>
        <div class="setup-selection"><span>已选 {{selected.length}} 个批次</span>
          <button v-if="selected.length" :aria-pressed="showSelected" @click="showSelected=!showSelected">{{showSelected?'返回筛选结果':'查看已选'}}</button>
          <button v-if="selected.length" :disabled="busy||frozen" @click="selected=[]">清空选择</button><label>盘点说明<input v-model="createReason" maxlength="1000" aria-label="盘点说明"/></label><button class="primary" :disabled="busy||frozen||loading||!canOperate||!selected.length||selected.length>500||!createReason.trim()" @click="createCount"><ClipboardCheck :size="16"/>生成盘点单</button></div>
        <p class="setup-note">每次最多 500 个批次。跨页、切换筛选均保留勾选。取消勾选可移除批次。同一批次只能有一张进行中的盘点单。</p>
        <div class="setup-table stocktake-batches"><table><thead><tr><th><input type="checkbox" :checked="allVisible" :disabled="busy||frozen||!canOperate" aria-label="选择本页全部批次" @change="selectVisible(($event.target as HTMLInputElement).checked)"/></th><th>物料</th><th>货号 / 客户 / 物料明细</th><th>仓库 / 仓位</th><th>缸号 / 卷号</th><th>账面数量</th></tr></thead><tbody><tr v-for="row in visible" :key="row.id"><td><input v-model="selected" type="checkbox" :value="row.id" :disabled="busy||frozen||!canOperate" :aria-label="`选择 ${row.item_name} ${row.lot} ${row.roll_no}`"/></td><td><strong>{{row.item_name}}</strong><small>{{row.item_code}}</small></td><td>{{row.style_no || '未记录'}}<small>{{fabricCustomerLabel(row.customer_name)}}</small><small>{{row.material_detail || '未记录'}}</small></td><td>{{row.location_label||row.location}}</td><td>{{row.lot||'—'}} / {{row.roll_no||'—'}}</td><td><strong>{{ fabricQuantity(row.quantity) }}</strong> {{row.unit}}</td></tr></tbody></table><p v-if="!visible.length" class="setup-empty">暂无符合条件的批次。历史实物尚未建账时，请先导入期初库存。</p></div>
        <div class="setup-footer"><span>共 {{available.length}} 个批次</span><div class="setup-actions"><button :disabled="page===0" @click="page--">上一页</button><span>{{page+1}} / {{Math.max(1,Math.ceil(available.length/50))}}</span><button :disabled="(page+1)*50>=available.length" @click="page++">下一页</button></div></div>
      </template>
      <section v-else-if="!doc" class="setup-history stocktake-history" aria-label="盘点记录"><div class="setup-filters fabric-filter-grid fabric-filter-surface"><label>状态<select v-model="historyStatus"><option value="">全部状态</option><template v-if="!reviewsOnly"><option value="DRAFT">待盘点</option><option value="PENDING">待审批</option><option value="POSTED">已入账</option><option value="CANCELLED">已取消</option></template><option value="REVIEW">待复核</option><option value="DONE">已复核</option></select></label><div class="fabric-filter-calendar"><span>盘点日期</span><DateRangeFilter v-model="historyDates" label="盘点记录日期范围" /></div><FabricClearFilters :disabled="!(historyStatus || historyFrom || historyTo || query)" @click="clearHistoryFilters" /><span>最新在前</span>
        <div class="setup-actions fabric-list-actions">
          <button :disabled="busy||frozen||loading" @click="load()"><RefreshCw :size="15"/>刷新</button>
          <button v-if="canOperate && !reviewsOnly" class="primary" :disabled="busy||frozen||loading" @click="openNewCount"><Plus :size="16" aria-hidden="true"/>新建盘点单</button>
        </div>
      </div><div v-fabric-sticky-table class="setup-table"><table><thead><tr><th>日期 / 盘点单</th><th>范围</th><th>状态</th><th>负责人</th><th class="fabric-table-action">操作</th></tr></thead><tbody><tr v-for="row in history" :key="row.id"><td>{{row.business_date}}<small>{{row.id}}</small></td><td>{{row.lines.length}} 个批次<small>{{row.reason}}</small></td><td>{{stateNames[row.status]}}<small v-if="needsReview(row)" class="text-amber-700">待复核</small><small v-else-if="row.review">已复核</small><small v-else-if="row.return_note && row.status==='DRAFT'">已退回</small><small v-if="row.stale" class="error-text">账面有变动</small></td><td>{{row.owner_name || row.actor_name}}</td><td class="fabric-table-action"><button :disabled="busy||frozen" @click="openCount(row)">{{row.status==='DRAFT' && owns(row) && canOperate?'继续盘点':canPost && row.status==='PENDING'?'审核盘点':canPost && needsReview(row)?'复核差异':'查看详情'}}</button></td></tr></tbody></table><p v-if="!history.length" class="setup-empty">暂无符合条件的盘点记录</p></div></section>
      <section v-else ref="countSection" class="setup-count"><div class="setup-count-heading"><div><h3>{{stateNames[doc.status]}} · {{doc.lines.length}} 个批次</h3><p>{{doc.id}} · {{doc.business_date}} · 创建人 {{doc.actor_name}}<span v-if="doc.owner_name"> · 负责人 {{doc.owner_name}}</span></p><p>{{doc.reason}}</p></div><div class="setup-actions"><FabricApprovalBackLink /><button :disabled="busy||frozen||loading" @click="load()"><RefreshCw :size="15"/>刷新</button><button :disabled="busy||frozen" @click="closeCount">{{route.query.from_review==='1' ? '返回盘差复核' : '返回盘点列表'}}</button></div></div><p v-if="doc.stale"  class="setup-warning">{{ doc.legacy_scope ? '此旧盘点单沿用整仓校验，库存已有变动；更新账面后将改为所选批次校验。' : `所选范围内 ${doc.changed_batch_ids?.length || 0} 个批次的记录已变化，请核对下方标记，仅重盘变动批次。` }}</p><p class="setup-note">本单只核对所选批次；其他批次收发不影响新建或已更新的盘点单。实盘留空表示未盘点；实物为零请填 0。不同单位分别核对，差异行必须写明原因。已入账结果保留，不覆盖原收发流水。</p>
        <div v-if="doc.status === 'DRAFT' && canPost" class="count-strip">
          <strong>负责人 · {{ doc.owner_name || doc.actor_name }}</strong>
          <button v-if="!owns(doc)" :disabled="locked" @click="act('HANDOVER',auth.currentUser?.username)">接管盘点</button>
          <details><summary>转交盘点</summary>
            <div class="setup-actions"><input v-model="handoverTo" placeholder="本仓接手人账号" aria-label="接手人账号" />
              <button :disabled="locked || dirty || !handoverTo.trim()" @click="act('HANDOVER',handoverTo)">确认转交</button>
              <small v-if="dirty">请先保存实盘草稿</small>
            </div>
          </details>
        </div>
        <p v-if="doc.status==='DRAFT' && doc.return_note" class="setup-warning">退回原因 · {{doc.return_note}}</p>
        <div v-if="doc.status==='POSTED' || doc.status==='PENDING'" class="count-strip">
          <strong>入账日期 {{ doc.posted_on || doc.submitted_date }}</strong>
          <span v-if="doc.assessment?.triggers.length">{{doc.assessment.triggers.join('、')}}</span>
          <span v-if="doc.assessment && Number(doc.assessment.amount_cny)>0">已核差异金额合计 {{doc.assessment.amount_cny}} 元</span>
          <span v-if="doc.status==='PENDING'">待审批，按提交差额调整当前库存</span>
        </div>
        <div v-if="remoteDoc" class="setup-warning" role="alert"><p>盘点单已被其他操作更新（最新状态：{{stateNames[remoteDoc.status]}}）。本页未保存的填写仍保留，请先记录需要保留的内容，再打开最新盘点单核对；不会自动覆盖或合并。</p><button :disabled="busy||frozen||loading" @click="openLatest">打开最新盘点单</button></div>
        <div class="setup-table">
          <table>
            <thead><tr><th>物料 / 仓位</th><th>缸号 / 卷号</th><th>账面</th><th>实盘</th><th>盈亏差异</th><th>差异原因</th></tr></thead>
            <tbody>
              <tr v-for="(line,index) in doc.lines" :key="line.batch_id">
                <td><strong>{{line.snapshot.item_name}}</strong><small v-if="doc.stale && doc.changed_batch_ids?.includes(line.batch_id)" class="error-text">{{ doc.legacy_scope ? '旧范围需重新核对' : '盘点期间有变动' }}</small><small>{{line.snapshot.item_code}} · {{line.snapshot.location}}</small></td>
                <td>{{line.snapshot.lot||'—'}} / {{line.snapshot.roll_no||'—'}}</td>
                <td>{{ fabricQuantity(line.snapshot.quantity) }} {{line.snapshot.unit}}</td>
                <td>
                  <span v-if="doc.status === 'POSTED' || doc.status === 'PENDING'" class="posted-count-value">{{ line.actual === '' || line.actual == null ? '—' : fabricQuantity(line.actual) + ' ' + line.snapshot.unit }}</span>
                  <input v-else v-model="line.actual" class="quantity-input" inputmode="decimal" :aria-label="`实盘数量 ${index+1}`" :aria-invalid="Boolean(countLines[index]?.raw && countLines[index]?.difference === undefined)" :aria-describedby="countLines[index]?.raw && countLines[index]?.difference === undefined ? countFieldId + '-actual-' + index : undefined" :disabled="!editable" placeholder="未盘点" @input="changed"/>
                  <small v-if="countLines[index]?.raw && countLines[index]?.difference === undefined" :id="countFieldId + '-actual-' + index" class="error-text">实盘数量须为非负数，最多六位小数且小于一万亿</small>
                </td>
                <td>{{ countLines[index]?.difference === undefined ? '未盘点' : countLines[index]?.difference + ' ' + line.snapshot.unit }}<small v-if="line.current_quantity != null">当前 {{line.current_quantity}} · 入账后 {{line.posted_quantity}}</small>
                  <small v-else-if="line.posted_quantity != null && Number(line.actual)!==Number(line.posted_quantity)">入账后 {{line.posted_quantity}}</small>
                </td>
                <td>
                  <span v-if="doc.status === 'POSTED' || doc.status === 'PENDING'">{{ line.reason || '—' }}</span>
                  <input v-else v-model="line.reason" :list="reasonListId" :aria-label="`差异原因 ${index+1}`" :aria-invalid="countLines[index]?.reasonMissing" :aria-describedby="countLines[index]?.reasonMissing ? countFieldId + '-reason-' + index : undefined" :disabled="!editable" maxlength="1000" placeholder="有差异时必填" title="选常用原因后可用逗号补充说明" @input="changed"/>
                  <small v-if="doc.status !== 'POSTED' && countLines[index]?.reasonMissing" :id="countFieldId + '-reason-' + index" class="error-text">请填写差异原因</small>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-if="doc.status==='DRAFT' && owns(doc) && canOperate" class="setup-count-actions"><label>盘点入账日期<input v-model="countDate" type="date" :min="doc.business_date" :max="today()" :disabled="busy||frozen" aria-label="盘点入账日期" @change="changed"/></label><div class="setup-actions"><button :disabled="!editable" @click="act('SAVE')">保存实盘草稿</button><button :disabled="!editable" @click="act('REFRESH')">更新账面并重盘</button></div><div v-if="canOperate && (uncheckedCount || missingReasonCount)" class="count-validation error-text" role="status"><p v-if="uncheckedCount">还有 {{ uncheckedCount }} 个批次未填写实盘数量（实物为零请明确填 0）</p><p v-if="missingReasonCount">还有 {{ missingReasonCount }} 个批次有盈亏，请填写差异原因</p></div><label class="confirm-count"><input v-model="postingConfirmed" type="checkbox" :disabled="!canConfirmCount"/>已核对全部实盘、差异原因与截止日期</label><button class="primary" :disabled="!canConfirmCount||!postingConfirmed" @click="act('POST')">确认提交</button><p v-if="canOperate" class="setup-note">无差异或小差异直接入账。整单盈亏绝对金额合计达到 500 元、单批差异达到 5% 或成本需核实时，自动提交主管审批。</p><details><summary>取消本次盘点</summary><div class="setup-actions"><input v-model="actionReason" placeholder="取消原因" :disabled="!editable" aria-label="取消原因"/><button :disabled="!editable||!actionReason.trim()" @click="act('CANCEL')">确认取消盘点</button></div></details></div>
        <div v-if="doc.status==='PENDING' && canPost" class="setup-count-actions">
          <label>退回原因<input v-model="conclusion" placeholder="说明需重新核对的内容" maxlength="1000" /></label>
          <button :disabled="locked || !conclusion.trim()" @click="decide('RETURN')">退回重盘</button>
          <button class="primary" :disabled="locked || doc.stale || !!conclusion.trim()" @click="decide('APPROVE')">批准差额入账</button>
        </div>
        <div v-if="needsReview(doc)" class="setup-count-actions">
          <strong>盘差待复核</strong>
          <template v-if="canPost">
            <label>复核结论<input v-model="conclusion" maxlength="1000" placeholder="核对结果和处理意见" /></label>
            <button class="primary" :disabled="locked || !conclusion.trim()" @click="act('REVIEW',conclusion)">保存复核结论</button>
          </template>
        </div>
        <p v-else-if="doc.review" class="count-strip">已复核 · {{doc.review.actor_name}} · {{doc.review.at.replace('T',' ').slice(0,19)}}　{{doc.review.reason}}</p>
        <details class="setup-audit"><summary>操作记录（{{doc.events.length}}）</summary><p v-for="(event,index) in doc.events" :key="index">{{actionNames[event.action]||event.action}} · {{event.actor_name}} · {{event.at}} {{event.reason}}</p></details>
      </section>
    </template>
  </div>
</template>

<style scoped>
.stocktake-history { border-top: 0; }
.count-strip { display:flex; align-items:center; gap:12px; flex-wrap:wrap; padding:12px 20px; background:var(--muted); overflow-wrap:anywhere }
.count-strip .setup-actions { margin-top:8px }
.count-strip input, .setup-count-actions input { max-width:100% }
.setup-count-actions label { max-width:100%; flex-wrap:wrap }
.setup-count-actions label:has(input[placeholder]) { flex:1 1 20rem }
.setup-count-actions input[placeholder] { flex:1; min-width:0 }
.inventory-setup{background:#fff;border-radius:12px;color:var(--foreground, #0f172a);font-size:var(--fabric-body-size, 14px)}.setup-heading,.setup-count-heading{display:flex;justify-content:space-between;gap:16px;align-items:center;padding:18px 24px;border-bottom:1px solid var(--border, #e2e8f0)}.setup-heading h2{font-size:20px;font-weight:600;margin:0 0 6px}.setup-heading p,.setup-count-heading p{color:var(--muted-foreground, #64748b);margin:4px 0}.setup-actions,.setup-filters,.setup-selection,.setup-footer,.setup-summary{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.setup-actions button,button{display:inline-flex;align-items:center;justify-content:center;gap:6px;min-height:36px;background:var(--card, #fff);border:1px solid var(--border, #e2e8f0);border-radius:7px;padding:7px 12px;font-size:13px;font-weight:600;line-height:20px;color:var(--foreground, #0f172a);cursor:pointer;white-space:nowrap}.setup-actions button:hover:not(:disabled),button:hover:not(:disabled){background:var(--muted, #f8fafc)}button.primary{background:var(--primary, #0f766e);color:var(--primary-foreground, #fff);border-color:var(--primary, #0f766e)}button.primary:hover:not(:disabled){background:#115e59}button:disabled{opacity:.45;cursor:not-allowed}input:not([type=checkbox]),select{border:1px solid var(--border, #e2e8f0);background:#fff;border-radius:7px;padding:7px 10px;min-height:36px;max-width:100%;font-size:13px;color:var(--foreground, #0f172a)}input[type=checkbox]{accent-color:var(--primary, #0f766e);width:15px;height:15px;vertical-align:middle}label{display:inline-flex;align-items:center;gap:8px}input:focus,select:focus,button:focus-visible{outline:2px solid var(--ring, #14b8a6);outline-offset:2px}.setup-filters{padding:16px 24px;border:0;border-bottom:1px solid #e2e8f0;background:#f8fafc}.setup-filters>label{white-space:nowrap}.setup-file{flex:1;min-width:300px}.setup-file input{flex:1;width:0;min-width:0}.setup-filters>span{color:#64748b;font-size:12px}.setup-steps{display:flex;gap:40px;flex-wrap:wrap;list-style:none;margin:0;padding:18px 24px;color:#0f766e;font-weight:600}.setup-note{padding:10px 24px;color:#64748b;line-height:1.8;margin:0;font-size:12px}.setup-error,.setup-success,.setup-warning{margin:14px 24px;padding:12px 14px;border-radius:7px;line-height:1.7}.setup-error{background:#fff1f2;color:#b91c1c}.setup-success{background:#f0fdfa;color:#0f766e}.setup-warning{background:#fffbeb;color:#92400e}.setup-summary{padding:16px 24px;background:#f0fdfa;color:#0f766e}.setup-table{overflow:auto;max-height:580px}.setup-table table{width:100%;border-collapse:collapse;text-align:left;white-space:nowrap}.setup-table th{position:sticky;top:0;background:#f8fafc;color:#64748b;font-size:12px;font-weight:500;z-index:1}.setup-table th,.setup-table td{padding:13px 20px;border-bottom:1px solid #edf2f7}.setup-table td:last-child{white-space:normal;min-width:140px;max-width:350px}.setup-table small{display:block;color:#64748b;font-size:12px;margin-top:5px}.setup-table .error-text,.error-text{color:#b91c1c}.setup-footer{justify-content:space-between;padding:16px 24px;border-top:1px solid #e2e8f0}.setup-footer label{font-size:12px;color:#475569}.setup-history{border-top:1px solid #e2e8f0}.setup-history h3{font-size:15px;padding:20px 24px 10px;margin:0}.setup-history h3 span{font-weight:400;color:#64748b;font-size:12px}.setup-details{background:#f8fafc;border:1px solid #cbd5e1;margin:16px 24px;border-radius:8px}.setup-details h4{padding:12px 20px;margin:0}.setup-selection{padding:16px 24px}.setup-selection>span{color:#0f766e;font-weight:600}.setup-selection label{flex:1}.setup-selection input{min-width:160px;flex:1}.setup-empty{padding:38px 24px;text-align:center;color:#64748b}.setup-count-actions{padding:18px 24px;display:flex;align-items:center;gap:16px;flex-wrap:wrap;border-top:1px solid #e2e8f0}.setup-count-actions details{width:100%;color:#64748b}.setup-count-actions details .setup-actions{padding-top:12px}.setup-count-actions .confirm-count{flex-basis:100%}.setup-count-actions .setup-note{padding:0}.quantity-input{width:120px}.setup-audit{padding:18px 24px;color:#64748b;border-top:1px solid #e2e8f0}.setup-audit p{padding:6px 0}summary{cursor:pointer}.setup-count-heading h3{font-size:16px;margin:0 0 10px}@media(max-width:720px){.setup-heading,.setup-count-heading{padding:16px;flex-direction:column}.setup-filters,.setup-selection,.setup-footer,.setup-steps,.setup-count-actions{padding:14px 16px;gap:12px}.setup-steps{font-size:12px}.setup-filters>label{flex-wrap:wrap}.setup-note{padding:10px 16px}.setup-table th,.setup-table td{padding:12px}.setup-footer>label{align-items:flex-start}.setup-heading .setup-actions{width:100%}.setup-selection label{flex-basis:100%}}
.count-validation {
  flex-basis: 100%;
}
.count-validation p + p {
  margin-top: 4px;
}
.stocktake-batches {
  max-height: none;
}
</style>
