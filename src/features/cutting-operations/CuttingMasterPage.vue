<script setup lang="ts">
import StatusPill from '@/components/common/StatusPill.vue'
import PageHeader from '@/components/common/PageHeader.vue'
import { Button } from '@/components/ui/button'
import { computed, inject, nextTick, onMounted, onBeforeUnmount, reactive, ref, useId, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, routeLocationKey, RouterLink } from 'vue-router'
import { getActivePinia } from 'pinia'
import { useAuthStore } from '@/stores/auth'
import { cuttingApi, errorMessage, type Access, type Kind, type MasterRecord, type MaterialData, type ResourceData, type BomData, type SaveCommand, type StateCommand } from './api'
import CuttingCalendarEditor from './CuttingCalendarEditor.vue'
import CuttingBomImport from './CuttingBomImport.vue'
import { CUTTING_FACTORY } from './navigation'
import { X } from '@lucide/vue'
import { workspaceApi } from './workspaceApi'
const pinia=getActivePinia()
const auth=pinia?useAuthStore(pinia):undefined
const canReadEngineering=computed(()=>auth?.canAny(['engineering_bom:read'],CUTTING_FACTORY,'engineering')===true)
function engineeringLink(source:NonNullable<BomData['engineering_source']>){
  return {path:'/modules/engineering/bom',query:{factory:CUTTING_FACTORY,source_bom:source.bom_id,source_version:String(source.version)}}
}
const masterStats=ref<{bom:number;draft:number;material:number;resource:number}>()
const statsError=ref('')
const calendarView=ref(false)
const queryId=`cutting-master-query-${useId()}`
const route=inject(routeLocationKey,undefined)
async function loadStats(){
  const ticket=generation
  try{const value=await workspaceApi.masters();if(alive&&ticket===generation){masterStats.value=value;statsError.value=''}}
  catch(e){if(alive&&ticket===generation){masterStats.value=undefined;statsError.value=errorMessage(e)}}
}
let linkedGeneration=0
async function openLinkedMaster(){
  const linkedTicket=++linkedGeneration
  const id=route?.query.master_id
  if(typeof id!=='string'||!available.value)return
  const rawVersion=route?.query.master_version
  const version=typeof rawVersion==='string'&&/^[1-9]\d*$/.test(rawVersion)?Number(rawVersion):undefined
  if(rawVersion!==undefined&&(!Number.isSafeInteger(version)||!version)){error.value='指定资料版本无效，请从操作日志重新定位。';return}
  const ticket=generation
  try{const value=await cuttingApi.versions(id);if(!alive||ticket!==generation||linkedTicket!==linkedGeneration||id!==route?.query.master_id)return
    const row=value.data[0];if(!row){error.value='未找到关联的基础资料，请核对原记录。';return}
    editor.value=false;transition.value=null
    kind.value=row.kind;records.value=[row];total.value=1;page.value=1;calendarView.value=false
    await showHistory(row,1,version)
  }catch(e){if(alive&&ticket===generation&&linkedTicket===linkedGeneration)error.value=errorMessage(e)}
}
function showCalendar(){
  if(!permitDiscard())return
  linkedGeneration++
  if(kind.value!=='resource'){switchKind('resource')}
  else {editor.value=false;transition.value=null;closeHistory()}
  calendarView.value=true
}

