<script setup lang="ts">
import { FileSpreadsheet, ScanLine, ListChecks, FileCheck2 } from '@lucide/vue'
import { computed, reactive, ref, onMounted, onBeforeUnmount, watch } from 'vue'
import axios from 'axios'
import { shanghaiTime } from './display'
import { Button } from '@/components/ui/button'
import type { PlanningApi } from '@/api/injectionPlanning'
const props = defineProps<{ api: PlanningApi; actions: string[]; initialBatch?:string; initialRow?:string }>()
const emit = defineEmits<{ dirty: [boolean] }>()
type Summary = { id: string; state: string; version: number; mode: string }
type Batch = Summary & {
  failure: string
  profile_id: string | null
  approved_mapping?: Record<string, string> | null
  profile_version?: number | null
  region_end: number | null
  coverage: {
    mapping?: Record<string, string>
    layout?: { profile_key: string | null; plan_sheet: string | null }
    regions?: { scheduled?: number[]; waiting?: number[] }
    sheet_count?: number
    counts?: Record<string, number>
    sheets?: Record<string, { retained_rows: number }>
  }
}
type Update = {
  expected_version: number
  required_shots?: number
  required_sets?: number
  internal_due?: string
}
type Row = {
  id: string
  sheet: string
  row_no: number
  category: string
  version: number
  machine: string
  issues: string[]
  issue_details?: {
    code: string
    severity: string
    cell: string | null
    raw: string | null
    resolution: string | null
    reviewer: string | null
    reviewed_at: string | null
  }[]
  cells: Record<string, { v?: string; t: string; formula?: string; anchor_formula?: string; shared_anchor?: string }>
  mapped: Record<string, { field: string; value: string; source: string }>
  reference_codes?: Record<string, string>
  shifts: { column: string; date: string; shift: string; value: string | null }[]
  decision: {
    resolution?: string
    reason?: string
    coverage_evidence?: string
    machine_id?: string
    mold_id?: string
    process_version?: string
    observed_state?: string
    basis?: string
    field_shots?: number
    price?: { amount: string; currency: string; evidence: string }
    allocations?: { demand_id: string; shots: number; demand_update?: Update }[]
  }
}
type Choice = { id: string; code: string; version_id: string; version: number }
function identityFields(row: Row) {
  return Object.values(row.mapped ?? {}).filter(
    (item) => ['order', 'mold', 'product'].includes(item.field) && item.value,
  )
}
type Preview = {
  id: string
  state: string
  base_revision: number
  fingerprint: string
  cutoff: string
  source_digest: string
  shift_version: string
  operation_id?: string
  entries: {
    row_no: number
    observed_state: string
    coverage_evidence: string
    machine_id: string
    mold_id: string
    machine_code?: string
    mold_code?: string
    process_code?: string
    process_version: string
    allocations: { demand_id: string; code?: string; shots: number }[]
    changes: { classification: string; delta: Record<string, unknown> }[]
    price?: { amount: string; currency: string }
    totals: { opening: number; before: number; after: number; cached: string | null } | null
  }[]
}
const can = (a: string) => props.actions.includes(a)
const batches = ref<Summary[]>([]),
  batch = ref<Batch>(),
  rows = ref<Row[]>([]),
  previews = ref<Preview[]>([])
const revision = ref(0),
  mode = ref('initial'),
  file = ref<File>(),
  current = ref(props.initialBatch || ''),
  busy = ref(false),
  err = ref(''),
  loadError = ref(''),
  notice = ref('')
const category = ref('detail'),
  resolutionFilter = ref(''),
  issue = ref(''),
  offset = ref(0),
  selected = ref<string[]>([]),
  focus = ref<Row>(),
  dirty = ref(false)
const rowQuery = ref(''),
  newColumn = ref(''),
  newMapping = ref('')
const fieldNames: Record<string, string> = {
  machine: '机号',
  mold: '工模',
  order: '原单号',
  product: '货号',
  name: '名称',
  sets: '需求套数',
  shots: '订单啤数',
  cumulative: '累计已啤',
  balance: '欠数',
  internal_due: '内部交期',
  note: '备注',
  daily_target: '计划日目标',
  gripper: '夹具',
  minimum_a: '工模参考机安',
  arm_process: '单双臂及特殊工艺',
  process_note: '工艺备注',
  setup: '原表转模转色时长',
  finish: '原表预计完工',
  stock: '原表预计入库',
  slack: '原表交期差',
}
const differences = ref<{
  base_batch: string | null
  scope_complete: boolean
  unresolved: number
  missing_count: number
  missing: { id: string; code: string }[]
}>()
const templates = ref<{ id: string; version: number; mapping: Record<string, string> }[]>([]),
  profilePick = ref('')
type AuxiliaryRead = 'templates' | 'differences' | 'choices'
const readSequence = { templates: 0, differences: 0, choices: 0 }
const auxiliaryErrors = reactive({ templates: '', differences: '', choices: '' })
const shownErrors = computed(() => [
  ...new Set([err.value, loadError.value, ...Object.values(auxiliaryErrors)].filter(Boolean)),
])
function resetRead(key: AuxiliaryRead) {
  ++readSequence[key]
  auxiliaryErrors[key] = ''
}
async function readForBatch<T>(
  key: AuxiliaryRead,
  read: (id: string) => Promise<T>,
  accept: (value: T) => void,
) {
  const id = current.value
  const generation = ++readSequence[key]
  const isCurrent = () => generation === readSequence[key] && id === current.value
  try {
    const value = await read(id)
    if (isCurrent()) {
      auxiliaryErrors[key] = ''
      accept(value)
    }
  } catch (e) {
    if (isCurrent()) auxiliaryErrors[key] = message(e)
  }
}
function findTemplates() {
  return readForBatch(
    'templates',
    (id) => props.api.get<{ data: typeof templates.value }>('/imports/' + id + '/profiles'),
    (result) => {
      templates.value = result.data
      profilePick.value = result.data[0]?.id ?? ''
      notice.value = result.data.length ? '' : '本厂暂无同结构的批准模板。'
    },
  )
}
function diff() {
  return readForBatch(
    'differences',
    (id) => props.api.get<NonNullable<typeof differences.value>>('/imports/' + id + '/differences'),
    (result) => {
      differences.value = result
    },
  )
}
function removeMapping(col: string) {
  delete mapping.value[col]
  noteDirty()
}
function addAllocation() {
  extras.value.push({ demand_id: '', shots: undefined })
  noteDirty()
}
function addMapping() {
  const col = newColumn.value.trim().toUpperCase()
  if (!/^[A-Z]{1,2}$/.test(col) || !newMapping.value) return
  mapping.value = { ...mapping.value, [col]: newMapping.value }
  newColumn.value = ''
  noteDirty()
}
const cutoff = ref(''),
  region = ref<number>(),
  mapping = ref<Record<string, string>>({}),
  rangeReason = ref(''),
  templateReason = ref(''),
  confirmReason = ref(''),
  reason = ref(''),
  evidence = ref('')
