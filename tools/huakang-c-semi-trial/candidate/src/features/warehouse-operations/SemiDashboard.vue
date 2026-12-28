<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { PackageCheck, PackageOpen, Truck, TriangleAlert, Wrench, PackageX } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import WarehouseDashboard from '@/features/warehouse-foundation/WarehouseDashboard.vue'
import { warehouseOperationsApi, type WarehouseOperationsWorkspace, type WarehouseDocument } from '@/api/warehouseOperations'
import { useAuthStore } from '@/stores/auth'
import { getApiErrorMessage } from '@/lib/http'
import { WAREHOUSE_FACTORY, WAREHOUSE_HOME } from './navigation'
import { pendingHandoffQuantity, hasProcessingFollowup, sumQuantities } from './operations'
import { semiBusinessRoute } from './semiWorkspaceHelpers'
import { semiVoucher } from './semiPresentation'

const route = useRoute()
const auth = useAuthStore()
const workspace = ref<WarehouseOperationsWorkspace>()
const error = ref('')
const loading = ref(false)
const updatedAt = ref('')
let generation = 0

function link(section: string, view: string, query: Record<string, string> = {}) {
  return { path: `${WAREHOUSE_HOME}/semi-finished-warehouse/${section}`, query: { factory: WAREHOUSE_FACTORY, view, ...query } }
}

type DashboardLine = { id: string; title: string; source: string; party: string; quantity: string; to: ReturnType<typeof link> }
const filter = ref('')
const dashboardRoot=ref<HTMLElement>()
const rememberedKey='semi-dashboard-return-huakang-c'
function remember(panel:string,line='',event?:MouseEvent) {
  const root=dashboardRoot.value;if(!root)return
  const lists=[...root.querySelectorAll<HTMLElement>('[data-todo-panel] .semi-overview-list')]
  const positions=Object.fromEntries(lists.map(el=>[el.closest<HTMLElement>('[data-todo-panel]')?.dataset.todoPanel||'',el.scrollTop]))
  try{sessionStorage.setItem(rememberedKey,JSON.stringify({owner:auth.currentUser?.id,filter:filter.value,positions,panel,line,focus:document.activeElement===event?.currentTarget}))}catch{}
}
async function restoreRemembered(){
  try{
    const saved=JSON.parse(sessionStorage.getItem(rememberedKey)||'null')
    if(!saved)return
    sessionStorage.removeItem(rememberedKey)
    if(saved.owner!==auth.currentUser?.id)return
    filter.value=saved.filter||'';await nextTick()
    const root=dashboardRoot.value
    for(const el of root?.querySelectorAll<HTMLElement>('[data-todo-panel] .semi-overview-list')??[])el.scrollTop=Number(saved.positions?.[el.closest<HTMLElement>('[data-todo-panel]')?.dataset.todoPanel||'']||0)
    if(saved.focus){
      const anchor=[...root?.querySelectorAll<HTMLElement>('[data-todo-focus]')??[]].find(el=>el.dataset.todoFocus===saved.panel+'/'+saved.line)
      anchor?.focus({preventScroll:true})
    }
  }catch{}
}
function visibleLines(lines: DashboardLine[]) {
  const terms = filter.value.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean)
  return lines.filter(line => terms.every(term => [line.title,line.source,line.party,line.quantity].join(' ').toLocaleLowerCase().includes(term)))
}
const panels = computed(() => {
  const w = workspace.value
  const docs = new Map((w?.documents ?? []).map(row => [row.id,row]))
  function docLine(row: WarehouseDocument, quantity: string, to: ReturnType<typeof link> | undefined = semiBusinessRoute(row, docs)): DashboardLine {
    return { id:row.id,title:[row.data.item_name,row.data.item_code,row.data.part].filter(Boolean).join(' · '),
      source:[semiVoucher(row.data.source_no),row.data.source_line,row.data.production_no].filter(Boolean).join(' / '),
      party:row.data.counterparty || row.data.processor_name || '',quantity,
      to: to ?? link('receipts','processing',{record:row.id}) }
  }
  const releases = (field: 'pending_receipt'|'extra_received') => w?.order_progress?.flatMap(row => {
    const source=docs.get(row.release_id)
    return source && Number(row[field])>0 ? [docLine(source,row[field]+' '+source.data.unit,
      link('receipts','pending',{release:source.id,...(field==='extra_received'?{receipt_progress:'extra'}:{})}))] : []
  })
  const sent = (kind: string) => w?.documents.filter(row=>row.kind===kind && pendingHandoffQuantity(row))
    .map(row=>docLine(row,pendingHandoffQuantity(row)+' '+row.data.unit))
  const processingGroups = new Map<string,WarehouseDocument[]>()
  for (const row of w?.documents.filter(hasProcessingFollowup) ?? []) {
    const id = row.data.task_id || row.id
    processingGroups.set(id,[...(processingGroups.get(id)??[]),row])
  }
  const processing = w && [...processingGroups].map(([id,rows])=>{
    const task = docs.get(id)
    const head = task ?? rows[0]!
    const quantities = new Map<string,string[]>()
    for(const row of rows) {
      const value=pendingHandoffQuantity(row)
      if(value) quantities.set(row.data.unit,[...(quantities.get(row.data.unit)??[]),value])
    }
    const input = [...quantities].map(([unit,values])=>sumQuantities(values)+' '+unit).join('、') || '0（投入已核清）'
    const output = rows.find(row=>Number(row.task_pending_output_quantity)>0)?.task_pending_output_quantity ?? '0'
    return docLine(head,'待核 '+input+'；待回 '+output+' '+(task?.data.unit??''),
      task ? link('receipts','processing',{processing_lane:'tasks',record:task.id}) : semiBusinessRoute(head,docs))
  })
  const defects = w?.stock.filter(row=>row.batch_bucket==='DEFECT_PENDING' && Number(row.quantity)>0).map(row=>({
    id:row.id,title:row.item_name+' · '+row.item_code,source:[semiVoucher(row.source_no),row.lot,row.location_label].filter(Boolean).join(' / '),
    party:row.counterparty,quantity:row.quantity+' '+row.unit,to:link('exceptions','rework',{batch:row.id})}))
  return [
    { title:'待收货',action:'查看放产',icon:PackageOpen,rows:releases('pending_receipt'),unit:'项',empty:'放产明细已收齐',to:link('receipts','pending') },
    { title:'加工在外',action:'查看任务',icon:Truck,rows:processing,unit:'任务',empty:'待核销投入及待回产出已结清或结案',to:link('receipts','processing',{followup:'pending'}) },
    { title:'包装待签收',action:'查看交接',icon:PackageCheck,rows:sent('PACK_SEND'),unit:'笔',empty:'包装交接均已结清',to:link('inventory','packaging',{followup:'pending'}) },
    { title:'实收超计划',action:'核对超收',icon:TriangleAlert,rows:releases('extra_received'),unit:'项',empty:'当前实收均在计划内',attention:true,to:link('receipts','pending',{receipt_progress:'extra'}) },
    { title:'待处理不良',action:'查看不良批',icon:PackageX,rows:defects,unit:'批',empty:'仓内没有待处理不良',attention:true,to:link('exceptions','rework') },
    { title:'返修在外',action:'查看送修',icon:Wrench,rows:sent('REWORK_SEND'),unit:'笔',empty:'送修交接均已结清',to:link('exceptions','rework',{rework_lane:'sends',followup:'pending'}) },
  ]
})

