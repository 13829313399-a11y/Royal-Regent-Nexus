<script setup lang="ts">
import { watchCuttingWorkspace } from './workspaceRefresh'
import {computed,ref,watch,nextTick,onBeforeUnmount,useId} from 'vue'
import {Button} from '@/components/ui/button'
import SectionPanel from '@/components/common/SectionPanel.vue'
import StatusPill from '@/components/common/StatusPill.vue'
import CuttingReportExport from './CuttingReportExport.vue'
import CuttingReadTarget from './CuttingReadTarget.vue'
import CuttingVisualCard from './CuttingVisualCard.vue'
import {errorMessage,type Access} from './api'
import {businessDay,workspaceApi} from './workspaceApi'
type Domain='period'|'settlement'|'payment'
interface Frozen {kind:Domain;event_id:string;document_id:string;version:number;month:string;valid:boolean;actor:string;date:string}
interface MonthView {month:string;domains:Array<{kind:Domain;available:boolean;reason?:string;states?:Record<string,number>;count?:number}>;frozen:Frozen[]}
const props=defineProps<{access?:Access;exportsOnly?:boolean}>()
const emit=defineEmits<{open:[kind:Domain,month:string,id:string,eventId?:string];loaded:[month:string];costs:[]}>()
const formId=`cutting-monthly-${useId()}`
const month=defineModel<string>('month',{default:businessDay().slice(0,7)})
const value=ref<MonthView>(),busy=ref(false),error=ref('')
const failedRead=ref<{month:string}>(),readingMonth=ref('')
const retryRegion=ref<HTMLElement>(),resultRegion=ref<HTMLElement>()
const focusCleanups=new Set<()=>void>()
const names:Record<Domain,string>={period:'内部月结',settlement:'外发对账与结算',payment:'付款登记与核销'}
const states:Record<string,string>={save:'草稿',submit:'待复核',return:'已退回',lock:'已锁月',reopen:'已反结',confirm:'已复核生效',reverse:'已冲销'}
const domainHints:Record<Domain,string>={period:'核对期初、缺价和完工归属，再提交锁月。',settlement:'按验收合格数量核对外发加工费及应付。',payment:'登记实际付款，按已确认应付办理核销。'}
const frozenVersions=computed(()=>[...(value.value?.frozen??[])].sort((a,b)=>Number(b.valid)-Number(a.valid)))
function nextStep(domain:MonthView['domains'][number]){
  const counts=domain.states??{}
  if(counts.submit)return '本月有待复核单据。'
  if(counts.return||counts.reopen)return '本月有退回或反结记录待重新办理。'
  if(counts.save)return '本月有草稿待提交。'
  if(domain.kind==='period'&&counts.lock)return '本月已锁月，可追溯冻结版本。'
  return domainHints[domain.kind]
}
let generation=0,alive=true
async function load(target=month.value,keyboardRetry=false){
  const ticket=++generation;busy.value=true;readingMonth.value=target;failedRead.value=undefined;error.value='';value.value=undefined
  let restoreFocus=keyboardRetry,succeeded=false
  const cancelFocus=()=>{restoreFocus=false}
  const cancelOnTab=(event:KeyboardEvent)=>{if(event.key==='Tab')cancelFocus()}
  const cleanup=()=>{document.removeEventListener('focusin',cancelFocus);document.removeEventListener('pointerdown',cancelFocus);document.removeEventListener('keydown',cancelOnTab);focusCleanups.delete(cleanup)}
  if(keyboardRetry){document.addEventListener('focusin',cancelFocus);document.addEventListener('pointerdown',cancelFocus);document.addEventListener('keydown',cancelOnTab);focusCleanups.add(cleanup)}
  try{const result=await workspaceApi.monthly(target);if(alive&&ticket===generation){value.value=result;succeeded=true;emit('loaded',target)}}
  catch(e){if(alive&&ticket===generation){error.value=errorMessage(e);const status=(e as {response?:{status?:number}})?.response?.status;if(status!==401&&status!==403)failedRead.value={month:target}}}
  finally{
    if(alive&&ticket===generation){busy.value=false;await nextTick()}
    cleanup()
    if(restoreFocus&&alive&&ticket===generation&&document.activeElement===document.body){
      const destination=succeeded?resultRegion.value:failedRead.value?retryRegion.value?.querySelector<HTMLButtonElement>('button'):undefined
      destination?.focus({preventScroll:true})
    }
  }
}
function retry(event?:MouseEvent){if(failedRead.value&&!busy.value)void load(failedRead.value.month,event?.detail===0&&event.currentTarget===document.activeElement)}
watch([month,()=>[...(props.access?.permissions??[])].sort().join(',')],()=>void load(),{immediate:true});onBeforeUnmount(()=>{alive=false;generation++;for(const cleanup of focusCleanups)cleanup()})
watchCuttingWorkspace(()=>void load())
</script>
<template>
  <div class="cutting-overview">
    <div class="cutting-review-filters cutting-month-toolbar"><form class="order-toolbar cutting-compact-query" @submit.prevent="load()"><label :for="`${formId}-month`">核对月份<input aria-label="核对月份" :id="`${formId}-month`" name="month" v-model="month" type="month" min="2000-01" :max="businessDay().slice(0,7)" required /></label><Button :disabled="busy">{{exportsOnly?'查询／刷新':'刷新月结总览'}}</Button></form><slot v-if="!exportsOnly" name="basis" /></div>
    <p v-if="busy" role="status">正在读取 {{readingMonth}} 月结进度…</p><p v-if="error" role="alert">{{error}}</p>
    <div v-if="failedRead" ref="retryRegion"><CuttingReadTarget :target="failedRead" :label="exportsOnly?'冻结报表列表':'月结进度'" retry-label="按原月份重试" :disabled="busy" readable @retry="retry" /></div>
    <div v-if="value||(!exportsOnly&&$slots.lookup)" ref="resultRegion" class="cutting-overview" role="region" tabindex="-1" :aria-label="exportsOnly?'冻结报表读取结果':'月结总览读取结果'">
      <SectionPanel v-if="value&&!exportsOnly" title="月结办理与核对" :subtitle="`${value.month} · 单据当前状态`" class="cutting-content-panel">
        <div class="cutting-month-cards">
          <CuttingVisualCard v-for="d in value.domains" :key="d.kind" :title="names[d.kind]" :eyebrow="value.month" :detail-label="d.available?`查看${names[d.kind]}`:'当前不可办理'" :unavailable="!d.available" @detail="d.available&&$emit('open',d.kind,value.month,'')">
            <template v-if="d.available">
              <ul v-if="d.count" class="cutting-month-state" :aria-label="`${names[d.kind]}单据状态`">
                <li v-for="(count,state) in d.states" :key="state" :class="{'cutting-month-state-attention':['submit','return','reopen'].includes(String(state))}">{{states[state]??state}} <strong>{{count}}</strong></li>
              </ul>
              <p v-else class="cutting-muted">本月暂无单据</p>
              <p class="cutting-muted">{{nextStep(d)}}</p>
            </template>
            <p v-else class="cutting-muted">{{d.reason||'当前不可办理'}}</p>
          </CuttingVisualCard>
          <CuttingVisualCard v-if="access?.permissions.includes('cost_read')" title="物料费用" detail-label="查看物料费用" @detail="$emit('costs')"><p class="cutting-muted">按原实发与批次成本核对，历史金额见月度订单核对。</p></CuttingVisualCard>
        </div>
        <p class="cutting-muted">内部月结按裁床部整月锁定。外发对账提交后占用验收数量，付款待复核时占用可核销金额。</p>
      </SectionPanel>
      <div :class="{'cutting-month-columns':!exportsOnly&&$slots.lookup}">
        <div v-if="$slots.lookup" v-show="!exportsOnly" class="cutting-overview">
          <slot name="lookup" />
        </div>
        <SectionPanel v-if="value" :title="exportsOnly?'冻结报表与版本导出':'本月冻结记录'" :subtitle="value.month" class="cutting-content-panel">
        <p class="cutting-muted">导出读取对应不可变快照。历史已失效版本仅供追溯，不计入当前有效月结、应付或已付。</p>
        <article v-for="row in frozenVersions" :key="row.event_id" class="cutting-review-card">
          <div class="cutting-review-card-heading">
            <h3>{{names[row.kind]}} · V{{row.version}}</h3>
            <StatusPill :label="row.valid?'当前有效冻结版本':'历史已失效版本'" compact />
          </div>
          <p class="cutting-muted">单据 {{row.document_id}} · {{row.actor}} · {{row.date}}</p>
          <Button variant="outline" size="sm" @click="$emit('open',row.kind,row.month,row.document_id,row.event_id)">查看冻结依据</Button>
          <CuttingReportExport v-if="exportsOnly&&access&&row.kind!=='payment'" :selection="{kind:row.kind,month:row.month,event_id:row.event_id,document_id:row.kind==='period'?undefined:row.document_id}" :access="access" />
        </article>
        <p v-if="!value.frozen.length" class="cutting-no-records">本月暂无当前权限可查看的冻结版本。</p>
      </SectionPanel>
      </div>
      <SectionPanel v-if="value&&exportsOnly&&access?.permissions.includes('payment_read')" title="付款登记与当前未付余额" class="cutting-content-panel">
        <p>此表按当前全量有效付款及余额导出，不作为历史时点冻结余额。单笔历史付款请在上方查看原版本。</p>
        <CuttingReportExport :selection="{kind:'payments',month:value.month}" :access="access" />
      </SectionPanel>
    </div>
  </div>
</template>
