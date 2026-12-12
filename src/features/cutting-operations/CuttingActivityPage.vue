<script setup lang="ts">
import { watchCuttingWorkspace } from './workspaceRefresh'
import { computed,nextTick,onMounted,onBeforeUnmount,ref,useId } from 'vue'
import { RouterLink } from 'vue-router'
import { ChevronDown } from '@lucide/vue'
import PageHeader from '@/components/common/PageHeader.vue'
import SectionPanel from '@/components/common/SectionPanel.vue'
import { Button } from '@/components/ui/button'
import { workspaceApi,type ActivityRow,type Page } from './workspaceApi'
import { errorMessage } from './api'
import { cuttingDestination } from './location'
import { CUTTING_BASE,CUTTING_FACTORY } from './navigation'
const props=defineProps<{embedded?:boolean;initialSource?:string}>()
const collapseFilters=computed(()=>!props.embedded)
const moreFiltersOpen=ref(false)
const expandedEvidence=ref('')
const detailTitle=ref<HTMLElement>()
let evidenceTrigger:HTMLElement|undefined
const rowKey=(row:ActivityRow)=>`${row.source}:${row.id}:${row.version}`
const source=ref(props.initialSource??''),query=ref(''),orderQuery=ref(''),month=ref(''),result=ref<Page<ActivityRow>>(),busy=ref(false),error=ref('')
const evidenceRow=computed(()=>result.value?.data.find(row=>rowKey(row)===expandedEvidence.value))
async function selectEvidence(row:ActivityRow,event:MouseEvent){
  if(expandedEvidence.value===rowKey(row)){await closeEvidence();return}
  evidenceTrigger=event.currentTarget instanceof HTMLElement?event.currentTarget:undefined
  expandedEvidence.value=rowKey(row)
  await nextTick()
  if(expandedEvidence.value===rowKey(row))detailTitle.value?.focus()
}
async function closeEvidence(){
  const trigger=evidenceTrigger
  expandedEvidence.value=''
  evidenceTrigger=undefined
  await nextTick()
  if(trigger?.isConnected)trigger.focus()
}
const applied=ref({source:source.value,q:'',order_q:'',month:undefined as string|undefined})
type ActivityQuery=typeof applied.value & {page:number;expected_token?:string}
type FocusTrigger={button:HTMLElement;onFailure:boolean;restoreOnSuccess?:boolean}
const failedQuery=ref<ActivityQuery>(),readingTarget=ref<ActivityQuery & {retry:boolean;expiredBasis:boolean}>(),staleResult=ref(false),restartRequired=ref(false)
const firstPageFailed=ref(false)
const lastSuccessAt=ref<string>()
const resultRegion=ref<HTMLElement>(),retryAlert=ref<HTMLElement>(),filterId=`cutting-activity-${useId()}`
const retryDetails=ref<HTMLDetailsElement>(),retryDetailsOpen=ref(false)
const focusCleanups=new Set<()=>void>()
const unapplied=computed(()=>source.value!==applied.value.source||query.value!==applied.value.q||orderQuery.value!==applied.value.order_q||(month.value||undefined)!==applied.value.month)
let generation=0,alive=true
const refreshButtonId=`${filterId}-refresh`
const sources:Record<string,string>={master:'基础资料',order:'接单／工程／排期',production:'每日填数与交接',warehouse:'领料／实发／签收／退仓',material:'耗用／成本／归属',period:'内部月结',settlement:'外发结算',payment:'付款核销'}
const targetLabel=(value:ActivityQuery)=>`业务来源 ${sources[value.source]||'全部授权来源'}；订单号／货号 ${value.order_q||'全部'}；业务期间 ${value.month||'全部期间'}；单据／操作人／原因 ${value.q||'未限定'}，第 ${value.page} 页`
const readTimeLabel=(value:string)=>new Date(value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false})
const readClockLabel=(value:string)=>new Date(value).toLocaleTimeString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false})
const refreshHint='从第 1 页按已应用的筛选刷新。'
const retryDetailsQuery=computed(()=>failedQuery.value??(readingTarget.value?.retry&&retryDetailsOpen.value?readingTarget.value:undefined))
const retryBasisHint=computed(()=>{
  if(failedQuery.value?restartRequired.value:readingTarget.value?.expiredBasis)return '原分页依据已失效，将从第 1 页重新读取。'
  return retryDetailsQuery.value?.expected_token?'保留原分页依据。':'将从第 1 页重新读取并获取分页依据。'
})
const appliedSummary=computed(()=>{
  const {source,order_q,month,q}=applied.value
  return [sources[source]||'全部授权来源',order_q&&`订单号／货号 ${order_q}`,month&&`业务期间 ${month}`,q&&`单据／操作人／原因 ${q}`].filter(Boolean).join(' · ')
})
const actions:Record<string,string>={revision:'版本更新',draft:'草稿',active:'启用',inactive:'停用',published:'发布',save:'保存草稿',post:'提交生效',void:'撤销',review:'主管抽查',discard:'放弃草稿',price:'确认价格',allocate:'确认完工归属',submit:'提交复核',return:'退回',lock:'锁月',reopen:'反结',confirm:'复核确认',reverse:'整笔冲销',REQUEST:'领料申请',ISSUE:'仓库实发',RETURN:'退仓',CUTTING_RECEIPT:'裁床签收',CUTTING_RECEIPT_VOID:'撤销签收',CUTTING_REQUEST_REUSE:'确认计划续用',REQUEST_CLOSE:'关闭申请',CORRECTION:'仓库更正'}
function link(row:ActivityRow){
  if(row.source==='material'&&['price','allocate'].includes(row.action)){const target=cuttingDestination(row.line_id,row.business_day?.slice(0,7)??'','costs','cost_event',row.id);return {...target,query:{...target.query,cost_view:row.action==='price'?'history':'allocation'}}}
  if(row.source==='master')return {path:`${CUTTING_BASE}/master`,query:{factory:CUTTING_FACTORY,master_id:row.document_id,master_version:String(row.version)}}
  if(['period','settlement','payment'].includes(row.source))return {path:`${CUTTING_BASE}/closing`,query:{factory:CUTTING_FACTORY,view:row.source,document_id:row.document_id,event_id:row.id,month:row.month||row.business_day?.slice(0,7)||undefined}}
  const target=cuttingDestination(row.line_id,row.business_day?.slice(0,7)??'',row.source==='production'?'reporting':row.source==='warehouse'?'materials':row.source==='material'?(row.action==='price'||row.action==='allocate'?'costs':'materials'):'planning',row.source==='production'?'report':row.source==='warehouse'?'warehouse':row.source==='material'?'usage':undefined,row.document_id)
  return {...target,query:{...target.query,...(row.business_day?{day:row.business_day}:{})}}
}
async function load(page=1,apply=false,focusTrigger?:FocusTrigger){
  const filters=apply?{source:source.value,q:query.value,order_q:orderQuery.value,month:month.value||undefined}:applied.value
  if(apply)page=1
  const token=page>1?result.value?.token:undefined
  await read({...filters,page,expected_token:token},false,focusTrigger,!apply)
}
async function read(request:ActivityQuery,retry=false,focusTrigger?:FocusTrigger,keepFirstPageResult=false){
  const keepResult=keepFirstPageResult||retry
  const expiredBasis=props.embedded&&keepResult&&restartRequired.value
  retryDetailsOpen.value=retry&&Boolean(retryDetails.value?.open)
  const ticket=++generation;busy.value=true;error.value='';failedQuery.value=undefined;restartRequired.value=false;firstPageFailed.value=false
  let restoreFocus=Boolean(focusTrigger),succeeded=false
  const cancelFocus=()=>{restoreFocus=false}
  const cancelOnTab=(event:KeyboardEvent)=>{if(event.key==='Tab')cancelFocus()}
  const cleanupFocus=()=>{document.removeEventListener('focusin',cancelFocus);document.removeEventListener('pointerdown',cancelFocus);document.removeEventListener('keydown',cancelOnTab);focusCleanups.delete(cleanupFocus)}
  if(focusTrigger){
    document.addEventListener('focusin',cancelFocus)
    document.addEventListener('pointerdown',cancelFocus)
    document.addEventListener('keydown',cancelOnTab)
    focusCleanups.add(cleanupFocus)
  }
  readingTarget.value={...request,retry,expiredBasis}
  if(request.page===1&&!keepResult){result.value=undefined;lastSuccessAt.value=undefined}
  staleResult.value=Boolean(result.value)
  try{const value=await workspaceApi.activity(request);if(alive&&ticket===generation){
    applied.value={source:request.source,q:request.q,order_q:request.order_q,month:request.month}
    result.value=value;lastSuccessAt.value=new Date().toISOString();staleResult.value=false;succeeded=true
    expandedEvidence.value=''
  }}
  catch(e){if(alive&&ticket===generation){
    error.value=errorMessage(e)
    const status=(e as {response?:{status:number}}).response?.status
    if(status===401||status===403){result.value=undefined;lastSuccessAt.value=undefined;staleResult.value=false}
    else{
      restartRequired.value=expiredBasis||(status===409&&Boolean(request.expected_token)&&error.value==='操作日志已新增或查看范围已变化，请刷新第一页后继续。')
      failedQuery.value=restartRequired.value?{...request,page:1,expected_token:undefined}:{...request}
      firstPageFailed.value=request.page===1
      if(firstPageFailed.value&&result.value){
        error.value=!status||status===408?'刷新失败，仍显示上次结果，请检查网络后重试':`刷新失败，仍显示上次结果。${error.value}`
      }
    }
  }}
  finally{
    if(alive&&ticket===generation){
      const focusedRetryDetails=succeeded&&retryDetails.value?.contains(document.activeElement)
      busy.value=false;readingTarget.value=undefined;await nextTick()
      if(focusedRetryDetails&&alive&&ticket===generation&&document.activeElement===document.body){
        document.getElementById(refreshButtonId)?.focus({preventScroll:true})
      }
    }
    cleanupFocus()
    if(restoreFocus&&focusTrigger&&alive&&ticket===generation&&(document.activeElement===document.body||document.activeElement===focusTrigger.button)){
      if(succeeded&&retry)resultRegion.value?.focus({preventScroll:true})
      if(succeeded&&focusTrigger.restoreOnSuccess)focusTrigger.button.focus({preventScroll:true})
      if(focusTrigger.onFailure&&failedQuery.value)retryAlert.value?.querySelector<HTMLButtonElement>('button')?.focus({preventScroll:true})
    }
  }
}
function focusedButton(event:MouseEvent){
  const button=event.currentTarget
  if(button instanceof HTMLElement&&button===document.activeElement)return button
}
function refresh(event:MouseEvent){
  if(busy.value)return
  const button=event.detail===0?focusedButton(event):undefined
  void load(1,false,button?{button,onFailure:true}:undefined)
}
function retry(event:MouseEvent){
  if(!failedQuery.value||busy.value)return
  const keyboard=event.detail===0
  const button=keyboard||props.embedded?focusedButton(event):undefined
  void read({...failedQuery.value},true,button?{button,onFailure:keyboard}:undefined)
}
function clearFilters(event:MouseEvent){
  const button=focusedButton(event)
  source.value=props.initialSource??'';query.value='';orderQuery.value='';month.value=''
  void load(1,true,button?{button,onFailure:true,restoreOnSuccess:true}:undefined)
}
onMounted(()=>void load());onBeforeUnmount(()=>{alive=false;generation++;for(const cleanup of focusCleanups)cleanup()})
watchCuttingWorkspace(()=>void load())
</script>
<template>
  <section :class="embedded?'cutting-overview':'cutting-page cutting-overview'">
    <PageHeader v-if="!embedded" class="cutting-workspace-heading" title="操作日志" description="追溯原单、版本、操作人及更正依据；仅展示当前权限可查看的业务记录。" />
    <SectionPanel :title="embedded?'业务操作与关联记录':undefined" class="cutting-content-panel" :class="{'cutting-log-workspace':!embedded}">
      <form class="cutting-activity-filters" :class="{'cutting-activity-standalone-filters':!embedded}" @submit.prevent="load(1,true)">
        <label :for="`${filterId}-source`">业务来源<select :id="`${filterId}-source`" v-model="source" name="source"><option value="">全部授权来源</option><option v-for="(label,key) in sources" :key="key" :value="key">{{label}}</option></select></label>
        <label :for="`${filterId}-order`">订单号／货号<input :id="`${filterId}-order`" v-model="orderQuery" name="order_q" maxlength="80" /></label>
        <div class="cutting-activity-filter-actions">
          <Button type="submit" :disabled="busy">查询</Button>
          <Button :id="refreshButtonId" type="button" variant="outline" :disabled="busy" :title="refreshHint" @click="refresh">刷新当前结果</Button>
          <Button type="button" variant="outline" :disabled="busy" @click="clearFilters">清除筛选</Button>
        </div>
        <div class="cutting-activity-more">
          <button v-if="collapseFilters" type="button" class="cutting-activity-more-toggle"
            :aria-expanded="moreFiltersOpen" :aria-controls="`${filterId}-more`" @click="moreFiltersOpen=!moreFiltersOpen">
            更多筛选 <ChevronDown :size="15" aria-hidden="true" />
          </button>
          <div v-show="!collapseFilters||moreFiltersOpen" :id="`${filterId}-more`" class="cutting-activity-extra-fields">
            <label :for="`${filterId}-month`">业务期间<input :id="`${filterId}-month`" v-model="month" name="month" type="month" min="2000-01" /></label>
            <label :for="`${filterId}-query`">单据／操作人／原因<input :id="`${filterId}-query`" v-model="query" name="q" maxlength="80" /></label>
          </div>
        </div>
      </form>
      <p v-if="result && lastSuccessAt" class="cutting-muted activity-summary">当前结果：{{appliedSummary}}<span class="activity-read-time"> · 更新于 <time :datetime="lastSuccessAt" :title="`${readTimeLabel(lastSuccessAt)}（页面读取时间，非业务日期）`">{{readClockLabel(lastSuccessAt)}}</time></span></p>
      <p v-if="unapplied" class="cutting-muted" role="status">有未应用的筛选，点击「查询」更新结果。</p>
      <p v-if="busy" role="status">{{readingTarget?.retry?(embedded?`正在按原条件重试第 ${readingTarget.page} 页…`:`正在按原条件重试：${targetLabel(readingTarget)}。`):'正在读取操作记录…'}}</p>
      <p v-if="error" ref="retryAlert" role="alert" :class="{'cutting-log-stale':!embedded&&firstPageFailed&&result}">{{error}} <Button v-if="failedQuery" type="button" variant="outline" :disabled="busy" @click="retry">{{restartRequired?'按原条件重读第 1 页':`按原条件重试（第 ${failedQuery.page} 页）`}}</Button></p>
      <details v-if="embedded&&retryDetailsQuery" ref="retryDetails" :open="retryDetailsOpen" class="cutting-muted activity-summary"><summary>查看重试条件</summary><p>{{targetLabel(retryDetailsQuery)}}。{{retryBasisHint}}</p></details>
      <p v-else-if="failedQuery" class="cutting-muted">重试目标：{{targetLabel(failedQuery)}}。{{restartRequired?'原分页依据已失效，重新从第 1 页核对，不再使用旧依据。':failedQuery.expected_token?'保留原分页依据。':'本次没有分页依据，将按原条件从第 1 页重新读取并获取新依据。'}}不应用尚未查询的新输入，不提交业务记录。</p>
      <p v-if="staleResult&&result&&(!firstPageFailed||(!embedded&&result.page>1))" class="cutting-muted" role="status">{{embedded ? `仍显示上次读取的第 ${result.page} 页` : `以下仍为上次成功读取的第 ${result.page} 页结果，尚未取得本次请求的新结果，请勿将其视为已刷新数据。`}}</p>
      <div v-if="!embedded" class="cutting-log-grid" :class="{'cutting-log-grid-selected':evidenceRow}">
        <div ref="resultRegion" class="cutting-log-list" role="region" tabindex="0" aria-label="可追溯操作日志">
          <h2 class="cutting-workbench-panel-title">业务操作与关联记录</h2>
        <article v-for="row in result?.data" :key="rowKey(row)" class="cutting-log-record" :class="{'cutting-log-record-selected':expandedEvidence===rowKey(row)}">
          <time class="cutting-muted" :datetime="row.occurred_at">{{readTimeLabel(row.occurred_at)}}</time>
          <p><strong>{{actions[row.action]??row.action}}</strong><small>{{sources[row.source]??row.source}}</small></p>
          <p><strong>{{row.order_no||row.document_id}}</strong><small v-if="row.order_no&&row.document_id!==row.order_no">{{row.document_id}}</small></p>
          <p class="cutting-log-version"><span>V{{row.version}}</span><small>{{row.actor}}</small></p>
          <div class="cutting-log-actions">
            <button type="button" class="cutting-detail-link" :aria-expanded="expandedEvidence===rowKey(row)"  :aria-controls="expandedEvidence===rowKey(row)?filterId+'-evidence':undefined" @click="selectEvidence(row,$event)">{{expandedEvidence===rowKey(row)?'收起明细':'查看明细'}}</button>
            <RouterLink v-if="!row.price_evidence" :to="link(row)" class="cutting-detail-link">追溯原记录</RouterLink>
          </div>
        </article>
        </div>
        <aside v-if="evidenceRow" :id="filterId+'-evidence'" class="cutting-log-evidence-panel" aria-label="业务依据">
          <div class="cutting-log-evidence-heading">
            <h2 ref="detailTitle" tabindex="-1">{{actions[evidenceRow.action]??evidenceRow.action}}</h2>
            <button type="button" class="cutting-detail-link" @click="closeEvidence">关闭明细</button>
          </div>
          <p><strong>{{evidenceRow.order_no||evidenceRow.document_id}}</strong> · V{{evidenceRow.version}}</p>
          <dl class="cutting-log-facts">
            <dt>业务期间</dt><dd>{{evidenceRow.business_day||evidenceRow.month||'未单独登记'}}</dd>
            <dt>操作人</dt><dd>{{evidenceRow.actor}}</dd>
            <dt>操作时间</dt><dd>{{readTimeLabel(evidenceRow.occurred_at)}}</dd>
            <template v-if="evidenceRow.related_id"><dt>关联原单</dt><dd>{{evidenceRow.related_id}}</dd></template>
          </dl>
          <div v-if="evidenceRow.reason"><h3>业务依据</h3><p>{{evidenceRow.reason}}</p></div>
          <div v-if="evidenceRow.price_evidence" role="region" aria-label="价格确认原记录">
            <p>事件 {{evidenceRow.id}} · 任务 {{evidenceRow.price_evidence.task_id}}</p>
            <p>{{evidenceRow.price_evidence.unit_price}} {{evidenceRow.price_evidence.currency}}／套</p>
            <p>{{evidenceRow.price_evidence.evidence}}</p>
          </div>
          <RouterLink v-else :to="link(evidenceRow)" class="cutting-detail-link">打开原记录</RouterLink>
        </aside>
      </div>
      <div v-else ref="resultRegion" class="cutting-table-scroll" role="region" tabindex="0" aria-label="可追溯操作日志"><table><thead><tr><th>操作时间／业务日期</th><th>来源与操作</th><th>单据／版本</th><th>操作人</th><th>依据与关联</th><th>操作</th></tr></thead><tbody><tr v-for="row in result?.data" :key="`${row.source}:${row.id}:${row.version}`">
        <td>{{new Date(row.occurred_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})}}<br />{{row.business_day||row.month||'未单独登记业务日期'}}</td>
        <td>{{sources[row.source]}}<br />{{actions[row.action]??row.action}}</td><td><strong>{{row.order_no||sources[row.source]}}</strong><br />{{row.document_id}}<br />V{{row.version}}</td><td>{{row.actor}}</td>
        <td>{{row.reason}}<p v-if="row.related_id">关联原单：{{row.related_id}}</p></td><td><details v-if="row.price_evidence"><summary>价格确认原记录</summary><p>事件 {{row.id}} · 任务 {{row.price_evidence.task_id}}</p><p>{{row.price_evidence.unit_price}} {{row.price_evidence.currency}}／套</p><p>{{row.price_evidence.evidence}}</p></details><Button v-else as-child variant="outline" size="sm"><RouterLink :to="link(row)">追溯原记录</RouterLink></Button></td>
      </tr></tbody></table></div>
      <p v-if="result&&!result.total" class="cutting-no-records">当前权限和筛选范围暂无操作记录，可清除筛选后重试。</p>
      <nav v-if="result" class="order-pagination" aria-label="操作日志分页"><span>第 {{result.page}} 页 · 共 {{result.total}} 条</span><Button variant="outline" :disabled="busy||restartRequired||result.page<=1" @click="load(result.page-1)">上一页</Button><Button variant="outline" :disabled="busy||restartRequired||result.page*50>=result.total" @click="load(result.page+1)">下一页</Button></nav>
      <p class="cutting-muted">业务期间按原单业务日期／所属月份筛选；未登记业务期间的资料版本不混入该期间。订单筛选包含有订单依据的结算及付款，整月内部月结请按期间查询。保留系统原始操作人标识与依据；未记录的历史岗位、字段差异或失败尝试不作推断。财务记录仅在获得对应权限后可查。</p>
    </SectionPanel>
  </section>
</template>

<style scoped>
.activity-summary { overflow-wrap: anywhere; }
.activity-summary > summary { cursor: pointer; }
.activity-read-time { white-space: nowrap; }
</style>
