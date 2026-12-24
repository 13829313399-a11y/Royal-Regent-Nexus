<script setup lang="ts">
import InternalQuoteSeriesOverview from './InternalQuoteSeriesOverview.vue'
import InternalQuoteProductTools from './InternalQuoteProductTools.vue'
import { pendingIndonesiaFreight, quoteRegionLabel } from '@/features/internal-quote/priceInputs'
import type { QuoteBatchPricing, QuoteCopyOptions } from '@/api/internalQuote'
import InternalQuotePriceBasis from './InternalQuotePriceBasis.vue'
import BusinessShareButton from '@/features/collaboration/BusinessShareButton.vue'
import { AlertTriangle, ArrowLeft, BarChart3, Building2, CalendarDays, CheckCircle2, ChevronRight, CircleUserRound, FileImage, FileText, Layers3, LockKeyhole, Maximize2, Pencil, RefreshCw, Save, Send, ShieldCheck, UserPlus, XCircle } from '@lucide/vue'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { registerQuoteNavigationGuard } from '@/features/internal-quote/navigationGuard'
import { quoteSelection, useQuoteAssistantSelection } from '@/features/internal-quote/assistantContext'
import { clearQuotePrefill, consumeQuotePrefill, prefillIdentityKey, quotePrefillFor, type QuoteSuggestion } from '@/features/assistant/quotePrefill'
import InternalQuoteAlternatives from './InternalQuoteAlternatives.vue'
import InternalQuoteOutputProblems from './InternalQuoteOutputProblems.vue'
import InternalQuoteActivityPanel from './InternalQuoteActivityPanel.vue'
import InternalQuoteComponentScopePicker from './InternalQuoteComponentScopePicker.vue'
import InternalQuoteComponentImage from './InternalQuoteComponentImage.vue'
import InternalQuoteDepartmentFilesPanel from './InternalQuoteDepartmentFilesPanel.vue'
import InternalQuoteHeaderDialog from './InternalQuoteHeaderDialog.vue'
import InternalQuoteMaterialsDialog from './InternalQuoteMaterialsDialog.vue'
import InternalQuoteLeaveDialog from './InternalQuoteLeaveDialog.vue'
import InternalQuoteProductActions from './InternalQuoteProductActions.vue'
import InternalQuotePackagingCopy from './InternalQuotePackagingCopy.vue'
import InternalQuoteProductImageUpload from './InternalQuoteProductImageUpload.vue'
import InternalQuoteSeriesExport from './InternalQuoteSeriesExport.vue'
import InternalQuoteSectionEditor from './InternalQuoteSectionEditor.vue'
import InternalQuoteSectionRail from './InternalQuoteSectionRail.vue'
import { getFactoryScopedRoute, isFactoryContextId } from '@/data/enterpriseMock'
import { internalQuoteSectionDefinitions } from '@/data/internalQuoteDeskConfig'
import { canEditAllInternalQuoteSections, canReviewInternalQuoteSections, canReviewWholeInternalQuote, canWithdrawInternalQuote, isForeignFactory, isInternalQuoteReadOnly } from '@/lib/internalQuoteAccess'
import type { InternalQuoteFormBlock } from '@/lib/internalQuoteBlockProgress'
import { consumeInternalQuoteProductScroll, rememberInternalQuoteProductScroll } from '@/lib/internalQuoteProductScroll'
import { salesPayloadWithPricing, type SalesMarkupTier, type SalesPricingComponent } from '@/lib/internalQuoteSectionPayload'
import { internalQuoteApi, internalQuoteAttachmentPreviewUrl, type InternalQuoteHeaderUpdateRequest } from '@/api/internalQuote'
import { useAuthStore } from '@/stores/auth'
import { useAppStore } from '@/stores/app'
import { useInternalQuoteDeskStore } from '@/stores/internalQuoteDesk'
import type { InternalQuote, InternalQuoteAttachmentRecord, InternalQuoteBatchProduct, InternalQuoteSection, InternalQuoteSectionCode, InternalQuoteSidebarPricingDraft, InternalQuoteReferenceFxDraft } from '@/types/internalQuoteDesk'

const route = useRoute()
const router = useRouter()
const quoteStore = useInternalQuoteDeskStore()
const authStore = useAuthStore()
const appStore = useAppStore()
const message = ref('')
const errorMessage = ref('')
const alternativeArchived = ref<boolean | null>(null)
const wholeDocumentArchived = computed(() => Boolean(quote.value.documentArchive) || quote.value.status === 'archived')
const currentAlternativeArchived = computed(() => (alternativeArchived.value ?? quote.value.versionArchived ?? false) || wholeDocumentArchived.value)
const editorResetKey = ref(0)
let quoteContextGeneration = 0
let active = true
onBeforeUnmount(() => { active = false; ++quoteContextGeneration })
const syncPanelOpen = ref(false)
const syncReason = ref('')
const referenceBanner = ref<HTMLElement | null>(null)
const syncReasonInput = ref<HTMLTextAreaElement | null>(null)
const formulaRecoveryNotice = ref('')
const savedReadinessQuoteId = ref('')
const participationPanelOpen = ref(false)
const selectedParticipation = ref<InternalQuoteSectionCode[]>([])
const initialParticipation = ref<InternalQuoteSectionCode[]>([])
const participationRemovalConfirmOpen = ref(false)
const activeContinuousSectionCode = ref<InternalQuoteSectionCode>('sales')
const sectionEditors = ref<Partial<Record<InternalQuoteSectionCode, InstanceType<typeof InternalQuoteSectionEditor> | null>>>({})
const pricingPanel = ref<InstanceType<typeof InternalQuoteActivityPanel> | null>(null)
const engineeringDraft = ref<{ quoteId: string; payload: Record<string, unknown> }>()
const salesDraft = ref<{ quoteId: string; payload: Record<string, unknown> }>()
const currentSalesDraft = computed(() => salesDraft.value?.quoteId === quote.value.id && sectionEditors.value.sales?.hasUnsavedChanges?.()
  ? salesDraft.value.payload : undefined)
const currentEngineeringPayload = computed(() => engineeringDraft.value?.quoteId === quote.value.id
  ? engineeringDraft.value.payload
  : quote.value.sections.find((section) => section.code === 'engineering')?.payload)
const sectionNodes = ref<Partial<Record<InternalQuoteSectionCode, HTMLElement>>>({})
const sectionBlockProgress = ref<Partial<Record<InternalQuoteSectionCode, InternalQuoteFormBlock[]>>>({})
const wholeRejectOpen = ref(false)
const wholeRejectReason = ref('')
const wholeWithdrawOpen = ref(false)
const wholeWithdrawReason = ref('')
const rightPanelTab = ref<'quote' | 'files'>('quote')
const rightPanelPinned = ref(false)
const rightPanelResizing = ref(false)
const rightPanelWidth = ref(360)
const requestedFileAttachmentId = ref('')
let rightPanelResizeStartX = 0
let rightPanelResizeStartWidth = 0
let sectionObserver: IntersectionObserver | undefined
const markupMessage = ref('')
const markupError = ref('')
const previewMainMarkup = ref<number>()
const headerDialogOpen = ref(false)
const headerDialogBusy = ref(false)
const headerDialogError = ref('')
const headerSuggestion = ref<QuoteSuggestion>()
const remarkPrefillBusy = ref(false)
const headerBusinessOwners = ref<Array<{ id: string; username: string; displayName: string }>>([])
const headerCustomers = ref<string[]>([])
const copyBusyQuoteId = ref('')
const packagingCopyOpen = ref(false)
const seriesExportOpen = ref(false)
type ProductTool = 'check' | 'compare' | 'pricing' | 'copy'
const productTool = ref<ProductTool>()
const overviewOpen = ref(false)
const seriesOverview = ref<InstanceType<typeof InternalQuoteSeriesOverview>>()
const overviewNotice = ref('')
const productImagePreviewOpen = ref(false)
const wholeProductSaving = ref(false)
const materialsDialogOpen = ref(false)
const materialsDialogBusy = ref(false)
const materialsDialogError = ref('')
const activePricingComponentId = ref('')

const quoteId = computed(() => String(route.params.quoteId ?? ''))
const creation = computed(() => quoteStore.creationReceipts?.[quoteId.value])
const loadedQuote = computed(() => quoteStore.getQuoteById(quoteId.value))
const quote = computed(() => loadedQuote.value ?? quoteStore.placeholderQuote)
const summaryVisible = computed(() => quote.value.summaryVisible !== false
  && !(quoteStore.livePreviewQuoteId === quoteId.value && quoteStore.liveCostPreview?.summary_visible === false))
function outputProblems(current: InternalQuote | undefined) {
  const problems: Array<{ section_code: string; section_name: string; reason: string }> = [...(current?.readiness?.blockers ?? [])]
  if (current?.formulaRecalculationRequired && current.finalReleaseStatus !== 'issued') {
    problems.push({ section_code: 'formula', section_name: '报价公式', reason: '仍使用旧公式，请按当前公式重算后再输出。' })
  }
  return problems
}
const savedOutputProblems = computed(() => outputProblems(quote.value))

const batchProducts = computed(() => quoteStore.batchProductsByQuoteId[quoteId.value] ?? [])
const currentBatchProduct = computed(() => batchProducts.value.find((product) => product.quoteId === quoteId.value))
const baselineDifferentSections = computed(() => currentBatchProduct.value?.differentSections ?? [])
const baselineDifferenceLabel = computed(() => {
  const product = currentBatchProduct.value
  if (!product || product.isBaseline) return ''
  if (!product.differsFromBaseline) return '全部内容沿用基准款'
  const parts: string[] = []
  if (product.differentHeaderFields.includes('region_code')) parts.push('报价地区')
  if (product.differentHeaderFields.some(field => field !== 'region_code')) parts.push('报价资料')
  if (product.differentSections.length) parts.push(`${product.differentSections.length} 个部门`)
  return `与基准款不同：${parts.join('、')}`
})
const currentProductImageUrl = computed(() => {
  const product = currentBatchProduct.value
  return product?.mainImage ? internalQuoteAttachmentPreviewUrl(product.quoteId, product.mainImage.id) : ''
})
const isMultiProduct = computed(() => batchProducts.value.length > 1)
const batchReady = computed(() => batchProducts.value.length > 0
  && !(quoteStore.refreshWarning && quoteStore.refreshWarningQuoteId === quote.value.id)
  && batchProducts.value.every((product) => product.status === 'fully_approved'))
const isDirectOutput = computed(() => quote.value.moduleVersion === 'v4')
const isContinuousQuote = computed(() => ['v3', 'v4'].includes(quote.value.moduleVersion))
const canDirectOutput = computed(() => !currentAlternativeArchived.value && isDirectOutput.value && authStore.can('internal_quote:export', quote.value.factoryId, 'sales-business'))
const selectedFactoryId = computed(() => appStore.activeFactory.id === 'group'
  ? appStore.activeProductionFactory.id
  : appStore.activeFactory.id)
const participatingSections = computed(() => quote.value.sections.filter((section) => section.isRequired))
const optionalSectionCodes: InternalQuoteSectionCode[] = ['engineering', 'electronic', 'molding', 'painting', 'slush', 'sewing', 'hair']
const manageableOptionalSections = computed(() => quote.value.sections.filter((section) => optionalSectionCodes.includes(section.code)))
const participationChanges = computed(() => {
  const initial = new Set(initialParticipation.value)
  const selected = new Set(selectedParticipation.value)
  return {
    additions: manageableOptionalSections.value.filter((section) => selected.has(section.code) && !initial.has(section.code)),
    removals: manageableOptionalSections.value.filter((section) => initial.has(section.code) && !selected.has(section.code)),
  }
})
const hasParticipationChanges = computed(() => participationChanges.value.additions.length > 0 || participationChanges.value.removals.length > 0)
const activeSectionCode = computed<InternalQuoteSectionCode>(() => {
  if (isContinuousQuote.value) return activeContinuousSectionCode.value
  const requested = String(route.query.section ?? '') as InternalQuoteSectionCode
  return participatingSections.value.some((section) => section.code === requested)
    ? requested
    : participatingSections.value[0]?.code ?? 'sales'
})
const activeSection = computed(() => participatingSections.value.find((section) => section.code === activeSectionCode.value) ?? participatingSections.value[0] ?? quote.value.sections[0])
const approvedCount = computed(() => participatingSections.value.filter((section) => ['approved', 'not_applicable'].includes(section.status)).length)
type SectionProgressState = 'empty' | 'in_progress' | 'completed' | 'issue'
function sectionProgress(section: InternalQuoteSection): SectionProgressState {
  if (section.status === 'rejected' || section.dependencyStatus === 'stale' || section.warnings.length) return 'issue'
  if (section.filledAt && section.calculationStatus === 'valid' && section.dependencyStatus === 'current') return 'completed'
  if (section.filledAt || Object.keys(section.payload).length) return 'in_progress'
  return 'empty'
}
const completedCount = computed(() => isContinuousQuote.value
  ? participatingSections.value.filter((section) => sectionProgress(section) === 'completed').length
  : approvedCount.value)
const progressPercent = computed(() => participatingSections.value.length ? completedCount.value / participatingSections.value.length * 100 : 0)
const collaborationStatusLabel = computed(() => {
  if (wholeDocumentArchived.value) return '整单报价已归档'
  if (currentAlternativeArchived.value) return '此方案版本已归档'
  if (isDirectOutput.value) return quote.value.status === 'exported' ? '已冻结' : quote.value.status === 'archived' ? '已归档' : quote.value.finalReleaseStatus === 'output' ? '已输出 · 可修改' : '方案填写中'
  if (!isContinuousQuote.value) return quote.value.status === 'rejected' ? '存在退回' : '协作进行中'
  return {
    drafting: '整单填写中',
    pending_review: '整单填写中',
    fully_approved: '可提交整单',
    final_pending: '待整单审核',
    rejected: '整单已退回',
    released: '整单审核通过',
    exported: '整单已输出',
    archived: '已归档',
  }[quote.value.status]
})
const wholeReviewDescription = computed(() => {
  if (currentAlternativeArchived.value) return '报价已归档，资料和历史记录保留。请在包装方案与版本中恢复后继续操作。'
  if (isDirectOutput.value) return quote.value.status === 'exported' ? '本方案版本已冻结；需要调整时，可由有权限的用户在报价首页解除整单冻结。' : '各部门填写并保存后即可输出。输出后仍可修改报价及汇总表，历史文件保留；需锁定时在报价首页手动冻结。'
  if (quote.value.status === 'fully_approved') return '所有参与部门资料已经保存并通过服务端校验，可以统一提交给指定审核人。'
  if (quote.value.status === 'final_pending') return `整份报价已经锁定，正在等待 ${quote.value.businessOwner} 统一审核。`
  if (quote.value.status === 'rejected') return quote.value.finalReviewComment
    ? `整单退回原因：${quote.value.finalReviewComment}。报价头及全部部门内容已经解锁。`
    : '整单已退回，报价头及全部部门内容已经解锁。'
  if (['released', 'exported'].includes(quote.value.status)) return '整单审核已经通过，可以进入汇总页面生成受控报价输出。'
  if (quote.value.status === 'archived') return '该报价已经归档，仅供查看。'
  return '各部门按原有权限填写并保存内容；全部完成后只提交一次整单审核。'
})
function canEditSection(code: InternalQuoteSectionCode) {
  if (currentAlternativeArchived.value) return false
  const definition = internalQuoteSectionDefinitions.find((item) => item.code === code)
  return canEditAllInternalQuoteSections(authStore, quote.value.factoryId)
    || (definition?.departments ?? []).some((department) => authStore.can(`internal_quote:${code}_edit`, quote.value.factoryId, department))
}
const canEditActive = computed(() => canEditSection(activeSectionCode.value))
const canReviewActive = computed(() => !currentAlternativeArchived.value && canReviewInternalQuoteSections(
  authStore,
  quote.value.factoryId,
  quote.value.businessOwnerId,
  quote.value.createdById,
))
const canSubmitWholeReview = computed(() => !currentAlternativeArchived.value && quote.value.moduleVersion === 'v3'
  && authStore.can('internal_quote:final_submit', quote.value.factoryId, 'sales-business'))
