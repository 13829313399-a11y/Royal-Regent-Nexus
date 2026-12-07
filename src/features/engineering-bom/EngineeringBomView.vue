<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { PackageCheck } from '@lucide/vue'
import PageHeader from '@/components/common/PageHeader.vue'
import SectionPanel from '@/components/common/SectionPanel.vue'
import { Button } from '@/components/ui/button'
import BomVersionComparison from './BomVersionComparison.vue'
import { newStructuredBom, nodeAttribute, type FinishedProcess } from './bomRules'
import BomApprovalCheck from './BomApprovalCheck.vue'
import MaterialBomUsage from './MaterialBomUsage.vue'
import BomMaterialMatching from './BomMaterialMatching.vue'
import CuttingBomRelease from './CuttingBomRelease.vue'
import { applyMaterialMatches, type MatchSelection } from './materialMatching'
import { engineeringApi as api, emptyBom, newNode, type Access, type Bom, type Material, type ImportPreview, type Node } from './api'

const auth = useAuthStore(), route = useRoute()
const tab = ref('boms'), access = ref<Access | null>(null), loading = ref(false), busy = ref(false)
const error = ref(''), notice = ref(''), materials = ref<Material[]>([]), boms = ref<Bom[]>([])
const q = ref(''), process = ref(''), group = ref(''), dirty = ref(false)
const newFinishedProcess = ref<FinishedProcess>('手工')
const copySource = ref<Bom | null>(null)
const customerSupply = (node: Node) => !!node.parent && nodeAttribute(node, selected.value || copySource.value, materials.value) === '客供'
function addChild(parent: string) { data.value.nodes.push({ ...newNode(), parent }); process.value = ''; dirty.value = true; quantities.value = [] }
function includeLoss(node: Node) { node.exempt_loss = false; dirty.value = true; quantities.value = [] }
const selected = ref<Bom | null>(null), editing = ref(false), data = ref(emptyBom()), history = ref<Array<Bom | Material>>([])
const historyPanel=ref<InstanceType<typeof SectionPanel>>()
const pinnedVersion=ref<number>()
const sourceHistoryError=ref('')
const copyFrom = ref(''), copyVersion = ref<number | null>(null), reason = ref('工程资料维护')
const imported = ref<ImportPreview | null>(null), quantities = ref<Array<{ key: string; quantity: string; unit: string }>>([])
const materialForm = ref(blankMaterial()), editingMaterial = ref(false)
const pending = ref<{ path: string; body: unknown; kind: 'material' | 'bom' } | null>(null)
const editorEpoch = ref(0)
const usageMaterial = ref<Material | null>(null)
const cuttingSource = ref<{ id: string; version: number } | null>(null)
const cuttingPending = ref(false)
let generation = 0, historyGeneration = 0, previewGeneration = 0
function clone<T>(value: T): T { return JSON.parse(JSON.stringify(value)) as T }
function invalidateEditor() { usageMaterial.value = null; cuttingSource.value = null; cuttingPending.value = false; editorEpoch.value++; previewGeneration++; historyGeneration++; quantities.value = []; history.value = []; pinnedVersion.value=undefined;sourceHistoryError.value='' }
function statusLabel(value: string) { return ({ ACTIVE: "已审核", APPROVED: "已审核", DRAFT: "待审核", INACTIVE: "已停用" } as Record<string, string>)[value] || value }
function blankMaterial() {
  return { id: '', code: '', name: '', group: '01', unit: '', department: '', specification: '', color: '', old_code: '', attribute: '外购', warehouse_category: '', expected_version: 0,
    conversion_enabled: false, purchase_unit: '', conversion_rate: '', conversion_reference: '' }
}
function saveMaterial() {
  const { conversion_enabled, purchase_unit, conversion_rate, conversion_reference, ...fields } = materialForm.value
  const purchase_conversion = conversion_enabled
    ? { purchase_unit, base_quantity: conversion_rate, reference: conversion_reference }
    : null
  return send('/materials', { ...fields, ...command(fields.expected_version), purchase_conversion }, 'material')
}
const ready = computed(() => route.query.factory === 'huakang-c' && access.value?.enabled && access.value.schema_ready)
const locked = computed(() => busy.value || !!pending.value || cuttingPending.value)
const can = (action: string) => ready.value && !!access.value?.permissions.includes(action)
const filteredMaterials = computed(() => materials.value.filter(m => (!group.value || m.data.engineering?.group.startsWith(group.value)) && (m.code + m.name).includes(q.value)))
const filteredBoms = computed(() => boms.value.filter(b => (b.data.item_no + b.data.name).includes(q.value)))
const activeMaterials = computed(() => materials.value.filter(m => m.status === 'ACTIVE' && m.data.engineering?.approval === 'APPROVED'))
const bomHistory = computed(() => history.value.filter((item): item is Bom => 'nodes' in item.data))
const processes = computed(() => [...new Set(data.value.nodes.map(n => n.process).filter(Boolean))])
function clear() { copySource.value = null; invalidateEditor(); access.value = null; materials.value = []; boms.value = []; selected.value = null; data.value = emptyBom(); imported.value = null; materialForm.value = blankMaterial(); editing.value = false; editingMaterial.value = false; pending.value = null; dirty.value = false; busy.value = false; error.value = ''; notice.value = '' }
function message(e: unknown) { const x = e as { response?: { status?: number; data?: { detail?: unknown } }; message?: string }; const detail = x.response?.data?.detail; return typeof detail === 'string' ? detail : detail ? '字段格式不完整，请核对必填项和用量。' : x.message || '操作失败，请重试。' }
function denied(e: unknown) { return [401, 403].includes((e as { response?: { status: number } }).response?.status || 0) }
function failure(e: unknown) { if (denied(e)) { generation++; clear() }; error.value = message(e) }
async function load() {
  invalidateEditor()
  const token = ++generation; loading.value = true; error.value = ''
  if (route.query.factory !== 'huakang-c') { clear(); loading.value = false; return }
  try { const a = await api.access(); if (token !== generation) return; access.value = a
    if (a.enabled && a.schema_ready) { const w = await api.workspace(); if (token !== generation) return; materials.value = w.materials; boms.value = w.boms
      if (selected.value && editing.value && !dirty.value && !pending.value) {
        const current = w.boms.find(b => b.id === selected.value?.id)
        selected.value = current || null; data.value = current ? clone(current.data) : emptyBom()
        if (!current) editing.value = false
      }
      readLinkedHistory()
    }
  } catch (e) { if (token === generation) failure(e) } finally { if (token === generation) loading.value = false }
}
function discard() { return !locked.value && (!dirty.value || window.confirm('有未保存内容，是否放弃并继续？')) }
function switchTab(value: string) { if (!discard()) return; invalidateEditor(); tab.value = value; dirty.value = false; editing.value = false; editingMaterial.value = false; imported.value = null; history.value = []; q.value = '' }
function editBom(b?: Bom, copy = false) { if (!discard()) return; invalidateEditor(); copySource.value = copy && b ? clone(b) : null; selected.value = copy ? null : b || null; data.value = b ? clone(b.data) : newStructuredBom(newFinishedProcess.value); copyFrom.value = copy && b ? b.id : ''; copyVersion.value = copy && b ? b.version : null; if (copy) data.value.item_no = ''; editing.value = true; dirty.value = false; quantities.value = []; process.value = ''; history.value = []; reason.value = copy ? '复制新货号' : '工程资料维护' }
function editMaterial(m?: Material) {
  if (!discard()) return
  invalidateEditor()
  const f = blankMaterial(), conversion = m?.data.engineering?.purchase_conversion
  materialForm.value = m ? { ...f, id: m.id, code: m.code, name: m.name, expected_version: m.version, unit: m.data.unit,
    group: m.data.engineering?.group || m.code.split('-').slice(0, -1).join('-'), department: m.data.engineering?.department || '',
    attribute: m.data.engineering?.attribute || '外购', specification: m.data.spec || '', color: m.data.color || '', old_code: m.data.old_code || '', warehouse_category: m.data.category || '',
    conversion_enabled: !!conversion, purchase_unit: conversion?.purchase_unit || '', conversion_rate: conversion?.base_quantity || '', conversion_reference: conversion?.reference || '' } : f
  editingMaterial.value = true
  dirty.value = false
}
function choose(n: Node, event: Event) { const value = (event.target as HTMLSelectElement).value; const m = activeMaterials.value.find(m => `${m.id}:${m.version}` === value); if (m) { n.material_id = m.id; n.material_version = m.version; n.unit = m.data.unit; n.source_code = m.code; n.source_name = m.name; if (n.parent && m.data.engineering?.attribute === '客供') { n.exempt_loss = false; notice.value = '客供物料已设为计损耗。' } } else if (!value) { n.material_id = ''; n.material_version = 0 }; dirty.value = true; quantities.value = [] }
function command(version: number) { return { factory_id: 'huakang-c', operation_id: crypto.randomUUID(), expected_version: version, reason: reason.value } }
function applyMatches(selections: MatchSelection[]) {
  if (!can('bom_write') || locked.value || loading.value || !editing.value || tab.value !== 'boms') return
  try {
    const nodes = applyMaterialMatches(data.value.nodes, materials.value, selections)
    invalidateEditor(); data.value.nodes = nodes; dirty.value = true
    notice.value = `已填入 ${selections.length} 条物料；请核对并保存 BOM 草稿，原有核对要求仍需处理。`
  } catch (e) { failure(e) }
}
function body() { return { ...command(selected.value?.version || 0), data: clone(data.value), copy_from: copyFrom.value, copy_version: copyVersion.value } }
async function send(path: string, payload: unknown, kind: 'material' | 'bom') { if (locked.value) return; invalidateEditor(); pending.value = { path, body: payload, kind }; await retry() }
async function retry() {
  const request = pending.value; if (!request || busy.value) return; const token = generation; busy.value = true; error.value = ''
  try { const result = await api.post(request.path, request.body); if (token !== generation) return
    pending.value = null; copySource.value = null; dirty.value = false; notice.value = '已保存，历史依据已保留。'
    if (request.kind === 'bom') { selected.value = result as Bom; data.value = clone((result as Bom).data); copyFrom.value = ''; copyVersion.value = null }
    else { editingMaterial.value = false; materialForm.value = blankMaterial() }
    await load()
  } catch (e) { if (token !== generation) return; const status = (e as { response?: { status?: number } }).response?.status
    if (status && status < 500) pending.value = null
    failure(e)
  } finally { if (token === generation || !pending.value) busy.value = false }
}
async function showHistory(id: string, version?: number) {
  if (version===undefined&&!discard()) return
  history.value = []
  sourceHistoryError.value=''
  pinnedVersion.value=version
  const token = generation, request = ++historyGeneration
  try {
    const h = await api.history(id)
    if(token!==generation||request!==historyGeneration)return
    history.value=version===undefined?h.items:h.items.filter(item=>'nodes' in item.data&&item.id===id&&item.version===version)
    if(version!==undefined){
      if(!history.value.length)sourceHistoryError.value='未找到关联的工程 BOM 版本。'
      else {await nextTick();if(token===generation&&request===historyGeneration)historyPanel.value?.focusTitle?.()}
    }
  } catch (e) {
    if(token!==generation||request!==historyGeneration)return
    if(version===undefined||denied(e))failure(e)
    else sourceHistoryError.value=message(e)
  }
}
function openCuttingSource(bom: Bom) {
  if (!bom.effective_version || !discard()) return
  invalidateEditor()
  editing.value = false
  dirty.value = false
  cuttingSource.value = { id: bom.id, version: bom.effective_version }
}
async function previewUsage() { const token = generation, request = ++previewGeneration; try { const r = await api.preview(body()); if (token === generation && request === previewGeneration) quantities.value = r.items } catch (e) { if (token === generation && request === previewGeneration) failure(e) } }
async function fileChanged(event: Event) { const file = (event.target as HTMLInputElement).files?.[0]; if (!file || locked.value) return; const token = generation; busy.value = true; imported.value = null; error.value = ''; try { const r = await api.importPreview(file); if (token === generation) imported.value = r } catch (e) { if (token === generation) failure(e) } finally { if (token === generation) busy.value = false } }
function adoptImport() { if (!imported.value?.can_save || !discard()) return; invalidateEditor(); selected.value = null; copySource.value = null; data.value = clone(imported.value.data); copyFrom.value = ''; copyVersion.value = null; editing.value = true; dirty.value = true; tab.value = 'boms'; process.value = ''; quantities.value = []; reason.value = '历史 BOM 核对' }
function beforeUnload(event: BeforeUnloadEvent) { if (dirty.value || pending.value || cuttingPending.value) { event.preventDefault(); event.returnValue = '' } }
window.addEventListener('beforeunload', beforeUnload)
onBeforeRouteLeave(discard); onBeforeRouteUpdate(discard)
watch(data, () => { previewGeneration++; quantities.value = [] }, { deep: true, flush: 'sync' })
watch(() => {
  // Session refreshes on window focus also bump sessionVersion. Only discard
  // editor input when identity, permissions or factory actually change.
  void auth.sessionVersion
  return JSON.stringify([route.query.factory, getAuthenticationGeneration(), auth.currentUser?.id,
    auth.authorizationVersion, auth.permissions, auth.grants, auth.effectiveAccess])
}, () => { generation++; clear(); void load() }, { immediate: true })
function readLinkedHistory() {
  const id=route.query.source_bom, version=route.query.source_version
  if(!ready.value||typeof id!=='string'||!id||id.length>200||typeof version!=='string'||!/^[1-9]\d*$/.test(version)||!Number.isSafeInteger(Number(version))){
    if(pinnedVersion.value!==undefined){historyGeneration++;history.value=[];pinnedVersion.value=undefined;sourceHistoryError.value=''}
    return
  }
  void showHistory(id,Number(version))
}
watch([()=>route.query.source_bom,()=>route.query.source_version],()=>{
  if(!loading.value)readLinkedHistory()
})
onBeforeUnmount(() => { generation++; window.removeEventListener('beforeunload', beforeUnload) })
</script>