const access = ref<Access | null>(null)
const loading = ref(true), saving = ref(false), editor = ref(false)
const error = ref(''), notice = ref(''), query = ref(''), code = ref(''), reason = ref('')
const kind = ref<Kind>('bom'), records = ref<MasterRecord[]>([]), editing = ref<MasterRecord | null>(null)
const page = ref(1), total = ref(0)
const appliedQuery=ref('')
const material = reactive<MaterialData>({ name: '', category: 'fabric', unit: '', specification: '', color: '', source_reference: '' })
const resource = reactive<ResourceData & { calendar: import('./api').WorkCalendarData | null }>({ name: '', execution: 'internal', process: 'cutting', contact: '', source_reference: '', calendar: null })
const bom = reactive<BomData>({ name: '', item_no: '', style: '', color: '', source_reference: '', parts: [], requirements: [] })
const materialQuery = ref(''), selectedMaterial = ref(''), materialOptions = ref<MasterRecord[]>([])
const materialPage = ref(1), materialTotal = ref(0)
const materialReferences = reactive<Record<string, { code: string; name: string }>>({})
const history = ref<MasterRecord | null>(null), historyRows = ref<MasterRecord[]>([])
const historyPage = ref(1), historyTotal = ref(0), historyBusy = ref(false)
const historyFocus=ref<number>()
const transition = ref<MasterRecord | null>(null), transitionReason = ref('')
type Pending = { type: 'save'; body: SaveCommand; id?: string } | { type: 'state'; body: StateCommand; id: string }
const pending = ref<Pending | null>(null)
const pendingUncertain = ref(false), needsLogin = ref(false)
const bomImport = ref<InstanceType<typeof CuttingBomImport>>()
const editorBaseline = ref('')
const editorSnapshot = () => JSON.stringify({ code: code.value, reason: reason.value, data: kind.value === 'material' ? material : kind.value === 'resource' ? resource : bom })
const dirty = computed(() => (editor.value && editorSnapshot() !== editorBaseline.value) || (!!transition.value && !!transitionReason.value))
let generation = 0, materialGeneration = 0, historyGeneration = 0, alive = true
function closeHistory() { historyGeneration++; history.value = null; historyRows.value = []; historyBusy.value = false;historyFocus.value=undefined }
function resetMaterialSearch() {
  materialGeneration++
  materialOptions.value = []; selectedMaterial.value = ''; materialPage.value = 1; materialTotal.value = 0
}
watch([materialQuery, editor, kind], resetMaterialSearch, { flush: 'sync' })
function permitDiscard() {
  if (saving.value || pending.value) {
    error.value = saving.value ? '正在保存，请等待结果后再离开。' : '保存结果尚未确认，请先“重试原操作”确认结果后再离开。'
    return false
  }
  return (!dirty.value || window.confirm('有尚未保存的内容，离开将放弃这些内容。确定继续？'))
    && (bomImport.value?.discard() ?? true)
}
onBeforeRouteLeave(permitDiscard)
if(route){
  onBeforeRouteUpdate(permitDiscard)
  watch(()=>[route.query.master_id,route.query.master_version],()=>{closeHistory();void openLinkedMaster()})
}
function beforeUnload(event: BeforeUnloadEvent) {
  if (!dirty.value && !saving.value && !pending.value) return
  event.preventDefault()
  event.returnValue = ''
}
onMounted(() => window.addEventListener('beforeunload', beforeUnload))
onBeforeUnmount(() => {
  alive = false; generation++; materialGeneration++; historyGeneration++
  window.removeEventListener('beforeunload', beforeUnload)
})
const available = computed(() => access.value?.enabled && access.value?.schema_ready)
const can = (action: string) => access.value?.permissions.includes(action) ?? false
const canEdit = computed(() => can(kind.value === 'bom' ? 'bom_write' : 'master_write'))
const labels: Record<Kind, string> = { bom: '产品与配套 BOM', material: '物料与单位', resource: '本厂与外发资源' }
const dialog = ref<HTMLDialogElement>()
const dialogOpen = computed(() => !!(available.value && (editor.value || transition.value || history.value)))
const dialogTitle = computed(() => {
  if (history.value) return history.value.code + ' · 版本记录'
  if (transition.value) return (transition.value.kind === 'bom' ? '确认发布 BOM' : '确认变更资料状态') + ' · ' + transition.value.code
  return (editing.value ? '编辑' : '新增') + (calendarView.value ? '工作日历' : labels[kind.value])
})
function canEditRow(row: MasterRecord) {
  return canEdit.value && row.status !== 'inactive' && !(row.data as BomData).engineering_source
}
function dismissDialog() {
  if (history.value) { closeHistory(); error.value = ''; return }
  if (transition.value) closeTransition()
  else closeEditor()
}
let previousFocus: HTMLElement | null = null
watch(dialogOpen, open => {
  if (!open) return
  previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
  dialog.value?.showModal?.()
}, { flush:'post' })
function releaseDialog() {
  dialog.value?.close?.()
  const target = previousFocus
  previousFocus = null
  void nextTick(() => {
    if (!alive || dialogOpen.value) return
    if (target?.isConnected && !target.matches(':disabled')) target.focus({preventScroll:true})
    else document.getElementById(queryId)?.focus({preventScroll:true})
  })
}
watch(history, async () => {
  await nextTick()
  dialog.value?.querySelector<HTMLElement>('h2')?.focus({preventScroll:true})
  dialog.value?.querySelector('.master-body')?.scrollTo?.({top:0})
})
const statuses = { active: '有效', inactive: '停用', draft: '草稿', published: '已发布' }
const fieldLabels: Record<string, string> = { name: '名称', category: '类别', unit: '单位', specification: '规格', color: '颜色', source_reference: '来源', execution: '执行方式', process: '工序', contact: '联系资料', calendar: '工作日历', preparation_workdays: '默认供数准备工作日' }
const valueLabels: Record<string, string> = { fabric: '布料', accessory: '辅料', internal: '本厂', outsourced: '外发', cutting: '裁剪' }
const businessTime = (value: string) => new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' }).format(new Date(value))

