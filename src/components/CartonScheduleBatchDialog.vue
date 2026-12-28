<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, reactive, ref, watch } from 'vue'
import axios from 'axios'
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogDescription } from 'reka-ui'
import CartonOrderEditorForm from './CartonOrderEditorForm.vue'
import CartonSchedulePurchaseCheck from './CartonSchedulePurchaseCheck.vue'
import { hasSchedulePurchaseRisk } from '@/features/carton-procurement/schedulePurchaseCheck'
import CartonOrderPaperEditor from './CartonOrderPaperEditor.vue'
import { cartonBoxSpecificationError, invalidCartonBoxSpecification, normalizeCartonOrderSpecification } from '@/lib/cartonDimensionPaste'
import CartonOrderPaperSection from './CartonOrderPaperSection.vue'
import CartonOrderQuantityField from './CartonOrderQuantityField.vue'
import CartonQuantityRuleInput from './CartonQuantityRuleInput.vue'
import CartonPaperWeightFields from './CartonPaperWeightFields.vue'
import CartonOrderNoteField from './CartonOrderNoteField.vue'
import { cartonMasterApi, masterPaperOptions, masterDueRules, type MasterRecord } from '@/api/cartonMaster'
import { cartonProcurementApi } from '@/api/cartonProcurement'
import { cartonCustomerResponsibilitiesApi } from '@/api/cartonCustomerResponsibilities'
import { cartonScheduleBatchApi, type ScheduleBatchResult, type ScheduleBatchBody, type ScheduleBatchLineOverride } from '@/api/cartonScheduleBatch'
import { readScheduleSources } from '@/features/carton-procurement/scheduleSummary'
import { batchPaperPreview, batchPaperError, batchSourceError, batchWeightError, effectiveBatchWeights, emptyBatchPapers, isScheduleBox, matchesScheduleBatchSearch, pendingScheduleBatches, sameScheduleItem, scheduleBatchConfigurations, scheduleSourceKey, readScheduleBatchDraft, writeScheduleBatchDraft, clearScheduleBatchDraft, scheduleBatchDraftKey, type BatchPaper, type BatchOverrides, type ScheduleBatchPreview, type ScheduleBatchDraft } from '@/features/carton-procurement/scheduleBatch'
import { defaultCardRule, referencesAfterRemoval, reusableQuantityRule, ruleForPaperChange } from '@/features/carton-procurement/paperQuantity'
import { showPaperWeightInputs } from '@/features/carton-procurement/paperCatalog'
import { formatBusinessDate } from '@/lib/dateTime'
import { getApiErrorMessage } from '@/lib/http'
import { createRandomUuid } from '@/lib/randomUuid'
import '@/features/carton-procurement/layout.css'

// PACK-specific imports deliberately separate from the existing paper/quantity imports.
import { packagingScoped, packagingChanged, paperSignature, visiblePackagingAction, type PackagingAction } from '@/features/carton-procurement/packagingMatch'
import { schedulePacking, ensureRequiredBatchPapers, restoreBatchPaperMode, restoreBatchRowPaperMode, newBatchCardRule, batchCartonChoiceLines, batchCartonReferenceError, removeBatchCartonPaper, overridesAfterPaperRemoval, type RowPackagingChoice } from '@/features/carton-procurement/scheduleBatch'

const props = defineProps<{ open: boolean; factoryId: string; effectiveSelection?: boolean; viewerKey: string; identityKey: string; selection: ScheduleBatchPreview[]; expectedDraft?: string | null; defaultDimension?: 'cm' | 'inch' | 'mm' }>()
const emit = defineEmits<{ 'update:open': [value: boolean]; saved: [orders: ScheduleBatchResult[]]; 'remove-source': [row: ScheduleBatchPreview]; 'draft-change': []; 'close-auto-focus': [event: Event] }>()
const purchaseCheck = ref(false)
const rows = ref<ScheduleBatchPreview[]>([]), records = ref<MasterRecord[]>([]), papers = ref<BatchPaper[]>([])
const riskSources = computed(() => rows.value.map(row => row.source).filter(hasSchedulePurchaseRisk))
const planned = ref(''), configId = ref(''), configRevision = ref(0), error = ref(''), busy = ref(false), loading = ref(false), frozen = ref(false)
const note = ref(''), rush = ref(false), rushReason = ref(''), overrides = ref<BatchOverrides>({}), expanded = ref<string[]>([])
const weightOpen = reactive(new WeakMap<BatchPaper, boolean>())
const showWeightsFor = (paper: BatchPaper) =>
  weightOpen.get(paper) ?? (paper.net_weight_kg != null || paper.gross_weight_kg != null)
function togglePaperWeights(paper: BatchPaper) {
  weightOpen.set(paper, !showWeightsFor(paper))
}
const plannedDates = ref<Record<string, string>>({})
const changedRows = ref<Record<string, boolean>>({})
const changedSource = computed(() => rows.value.some(row => changedRows.value[scheduleSourceKey(row)]))
const effectiveDate = (row: ScheduleBatchPreview) => plannedDates.value[scheduleSourceKey(row)] || planned.value
const safetyLead = (row: ScheduleBatchPreview) => masterDueRules(records.value, row.source.customer_code || '').lead_days
function setRowDate(row: ScheduleBatchPreview, date: string) {
  const key = scheduleSourceKey(row)
  if (date) plannedDates.value[key] = date
  else delete plannedDates.value[key]
}
const storageError = ref(''), restored = ref(false), discardConfirm = ref(false), removeLastConfirm = ref(false)
const storedExists = ref(false), storageConflict = ref(false)
const reviewSearch = ref('')
const reviewSearchInput = ref<HTMLInputElement>()
const reviewPage = ref(1)
const reviewPageSize = 10
const matchingReviewRows = computed(() => rows.value.filter(({ source }) =>
  matchesScheduleBatchSearch(reviewSearch.value, source.contract_no, source.customer_po, source.source_reference)))
const reviewPageCount = computed(() => Math.max(1, Math.ceil(matchingReviewRows.value.length / reviewPageSize)))
const reviewRows = computed(() => matchingReviewRows.value.slice((reviewPage.value - 1) * reviewPageSize, reviewPage.value * reviewPageSize))
watch(reviewSearch, () => { reviewPage.value = 1 }, { flush: 'sync' })
watch(reviewPageCount, count => { reviewPage.value = Math.min(reviewPage.value, count) }, { flush: 'sync' })
const cacheKey = computed(() => `schedule:${props.identityKey}:${props.factoryId}`)
const configurations = computed(() => rows.value[0] ? scheduleBatchConfigurations(records.value, rows.value[0].source, packagingScoped(props.factoryId)) : [])
const scopedPack=computed(()=>packagingScoped(props.factoryId))
const mixedPack=computed(()=>scopedPack.value && (new Set(rows.value.map(r=>JSON.stringify(schedulePacking(r.source)))).size>1 || Object.keys(rowPackaging.value).length>0))
const rowPackaging=ref<Record<string,RowPackagingChoice>>({}), masterConfigAction=ref<PackagingAction|"">(""), canManagePackaging=ref(false)
const configuration = computed(() => configurations.value.find(row => row.id === configId.value))
const configChanged = computed(() => !!configId.value && (!configuration.value || configuration.value.revision !== configRevision.value))
let generation = 0, controller = new AbortController(), ready = false
let activeScope: { identity: string; factory: string } | null = null
const qualityOptions = computed(() => masterPaperOptions(records.value, 'paper_quality'))
const packagingOptions = computed(() => masterPaperOptions(records.value, 'packaging_type'))
const specificationOptions = computed(() => masterPaperOptions(records.value, 'specification'))
const unitOptions = computed(() => [...new Set(['个', '张', '套', ...records.value.filter(row => row.kind === 'CONFIG' && row.status === 'ACTIVE').flatMap(row => (row.data.lines || []).map(line => line.unit).filter(Boolean))])])
const dimension = () => props.defaultDimension === 'inch' ? 'in' : props.defaultDimension || 'cm'
const businessTodayIso = () => formatBusinessDate(new Date().toISOString())
const packingDiffers = computed(() => new Set(rows.value.map(row => row.source.carton_rule)).size > 1)
function recordPapers(current:MasterRecord,required:ScheduleBatchPreview[]=rows.value):BatchPaper[] {
  const loaded=(current.data.lines||[]).map(line=>({...line,usage_quantity:isScheduleBox(line.packaging_type)?null:line.usage_quantity==null?null:Number(line.usage_quantity),dimension_unit:line.dimension_unit||'',quantity_rule:reusableQuantityRule(line.quantity_rule),net_weight_kg:line.net_weight_kg==null?null:Number(line.net_weight_kg),gross_weight_kg:line.gross_weight_kg==null?null:Number(line.gross_weight_kg)}))
  return scopedPack.value?ensureRequiredBatchPapers(loaded,required,dimension()):loaded
}
const hasManualPaper=(lines:BatchPaper[])=>lines.some(l=>l.paper_quality||l.specification||l.process_note||l.net_weight_kg!=null||l.gross_weight_kg!=null)