<template>
  <main class="engineering-space space-y-5">
    <p v-if="sourceHistoryError" role="alert">{{sourceHistoryError}}</p>
    <PageHeader :motion-icon="PackageCheck" title="工程 BOM" eyebrow="华康 C · 工程部" description="维护物料、工程用量和工序依据，保存每次审核版本。">
      <template #actions><Button variant="outline" :disabled="loading || locked || dirty" @click="load">刷新资料</Button></template>
    </PageHeader>
    <p v-if="route.query.factory !== 'huakang-c'" role="status">请在华康 C 工程部打开本工作区。</p>
    <p v-if="loading" role="status">正在读取工程资料…</p>
    <p v-if="error" role="alert" class="rounded-lg bg-red-50 p-3 text-red-800">{{ error }}</p>
    <p v-if="notice" role="status" class="text-teal-800">{{ notice }}</p>
    <div v-if="pending && !busy" class="rounded-lg border p-3"><p>上次保存结果尚未确认，请使用原请求重试。</p><Button @click="retry">核对并重试原请求</Button></div>
    <SectionPanel v-if="access && !ready" title="工程基础尚未开放" subtitle="请管理员完成工程数据结构升级和启用设置；当前不会建立业务单据。" />
    <template v-if="ready">
      <nav class="flex flex-wrap gap-2" aria-label="工程工作区">
        <Button v-for="t in [{ id: 'boms', label: '工程 BOM' }, { id: 'materials', label: '物料档案' }, { id: 'import', label: '历史导入' }]" :key="t.id" :variant="tab === t.id ? 'default' : 'outline'" :aria-pressed="tab === t.id" :disabled="locked" @click="switchTab(t.id)">{{ t.label }}</Button>
      </nav>
      <SectionPanel v-if="tab === 'materials'" title="物料档案" subtitle="同一编码共用档案；负责部门变更保留原编码。">
        <div class="flex flex-wrap items-end gap-3"><label>查询<input v-model="q" placeholder="编码或名称" /></label><label>分类<select v-model="group"><option value="">全部</option><option v-for="g in ['01', '02', '03', '04']" :key="g">{{ g }}</option></select></label><Button :disabled="!can('material_write') || locked" @click="editMaterial()">新建物料</Button></div>
        <p v-if="!filteredMaterials.length" class="py-6 text-slate-500">暂无物料，可先建立并审核工程样本资料。</p>
        <div v-else class="overflow-x-auto"><table><thead><tr><th>编码／名称</th><th>单位／部门</th><th>状态</th><th>操作</th></tr></thead><tbody><tr v-for="m in filteredMaterials" :key="m.id"><td>{{ m.code }}<br>{{ m.name }}</td><td>{{ m.data.unit }} ／ {{ m.data.engineering?.department || '待补齐' }}</td><td>{{ statusLabel(m.status) }} · v{{ m.version }}</td><td class="space-x-2"><Button size="sm" variant="outline" :disabled="!can('material_write') || locked" @click="editMaterial(m)">维护</Button><Button size="sm" variant="outline" :disabled="!can('material_approve') || locked || dirty || m.status !== 'DRAFT'" @click="send(`/materials/${m.id}/approve`, command(m.version), 'material')">审核</Button><Button size="sm" variant="outline" :disabled="!can('material_write') || locked || dirty || m.status === 'INACTIVE'" @click="send(`/materials/${m.id}/deactivate`, command(m.version), 'material')">停用</Button><Button size="sm" variant="ghost" @click="showHistory(m.id)">历史</Button><Button size="sm" variant="outline" :disabled="dirty || locked || loading || !m.data.engineering" @click="usageMaterial = m">BOM 引用</Button></td></tr></tbody></table></div>
        <form v-if="editingMaterial" class="mt-5 rounded-xl border p-4" @submit.prevent="saveMaterial">
          <fieldset :disabled="locked || !can('material_write')" class="grid gap-3 sm:grid-cols-2 lg:grid-cols-3" @input="dirty = true" @change="dirty = true">
            <label>编码（新建可留空续号）<input v-model="materialForm.code" :readonly="!!materialForm.id" /></label><label>分类前缀<input v-model="materialForm.group" required placeholder="例如 04-01" /></label><label>名称<input v-model="materialForm.name" required maxlength="255" /></label>
            <label>基本单位<input v-model="materialForm.unit" name="material_unit" required /></label><label>负责部门<input v-model="materialForm.department" required /></label><label>规格<input v-model="materialForm.specification" /></label><label>颜色<input v-model="materialForm.color" /></label><label>旧编码<input v-model="materialForm.old_code" /></label>
            <fieldset class="space-y-3 rounded-md border p-3 md:col-span-2">
              <legend class="px-1 text-sm font-medium">采购换算</legend>
              <label><span><input v-model="materialForm.conversion_enabled" name="conversion_enabled" type="checkbox" /> 维护采购单位换算</span></label>
              <div v-if="materialForm.conversion_enabled" class="grid gap-3 sm:grid-cols-2">
                <label>采购单位<input v-model="materialForm.purchase_unit" name="purchase_unit" required maxlength="128" placeholder="例如 支" /></label>
                <label>每采购单位对应的基本单位数量<input v-model="materialForm.conversion_rate" name="conversion_rate" required inputmode="decimal" placeholder="例如 0.02" /></label>
                <label class="sm:col-span-2">换算依据<input v-model="materialForm.conversion_reference" name="conversion_reference" required maxlength="500" placeholder="物料档案或经核实的包装规格" /></label>
                <p class="text-sm sm:col-span-2">1 {{ materialForm.purchase_unit || '采购单位' }} = {{ materialForm.conversion_rate || '待填写' }} {{ materialForm.unit || '基本单位' }}。基本单位变更后，请重新核对换算率。</p>
              </div>
            </fieldset>
            <label>物料属性<select v-model="materialForm.attribute"><option v-for="v in ['外购', '自制', '委外', '客供']" :key="v">{{ v }}</option></select></label><label>仓储分类<select v-model="materialForm.warehouse_category"><option value="">不适用／待核对</option><option value="FABRIC">布料</option><option value="ACCESSORY">辅料</option><option value="THREAD">线</option></select></label><label>修改说明<input v-model="reason" required /></label><Button type="submit">保存待审物料</Button>
          </fieldset>
        </form>
      </SectionPanel>
      <MaterialBomUsage v-if="tab === 'materials' && usageMaterial" :material="usageMaterial" :disabled="dirty || locked || loading" @denied="failure" />
      <SectionPanel v-if="tab === 'boms'" title="工程 BOM 列表" subtitle="草稿修订不会覆盖上一有效版本；不同货号请复制。">
        <div class="flex flex-wrap items-end gap-3"><label>查询<input v-model="q" placeholder="货号或名称" /></label><label>新建成品结构<select v-model="newFinishedProcess" aria-label="新建成品结构" :disabled="!can('bom_write') || locked"><option value="手工">需要手工：手工成品包含车缝部件</option><option value="车缝">无需手工：车缝成品为顶层</option></select></label><Button :disabled="!can('bom_write') || locked" @click="editBom()">新建 BOM</Button></div>
        <p v-if="!filteredBoms.length" class="py-6 text-slate-500">暂无工程 BOM。</p>
        <div v-else class="overflow-x-auto"><table><thead><tr><th>货号／名称</th><th>最新／有效版本</th><th>操作</th></tr></thead><tbody><tr v-for="b in filteredBoms" :key="b.id"><td>{{ b.data.item_no }}<br>{{ b.data.name }}</td><td>v{{ b.version }} {{ statusLabel(b.status) }} ／ {{ b.effective_version ? `v${b.effective_version}` : '未审核' }}</td><td class="space-x-2"><Button variant="outline" size="sm" :disabled="locked" @click="editBom(b)">查看／维护</Button><Button variant="outline" size="sm" :disabled="!can('bom_write') || locked" @click="editBom(b, true)">复制新货号</Button><Button variant="ghost" size="sm" @click="showHistory(b.id)">历史</Button><Button v-if="access?.cutting_publication && b.effective_version" variant="outline" size="sm" :disabled="locked || loading" @click="openCuttingSource(b)">生成裁床执行 BOM</Button></td></tr></tbody></table></div>
      </SectionPanel>
      <CuttingBomRelease v-if="tab === 'boms' && cuttingSource" :key="`${cuttingSource.id}:${cuttingSource.version}`"
        :bom-id="cuttingSource.id" :version="cuttingSource.version" @close="cuttingSource = null"
        @pending="cuttingPending = $event" @denied="failure" />
      <SectionPanel v-if="tab === 'boms' && editing" title="BOM 明细与工序清单">
        <p class="mb-3 text-sm text-slate-600">需要手工时，手工成品包含车缝部件和手工专用辅料；无需手工时，车缝成品直接作为顶层。裁片及车缝辅料放在车缝下，布料放在对应裁片下，避免在手工层重复计料。车缝线和手工线均用码。</p>
        <label>按工序查看<select v-model="process"><option value="">全部工序</option><option v-for="p in processes" :key="p">{{ p }}</option></select></label>
        <form @submit.prevent="send(selected ? `/boms/${selected.id}` : '/boms', body(), 'bom')">
          <fieldset :disabled="locked || !can('bom_write')" @input="dirty = true; quantities = []" @change="dirty = true; quantities = []">
            <div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-4"><label>货号<input v-model="data.item_no" required :readonly="!!selected" /></label><label>名称<input v-model="data.name" required /></label><label>规格<input v-model="data.specification" /></label><label>修改说明<input v-model="reason" required /></label><label>资料来源<input v-model="data.source_reference" /></label></div>
            <div class="my-4 flex flex-wrap items-end gap-3"><Button type="button" variant="outline" @click="addChild(data.nodes.find(n => !n.parent)?.key || '')">新增用料行</Button></div>
            <div class="overflow-x-auto"><table class="bom-lines"><thead><tr><th>行／上级</th><th>物料／来源</th><th>分子／分母</th><th>单位／工序</th><th>免损／备注</th><th>核对</th><th>操作</th></tr></thead><tbody><tr v-for="(n, i) in data.nodes" v-show="!process || n.process === process" :key="n.key"><td>{{ i + 1 }}<select v-model="n.parent" :aria-label="`第${i + 1}行上级`"><option value="">成品根项</option><option v-for="p in data.nodes.filter(p => p.key !== n.key)" :key="p.key" :value="p.key">第{{ data.nodes.findIndex(row => row.key === p.key) + 1 }}行 · {{ p.process || '未填工序' }} · {{ p.source_name || p.source_code || '待选物料' }}</option></select></td><td><select :value="n.material_id ? `${n.material_id}:${n.material_version}` : ''" :aria-label="`第${i + 1}行物料`" @change="choose(n, $event)"><option value="">待匹配物料</option><option v-if="n.material_id && !activeMaterials.some(m => m.id === n.material_id && m.version === n.material_version)" :value="`${n.material_id}:${n.material_version}`">{{ n.source_code }} {{ n.source_name }}（历史 v{{ n.material_version }}）</option><option v-for="m in activeMaterials" :key="m.id" :value="`${m.id}:${m.version}`">{{ m.code }} {{ m.name }}（v{{ m.version }}）</option></select><p>{{ n.source_code }} {{ n.source_name }}<span v-if="n.material_id"> · 物料 v{{ n.material_version }}</span></p><small v-if="n.source.row">来源 {{ n.source.sheet }} 第 {{ n.source.row }} 行</small></td><td><input v-model="n.numerator" :aria-label="`第${i + 1}行分子`" required inputmode="decimal" /><input v-model="n.denominator" :aria-label="`第${i + 1}行分母`" required inputmode="decimal" /></td><td>{{ n.unit || '待选物料' }}<input v-model="n.process" :aria-label="`第${i + 1}行工序`" placeholder="裁床／车缝／手工…" /></td><td><label><input v-model="n.exempt_loss" type="checkbox" :disabled="customerSupply(n)" :aria-label="`第${i + 1}行不计损耗`" /> 不计损耗</label><template v-if="customerSupply(n)"><small>客供必须计损耗</small><Button v-if="n.exempt_loss" type="button" variant="outline" size="sm" :aria-label="`第${i + 1}行改为计损耗`" @click="includeLoss(n)">改为计损耗</Button></template><input v-model="n.note" :aria-label="`第${i + 1}行备注`" /></td><td><p v-if="n.review_required">来源用量／物料待核对</p><input v-model="n.review_note" :aria-label="`第${i + 1}行核对说明`" placeholder="核对依据" /><details v-if="Object.keys(n.source).length"><summary>来源原文</summary><dl><template v-for="(v, k) in n.source" :key="k"><dt>{{ k }}</dt><dd>{{ v }}</dd></template></dl></details></td><td><Button type="button" variant="outline" size="sm" :aria-label="`第${i + 1}行新增下级`" @click="addChild(n.key)">新增下级</Button><Button type="button" variant="ghost" size="sm" @click="data.nodes.splice(i, 1); dirty = true">删除</Button></td></tr></tbody></table></div>
            <Button type="submit" class="mt-4">保存 BOM 草稿</Button>
          </fieldset>
        </form>
        <div class="mt-3 flex flex-wrap gap-2"><Button variant="outline" :disabled="locked" @click="previewUsage">核对理论用量</Button><Button :disabled="!selected || selected.status !== 'DRAFT' || dirty || locked || !can('bom_approve')" @click="selected && send(`/boms/${selected.id}/approve`, command(selected.version), 'bom')">审核当前草稿</Button></div>
        <p class="mt-3 text-sm text-slate-500">此处为工程理论用量，不包含订单损耗、库存抵扣或采购取整。</p>
        <ul v-if="quantities.length" class="mt-3"><li v-for="v in quantities" :key="v.key">{{ data.nodes.find(n => n.key === v.key)?.source_name || v.key }}：{{ v.quantity }} {{ v.unit }}</li></ul>
      </SectionPanel>
      <BomMaterialMatching v-if="tab === 'boms' && editing" :key="editorEpoch" :nodes="data.nodes" :materials="materials" :disabled="!can('bom_write') || locked || loading" @apply="applyMatches" />
      <BomApprovalCheck v-if="tab === 'boms' && editing && selected" :key="editorEpoch" :bom="selected" :disabled="dirty || locked || loading" @denied="failure" />
      <SectionPanel v-if="tab === 'import'" title="历史 BOM 导入预览" subtitle="支持标准表头与已核对的旧版格式；只读解析，核对后保存为草稿。">
        <input type="file" accept=".xls,.xlsx" aria-label="选择历史 BOM 文件" :disabled="!can('import') || locked" @change="fileChanged" />
        <template v-if="imported"><p class="my-3">{{ imported.filename }}：{{ imported.row_count }} 行，{{ imported.material_count }} 个物料编码。</p><ul class="max-h-80 overflow-y-auto"><li v-for="(issue, i) in imported.issues" :key="i">第 {{ issue.row }} 行：{{ issue.message }} {{ issue.blocking ? '（需修正源文件）' : '' }}</li></ul><Button class="mt-4" :disabled="!imported.can_save || !can('bom_write') || locked" @click="adoptImport">进入 BOM 草稿核对</Button></template>
      </SectionPanel>
      <BomVersionComparison v-if="bomHistory.length >= 2" :versions="bomHistory" :disabled="dirty || locked || loading" @denied="failure" />
      <SectionPanel v-if="history.length" ref="historyPanel" :title="pinnedVersion?'裁床关联的工程 BOM 原版':'历史依据'"><details v-for="h in history" :key="h.version" :open="pinnedVersion===h.version" class="border-b py-2"><summary>v{{ h.version }} · {{ statusLabel(h.status) }} · {{ h.occurred_at }} · {{ h.reason }}</summary><p class="mt-2">操作人：{{ h.actor_id }}</p>
        <template v-if="'nodes' in h.data"><p>{{ h.data.item_no }} · {{ h.data.name }} · {{ h.data.specification }}</p><p>来源：{{ h.data.source_reference || '手工建立' }}</p><div class="max-h-80 overflow-auto"><table><thead><tr><th>物料</th><th>工序</th><th>分子／分母</th><th>单位</th><th>备注</th></tr></thead><tbody><tr v-for="n in h.data.nodes" :key="n.key"><td>{{ n.source_code }} {{ n.source_name }}</td><td>{{ n.process }}</td><td>{{ n.numerator }} ／ {{ n.denominator }}</td><td>{{ n.unit }}</td><td>{{ n.note }} {{ n.review_note }}</td></tr></tbody></table></div></template>
        <template v-else><p v-if="'code' in h">{{ h.code }} · {{ h.name }}</p><p>单位：{{ h.data.unit }} · 规格：{{ h.data.spec }} · 颜色：{{ h.data.color }}</p><p>负责部门：{{ h.data.engineering?.department }} · 属性：{{ h.data.engineering?.attribute }}</p>
          <p v-if="h.data.engineering?.purchase_conversion">采购换算：1 {{ h.data.engineering.purchase_conversion.purchase_unit }} = {{ h.data.engineering.purchase_conversion.base_quantity }} {{ h.data.engineering.purchase_conversion.base_unit }}。依据：{{ h.data.engineering.purchase_conversion.reference }}</p>
        </template></details></SectionPanel>
    </template>
  </main>
</template>

<style scoped>
.engineering-space label { display: flex; flex-direction: column; gap: .35rem; font-size: .875rem; color: var(--color-slate-700); }
.engineering-space input:not([type=checkbox]), .engineering-space select { border: 1px solid var(--color-slate-300); border-radius: var(--radius-md); padding: .5rem .65rem; background: white; width: 100%; min-width: 0; }
.engineering-space table { width: 100%; border-collapse: collapse; margin-top: 1rem; font-size: .875rem; text-align: left; }
.engineering-space th { font-weight: 600; background: var(--color-slate-50); }
.engineering-space th, .engineering-space td { padding: .65rem; border-bottom: 1px solid var(--color-slate-200); vertical-align: top; }
.bom-lines { min-width: 1100px; }
.bom-lines td:nth-child(2) { min-width: 240px; max-width: 300px; }
.bom-lines td:nth-child(3) { width: 130px; }
.bom-lines input + input { margin-top: .4rem; }
</style>