async function load(apply=false) {
  if (bomImport.value?.unsettled) return
  linkedGeneration++
  if(apply){appliedQuery.value=query.value;page.value=1}
  const request = ++generation
  loading.value = true; error.value = ''; records.value = []
  try {
    const rights = await cuttingApi.access()
    if (!alive || request !== generation) return
    access.value = rights
    if (!rights.enabled || !rights.schema_ready) return
    const result = await cuttingApi.list(kind.value, page.value, appliedQuery.value)
    if (!alive || request !== generation) return
    records.value = result.data; total.value = result.total
    void loadStats()
  } catch (e) { if (alive && request === generation) { access.value = null; error.value = errorMessage(e) } }
  finally { if (alive && request === generation) loading.value = false }
}
function showImportedBom(record?: MasterRecord) {
  query.value = record?.code ?? 'KD-'
  void load(true)
}
onMounted(async()=>{await load();await openLinkedMaster()})
function switchKind(next: Kind) {
  if ((next === kind.value&&!calendarView.value) || !permitDiscard()) return
  calendarView.value=false
  closeHistory(); kind.value = next; page.value = 1; query.value = ''; appliedQuery.value='';editor.value = false; transition.value = null; notice.value = ''; void load()
}
function openEditor(record?: MasterRecord) {
  if (!canEdit.value || (record && !canEditRow(record)) || !permitDiscard()) return
  linkedGeneration++
  transition.value = null; resetMaterialSearch()
  editing.value = record ?? null; code.value = record?.code ?? ''; reason.value = ''; error.value = ''; notice.value = ''
  materialOptions.value = []; selectedMaterial.value = ''; materialQuery.value = ''
  Object.assign(material, { name: '', category: 'fabric', unit: '', specification: '', color: '', source_reference: '' })
  Object.assign(resource, { name: '', execution: 'internal', process: 'cutting', contact: '', source_reference: '', calendar: null, preparation_workdays: 3 })
  Object.assign(bom, { name: '', item_no: '', style: '', color: '', source_reference: '', parts: [], requirements: [] })
  if (record) Object.assign(kind.value === 'material' ? material : kind.value === 'resource' ? resource : bom, JSON.parse(JSON.stringify(record.data)))
  Object.assign(materialReferences, record?.material_references ?? {})
  editorBaseline.value = editorSnapshot()
  editor.value = true
}
function closeEditor() {
  if (permitDiscard()) { editor.value = false; error.value = '' }
}
function openTransition(record: MasterRecord) {
  if (!permitDiscard()) return
  linkedGeneration++
  error.value = ''; notice.value = ''; editor.value = false; transition.value = record; transitionReason.value = ''
}
function closeTransition() {
  if (permitDiscard()) { transition.value = null; error.value = '' }
}
async function findMaterials(nextPage = 1) {
  resetMaterialSearch()
  const request = materialGeneration
  const current = () => alive && editor.value && kind.value === 'bom' && request === materialGeneration
  try {
    const result = await cuttingApi.list('material', nextPage, materialQuery.value)
    if (!current()) return
    materialPage.value = nextPage; materialTotal.value = result.total
    materialOptions.value = result.data.filter(row => row.status === 'active'); selectedMaterial.value = ''
    for (const row of result.data) materialReferences[`${row.id}:${row.version}`] = { code: row.code, name: row.data.name }
  } catch (e) { if (current()) error.value = errorMessage(e) }
}
function addMaterial() {
  const selected = materialOptions.value.find(row => row.id === selectedMaterial.value)
  if (!selected) return
  const data = selected.data as MaterialData
  bom.requirements.push({ material_id: selected.id, material_version: selected.version, part_codes: [], quantity_per_set: '', unit: data.unit, required_for_cutting: true, stage: '裁剪', note: '' })
}
function materialLabel(id: string, version: number) {
  const option = materialReferences[`${id}:${version}`]
  return option ? `${option.code} · ${option.name} / V${version}` : `物料资料待核对 / V${version}`
}
function submit() {
  if (saving.value || pending.value) return
  pendingUncertain.value = false; needsLogin.value = false
  const data = kind.value === 'material' ? material : kind.value === 'resource' ? resource : bom
  pending.value = { type: 'save', id: editing.value?.id, body: JSON.parse(JSON.stringify({ factory_id: CUTTING_FACTORY, operation_id: crypto.randomUUID(), expected_version: editing.value?.version ?? 0, reason: reason.value, kind: kind.value, code: code.value, data })) }
  void executePending()
}
function confirmTransition() {
  if (saving.value || pending.value) return
  const record = transition.value
  if (!record || (record.kind === 'bom' ? !can('bom_publish') || record.status !== 'draft' || (record.data as BomData).engineering_source : !canEdit.value)) return
  pendingUncertain.value = false; needsLogin.value = false
  pending.value = { type: 'state', id: record.id, body: { factory_id: CUTTING_FACTORY, operation_id: crypto.randomUUID(), expected_version: record.version, reason: transitionReason.value, status: record.kind === 'bom' ? 'published' : record.status === 'active' ? 'inactive' : 'active' } }
  void executePending()
}
async function executePending() {
  if (!pending.value || saving.value) return
  saving.value = true; error.value = ''; notice.value = ''
  const command = pending.value
  try {
    const saved = command.type === 'save' ? await cuttingApi.save(command.body, command.id) : await cuttingApi.state(command.id, command.body)
    if (!alive) return
    pending.value = null; pendingUncertain.value = false; needsLogin.value = false
    editor.value = false; transition.value = null; history.value = null
    notice.value = `已保存 ${saved.code}，版本 V${saved.version}（${statuses[saved.status]}）。`
    await load()
  } catch (e) {
    if (!alive) return
    const status = (e as { response?: { status?: number } })?.response?.status
    error.value = errorMessage(e)
    // A retry rejection cannot establish whether an earlier timed-out attempt committed.
    if (status && status < 500 && status !== 408 && !pendingUncertain.value) pending.value = null
    else {
      pendingUncertain.value = true
      error.value += ' 保存结果尚未确认，请使用“重试原操作”，不要另建记录。'
    }
    if (status === 401 || status === 403) { access.value = null; records.value = []; editor.value = false; transition.value = null; history.value = null }
    if (status === 401 && pending.value) {
      needsLogin.value = true
      error.value += ' 请在新标签页重新登录，再返回此页重试原操作。'
    }
  } finally { saving.value = false }
}
async function showHistory(record: MasterRecord, nextPage = 1, focusVersion?:number) {
  if (saving.value || pending.value) return
  const request = ++historyGeneration
  const current = () => alive && request === historyGeneration && history.value?.id === record.id
  history.value = record; historyRows.value = []; historyBusy.value = true; historyFocus.value=focusVersion;error.value = ''
  try {
    const result = await cuttingApi.versions(record.id, nextPage, focusVersion)
    if (!current()) return
    historyRows.value = result.data; historyPage.value = result.page; historyTotal.value = result.total
    if(focusVersion&&!result.data.some(row=>row.version===focusVersion))error.value=`未找到指定历史版本 V${focusVersion}，请核对原日志。`
    for (const row of result.data) Object.assign(materialReferences, row.material_references ?? {})
    if(focusVersion){await nextTick();if(current())document.getElementById(`cutting-master-version-${focusVersion}`)?.scrollIntoView?.({block:'nearest'})}
  } catch (e) { if (current()) error.value = errorMessage(e) }
  finally { if (current()) historyBusy.value = false }
}
function parts(data: MasterRecord['data']) { return (data as BomData).parts ?? [] }
function requirements(data: MasterRecord['data']) { return (data as BomData).requirements ?? [] }
</script>