const rowCandidates=(row:ScheduleBatchPreview)=>scheduleBatchConfigurations(records.value,row.source,true)
function rowChoice(row:ScheduleBatchPreview):RowPackagingChoice {return rowPackaging.value[scheduleSourceKey(row)]!}
function chooseRow(row:ScheduleBatchPreview,id:string) {
  const current=rowCandidates(row).find(r=>r.id===id),key=scheduleSourceKey(row),old=rowPackaging.value[key]
  // An explicit selection keeps independently typed data; a fresh choice loads its own lines.
  const previous=rowCandidates(row).find(r=>r.id===old?.id)
  const preserve=old && hasManualPaper(old.lines) && (!previous || JSON.stringify(old.lines)!==JSON.stringify(recordPapers(previous,[row])))
  rowPackaging.value[key]={id:current?.id||'',revision:current?.revision||0,action:'',lines:preserve?ensureRequiredBatchPapers(old.lines,[row],dimension()):current?recordPapers(current,[row]):emptyBatchPapers([row],dimension())}
  if(!preserve)overrides.value[key]=[]
}
function initializeRows() { for(const row of rows.value){const set=rowCandidates(row);chooseRow(row,set.length===1?set[0]!.id:'')} }
function rowPapers(row:ScheduleBatchPreview) {return mixedPack.value?(rowChoice(row)?.lines||[]):papers.value}
function actualPapers(row:ScheduleBatchPreview,source:BatchPaper[]) {
  const packing=schedulePacking(row.source)||{}
  return source.map(l=>({...l,usage_quantity:isScheduleBox(l.packaging_type)?packing[['普通箱','半翼箱'].includes(l.packaging_type)?'外箱':l.packaging_type]??null:l.usage_quantity}))
}
function rowChanged(row:ScheduleBatchPreview) {
  const choice=mixedPack.value?rowChoice(row):{id:configId.value,lines:papers.value}
  const current=records.value.find(r=>r.id===choice?.id)
  return !!current && packagingChanged(current,actualPapers(row,choice.lines),row.source.product_name||'')
}
function rowAction(row:ScheduleBatchPreview) {
  const selected=rowChoice(row)
  return visiblePackagingAction(selected.action,!!selected.id,rowChanged(row),canManagePackaging.value)
}
const sharedAction=()=>visiblePackagingAction(masterConfigAction.value,!!configId.value,rows.value.some(row=>rowChanged(row)),canManagePackaging.value)
function changeRowPaperKind(row:ScheduleBatchPreview,index:number) {
  const choice=rowChoice(row)
  const key=scheduleSourceKey(row)
  overrides.value[key]=restoreBatchRowPaperMode(choice.lines,index,overrides.value[key])
  choice.action=''
}
function addRowPaper(row:ScheduleBatchPreview) {
  const lines=rowChoice(row).lines
  if(lines.length>=50)return
  lines.push({packaging_type:'',paper_quality:'',specification:'',dimension_unit:dimension(),unit:'个',usage_quantity:null,quantity_rule:newBatchCardRule(lines)})
}
function removeRowPaper(row:ScheduleBatchPreview,index:number) {
  const key = scheduleSourceKey(row)
  const lines = rowChoice(row).lines
  if (lines.length <= 1 || !lines[index]) return
  overrides.value[key] = overridesAfterPaperRemoval(lines, index, overrides.value[key])
  removeBatchCartonPaper(lines, index)
}
function snapshot(): ScheduleBatchDraft {
  return JSON.parse(JSON.stringify({ preview: rows.value, papers: papers.value, planned: planned.value, configId: configId.value, configRevision: configRevision.value,
    packingChoices:rowPackaging.value,masterConfigAction:masterConfigAction.value, note: note.value, rush: rush.value, rushReason: rushReason.value, overrides: overrides.value, plannedDates: plannedDates.value,
    leadDays: Object.fromEntries(rows.value.map(row => [scheduleSourceKey(row), safetyLead(row)])), attempt: pendingScheduleBatches.get(cacheKey.value) }))
}
// Capture the editable defaults after configuration and source hydration have finished.
let initialFields = '', lastSavedFields = ''
let storedRaw: string | null = null
const editableFields = () => JSON.stringify([rows.value.map(scheduleSourceKey), papers.value, planned.value, configId.value, configRevision.value,
  note.value, rush.value, rushReason.value, overrides.value, plannedDates.value,rowPackaging.value,masterConfigAction.value])