const canWithdrawWhole = computed(() => !currentAlternativeArchived.value && canWithdrawInternalQuote(authStore, quote.value))
const canReviewWhole = computed(() => !currentAlternativeArchived.value && canReviewWholeInternalQuote(authStore, quote.value))
const canSyncReference = computed(() => !currentAlternativeArchived.value && !(isDirectOutput.value && ['exported', 'archived'].includes(quote.value.status)) && ['sales-business', 'engineering'].some((department) => authStore.can('internal_quote:reference_manage', quote.value.factoryId, department)))
const formulaStale = computed(() => Boolean(
  quote.value.formulaRecalculationRequired
  || quote.value.currentFormulaVersion && quote.value.formulaVersion !== quote.value.currentFormulaVersion,
))
const canEditSidebarPricing = computed(() => (
  !currentAlternativeArchived.value &&
  !['final_pending', 'released', 'exported', 'archived'].includes(quote.value.status)
  && ([
    ['internal_quote:sales_edit', 'sales-business'],
    ['internal_quote:engineering_edit', 'engineering'],
  ] as const).some(([permission, department]) => authStore.can(permission, quote.value.factoryId, department))
))
const canEditFx = computed(() => canEditSidebarPricing.value)
const canEditMaterials = computed(() => canEditSidebarPricing.value)
const salesSection = computed(() => quote.value.sections.find((section) => section.code === 'sales'))
const pricingComponents = computed<SalesPricingComponent[]>(() => {
  const source = salesSection.value?.payload.pricing_components
  if (!Array.isArray(source)) return []
  return source.flatMap((value) => {
    if (!value || typeof value !== 'object' || Array.isArray(value)) return []
    const row = value as Record<string, unknown>
    const id = String(row.id ?? '').trim()
    const name = String(row.name ?? '').trim()
    const markup = Number(row.markup_x)
    return id && name ? [{ id, name, ...(Number.isFinite(markup) && markup > 0 ? { markup_x: markup } : {}) }] : []
  })
})
const isComponentPricing = computed(() => salesSection.value?.payload.pricing_mode === 'component' && pricingComponents.value.length > 0)
const pricingComponentSignature = computed(() => pricingComponents.value.map((component) => component.id).join('|'))
let pricingComponentQuoteId = ''
watch([quoteId, pricingComponentSignature], () => {
  const quoteChanged = pricingComponentQuoteId !== quoteId.value
  pricingComponentQuoteId = quoteId.value
  if (!isComponentPricing.value) {
    activePricingComponentId.value = ''
    return
  }
  if (quoteChanged || !pricingComponents.value.some((component) => component.id === activePricingComponentId.value)) {
    activePricingComponentId.value = pricingComponents.value[0]?.id ?? ''
  }
}, { immediate: true })
const canAddComponent = computed(() => isComponentPricing.value
  && quote.value.factoryId === 'huakang-b' && quote.value.customer.toLowerCase().replace(/[\s_-]+/g, '') === 'justplay'
  && ['drafting', 'rejected'].includes(quote.value.status) && canEditSection('sales')
  && salesSection.value?.isRequired && ['draft', 'rejected'].includes(salesSection.value.status))

async function addPricingComponent(name: string) {
  const section = salesSection.value
  if (!section || !canAddComponent.value || quoteStore.submitting || wholeProductSaving.value) {
    throw new Error('当前报价暂不可添加配件。')
  }
  if (hasUnsavedDepartmentChanges()) throw new Error('请先保存当前款的修改，再确认添加配件。')
  const existing = section.payload.pricing_components
  if (!Array.isArray(existing) || existing.length !== pricingComponents.value.length || existing.length >= 50) {
    throw new Error('请检查当前款配件清单，每款最多 49 个配件。')
  }
  const ids = new Set(pricingComponents.value.map(row => row.id.toLowerCase()))
  let suffix = existing.length + 1
  while (ids.has('component-' + String(suffix).padStart(2, '0'))) suffix++
  const id = 'component-' + String(suffix).padStart(2, '0')
  const markup = pricingComponents.value[0]?.markup_x
  const requested = quote.value.id
  const generation = quoteContextGeneration
  await quoteStore.saveSection(requested, 'sales', section.revision, {
    ...section.payload,
    pricing_components: [...existing, { id, name, ...(markup ? { markup_x: markup } : {}) }],
  }, '在当前款添加 JustPlay 配件')
  if (!active || generation !== quoteContextGeneration || quote.value.id !== requested) return
  activePricingComponentId.value = id
  message.value = '已添加并切换到“' + name + '”，请填写该配件的部门明细。'
  errorMessage.value = ''
}

const canEditMarkup = computed(() => canEditSidebarPricing.value)
const markupBlockedReason = computed(() => {
  if (!canEditMarkup.value) return ''
  if (!salesSection.value) return '业务部分段不存在，暂时无法保存码数与杂项。'
  if (['draft', 'rejected'].includes(salesSection.value.status)) return ''
  if (isDirectOutput.value) return '此方案版本已冻结，请在报价首页解除整单冻结后修改。'
  if (isContinuousQuote.value) return '整单已经提交或审核通过；整单退回并全部解锁后才能修改码数与杂项。'
  return '业务部已提交或审核完成；请先重开业务部分段，再保存新的码数与杂项。'
})
const canManageParticipation = computed(() => !currentAlternativeArchived.value && quote.value.status !== 'archived' && ['sales-business', 'engineering'].some((department) => authStore.can('internal_quote:create', quote.value.factoryId, department)))
const canEditHeader = computed(() => (
  !currentAlternativeArchived.value &&
  !['final_pending', 'released', 'exported', 'archived'].includes(quote.value.status)
  && (isDirectOutput.value || isContinuousQuote.value && quote.value.status === 'rejected'
    || participatingSections.value.every((section) => section.status === 'draft' && section.revision === 1))
  && authStore.can('internal_quote:header_edit', quote.value.factoryId, 'sales-business')
))
const canRemoveActive = computed(() => canRemoveSection(activeSectionCode.value))
const pendingAssistantRemark = computed(() => quotePrefillFor(quote.value.id,quote.value.factoryId))
watch([()=>quote.value.id,()=>quote.value.factoryId,prefillIdentityKey],()=>{
  if(headerSuggestion.value) {headerSuggestion.value=undefined;headerDialogOpen.value=false;headerDialogError.value=''}
})
async function openAssistantRemark() {
  if(remarkPrefillBusy.value || headerDialogOpen.value || headerDialogBusy.value || !canEditHeader.value) return
  remarkPrefillBusy.value=true
  const context=quoteContextGeneration, requested=quote.value.id
  try {
    const suggestion=await consumeQuotePrefill(requested,quote.value.factoryId,quote.value.headerRevision,
      ()=>active && context===quoteContextGeneration && quote.value.id===requested && canEditHeader.value && !headerDialogOpen.value)
    if(!active || context!==quoteContextGeneration || quote.value.id!==requested) return
    await openHeaderDialog(suggestion)
  } catch(error) {errorMessage.value=error instanceof Error ? error.message : '原备注来源已失效。'}
  finally {remarkPrefillBusy.value=false}
}
const isReadOnly = computed(() => isInternalQuoteReadOnly(authStore, quote.value.factoryId))
const isForeignReadOnly = computed(() => isReadOnly.value && isForeignFactory(authStore, quote.value.factoryId))
const getQuoteRoute = (path: string) => getFactoryScopedRoute(
  path,
  loadedQuote.value && isFactoryContextId(loadedQuote.value.factoryId) ? loadedQuote.value.factoryId : selectedFactoryId.value,
)

function canRemoveSection(code: InternalQuoteSectionCode) {
  return canManageParticipation.value
    && optionalSectionCodes.includes(code)
    && (!isContinuousQuote.value || ['drafting', 'rejected'].includes(quote.value.status))
}

function setSectionEditorRef(code: InternalQuoteSectionCode, instance: unknown) {
  sectionEditors.value[code] = instance as InstanceType<typeof InternalQuoteSectionEditor> | null
}

function updateSectionBlockProgress(code: InternalQuoteSectionCode, blocks: InternalQuoteFormBlock[]) {
  const current = sectionBlockProgress.value[code]
  if (current?.length === blocks.length && current.every((block, index) => (
    block.id === blocks[index]?.id
    && block.status === blocks[index]?.status
    && block.requirement === blocks[index]?.requirement
    && block.criteria === blocks[index]?.criteria
  ))) return
  sectionBlockProgress.value = { ...sectionBlockProgress.value, [code]: blocks }
}

function updateDepartmentDraft(code: InternalQuoteSectionCode, payload: Record<string, unknown>) {
  if (code === 'sales') salesDraft.value = { quoteId: quote.value.id, payload }
  if (code === 'engineering') engineeringDraft.value = { quoteId: quote.value.id, payload }
}
async function updateSidebarPricingPreview(pricing?: InternalQuoteSidebarPricingDraft) {
  const requestedQuoteId = quote.value.id
  await nextTick()
  if (quote.value.id === requestedQuoteId) sectionEditors.value.sales?.setSidebarPricingDraft?.(pricing)
}

function setSectionNode(code: InternalQuoteSectionCode, node: unknown) {
  if (node instanceof HTMLElement) sectionNodes.value[code] = node
  else delete sectionNodes.value[code]
}

function setupSectionObserver() {
  sectionObserver?.disconnect()
  sectionObserver = undefined
  if (!isContinuousQuote.value || typeof IntersectionObserver === 'undefined') return
  sectionObserver = new IntersectionObserver((entries) => {
    const visible = entries.filter((entry) => entry.isIntersecting)
      .sort((left, right) => Math.abs(left.boundingClientRect.top - 140) - Math.abs(right.boundingClientRect.top - 140))
    const code = visible[0]?.target.getAttribute('data-section-code') as InternalQuoteSectionCode | null
    if (code) activeContinuousSectionCode.value = code
  }, { rootMargin: '-110px 0px -65% 0px', threshold: [0, 0.01] })
  Object.values(sectionNodes.value).forEach((node) => node && sectionObserver?.observe(node))
}