<template>
  <section class="cutting-page cutting-review-page cutting-master">
    <div class="master-heading">
      <PageHeader title="基础资料" />
      <nav class="master-tabs" aria-label="基础资料分类">
        <Button variant="ghost" v-for="(label, key) in labels" :key="key" :aria-label="label" :disabled="saving || !!pending"
          :aria-description="available && masterStats ? (key==='bom'?'总数 ':'有效数 ')+masterStats[key] : undefined"
          :aria-pressed="kind === key && !calendarView" @click="switchKind(key)">
          <span>{{ label }}</span><b v-if="available && masterStats" aria-hidden="true">{{masterStats[key]}}</b>
        </Button>
        <Button variant="ghost" :disabled="saving||!!pending" :aria-pressed="calendarView" @click="showCalendar">工作日历</Button>
      </nav>
    </div>
    <p v-if="error && !dialogOpen" role="alert" class="cutting-error">{{ error }}</p><p v-if="notice" role="status">{{ notice }}</p>
    <Button variant="outline" v-if="pending && !dialogOpen" type="button" :disabled="saving" @click="executePending">重试原操作</Button>
    <a v-if="pending && needsLogin" href="/login" target="_blank" rel="noopener noreferrer">在新标签页重新登录</a>
    <div v-if="available&&!loading" class="master-controls">
      <form @submit.prevent="load(true)">
        <label class="sr-only" :for="queryId">编码／名称／货号</label>
        <input :id="queryId" v-model="query" name="q" maxlength="80" placeholder="编码 / 名称 / 货号" />
        <Button :disabled="saving || !!pending">查询</Button>
      </form>
      <Button v-if="canEdit" :disabled="saving || !!pending" type="button" variant="outline" @click="openEditor()">新增资料</Button>
      <span v-else>当前为只读</span>
        <Button v-if="kind==='bom'&&canReadEngineering" as-child variant="outline" class="cutting-master-engineering">
          <RouterLink :to="{path:'/modules/engineering/bom',query:{factory:CUTTING_FACTORY}}">前往工程 BOM</RouterLink>
        </Button>
      <span v-if="kind==='bom' && masterStats?.draft" class="master-drafts">待发布 {{masterStats.draft}} 项</span>
    </div>
    <CuttingBomImport v-if="available && kind === 'bom' && canEdit && !pending"
      ref="bomImport" @imported="showImportedBom" @batch-imported="showImportedBom()" />
    <p v-if="available && statsError" role="alert">统计暂不可用：{{statsError}}</p>
    <section class="master-results" :aria-label="calendarView?'工作日历':labels[kind]">
      <p v-if="calendarView" class="cutting-notice">默认周一至周六工作。调整日历后请复核关联计划。</p><p v-if="loading" role="status" class="cutting-master-message">正在读取基础资料…</p>
      <div v-else-if="!available" class="cutting-master-message"><p>{{ access ? '基础资料尚未启用，请由管理员完成迁移与启用。' : '基础资料暂不可读取，请检查账号权限或服务状态。' }}</p><Button variant="outline" type="button" @click="load()">重新检查</Button></div>
      <template v-else>
        <div class="cutting-table-scroll" tabindex="0" role="region" aria-label="业务明细，可横向滚动"><table><thead><tr><th>编码</th><th>名称</th><th>{{calendarView?'工作周／例外':kind==='bom'?'货号／款式／配套':kind==='material'?'规格／颜色／单位':'执行方式／准备周期'}}</th><th>版本</th><th>状态</th><th>操作</th></tr></thead><tbody>
          <tr v-for="row in records" :key="row.id"><td>{{ row.code }}</td><td>{{ row.data.name }}<p v-if="(row.data as BomData).engineering_source" class="cutting-muted">工程来源 V{{ (row.data as BomData).engineering_source?.version }}
            <RouterLink v-if="canReadEngineering && 'engineering_source' in row.data && row.data.engineering_source" class="cutting-detail-link" :to="engineeringLink(row.data.engineering_source)">查看工程版本</RouterLink></p></td><td>
            <template v-if="calendarView&&'execution' in row.data">{{row.data.calendar?row.data.calendar.weekdays.map(d=>'周'+['一','二','三','四','五','六','日'][d-1]).join('、'):'默认周一至周六'}}<br />{{row.data.calendar?.exceptions.length??0}} 个例外日期 · 准备 {{row.data.preparation_workdays??3}} 个工作日</template>
            <template v-else-if="'parts' in row.data">{{row.data.item_no}}<br />{{row.data.style}} / {{row.data.color}}<br />{{row.data.parts.length}} 种裁片 · {{row.data.requirements.filter(r=>r.required_for_cutting).length}} 项裁剪必需料</template>
            <template v-else-if="'unit' in row.data">{{[row.data.specification,row.data.color,row.data.unit].filter(Boolean).join(' / ')}}</template>
            <template v-else-if="'execution' in row.data">{{row.data.execution==='internal'?'本厂裁剪':'外发裁剪'}}<br />准备 {{row.data.preparation_workdays??3}} 个工作日</template>
          </td><td>V{{ row.version }}</td><td><StatusPill :label="statuses[row.status]" class="whitespace-nowrap" compact /></td><td><div class="cutting-master-actions">
            <Button size="sm" :variant="canEditRow(row)?'default':'outline'" :disabled="saving || !!pending"
              aria-haspopup="dialog" @click="canEditRow(row)?openEditor(row):showHistory(row)">{{canEditRow(row)?'编辑':'查看'}}</Button>
            <Button variant="ghost" size="sm" v-if="row.kind === 'bom' ? row.status === 'draft' && !(row.data as BomData).engineering_source && can('bom_publish') : can('master_write')" :disabled="saving || !!pending" @click="openTransition(row)">{{ row.kind === 'bom' ? '发布' : row.status === 'active' ? '停用' : '启用' }}</Button>
          </div></td></tr>
        </tbody></table></div><p v-if="!records.length&&!loading&&!error" class="cutting-no-records" role="status">{{appliedQuery?'当前筛选无匹配资料，请清除筛选后查看。':'暂无此类基础资料，请由有权限的负责人登记。'}}<Button v-if="appliedQuery" variant="outline" @click="query='';load(true)">清除筛选</Button></p>
        <nav class="cutting-pagination" aria-label="基础资料分页"><span>共 {{ total }} 条 · 第 {{ page }} 页</span><div class="cutting-master-actions"><Button variant="outline" :disabled="page <= 1 || saving || !!pending" @click="page--; load()">上一页</Button><Button variant="outline" :disabled="page * 50 >= total || saving || !!pending" @click="page++; load()">下一页</Button></div></nav>
      </template>
    </section>
    <dialog v-if="dialogOpen" ref="dialog" class="master-dialog" :class="{'master-wide':!transition && kind==='bom'}"
      :aria-labelledby="queryId+'-title'" @cancel.prevent="dismissDialog" @vue:before-unmount="releaseDialog">
      <header>
        <h2 tabindex="-1" :id="queryId+'-title'">{{dialogTitle}}</h2>
        <Button v-if="editor && editing && !history" type="button" variant="outline" size="sm"
          :disabled="saving||!!pending" @click="showHistory(editing)">版本记录</Button>
        <Button type="button" variant="ghost" size="sm" :aria-label="history && editor?'返回编辑':'关闭窗口'"
          :disabled="saving||!!pending" @click="dismissDialog"><span v-if="history && editor">返回编辑</span><X v-else :size="18" /></Button>
      </header>
      <div v-if="error||pending" class="master-feedback">
        <p v-if="error" role="alert">{{error}}</p>
        <Button v-if="pending && !saving" type="button" variant="outline" @click="executePending">重试原操作</Button>
      </div>
      <div class="master-body">
      <form v-if="editor" v-show="!history" class="cutting-master-form" @submit.prevent="submit">
      <p v-if="kind === 'bom'">保存为草稿，发布后生效。历史订单保留原版本。</p>
      <fieldset :disabled="saving || !!pending"><div class="cutting-master-fields">
        <label>资料编码<input v-model="code" required maxlength="80" :disabled="!!editing" /></label>
        <template v-if="kind === 'material'">
          <label>物料名称<input v-model="material.name" required maxlength="120" /></label><label>类别<select v-model="material.category"><option value="fabric">布料</option><option value="accessory">辅料</option></select></label><label>基本单位<input v-model="material.unit" required maxlength="120" placeholder="如：米" /></label><label>规格<input v-model="material.specification" maxlength="200" /></label><label>颜色<input v-model="material.color" maxlength="120" /></label><label>权威物料编码／资料来源<input v-model="material.source_reference" required maxlength="120" /></label>
        </template>
        <template v-else-if="kind === 'resource'">
          <CuttingCalendarEditor v-model="resource.calendar" />
          <label>默认供数准备工作日<input v-model.number="resource.preparation_workdays" type="number" min="0" max="365" step="1" required /></label><p>新任务带入此默认值；任务可单独调整，已保存计划保留原周期。</p>
          <label>执行方名称<input v-model="resource.name" required maxlength="120" /></label><label>执行方式<select v-model="resource.execution"><option value="internal">本厂裁剪</option><option value="outsourced">外发裁剪</option></select></label><label>负责人／联系资料<input v-model="resource.contact" maxlength="120" /></label><label>资料来源<input v-model="resource.source_reference" required maxlength="120" /></label>
        </template>
        <template v-else>
          <label>产品名称<input v-model="bom.name" required maxlength="120" /></label><label>货号<input v-model="bom.item_no" required maxlength="80" /></label><label>款式／规格<input v-model="bom.style" required maxlength="120" /></label><label>颜色<input v-model="bom.color" required maxlength="120" /></label><label>工程生产 BOM 来源／版本号<input v-model="bom.source_reference" required maxlength="120" /></label>
        </template>
      </div>
      <template v-if="kind === 'bom'">
        <h3>每套部件构成</h3><div v-for="(part, i) in bom.parts" :key="i" class="cutting-master-fields cutting-master-line"><label>部件编码<input v-model="part.code" required maxlength="80" /></label><label>部件名称<input v-model="part.name" required maxlength="120" /></label><label>每套裁片数<input v-model.number="part.pieces_per_set" type="number" min="1" max="100000" step="1" required /></label><Button variant="outline" type="button" @click="bom.parts.splice(i, 1)">移除部件</Button></div><Button variant="outline" type="button" @click="bom.parts.push({ code: '', name: '', pieces_per_set: 1 })">添加部件</Button>
        <h3>物料用量与当前阶段必需料</h3><div class="cutting-master-toolbar"><label>按物料编码查询<input v-model="materialQuery" maxlength="80" /></label><Button variant="outline" type="button" @click="findMaterials()">查询物料</Button><select v-model="selectedMaterial" aria-label="选择物料版本"><option value="">请选择有效物料</option><option v-for="option in materialOptions" :key="option.id" :value="option.id">{{ option.code }} · {{ option.data.name }} / V{{ option.version }}</option></select><Button variant="outline" type="button" :disabled="!selectedMaterial" @click="addMaterial">加入 BOM</Button><Button variant="outline" v-if="materialPage > 1" type="button" @click="findMaterials(materialPage - 1)">上一批物料</Button><Button variant="outline" v-if="materialPage * 50 < materialTotal" type="button" @click="findMaterials(materialPage + 1)">下一批物料</Button></div>
        <section v-for="(row, i) in bom.requirements" :key="i" class="cutting-master-line"><p>{{ materialLabel(row.material_id, row.material_version) }}</p><div class="cutting-master-fields"><label>每套净用量（{{ row.unit }}）<input v-model="row.quantity_per_set" type="number" min="0.000001" step="0.000001" required /></label><label>适用部件（可多选）<select v-model="row.part_codes" multiple required><option v-for="part in bom.parts" :key="part.code" :value="part.code">{{ part.code }} · {{ part.name }}</option></select></label><label>适用阶段<input v-model="row.stage" required maxlength="120" /></label><label class="cutting-master-checkbox"><input v-model="row.required_for_cutting" type="checkbox" />当前裁剪必需物料</label><label>未到料影响／备注<input v-model="row.note" maxlength="300" /></label><Button variant="outline" type="button" @click="bom.requirements.splice(i, 1)">移除物料</Button></div></section>
        <p>只有勾选为裁剪必需的物料参与排期齐料核算。</p>
      </template>
      <label>登记／修订原因<input v-model="reason" required maxlength="500" /></label><div class="cutting-master-toolbar"><Button type="submit">{{ kind === 'bom' ? '保存草稿' : '保存资料' }}</Button><Button variant="outline" type="button" @click="closeEditor">取消</Button></div></fieldset>
    </form>
      <form v-if="transition" class="cutting-master-form" @submit.prevent="confirmTransition"><p>{{transition.data.name}} · V{{transition.version}} · {{transition.kind==='bom'?'发布后历史订单保留原版本':transition.status==='active'?'停用后不能用于新业务':'确认重新启用'}}</p><fieldset :disabled="saving || !!pending"><label>核对依据／原因<input v-model="transitionReason" required maxlength="500" /></label><div class="cutting-master-toolbar"><Button>确认</Button><Button variant="outline" type="button" @click="closeTransition">取消</Button></div></fieldset></form>
      <div v-if="history" class="cutting-master-form"><p v-if="historyBusy">正在读取版本…</p><p v-if="historyFocus" role="status">正在查看历史版本 V{{historyFocus}}</p><details v-for="(revision,index) in historyRows" :key="revision.version" :id="`cutting-master-version-${revision.version}`" :open="historyFocus?revision.version===historyFocus:index===0"><summary>V{{ revision.version }} · {{ statuses[revision.status] }} · {{ businessTime(revision.created_at) }}</summary><p v-if="revision.version===historyFocus" class="cutting-notice">日志关联版本 V{{revision.version}}</p><p>{{ revision.data.name }} · 来源：{{ revision.data.source_reference }}</p><p>操作人：{{ revision.actor_id }} · 原因：{{ revision.reason }}</p>
      <div v-if="(revision.data as BomData).engineering_source" class="cutting-notice">
        <RouterLink v-if="canReadEngineering && 'engineering_source' in revision.data && revision.data.engineering_source" class="cutting-detail-link" :to="engineeringLink(revision.data.engineering_source)">查看工程版本</RouterLink>
        <p>工程来源 V{{ (revision.data as BomData).engineering_source?.version }} · 审核人 {{ (revision.data as BomData).engineering_source?.actor_id }} · {{ businessTime((revision.data as BomData).engineering_source!.occurred_at) }}</p>
        <p class="break-all">工程审核记录 {{ (revision.data as BomData).engineering_source?.event_id }} · 新执行版本由工程部生成。</p>
        <details>
          <summary>原工程行对应关系</summary>
          <ul>
            <li v-for="part in (revision.data as BomData).engineering_source?.parts" :key="part.key">裁片 {{ part.code }} · 工程第 {{ part.row }} 行</li>
            <li v-for="(material, index) in (revision.data as BomData).engineering_source?.materials" :key="material.key">用料 {{ index + 1 }} {{ material.code }} · 工程第 {{ material.row }} 行 · 来源物料 V{{ material.material_version }}</li>
          </ul>
        </details>
      </div>
      <dl v-if="revision.kind !== 'bom'"><template v-for="(value, key) in revision.data" :key="key"><dt>{{ fieldLabels[key] ?? key }}</dt><dd>{{ key === 'calendar' ? (value ? '已配置（见下方日历明细）' : '默认周一至周六工作；预计交期预排、实领后核定') : valueLabels[String(value)] ?? value }}</dd></template></dl>
      <template v-else><p>货号：{{ (revision.data as BomData).item_no }} · 款式：{{ (revision.data as BomData).style }} · 颜色：{{ (revision.data as BomData).color }}</p><ul><li v-for="part in parts(revision.data)" :key="part.code">{{ part.code }} · {{ part.name }}：每套 {{ part.pieces_per_set }} 片</li></ul><ul><li v-for="(row, i) in requirements(revision.data)" :key="i">{{ materialLabel(row.material_id, row.material_version) }}：每套 {{ row.quantity_per_set }} {{ row.unit }}；部件 {{ row.part_codes.join('、') }}；{{ row.stage }}；{{ row.required_for_cutting ? '裁剪必需' : '后续辅料' }}；{{ row.note }}</li></ul></template>
    <template v-if="revision.kind === 'resource' && (revision.data as ResourceData).calendar"><p>工作周：{{ (revision.data as ResourceData).calendar!.weekdays.map(d => ['周一','周二','周三','周四','周五','周六','周日'][d-1]).join('、') }} · {{ (revision.data as ResourceData).calendar!.basis }}</p><ul><li v-for="e in (revision.data as ResourceData).calendar!.exceptions" :key="e.day">{{ e.day }}：{{ e.working ? '工作' : '休息' }} · {{ e.reason }}</li></ul></template>
    </details><div class="cutting-master-toolbar"><Button variant="outline" :disabled="historyPage <= 1 || historyBusy" @click="showHistory(history, historyPage - 1)">较新版本</Button><Button variant="outline" :disabled="historyPage * 50 >= historyTotal || historyBusy" @click="showHistory(history, historyPage + 1)">较早版本</Button><Button variant="outline" @click="dismissDialog">{{editor?'返回编辑':'关闭记录'}}</Button></div></div>
      </div>
    </dialog>
  </section>