function assertCurrentDraft() {
  if (window.localStorage.getItem(scheduleBatchDraftKey(props.identityKey, props.factoryId)) !== storedRaw) {
    storageConflict.value = true
    throw new Error('这份批量草稿已在其他页面更新，本页的改动没有覆盖它。')
  }
}
function persist(strict = false) {
  if (!ready || !activeScope || !rows.value.length) return true
  try {
    const { identity, factory } = activeScope
    const attempt = pendingScheduleBatches.get(cacheKey.value)
    const fields = editableFields()
    const fingerprint = JSON.stringify([fields, attempt?.body.request_id, attempt?.uncertain])
    if (!strict && !storageConflict.value && lastSavedFields === fingerprint) return true
    if (!attempt && !restored.value && fields === initialFields && !storedExists.value) return true
    assertCurrentDraft()
    if (!attempt && !restored.value && fields === initialFields) {
      clearScheduleBatchDraft(window.localStorage, identity, factory)
    } else {
      writeScheduleBatchDraft(window.localStorage, identity, factory, snapshot())
    }
    storedRaw = window.localStorage.getItem(scheduleBatchDraftKey(identity, factory))
    storedExists.value = !!storedRaw
    lastSavedFields = fingerprint
    storageError.value = ''
    emit('draft-change')
    return true
  } catch (cause) {
    storageError.value = cause instanceof Error && cause.message.includes('其他页面') ? cause.message : '本机未能保存批量草稿，请检查浏览器存储后再试。'
    if (strict) throw new Error(storageError.value)
    return false
  }
}
function chooseConfiguration(id=configId.value) {
  const old=configurations.value.find(row=>row.id===configId.value)
  const preserve=scopedPack.value && hasManualPaper(papers.value)
    && (!old || JSON.stringify(papers.value)!==JSON.stringify(recordPapers(old)))
  const current=configurations.value.find(row=>row.id===id)
  masterConfigAction.value=""
  configId.value=current?.id||''
  configRevision.value=current?.revision||0
  if(preserve) papers.value=ensureRequiredBatchPapers(papers.value,rows.value,dimension())
  else {
    papers.value=current?recordPapers(current):emptyBatchPapers(rows.value,dimension())
    overrides.value={}
  }
}
function addPaper() {
  if (papers.value.length >= 50) return
  papers.value.push({ packaging_type: '', paper_quality: '', specification: '', dimension_unit: dimension(), unit: '个', usage_quantity: null,
    quantity_rule: defaultCardRule(papers.value, papers.value.length) })
}
function removePaper(index: number) {
  if (papers.value.length <= 1) return
  for (const key of Object.keys(overrides.value)) {
    overrides.value[key] = overridesAfterPaperRemoval(papers.value, index, overrides.value[key])
  }
  papers.value.splice(index, 1)
  papers.value.forEach(line => { line.quantity_rule = referencesAfterRemoval(line.quantity_rule, index) })
}
function suggestRule(index: number) {
  const rule = ruleForPaperChange(papers.value, index)
  if (!rule) return
  papers.value[index]!.quantity_rule = rule
  for (const lines of Object.values(overrides.value)) {
    const override = lines.find(line => line.line_no === index + 1)
    if (override) delete override.manual_quantity
  }
}
// Scope PACK's own logic separately from the original shared algorithm.
function addScopedBatchPaper() {
  if(!scopedPack.value){addPaper();return}
  const lines=papers.value
  if(lines.length>=50)return
  lines.push({packaging_type:'',paper_quality:'',specification:'',dimension_unit:dimension(),unit:'个',usage_quantity:null,quantity_rule:newBatchCardRule(lines)})
}
function suggestScopedBatchRule(index:number) {
  if(!scopedPack.value){suggestRule(index);return}
  const affected=new Set([index,...restoreBatchPaperMode(papers.value,index)])
  masterConfigAction.value=''
  for(const key of Object.keys(overrides.value))overrides.value[key]=(overrides.value[key]||[]).filter(l=>!affected.has(l.line_no-1))
}
const sourceLines = (row: ScheduleBatchPreview) => overrides.value[scheduleSourceKey(row)] || []
const lineOverride = (row: ScheduleBatchPreview, index: number) => sourceLines(row).find(line => line.line_no === index + 1)
function patchOverride(row: ScheduleBatchPreview, index: number, patch: Partial<ScheduleBatchLineOverride>) {
  const key = scheduleSourceKey(row), lines = overrides.value[key] ||= []
  let entry = lines.find(line => line.line_no === index + 1)
  if (!entry) { entry = { line_no: index + 1 }; lines.push(entry) }
  Object.assign(entry, patch)
}
function restoreSharedNote(row: ScheduleBatchPreview, index: number) {
  const entry = lineOverride(row, index)
  if (entry) delete entry.process_note
}
function toggleWeights(row: ScheduleBatchPreview, index: number, enabled: boolean) {
  if (enabled) patchOverride(row, index, { net_weight_kg: rowPapers(row)[index]!.net_weight_kg ?? null, gross_weight_kg: rowPapers(row)[index]!.gross_weight_kg ?? null })
  else { const line = lineOverride(row, index); if (line) { delete line.net_weight_kg; delete line.gross_weight_kg } }
}
const ownWeights = (row: ScheduleBatchPreview, index: number) => lineOverride(row, index)?.net_weight_kg !== undefined || lineOverride(row, index)?.gross_weight_kg !== undefined
const demands = (row: ScheduleBatchPreview) => batchPaperPreview(row.source, rowPapers(row), sourceLines(row))
function toggleExpanded(row: ScheduleBatchPreview) { const key = scheduleSourceKey(row); expanded.value = expanded.value.includes(key) ? expanded.value.filter(value => value !== key) : [...expanded.value, key] }
function leadInterval(row: ScheduleBatchPreview) {
  if (!effectiveDate(row) || !row.source.customer_due_date) return null
  return (Date.parse(row.source.customer_due_date) - Date.parse(effectiveDate(row))) / 86400000
}
function dateWarning(row: ScheduleBatchPreview) {
  const available = leadInterval(row)
  if (available === null) return ''
  const lead = safetyLead(row)
  return available < 0 ? '计划交期晚于客户交期，请重点核对交付安排。' : available < lead ? `距客户交期仅 ${available} 天，少于安全提前 ${lead} 天，请重点跟进。` : ''
}
async function load() {
  purchaseCheck.value = false
  const token = ++generation; ready = false; activeScope = null; controller.abort(); controller = new AbortController()
  rows.value = []; records.value = []; papers.value = []; error.value = ''; planned.value = ''; configId.value = ''; configRevision.value = 0; rowPackaging.value={};masterConfigAction.value='';canManagePackaging.value=false; busy.value = false; loading.value = false
  note.value = ''; rush.value = false; rushReason.value = ''; overrides.value = {}; expanded.value = []; restored.value = false; discardConfirm.value = false; removeLastConfirm.value = false
  plannedDates.value = {}; changedRows.value = {}
  frozen.value = false; storageError.value = ''; storageConflict.value = false; lastSavedFields = ''
  storedExists.value = false
  reviewSearch.value = ''; reviewPage.value = 1
  if (!props.open) return
  const scope = { identity: props.identityKey, factory: props.factoryId }, key = cacheKey.value
  loading.value = true
  try {
    storedRaw = window.localStorage.getItem(scheduleBatchDraftKey(scope.identity, scope.factory))
    if (props.expectedDraft !== undefined && storedRaw !== props.expectedDraft) throw new Error('本机草稿已在其他页面更新，请关闭后重新选择。')
    const saved = readScheduleBatchDraft({ getItem: () => storedRaw }, scope.identity, scope.factory)
    const cached = saved?.attempt || pendingScheduleBatches.get(key)
    // A reload/context interruption can happen after dispatch but before catch persisted
    // its flag. Any retained request must stay frozen until its exact replay succeeds.
    if (cached) { cached.uncertain = true; pendingScheduleBatches.set(key, cached) }
    storedExists.value = !!saved || !!cached; frozen.value = !!cached
    const preview = cached?.preview || saved?.preview || props.selection
    if (!preview.length || preview.length > 100) throw new Error('请勾选 1 至 100 条同客户同货号排期')
    const [workspace, responsibility] = await Promise.all([cartonMasterApi.get(scope.factory), cartonCustomerResponsibilitiesApi.get(scope.factory, controller.signal, true)])
    if (token !== generation) return
    const canUseCustomer = (code?: string) => !!code && (responsibility.unrestricted || responsibility.own_customer_codes.includes(code)
      || Array.isArray(responsibility.blocked_customer_codes) && !responsibility.blocked_customer_codes.includes(code))
    if (preview.some(row => !canUseCustomer(row.source.customer_code))) throw new Error('当前账号无权办理这份草稿的客户，请联系主管核对客户责任')
    const refreshed: ScheduleBatchPreview[] = []
    try {
      const effective = props.effectiveSelection ? await readScheduleSources(scope.factory, preview.map(entry => ({
        batch_id: entry.batchId, source_sheet: entry.source.source_sheet!, source_row: entry.source.source_row!,
      })), controller.signal) : undefined
      const batches = effective ? [] : await Promise.all(
        [...new Set(preview.map(row => row.batchId))].map(id => cartonProcurementApi.importDetail(scope.factory, id)))
      if (token !== generation) return
      for (const [index, entry] of preview.entries()) {
        const batch = batches.find(batch => batch.id === entry.batchId)
        const current = effective?.[index]?.row ??
          batch?.parse_summary.rows?.find(row => row.source_sheet === entry.source.source_sheet && row.source_row === entry.source.source_row)
        if (!current || current.can_operate_source === false) throw new Error('部分来源不可访问，请刷新排期或联系主管核对')
        const source = { ...current, customer_code: current.schedule_customer_code || current.customer_code || batch?.parse_summary.schedule_customer?.customer_code, customer_name: current.schedule_customer_name || current.customer_name || batch?.parse_summary.schedule_customer?.customer_name }
        if (!canUseCustomer(source.customer_code)) throw new Error('当前账号无权办理此客户，请联系主管核对客户责任')
        if (!cached && batchSourceError(source)) throw new Error(batchSourceError(source))
        if (!sameScheduleItem(preview[0]!.source, source)) throw new Error('只能批量创建同客户、同货号的订单')
        if (source.quantity !== entry.source.quantity || source.carton_rule !== entry.source.carton_rule || source.customer_due_date !== entry.source.customer_due_date
          || source.contract_no !== entry.source.contract_no || source.source_reference !== entry.source.source_reference
          || source.customer_po !== entry.source.customer_po
          || (saved?.leadDays?.[scheduleSourceKey(entry)] !== undefined && saved.leadDays[scheduleSourceKey(entry)] !== masterDueRules(workspace.records, source.customer_code || '').lead_days)) {
          changedRows.value[scheduleSourceKey(entry)] = true
        }
        refreshed.push({ batchId: entry.batchId, source })
      }
    } catch (cause) {
      if (!cached) throw cause
      if (token !== generation) return
      refreshed.length = 0
      error.value = '部分来源不可访问。仍可核对原提交结果。'
    }
    records.value = workspace.records; canManagePackaging.value=workspace.can_manage
    // A frozen replay keeps the original request. Display its preview only
    // after every live source has been checked under the current viewer.
    rows.value = JSON.parse(JSON.stringify(cached && refreshed.length === preview.length ? preview : refreshed))
    if (cached) {
      frozen.value = true
      papers.value = JSON.parse(JSON.stringify(cached.body.lines)); planned.value = cached.body.planned_due_date; configId.value = cached.body.master_config_id; configRevision.value = cached.body.master_config_revision; masterConfigAction.value=cached.body.master_config_action||""; rowPackaging.value=Object.fromEntries((cached.body.packing_choices||[]).map(c=>[JSON.stringify([c.batch_id,c.source_sheet,c.source_row]),{id:c.master_config_id,revision:c.master_config_revision,action:c.action||"",lines:c.lines||[]}]))
      note.value = cached.body.note || ''; rush.value = !!cached.body.rush; rushReason.value = cached.body.rush_reason || ''
      for (const item of cached.body.order_overrides || []) {
        const key = JSON.stringify([item.batch_id, item.source_sheet, item.source_row])
        if (item.lines) overrides.value[key] = JSON.parse(JSON.stringify(item.lines))
        if (item.planned_due_date) plannedDates.value[key] = item.planned_due_date
      }
    } else if (saved) {
      papers.value = saved.papers; planned.value = saved.planned; configId.value = saved.configId; configRevision.value = saved.configRevision; rowPackaging.value=saved.packingChoices||{};masterConfigAction.value=saved.masterConfigAction||""
      note.value = saved.note; rush.value = saved.rush; rushReason.value = saved.rushReason; overrides.value = saved.overrides; plannedDates.value = saved.plannedDates || {}; restored.value = true
    } else { chooseConfiguration(configurations.value.length === 1 ? configurations.value[0]!.id : '') }
    if(mixedPack.value && !Object.keys(rowPackaging.value).length) {
      if(saved && !cached) {
        for(const row of rows.value) {
          const current=rowCandidates(row).find(r=>r.id===configId.value&&r.revision===configRevision.value)
          rowPackaging.value[scheduleSourceKey(row)]={id:current?.id||'',revision:current?.revision||0,action:'',lines:ensureRequiredBatchPapers(JSON.parse(JSON.stringify(papers.value)),[row],dimension())}
        }
      } else if(!cached) initializeRows()
    }
    if(scopedPack.value && !cached) {
      if(mixedPack.value) {
        for(const row of rows.value) {
          const key=scheduleSourceKey(row),old=rowPackaging.value[key]
          if(!old) {const choices=rowCandidates(row);chooseRow(row,choices.length===1?choices[0]!.id:'');continue}
          const current=rowCandidates(row).find(r=>r.id===old.id&&r.revision===old.revision)
          if(changedRows.value[key] || (old.id && !current)) {
            old.action=''
            if(!current){old.id='';old.revision=0}
          }
          old.lines=ensureRequiredBatchPapers(old.lines,[row],dimension())
          old.action=rowAction(row)
        }
      } else {
        if(changedSource.value || configChanged.value) masterConfigAction.value=''
        if(configChanged.value){configId.value='';configRevision.value=0}
        papers.value=ensureRequiredBatchPapers(papers.value,rows.value,dimension())
        masterConfigAction.value=sharedAction()
      }
    }
    lastRowDecisionState=rowDecisionState();lastSharedDecisionState=sharedDecisionState()
    initialFields = editableFields()
    lastSavedFields = JSON.stringify([initialFields, cached?.body.request_id, cached?.uncertain])
    activeScope = scope; ready = true
  } catch (cause) { if (token === generation) error.value = getApiErrorMessage(cause) }
  finally { if (token === generation) loading.value = false }
}
watch(() => [props.open, props.factoryId, props.viewerKey, props.identityKey, props.selection, props.expectedDraft], load, { immediate: true, flush: 'sync' })
watch([papers, planned, configId, configRevision, note, rush, rushReason, overrides, plannedDates,rowPackaging,masterConfigAction], () => { if (!frozen.value) { error.value = ''; persist() } }, { deep: true, flush: 'sync' })
// Decisions are bound to the reusable paper content and the selected row.
// Editing a row never resets another row's decision; frozen requests stay exact.
function rowDecisionState() {return Object.fromEntries(rows.value.map(row=> {
  const key=scheduleSourceKey(row),c=rowPackaging.value[key]
  return [key, c?JSON.stringify([c.id,c.revision,row.source.item_no,row.source.carton_rule,row.source.product_name,paperSignature(c.lines)]):'']
}))}
function sharedDecisionState(){return JSON.stringify([configId.value,configRevision.value,rows.value.map(r=>[r.source.item_no,r.source.carton_rule,r.source.product_name]),paperSignature(papers.value)])}
let lastRowDecisionState:Record<string,string>={}
let lastSharedDecisionState=''
watch(rowDecisionState, now=>{
  const old=lastRowDecisionState;lastRowDecisionState=now
  if(!ready||frozen.value||!scopedPack.value||!mixedPack.value)return
  for(const row of rows.value) {
    const key=scheduleSourceKey(row),c=rowPackaging.value[key]
    if(!c)continue
    if(old[key]!==now[key])c.action=''
    c.action=rowAction(row)
  }
},{flush:'post'})
watch(sharedDecisionState,now=>{
  const old=lastSharedDecisionState;lastSharedDecisionState=now
  if(old!==now&&ready&&!frozen.value&&scopedPack.value&&!mixedPack.value)masterConfigAction.value=''
},{flush:'post'})
onBeforeUnmount(() => { generation++; controller.abort() })
const validation = computed(() => {
  if (!rows.value.length) return '没有可下单的排期'
  if (!mixedPack.value && configChanged.value) return '基础资料版本已变化，请重新带入当前资料并核对'
  if (!mixedPack.value && configurations.value.length > 1 && !configuration.value && (!scopedPack.value||!sharedAction())) return '此货号有多套纸箱资料，请选择本次使用的一套或明确仅本次'
  for (const row of rows.value) {
    const selected=mixedPack.value?rowChoice(row):{id:configId.value,revision:configRevision.value,action:masterConfigAction.value,lines:papers.value}
    if(!selected)return '装数不同，请逐单选择包装'
    if(mixedPack.value && selected.id && !rowCandidates(row).some(r=>r.id===selected.id&&r.revision===selected.revision)) return `${row.source.contract_no}：包装资料失效，请重选`
    if(scopedPack.value && selected.id && rowChanged(row) && !(mixedPack.value?rowAction(row):sharedAction()))return `${row.source.contract_no}：包装有变化，请明确补全、另存或仅本次`
    const lines=rowPapers(row)
    if (!lines.length || lines.some(paper => !paper.packaging_type.trim() || !paper.paper_quality.trim() || !paper.specification.trim() || !paper.dimension_unit || !paper.unit.trim())) return `${row.source.contract_no}：请补齐纸品类型、纸质、规格和尺寸单位`
    if(lines.some(paper=>invalidCartonBoxSpecification(paper.packaging_type,paper.specification)))return cartonBoxSpecificationError
    if(scopedPack.value && batchCartonReferenceError(lines))return `${row.source.contract_no}：${batchCartonReferenceError(lines)}`
    if(batchPaperError(row.source,lines))return '纸品配置与排期装箱数不一致，请核对必需内外箱及配套关系'
    if(demands(row).some(line=>line.error||!(line.actual>0)))return `${row.source.contract_no}：请核对每项纸品数量，数量必须大于 0`
    for(let i=0;i<lines.length;i++){const issue=batchWeightError(effectiveBatchWeights(lines[i]!,lineOverride(row,i)));if(issue)return `${row.source.contract_no} 第 ${i+1} 项：${issue}`}
  }
  if (!planned.value) return '请填写统一计划交期'
  const early = rows.value.find(row => effectiveDate(row) < businessTodayIso())
  if (early) return `${early.source.contract_no}（${early.source.source_sheet} 第 ${early.source.source_row} 行）：计划交期不能早于今天的下单日期`
  return ''
})
function confirmSchedulePurchase() {
  if (!purchaseCheck.value) return
  purchaseCheck.value = false
  void submit(true)
}

