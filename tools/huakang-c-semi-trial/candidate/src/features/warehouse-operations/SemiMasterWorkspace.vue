<script setup lang="ts">
import SemiFeeWorkspace from './SemiFeeWorkspace.vue'
import { computed, inject, onBeforeUnmount, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { MapPin } from '@lucide/vue'
import { AxiosError } from 'axios'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { warehouseOperationsApi, type WarehouseLocation } from '@/api/warehouseOperations'
import { semiMasterApi, type SemiCatalog, type SemiMasterKind, type SemiMasterRecord } from '@/api/semiMaster'
import { getApiErrorMessage } from '@/lib/http'
import SemiMasterEditor from './SemiMasterEditor.vue'
import { semiMasterLabels, semiSearchKey } from './semiPresentation'
import { warehouseRequestId } from './requestIdentity'

const props = defineProps<{ view: string }>()
const catalog = ref<SemiCatalog>(), loading = ref(true), error = ref(''), notice = ref('')
const search = inject(semiSearchKey, ref(''))
const status = ref('ALL')
const editor = ref<{ kind: SemiMasterKind; record?: SemiMasterRecord }>()
const location = ref<WarehouseLocation>()
const locationForm = ref<{ request_id: string; warehouse: string; bins: string; status: 'ACTIVE' | 'INACTIVE' }>()
const saving = ref(false), frozen = ref(false), editorBusy = ref(false), formError = ref('')
const presetsRequest = ref('')
const canManage = computed(() => catalog.value?.can_manage === true)
const titles: Record<string, string> = { items: '产品与加工状态', units: '计量单位', partners: '往来单位', locations: '仓库与仓位' }
const term = computed(() => search.value.trim().toLocaleLowerCase())
const matches = (value: string, state: string) => (status.value === 'ALL' || state === status.value) && value.toLocaleLowerCase().includes(term.value)
const kinds = computed<SemiMasterKind[]>(() => props.view === 'items' ? ['PRODUCT', 'PROCESS_STATE'] : props.view === 'units' ? ['UNIT'] : ['PARTNER'])
const records = (kind: SemiMasterKind) => (catalog.value?.records ?? []).filter(row => row.kind === kind
  && matches([row.code, row.name, row.style_no, row.part, row.partner_type_label, row.contact, row.phone].filter(Boolean).join(' '), row.status))
const locations = computed(() => (catalog.value?.locations ?? []).filter(row => matches(`${row.warehouse} ${row.code}`, row.status)))
function metadata(row: SemiMasterRecord) {
  if (row.kind === 'PROCESS_STATE') return `顺序 ${row.position ?? 0}`
  if (row.kind === 'PARTNER') return [row.partner_type_label, row.contact, row.phone].filter(Boolean).join(' · ')
  const unit = catalog.value?.records.find(item => item.kind === 'UNIT' && item.code === row.unit_code)
  return [row.style_no, row.part, unit?.name].filter(Boolean).join(' · ')
}
let ticket = 0
async function load(clear = false) {
  const current = ++ticket
  loading.value = true; error.value = ''
  if (clear) catalog.value = undefined
  try { const result = await semiMasterApi.catalog(); if (current === ticket) catalog.value = result }
  catch (e) { if (current === ticket) { catalog.value = undefined; error.value = getApiErrorMessage(e) } }
  finally { if (current === ticket) loading.value = false }
}
watch(() => props.view, () => { status.value = 'ALL'; notice.value = ''; void load(true) }, { immediate: true, flush: 'sync' })
onBeforeUnmount(() => { ticket++ })
const canLeave = () => !saving.value && !frozen.value && !editorBusy.value && !presetsRequest.value
onBeforeRouteLeave(canLeave); onBeforeRouteUpdate(canLeave)
const stateLabel = (state: string) => state === 'ACTIVE' ? '启用' : '停用'
function openLocation(row?: WarehouseLocation) {
  location.value = row; frozen.value = false; formError.value = ''
  locationForm.value = { request_id: warehouseRequestId(), warehouse: row?.warehouse || '', bins: row?.code || '', status: row?.status === 'INACTIVE' ? 'INACTIVE' : 'ACTIVE' }
}
function closeLocation() { if (canLeave()) locationForm.value = undefined }
async function saveLocation() {
  const input = locationForm.value
  if (!input || saving.value) return
  saving.value = true; formError.value = ''
  try {
    if (location.value) {
      const { id, revision, warehouse, code } = location.value
      await warehouseOperationsApi.saveLocation({ factory_id: 'huakang-c', request_id: input.request_id, id, expected_revision: revision, warehouse, code, status: input.status })
      notice.value = '仓位状态已保存。'
    } else {
      const { request_id, warehouse, bins } = input
      const result = await semiMasterApi.addLocations({ request_id, warehouse, bins })
      notice.value = `新增 ${result.created} 个仓位，已有 ${result.skipped} 个。`
    }
    frozen.value = false; locationForm.value = undefined; await load()
  } catch (e) {
    const code = e instanceof AxiosError ? e.response?.status : undefined
    frozen.value = !code || code === 408 || code >= 500
    formError.value = frozen.value ? '保存结果待确认。请用原内容重试。' : getApiErrorMessage(e)
  } finally { saving.value = false }
}
async function presets() {
  if (saving.value) return
  presetsRequest.value ||= warehouseRequestId()
  saving.value = true; error.value = ''
  try {
    const result = await semiMasterApi.presets(presetsRequest.value)
    presetsRequest.value = ''
    notice.value = `新增 ${result.records.length} 个加工状态，已有 ${result.skipped} 个。`
    await load()
  } catch (e) {
    const code = e instanceof AxiosError ? e.response?.status : undefined
    if (code && code < 500 && code !== 408) presetsRequest.value = ''
    error.value = presetsRequest.value ? '建档结果待确认。请重试原请求。' : getApiErrorMessage(e)
  } finally { saving.value = false }
}
</script>

<template>
  <section class="semi-catalog">
    <header class="warehouse-table-heading"><div><h2>{{ titles[view] }}</h2></div></header>
    <p v-if="loading" class="semi-catalog-message" role="status">正在读取基础资料…</p>
    <p v-if="error" class="semi-catalog-message text-destructive" role="alert">{{ error }} <Button variant="outline" size="sm" @click="load()">刷新</Button></p>
    <p v-if="notice && !loading" class="semi-catalog-message" role="status">{{ notice }}</p>
    <template v-if="catalog">
      <div class="semi-catalog-toolbar"><label><span class="semi-nowrap">资料状态</span><Select v-model="status"><SelectTrigger aria-label="筛选资料状态"><SelectValue /></SelectTrigger><SelectContent class="semi-modal-select z-[160]"><SelectItem value="ALL">全部状态</SelectItem><SelectItem value="ACTIVE">启用</SelectItem><SelectItem value="INACTIVE">停用</SelectItem></SelectContent></Select></label><Button v-if="search || status !== 'ALL'" variant="outline" size="sm" @click="search = ''; status = 'ALL'">清空筛选</Button><div class="warehouse-heading-actions semi-catalog-refresh"><Button variant="outline" :disabled="loading||saving" @click="load()">刷新</Button><Button v-if="view==='locations'&&canManage" @click="openLocation()">新增仓位</Button></div></div>
      <div v-if="view === 'locations'" class="warehouse-table-scroll">
        <table><thead><tr><th>仓库</th><th>仓位</th><th>状态</th><th v-if="canManage" class="semi-catalog-actions">操作</th></tr></thead><tbody>
          <tr v-for="row in locations" :key="row.id"><td>{{ row.warehouse }}</td><td>{{ row.code }}</td><td class="semi-nowrap">{{ stateLabel(row.status) }}</td><td v-if="canManage" class="semi-catalog-actions"><Button size="sm" variant="outline" @click="openLocation(row)">维护状态</Button></td></tr>
        </tbody></table><p v-if="!locations.length" class="semi-catalog-message" role="status">{{ search || status !== 'ALL' ? '没有匹配的仓位。' : '暂无仓位。' }}</p>
      </div>
      <section v-for="kind in view === 'locations' ? [] : kinds" :key="kind" class="semi-catalog-group">
        <header><h3>{{ semiMasterLabels[kind] }}</h3><div v-if="canManage" class="warehouse-heading-actions"><Button v-if="kind === 'PROCESS_STATE'" variant="outline" size="sm" :disabled="saving" @click="presets">{{ presetsRequest ? '重试预置建档' : '建立常用状态' }}</Button><Button size="sm" @click="editor = { kind }">新增{{ semiMasterLabels[kind] }}</Button></div></header>
        <div class="warehouse-table-scroll"><table><thead><tr><th>编码</th><th>名称</th><th v-if="kind !== 'UNIT'">资料</th><th>状态</th><th v-if="canManage" class="semi-catalog-actions">操作</th></tr></thead><tbody><tr v-for="row in records(kind)" :key="row.id"><td>{{ row.code }}</td><td>{{ row.name }}</td><td v-if="kind !== 'UNIT'">{{ metadata(row) || '—' }}</td><td class="semi-nowrap">{{ stateLabel(row.status) }}</td><td v-if="canManage" class="semi-catalog-actions"><Button variant="outline" size="sm" @click="editor = { kind, record: row }">维护</Button></td></tr></tbody></table></div>
        <p v-if="!records(kind).length" class="semi-catalog-message" role="status">{{ search || status !== 'ALL' ? '没有匹配的资料。' : `暂无${semiMasterLabels[kind]}资料。` }}</p>
      </section>
    </template>
    <SemiFeeWorkspace v-if="view==='partners'" mode="quotes" />
    <SemiMasterEditor v-if="editor && catalog" :kind="editor.kind" :record="editor.record" :records="catalog.records" @busy="editorBusy = $event" @close="editor = undefined" @saved="editor = undefined; editorBusy = false; notice = '资料已保存。'; load()" />
    <WarehouseDetailDialog v-if="locationForm" :title="location ? '维护仓位状态' : '新增仓位'" :icon="MapPin" close-label="关闭仓位资料" @close="closeLocation">
      <form id="semi-location-form" class="semi-editor-fields" @submit.prevent="saveLocation">
        <label>所属仓库<Input v-model.trim="locationForm.warehouse" maxlength="64" required :disabled="saving || frozen" :readonly="!!location" /></label>
        <label>{{ location ? '仓位编码' : '仓位编码或区间' }}<Textarea v-model.trim="locationForm.bins" required :maxlength="33000" :disabled="saving || frozen" :readonly="!!location" placeholder="例如 A01-A20、B01" /></label>
        <label v-if="location">状态<Select v-model="locationForm.status" :disabled="saving || frozen"><SelectTrigger aria-label="仓位状态"><SelectValue /></SelectTrigger><SelectContent class="semi-modal-select z-[160]"><SelectItem value="ACTIVE">启用</SelectItem><SelectItem value="INACTIVE">停用</SelectItem></SelectContent></Select></label>
      </form><p v-if="formError" class="mt-3 text-sm text-destructive" role="alert">{{ formError }}</p>
      <template #actions><Button variant="outline" :disabled="saving || frozen" @click="closeLocation">取消</Button><Button type="submit" form="semi-location-form" :disabled="saving">{{ frozen ? '重试保存' : '保存仓位' }}</Button></template>
    </WarehouseDetailDialog>
  </section>
</template>