async function load(reset = false) {
  const ticket = ++generation
  if (reset) { workspace.value = undefined; updatedAt.value = ''; filter.value = '' }
  error.value = ''
  if (route.query.factory !== WAREHOUSE_FACTORY) { loading.value = false; return }
  loading.value = true
  try {
    const result = await warehouseOperationsApi.workspace('semi', false, true)
    if (ticket !== generation) return
    workspace.value = result
    if(reset)void restoreRemembered()
    updatedAt.value = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit' }).format(new Date())
  } catch (failure) {
    if (ticket !== generation) return
    workspace.value = undefined; updatedAt.value = ''; error.value = getApiErrorMessage(failure)
  } finally { if (ticket === generation) loading.value = false }
}

function refreshWhenVisible() {
  if (!loading.value && document.visibilityState === 'visible') void load()
}
watch(() => [route.query.factory, auth.currentUser?.id, auth.authorizationVersion], () => load(true), { immediate: true })
let timer: number | undefined
onMounted(() => {
  window.addEventListener('focus', refreshWhenVisible)
  document.addEventListener('visibilitychange', refreshWhenVisible)
  timer = window.setInterval(refreshWhenVisible, 60_000)
})
onBeforeUnmount(() => {
  generation++
  window.clearInterval(timer)
  window.removeEventListener('focus', refreshWhenVisible)
  document.removeEventListener('visibilitychange', refreshWhenVisible)
})
</script>

<template>
  <div ref="dashboardRoot"><WarehouseDashboard class="semi-dashboard" subtitle="华康 C · 半成品仓" :loading="loading" :updated-at="updatedAt" :error="error" @refresh="load()">
    <template #primary><Button as-child><RouterLink :to="link('receipts', 'pending', { receipt_progress: 'all' })">放产追货</RouterLink></Button></template>
    <template #todos>
      <div class="semi-dashboard-filter">
        <label>筛待办明细 <input v-model="filter" type="search" placeholder="原单、产品、对方" aria-label="筛待办明细" /></label>
        <Button v-if="filter" variant="ghost" size="sm" @click="filter=''">清空筛选</Button>
      </div>
      <article v-for="panel in panels" :key="panel.title" class="semi-overview-panel" :data-todo-panel="panel.title" :class="{attention:panel.attention&&panel.rows?.length}">
        <RouterLink :to="panel.to" class="semi-overview-card" :class="{quiet:panel.rows?.length===0}" :data-todo-focus="panel.title+'/'" @click="remember(panel.title,'',$event)">
          <span class="semi-overview-title"><component :is="panel.icon" :size="18" aria-hidden="true" />{{ panel.title }}</span>
          <strong>{{ panel.rows?.length ?? '—' }}<small>{{ panel.unit }}</small></strong>
          <span class="semi-overview-all">查看全部 ↗</span>
          <span v-if="!panel.rows?.length" class="semi-overview-hint">{{ panel.rows===undefined ? loading?'正在读取…':'进度暂不可用' : panel.empty }}</span>
        </RouterLink>
        <ul v-if="panel.rows?.length" class="semi-overview-list" :aria-label="panel.title+'明细'" tabindex="0">
          <li v-for="line in visibleLines(panel.rows)" :key="line.id">
            <div><strong>{{line.title}}</strong><small>{{line.source}}</small><small v-if="line.party">{{line.party}}</small></div>
            <span class="semi-overview-quantity">{{line.quantity}}</span>
            <RouterLink :to="line.to" :aria-label="'查看原单 '+line.source" :data-todo-focus="panel.title+'/'+line.id" @click="remember(panel.title,line.id,$event)">{{panel.action}}</RouterLink>
          </li>
          <li v-if="!visibleLines(panel.rows).length" class="semi-overview-hint">没有匹配明细，请清空筛选。</li>
        </ul>
      </article>
    </template>
    <slot />
  </WarehouseDashboard></div>
</template>