function submissionPaper(paper: BatchPaper): BatchPaper {
  const result = { ...paper, specification: normalizeCartonOrderSpecification(paper.specification) }
  // Saved packing counts can predate explicit PACKING rules. Use the same
  // wire format for a shared configuration and per-order packaging choices.
  if (!isScheduleBox(paper.packaging_type) && !paper.quantity_rule && Number(paper.usage_quantity) > 0) {
    result.quantity_rule = { mode: 'PACKING' }
  }
  return result
}

async function submit(purchaseChecked = false) {
  if (purchaseCheck.value || busy.value || loading.value || (!rows.value.length && !frozen.value)) return
  const key = cacheKey.value, token = generation, identity = props.identityKey, factory = props.factoryId
  let attempt = pendingScheduleBatches.get(key), dispatched = false
  try {
    if (!attempt) {
      if (validation.value) throw new Error(validation.value)
      assertCurrentDraft()
      if (riskSources.value.length && !purchaseChecked) {
        purchaseCheck.value = true
        return
      }
      const body: ScheduleBatchBody = { factory_id: factory, request_id: createRandomUuid(), planned_due_date: planned.value,
        sources: rows.value.map(row => ({ batch_id: row.batchId, source_sheet: row.source.source_sheet!, source_row: row.source.source_row! })),
        lines: papers.value.map(submissionPaper), master_config_id: mixedPack.value?'':configId.value, master_config_revision: mixedPack.value?0:configRevision.value,
        ...(scopedPack.value&&!mixedPack.value&&(sharedAction()||!configId.value)?{master_config_action:sharedAction()||"ONCE" as const}:{}),
        ...(mixedPack.value ? { packing_choices: rows.value.map(row => {
          const choice = rowChoice(row)
          return {
            batch_id: row.batchId, source_sheet: row.source.source_sheet!, source_row: row.source.source_row!,
            master_config_id: choice.id, master_config_revision: choice.revision,
            action: rowAction(row) || (!choice.id ? 'ONCE' as const : undefined), lines: choice.lines.map(submissionPaper),
          }
        }) } : {}),
        note: note.value.trim(), rush: rush.value, rush_reason: rush.value ? rushReason.value.trim() : '',
        order_overrides: rows.value.flatMap(row => {
          const lines = sourceLines(row).filter(line => Object.keys(line).some(key => key !== 'line_no'))
          const date = plannedDates.value[scheduleSourceKey(row)]
          if (!lines.length && !date) return []
          return [{ batch_id: row.batchId, source_sheet: row.source.source_sheet!, source_row: row.source.source_row!,
            ...(date ? { planned_due_date: date } : {}), ...(lines.length ? { lines } : {}) }]
        }) }
      attempt = { body: JSON.parse(JSON.stringify(body)), preview: JSON.parse(JSON.stringify(rows.value)), uncertain: false }; pendingScheduleBatches.set(key, attempt)
    }
    const verifying = attempt.uncertain
    assertCurrentDraft()
    frozen.value = true; busy.value = true; error.value = ''; persist(true)
    const submittedRaw = window.localStorage.getItem(scheduleBatchDraftKey(identity, factory))
    dispatched = true
    const result = await cartonScheduleBatchApi.create(attempt.body, controller.signal, verifying)
    if (verifying && !result.length) {
      pendingScheduleBatches.delete(key)
      if (token === generation) {
        frozen.value = false; restored.value = true
        if (rows.value.length) {
          persist()
          error.value = '已核对，上一批没有建单。可继续修改草稿，核对后再点创建。'
        } else {
          assertCurrentDraft()
          const saved = readScheduleBatchDraft(window.localStorage, identity, factory)
          if (saved) {
            delete saved.attempt
            writeScheduleBatchDraft(window.localStorage, identity, factory, saved)
            storedRaw = window.localStorage.getItem(scheduleBatchDraftKey(identity, factory))
          }
          error.value = '已核对，上一批没有建单。原排期当前不可用，可清空旧草稿后重新选择。'
          emit('draft-change')
        }
      }
      return
    }
    pendingScheduleBatches.delete(key)
    try { if (window.localStorage.getItem(scheduleBatchDraftKey(identity, factory)) === submittedRaw) clearScheduleBatchDraft(window.localStorage, identity, factory) }
    catch { /* The committed command remains safely replayable in the retained draft. */ }
    if (token === generation) { ready = false; emit('draft-change'); emit('saved', result); emit('update:open', false) }
  } catch (cause) {
    if (attempt) {
      const status = axios.isAxiosError(cause) ? cause.response?.status : undefined
      if (!attempt.uncertain && (!dispatched || status && status >= 400 && status < 500 && ![408, 429].includes(status))) pendingScheduleBatches.delete(key)
      else attempt.uncertain = true
    }
    if (token === generation) { frozen.value = pendingScheduleBatches.has(key); error.value = getApiErrorMessage(cause); persist() }
  } finally { if (token === generation) busy.value = false }
}
function discard() {
  if (busy.value || frozen.value) return false
  try { assertCurrentDraft(); clearScheduleBatchDraft(window.localStorage, props.identityKey, props.factoryId); ready = false; pendingScheduleBatches.delete(cacheKey.value); emit('draft-change'); emit('update:open', false); return true }
  catch (cause) { storageError.value = getApiErrorMessage(cause); return false }
}
function removeSource(row: ScheduleBatchPreview, confirmed = false) {
  if (!ready || busy.value || frozen.value || storageConflict.value || pendingScheduleBatches.has(cacheKey.value)) return
  const key = scheduleSourceKey(row)
  const remaining = rows.value.filter(entry => scheduleSourceKey(entry) !== key)
  if (remaining.length === rows.value.length) return
  if (!remaining.length) {
    if (storedExists.value && !confirmed) { removeLastConfirm.value = true; return }
    if (discard()) emit('remove-source', row)
    return
  }

  const previous = { rows: rows.value, overrides: overrides.value, dates: plannedDates.value, page: reviewPage.value, packaging:rowPackaging.value }
  // Save selection and per-row edits together before changing the parent selection.
  ready = false
  rows.value = remaining
  overrides.value = { ...previous.overrides }
  plannedDates.value = { ...previous.dates }
  delete overrides.value[key]
  delete plannedDates.value[key]
  rowPackaging.value={...rowPackaging.value};delete rowPackaging.value[key]
  ready = true
  if (!persist()) {
    ready = false
    rows.value = previous.rows
    overrides.value = previous.overrides
    plannedDates.value = previous.dates
    rowPackaging.value = previous.packaging
    reviewPage.value = previous.page
    ready = true
    return
  }
  expanded.value = expanded.value.filter(entry => entry !== key)
  emit('remove-source', row)
  void nextTick(() => reviewSearchInput.value?.focus({ preventScroll: true }))
}
function close() { if (!busy.value && persist()) emit('update:open', false) }
</script>

