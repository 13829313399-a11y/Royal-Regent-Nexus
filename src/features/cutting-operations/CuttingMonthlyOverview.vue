<script setup lang="ts">
import { watchCuttingWorkspace } from './workspaceRefresh'
import {computed,ref,watch,nextTick,onBeforeUnmount,useId} from 'vue'
import {Button} from '@/components/ui/button'
import SectionPanel from '@/components/common/SectionPanel.vue'
import StatusPill from '@/components/common/StatusPill.vue'
import CuttingReportExport from './CuttingReportExport.vue'
import CuttingReadTarget from './CuttingReadTarget.vue'
import { ChevronRight } from '@lucide/vue'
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
        <div class="monthly-links">
          <button v-for="d in value.domains" :key="d.kind" type="button" :disabled="!d.available"
            :aria-label="(d.available?'办理':'')+names[d.kind]" @click="$emit('open',d.kind,value.month,'')">
            <strong>{{names[d.kind]}} <span v-if="d.available">{{d.count??0}} 份</span></strong>
            <small>{{d.available ? Object.entries(d.states??{}).map(([s,n])=>`${states[s]??s} ${n}`).join(' · ')||'本月尚未编制' : d.reason||'当前不可办理'}}</small>
            <small v-if="d.available && d.count">{{nextStep(d)}}</small>
            <ChevronRight v-if="d.available" :size="16" aria-hidden="true" />
          </button>
          <button v-if="access?.permissions.includes('cost_read')" type="button" @click="$emit('costs')">
            <strong>物料费用</strong><small>当前累计 · 分币种核对</small><ChevronRight :size="16" aria-hidden="true" />
          </button>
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

<style scoped>
.monthly-links { display:grid; gap:8px; grid-template-columns:repeat(auto-fit,minmax(min(100%,210px),1fr)); }
.monthly-links button {
  display:grid; grid-template-columns:minmax(0,1fr) auto; gap:3px 6px; align-items:center;
  padding:10px 12px; text-align:left; border:1px solid var(--border); border-radius:var(--radius);
}
.monthly-links button:enabled:hover { background:var(--accent); border-color:var(--primary); }
.monthly-links button:disabled { color:var(--muted-foreground); }
.monthly-links :is(span,svg) { color:var(--primary); }
.monthly-links svg { grid-area:1 / 2 / 3; }
.monthly-links small { grid-column:1; font-size:13px; color:var(--muted-foreground); overflow-wrap:anywhere; }
@media(min-width:560px) and (max-width:970px) { .monthly-links { grid-template-columns:repeat(2,minmax(0,1fr)); } }
</style>