const machine = ref(''),
  mold = ref(''),
  process = ref(''),
  demand = ref(''),
  count = ref<number>(),
  state = ref('pending'),
  basis = ref('shifts'),
  fieldShots = ref<number>(),
  shift = ref('')
const lookup = ref(''),
  choices = ref<Record<string, Choice[]>>({}),
  chosenPreview = ref(''),
  receipt = ref('')
const outstanding = ref<{ path: string; body: Record<string, unknown>; id: string }>()
const draftBase = ref<{ row: string; rowVersion: number; batchVersion: number; factoryRevision: number }>()
const extras = ref<{ demand_id: string; shots: number | undefined }[]>([]),
  newShots = ref<number>(),
  newSets = ref<number>(),
  newDue = ref(''),
  priceAmount = ref(''),
  currency = ref(''),
  priceEvidence = ref('')
const errors: Record<string, string> = {
  zero_cache_no_shifts: '累计缓存为零、班次未登记',
  missing_total_with_shifts: '有班次记录、缺累计',
  multiple_positive_shifts: '多个班次有量',
  unresolved_shift: '班次归属待核实',
  negative_shift: '班次含负数，需核对更正依据',
  missing_total_no_shifts: '累计及班次均未登记',
  cumulative_mismatch: '累计与班次净额不符',
  machine_reference_conflict: '工模参考机安高于机台标示',
  external_engineering_reference: '工程要求来自外链缓存',
  setup_stale_reference: '转模转色公式沿用旧列',
  waiting_region_review: '待排区域及需求归属待核',
  missing_quantity: '缺少数量',
  formula_error: '公式错误',
  identity_review: '核对需求身份',
  cutoff_review: '核对交班截止',
  process_or_release_review: '工艺或质量待核实',
  identifier_precision: '编号精度待核实',
  unclassified: '未分类',
}
const states: Record<string, string> = {
  queued: '等候解析',
  parsing: '解析中',
  ready: '待核对',
  failed: '解析失败',
  cancelled: '已取消',
  confirmed: '已接管',
  frozen: '已冻结',
  committed: '已确认',
}
const labels: Record<string, string> = {
  machine: '机台',
  mold_instance: '实体模',
  process: '工艺版本',
  demand: '稳定需求',
  shift: '班次版本',
}
const permissions = computed(() => can('import_preview'))
const showUploader = ref(false)
const snapshot = computed(() => previews.value.find((p) => p.id === chosenPreview.value))
const selectedLinks = computed<Record<string, string>>(() => ({
  machine: machine.value,
  mold_instance: mold.value,
  process: process.value,
  demand: demand.value,
  shift: shift.value,
}))
const savedCodes = computed(() => {
  const codes = new Map<string, string>(Object.entries(focus.value?.reference_codes ?? {}))
  for (const preview of previews.value) {
    for (const row of preview.entries) {
      if (row.machine_code) codes.set(row.machine_id, row.machine_code)
      if (row.mold_code) codes.set(row.mold_id, row.mold_code)
      if (row.process_code) codes.set(row.process_version, row.process_code)
      for (const a of row.allocations) if (a.code) codes.set(a.demand_id, a.code)
    }
  }
  return codes
})
function choiceId(kind: string, choice: Choice) {
  return kind === 'shift' || kind === 'process' ? choice.version_id : choice.id
}
function savedOption(kind: string, id: string) {
  return id && !choices.value[kind]?.some((choice) => choiceId(kind, choice) === id)
}
watch(
  chosenPreview,
  () => {
    confirmReason.value = ''
  },
  { flush: 'sync' },
)
const wholeTime = () =>
  cutoff.value ? cutoff.value + (cutoff.value.length === 16 ? ':00' : '') + '+08:00' : ''
let timer: ReturnType<typeof setTimeout> | undefined,
  seq = 0,
  pendingCommand: { key: string; id: string } | undefined