function selectSection(code: InternalQuoteSectionCode) {
  if (!isContinuousQuote.value) {
    void router.replace({ query: { ...route.query, section: code } })
    return
  }
  activeContinuousSectionCode.value = code
  sectionNodes.value[code]?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

function selectPageAnchor(anchor: 'overview' | 'actions') {
  document.getElementById(anchor === 'overview' ? 'quote-page-overview' : 'quote-page-actions')
    ?.scrollIntoView({ behavior: 'smooth', block: anchor === 'overview' ? 'start' : 'end' })
}

function openDepartmentFile(sectionCode: InternalQuoteSectionCode, attachment: InternalQuoteAttachmentRecord) {
  activeContinuousSectionCode.value = sectionCode
  rightPanelTab.value = 'files'
  requestedFileAttachmentId.value = attachment.id
  rightPanelPinned.value = true
}

async function downloadDepartmentFile(attachment: InternalQuoteAttachmentRecord) {
  message.value = ''
  errorMessage.value = ''
  try {
    await quoteStore.downloadAttachment(quote.value.id, attachment.id, attachment.fileName)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '下载资料失败。'
  }
}

function resizeRightPanel(event: PointerEvent) {
  if (!rightPanelResizing.value) return
  const maximum = Math.max(300, Math.min(920, window.innerWidth - 24))
  rightPanelWidth.value = Math.min(maximum, Math.max(300, rightPanelResizeStartWidth + rightPanelResizeStartX - event.clientX))
}

function stopRightPanelResize() {
  if (!rightPanelResizing.value) return
  rightPanelResizing.value = false
  window.removeEventListener('pointermove', resizeRightPanel)
  window.removeEventListener('pointerup', stopRightPanelResize)
}

function startRightPanelResize(event: PointerEvent) {
  event.preventDefault()
  rightPanelResizeStartX = event.clientX
  rightPanelResizeStartWidth = rightPanelWidth.value
  rightPanelResizing.value = true
  rightPanelPinned.value = true
  window.addEventListener('pointermove', resizeRightPanel)
  window.addEventListener('pointerup', stopRightPanelResize)
}

async function loadQuote() {
  if (!active) return
  message.value = ''
  errorMessage.value = ''
  const requestedId = quoteId.value
  const generation = quoteContextGeneration
  const [loaded, products] = await Promise.all([
    quoteStore.loadQuote(quoteId.value, true),
    quoteStore.loadBatchProducts(quoteId.value),
  ])
  if (requestedId === quoteId.value && generation === quoteContextGeneration && creation.value) {
    creation.value.refreshError = !loaded ? '报价详情读取失败' : !products?.length ? '批次产品读取失败' : ''
    if (!creation.value.refreshError && !creation.value.failed.length) delete quoteStore.creationReceipts[requestedId]
  }
  if (loaded && requestedId === quoteId.value && generation === quoteContextGeneration) quoteStore.conflictMessage = ''
  return loaded
}

async function retryCreatedFile(index: number) {
  const requestedId = quoteId.value
  if (hasUnsavedDepartmentChanges()) {
    errorMessage.value = '请先保存当前款，再重试上传。'
    return
  }
  if (await quoteStore.retryCreationUpload(requestedId, index) && active && quoteId.value === requestedId) {
    await loadQuote()
    message.value = '资料已上传。'
  }
}

async function discardAndReload() {
  const requestedId = quoteId.value
  const generation = quoteContextGeneration
  const loaded = await loadQuote()
  if (loaded && requestedId === quoteId.value && generation === quoteContextGeneration) editorResetKey.value += 1
}

function updateArchiveState(archived: boolean) {
  if (currentAlternativeArchived.value !== archived) {
    message.value = ''; errorMessage.value = ''; quoteStore.errorMessage = ''; quoteStore.conflictMessage = ''
  }
  alternativeArchived.value = archived
}
watch(quoteId, () => { quoteContextGeneration += 1; alternativeArchived.value = null }, { flush: 'sync' })

async function switchProduct(product: InternalQuoteBatchProduct) {
  if (product.quoteId === quoteId.value) return
  if (hasUnsavedDepartmentChanges()) { errorMessage.value = '当前页面还有未保存内容，请先保存当前款，再切换产品。'; return }
  rememberInternalQuoteProductScroll(document.scrollingElement?.scrollTop ?? window.scrollY)
  try {
    await router.push(getQuoteRoute(`/modules/sales-business/internal-quote-desk/${product.quoteId}/collaboration`))
  } catch (error) {
    consumeInternalQuoteProductScroll()
    throw error
  }
}

async function loadSwitchedProduct() {
  packagingCopyOpen.value = false
  const scrollTop = consumeInternalQuoteProductScroll()
  const requestedId = quoteId.value
  const generation = quoteContextGeneration
  const loaded = await loadQuote()
  if (!active || !loaded || requestedId !== quoteId.value || generation !== quoteContextGeneration) return
  if (route.query.formulaRecovery === '1') {
    const query = { ...route.query }
    delete query.formulaRecovery
    await router.replace({ query })
    if (active && requestedId === quoteId.value && generation === quoteContextGeneration) await showFormulaRecovery()
    return
  }
  if (typeof route.query.outputSection === 'string') {
    const code = route.query.outputSection as InternalQuoteSectionCode
    const query = { ...route.query }; delete query.outputSection
    await router.replace({ query })
    if (active && requestedId === quoteId.value && generation === quoteContextGeneration && participatingSections.value.some(s => s.code === code)) {
      await nextTick(); selectSection(code)
    }
    return
  }
  if (scrollTop === null) return
  await nextTick()
  requestAnimationFrame(() => requestAnimationFrame(() => {
    window.scrollTo({ top: scrollTop, behavior: 'auto' })
  }))
}

async function showFormulaRecovery() {
  syncPanelOpen.value = false
  if (currentAlternativeArchived.value) {
    formulaRecoveryNotice.value = '本款已归档。请先在“包装方案与版本”中恢复此版本或整单，再处理公式。'
  } else if (isDirectOutput.value && quote.value.status === 'exported') {
    formulaRecoveryNotice.value = '本款已冻结。需要调整时请先在报价首页解除整单冻结，再重算和输出。'
  } else if (!canSyncReference.value) {
    formulaRecoveryNotice.value = '当前账号没有该厂区的公式重算权限，请由有权限的业务部或工程部人员处理。'
  } else if (!formulaStale.value) {
    formulaRecoveryNotice.value = '本款已使用当前公式。请重新打开复制或输出窗口读取最新状态。'
  } else {
    formulaRecoveryNotice.value = '当前处理产品：' + quote.value.productName + '。已保存资料仍保留；填写原因并点击“按当前公式重算”，核对金额后再输出。'
    syncPanelOpen.value = true
  }
  await nextTick()
  referenceBanner.value?.scrollIntoView?.({ block: 'center', behavior: 'smooth' })
  const focusTarget = syncReasonInput.value ?? referenceBanner.value
  focusTarget?.focus({ preventScroll: true })
}

async function openPackagingSourceFormula(sourceQuoteId: string) {
  if (hasUnsavedDepartmentChanges()) {
    errorMessage.value = '请先保存当前款，再前往来源款处理公式。'
    return
  }
  packagingCopyOpen.value = false
  if (sourceQuoteId === quoteId.value) {
    const generation = quoteContextGeneration
    const loaded = await loadQuote()
    if (active && loaded && sourceQuoteId === quoteId.value && generation === quoteContextGeneration) await showFormulaRecovery()
    return
  }
  try {
    await router.push(getQuoteRoute(`/modules/sales-business/internal-quote-desk/${sourceQuoteId}/collaboration?formulaRecovery=1`))
  } catch (error) { errorMessage.value = error instanceof Error ? error.message : '打开来源款失败，请重试。' }
}

const canViewOverview = computed(() => isMultiProduct.value && currentBatchProduct.value
  && quote.value.summaryVisible === true && summaryVisible.value)
function openOverview() {
  if (!canViewOverview.value) return
  if (hasUnsavedDepartmentChanges() || hasParticipationChanges.value) {
    overviewNotice.value = '请先保存当前款的修改，再查看系列报价总览。'
    return
  }
  overviewNotice.value = ''
  overviewOpen.value = true
}
watch([selectedFactoryId, quoteId, () => authStore.currentUser?.id, summaryVisible], () => {
  overviewOpen.value = false
  overviewNotice.value = ''
  productTool.value = undefined
}, { flush: 'sync' })

async function openOverviewProduct(id: string) {
  const product = batchProducts.value.find(item => item.quoteId === id)
  if (!product || hasUnsavedDepartmentChanges()) return
  overviewOpen.value = false
  await nextTick()
  if (id !== quoteId.value) await switchProduct(product)
  else {
    if (quote.value.headerRevision !== product.headerRevision) await loadQuote()
    selectPageAnchor('overview')
  }
}

function openProductTool(mode: ProductTool) {
  if (hasUnsavedDepartmentChanges()) { errorMessage.value = '请先保存当前款，再使用此功能。'; return }
  if (!currentBatchProduct.value) { errorMessage.value = '产品列表未读取，请重新读取最新资料。'; return }
  productTool.value = mode
}

function copyBaselineToProduct(product: InternalQuoteBatchProduct) {
  if (!product.isBaseline && product.quoteId === quoteId.value && !copyBusyQuoteId.value) openProductTool('copy')
}

async function saveProductTool(action: { kind: 'pricing'; patch: QuoteBatchPricing } | { kind: 'copy'; patch: QuoteCopyOptions }) {
  const current = currentBatchProduct.value
  if (!current || hasUnsavedDepartmentChanges()) throw new Error('请先保存当前款，再操作。')
  const generation = quoteContextGeneration
  copyBusyQuoteId.value = current.quoteId
  errorMessage.value = message.value = ''
  try {
    if (action.kind === 'copy') {
      await quoteStore.copyBatchBaseline(current.quoteId, current.quoteId, current.headerRevision, action.patch)
    } else {
      await quoteStore.executeMutation(current.quoteId, () => internalQuoteApi.updateBatchPricing(current.quoteId, action.patch))
    }
    if (!active || generation !== quoteContextGeneration) return
    if (action.kind === 'pricing' && overviewOpen.value) void seriesOverview.value?.refresh()
    message.value = action.kind === 'copy' ? '已复制选定的基准款资料，后续修改互不影响。' : '已保存所选 ' + action.patch.targets.length + ' 款的业务参数。'
  } finally {
    copyBusyQuoteId.value = ''
  }
}

function openPackagingCopy() {
  if (hasUnsavedDepartmentChanges()) { errorMessage.value = '请先保存当前款，再复制包装。'; return }
  packagingCopyOpen.value = true
}
async function packagingCopied() {
  packagingCopyOpen.value = false
  await loadQuote()
  message.value = '包装已复制到所选产品，目标款资料和图片已保留。'
}

async function syncReference() {
  if (hasUnsavedDepartmentChanges()) {
    errorMessage.value = '请先保存当前款，再同步参考资料。'
    return
  }
  if (!canSyncReference.value) {
    syncPanelOpen.value = false
    errorMessage.value = '当前账号没有该厂区的参考资料同步权限。'
    return
  }
  if (!syncReason.value.trim()) return
  message.value = ''
  errorMessage.value = ''
  try {
    await quoteStore.syncReferenceSnapshot(quote.value.id, quote.value.headerRevision, syncReason.value.trim())
    message.value = '参考快照已同步；受影响分段已重算或标记依赖失效。'
    syncReason.value = ''
    syncPanelOpen.value = false
  } catch (error) { errorMessage.value = error instanceof Error ? error.message : '同步参考快照失败。' }
}

async function updateReferenceFx(payload: InternalQuoteReferenceFxDraft) {
  message.value = ''
  errorMessage.value = ''
  try {
    const savedQuoteId = quote.value.id
    const receipt = await quoteStore.updateReferenceFx(
      savedQuoteId,
      payload.revision,
      payload.rmbHkd,
      payload.hkdUsd,
    )
    if (quote.value.id !== savedQuoteId) return
    pricingPanel.value?.acceptSavedFx?.(payload, receipt.header_revision)
    message.value = '汇率已保存为新的冻结参考快照；该报价已按新汇率重算。'
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '保存汇率失败。'
  }
}

async function updateQuoteMarkup(payload: { markupTiers: Array<{ moq: string; markup: string; includeInOutput: boolean }>; selectedMoq: string; miscRatio: string; componentMarkups?: Array<{ id: string; markup: string }> }) {
  markupMessage.value = ''
  markupError.value = ''
  message.value = ''
  errorMessage.value = ''
  if (!canEditMarkup.value || markupBlockedReason.value) {
    markupError.value = markupBlockedReason.value || '当前账号没有该厂区的工程部或业务部侧栏编辑权限。'
    return
  }
  const baseline = pricingPanel.value?.getPricingBaseline?.()
  if (baseline?.revision && baseline.revision !== salesSection.value?.revision) {
    markupError.value = '业务资料已有新版本，请核对最新倍率后再保存。'
    return
  }
  const markupTiers: SalesMarkupTier[] = payload.markupTiers.map((tier) => ({
    moq: Number(tier.moq),
    markup_x: Number(tier.markup),
    include_in_output: tier.includeInOutput,
  }))
  const selectedMoq = Number(payload.selectedMoq)
  const miscRatio = Number(payload.miscRatio)
  const componentMode = Boolean(payload.componentMarkups?.length)
  if (markupTiers.length < 1 || markupTiers.length > 10
    || markupTiers.some((tier) => !Number.isInteger(tier.moq) || tier.moq < 1 || tier.moq > 100000000
      || !Number.isFinite(tier.markup_x) || tier.markup_x < .01 || tier.markup_x > 9.99)
    || markupTiers.some((tier, index) => index > 0 && tier.moq <= markupTiers[index - 1]!.moq)) {
    markupError.value = componentMode ? '当前款 MOQ 档位或倍率无效，请重新核对报价设置。' : '请填写 1 至 10 档递增的 MOQ 区间和 0.01 至 9.99 的码数。'
    return
  }
  if (!markupTiers.some((tier) => tier.include_in_output !== false)) {
    markupError.value = '内部报价表至少要输出一个 MOQ 价格。'
    return
  }
  const selectedTier = markupTiers.find((tier) => tier.moq === selectedMoq)
  if (!selectedTier) {
    markupError.value = '请选择本单采用的 MOQ 档位。'
    return
  }
  selectedTier.include_in_output = true
  if (!Number.isFinite(miscRatio) || miscRatio < 0 || miscRatio >= 1) {
    markupError.value = '杂项率必须大于等于 0% 且小于 100%。'
    return
  }
  const componentMarkups = (payload.componentMarkups ?? []).map((row) => ({ id: row.id, markup: Number(row.markup) }))
  if (componentMarkups.some((row) => !row.id || !Number.isFinite(row.markup) || row.markup < .01 || row.markup > 9.99)) {
    markupError.value = 'JustPlay 分项倍率必须在 0.01 至 9.99 之间。'
    return
  }
  const activeMarkup = componentMarkups[0]?.markup ?? selectedTier.markup_x
  if (componentMarkups.length) selectedTier.markup_x = activeMarkup
  try {
    const salesEditor = sectionEditors.value.sales
    if (salesEditor) {
      await salesEditor.saveSalesMarkup(markupTiers, selectedMoq, activeMarkup, miscRatio, componentMarkups.length ? componentMarkups : undefined)
      markupMessage.value = componentMarkups.length
        ? 'JustPlay 各配件与业务部包装倍率、杂项系数及当前业务部草稿已保存并重新计算。'
        : `已选择 MOQ ${selectedMoq.toLocaleString('zh-CN')} 档，已保存 ${markupTiers.length} 档码数、杂项系数及当前业务部草稿并重新计算。`
    } else {
      const section = salesSection.value
      if (!section) throw new Error('业务部分段不存在，暂时无法保存码数与杂项。')
      const nextPayload = salesPayloadWithPricing(section.payload, {
        markupTiers: markupTiers.map(tier => ({ ...tier, include_in_output: tier.include_in_output !== false })),
        selectedMoq, activeMarkup, miscRatio, componentMarkups,
      })
      await quoteStore.saveSection(quote.value.id, 'sales', section.revision, nextPayload, componentMarkups.length ? '在协作侧栏保存 JustPlay 配件与业务部包装倍率及杂项系数' : '在协作侧栏保存分段 MOQ 码数与杂项系数')
      markupMessage.value = componentMarkups.length
        ? 'JustPlay 配件与业务部包装倍率及杂项系数已保存为业务部新 revision。'
        : `MOQ ${selectedMoq.toLocaleString('zh-CN')} 档已设为本单采用；分段码数与杂项系数已保存为业务部新 revision。`
    }
    pricingPanel.value?.acceptSavedPricing?.({
      markupTiers: markupTiers.map((tier) => ({ ...tier, include_in_output: tier.include_in_output !== false })),
      selectedMoq, activeMarkup, miscRatio, ...(componentMarkups.length ? { componentMarkups } : {}),
    })
    message.value = markupMessage.value
  } catch (error) {
    markupError.value = error instanceof Error ? error.message : '保存分段码数与杂项失败。'
  }
}

function toggleParticipationPanel() {
  if (participationPanelOpen.value) {
    selectedParticipation.value = []
    initialParticipation.value = []
    participationRemovalConfirmOpen.value = false
    participationPanelOpen.value = false
    return
  }
  const current = manageableOptionalSections.value
    .filter((section) => section.isRequired)
    .map((section) => section.code)
  selectedParticipation.value = [...current]
  initialParticipation.value = [...current]
  participationRemovalConfirmOpen.value = false
  participationPanelOpen.value = true
}

async function saveParticipationChanges(confirmRemovals = false) {
  if (!hasParticipationChanges.value) {
    message.value = '参与部门没有变化，已保留当前设置。'
    errorMessage.value = ''
    toggleParticipationPanel()
    return
  }
  const additions = participationChanges.value.additions
  const removals = participationChanges.value.removals
  if (removals.length && !confirmRemovals) {
    participationRemovalConfirmOpen.value = true
    return
  }
  message.value = ''
  errorMessage.value = ''
  try {
    if (additions.length) {
      await quoteStore.addParticipation(
        quote.value.id,
        quote.value.headerRevision,
        additions.map((section) => section.code),
      )
    }
    if (removals.length) {
      await quoteStore.removeParticipation(
        quote.value.id,
        quote.value.headerRevision,
        removals.map((section) => section.code),
      )
    }
    const changeMessages = [
      additions.length ? `已添加：${additions.map((section) => section.label).join('、')}` : '',
      removals.length ? `已移除：${removals.map((section) => section.label).join('、')}` : '',
    ].filter(Boolean)
    message.value = `参与部门已更新；${changeMessages.join('；')}。协作进度、成本汇总和最终放行已同步调整。`
    selectedParticipation.value = []
    initialParticipation.value = []
    participationRemovalConfirmOpen.value = false
    participationPanelOpen.value = false
    const currentActiveCode = activeContinuousSectionCode.value
    if (removals.some((section) => section.code === currentActiveCode)) {
      activeContinuousSectionCode.value = participatingSections.value[0]?.code ?? 'sales'
    } else if (additions[0]) {
      selectSection(additions[0].code)
    }
  } catch (error) {
    participationRemovalConfirmOpen.value = false
    errorMessage.value = error instanceof Error ? error.message : '更新参与部门失败。'
  }
}

async function removeParticipation(sectionCode: InternalQuoteSectionCode) {
  if (!canManageParticipation.value || !optionalSectionCodes.includes(sectionCode)) return
  message.value = ''
  errorMessage.value = ''
  const sectionLabel = quote.value.sections.find((section) => section.code === sectionCode)?.label ?? '该部门'
  try {
    await quoteStore.removeParticipation(quote.value.id, quote.value.headerRevision, [sectionCode])
    message.value = `${sectionLabel}已移出当前报价；已不再计入进度、成本汇总和最终放行。`
    const fallbackSection = participatingSections.value[0]?.code ?? 'sales'
    await router.replace({ query: { ...route.query, section: fallbackSection } })
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '移除参与部门失败。'
  }
}

async function openHeaderDialog(suggestion?: QuoteSuggestion | Event) {
  if (!canEditHeader.value || !quote.value.id) return
  if (hasUnsavedDepartmentChanges()) {
    errorMessage.value = '请先保存当前款，再修改报价资料。'
    return
  }
  headerSuggestion.value=suggestion && 'runId' in suggestion ? suggestion : undefined
  const requestedQuoteId = quote.value.id
  const requestedFactoryId = quote.value.factoryId
  headerDialogOpen.value = true
  headerDialogBusy.value = true
  headerDialogError.value = ''
  try {
    const [owners, customers] = await Promise.all([
      internalQuoteApi.listBusinessOwners(requestedFactoryId, requestedQuoteId),
      internalQuoteApi.listCustomers(requestedFactoryId),
    ])
    if (!headerDialogOpen.value || quote.value.id !== requestedQuoteId) return
    headerBusinessOwners.value = owners.map((owner) => ({ id: owner.id, username: owner.username, displayName: owner.display_name }))
    headerCustomers.value = Array.from(new Set([quote.value.customer, ...customers.map((customer) => customer.name)]))
  } catch (error) {
    if (headerDialogOpen.value && quote.value.id === requestedQuoteId) {
      headerDialogError.value = error instanceof Error ? error.message : '读取当前厂区客户和业务负责人失败。'
    }
  } finally {
    if (headerDialogOpen.value && quote.value.id === requestedQuoteId) headerDialogBusy.value = false
  }
}

function closeHeaderDialog() {
  if (headerDialogBusy.value) return
  headerDialogOpen.value = false
  headerDialogError.value = ''
  headerSuggestion.value = undefined
}

function openMaterialsDialog() {
  materialsDialogError.value = ''
  materialsDialogOpen.value = true
}

function closeMaterialsDialog() {
  if (materialsDialogBusy.value) return
  materialsDialogOpen.value = false
  materialsDialogError.value = ''
}

async function saveHeader(payload: InternalQuoteHeaderUpdateRequest) {
  if (!canEditHeader.value) return
  if (hasUnsavedDepartmentChanges()) {
    headerDialogError.value = '请先保存当前款，再修改报价资料。'
    return
  }
  headerDialogBusy.value = true
  headerDialogError.value = ''
  try {
    const id = quote.value.id
    await quoteStore.updateHeader(id, payload)
    if (id !== quote.value.id) return
    await quoteStore.loadBatchProducts(id)
    headerDialogOpen.value = false
    message.value = '报价资料已保存为新的报价头 revision。'
  } catch (error) {
    headerDialogError.value = error instanceof Error ? error.message : '保存报价资料失败。'
  } finally {
    headerDialogBusy.value = false
  }
}

async function saveReferenceMaterials(
  rows: Array<{ material: string; grade: string; price_hkd_lb: string }>,
  options: { closeAfter: boolean },
) {
  if (!canEditMaterials.value) return
  materialsDialogBusy.value = true
  materialsDialogError.value = ''
  message.value = ''
  errorMessage.value = ''
  try {
    await quoteStore.updateReferenceMaterials(quote.value.id, quote.value.headerRevision, rows)
    await quoteStore.loadBatchProducts(quote.value.id)
    if (options.closeAfter) materialsDialogOpen.value = false
    message.value = '本报价专用料价已保存；所有依赖部门已由服务器重新计算。'
  } catch (error) {
    const saveError = error instanceof Error ? error.message : '保存本报价专用料价失败。'
    materialsDialogError.value = saveError
    errorMessage.value = saveError
  } finally {
    materialsDialogBusy.value = false
  }
}

function hasUnsavedDepartmentChanges() {
  return Boolean(pricingPanel.value?.hasUnsavedChanges?.()) || Object.values(sectionEditors.value).some((editor) => editor?.hasUnsavedChanges?.())
}
const leavePricingOpen = ref(false)
let pendingPricingNavigation: Promise<boolean> | undefined
let resolvePricingNavigation: ((leave: boolean) => void) | undefined
function answerPricingNavigation(leave: boolean) {
  const resolve = resolvePricingNavigation
  resolvePricingNavigation = undefined
  pendingPricingNavigation = undefined
  leavePricingOpen.value = false
  resolve?.(leave)
}
function guardSidebarChanges() {
  if (!pricingPanel.value?.hasUnsavedChanges?.()) return true
  if (!pendingPricingNavigation) {
    leavePricingOpen.value = true
    pendingPricingNavigation = new Promise<boolean>((resolve) => { resolvePricingNavigation = resolve })
  }
  return pendingPricingNavigation
}
onBeforeUnmount(() => answerPricingNavigation(false))
onBeforeUnmount(registerQuoteNavigationGuard(() => {
  if (headerDialogOpen.value || materialsDialogOpen.value || packagingCopyOpen.value || seriesExportOpen.value || overviewOpen.value || productTool.value
      || wholeProductSaving.value || headerDialogBusy.value || materialsDialogBusy.value || copyBusyQuoteId.value
      || hasParticipationChanges.value || wholeRejectOpen.value || wholeWithdrawOpen.value || syncPanelOpen.value) {
    errorMessage.value = '请先完成或关闭当前报价操作，再切换页面或厂区。'
    return false
  }
  return guardSidebarChanges()
}))
useQuoteAssistantSelection(() => quoteSelection(selectedFactoryId.value, [quoteId.value], {
  ...(quoteStore.detailLoading || quoteStore.quoteDetailVerifiedId !== quoteId.value || loadedQuote.value?.factoryId !== selectedFactoryId.value
    ? { scope_error: '原报价版本尚未读取成功，请先重新读取。' } : {}),
  scope_note: '只查询此版本已保存的数据；页面未保存内容不带入。',
}))
function guardSidebarUnload(event: BeforeUnloadEvent) {
  if (!pricingPanel.value?.hasUnsavedChanges?.()) return
  event.preventDefault()
  event.returnValue = ''
}
onMounted(() => window.addEventListener('beforeunload', guardSidebarUnload))
onBeforeUnmount(() => window.removeEventListener('beforeunload', guardSidebarUnload))

async function saveWholeProductDraft() {
  message.value = ''
  errorMessage.value = ''
  if (currentAlternativeArchived.value) { errorMessage.value = '报价已归档，请在“包装方案与版本”中按提示恢复整单或此版本后再保存。'; return }
  const savableSections = participatingSections.value.filter((section) => sectionEditors.value[section.code]?.canSaveWholeQuoteDraft())
  if (!savableSections.length) {
    errorMessage.value = `“${quote.value.productName}”当前没有可保存的部门内容。`
    return
  }
  let drafts: ReturnType<InstanceType<typeof InternalQuoteSectionEditor>['getWholeQuoteDraft']>[]
  let pricingDraft: InternalQuoteSidebarPricingDraft | undefined
  let referenceFx: InternalQuoteReferenceFxDraft | undefined
  try {
    referenceFx = pricingPanel.value?.getFxDraft?.()
    pricingDraft = pricingPanel.value?.getPricingDraft?.()
    if (pricingDraft && !savableSections.some((section) => section.code === 'sales')) {
      throw new Error('业务部分段当前不可保存，请先保存或恢复侧栏报价设置。')
    }
    drafts = savableSections.map((section) => {
      const editor = sectionEditors.value[section.code]
      if (!editor) throw new Error(`${section.label}编辑器尚未就绪。`)
      const draft = editor.getWholeQuoteDraft(section.code === 'sales' ? pricingDraft : undefined)
      if (section.code === 'sales' && pricingDraft) {
        const baseline = pricingPanel.value?.getPricingBaseline?.()
        // A refreshed sidebar must never upgrade the revision of an older, dirty sales form.
        if (baseline?.revision && draft.revision !== baseline.revision) {
          quoteStore.conflictMessage = '业务部草稿和侧栏倍率来自不同版本，请核对最新资料。'
          throw new Error(quoteStore.conflictMessage)
        }
      }
      return draft
    })
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '无法读取当前页面草稿，请重新打开报价后再试。'
    return
  }
  wholeProductSaving.value = true
  try {
    const savedQuoteId = quote.value.id
    const result = await quoteStore.saveWholeProductSections(savedQuoteId, drafts, referenceFx)
    if (quote.value.id !== savedQuoteId) return
    for (const draft of drafts) {
      const saved = result.sections.find((section) => section.department === draft.sectionCode)
      if (saved) sectionEditors.value[draft.sectionCode]?.acceptSavedPayload(saved.payload, draft.payload, saved.revision, draft.localPayload)
    }
    if (pricingDraft) pricingPanel.value?.acceptSavedPricing?.(pricingDraft)
    if (referenceFx && result.savedHeaderRevision) pricingPanel.value?.acceptSavedFx?.(referenceFx, result.savedHeaderRevision)
    savedReadinessQuoteId.value = savedQuoteId
    const blockers = outputProblems(result.quote)
    message.value = quoteStore.refreshWarningQuoteId === savedQuoteId && quoteStore.refreshWarning
      ? '内容已保存，最新核价状态暂未读到，请重新读取后确认能否输出。'
      : blockers.length
        ? `“${quote.value.productName}”内容已保存，仍有 ${blockers.length} 项待补齐或重算，请按下方提示处理。`
        : `“${quote.value.productName}”当前全部现有内容已保存：${savableSections.map((section) => section.label).join('、')}。`
  } catch (error) {
    errorMessage.value = `${error instanceof Error ? error.message : '统一保存当前款失败'} 页面输入已保留，请按提示处理后再试。`
  } finally {
    wholeProductSaving.value = false
  }
}

async function openAlternative(id: string) {
  if (!active) return
  await router.push(getQuoteRoute(`/modules/sales-business/internal-quote-desk/${id}/collaboration`))
}

async function directOutput() {
  errorMessage.value = ''; message.value = ''
  if (currentAlternativeArchived.value) { errorMessage.value = '报价已归档，请在“包装方案与版本”中按提示恢复整单或此版本后再输出。'; return }
  if (!canDirectOutput.value) { errorMessage.value = '当前账号没有输出权限。'; return }
  if (hasUnsavedDepartmentChanges()) { errorMessage.value = '当前页面还有未保存的内容，请先保存当前款，再直接输出。'; return }
  if (savedOutputProblems.value.length) {
    savedReadinessQuoteId.value = quote.value.id
    errorMessage.value = '请先完成输出前检查中的待处理项目。'
    return
  }
  const sales = salesSection.value?.payload
  const confirmZero = pendingIndonesiaFreight(quote.value.regionCode, sales)
  if (confirmZero && !window.confirm('印尼运费未确认。确定按 0 港元输出？取消后可到业务部填写。')) return
  try {
    const record = await quoteStore.directIssue(quote.value.id, quote.value.headerRevision, confirmZero) as { id: string; file_name: string }
    message.value = '报价已输出，文件记录已保留。仍可修改并再次输出；需要锁定时请在报价首页手动冻结。'
    await quoteStore.downloadExport(quote.value.id, record.id, record.file_name)
  } catch (error) { errorMessage.value = error instanceof Error ? error.message : '输出失败，请检查资料完整性后重试。' }
}

function openSeriesExport() {
  if (hasUnsavedDepartmentChanges()) { errorMessage.value = '请先保存当前款，再输出系列报价。'; return }
  if (currentAlternativeArchived.value) { errorMessage.value = '请先恢复归档报价，再输出系列报价。'; return }
  seriesExportOpen.value = true
}
async function resolveSeriesProblem(id: string, code: string) {
  if (hasUnsavedDepartmentChanges()) { errorMessage.value = '请先保存当前款，再前往处理。'; return }
  seriesExportOpen.value = false
  overviewOpen.value = false
  productTool.value = undefined
  await nextTick()
  if (id === quote.value.id) {
    if (code === 'formula') await showFormulaRecovery()
    else if (code && participatingSections.value.some(section => section.code === code)) selectSection(code as InternalQuoteSectionCode)
    else document.getElementById('quote-alternatives')?.scrollIntoView({ block: 'start' })
    return
  }
  const suffix = code === 'formula' ? '?formulaRecovery=1' : code ? `?outputSection=${encodeURIComponent(code)}` : '#quote-alternatives'
  await router.push(getQuoteRoute(`/modules/sales-business/internal-quote-desk/${id}/collaboration${suffix}`))
}

function seriesExported() {
  seriesExportOpen.value = false
  message.value = '系列报价已输出到一个 Excel，每款一个工作表。'
}

async function submitWholeReview() {
  message.value = ''
  errorMessage.value = ''
  if (!canSubmitWholeReview.value) {
    errorMessage.value = '当前账号没有该厂区的整单提交权限。'
    return
  }
  if (!batchReady.value) {
    errorMessage.value = '批次内全部产品的参与部门都保存有效内容后，才能一次提交整批审核。'
    return
  }
  if (hasUnsavedDepartmentChanges()) {
    errorMessage.value = '页面仍有未保存的修改，请先在页面最下方点击“保存”，再提交审核。'
    return
  }
  try {
    await quoteStore.submitFinal(quote.value.id, quote.value.headerRevision)
    await quoteStore.loadBatchProducts(quote.value.id)
    message.value = `${batchProducts.value.length} 款报价已全部锁定并一次提交给 ${quote.value.businessOwner} 审核。`
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '提交整单审核失败。'
  }
}

async function approveWholeReview() {
  message.value = ''
  errorMessage.value = ''
  if (!canReviewWhole.value) {
    errorMessage.value = `只有创建报价时指定的整单审核人（${quote.value.businessOwner}）可以审核。`
    return
  }
  try {
    await quoteStore.reviewFinal(quote.value.id, quote.value.headerRevision, 'approve')
    await quoteStore.loadBatchProducts(quote.value.id)
    message.value = '整批审核已通过，每款产品都可分别进入汇总与受控输出。'
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '整单审核通过失败。'
  }
}

function toggleWholeReject() {
  wholeWithdrawOpen.value = false
  wholeRejectOpen.value = !wholeRejectOpen.value
  wholeRejectReason.value = ''
}

async function recalculateFormula() {
  errorMessage.value = ''
  message.value = ''
  if (hasUnsavedDepartmentChanges()) {
    errorMessage.value = '请先保存当前款，再按当前公式重算。'
    return
  }
  if (!canSyncReference.value) {
    errorMessage.value = '当前账号没有该厂区的公式重算权限。'
    return
  }
  if (!syncReason.value.trim()) {
    errorMessage.value = '请填写公式重算原因。'
    return
  }
  try {
    await quoteStore.recalculateFormula(quote.value.id, quote.value.headerRevision, syncReason.value.trim())
    message.value = `已按当前公式 ${quote.value.currentFormulaVersion} 重算；受影响审批需要重新提交。`
    formulaRecoveryNotice.value = '重算完成，请重新打开复制或输出窗口读取最新状态。'
    syncReason.value = ''
    syncPanelOpen.value = false
  } catch (error) { errorMessage.value = error instanceof Error ? error.message : '按当前公式重算失败。' }
}

function toggleWholeWithdraw() {
  wholeRejectOpen.value = false
  wholeWithdrawOpen.value = !wholeWithdrawOpen.value
  wholeWithdrawReason.value = ''
}

async function withdrawWholeReview() {
  message.value = ''
  errorMessage.value = ''
  if (!canWithdrawWhole.value || !wholeWithdrawReason.value.trim()) {
    errorMessage.value = '仅建单人可在审核前退回修改，请填写退回原因。'
    return
  }
  try {
    await quoteStore.withdrawFinal(quote.value.id, quote.value.headerRevision, wholeWithdrawReason.value.trim())
    await quoteStore.loadBatchProducts(quote.value.id)
    wholeWithdrawOpen.value = false
    wholeWithdrawReason.value = ''
    message.value = '报价已退回修改，整批内容已解锁；修改完成后请重新提交审核。'
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '退回修改失败，请刷新报价状态后重试。'
  }
}

async function rejectWholeReview() {
  message.value = ''
  errorMessage.value = ''
  if (!canReviewWhole.value) {
    errorMessage.value = `只有创建报价时指定的整单审核人（${quote.value.businessOwner}）可以退回。`
    return
  }
  if (!wholeRejectReason.value.trim()) {
    errorMessage.value = '整单退回必须填写原因。'
    return
  }
  try {
    await quoteStore.reviewFinal(quote.value.id, quote.value.headerRevision, 'reject', wholeRejectReason.value.trim())
    await quoteStore.loadBatchProducts(quote.value.id)
    message.value = '整批报价已退回并全部解锁，各产品、各部门可按原权限继续修改。'
    wholeRejectOpen.value = false
    wholeRejectReason.value = ''
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '整单退回失败。'
  }
}

onMounted(loadSwitchedProduct)
watch(quoteId, loadSwitchedProduct)
watch(quoteId, () => {
  headerDialogOpen.value = false
  headerDialogBusy.value = false
  previewMainMarkup.value = undefined
  wholeWithdrawOpen.value = false
  wholeWithdrawReason.value = ''
})
watch([selectedFactoryId, () => loadedQuote.value?.factoryId], ([factoryId, quoteFactoryId]) => {
  if (!quoteFactoryId || quoteFactoryId === factoryId || !isFactoryContextId(factoryId)) return
  void router.replace(getFactoryScopedRoute('/modules/sales-business/internal-quote-desk', factoryId))
})
watch([quoteId, canSyncReference], () => {
  syncPanelOpen.value = false
  syncReason.value = ''
})
watch(quoteId, () => {
  markupMessage.value = ''
  formulaRecoveryNotice.value = ''
  markupError.value = ''
  sectionBlockProgress.value = {}
  wholeRejectOpen.value = false
  wholeRejectReason.value = ''
  productImagePreviewOpen.value = false
  materialsDialogOpen.value = false
})
watch([isContinuousQuote, participatingSections], async ([whole]) => {
  if (!whole) {
    sectionObserver?.disconnect()
    sectionObserver = undefined
    return
  }
  if (!participatingSections.value.some((section) => section.code === activeContinuousSectionCode.value)) {
    activeContinuousSectionCode.value = participatingSections.value[0]?.code ?? 'sales'
  }
  if ('section' in route.query) {
    const { section: _section, ...query } = route.query
    await router.replace({ query })
  }
  await nextTick()
  setupSectionObserver()
}, { immediate: true })
onBeforeUnmount(() => {
  sectionObserver?.disconnect()
  stopRightPanelResize()
})
</script>

<template>
  <div class="quote-collaboration-page">
    <section v-if="creation && (creation.failed.length || creation.refreshError)" class="creation-notice" role="status">
      <strong>报价 {{ creation.quoteNo }} 已创建，无需重复建单。</strong>
      <div v-if="creation.refreshError">{{ creation.refreshError }}。<button type="button" :disabled="quoteStore.detailLoading || creation.retrying || hasUnsavedDepartmentChanges()" @click="loadQuote">重新读取</button></div>
      <p v-if="creation.failed.length">以下文件尚未上传成功，请在刷新浏览器或切换厂区前重试。</p>
      <div v-for="(job, index) in creation.failed" :key="index">
        <span>{{ job.label }} · {{ job.file.name }}（{{ job.error }}）</span>
        <button type="button" :disabled="creation.retrying || quoteStore.submitting || quoteStore.detailLoading"
          :aria-label="`重试上传 ${job.file.name}`" @click="retryCreatedFile(index)">重试上传</button>
        <button type="button" :disabled="creation.retrying" :aria-label="`标记 ${job.file.name} 已自行处理`"
          @click="creation.failed.splice(index, 1)">已自行处理</button>
      </div>
    </section>
    <section v-if="!loadedQuote || quoteStore.quoteDetailFailedId === quoteId" class="rounded-xl border border-border bg-card p-5" aria-live="polite">
      <h1 class="text-lg font-semibold">{{ quoteStore.detailLoading ? '正在读取原报价…' : '原报价暂不可用' }}</h1>
      <p v-if="quoteStore.errorMessage" role="alert" class="my-3 text-destructive">{{ quoteStore.errorMessage }}</p>
      <button type="button" class="my-3 rounded-md border border-input px-4 py-2 focus-visible:outline-2 focus-visible:outline-ring" :disabled="quoteStore.detailLoading" @click="loadQuote">重新读取</button>
      <RouterLink :to="getQuoteRoute('/modules/sales-business/internal-quote-desk')" class="ml-4 text-primary underline">返回报价首页</RouterLink>
    </section>
    <p v-if="loadedQuote && quoteStore.detailLoading" class="quote-refresh-status" role="status">正在更新报价，请稍候…</p>
    <!-- Keep the layout during refresh without exposing unverified amounts or editable controls. -->
    <div v-if="loadedQuote" v-show="quoteStore.quoteDetailFailedId !== quoteId" class="quote-verified-content"
      :style="{ visibility: quoteStore.detailLoading ? 'hidden' : undefined }"
      :inert="quoteStore.detailLoading || undefined" :aria-busy="quoteStore.detailLoading" :aria-hidden="quoteStore.detailLoading || undefined">
    <BusinessShareButton v-if="loadedQuote" :reference="{ resource_type: 'internal_quote', resource_id: quote.id, factory_id: quote.factoryId }" />
    <nav class="quote-breadcrumb" aria-label="内部报价导航"><RouterLink :to="getQuoteRoute('/modules/sales-business/internal-quote-desk')"><ArrowLeft />报价首页</RouterLink><ChevronRight /><span>{{ quote.quoteNo }}</span><ChevronRight /><strong>{{ isContinuousQuote ? '整单协作' : '部门协作' }}</strong></nav>

    <header id="quote-page-overview" class="quote-collaboration-head">
      <div class="quote-head-product">
        <div class="quote-head-picture">
        <div class="quote-head-image" :class="{ empty: !currentProductImageUrl }">
          <button v-if="currentProductImageUrl" type="button" class="quote-head-image-preview" :aria-label="`预览 ${quote.productName} 产品主图`" aria-haspopup="dialog" :aria-expanded="productImagePreviewOpen" @click="productImagePreviewOpen = true">
            <img :src="currentProductImageUrl" :alt="`${quote.productName} 产品主图`">
            <span><Maximize2 />点击预览</span>
          </button>
          <span v-else><FileImage /><b>产品主图</b></span>
        </div>
        <InternalQuoteProductImageUpload v-if="loadedQuote" :key="quote.id" :quote="quote" :has-image="!!currentProductImageUrl" :has-unsaved-changes="hasUnsavedDepartmentChanges" @open="openAlternative" />
        </div>
        <div class="quote-head-main"><div class="quote-title-row"><h1>{{ quote.productName }}</h1><span>{{ quoteRegionLabel(quote.regionCode) }}</span><span>{{ collaborationStatusLabel }}</span><b v-if="isMultiProduct">第 {{ currentBatchProduct?.position ?? quote.batchPosition }}/{{ batchProducts.length }} 款</b><em v-if="baselineDifferenceLabel" class="quote-baseline-comparison" :class="{ same: !currentBatchProduct?.differsFromBaseline }">{{ baselineDifferenceLabel }}</em></div><p>{{ quote.batchQuoteNo || quote.quoteNo }} · {{ quote.customer }} · {{ quote.versionLabel }}</p><div class="quote-head-meta"><span><Building2 />{{ quote.factoryName }} / {{ quote.workshopName }}</span><span><CircleUserRound />{{ quote.initiatorDepartment === 'engineering' ? '工程部' : '业务部' }}发起 · {{ quote.initiatorName }}</span><span><CircleUserRound />{{ isDirectOutput ? '业务负责人' : isContinuousQuote ? '整批审核人' : '全部分段审核' }} · {{ quote.businessOwner }}</span><span v-if="quote.targetDate"><CalendarDays />目标 {{ quote.targetDate }}</span></div></div>
      </div>
      <div class="quote-head-progress"><div><span>{{ isContinuousQuote ? '部门填写进度' : '参与分段进度' }}</span><strong>{{ completedCount }}/{{ participatingSections.length }}</strong></div><div class="quote-progress-bar"><span :style="{ width: `${progressPercent}%` }" /></div>
        <button v-if="canViewOverview" type="button" class="series-overview-trigger" aria-haspopup="dialog"
          :disabled="wholeProductSaving || quoteStore.submitting" @click="openOverview"><Layers3 />系列报价总览（{{ batchProducts.length }} 款）</button>
        <p v-if="overviewNotice && (hasUnsavedDepartmentChanges() || hasParticipationChanges)" role="alert" class="text-xs text-amber-800">{{ overviewNotice }}</p>
        <button v-if="canEditHeader" type="button" @click="openHeaderDialog"><Pencil />修改报价资料</button><button v-if="canManageParticipation && manageableOptionalSections.length && (!isContinuousQuote || ['drafting', 'rejected'].includes(quote.status))" type="button" @click="toggleParticipationPanel"><UserPlus />添加、删除参与部门</button><button type="button" :disabled="quoteStore.detailLoading" @click="loadQuote"><RefreshCw />重新读取最新 revision</button></div>
    </header>

    <InternalQuotePriceBasis v-if="loadedQuote" :key="quote.id" :quote="quote" :has-unsaved-changes="hasUnsavedDepartmentChanges()" :read-only="isReadOnly" />
    <div v-if="pendingAssistantRemark" class="quote-assistant-prefill" role="status"><p>有一条曜灵备注建议待你核对。{{ canEditHeader ? '打开原表单后可明确追加到备注；尚未保存。' : '当前原报价不可修改资料，建议不会写入。' }}</p><button type="button" :disabled="remarkPrefillBusy || !canEditHeader || headerDialogBusy || headerDialogOpen" @click="openAssistantRemark">{{ remarkPrefillBusy ? '正在核对来源与原版本…' : '打开原表单核对备注' }}</button><button type="button" @click="clearQuotePrefill">丢弃建议</button></div>
    <section v-if="participationPanelOpen" class="quote-participation-panel">
      <div class="quote-participation-copy"><UserPlus /><span><strong>添加、删除参与部门</strong><small>业务部和装配部固定参与；工程部及其他部门按产品需要选择。勾选表示参与，取消勾选表示移除。保存后会同步调整连续报价页、协作进度、成本汇总和最终放行。</small></span></div>
      <div class="quote-participation-options">
        <label v-for="section in manageableOptionalSections" :key="section.code" :class="{ active: selectedParticipation.includes(section.code) }">
          <input v-model="selectedParticipation" type="checkbox" :value="section.code" @change="participationRemovalConfirmOpen = false">
          <CheckCircle2 />
          <span>{{ section.label }}<small>{{ selectedParticipation.includes(section.code) ? '已参与' : '未参与' }}</small></span>
        </label>
      </div>
      <div class="quote-participation-actions"><button type="button" class="secondary" @click="toggleParticipationPanel">取消</button><button type="button" class="primary" :disabled="quoteStore.submitting" @click="saveParticipationChanges()">{{ quoteStore.submitting ? '保存中…' : '保存参与部门' }}</button></div>
      <div v-if="participationRemovalConfirmOpen" class="quote-participation-confirm" role="alert">
        <AlertTriangle />
        <span><strong>确认移除 {{ participationChanges.removals.map((section) => section.label).join('、') }}？</strong><small>这些部门当前填写内容和未保存修改将不再计入本报价；历史 revision 和审计记录仍会保留，以后仍可重新添加。</small></span>
        <span v-if="participationChanges.removals.some(section => section.code === 'engineering')"><small>移除工程部后，仍关联工程模具的啤机明细需重新核对或解除联动，完成核价后再输出。</small></span>
        <button type="button" class="secondary" @click="participationRemovalConfirmOpen = false">返回选择</button>
        <button type="button" class="danger" :disabled="quoteStore.submitting" @click="saveParticipationChanges(true)">{{ quoteStore.submitting ? '保存中…' : '确认移除并保存' }}</button>
      </div>
    </section>

    <details v-if="quote.historySources?.length" class="quote-history-evidence">
      <summary>历史引用来源 · {{ quote.historySources.length }} 条（新单独立核价）</summary>
      <p v-for="(source, index) in quote.historySources" :key="index">{{ source.target_component_id ? '分项' : '整款' }}：{{ source.quote_no }} / {{ source.version_label }} / {{ source.region_code === 'mainland' ? '大陆价' : source.region_code === 'indonesia' ? '印尼价' : '未分地区' }} / {{ source.product_name }}{{ source.component_name ? ` / ${source.component_name}` : '' }}</p>
    </details>

    <p v-if="isReadOnly" class="quote-readonly-banner"><Building2 aria-hidden="true" />{{ isForeignReadOnly ? '当前为跨厂只读视图；部门编辑、整单审核、参考同步及其他业务操作仅允许在所属厂区执行。' : '当前账号仅可查看该报价，没有可用的部门编辑、整单审核或参考同步权限。' }}</p>

    <InternalQuoteSeriesOverview v-if="overviewOpen && summaryVisible && quote.summaryVisible === true" ref="seriesOverview"
      :quote-id="quote.id" :batch-no="quote.batchQuoteNo || quote.quoteNo" :factory-name="quote.factoryName" :products="batchProducts"
      :read-only="isReadOnly" :direct-output="isDirectOutput" :can-price="isDirectOutput && canEditMarkup && !isReadOnly"
      :refresh-products="() => quoteStore.loadBatchProducts(quote.id)"
      @open="openOverviewProduct" @close="overviewOpen = false" @tool="openProductTool" @locate="resolveSeriesProblem" />
    <InternalQuoteProductTools v-if="productTool" :key="quote.id" :products="batchProducts" :current-id="quote.id"
      :mode="productTool" :overview="seriesOverview" :read-only="isReadOnly" :can-check-series="canViewOverview" :can-edit-header="canEditHeader" :can-edit-sales="canEditSection('sales')" :just-play="isComponentPricing" :save="saveProductTool"
      @close="productTool = undefined" @locate="resolveSeriesProblem" />
    <InternalQuotePackagingCopy v-if="packagingCopyOpen" :quote="quote" :products="batchProducts" :has-unsaved-changes="hasUnsavedDepartmentChanges" @close="packagingCopyOpen = false" @copied="packagingCopied" @resolve-formula="openPackagingSourceFormula" />
    <InternalQuoteSeriesExport v-if="seriesExportOpen" :key="quote.id" :quote="quote" :products="batchProducts" :has-unsaved-changes="hasUnsavedDepartmentChanges" @close="seriesExportOpen = false" @completed="seriesExported" @resolve="resolveSeriesProblem" />
    <InternalQuoteAlternatives v-if="loadedQuote" :quote="quote" :has-unsaved-changes="hasUnsavedDepartmentChanges" @open="openAlternative" @changed="loadQuote" @archive-state="updateArchiveState" />

    <section v-if="isContinuousQuote" class="quote-whole-review-panel" :class="quote.status">
      <div class="quote-whole-review-icon"><ShieldCheck v-if="['released', 'exported'].includes(quote.status)" /><AlertTriangle v-else-if="quote.status === 'rejected'" /><LockKeyhole v-else-if="quote.status === 'final_pending'" /><Send v-else /></div>
      <div class="quote-whole-review-copy"><span>{{ isDirectOutput ? '方案独立输出' : isMultiProduct ? '整批一次审核' : '整单审核' }}</span><h2>{{ collaborationStatusLabel }}</h2><p>{{ wholeReviewDescription }}</p><div><b>{{ isDirectOutput ? '业务负责人' : '指定审核人' }}：{{ quote.businessOwner }}</b><b v-if="isMultiProduct">产品数量：{{ batchProducts.length }} 款</b><b>当前款部门完成：{{ completedCount }}/{{ participatingSections.length }}</b><b>报价头 r{{ quote.headerRevision }}</b></div></div>
    </section>

    <div ref="referenceBanner" class="quote-snapshot-banner" tabindex="-1"><Layers3 /><span><strong>{{ formulaStale ? '旧公式待重算' : '已保存的汇率与参考价格' }}</strong>{{ quote.referenceSnapshotId }} · RMB→HKD {{ quote.fxRmbHkd.toFixed(2) }} · HKD→USD {{ quote.fxHkdUsd.toFixed(2) }}</span><em>{{ formulaStale ? '已保存的部门资料仍保留；按当前公式重算后，再核对总价并输出。' : '同步最新参考表将产生新 revision，并使受影响审批失效' }}</em><button v-if="canSyncReference" type="button" @click="syncPanelOpen = !syncPanelOpen">{{ formulaStale ? '处理旧公式' : '同步最新参考表' }}</button></div>
    <p v-if="formulaRecoveryNotice" class="quote-page-message" role="status">{{ formulaRecoveryNotice }}</p>
    <section v-if="syncPanelOpen && canSyncReference" class="quote-sync-panel"><div><strong>{{ formulaStale ? '处理旧公式' : '同步最新参考表' }}</strong><span>按当前公式重算：沿用本报价原有汇率和参考价格，金额可能随公式更新而变化。同步最新参考表：同时更新参考资料。两项操作都会重算已填写部门，并使受影响审批和当前输出状态失效；历史输出文件仍保留。</span></div><textarea ref="syncReasonInput" v-model="syncReason" rows="2" placeholder="必须填写变更原因" aria-label="公式或参考资料变更原因" /><button type="button" class="secondary" @click="syncPanelOpen = false">取消</button><button v-if="formulaStale" type="button" class="primary" :disabled="!syncReason.trim() || quoteStore.submitting" @click="recalculateFormula">按当前公式重算</button><button type="button" class="primary" :disabled="!syncReason.trim() || quoteStore.submitting || !canSyncReference" @click="syncReference">同步最新参考表</button></section>
    <p v-if="message" class="quote-page-message success">{{ message }}</p><p v-if="errorMessage" class="quote-page-message error">{{ errorMessage }}</p><p v-if="quoteStore.refreshWarning && quoteStore.refreshWarningQuoteId === quote.id" class="quote-page-message error" role="status">{{ quoteStore.refreshWarning }} <button type="button" :disabled="quoteStore.detailLoading || quoteStore.submitting" @click="quoteStore.refreshAfterMutation(quote.id)">重新读取</button></p><p v-if="quoteStore.errorMessage" class="quote-page-message error">{{ quoteStore.errorMessage }}</p>
    <p v-if="quoteStore.conflictMessage && !isContinuousQuote" class="quote-page-message conflict"><span>{{ quoteStore.conflictMessage }}</span><button type="button" @click="discardAndReload">放弃本地表单并重新读取</button></p>

    <div class="quote-collaboration-grid" :class="{ 'whole-review-layout': isContinuousQuote }">
      <aside class="quote-edge-panel quote-edge-panel-left" aria-label="鼠标移入展开页面导航">
        <button type="button" class="quote-edge-handle" aria-label="展开页面导航" title="移入或聚焦后展开页面导航"><ChevronRight /><span>页面导航</span></button>
        <div class="quote-edge-panel-body quote-navigation-stack">
          <InternalQuoteSectionRail :sections="participatingSections" :active-code="activeSectionCode" :whole-quote-review="isContinuousQuote" :direct-output="isDirectOutput" :block-progress="sectionBlockProgress" :different-section-codes="baselineDifferentSections" @select="selectSection" @select-page="selectPageAnchor" />
        </div>
      </aside>
      <div v-if="isContinuousQuote" class="quote-continuous-sections" aria-label="整单连续报价内容">
        <section v-if="isMultiProduct" class="quote-component-product-level" :aria-label="isComponentPricing ? 'JustPlay 系列产品当前单款' : '系列产品当前单款'">
          <div><strong>系列产品 / 当前单款</strong><span>{{ isComponentPricing ? '先选择系列中的单款，再选择该单款下的配件。' : '在这里切换当前填写的系列单款。' }}</span></div>
          <InternalQuoteProductActions :products="batchProducts" :current-quote-id="quote.id" :can-manage="canManageParticipation" :can-copy-baseline="!quote.productRootId || quote.productRootId === quote.id" :copy-busy-quote-id="copyBusyQuoteId" @switch="switchProduct" @copy-baseline="copyBaselineToProduct" @copy-packaging="openPackagingCopy" />
        </section>
        <InternalQuoteComponentScopePicker v-if="isComponentPricing" :key="quote.id" v-model="activePricingComponentId"
          :product-name="quote.productName" :components="pricingComponents" :busy="quoteStore.submitting || wholeProductSaving"
          :add-component="canAddComponent ? addPricingComponent : undefined" />
        <InternalQuoteComponentImage v-if="isComponentPricing && activePricingComponentId" :key="`${quote.id}:${activePricingComponentId}`" :quote-id="quote.id" :component-id="activePricingComponentId" :component-name="pricingComponents.find(c => c.id === activePricingComponentId)?.name ?? '分项'" :revision="quote.headerRevision" :editable="canManageParticipation && ['drafting', 'rejected'].includes(quote.status)" @changed="quoteStore.loadQuote(quote.id, true)" />
        <article v-for="section in participatingSections" :id="`quote-section-${section.code}`" :key="section.code" :ref="(node) => setSectionNode(section.code, node)" class="quote-continuous-section" :data-section-code="section.code">
          <InternalQuoteSectionEditor :key="`${quote.id}:${section.code}:${editorResetKey}`" :archived="currentAlternativeArchived" :ref="(instance) => setSectionEditorRef(section.code, instance)" :quote="quote" :section="section" :sales-draft="currentSalesDraft" :can-edit="canEditSection(section.code)" :can-review="false" :can-remove="canRemoveSection(section.code)" :active-pricing-component-id="activePricingComponentId" :main-markup-preview="previewMainMarkup" :engineering-payload="currentEngineeringPayload" :can-edit-material-prices="canEditMaterials" :differs-from-baseline="baselineDifferentSections.includes(section.code)" :difference-details="currentBatchProduct?.differentSectionDetails[section.code] ?? []" whole-quote-review @remove="removeParticipation" @block-progress="updateSectionBlockProgress" @draft-change="updateDepartmentDraft" @request-material-prices="openMaterialsDialog" @preview-file="openDepartmentFile" />
        </article>
        <footer id="quote-page-actions" class="quote-whole-product-actions" aria-label="整单操作">
          <div class="quote-action-feedback" aria-live="polite">
            <InternalQuoteOutputProblems v-if="savedReadinessQuoteId === quote.id && !hasUnsavedDepartmentChanges() && !(quoteStore.refreshWarningQuoteId === quote.id && quoteStore.refreshWarning)" :problems="savedOutputProblems" @locate="code => resolveSeriesProblem(quote.id, code)" />
            <p v-if="currentAlternativeArchived" class="quote-page-message conflict">{{ wholeDocumentArchived ? '整单报价已归档' : '此版本已归档' }}，数据和历史记录保留。请先到 <a href="#quote-alternatives">包装方案与版本</a> 点击{{ wholeDocumentArchived ? '“恢复整单报价”' : '“恢复显示”' }}，填写说明并确认恢复，再保存或输出。</p>
            <p v-if="message" class="quote-page-message success" role="status">{{ message }}</p>
            <p v-if="errorMessage || quoteStore.errorMessage" class="quote-page-message error" role="alert">{{ errorMessage || quoteStore.errorMessage }}</p>
            <p v-if="quoteStore.conflictMessage" class="quote-page-message conflict"><span>本地输入已保留。核对后可继续编辑，或放弃本地修改重新读取。</span><button type="button" :disabled="quoteStore.detailLoading || quoteStore.submitting" @click="discardAndReload">放弃本地表单并重新读取</button></p>
          </div>
          <div class="quote-whole-product-actions-copy"><strong>整单操作</strong><span>{{ currentAlternativeArchived ? '当前报价已归档，请先在上方方案面板恢复后继续保存或输出。' : isDirectOutput ? '保存并补齐全部待处理项目后即可输出；包装或结构调整时，在上方复制新方案或新版本。' : '在这里查看汇总、保存当前款、切换款号、复制基准款，以及提交或审核整单。' }}</span><small>当前款：{{ quote.productName }} · {{ quoteRegionLabel(quote.regionCode) }} · 最后更新 {{ quote.updatedAt }}</small></div>
          <div class="quote-whole-product-actions-controls">
            <button type="button" class="quote-whole-product-save" title="保存当前款全部现有内容" :disabled="currentAlternativeArchived || wholeProductSaving || quoteStore.submitting" @click="saveWholeProductDraft"><Save />{{ wholeProductSaving ? '保存中…' : '保存' }}</button>
            <div class="quote-whole-review-actions quote-whole-product-workflow">
              <button v-if="canViewOverview" type="button" :disabled="wholeProductSaving || quoteStore.submitting" @click="openOverview">系列报价总览</button>
              <button v-if="isDirectOutput && currentBatchProduct" type="button" :disabled="wholeProductSaving || quoteStore.submitting" @click="openProductTool('check')">输出前检查</button>
              <button v-if="isMultiProduct && summaryVisible && batchProducts.some(p => p.regionCode === 'mainland') && batchProducts.some(p => p.regionCode === 'indonesia')" type="button" @click="openProductTool('compare')">双地区对比</button>
              <button v-if="isDirectOutput && isMultiProduct && canEditMarkup && !isReadOnly" type="button" :disabled="wholeProductSaving || quoteStore.submitting" @click="openProductTool('pricing')">批量调价</button>
              <RouterLink v-if="summaryVisible" :to="getQuoteRoute(`/modules/sales-business/internal-quote-desk/${quote.id}/summary`)"><BarChart3 />查看汇总与输出</RouterLink>
              <button v-if="isDirectOutput && !['exported', 'archived'].includes(quote.status)" type="button" class="primary" title="输出后仍可修改，历史文件保留" :disabled="currentAlternativeArchived || !canDirectOutput || wholeProductSaving || quoteStore.submitting" @click="directOutput">输出报价</button>
              <button v-if="isMultiProduct && !currentAlternativeArchived && quote.status !== 'archived' && authStore.can('internal_quote:export', quote.factoryId, 'sales-business')" type="button" class="primary" :disabled="wholeProductSaving || quoteStore.submitting" @click="openSeriesExport">系列报价一起输出</button>
              <button v-if="!isDirectOutput && !['final_pending', 'released', 'exported', 'archived'].includes(quote.status)" type="button" class="primary" :title="!canSubmitWholeReview ? '当前账号没有整单提交权限' : !batchReady ? '全部产品完成后可提交审核' : '提交审核'" :disabled="!canSubmitWholeReview || !batchReady || quoteStore.submitting" @click="submitWholeReview"><Send />{{ quoteStore.submitting ? '提交中…' : '提交审核' }}</button>
              <span v-if="!isDirectOutput && !['final_pending', 'released', 'exported', 'archived'].includes(quote.status) && !canSubmitWholeReview">当前账号无提交权限</span>
              <span v-else-if="!isDirectOutput && !['final_pending', 'released', 'exported', 'archived'].includes(quote.status) && !batchReady">全部产品完成后可提交</span>
              <template v-if="quote.status === 'final_pending' && canReviewWhole"><button type="button" class="reject" :disabled="quoteStore.submitting" @click="toggleWholeReject"><XCircle />退回整单</button><button type="button" class="primary" :disabled="quoteStore.submitting" @click="approveWholeReview"><ShieldCheck />整单审核通过</button></template>
              <span v-else-if="quote.status === 'final_pending'">等待指定审核人处理</span>
              <button v-if="canWithdrawWhole" type="button" class="reject" :disabled="quoteStore.submitting" @click="toggleWholeWithdraw"><ArrowLeft />退回修改</button>
            </div>
          </div>
          <section v-if="wholeRejectOpen && canReviewWhole && quote.status === 'final_pending'" class="quote-whole-reject-panel quote-whole-product-reject"><div><strong>退回整份报价</strong><span>退回原因会写入整单审核记录，确认后报价头和全部部门内容同时解锁。</span></div><textarea v-model="wholeRejectReason" rows="2" placeholder="必须填写整单退回原因" /><button type="button" @click="toggleWholeReject">取消</button><button type="button" class="primary" :disabled="!wholeRejectReason.trim() || quoteStore.submitting" @click="rejectWholeReview">确认退回整单</button></section>
          <section v-if="wholeWithdrawOpen && canWithdrawWhole" class="quote-whole-reject-panel quote-whole-product-reject" aria-label="建单人退回修改"><div><strong>审核前退回修改</strong><span>确认后撤回整批报价的待审核状态，保留已填内容并解锁。修改完成后需重新提交审核，原因将记录在操作历史中。</span></div><textarea v-model="wholeWithdrawReason" rows="2" maxlength="2000" aria-label="退回修改原因" placeholder="请填写退回修改原因" /><button type="button" :disabled="quoteStore.submitting" @click="toggleWholeWithdraw">取消</button><button type="button" class="primary" :disabled="!wholeWithdrawReason.trim() || quoteStore.submitting" @click="withdrawWholeReview">确认退回修改</button></section>
        </footer>
      </div>
      <InternalQuoteSectionEditor v-else :key="`${quote.id}:${activeSection.code}:${editorResetKey}`" :archived="currentAlternativeArchived" :ref="(instance) => setSectionEditorRef(activeSection.code, instance)" :quote="quote" :section="activeSection" :sales-draft="currentSalesDraft" :can-edit="canEditActive" :can-review="canReviewActive" :can-remove="canRemoveActive" :active-pricing-component-id="activePricingComponentId" :main-markup-preview="previewMainMarkup" :engineering-payload="currentEngineeringPayload" :can-edit-material-prices="canEditMaterials" :differs-from-baseline="baselineDifferentSections.includes(activeSection.code)" :difference-details="currentBatchProduct?.differentSectionDetails[activeSection.code] ?? []" @remove="removeParticipation" @block-progress="updateSectionBlockProgress" @draft-change="updateDepartmentDraft" @request-material-prices="openMaterialsDialog" @preview-file="openDepartmentFile" />
      <aside class="quote-edge-panel quote-edge-panel-right" :class="{ open: rightPanelPinned, resizing: rightPanelResizing }" :style="{ width: `${rightPanelWidth}px` }" aria-label="鼠标移入展开报价与资料侧栏">
        <button type="button" class="quote-edge-handle" :aria-label="rightPanelPinned ? '收起报价与资料侧栏' : '展开报价与资料侧栏'" title="移入可临时展开；点击可固定或收起" @click="rightPanelPinned = !rightPanelPinned"><ChevronRight /><span>报价与资料</span></button>
        <button type="button" class="quote-edge-resizer" aria-label="拖动调整侧栏宽度" title="左右拖动调整侧栏宽度" @pointerdown="startRightPanelResize" />
        <div class="quote-edge-panel-body">
          <nav class="quote-side-mode-tabs" aria-label="报价侧栏功能">
            <button type="button" :class="{ active: rightPanelTab === 'quote' }" @click="rightPanelTab = 'quote'"><BarChart3 />报价</button>
            <button type="button" :class="{ active: rightPanelTab === 'files' }" @click="rightPanelTab = 'files'"><FileText />部门资料 <b>{{ activeSection.attachments.length }}</b></button>
            <button v-if="rightPanelPinned" type="button" class="collapse" aria-label="收起报价与资料侧栏" @click="rightPanelPinned = false"><XCircle /></button>
          </nav>
          <div class="quote-side-mode-content" :class="{ 'quote-side-files-content': rightPanelTab === 'files' }">
            <InternalQuoteActivityPanel v-if="summaryVisible" :key="editorResetKey" ref="pricingPanel" v-show="rightPanelTab === 'quote'" :quote="quote" read-only :can-edit-fx="canEditFx" :can-edit-markup="canEditMarkup" :markup-blocked-reason="markupBlockedReason" :markup-message="markupMessage" :markup-error="markupError" :busy="quoteStore.submitting" @preview-markup="previewMainMarkup = $event" @pricing-draft="updateSidebarPricingPreview" @update-fx="updateReferenceFx" @update-markup="updateQuoteMarkup" />
            <p v-else-if="rightPanelTab === 'quote'" class="quote-page-message">当前账号仅可试算已授权的部门，无法查看整单成本和报价。</p>
            <InternalQuoteDepartmentFilesPanel v-if="rightPanelTab === 'files'" :quote-id="quote.id" :section-label="activeSection.label" :attachments="activeSection.attachments" :requested-attachment-id="requestedFileAttachmentId" @select="requestedFileAttachmentId = $event" @download="downloadDepartmentFile" />
          </div>
        </div>
      </aside>
    </div>
    <section v-if="pricingPanel?.liveTotals" class="quote-live-totals" aria-label="当前报价总价" aria-live="polite">
      <div><span>当前总价</span><strong>{{ pricingPanel.liveTotals.complete ? `HKD ${pricingPanel.liveTotals.quoteHkd.toFixed(4)}` : '待核算' }}</strong><small>{{ pricingPanel.liveTotals.status }}</small></div>
      <div v-if="pricingPanel.liveTotals.complete"><span>成本 HKD {{ pricingPanel.liveTotals.costHkd.toFixed(4) }}</span><b>USD {{ pricingPanel.liveTotals.quoteUsd.toFixed(4) }} · RMB {{ pricingPanel.liveTotals.quoteRmb.toFixed(4) }}</b></div>
      <div v-if="pricingPanel.liveTotals.complete && pricingPanel.liveTotals.target" :class="{ 'over-target': pricingPanel.liveTotals.target.difference < 0 }"><span>客人目标 {{ pricingPanel.liveTotals.target.currency }} {{ pricingPanel.liveTotals.target.targetAmount.toFixed(4) }}</span><b>{{ pricingPanel.liveTotals.target.label }}</b></div>
    </section>
    <Teleport to="body">
      <div v-if="productImagePreviewOpen && currentProductImageUrl" class="quote-product-preview-backdrop" role="presentation" @click.self="productImagePreviewOpen = false">
        <section class="quote-product-preview-dialog" role="dialog" aria-modal="true" :aria-label="`${quote.productName} 产品主图预览`">
          <header><div><strong>{{ quote.productName }}</strong><span>产品主图预览</span></div><button type="button" aria-label="关闭产品主图预览" @click="productImagePreviewOpen = false"><XCircle /></button></header>
          <img :src="currentProductImageUrl" :alt="`${quote.productName} 产品主图大图预览`">
        </section>
      </div>
    </Teleport>
    <InternalQuoteHeaderDialog
      :open="headerDialogOpen"
      :quote="quote"
      :business-owners="headerBusinessOwners"
      :customers="headerCustomers"
      :busy="headerDialogBusy"
      :external-error="headerDialogError"
      :editable="canEditHeader"
      :assistant-suggestion="headerSuggestion"
      @close="closeHeaderDialog"
      @confirm="saveHeader"
    />
    <InternalQuoteLeaveDialog :open="leavePricingOpen" @cancel="answerPricingNavigation(false)" @discard="answerPricingNavigation(true)" />
    <InternalQuoteMaterialsDialog
      :open="materialsDialogOpen"
      :product-name="quote.productName"
      :snapshot="quote.referenceSnapshot"
      :busy="materialsDialogBusy"
      :external-error="materialsDialogError"
      @close="closeMaterialsDialog"
      @save="saveReferenceMaterials"
    />
    </div>
  </div>
</template>

<style scoped>
.creation-notice { display:grid; gap:8px; border:1px solid #fcd68d; border-radius:12px; padding:14px 18px; background:#fffbeb; font-size:13px; color:#78350f; }
.creation-notice div { display:flex; align-items:center; flex-wrap:wrap; gap:8px; overflow-wrap:anywhere; }
.creation-notice button { padding:5px 10px; border:1px solid #d97706; border-radius:7px; background:white; font-weight:600; }
.creation-notice button:disabled { opacity:.6; }
.quote-verified-content { display: contents; }
.quote-live-totals{position:sticky;bottom:0;z-index:25;display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px 24px;border:1px solid #99f6e4;border-radius:12px;background:#f0fdfa;padding:12px 20px;color:#115e59;box-shadow:0 -4px 18px rgb(15 118 110/.10)}.quote-live-totals>div{display:grid;gap:3px}.quote-live-totals span,.quote-live-totals small{font-size:12px}.quote-live-totals strong{font-size:22px;font-variant-numeric:tabular-nums}.quote-live-totals b{font-size:13px}.quote-live-totals .over-target{color:#b45309}@media print{.quote-live-totals{display:none}}
.quote-refresh-status { position: fixed; top: 100px; right: 24px; z-index: 60; max-width: calc(100vw - 48px); margin: 0; border: 1px solid #99f6e4; border-radius: 9px; background: #f0fdfa; padding: 12px 16px; color: #0f766e; font-size: 13px; }
.quote-action-feedback { width: 100%; flex-basis: 100%; }
.quote-action-feedback:empty { display: none; }
@media (max-width: 1280px) { .quote-action-feedback { flex-basis: auto; } }
.quote-history-evidence{border:1px solid #99f6e4;background:#f0fdfa;border-radius:10px;padding:12px 16px;color:#0f766e;font-size:12px}.quote-history-evidence summary{cursor:pointer;font-weight:700}.quote-history-evidence p{margin:8px 0 0;overflow-wrap:anywhere}
.quote-collaboration-page{display:grid;gap:13px;padding-bottom:28px}.quote-breadcrumb{display:flex;align-items:center;gap:7px;color:#94a3b8;font-size:11px}.quote-breadcrumb a{display:inline-flex;align-items:center;gap:5px;color:#475569;font-weight:800}.quote-breadcrumb a:hover{color:#0f766e}.quote-breadcrumb svg{width:13px;height:13px}.quote-breadcrumb strong{color:#0f766e}.quote-collaboration-head{display:flex;align-items:center;justify-content:space-between;gap:20px;border:1px solid #dbe5ea;border-radius:14px;background:#fff;padding:18px;box-shadow:0 12px 28px rgb(15 23 42/.05)}.quote-head-product{display:flex;min-width:0;align-items:center;gap:16px}.quote-head-image{position:relative;display:grid;width:132px;height:98px;flex:0 0 132px;place-items:center;overflow:hidden;border:1px solid #cbd5e1;border-radius:12px;background:#f8fafc;box-shadow:0 7px 18px rgb(15 23 42/.08)}.quote-head-image-preview{position:absolute;inset:0;display:block;width:100%;height:100%;overflow:hidden;border:0;background:transparent;padding:0;cursor:zoom-in}.quote-head-image-preview img{width:100%;height:100%;object-fit:cover;transition:transform .18s ease}.quote-head-image-preview>span{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;gap:4px;background:rgb(15 23 42/.48);color:#fff;font-size:9px;font-weight:900;opacity:0;transition:opacity .18s ease}.quote-head-image-preview>span svg{width:13px}.quote-head-image-preview:hover img,.quote-head-image-preview:focus-visible img{transform:scale(1.04)}.quote-head-image-preview:hover>span,.quote-head-image-preview:focus-visible>span{opacity:1}.quote-head-image>span{display:grid;place-items:center;gap:5px;color:#94a3b8}.quote-head-image>span svg{width:24px}.quote-head-image>span b{font-size:10px}.quote-head-image label{position:absolute;right:6px;bottom:6px;z-index:2;display:grid;width:28px;height:28px;place-items:center;border:1px solid rgb(255 255 255/.82);border-radius:8px;background:rgb(15 118 110/.92);padding:0;color:#fff;box-shadow:0 4px 12px rgb(15 23 42/.2);cursor:pointer}.quote-head-image label:hover{background:#0f766e}.quote-head-image label svg{width:13px}.quote-head-image label input{position:absolute;width:1px;height:1px;opacity:0}.quote-head-image label .spinning{animation:quote-product-image-spin .8s linear infinite}.quote-head-main{min-width:0}.quote-title-row{display:flex;flex-wrap:wrap;align-items:center;gap:8px}.quote-title-row h1{margin:0;color:#0f172a;font-size:24px;font-weight:950;letter-spacing:-.035em}.quote-title-row>span,.quote-title-row>b{border-radius:999px;background:#fef3c7;padding:5px 8px;color:#b45309;font-size:11px;font-weight:900}.quote-title-row>b{background:#ccfbf1;color:#0f766e}.quote-head-main>p{margin:6px 0 0;color:#64748b;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12px}.quote-head-meta{display:flex;flex-wrap:wrap;gap:11px;margin-top:12px}.quote-head-meta span{display:flex;align-items:center;gap:5px;color:#475569;font-size:11px}.quote-head-meta svg{width:14px;color:#0d9488}.quote-head-progress{display:grid;width:min(330px,35%);gap:8px}.quote-head-progress>div:first-child{display:flex;align-items:end;justify-content:space-between}.quote-head-progress span{color:#64748b;font-size:11px}.quote-head-progress strong{color:#0f766e;font-size:18px}.quote-progress-bar{height:7px;overflow:hidden;border-radius:99px;background:#e2e8f0}.quote-progress-bar span{display:block;height:100%;border-radius:99px;background:#0d9488}.quote-head-progress a,.quote-head-progress button{display:inline-flex;align-items:center;justify-content:center;gap:6px;border:1px solid #99f6e4;border-radius:8px;background:#f0fdfa;padding:8px;color:#0f766e;font-size:11px;font-weight:900}.quote-head-progress a:hover,.quote-head-progress button:hover{background:#ccfbf1}.quote-head-progress a svg,.quote-head-progress button svg{width:14px}.quote-head-progress button:disabled{opacity:.45}.quote-readonly-banner{display:flex;align-items:center;gap:7px;margin:0;border:1px solid #99f6e4;border-radius:9px;background:#f0fdfa;padding:9px 11px;color:#0f766e;font-size:11px}.quote-readonly-banner svg{width:15px;flex:0 0 auto}
.quote-product-preview-backdrop{position:fixed;inset:0;z-index:180;display:grid;place-items:center;background:rgb(15 23 42/.76);padding:24px;backdrop-filter:blur(5px)}.quote-product-preview-dialog{display:grid;width:min(920px,92vw);max-height:90vh;overflow:hidden;border:1px solid rgb(255 255 255/.25);border-radius:16px;background:#fff;box-shadow:0 28px 80px rgb(0 0 0/.38)}.quote-product-preview-dialog header{display:flex;align-items:center;justify-content:space-between;gap:12px;border-bottom:1px solid #e2e8f0;padding:12px 15px}.quote-product-preview-dialog header>div{display:grid}.quote-product-preview-dialog header strong{color:#0f172a;font-size:14px}.quote-product-preview-dialog header span{margin-top:2px;color:#64748b;font-size:10px}.quote-product-preview-dialog header button{display:grid;width:32px;height:32px;place-items:center;border:1px solid #cbd5e1;border-radius:8px;background:#fff;color:#475569}.quote-product-preview-dialog header button svg{width:16px}.quote-product-preview-dialog>img{display:block;width:100%;max-height:calc(90vh - 58px);background:#f8fafc;object-fit:contain}
.quote-baseline-comparison{border-radius:999px;background:#ffedd5;padding:4px 8px;color:#c2410c;font-size:9px;font-style:normal;font-weight:950}.quote-baseline-comparison.same{background:#d1fae5;color:#047857}
@keyframes quote-product-image-spin{to{transform:rotate(360deg)}}
.quote-snapshot-banner{display:flex;align-items:center;gap:8px;border:1px solid #bae6fd;border-radius:10px;background:#f0f9ff;padding:9px 12px;color:#0369a1}.quote-snapshot-banner>svg{width:16px;flex:0 0 auto}.quote-snapshot-banner>span{display:flex;gap:7px;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:11px}.quote-snapshot-banner strong{font-family:'Microsoft YaHei','PingFang SC',sans-serif}.quote-snapshot-banner em{margin-left:auto;color:#0284c7;font-size:11px;font-style:normal}.quote-snapshot-banner button{border:1px solid #7dd3fc;border-radius:7px;background:#fff;padding:6px 9px;color:#0369a1;font-size:11px;font-weight:900}.quote-sync-panel{display:grid;grid-template-columns:minmax(200px,1fr) minmax(260px,2fr) auto auto;align-items:center;gap:9px;border:1px solid #bae6fd;border-radius:10px;background:#f0f9ff;padding:10px 12px}.quote-sync-panel>div{display:grid}.quote-sync-panel strong{color:#075985;font-size:12px}.quote-sync-panel span{margin-top:2px;color:#0369a1;font-size:11px}.quote-sync-panel textarea{border:1px solid #7dd3fc;border-radius:7px;padding:7px 9px;font-size:13px;resize:none}.quote-sync-panel button{height:32px;border-radius:7px;padding:0 10px;font-size:11px;font-weight:900}.quote-sync-panel .secondary{border:1px solid #7dd3fc;background:#fff;color:#0369a1}.quote-sync-panel .primary{border:1px solid #0369a1;background:#0369a1;color:#fff}.quote-page-message{margin:0;border-radius:8px;padding:8px 11px;font-size:11px}.quote-page-message.success{border:1px solid #a7f3d0;background:#ecfdf5;color:#047857}.quote-page-message.error{border:1px solid #fecaca;background:#fef2f2;color:#b91c1c}.quote-page-message.conflict{display:flex;align-items:center;justify-content:space-between;gap:10px;border:1px solid #fdba74;background:#fff7ed;color:#9a3412}.quote-page-message.conflict button{border:1px solid #fb923c;border-radius:7px;background:#fff;padding:6px 9px;color:#9a3412;font-size:11px;font-weight:900}.quote-collaboration-grid{display:grid;grid-template-columns:190px minmax(0,1fr) clamp(290px,18vw,320px);align-items:start;gap:11px}.quote-collaboration-grid.focus-entry-mode{grid-template-columns:minmax(0,1fr)}.quote-collaboration-grid.focus-entry-mode>:first-child,.quote-collaboration-grid.focus-entry-mode>:last-child{display:none}
.quote-navigation-stack{display:grid;gap:10px;min-width:0}
.quote-whole-review-panel{display:grid;grid-template-columns:48px minmax(0,1fr) auto;align-items:center;gap:14px;border:1px solid #99f6e4;border-radius:14px;background:linear-gradient(110deg,#f0fdfa,#ecfeff);padding:15px 17px;box-shadow:0 10px 24px rgb(15 118 110/.08)}.quote-whole-review-panel.final_pending{border-color:#fcd34d;background:linear-gradient(110deg,#fffbeb,#fff)}.quote-whole-review-panel.rejected{border-color:#fca5a5;background:linear-gradient(110deg,#fef2f2,#fff)}.quote-whole-review-panel.released,.quote-whole-review-panel.exported{border-color:#6ee7b7;background:linear-gradient(110deg,#ecfdf5,#fff)}.quote-whole-review-icon{display:grid;width:46px;height:46px;place-items:center;border-radius:13px;background:#0f766e;color:#fff}.quote-whole-review-panel.final_pending .quote-whole-review-icon{background:#d97706}.quote-whole-review-panel.rejected .quote-whole-review-icon{background:#dc2626}.quote-whole-review-panel.released .quote-whole-review-icon,.quote-whole-review-panel.exported .quote-whole-review-icon{background:#059669}.quote-whole-review-icon svg{width:23px}.quote-whole-review-copy{display:grid}.quote-whole-review-copy>span{color:#0f766e;font-size:10px;font-weight:950;letter-spacing:.08em}.quote-whole-review-copy h2{margin:2px 0 0;color:#0f172a;font-size:18px}.quote-whole-review-copy p{margin:5px 0 0;color:#64748b;font-size:11px;line-height:1.55}.quote-whole-review-copy>div{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}.quote-whole-review-copy b{border-radius:999px;background:rgb(255 255 255/.8);padding:4px 7px;color:#475569;font-size:10px}.quote-whole-review-actions{display:flex;flex-wrap:wrap;justify-content:flex-end;gap:7px;max-width:340px}.quote-whole-review-actions button,.quote-whole-review-actions a{display:inline-flex;min-height:36px;align-items:center;justify-content:center;gap:6px;border:1px solid #0f766e;border-radius:9px;background:#fff;padding:0 12px;color:#0f766e;font-size:11px;font-weight:950}.quote-whole-review-actions button.primary{background:#0f766e;color:#fff}.quote-whole-review-actions button.reject{border-color:#fca5a5;color:#dc2626}.quote-whole-review-actions button:disabled{cursor:not-allowed;border-color:#cbd5e1;background:#e2e8f0;color:#94a3b8}.quote-whole-review-actions svg{width:15px}.quote-whole-review-actions>span{color:#92400e;font-size:11px;font-weight:900}.quote-whole-reject-panel{display:grid;grid-template-columns:minmax(220px,1fr) minmax(300px,2fr) auto auto;align-items:center;gap:9px;border:1px solid #fecaca;border-radius:11px;background:#fef2f2;padding:11px 13px}.quote-whole-reject-panel>div{display:grid}.quote-whole-reject-panel strong{color:#991b1b;font-size:12px}.quote-whole-reject-panel span{margin-top:3px;color:#b91c1c;font-size:10px}.quote-whole-reject-panel textarea{border:1px solid #fca5a5;border-radius:7px;padding:7px 9px;font-size:13px;resize:none}.quote-whole-reject-panel button{height:33px;border:1px solid #fca5a5;border-radius:7px;background:#fff;padding:0 10px;color:#991b1b;font-size:11px;font-weight:900}.quote-whole-reject-panel button.primary{border-color:#b91c1c;background:#b91c1c;color:#fff}.quote-continuous-sections{display:grid;min-width:0;gap:16px}.quote-continuous-section{min-width:0;scroll-margin-top:92px}.quote-continuous-section :deep(.quote-section-editor){box-shadow:0 10px 24px rgb(15 23 42/.05)}.quote-whole-product-actions{display:flex;min-width:0;align-items:center;justify-content:space-between;gap:16px;border:1px solid #5eead4;border-radius:13px;background:linear-gradient(110deg,#f0fdfa,#fff);padding:14px 15px;box-shadow:0 10px 24px rgb(15 118 110/.08)}.quote-whole-product-actions-copy{display:grid;min-width:190px}.quote-whole-product-actions-copy strong{color:#134e4a;font-size:14px}.quote-whole-product-actions-copy span{margin-top:3px;color:#47716d;font-size:11px}.quote-whole-product-actions-copy small{margin-top:6px;color:#94a3b8;font-size:10px}.quote-whole-product-actions-controls{display:flex;min-width:0;align-items:center;justify-content:flex-end;gap:8px}.quote-whole-product-save{display:inline-flex;height:36px;flex:0 0 auto;align-items:center;justify-content:center;gap:5px;border:1px solid #0f766e;border-radius:8px;background:#0f766e;padding:0 12px;color:#fff;font-size:11px;font-weight:950}.quote-whole-product-save svg{width:14px}.quote-whole-product-save:disabled{cursor:wait;opacity:.5}
.quote-component-product-level{display:flex;align-items:center;justify-content:space-between;gap:14px;border:1px solid #cbd5e1;border-radius:12px;background:#fff;padding:11px 13px;box-shadow:0 8px 20px rgb(15 23 42/.045)}.quote-component-product-level>div:first-child{display:grid;gap:3px}.quote-component-product-level strong{color:#334155;font-size:12px}.quote-component-product-level span{color:#64748b;font-size:10px}
.quote-participation-panel{display:grid;grid-template-columns:minmax(240px,1.2fr) minmax(320px,2fr) auto;align-items:center;gap:14px;border:1px solid #99f6e4;border-radius:12px;background:#f0fdfa;padding:13px 14px;box-shadow:0 10px 22px rgb(15 118 110/.07)}.quote-participation-copy{display:flex;align-items:flex-start;gap:9px}.quote-participation-copy>svg{width:19px;flex:0 0 auto;color:#0f766e}.quote-participation-copy span{display:grid}.quote-participation-copy strong{color:#134e4a;font-size:13px}.quote-participation-copy small{margin-top:3px;color:#47716d;font-size:11px;line-height:1.45}.quote-participation-options{display:flex;flex-wrap:wrap;gap:7px}.quote-participation-options label{position:relative;display:inline-flex;align-items:center;gap:5px;border:1px solid #bae6df;border-radius:999px;background:#fff;padding:7px 10px;color:#475569;font-size:12px;font-weight:900;cursor:pointer;transition:border-color .18s ease,background-color .18s ease,color .18s ease,transform .18s ease}.quote-participation-options label:hover{border-color:#2dd4bf;transform:translateY(-1px)}.quote-participation-options label.active{border-color:#0d9488;background:#ccfbf1;color:#0f766e}.quote-participation-options input{position:absolute;opacity:0}.quote-participation-options svg{width:14px;height:14px;color:#cbd5e1}.quote-participation-options label.active svg{color:#0f766e}.quote-participation-options label>span{display:grid;line-height:1.1}.quote-participation-options label>span small{margin-top:2px;color:#94a3b8;font-size:9px;font-weight:800}.quote-participation-options label.active>span small{color:#0f766e}.quote-participation-actions{display:flex;gap:7px}.quote-participation-actions button{height:34px;border-radius:8px;padding:0 11px;font-size:12px;font-weight:900}.quote-participation-actions .secondary{border:1px solid #99f6e4;background:#fff;color:#0f766e}.quote-participation-actions .primary{border:1px solid #0f766e;background:#0f766e;color:#fff}.quote-participation-actions .primary:disabled{opacity:.45}.quote-participation-confirm{grid-column:1/-1;display:grid;grid-template-columns:auto minmax(0,1fr) auto auto;align-items:center;gap:9px;border:1px solid #fca5a5;border-radius:9px;background:#fff7ed;padding:9px 10px;color:#991b1b}.quote-participation-confirm>svg{width:18px}.quote-participation-confirm>span{display:grid}.quote-participation-confirm strong{font-size:12px}.quote-participation-confirm small{margin-top:2px;color:#b45309;font-size:10px;line-height:1.4}.quote-participation-confirm button{height:32px;border-radius:7px;padding:0 10px;font-size:11px;font-weight:900}.quote-participation-confirm .secondary{border:1px solid #fdba74;background:#fff;color:#9a3412}.quote-participation-confirm .danger{border:1px solid #b91c1c;background:#b91c1c;color:#fff}.quote-participation-confirm button:disabled{opacity:.45}
@media(max-width:1280px){.quote-collaboration-grid{grid-template-columns:190px minmax(0,1fr)}.quote-collaboration-grid>*:last-child{grid-column:1/-1}.quote-participation-panel{grid-template-columns:1fr 1.6fr}.quote-participation-actions{grid-column:1/-1;justify-content:flex-end}.quote-whole-review-panel{grid-template-columns:48px minmax(0,1fr)}.quote-whole-review-actions{grid-column:1/-1;max-width:none;justify-content:flex-end}.quote-whole-product-actions{align-items:stretch;flex-direction:column}.quote-whole-product-actions-controls{justify-content:flex-start}}@media(max-width:980px){.quote-collaboration-grid{grid-template-columns:1fr}.quote-collaboration-grid>*:last-child{grid-column:auto}.quote-collaboration-head{align-items:stretch;flex-direction:column}.quote-head-progress{width:100%}.quote-snapshot-banner{align-items:flex-start;flex-wrap:wrap}.quote-sync-panel,.quote-participation-panel,.quote-whole-reject-panel{grid-template-columns:1fr}.quote-snapshot-banner em{width:100%;margin-left:24px}.quote-participation-actions{grid-column:auto}.quote-whole-review-actions{justify-content:flex-start}.quote-whole-product-actions-controls{align-items:stretch;flex-direction:column}.quote-whole-product-save{width:100%}}@media(max-width:600px){.quote-whole-review-panel{grid-template-columns:1fr}.quote-whole-review-icon{width:40px;height:40px}.quote-whole-review-actions>*{width:100%}}

/* The quote sheet is always full width; auxiliary panels live on the viewport edges. */
.quote-collaboration-grid{grid-template-columns:minmax(0,1fr);min-width:0;gap:0}
.quote-edge-panel{position:fixed;top:72px;bottom:18px;z-index:90;display:flex;pointer-events:none;transition:transform .22s ease}
.quote-edge-panel-left{left:0;width:min(230px,calc(100vw - 24px));transform:translateX(-100%)}
.quote-edge-panel-right{right:0;max-width:calc(100vw - 24px);transform:translateX(100%)}
.quote-edge-panel-left:hover,.quote-edge-panel-left:focus-within,.quote-edge-panel.open,.quote-edge-panel.resizing{transform:translateX(0)}
.quote-edge-panel-body{width:100%;height:100%;overflow:auto;border:1px solid #cbd5e1;background:rgb(248 250 252/.98);padding:8px;pointer-events:none;box-shadow:0 18px 42px rgb(15 23 42/.2);backdrop-filter:blur(12px)}
.quote-edge-panel-left:hover .quote-edge-panel-body,.quote-edge-panel-left:focus-within .quote-edge-panel-body,.quote-edge-panel-right.open .quote-edge-panel-body,.quote-edge-panel-right.resizing .quote-edge-panel-body{pointer-events:auto}
.quote-edge-panel-left .quote-edge-panel-body{overflow:visible;border-radius:0 14px 14px 0}
.quote-edge-panel-right .quote-edge-panel-body{border-radius:14px 0 0 14px}
.quote-edge-panel-right .quote-edge-panel-body{display:grid;min-width:0;min-height:0;overflow:hidden;grid-template-rows:auto minmax(0,1fr)}
.quote-edge-resizer{position:absolute;z-index:4;top:0;bottom:0;left:-5px;width:10px;border:0;background:transparent;pointer-events:auto;cursor:ew-resize}.quote-edge-resizer:hover,.quote-edge-panel.resizing .quote-edge-resizer{background:rgb(20 184 166/.28)}
.quote-side-mode-tabs{display:flex;align-items:center;gap:5px;border-bottom:1px solid #dbe5ea;background:#fff;padding:5px}.quote-side-mode-tabs button{display:inline-flex;height:31px;align-items:center;justify-content:center;gap:5px;border:1px solid transparent;border-radius:7px;background:#fff;padding:0 8px;color:#64748b;font-size:10px;font-weight:900}.quote-side-mode-tabs button svg{width:13px}.quote-side-mode-tabs button b{display:grid;min-width:18px;height:18px;place-items:center;border-radius:999px;background:#e2e8f0;color:#475569;font-size:9px}.quote-side-mode-tabs button.active{border-color:#99f6e4;background:#f0fdfa;color:#0f766e}.quote-side-mode-tabs button.active b{background:#0f766e;color:#fff}.quote-side-mode-tabs button.collapse{width:31px;margin-left:auto;padding:0}.quote-side-mode-content{min-width:0;min-height:0;overflow:auto;overscroll-behavior:contain}.quote-side-files-content{overflow:hidden}
.quote-edge-handle{position:absolute;top:24%;z-index:2;display:grid;width:20px;min-height:108px;place-items:center;gap:5px;border:1px solid #5eead4;background:rgb(15 118 110/.96);padding:8px 2px;color:#fff;pointer-events:auto;box-shadow:0 8px 20px rgb(15 23 42/.22);cursor:pointer}
.quote-edge-panel-left .quote-edge-handle{right:-20px;border-left:0;border-radius:0 9px 9px 0}
.quote-edge-panel-right .quote-edge-handle{left:-20px;border-right:0;border-radius:9px 0 0 9px}
.quote-edge-panel-right .quote-edge-handle svg{transform:rotate(180deg)}
.quote-edge-handle svg{width:13px;height:13px}
.quote-edge-handle span{font-size:9px;font-weight:950;letter-spacing:.08em;line-height:1.15;writing-mode:vertical-rl}
.quote-edge-handle:focus-visible{outline:3px solid rgb(45 212 191/.3);outline-offset:2px}
.quote-edge-panel :deep(.quote-section-rail),.quote-edge-panel :deep(.quote-activity-panel){position:static;top:auto;max-height:none;box-shadow:none}
.quote-edge-panel-left :deep(.quote-section-rail){overflow:visible}
.quote-edge-panel-left :deep(.quote-section-rail>header),.quote-edge-panel-left :deep(.quote-section-rail>footer){display:flex}
.quote-edge-panel-left :deep(.quote-section-rail nav){display:grid;min-width:0}
.quote-edge-panel-left :deep(.quote-section-rail nav button){min-width:0}
.quote-edge-panel-right :deep(.quote-activity-body){max-height:calc(100vh - 142px)}
.quote-collaboration-grid :deep(.payload-table-scroll),.quote-collaboration-grid :deep(.snapshot-table-scroll){overflow:visible}
.quote-collaboration-grid :deep(.payload-table-scroll table),.quote-collaboration-grid :deep(.snapshot-table-scroll table),.quote-collaboration-grid :deep(.calculation-snapshot table){width:100%;min-width:0!important;table-layout:fixed}
.quote-collaboration-grid :deep(.payload-table-scroll th),.quote-collaboration-grid :deep(.payload-table-scroll td),.quote-collaboration-grid :deep(.snapshot-table-scroll th),.quote-collaboration-grid :deep(.snapshot-table-scroll td){width:auto!important;min-width:0!important;padding:5px 4px;white-space:normal;overflow-wrap:anywhere}
.quote-collaboration-grid :deep(.payload-table-scroll input),.quote-collaboration-grid :deep(.payload-table-scroll select),.quote-collaboration-grid :deep(.payload-table-scroll textarea){min-width:0;padding-inline:5px;font-size:11px}
.quote-collaboration-grid :deep(.payload-table-scroll textarea){min-height:44px}
.quote-collaboration-grid :deep(.snapshot-cell){font-size:10px;white-space:normal}
.quote-collaboration-grid :deep(.row-number){width:28px!important}
.quote-collaboration-grid :deep(.icon){width:26px;min-height:28px;padding:0}
.quote-whole-product-actions{flex-wrap:wrap;scroll-margin-top:82px}
.quote-whole-product-actions-controls{flex:1;flex-wrap:wrap}
.quote-whole-product-actions .quote-whole-review-actions{max-width:none}
@media(max-width:900px){.quote-component-product-level{align-items:stretch;flex-direction:column}}
.quote-whole-product-workflow{align-items:center}
.quote-whole-product-reject{width:100%;flex:1 0 100%;box-sizing:border-box}
#quote-page-overview{scroll-margin-top:82px}
@media(max-width:600px){.quote-edge-panel{top:64px;bottom:10px}.quote-edge-panel-left{width:min(260px,calc(100vw - 20px))}.quote-edge-panel-right{width:min(340px,calc(100vw - 20px))}}
</style>
<style scoped>
.quote-assistant-prefill{margin:16px 0;padding:14px 16px;border:1px solid #b9d9cf;border-radius:12px;background:#f1f8f5;color:#254e43;font-size:13px;line-height:1.7}.quote-assistant-prefill p{margin:0 0 8px}.quote-assistant-prefill button{min-height:44px;margin:4px 8px 0 0;padding:8px 12px;border:1px solid #b9d9cf;border-radius:8px;background:white;color:#145c4b}.quote-assistant-prefill button:disabled{opacity:.5}
</style>