<template>
  <DialogRoot :open="open" @update:open="value => { if (!value) close() }"><DialogPortal>
    <DialogOverlay class="fixed inset-0 z-[80] bg-slate-950/40" />
    <DialogContent class="fixed left-1/2 top-1/2 z-[81] w-[calc(100%-2rem)] max-w-5xl -translate-x-1/2 -translate-y-1/2" @close-auto-focus="emit('close-auto-focus', $event)" @interact-outside.prevent @escape-key-down="event => { if (busy) event.preventDefault() }">
      <DialogTitle class="sr-only">同货号批量下单</DialogTitle><DialogDescription class="sr-only">共用普通订单的纸品、数量和重量字段，各条排期分别生成独立订单。</DialogDescription>
      <CartonOrderEditorForm fixed-actions title="同货号批量下单" description="每条排期分别生成待发送订单；供应商接单、上传资料和仓库入库继续逐单办理。" :busy="busy" :disabled="frozen || loading" :submit-disabled="storageConflict || loading || (!rows.length && !frozen)" :submit-label="frozen ? '核对原提交结果' : `创建 ${rows.length} 张独立订单`" close-label="关闭批量下单" :back-label="storedExists && !frozen ? '保存并退出' : '关闭'" @submit="submit()" @close="close">
        <p v-if="loading" role="status" class="text-sm text-slate-600">正在读取纸箱资料并核对来源…</p>
        <div v-if="!loading && !rows.length && storedExists && !frozen" class="rounded-lg border border-amber-200 p-3 text-xs"><p>这份本机草稿的来源目前不能继续下单。可以只清空本机未提交草稿后重新选择，不会修改正式订单。</p><button type="button" class="mt-2 text-teal-700 underline" @click="discardConfirm = true">清空不可用草稿</button><button v-if="discardConfirm" type="button" class="ml-3 rounded border px-3 py-2" @click="discard">确认清空草稿</button></div>
        <p v-if="frozen" role="status" class="rounded-lg bg-amber-50 p-3 text-xs text-amber-900">上次提交结果待确认，已保存原内容和提交记录，关闭或刷新后仍可恢复。只能点击“核对原提交结果”，不会重复下单。</p>
        <template v-if="rows.length">
          <div class="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-teal-50 px-3 py-2 text-xs text-teal-900">
            <div class="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 [overflow-wrap:anywhere]">
              <strong class="text-sm">{{ rows[0]!.source.customer_name || rows[0]!.source.customer_code }} · {{ rows[0]!.source.item_no }}</strong>
              <span>已选 {{ rows.length }} 条 · 沿用本厂固定供应商</span>
              <span class="text-teal-700">{{ restored ? '已恢复本机未完成草稿' : '修改后自动存本机草稿' }}</span>
            </div>
            <button v-if="storedExists && !frozen" type="button" class="shrink-0 text-xs underline" @click="discardConfirm = !discardConfirm">清空批量草稿</button>
          </div>
          <div v-if="discardConfirm && !frozen" class="rounded-lg border border-amber-200 p-2.5 text-xs"><p>清空仅移除本机未提交的草稿，不会修改任何正式订单。确定清空？</p><button type="button" class="mt-2 rounded border px-3 py-1.5" @click="discard">确认清空草稿</button></div>
          <p v-if="changedSource && !frozen" class="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-900">来源的合同、SO、客户 PO、数量、装箱或交期已有变化，已刷新来源数据；请重新核对订单资料、手动数量和每箱重量。</p>
          <div class="flex flex-wrap items-end gap-3 rounded-lg border border-slate-200 bg-slate-50/60 px-3 py-2.5 text-xs">
            <label class="w-48 shrink-0 font-semibold text-slate-700">统一计划交期 *<input v-model="planned" type="date" aria-label="批量下单计划交期" required class="mt-1 block h-9 w-full rounded-lg border border-slate-200 bg-white px-2.5 font-normal"></label>
            <label class="flex h-9 shrink-0 cursor-pointer items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 font-medium text-slate-700"><input v-model="rush" type="checkbox" aria-label="批量下单加急" class="accent-teal-700">加急订单</label>
            <input v-if="rush" v-model="rushReason" aria-label="批量下单加急原因" maxlength="80" placeholder="加急说明（选填）" class="h-9 min-w-[12rem] flex-1 rounded-lg border border-slate-200 bg-white px-3">
          </div>
          <p v-if="mixedPack" class="rounded-lg bg-amber-50 p-3 text-xs">本批装数不同，以下逐单匹配、编辑纸品，不能共用第一套。</p><section v-else class="space-y-2.5" aria-label="批量下单公共纸箱资料">
            <label v-if="configurations.length > 1" class="block text-xs">此货号有多套资料，请核对后选择<select  :value="configId" aria-label="批量下单纸箱配置" class="mt-1.5 h-9 w-full rounded-lg border bg-white px-2" @change="chooseConfiguration(($event.target as HTMLSelectElement).value)"><option value="">请选择纸箱配置</option><option v-for="config in configurations" :key="config.id" :value="config.id">{{ (config.data.lines || []).map(line => `${line.packaging_type} ${line.paper_quality} ${line.specification} ${line.dimension_unit}`).join('；') }}</option></select></label>
            <div v-if="scopedPack && (!configuration || rows.some(row=>rowChanged(row)))" class="flex flex-wrap gap-2 text-xs">
              <label v-if="configuration && canManagePackaging"><input type="radio" value="COMPLETE" v-model="masterConfigAction">补全原包装</label><label v-if="canManagePackaging"><input type="radio" value="NEW" v-model="masterConfigAction">另存新包装</label><label><input type="radio" value="ONCE" v-model="masterConfigAction">仅本次使用</label>
            </div>
            <p v-if="configChanged" class="rounded-lg bg-amber-50 px-3 py-2 text-xs">基础资料版本已变化。<button type="button" class="underline" @click="chooseConfiguration()">重新带入当前基础资料</button>（本厂已手填内容保留，请重新核对）</p>
            <p v-if="packingDiffers" class="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">所选排期装箱数不同：每箱净重、毛重可能不同，请在下面逐单核对；可按订单覆盖重量，不会按数量自动换算重量。</p>
            <CartonOrderPaperSection :disabled="papers.length >= 50" :guidance="configuration ? '已带入基础资料；装箱数沿用各条排期，数量可在下方逐单微调。' : '纸质和规格填一次即可，装箱数沿用各条排期，可按需新增卡纸等配套纸品。'" @add="addScopedBatchPaper">
              <CartonOrderPaperEditor v-for="(paper, index) in papers" :key="index" :index="index" process-notes :note-source="paper" v-model:process-note="paper.process_note" v-model:packaging="paper.packaging_type" v-model:quality="paper.paper_quality" v-model:specification="paper.specification" format-order-specification v-model:dimension="paper.dimension_unit" v-model:unit="paper.unit" :packaging-options="packagingOptions" :quality-options="qualityOptions" :specification-options="specificationOptions" :unit-options="unitOptions" :remove-disabled="papers.length <= 1" dimension-editable allow-millimeters @remove="removePaper(index)" @update:packaging="suggestScopedBatchRule(index)">
                <template #basis><div class="space-y-1.5"><span class="block text-[11px] font-bold leading-4 text-slate-500">装箱依据</span><p class="flex h-9 items-center rounded-lg bg-slate-100/80 px-2.5 text-xs text-slate-600">{{ paper.quantity_rule?.mode === 'PER_CARTON' ? '按箱配套' : '按各条排期' }}</p></div></template>
                <template #tools>
                  <button v-if="showPaperWeightInputs(paper.packaging_type, paper.quantity_rule?.mode)" type="button" :aria-expanded="showWeightsFor(paper)" :aria-label="`展开或收起纸品 ${index + 1} 每箱净毛重`" class="inline-flex h-7 shrink-0 items-center gap-1 whitespace-nowrap rounded-md border border-slate-200 bg-white px-2 text-[11px] font-semibold text-slate-600 hover:border-teal-300 hover:text-teal-700" @click="togglePaperWeights(paper)">
                    {{ showWeightsFor(paper) ? '收起箱重' : '+ 每箱净/毛重（选填）' }}
                  </button>
                </template>
                <div class="flex flex-wrap items-end gap-3 border-t border-slate-200/70 pt-2">
                  <div class="min-w-0 flex-1">
                    <CartonQuantityRuleInput v-model="paper.quantity_rule" :lines="scopedPack ? batchCartonChoiceLines(papers) : papers" :index="index" />
                  </div>
                  <label v-if="paper.quantity_rule?.mode !== 'PER_CARTON' && !isScheduleBox(paper.packaging_type)" class="w-40 shrink-0 text-xs">每份对应产品数<input :value="paper.usage_quantity" :aria-label="`每份对应产品数 ${index + 1}`" type="number" min="0.0001" step="0.0001" class="mt-1 h-9 w-full rounded-lg border bg-white px-2" @input="paper.usage_quantity = ($event.target as HTMLInputElement).value === '' ? null : Number(($event.target as HTMLInputElement).value)"></label>
                </div>
                <CartonPaperWeightFields v-if="showPaperWeightInputs(paper.packaging_type, paper.quantity_rule?.mode) && showWeightsFor(paper)" :net="paper.net_weight_kg" :gross="paper.gross_weight_kg" :index="index" @update:net="paper.net_weight_kg = $event" @update:gross="paper.gross_weight_kg = $event" />
              </CartonOrderPaperEditor>
            </CartonOrderPaperSection>
          </section>
          <section class="space-y-3 [overflow-wrap:anywhere]" aria-label="批量下单来源核对">
            <div class="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <h3 class="text-sm font-bold">逐单核对 · 各自生成独立订单</h3>
              <p class="mt-1 text-xs text-slate-600">每条沿用自己的装箱、客户交期和来源，可单独调整计划交期、数量和重量。查找和翻页会保留覆盖值。</p>
              <label class="mt-2 block max-w-sm text-xs font-semibold">查找已选订单<input ref="reviewSearchInput" v-model="reviewSearch" type="search" aria-label="查找批量下单来源" placeholder="输入合同、客户 PO 或业务 SO" class="mt-1 block h-9 w-full rounded-lg border bg-white px-3 font-normal" @keydown.enter.prevent></label>
              <div class="mt-2 flex flex-wrap items-center gap-2 text-xs" aria-label="批量下单来源分页">
                <span class="text-slate-600" aria-live="polite">匹配 {{ matchingReviewRows.length }} / {{ rows.length }} 条<template v-if="reviewPageCount > 1"> · 第 {{ reviewPage }} / {{ reviewPageCount }} 页</template></span>
                <template v-if="reviewPageCount > 1"><button type="button" :disabled="reviewPage <= 1" class="rounded-lg border bg-white px-2 py-1.5 disabled:opacity-40" @click="reviewPage--">上一页</button><button type="button" :disabled="reviewPage >= reviewPageCount" class="rounded-lg border bg-white px-2 py-1.5 disabled:opacity-40" @click="reviewPage++">下一页</button></template>
              </div>
            </div>
            <p v-if="!reviewRows.length" class="text-xs text-slate-600">没有符合查找条件的订单。</p>
            <article v-for="row in reviewRows" :key="scheduleSourceKey(row)" class="min-w-0 rounded-xl border border-slate-200 p-3">
              <div class="flex items-start gap-3">
                <div class="grid min-w-0 flex-1 gap-3 text-xs sm:grid-cols-3"><div><strong>{{ row.source.contract_no }}</strong><p class="mt-1 text-slate-500">客户 PO：{{ row.source.customer_po || '未填' }}</p><p v-if="row.source.source_reference" class="mt-1 text-slate-500">业务 SO：{{ row.source.source_reference }}</p></div><div>产品数量：{{ row.source.quantity }}<p class="mt-1">内 / 外箱装箱：{{ row.source.carton_rule }}</p></div><div>客户交期：{{ row.source.customer_due_date }}<p v-if="dateWarning(row)" class="mt-1 text-amber-800">{{ dateWarning(row) }}</p></div></div>
                <button v-if="!frozen" type="button" :disabled="storageConflict" :aria-label="`移出本批 ${row.source.contract_no}`" class="shrink-0 whitespace-nowrap rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-600 hover:border-red-200 hover:text-red-700 disabled:opacity-40" @click="removeSource(row)">移出本批</button>
              </div>
              <section v-if="mixedPack && rowChoice(row)" class="mt-3 rounded-lg border p-2 space-y-2 text-xs" :aria-label="`本单包装编辑 ${row.source.contract_no}`">
                <label>本单包装（完整货号 / 装数匹配）<select class="mt-1 block w-full rounded border p-2" :value="rowChoice(row).id" :aria-label="`本单包装 ${row.source.contract_no}`" @change="chooseRow(row,($event.target as HTMLSelectElement).value)"><option value="">手填本单纸品</option><option v-for="rec in rowCandidates(row)" :key="rec.id" :value="rec.id">{{ (rec.data.lines||[]).map(l=>[l.packaging_type,l.usage_quantity,l.paper_quality,l.specification,l.dimension_unit].join(' ')).join('；') }}</option></select></label>
                <div v-if="!rowChoice(row).id || rowChanged(row)" class="flex flex-wrap gap-2">
                  <label v-if="rowChoice(row).id && canManagePackaging"><input type="radio" value="COMPLETE" v-model="rowChoice(row).action">补全原包装</label><label v-if="canManagePackaging"><input type="radio" value="NEW" v-model="rowChoice(row).action">另存新包装</label><label><input type="radio" value="ONCE" v-model="rowChoice(row).action">仅本次使用</label>
                </div>
                <details><summary class="cursor-pointer font-semibold">核对 / 编辑本单纸品</summary>
                  <div v-for="(paper,index) in rowChoice(row).lines" :key="index" class="my-2">
                    <CartonOrderPaperEditor :index="index" process-notes :note-source="paper" v-model:process-note="paper.process_note" v-model:packaging="paper.packaging_type" v-model:quality="paper.paper_quality" v-model:specification="paper.specification" format-order-specification v-model:dimension="paper.dimension_unit" v-model:unit="paper.unit" :packaging-options="packagingOptions" :quality-options="qualityOptions" :specification-options="specificationOptions" :unit-options="unitOptions" :remove-disabled="rowChoice(row).lines.length<=1" dimension-editable allow-millimeters @remove="removeRowPaper(row,index)" @update:packaging="changeRowPaperKind(row,index)">
                      <template #basis><p v-if="isScheduleBox(paper.packaging_type)">按本单排期装数</p><input v-else-if="paper.quantity_rule?.mode!=='PER_CARTON'" v-model.number="paper.usage_quantity" type="number" min="1" aria-label="纸品装数"></template>
                      <CartonQuantityRuleInput v-model="paper.quantity_rule" :lines="batchCartonChoiceLines(rowChoice(row).lines)" :index="index" :disabled="isScheduleBox(paper.packaging_type)" />
                    </CartonOrderPaperEditor>
                  </div><button type="button" class="rounded border px-2 py-1" @click="addRowPaper(row)">添加本单纸品</button>
                </details>
              </section>
              <div v-if="removeLastConfirm && !frozen" class="mt-2 rounded-lg border border-amber-200 bg-amber-50 p-2 text-xs text-amber-900">
                <p role="status">这是最后一条排期。移出后会清空本批未提交的草稿。</p>
                <div class="mt-2 flex flex-wrap gap-2">
                  <button type="button" :disabled="storageConflict" class="rounded border border-amber-300 bg-white px-2 py-1 font-semibold" @click="removeSource(row, true)">移出并清空草稿</button>
                  <button type="button" class="px-2 py-1 underline" @click="removeLastConfirm = false">保留本单</button>
                </div>
              </div>
              <div class="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2 text-xs"><p v-for="(paper, index) in demands(row)" :key="index" :class="paper.error ? 'text-amber-700' : 'text-teal-800'">{{ paper.type || `纸品 ${index + 1}` }}：{{ paper.error ? '待核对装箱' : `${paper.actual} ${paper.unit}` }}{{ lineOverride(row, index)?.manual_quantity != null ? '（手动）' : '' }}</p></div>
              <div class="mt-2 flex flex-wrap items-end gap-2 text-xs">
                <label class="grid gap-1">本单计划交期<input type="date" :value="effectiveDate(row)" :min="businessTodayIso()" :aria-label="`本单计划交期 ${row.source.contract_no}`" class="h-9 rounded-lg border border-input bg-card px-2" @input="setRowDate(row, ($event.target as HTMLInputElement).value)"></label>
                <button v-if="plannedDates[scheduleSourceKey(row)]" type="button" class="h-9 px-2 text-teal-800 underline" @click="setRowDate(row, '')">恢复继承统一日期</button>
                <span class="py-2 text-muted-foreground">{{ plannedDates[scheduleSourceKey(row)] ? '已单独设置' : '继承统一日期' }}<template v-if="leadInterval(row) !== null"> · 距客户交期 {{ leadInterval(row) }} 天</template></span>
              </div>
              <p v-if="changedRows[scheduleSourceKey(row)] && !frozen" class="mt-1 text-xs text-amber-800">此行来源或安全提前量已有变化，请重新核对。</p>
              <button type="button" :aria-expanded="expanded.includes(scheduleSourceKey(row))" :aria-label="`调整本单数量重量 ${row.source.contract_no}`" class="mt-3 text-xs font-semibold text-teal-700 underline" @click="toggleExpanded(row)">调整本单数量 / 重量{{ mixedPack ? '' : ' / 工艺备注' }}</button>
              <fieldset v-if="expanded.includes(scheduleSourceKey(row))" :aria-label="`本单纸品 ${row.source.contract_no}`" class="mt-3 space-y-3 border-t pt-3"><div v-for="(paper, index) in rowPapers(row)" :key="index" class="space-y-3 rounded-lg bg-slate-50 p-3"><strong class="text-xs">第 {{ index + 1 }} 项 · {{ paper.packaging_type || '未命名纸品' }}</strong><div class="grid items-start gap-3 sm:grid-cols-2"><CartonOrderQuantityField :index="index" :model-value="demands(row)[index]?.actual" calculated :manual="lineOverride(row, index)?.manual_quantity != null" @update:model-value="patchOverride(row, index, { manual_quantity: $event === '' ? 0 : Number($event) })" @restore="patchOverride(row, index, { manual_quantity: null })" /><div class="pt-5 text-xs text-slate-500">自动参考：{{ demands(row)[index]?.automatic }} {{ paper.unit }}<p class="mt-1">{{ demands(row)[index]?.error }}</p></div></div><template v-if="showPaperWeightInputs(paper.packaging_type, paper.quantity_rule?.mode)"><label class="flex gap-2 text-xs"><input type="checkbox" :aria-label="`单独填写重量 ${row.source.contract_no} ${index + 1}`" :checked="ownWeights(row, index)" @change="toggleWeights(row, index, ($event.target as HTMLInputElement).checked)">本单单独填写重量（留空代表未知；取消勾选沿用公共重量）</label><CartonPaperWeightFields v-if="ownWeights(row, index)" :index="index" :prefix="row.source.contract_no" :net="lineOverride(row, index)?.net_weight_kg" :gross="lineOverride(row, index)?.gross_weight_kg" @update:net="patchOverride(row, index, { net_weight_kg: $event })" @update:gross="patchOverride(row, index, { gross_weight_kg: $event })" /><p v-else class="text-xs text-slate-500">沿用每箱净重 {{ paper.net_weight_kg ?? '未填' }} kg / 毛重 {{ paper.gross_weight_kg ?? '未填' }} kg</p></template>
                <div v-if="!mixedPack" class="space-y-1.5 text-xs">
                  <label class="block font-semibold">本单工艺备注
                    <textarea :value="lineOverride(row, index)?.process_note ?? paper.process_note ?? ''" rows="2" maxlength="2000"
                      :aria-label="row.source.contract_no + ' 本单工艺备注 ' + (index + 1)"
                      class="mt-1 block w-full rounded-lg border bg-white px-3 py-2 font-normal" placeholder="只用于本单这项纸品"
                      @input="patchOverride(row, index, { process_note: ($event.target as HTMLTextAreaElement).value })" />
                  </label>
                  <span v-if="lineOverride(row, index)?.process_note === undefined" class="text-slate-500">沿用公共工艺</span>
                  <button v-else type="button" class="font-semibold text-teal-700 underline" @click="restoreSharedNote(row, index)">恢复公共工艺</button>
                </div>
              </div></fieldset>
            </article>
          </section>
          <CartonOrderNoteField v-model="note" />
        </template>
        <template #feedback><p v-if="error" role="alert" class="text-xs text-red-700">{{ error }}</p><div v-if="storageError" role="alert" class="text-xs text-red-700">{{ storageError }}
          <button v-if="storageConflict" type="button" class="ml-2 font-semibold underline" @click="emit('update:open', false)">放弃本页改动并关闭</button>
        </div><p v-else-if="!error && !frozen && !loading && validation" class="text-xs text-slate-600">{{ validation }}</p></template>
      </CartonOrderEditorForm>
      <CartonSchedulePurchaseCheck v-if="purchaseCheck" :sources="riskSources"
        @close="purchaseCheck = false" @confirm="confirmSchedulePurchase" />
    </DialogContent>
  </DialogPortal></DialogRoot>
</template>