function noteDirty() {
  dirty.value = true
  emit('dirty', true)
}
function clearDraft() {
  dirty.value = false
  emit('dirty', false)
  selected.value = []
  focus.value = undefined
  reason.value = ''
  evidence.value = ''
  machine.value = ''
  mold.value = ''
  process.value = ''
  demand.value = ''
  count.value = undefined
  fieldShots.value = undefined
  shift.value = ''
  pendingCommand = undefined
  extras.value = []
  newShots.value = undefined
  newSets.value = undefined
  newDue.value = ''
  priceAmount.value = ''
  currency.value = ''
  priceEvidence.value = ''
}
function message(e: unknown) {
  const v = axios.isAxiosError(e) ? e.response?.data?.detail : undefined
  return typeof v === 'string'
    ? v
    : axios.isAxiosError(e) && e.response?.status === 422
      ? '字段或核对依据不完整。'
      : '请求未完成，可重试并核对回执。'
}
const targetRow=ref(props.initialRow || '')
async function reload() {
  const n = ++seq
  clearTimeout(timer)
  try {
    const result = await props.api.get<{ data: Summary[]; meta: { factory_revision: number } }>('/imports')
    if (n !== seq) return
    batches.value = result.data
    revision.value = result.meta.factory_revision
    if (!current.value) {
      loadError.value = ''
      return
    }
    const url = '/imports/' + current.value
    const [b, r, p] = await Promise.all([
      props.api.get<Batch>(url),
      permissions.value
        ? props.api.get<{ data: Row[] }>(url + '/rows', {
            ...(targetRow.value ? {row_id:targetRow.value}:{}),
            category: targetRow.value ? '' : category.value,
            resolution: resolutionFilter.value,
            issue: issue.value,
            offset: offset.value,
            limit: 30,
            q: rowQuery.value,
          })
        : { data: [] },
      permissions.value || can('import_confirm')
        ? props.api.get<{ data: Preview[] }>(url + '/previews')
        : { data: [] },
    ])
    if (n !== seq) return
    batch.value = b
    loadError.value = ''
    rows.value = r.data
    previews.value = p.data
    if(targetRow.value){
      const target=r.data.find(item=>item.id===targetRow.value)
      if(target) pick(target)
      else loadError.value='该批次下找不到指定来源行。'
      targetRow.value=''
    }
    if (!dirty.value) {
      region.value = b.region_end ?? undefined
      mapping.value = { ...(b.approved_mapping ?? b.coverage.mapping) }
    }
    if (!p.data.some((v) => v.id === chosenPreview.value)) chosenPreview.value = p.data[0]?.id ?? ''
    if (['parsing', 'queued'].includes(b.state)) timer = setTimeout(reload, 1800)
  } catch (e) {
    if (n === seq) loadError.value = message(e)
  }
}
function switchBatch(event: Event) {
  const control = event.currentTarget as HTMLSelectElement
  const id = control.value
  if (dirty.value && !window.confirm('放弃当前未保存的核对？')) {
    control.value = current.value
    return
  }
  ++seq
  clearTimeout(timer)
  clearDraft()
  current.value = id
  loadError.value = ''
  showUploader.value = false
  chosenPreview.value = ''
  confirmReason.value = ''
  rangeReason.value = ''
  templateReason.value = ''
  choices.value = {}
  for (const key of ['templates', 'differences', 'choices'] as const) resetRead(key)
  batch.value = undefined
  templates.value = []
  profilePick.value = ''
  differences.value = undefined
  rows.value = []
  previews.value = []
  offset.value = 0
  receipt.value = ''
  err.value = ''
  notice.value = ''
  void reload()
}
async function action(fn: () => Promise<unknown>, ok: string) {
  if (busy.value) return
  busy.value = true
  err.value = ''
  notice.value = ''
  try {
    await fn()
    notice.value = ok
    dirty.value = false
    emit('dirty', false)
    pendingCommand = undefined
    await reload()
  } catch (e) {
    err.value = message(e)
    await reload()
  } finally {
    busy.value = false
  }
}
async function command<T>(path: string, body: Record<string, unknown>) {
  const key = JSON.stringify([path, body])
  if (pendingCommand?.key !== key) pendingCommand = { key, id: crypto.randomUUID() }
  const id = pendingCommand.id,
    frozen = { ...body, operation_id: id }
  outstanding.value = { path, body: frozen, id }
  try {
    const result = await props.api.post<T>(path, frozen)
    outstanding.value = undefined
    return result
  } catch (e) {
    if (axios.isAxiosError(e) && e.response && e.response.status < 500) {
      outstanding.value = undefined
      throw e
    }
    try {
      const result = await props.api.get<T>('/commands/' + id)
      outstanding.value = undefined
      return result
    } catch {
      throw e
    }
  }
}
async function recover() {
  const last = outstanding.value
  if (!last) return
  try {
    await props.api.get('/commands/' + last.id)
  } catch (e) {
    if (!axios.isAxiosError(e) || e.response?.status !== 404) throw e
    await props.api.post(last.path, last.body)
  }
  receipt.value = last.id
  outstanding.value = undefined
}
async function doUpload() {
  if (file.value) {
    const result = await props.api.upload(file.value, mode.value)
    clearDraft()
    current.value = result.id
  }
}
function pick(r: Row) {
  if (focus.value?.id === r.id) return
  if (dirty.value && !window.confirm('放弃当前行未保存的核对？')) return
  clearDraft()
  focus.value = r
  selected.value = [r.id]
  draftBase.value = {
    row: r.id,
    rowVersion: r.version,
    batchVersion: batch.value!.version,
    factoryRevision: revision.value,
  }
  const d = r.decision
  reason.value = d.reason ?? ''
  evidence.value = d.coverage_evidence ?? ''
  machine.value = d.machine_id ?? ''
  mold.value = d.mold_id ?? ''
  process.value = d.process_version ?? ''
  state.value = d.observed_state ?? 'pending'
  basis.value = d.basis ?? 'shifts'
  fieldShots.value = d.field_shots
  demand.value = d.allocations?.[0]?.demand_id ?? ''
  count.value = d.allocations?.[0]?.shots
  extras.value = d.allocations?.slice(1) ?? []
  const u = d.allocations?.[0]?.demand_update
  newShots.value = u?.required_shots
  newSets.value = u?.required_sets
  newDue.value = u?.internal_due ?? ''
  priceAmount.value = d.price?.amount ?? ''
  currency.value = d.price?.currency ?? ''
  priceEvidence.value = d.price?.evidence ?? ''
}
function loadChoices() {
  if (!current.value || !cutoff.value) return
  return readForBatch(
    'choices',
    (id) =>
      Promise.all(
        Object.keys(labels).map(async (k) => {
          const result = await props.api.get<{ data: Choice[] }>('/imports/' + id + '/choices', {
            kind: k,
            at: wholeTime(),
            q: lookup.value,
          })
          return [k, result.data] as const
        }),
      ),
    (all) => {
      choices.value = Object.fromEntries(all)
    },
  )
}
watch(cutoff, () => {
  resetRead('choices')
  choices.value = {}
  void loadChoices()
})
function submitDecision(resolution: 'verified' | 'ignore') {
  if (
    resolution === 'verified' &&
    (!focus.value ||
      selected.value.length !== 1 ||
      selected.value[0] !== focus.value.id ||
      draftBase.value?.row !== focus.value.id)
  )
    throw Error('请选择正在核对的同一来源行。')
  const chosen =
    resolution === 'verified' ? [focus.value!] : rows.value.filter((r) => selected.value.includes(r.id))
  if (!chosen.length || !reason.value) throw Error('decision')
  const decisions = chosen.map((r) => ({
    row_id: r.id,
    expected_version: resolution === 'verified' ? draftBase.value!.rowVersion : r.version,
    reason: reason.value,
    resolution,
    ...(resolution === 'verified'
      ? {
          coverage_evidence: evidence.value,
          machine_id: machine.value,
          mold_id: mold.value,
          process_version: process.value,
          observed_state: state.value,
          basis: basis.value,
          field_shots: basis.value === 'field_observation' ? fieldShots.value : undefined,
          allocations: [
            {
              demand_id: demand.value,
              measure: 'shots',
              shots: batch.value?.mode === 'incremental' ? 0 : count.value,
              ...(batch.value?.mode === 'incremental' &&
              (newShots.value != null || newSets.value != null || newDue.value)
                ? {
                    demand_update: {
                      expected_version:
                        (r.decision.allocations?.[0]?.demand_id === demand.value
                          ? r.decision.allocations?.[0]?.demand_update?.expected_version
                          : undefined) ?? choices.value.demand?.find((x) => x.id === demand.value)?.version,
                      required_shots: newShots.value,
                      required_sets: newSets.value,
                      internal_due: newDue.value || undefined,
                    },
                  }
                : {}),
            },
            ...extras.value.map((a) => ({ ...a, measure: 'shots' })),
          ],
          ...(String(priceAmount.value).trim() !== ''
            ? {
                price: {
                  amount: String(priceAmount.value),
                  currency: currency.value,
                  evidence: priceEvidence.value,
                },
              }
            : {}),
        }
      : {}),
  }))
  return command('/imports/' + current.value + '/decisions', {
    decisions,
    expected_revision: resolution === 'verified' ? draftBase.value!.factoryRevision : revision.value,
    batch_version: resolution === 'verified' ? draftBase.value!.batchVersion : batch.value?.version,
    reason: reason.value,
  })
}
function freeze() {
  return props.api.post('/imports/' + current.value + '/preview', {
    row_id: focus.value?.id,
    expected_revision: revision.value,
    batch_version: batch.value?.version,
    cutoff: wholeTime(),
    shift_version: shift.value || undefined,
  })
}
async function confirm() {
  const p = snapshot.value
  if (!p || !confirmReason.value.trim()) return
  const result = await command<{ operation_id: string }>('/imports/' + current.value + '/confirm', {
    preview_id: p.id,
    fingerprint: p.fingerprint,
    expected_revision: p.base_revision,
    reason: confirmReason.value,
  })
  receipt.value = result.operation_id
  confirmReason.value = ''
}
function changePage(n: number, event?: Event, field?: 'category' | 'issue' | 'resolution') {
  const control = event?.currentTarget as HTMLSelectElement | undefined
  const filter = field && { category, issue, resolution: resolutionFilter }[field]
  if (dirty.value && !window.confirm('放弃未保存的行核对？')) {
    if (control && filter) control.value = filter.value
    return
  }
  if (control && filter) filter.value = control.value
  clearDraft()
  rows.value = []
  offset.value = n
  void reload()
}
const base = '/imports/'
onMounted(reload)
onBeforeUnmount(() => {
  ++seq
  for (const key of ['templates', 'differences', 'choices'] as const) resetRead(key)
  clearTimeout(timer)
})
function locateEvidence(id: string) {
  const element = document.getElementById(id)
  if (element instanceof HTMLDetailsElement) element.open = true
  element?.focus({ preventScroll: true })
  element?.scrollIntoView({ block: 'start' })
}
</script>
<template>
  <section class="station-page role-desk intake-desk" aria-label="Excel 接管核对">
    <header class="role-heading"><FileSpreadsheet :size="21"/><h2>Excel 接管核对</h2><span v-if="batch">{{ states[batch.state] ?? batch.state }}</span></header>
    <nav aria-label="接管工作区" class="intake-steps">
      <button @click="locateEvidence('intake-batches')"><FileSpreadsheet :size="15"/>原件与批次</button>
      <button v-if="batch?.state === 'ready' && (permissions || can('template_approve'))" @click="locateEvidence('intake-mapping')"><ScanLine :size="15"/>字段映射</button>
      <button v-if="batch?.state === 'ready' && permissions" @click="locateEvidence('intake-sources')"><ListChecks :size="15"/>来源核对</button>
      <button v-if="current && previews.length" @click="locateEvidence('intake-preview')"><FileCheck2 :size="15"/>冻结预览与回执</button>
    </nav>
    <section
      v-if="permissions && (!current || showUploader)"
      class="upload-zone flex flex-wrap items-end gap-3"
    >
      <label class="text-sm"
        >导入用途<select v-model="mode" class="mt-1 block rounded-md border p-2">
          <option value="initial">首次接管</option>
          <option value="incremental">增量需求</option>
          <option value="history">历史参考</option>
        </select></label
      >
      <label class="min-w-0 flex-1 text-sm"
        >Excel 原件<input
          type="file"
          accept=".xlsx"
          class="mt-1 block max-w-full text-sm"
          @change="file = ($event.target as HTMLInputElement).files?.[0]"
      /></label>
      <Button :disabled="busy || !file" @click="action(doUpload, '原件已登记。')">上传并解析</Button>
    </section>
    <section id="intake-batches" tabindex="-1" class="batch-strip flex flex-wrap items-center gap-x-4 gap-y-2">
      <div class="flex flex-wrap items-center gap-2">
        <h2 class="font-semibold">接管批次</h2>
        <select
          aria-label="选择接管批次"
          :value="current"
          class="max-w-full rounded-md border p-2 text-sm"
          :disabled="busy"
          @change="switchBatch"
        >
          <option value="">选择批次</option>
          <option v-for="b in batches" :key="b.id" :value="b.id">
            {{ b.id.slice(0, 12) }} · {{ states[b.state] ?? b.state }}
          </option></select
        ><Button variant="outline" size="sm" @click="reload">刷新</Button>
        <Button
          v-if="permissions && current"
          variant="outline"
          size="sm"
          :aria-expanded="showUploader"
          @click="showUploader = !showUploader"
          >{{ showUploader ? '收起上传' : '导入新文件' }}</Button
        >
      </div>
      <p v-if="!batches.length" class="text-sm text-muted-foreground">本厂暂无接管批次。</p>
      <div v-if="batch" class="flex flex-wrap items-center gap-2 text-sm">
        <strong>{{ states[batch.state] }}</strong
        ><span v-if="batch.coverage.sheet_count"
          >{{ batch.coverage.sheet_count }} 张工作表 · {{ batch.coverage.counts?.detail ?? 0 }} 个需求候选</span
        >
        <Button
          v-if="can('source_download') && can('cost_read')"
          variant="outline"
          size="sm"
          @click="action(() => api.download(current), '已读取受权原件。')"
          >下载原件</Button
        >
        <span v-if="batch.failure" role="alert">解析未完成（{{ batch.failure }}）</span>
        <Button
          v-if="permissions && ['queued', 'parsing', 'ready'].includes(batch.state)"
          variant="outline"
          size="sm"
          :disabled="busy"
          @click="
            action(() => api.post(base + current + '/cancel', { version: batch?.version }), '已取消批次。')
          "
          >取消批次</Button
        >
        <Button
          v-if="permissions && ['failed', 'cancelled'].includes(batch.state)"
          variant="outline"
          size="sm"
          @click="
            action(() => api.post(base + current + '/retry', { version: batch?.version }), '已重新排队。')
          "
          >重新解析</Button
        >
      </div>
    </section>
    <template v-if="batch?.state === 'ready' && (permissions || can('template_approve'))">
      <section
        v-if="permissions && batch.mode === 'incremental'"
        class="enterprise-panel space-y-2 rounded-xl p-4 text-sm"
      >
        <Button variant="outline" size="sm" @click="diff">对照上次接管的需求</Button
        ><template v-if="differences"
          ><p v-if="!differences.base_batch">暂无同结构的已确认首次接管批次。</p>
          <p v-else-if="!differences.scope_complete">来源区域还有 {{ differences.unresolved }} 行待核实。</p>
          <template v-else
            ><p>上次接管有 {{ differences.missing_count }} 个需求未在本文件核实出现，保留现有状态。</p>
            <ul>
              <li v-for="m in differences.missing" :key="m.id">{{ m.code }}</li>
            </ul></template
          ></template
        >
      </section>
      <details id="intake-mapping" tabindex="-1" class="intake-map text-sm">
        <summary class="cursor-pointer font-medium">工作表覆盖与字段映射</summary>
        <p class="mt-2 text-sm text-muted-foreground">
          {{
            batch.profile_version
              ? '当前采用已批准模板 v' + batch.profile_version
              : '当前显示原件识别建议，等待核对'
          }}
        </p>
        <p v-if="batch.coverage.layout?.plan_sheet" class="mt-2 text-sm">
          {{ batch.coverage.layout.plan_sheet }} · {{ batch.coverage.layout.profile_key }}
          <template v-if="batch.coverage.regions?.waiting">
            · 排机候选 {{ batch.coverage.regions.scheduled?.join('–') }} 行
            · 待排候选 {{ batch.coverage.regions.waiting.join('–') }} 行<span v-if="!batch.region_end">，范围待核</span>
          </template>
        </p>
        <ul class="my-2 grid gap-1 text-sm sm:grid-cols-2">
          <li v-for="(s, name) in batch.coverage.sheets" :key="name">
            {{ name }} · 保留 {{ s.retained_rows ?? 0 }} 行证据
          </li>
        </ul>
        <div class="flex flex-wrap gap-2">
          <div v-for="(target, col) in mapping" :key="col" class="flex items-center gap-1 text-xs">
            <label
              >{{ col }}
              <select
                v-model="mapping[col]"
                :disabled="!can('template_approve')"
                class="rounded border p-1"
                @change="noteDirty"
              >
                <option v-for="(label, k) in fieldNames" :key="k" :value="k">{{ label }}</option>
              </select></label
            ><button
              v-if="can('template_approve')"
              :aria-label="'移除' + col + '映射'"
              @click="removeMapping(String(col))"
            >
              移除
            </button>
          </div>
        </div>
        <div v-if="permissions" class="mt-3 flex flex-wrap items-center gap-2 text-sm">
          <Button size="sm" variant="outline" @click="findTemplates">查找本厂已批模板</Button
          ><template v-if="templates.length"
            ><select aria-label="已批模板版本" v-model="profilePick">
              <option v-for="t in templates" :key="t.id" :value="t.id">模板 v{{ t.version }}</option></select
            ><label
              >本文件末行
              <input v-model.number="region" type="number" min="4" max="4096" class="w-24 border" /></label
            ><label>范围依据 <input v-model="rangeReason" class="border" @input="noteDirty" /></label
            ><Button
              size="sm"
              :disabled="busy || !rangeReason.trim() || !region"
              @click="
                action(
                  () =>
                    command(base + current + '/profile', {
                      profile_id: profilePick,
                      batch_version: batch?.version,
                      expected_revision: revision,
                      reason: rangeReason,
                      region_end: region,
                    }),
                  '已应用本厂映射与经核来源区域。',
                )
              "
              >采用此版本</Button
            ></template
          >
        </div>
        <div v-if="can('template_approve')" class="mt-3 flex flex-wrap items-center gap-2 text-sm">
          <label>Excel 列标 <input v-model="newColumn" placeholder="例如 J" class="w-20 border p-1" /></label
          ><select aria-label="目标业务字段" v-model="newMapping">
            <option value="">请选择业务字段</option>
            <option v-for="(label, k) in fieldNames" :key="k" :value="k">{{ label }}</option></select
          ><Button variant="outline" size="sm" @click="addMapping">添加映射</Button>
        </div>
        <div v-if="can('template_approve')" class="mt-3 flex flex-wrap items-center gap-2 text-sm">
          <label
            >当前区末行
            <input
              type="number"
              min="4"
              max="4096"
              v-model.number="region"
              class="w-24 border p-1"
              @input="noteDirty"
          /></label>
          <label>依据 <input v-model="templateReason" class="rounded border p-1" @input="noteDirty" /></label
          ><Button
            size="sm"
            :disabled="busy || !region || !templateReason.trim()"
            @click="
              action(
                () =>
                  command('/import-profiles/approve', {
                    batch_id: current,
                    expected_revision: revision,
                    reason: templateReason,
                    mapping,
                    region_end: region,
                  }),
                '映射版本已批准。',
              )
            "
            >批准映射</Button
          >
          <Button
            v-if="batch.profile_id"
            size="sm"
            variant="outline"
            :disabled="busy || !templateReason.trim()"
            @click="
              action(
                () =>
                  command('/import-profiles/' + batch?.profile_id + '/retire', {
                    expected_revision: revision,
                    reason: templateReason,
                  }),
                '模板已停用。',
              )
            "
            >停用模板</Button
          >
        </div>
      </details>
      <div v-if="permissions" class="intake-panes">
        <section id="intake-sources" tabindex="-1" class="desk-pane intake-sources space-y-2">
          <h2 class="pane-title"><ListChecks :size="17"/>来源行与异常</h2>
          <div class="flex flex-wrap gap-2 text-sm">
            <select
              aria-label="行类型"
              :value="category"
              class="rounded-md border p-2"
              @change="changePage(0, $event, 'category')"
            >
              <option value="detail">需求候选</option>
              <option value="machine">机位分隔</option>
              <option v-if="batch.coverage.layout?.profile_key === 'huaxing-plan-v2'" value="waiting">待排候选</option>
              <option value="inspect">待分类</option>
              <option value="reference">原件参考</option>
              <option value="">所有保留行</option>
            </select>
            <select
              aria-label="处理状态"
              :value="resolutionFilter"
              class="rounded-md border p-2"
              @change="changePage(0, $event, 'resolution')"
            >
              <option value="">全部处理状态</option>
              <option value="pending">待核实</option>
              <option value="blocking">待处理的阻断项</option>
              <option value="verified">已核实</option>
              <option value="ignore">已排除</option>
            </select>
            <select
              aria-label="按异常筛选"
              :value="issue"
              class="rounded-md border p-2"
              @change="changePage(0, $event, 'issue')"
            >
              <option value="">全部异常</option>
              <option v-for="(name, k) in errors" :key="k" :value="k">{{ name }}</option>
            </select>
          </div>
          <form class="flex gap-2" @submit.prevent="changePage(0)">
            <input
              aria-label="原行、单号、工模或货号"
              v-model="rowQuery"
              placeholder="原行、单号、工模或货号"
              class="min-w-0 flex-1 rounded-md border p-2"
            /><Button size="sm" variant="outline">查找来源行</Button>
          </form>
          <div class="overflow-x-auto">
            <table class="w-full text-left text-sm">
              <thead class="border-b text-xs text-muted-foreground">
                <tr>
                  <th>选择</th>
                  <th>原件位置</th>
                  <th>需求身份</th>
                  <th>机位</th>
                  <th>核对结果</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="r in rows"
                  :key="r.id"
                  class="border-b"
                  :class="{ 'bg-primary/5': focus?.id === r.id }"
                >
                  <td>
                    <input
                      type="checkbox"
                      v-model="selected"
                      :value="r.id"
                      :aria-label="'选择第' + r.row_no + '行'"
                      @change="noteDirty"
                    />
                  </td>
                  <td>
                    <button
                      class="py-3 font-medium hover:underline"
                      :aria-current="focus?.id === r.id ? 'true' : undefined"
                      @click="pick(r)"
                    >
                      {{ r.sheet }} · {{ r.row_no }}
                    </button>
                  </td>
                  <td class="max-w-52 py-1.5 pr-2 text-xs">
                    <div v-for="item in identityFields(r)" :key="item.source" class="break-all">
                      <span class="text-muted-foreground">{{ fieldNames[item.field] }}</span> {{ item.value }}
                    </div>
                    <span
                      v-if="r.category === 'detail' && !identityFields(r).length"
                      class="text-muted-foreground"
                      >待核实</span
                    >
                  </td>
                  <td>{{ r.category === 'waiting' ? '待排' : r.machine || '—' }}</td>
                  <td>
                    {{
                      r.decision.resolution === 'verified'
                        ? '已核实'
                        : r.decision.resolution === 'ignore'
                          ? '已排除'
                          : (errors[r.issues[0] ?? ''] ?? '待核实')
                    }}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <p v-if="!rows.length" class="text-sm text-muted-foreground">本筛选没有来源行。</p>
          <div class="flex gap-2">
            <Button variant="outline" size="sm" :disabled="!offset" @click="changePage(offset - 30)"
              >上一页</Button
            ><Button variant="outline" size="sm" :disabled="rows.length < 30" @click="changePage(offset + 30)"
              >下一页</Button
            >
          </div>
        </section>
        <section class="desk-pane intake-proof space-y-3 text-sm" @input.capture="noteDirty">
          <h2 class="pane-title"><ScanLine :size="17"/>原格与核对依据</h2>
          <p v-if="!focus">选择来源行查看原值、班次和待核实项。</p>
          <template v-else
            ><strong>{{ focus.sheet }} · 第 {{ focus.row_no }} 行</strong>
            <ul v-if="focus.issue_details?.length" class="space-y-1 text-sm">
              <li v-for="item in focus.issue_details" :key="item.code">
                <span class="font-medium"
                  >{{
                    item.resolution === 'verified'
                      ? '来源行已核实 · 原标记'
                      : item.resolution === 'ignore'
                        ? '来源行已排除 · 原标记'
                        : ''
                  }}
                  {{ item.severity }}</span
                >
                · {{ errors[item.code] ?? item.code }}
                <span v-if="item.cell" class="text-muted-foreground"
                  >（{{ item.cell }} · {{ item.raw ?? '未登记' }}）</span
                >
                <small v-if="item.reviewed_at && item.reviewer" class="block text-muted-foreground"
                  >经办 {{ item.reviewer }} · {{ shanghaiTime(item.reviewed_at) }}</small
                >
              </li>
            </ul>
            <p v-else>{{ focus.issues.map((i) => errors[i] ?? i).join('、') }}</p>
            <details v-if="Object.keys(focus.mapped ?? {}).length">
              <summary>查看字段映射和识别值</summary>
              <dl class="max-h-64 divide-y overflow-auto">
                <div
                  v-for="m in focus.mapped"
                  :key="m.source"
                  class="flex flex-wrap justify-between gap-2 py-1"
                >
                  <dt>{{ fieldNames[m.field] ?? m.field }} · {{ m.source }}</dt>
                  <dd class="break-all">{{ m.value ?? '未登记' }}</dd>
                </div>
              </dl>
            </details>
            <details>
              <summary>查看原格和班次</summary>
              <dl class="max-h-64 divide-y overflow-auto">
                <div v-for="(c, k) in focus.cells" :key="k" class="grid grid-cols-[4rem_1fr] py-1">
                  <dt>{{ k }}{{ focus.row_no }}</dt>
                  <dd class="break-all">
                    {{ c.v ?? '未登记' }} <small v-if="c.formula">{{ c.formula }}</small>
                    <small v-else-if="c.anchor_formula">共享自 {{ c.shared_anchor }} · {{ c.anchor_formula }}</small>
                  </dd>
                </div>
              </dl>
              <p v-for="s in focus.shifts" :key="s.column">
                {{ s.date ?? '日期待核' }} {{ s.shift }} · {{ s.value ?? '未登记' }} 啤
              </p>
            </details></template
          >
          <label class="block"
            >核对理由<input v-model="reason" class="block w-full rounded-md border p-2" @input="noteDirty"
          /></label>
          <Button
            variant="outline"
            size="sm"
            :disabled="busy || !selected.length || !reason"
            @click="action(() => submitDecision('ignore'), '所选行已记录排除理由。')"
            >排除已选 {{ selected.length }} 行</Button
          >
          <label class="block"
            >交班截止（上海时间）<input
              type="datetime-local"
              v-model="cutoff"
              class="block w-full rounded-md border p-2"
              @input="noteDirty"
          /></label>
          <div class="flex gap-2">
            <input
              v-model="lookup"
              aria-label="查找关联档案"
              placeholder="关联档案编号"
              class="min-w-0 flex-1 rounded-md border p-2"
            /><Button variant="outline" size="sm" @click="loadChoices">查找</Button>
          </div>
          <label v-for="k in Object.keys(labels)" :key="k" class="block"
            >{{ labels[k] }}
            <select
              class="block w-full rounded-md border p-2"
              :value="selectedLinks[k]"
              @change="
                ((v) => {
                  if (k === 'machine') machine = v
                  else if (k === 'mold_instance') mold = v
                  else if (k === 'process') process = v
                  else if (k === 'demand') demand = v
                  else shift = v
                  noteDirty()
                })(($event.target as HTMLSelectElement).value)
              "
            >
              <option value="">待核实</option>
              <option v-if="savedOption(k, selectedLinks[k] ?? '')" :value="selectedLinks[k]">
                已核记录 · {{ savedCodes.get(selectedLinks[k] ?? '') ?? selectedLinks[k] }}
              </option>
              <option v-for="v in choices[k]" :key="v.id" :value="choiceId(k, v)">
                {{ v.code }} · v{{ v.version }}
              </option>
            </select></label
          >
          <label class="block"
            >现场核对依据<input
              v-model="evidence"
              class="block w-full rounded-md border p-2"
              @input="noteDirty"
          /></label>
          <label class="block"
            >实际状态<select v-model="state" class="ml-2 rounded border p-1">
              <option value="pending">待核实</option>
              <option value="waiting">未开工</option>
              <option value="in_machine">已核实在机</option>
            </select></label
          >
          <label class="block"
            >期初依据<select v-model="basis" class="ml-2 rounded border p-1">
              <option value="shifts">已核班次明细</option>
              <option value="field_observation">现场独立实点</option>
            </select></label
          >
          <label v-if="basis === 'field_observation'" class="block"
            >现场实点有效啤数<input
              v-model.number="fieldShots"
              type="number"
              min="0"
              class="ml-2 w-24 rounded border p-1"
          /></label>
          <label class="block"
            >此需求分摊有效啤数<input
              v-model.number="count"
              type="number"
              min="0"
              class="ml-2 w-24 rounded border p-1"
          /></label>
          <div v-for="(a, i) in extras" :key="i" class="grid grid-cols-2 gap-2">
            <label
              >其他分摊需求<select v-model="a.demand_id" class="w-full rounded border p-1">
                <option v-if="savedOption('demand', a.demand_id)" :value="a.demand_id">
                  已核记录 · {{ savedCodes.get(a.demand_id) ?? a.demand_id }}
                </option>
                <option v-for="v in choices.demand" :key="v.id" :value="v.id">{{ v.code }}</option>
              </select></label
            ><label
              >分摊有效啤数<input
                type="number"
                min="0"
                v-model.number="a.shots"
                class="w-full rounded border p-1"
            /></label>
          </div>
          <button type="button" class="rounded border px-2 py-1" @click="addAllocation">增加分摊需求</button>
          <fieldset v-if="batch.mode === 'incremental'" class="space-y-2">
            <legend>本次订单变更</legend>
            <label class="block"
              >确认需求啤数 <input type="number" min="0" v-model.number="newShots" class="w-24 border" /></label
            ><label class="block"
              >确认需求套数 <input type="number" min="0" v-model.number="newSets" class="w-24 border" /></label
            ><label class="block">注塑内部交期 <input type="date" v-model="newDue" class="border" /></label>
          </fieldset>
          <details v-if="can('cost_read')">
            <summary>核对本行单价</summary>
            <label class="block"
              >每啤金额
              <input v-model="priceAmount" type="text" inputmode="decimal" class="w-24 border" /></label
            ><label class="block">核实币种 <input v-model="currency" maxlength="3" class="w-20 border" /></label
            ><label class="block">工程计价依据 <input v-model="priceEvidence" class="border" /></label>
          </details>
          <p v-if="selected.length > 1">当前选择 {{ selected.length }} 行。逐笔分摊请分别保存。</p>
          <div class="flex flex-wrap gap-2">
            <Button
              size="sm"
              :disabled="busy || focus?.category !== 'detail' || selected.length !== 1 || selected[0] !== focus?.id || !reason || !evidence"
              @click="action(() => submitDecision('verified'), '逐行核对已保存。')"
              >保存核对</Button
            >
            <Button
              size="sm"
              variant="outline"
              :disabled="busy || focus?.category !== 'detail' || !cutoff || (batch.mode === 'initial' && !shift)"
              @click="action(freeze, '依赖组预览已冻结。')"
              >冻结本组预览</Button
            >
          </div>
        </section>
      </div>
    </template>
    <section v-if="current && previews.length" id="intake-preview" tabindex="-1" class="desk-pane intake-preview space-y-3 text-sm">
      <h2 class="text-lg font-semibold">冻结预览与回执</h2>
      <select v-model="chosenPreview" aria-label="选择冻结预览" class="max-w-full rounded border p-2">
        <option v-for="p in previews" :key="p.id" :value="p.id">
          {{ shanghaiTime(p.cutoff) }} · {{ p.entries.length }} 行 · {{ states[p.state] }}
        </option>
      </select>
      <template v-if="snapshot"
        ><p class="break-all text-xs text-muted-foreground">
          {{ batch?.mode === 'incremental' ? '资料截止' : '交班截止' }} {{ shanghaiTime(snapshot.cutoff) }}
          <span v-if="snapshot.shift_version"> · 班次版本 {{ snapshot.shift_version }}</span> · 原件
          {{ snapshot.source_digest }}
        </p>
        <ul class="divide-y">
          <li v-for="r in snapshot.entries" :key="r.row_no" class="space-y-1 break-words py-2">
            <strong
              >第 {{ r.row_no }} 行 ·
              {{ r.totals ? '期初 ' + r.totals.opening + ' 啤' : '本次不建立期初' }}</strong
            >
            <p v-if="r.totals">
              Excel 累计 {{ r.totals.cached ?? '未登记' }} · 截止前 {{ r.totals.before }} · 截止后
              {{ r.totals.after }}
            </p>
            <p class="break-all">
              机台 {{ r.machine_code ?? r.machine_id }} · 实体模 {{ r.mold_code ?? r.mold_id }} · 工艺
              {{ r.process_code ?? r.process_version }} ·
              {{
                r.observed_state === 'in_machine'
                  ? '已核在机'
                  : r.observed_state === 'waiting'
                    ? '未开工'
                    : '待核实'
              }}
            </p>
            <p v-for="a in r.allocations" :key="a.demand_id" class="break-all">
              需求 {{ a.code ?? a.demand_id }}<span v-if="r.totals"> · 分摊 {{ a.shots }} 啤</span>
            </p>
            <p v-for="(c, i) in r.changes" :key="i">
              {{
                c.classification === 'changed'
                  ? '修订订单'
                  : c.classification === 'unchanged'
                    ? '既有一致'
                    : '新增候选'
              }}
              <span v-if="c.delta.required_shots != null"> · 所需有效啤 {{ c.delta.required_shots }} 啤</span>
              <span v-if="c.delta.required_sets != null"> · 需求套数 {{ c.delta.required_sets }} 套</span>
              <span v-if="c.delta.due"> · 注塑内部交期 {{ c.delta.due }}</span>
              <span v-if="c.classification === 'unchanged'"> · 无变更</span>
            </p>
            <p v-if="r.price">工程单价 {{ r.price.amount }} {{ r.price.currency }} / 啤</p>
            <p>核实依据 {{ r.coverage_evidence }}</p>
          </li>
        </ul></template
      >
      <template v-if="can('import_confirm')"
        ><label>确认依据 <input v-model="confirmReason" class="rounded border p-2" /></label>
        <Button
          :disabled="busy || !confirmReason.trim() || snapshot?.state !== 'frozen'"
          @click="action(confirm, '本组已确认。')"
          >{{ batch?.mode === 'incremental' ? '确认增量需求' : '确认期初与候选' }}</Button
        ></template
      >
      <p v-if="receipt" role="status" class="break-all">操作回执 {{ receipt }}</p>
      <Button
        v-if="snapshot?.operation_id"
        variant="outline"
        size="sm"
        @click="
          action(async () => {
            const r = await api.get<{ operation_id: string }>('/commands/' + snapshot?.operation_id)
            receipt = r.operation_id
          }, '已核对本人回执。')
        "
        >查看本人回执</Button
      >
    </section>
    <p v-for="problem in shownErrors" :key="problem" role="alert" class="rounded-md border p-3">
      {{ problem }}
    </p>
    <p role="status" v-if="notice">{{ notice }}</p>
    <Button
      v-if="outstanding"
      :disabled="busy"
      variant="outline"
      @click="action(recover, '已核对上次操作回执。')"
      >恢复上次操作回执</Button
    >
  </section>
</template>