</template>
<style scoped>
.master-heading, .master-tabs, .master-controls, .master-controls form, .master-dialog > header {
  display:flex; flex-wrap:wrap; align-items:center; gap:8px;
}
.master-heading { gap:8px 20px; }
.master-tabs { gap:4px; }
.master-tabs button { padding:6px 10px; color:var(--muted-foreground); }
.master-tabs button[aria-pressed=true] { background:var(--accent); color:var(--primary); box-shadow:inset 0 -2px var(--primary); }
.master-tabs b { font-variant-numeric:tabular-nums; }
.master-controls form { flex:0 1 320px; min-width:0; }
.master-controls input { flex:1; }
.master-controls span { color:var(--muted-foreground); font-size:13px; }
.master-results { background:var(--card); border-radius:var(--radius); }
.master-results table { table-layout:fixed; min-width:720px; }
.master-results table :is(th,td) { padding:8px 10px; }
.master-results th:first-child { width:158px; }
.master-results th:nth-child(4) { width:62px; }
.master-results th:nth-child(5) { width:86px; }
.master-results th:last-child { width:146px; }
.master-results :is(th,td):nth-child(-n+3) { text-align:left; }
.master-results :is(th,td):last-child { position:sticky; right:0; box-shadow:-1px 0 var(--border); }
.master-results td:last-child { background:var(--card); }
.master-results td .cutting-master-actions { gap:4px; flex-wrap:nowrap; }
.master-results td button { padding:6px 10px; white-space:nowrap; }
.master-dialog {
  margin:auto; padding:0; width:min(660px,95vw); max-height:92dvh; border-radius:var(--radius);
  background:var(--card); color:var(--foreground); box-shadow:0 20px 64px rgb(0 0 0 / .2);
}
.master-dialog[open] { display:flex; flex-direction:column; overflow:hidden; }
.master-dialog.master-wide { width:min(920px,95vw); }
.master-dialog::backdrop { background:rgb(12 28 41 / .44); }
.master-dialog > header { padding:10px 16px; border-bottom:1px solid var(--border); }
.master-dialog h2 { flex:1; min-width:100px; overflow-wrap:anywhere; font-size:17px; font-weight:650; }
.master-feedback { padding:8px 16px; max-height:28dvh; overflow:auto; }
.master-body { min-height:0; overflow:auto; overscroll-behavior:contain; padding:12px 16px; scroll-padding-block-end:80px; }
.master-body fieldset > .cutting-master-toolbar:last-child {
  position:sticky; bottom:-12px; background:var(--card); border-top:1px solid var(--border);
  margin:12px 0 -12px; padding:10px 0;
}
@media(max-width:640px){
  .master-tabs { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); width:100%; }
  .master-tabs button { justify-self:stretch; padding-inline:3px; font-size:13px; }
  .master-controls form { flex-basis:100%; margin-right:18px; }
  .master-results th:last-child { width:124px; }
  .master-results td button { padding-inline:6px; }
}
</style>
