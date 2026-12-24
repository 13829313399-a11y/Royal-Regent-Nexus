<script setup lang="ts">
import InternalQuoteTargetInput from './InternalQuoteTargetInput.vue'
import { parseTargetPrice, quoteRegionLabel } from '@/features/internal-quote/priceInputs'
import { Building2, CheckCircle2, Copy, Eye, FileImage, FilePlus2, FileText, Plus, Snowflake, Trash2, X } from '@lucide/vue'
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { internalQuoteSectionDefinitions } from '@/data/internalQuoteDeskConfig'
import InternalQuoteHistoryPicker from './InternalQuoteHistoryPicker.vue'
import { internalQuoteApi, type ApiInternalQuote, type ApiInternalQuoteAlternative, type ApiInternalQuoteHistoryProduct } from '@/api/internalQuote'
import type {
  InternalQuote,
  InternalQuoteBusinessOwner,
  InternalQuoteCreatePayload,
  InternalQuoteCreateProduct,
  InternalQuoteSectionCode,
} from '@/types/internalQuoteDesk'

const mandatorySectionCodes: InternalQuoteSectionCode[] = ['sales', 'assembly']
const defaultSectionCodes: InternalQuoteSectionCode[] = ['sales', 'engineering', 'assembly']
const mandatorySectionDefinitions = internalQuoteSectionDefinitions.filter((item) => mandatorySectionCodes.includes(item.code))
const optionalSectionDefinitions = internalQuoteSectionDefinitions.filter((item) => !mandatorySectionCodes.includes(item.code))

function normalizeParticipation(values: InternalQuoteSectionCode[]) {
  const selected = new Set([...mandatorySectionCodes, ...values])
  return internalQuoteSectionDefinitions.map((item) => item.code).filter((code) => selected.has(code))
}

const props = withDefaults(defineProps<{
  open: boolean
  mode: 'create' | 'clone'
  sourceQuote?: InternalQuote
  businessOwners: InternalQuoteBusinessOwner[]
  customers?: string[]
  busy?: boolean
  externalError?: string
  factoryId?: string
  factoryName?: string
  allowedInitiatorDepartments?: Array<'sales-business' | 'engineering'>
}>(), {
  factoryId: 'huaxing',
  factoryName: '华兴',
  customers: () => [],
  allowedInitiatorDepartments: () => ['sales-business', 'engineering'],
})

const emit = defineEmits<{
  close: []
  confirm: [payload: InternalQuoteCreatePayload]
}>()

const errorMessage = ref('')
const cloneLoading = ref(false)
const cloneReady = ref(false)
const uniformCloneTarget = ref(false)
const cloneOptions = ref<ApiInternalQuoteAlternative[][]>([])
let cloneGeneration = 0
const failedVersions = reactive(new Set<number>())
type EditableField = 'productName' | 'quantity' | 'targetCustomerPrice'
const editedFields = new WeakMap<InternalQuoteCreateProduct, Set<EditableField>>()
function edited(product: InternalQuoteCreateProduct, field: EditableField) {
  if (!editedFields.has(product)) editedFields.set(product, new Set())
  editedFields.get(product)!.add(field)
}
function cloneProduct(source: ApiInternalQuote, version: string): InternalQuoteCreateProduct {
  const components = source.sections.find(section => section.department === 'sales')?.payload.pricing_components
  return { productName: source.product_name, quantity: source.qty, regionCode: source.region_code as InternalQuoteCreateProduct['regionCode'],
    targetCustomerPrice: source.target_customer_price?.trim() || '无',
    cloneSourceQuoteId: source.id, cloneSourceRevision: source.header_revision, cloneSourceVersion: version,
    pricingComponents: Array.isArray(components) ? components.map(part => String((part as { name: string }).name)) : undefined,
    imageFile: null, documentFiles: [] }
}
async function loadCloneProducts(sourceId: string, generation: number) {
  cloneLoading.value = true; cloneReady.value = false; cloneOptions.value = []
  try {
    const products = await internalQuoteApi.listBatchProducts(sourceId)
    const result = await Promise.all(products.map(async product => {
      const [source, family] = await Promise.all([internalQuoteApi.get(product.quote_id), internalQuoteApi.listAlternatives(product.quote_id)])
      return { product: cloneProduct(source, `${product.scenario_name} · ${product.version_label}`), options: family.items }
    }))
    if (generation !== cloneGeneration || !props.open) return
    if (!result.length) throw new Error('原报价产品清单为空，请重新打开复制窗口。')
    form.products = result.map(row => row.product)
    form.quoteType = products[0]!.quote_type as QuoteCreateForm['quoteType']
    cloneOptions.value = result.map(row => row.options)
    products.forEach((product, index) => {
      if (product.working_version_warning) failedVersions.add(index)
    })
    cloneReady.value = failedVersions.size === 0
    if (!cloneReady.value) errorMessage.value = products.filter(p => p.working_version_warning)
      .map(p => p.product_name + ' · ' + p.working_version_warning).join('；')
  } catch (cause) { if (generation === cloneGeneration) errorMessage.value = cause instanceof Error ? cause.message : '读取整单产品失败，请重新打开复制窗口。' }
  finally { if (generation === cloneGeneration) cloneLoading.value = false }
}
async function selectCloneVersion(index: number, event: Event) {
  const product = form.products[index]!
  const id = (event.target as HTMLSelectElement).value
  const generation = cloneGeneration
  cloneLoading.value = true; cloneReady.value = false; errorMessage.value = ''
  try {
    const source = await internalQuoteApi.get(id)
    if (generation !== cloneGeneration || product !== form.products[index]) return
    if (source.customer && source.customer !== form.customer) throw new Error('该版本的客户不一致，请先核对系列客户。')
    const option = cloneOptions.value[index]?.find(row => row.quote_id === id)
    const replacement = cloneProduct(source, `${option?.scenario_name ?? '原方案'} · ${source.version_label}`)
    // Only source-owned fields follow the selected version. Keep the same
    // object so hand-edited fields survive consecutive version changes.
    const edits = editedFields.get(product)
    if (edits?.has('productName')) replacement.productName = product.productName
    if (edits?.has('quantity')) replacement.quantity = product.quantity
    if (edits?.has('targetCustomerPrice')) replacement.targetCustomerPrice = product.targetCustomerPrice
    Object.assign(product, replacement)
    failedVersions.delete(index)
    cloneReady.value = failedVersions.size === 0
    if (!cloneReady.value) errorMessage.value = '仍有来源版本未读取成功，请重新选择。'
  } catch (cause) {
    if (generation === cloneGeneration) {
      failedVersions.add(index)
      errorMessage.value = cause instanceof Error ? cause.message : '读取来源版本失败，请重新选择。'
    }
  }
  finally { if (generation === cloneGeneration) cloneLoading.value = false }
}

const historyTarget = ref<{ kind: 'product' | 'component'; productIndex?: number; componentIndex?: number } | null>(null)
const documentPreview = ref<{ file: File; url: string; kind: 'image' | 'pdf' | 'file' } | null>(null)
type QuoteCreateForm = InternalQuoteCreatePayload & {
  quoteType: 'single' | 'series' | 'multi_region'
  products: InternalQuoteCreateProduct[]
}

const typeDrafts = new Map<string, InternalQuoteCreateProduct[]>()
const removedComponents = reactive(new Map<InternalQuoteCreateProduct, {
  at: number; names: string[]; images: Array<File | null>; sources: NonNullable<InternalQuoteCreateProduct['componentSources']>
}>())
const form = reactive<QuoteCreateForm>({
  quoteNo: '',
  productName: '',
  customer: '',
  versionLabel: 'V1.0',
  initiatorDepartment: 'sales-business',
  businessOwnerId: '',
  businessOwner: '',
  targetCustomerPrice: '无',
  quantity: 10000,
  targetDate: '',
  remark: '',
  participatingSections: [...defaultSectionCodes],
  quoteType: 'single',
  products: [{ productName: '', quantity: 10000, regionCode: 'mainland', imageFile: null, documentFiles: [] }],
})
const perProductParticipation = computed(() => props.mode === 'create' && form.quoteType !== 'single')
const removedProducts = reactive(new Map<string, {
  product: InternalQuoteCreateProduct; index: number; sections: InternalQuoteSectionCode[]
  promoted?: InternalQuoteCreateProduct; followed: boolean; promotedSections: InternalQuoteSectionCode[]
}>())
const lastRemoval = computed(() => form.quoteType === 'series' ? removedProducts.get(form.customer) : undefined)
const rowKeys = new WeakMap<InternalQuoteCreateProduct, number>()
let rowSequence = 0
function rowKey(row: InternalQuoteCreateProduct) {
  if (!rowKeys.has(row)) rowKeys.set(row, ++rowSequence)
  return rowKeys.get(row)!
}

// A paired region follows each field independently until its own first edit.
watch(() => {
  const first = form.products[0]
  if (props.mode !== 'create' || form.quoteType !== 'multi_region' || !first) return
  return { first, name: first.productName, qty: first.quantity, target: first.targetCustomerPrice,
    parts: first.pricingComponents?.slice() }
}, (next, old) => {
  const second = form.products[1]
  if (!next || !old || !second || old.first !== next.first) return
  const changes = editedFields.get(second)
  if (!changes?.has('productName') && second.productName === old.name) second.productName = next.name
  if (!changes?.has('quantity') && second.quantity === old.qty) second.quantity = next.qty
  if (!changes?.has('targetCustomerPrice') && second.targetCustomerPrice === old.target) second.targetCustomerPrice = next.target
  if (next.parts && !second.historySource && !second.componentSources?.some(Boolean)
      && !second.componentImageFiles?.some(Boolean) && !removedComponents.has(second)
      && JSON.stringify(second.pricingComponents) === JSON.stringify(old.parts)) {
    second.pricingComponents = next.parts.slice()
  }
})
const departmentProductIndex = ref(0)
function historySections(product: InternalQuoteCreateProduct) {
  return new Set([product.historySource, ...(product.componentSources ?? [])].flatMap(ref => ref?.sourceSections ?? []))
}
function sectionsForProduct(index: number): InternalQuoteSectionCode[] {
  const product = form.products[index]
  if (perProductParticipation.value && product) {
    const base = index === 0 ? form.participatingSections : product.participatingSections ?? sectionsForProduct(0)
    const required = [...historySections(product)].filter(code => !product.excludedHistorySections?.includes(code))
    return normalizeParticipation([...base, ...required])
  }
  return normalizeParticipation([...form.participatingSections, ...form.products.flatMap(p => [...historySections(p)])])
}
const editingSections = computed({
  get: () => sectionsForProduct(departmentProductIndex.value),
  set: (sections: InternalQuoteSectionCode[]) => {
    const product = form.products[departmentProductIndex.value]
    if (perProductParticipation.value && product) {
      product.excludedHistorySections = [...historySections(product)].filter(code => !sections.includes(code))
    }
    if (perProductParticipation.value && departmentProductIndex.value > 0) {
      form.products[departmentProductIndex.value]!.participatingSections = normalizeParticipation(sections)
    } else {
      form.participatingSections = normalizeParticipation(sections)
    }
  },
})
function documentDepartments(index: number) {
  return internalQuoteSectionDefinitions.filter(section => sectionsForProduct(index).includes(section.code))
}

const title = computed(() => props.mode === 'clone' ? '复制内部报价' : '新建内部报价')
const customerOptions = computed(() => Array.from(new Set([
  ...(props.sourceQuote?.customer ? [props.sourceQuote.customer] : []),
  ...props.customers,
])))
const isJustPlay = computed(() => (
  String(props.factoryId).trim().toLowerCase().replace(/[\s_-]+/g, '') === 'huakangb'
  && String(form.customer).trim().toLowerCase().replace(/[\s_-]+/g, '') === 'justplay'
))

const blankCloneCount = computed(() => props.mode === 'clone' && cloneReady.value
  ? form.products.filter(product => !product.cloneSourceQuoteId).length : 0)
const duplicateBlankNames = computed(() => {
  if (!blankCloneCount.value) return []
  const names = form.products.map(product => product.productName.trim().toLowerCase())
  return form.products.flatMap((product, index) => !product.cloneSourceQuoteId && names[index]
    && names.some((name, other) => other !== index && name === names[index])
    ? ['第 ' + (index + 1) + ' 款“' + product.productName.trim() + '”'] : [])
})
const confirmedBlank = ref(false)
watch([() => props.open, () => JSON.stringify(duplicateBlankNames.value)], () => { confirmedBlank.value = false })

function initializeProductComponents() {
  for (const product of form.products) {
    if (!isJustPlay.value) product.componentImageFiles = undefined
    product.pricingComponents = isJustPlay.value
      ? [...(product.pricingComponents?.length ? product.pricingComponents : form.products[0]?.pricingComponents ?? ['主体', '配件1'])]
      : undefined
  }
}

type CustomerDraft = Pick<QuoteCreateForm, 'products' | 'quoteType' | 'participatingSections' | 'targetCustomerPrice' | 'remark'> & {
  types: typeof typeDrafts
  removed: typeof removedComponents
  departmentIndex: number
}
const customerDrafts = new Map<string, CustomerDraft>()
const customerHint = ref('')

function changeCustomer(event: Event) {
  const select = event.target as HTMLSelectElement
  const next = select.value
  if (next === form.customer || props.mode !== 'create') return
  const saved = customerDrafts.get(next)
  const hasDetails = typeDrafts.size || removedComponents.size || form.remark || form.targetCustomerPrice !== '无'
    || form.products.some(p => p.historySource || p.componentSources?.some(Boolean) || p.imageFile
      || p.documentFiles?.length || p.componentImageFiles?.some(Boolean) || p.targetCustomerPrice
      || (p.pricingComponents && (p.pricingComponents.length !== 2
        || p.pricingComponents[0] !== '主体' || p.pricingComponents[1] !== '配件1')))
  if ((saved || hasDetails) && !window.confirm(
    '当前客户的草稿仅暂存在本次窗口，切回可恢复，关闭后清除。历史引用、分项、图片、附件、目标价和备注不会带到其他客户。'
    + (saved ? '确认恢复“' + next + '”的草稿？' : '确认切换客户？'),
  )) {
    select.value = form.customer
    return
  }
  customerDrafts.set(form.customer, {
    products: form.products, quoteType: form.quoteType, participatingSections: form.participatingSections,
    targetCustomerPrice: form.targetCustomerPrice, remark: form.remark, departmentIndex: departmentProductIndex.value,
    types: new Map(typeDrafts), removed: new Map(removedComponents),
  })
  customerDrafts.delete(next)
  typeDrafts.clear()
  removedComponents.clear()
  historyTarget.value = null
  closeDocumentPreview()
  errorMessage.value = ''
  form.customer = next
  if (saved) {
    const { types, removed, departmentIndex, ...draft } = saved
    Object.assign(form, draft)
    departmentProductIndex.value = departmentIndex
    types.forEach((products, type) => typeDrafts.set(type, products))
    removed.forEach((undo, product) => removedComponents.set(product, undo))
    customerHint.value = '已恢复该客户在本窗口的草稿。'
  } else {
    form.products = form.products.map(p => ({
      productName: p.productName, quantity: p.quantity, regionCode: p.regionCode,
      participatingSections: p.participatingSections?.slice(), imageFile: null, documentFiles: [],
    }))
    form.participatingSections = [...form.participatingSections]
    form.targetCustomerPrice = '无'
    form.remark = ''
    departmentProductIndex.value = 0
    initializeProductComponents()
    customerHint.value = hasDetails ? '原客户草稿已暂存，本窗口内切回可恢复。' : ''
  }
}

watch(() => [props.open, props.mode, props.sourceQuote?.id, props.factoryId] as const, ([open]) => {
  customerDrafts.clear()
  removedProducts.clear()
  failedVersions.clear()
  customerHint.value = ''
  const generation = ++cloneGeneration
  typeDrafts.clear()
  removedComponents.clear()
  cloneLoading.value = false; cloneReady.value = false; uniformCloneTarget.value = false
  closeDocumentPreview()
  historyTarget.value = null
  if (!open) {
    form.products = []
    return
  }
  departmentProductIndex.value = 0
  errorMessage.value = ''
  if (props.mode === 'clone' && props.sourceQuote) {
    const selectedOwner = props.businessOwners.find((item) => item.id === props.sourceQuote?.businessOwnerId)
      ?? props.businessOwners[0]
    Object.assign(form, {
      quoteNo: `${props.sourceQuote.quoteNo}-COPY`,
      productName: props.sourceQuote.productName,
      customer: props.sourceQuote.customer,
      versionLabel: 'V1.0',
      initiatorDepartment: props.sourceQuote.initiatorDepartment,
      businessOwnerId: selectedOwner?.id ?? '',
      businessOwner: selectedOwner?.displayName ?? '',
      targetCustomerPrice: props.sourceQuote.targetCustomerPrice,
      quantity: props.sourceQuote.quantity,
      targetDate: props.sourceQuote.targetDate,
      remark: `复制自 ${props.sourceQuote.quoteNo} ${props.sourceQuote.versionLabel}`,
      participatingSections: normalizeParticipation(
        props.sourceQuote.sections.filter((section) => section.isRequired).map((section) => section.code),
      ),
      quoteType: 'single',
      products: [{
        productName: props.sourceQuote.productName,
        quantity: props.sourceQuote.quantity,
        regionCode: props.sourceQuote.regionCode,
        imageFile: null,
        documentFiles: [],
      }],
    })
    void loadCloneProducts(props.sourceQuote.id, generation)
    return
  }
  Object.assign(form, {
    quoteNo: '',
    productName: '',
    customer: props.customers[0] ?? '',
    versionLabel: 'V1.0',
    initiatorDepartment: props.allowedInitiatorDepartments[0] ?? 'sales-business',
    businessOwnerId: props.businessOwners[0]?.id ?? '',
    businessOwner: props.businessOwners[0]?.displayName ?? '',
    targetCustomerPrice: '无',
    quantity: 10000,
    targetDate: '',
    remark: '',
    participatingSections: [...defaultSectionCodes],
    quoteType: 'single',
    products: [{ productName: '', quantity: 10000, regionCode: 'mainland', imageFile: null, documentFiles: [] }],
  })
  initializeProductComponents()
}, { immediate: true })

// Options can arrive after opening. Filling an empty selection must not reset an edited draft.
watch(() => props.customers[0], first => {
  if (props.open && props.mode === 'create' && !form.customer && first) {
    form.customer = first
    initializeProductComponents()
  }
})
watch(() => props.businessOwners[0], owner => {
  if (props.open && owner && !form.businessOwnerId) {
    form.businessOwnerId = owner.id
    form.businessOwner = owner.displayName
  }
})

function submit() {
  errorMessage.value = ''
  if (props.busy || (props.mode === 'clone' && (cloneLoading.value || !cloneReady.value))) return
  if (duplicateBlankNames.value.length && !confirmedBlank.value) {
    errorMessage.value = '存在同名空白款，请先确认是否需要新增。'
    return
  }
  if (props.mode === 'create' && !props.allowedInitiatorDepartments.includes(form.initiatorDepartment)) {
    errorMessage.value = '当前账号不能以所选部门发起内部报价。'
    return
  }
  if (!form.quoteNo.trim() || !form.customer.trim()) {
    errorMessage.value = '请填写报价号、产品名称和客户。'
    return
  }
  if (!form.products.length || form.products.length > 20
    || form.products.some(product => !product.productName.trim() || /^产品名—(大陆价|印尼价)$/.test(product.productName.trim()))) {
    errorMessage.value = '请填写 1 至 20 款产品的名称。'
    return
  }
  if (props.mode === 'create' && !props.customers.includes(form.customer)) {
    errorMessage.value = '请选择当前厂区客户资料中的客户。'
    return
  }
  if (!form.businessOwnerId || !form.businessOwner.trim()) {
    errorMessage.value = '业务部和工程部建单时都必须指定业务负责人。'
    return
  }
  if (!props.businessOwners.some((item) => item.id === form.businessOwnerId)) {
    errorMessage.value = '请选择当前厂区具备报价编辑权限的业务部人员。'
    return
  }
  if (form.quoteType === 'multi_region' && (!form.products.some(p => p.regionCode === 'indonesia') || !form.products.some(p => p.regionCode === 'mainland'))) {
    errorMessage.value = '多地区报价须同时包含大陆价和印尼价。'
    return
  }
  if (props.mode === 'clone' && form.products.some(p => !p.cloneSourceQuoteId && !p.regionCode)) {
    errorMessage.value = '请为新增空白产品选择大陆价或印尼价。'
    return
  }
  const targets = props.mode === 'create' ? [form.targetCustomerPrice, ...form.products.map(p => p.targetCustomerPrice)]
    : uniformCloneTarget.value ? [form.targetCustomerPrice] : form.products.map(p => p.targetCustomerPrice)
  if (targets.some(text => text !== undefined && (!text.trim() || (/^(USD|RMB|HKD) /.test(text) && !parseTargetPrice(text))))) {
    errorMessage.value = '请核对目标价金额，未提供时请选择“未提供”。'
    return
  }
  if (form.products.some((product) => !Number.isFinite(Number(product.quantity)) || Number(product.quantity) <= 0)) {
    errorMessage.value = '每款产品的出货数量都必须大于 0。'
    return
  }
  if (isJustPlay.value) {
    for (const [index, product] of form.products.entries()) {
      const componentNames = (product.pricingComponents ?? []).map((name) => name.trim())
      if (product.cloneSourceQuoteId) continue
      if (!componentNames.length || componentNames.length > 50 || componentNames.some((name) => !name || name.length > 64)) {
        errorMessage.value = `第 ${index + 1} 款必须填写主体及配件名称；最多 49 个配件，每个名称不超过 64 个字符。`
        return
      }
      if (componentNames.length !== new Set(componentNames.map((name) => name.toLocaleLowerCase())).size) {
        errorMessage.value = `第 ${index + 1} 款的 JustPlay 分项名称不能重复。`
        return
      }
      product.pricingComponents = componentNames
    }
  }
  for (const [index, product] of form.products.entries()) {
    const mode = product.historyPaperMode ?? 'source'
    if (product.historySource?.paper_options?.some(row => !row[mode])) {
      errorMessage.value = `第 ${index + 1} 款的${mode === 'source' ? '历史' : '当前'}纸材价目不完整，请更换纸价来源或补全价目。`
      return
    }
    const invalid = product.documentFiles?.find(doc => !sectionsForProduct(index).includes(doc.department))
    if (invalid) {
      errorMessage.value = `请为第 ${index + 1} 款的「${invalid.file.name}」重新选择参与部门。`
      return
    }
  }
  const exclusions = form.products.map((product, index) => perProductParticipation.value
    ? [...historySections(product)].filter(code => !sectionsForProduct(index).includes(code)) : [])
  const omitted = exclusions.flatMap((codes, index) => codes.length
    ? [`第 ${index + 1} 款「${form.products[index]!.productName}」的${internalQuoteSectionDefinitions.filter(s => codes.includes(s.code)).map(s => s.label).join('、')}`] : [])
  if (omitted.length && !window.confirm(`以下部门的历史明细和费用将不计入新报价。\n${omitted.join('\n')}\n确认排除并建单？`)) return
  const duplicates = props.mode === 'create' ? form.products.filter((p, index) =>
    p.regionCode && form.products.slice(0, index).some(previous =>
      previous.regionCode === p.regionCode && previous.productName.trim().toLowerCase() === p.productName.trim().toLowerCase())) : []
  if (duplicates.length && !window.confirm('以下产品同名且地区相同，仍要分别建单吗？\n' +
      duplicates.map(p => p.productName.trim() + ' · ' + quoteRegionLabel(p.regionCode)).join('\n'))) return
  const normalizedProducts = form.products.map((product, index) => ({
    ...product,
    targetCustomerPrice: uniformCloneTarget.value ? form.targetCustomerPrice : product.targetCustomerPrice,
    excludedHistorySections: exclusions[index]?.length ? exclusions[index] : undefined,
    participatingSections: perProductParticipation.value ? normalizeParticipation(sectionsForProduct(index)) : undefined,
    productName: product.productName.trim(),
    quantity: Number(product.quantity),
    imageFile: isJustPlay.value ? null : product.imageFile,
    componentImageFiles: isJustPlay.value ? product.componentImageFiles : undefined,
    pricingComponents: isJustPlay.value ? [...(product.pricingComponents ?? [])] : undefined,
    componentSources: isJustPlay.value && product.componentSources
      ? (product.pricingComponents ?? []).map((_, index) => product.componentSources?.[index] ?? null) : undefined,
  }))
  emit('confirm', {
    ...form,
    productName: normalizedProducts[0]!.productName,
    quantity: normalizedProducts[0]!.quantity,
    products: normalizedProducts,
    ...(duplicates.length ? { confirmDuplicateRegions: true } : {}),
    pricingComponents: isJustPlay.value ? [...(normalizedProducts[0]?.pricingComponents ?? [])] : [],
    participatingSections: sectionsForProduct(0),
  })
}

function selectBusinessOwner() {
  const selected = props.businessOwners.find((item) => item.id === form.businessOwnerId)
  form.businessOwner = selected?.displayName ?? ''
}

function pairedProduct(product: InternalQuoteCreateProduct): InternalQuoteCreateProduct {
  return {
    ...product,
    regionCode: product.regionCode === 'indonesia' ? 'mainland' : 'indonesia',
    productName: product.productName.replace(/—(?:大陆价|印尼价)$/, ''),
    documentFiles: product.documentFiles?.map(doc => ({ ...doc })),
    pricingComponents: product.pricingComponents?.slice(),
    componentImageFiles: product.componentImageFiles?.slice(),
    componentSources: product.componentSources?.slice(),
    participatingSections: product.participatingSections?.slice(),
    excludedHistorySections: product.excludedHistorySections?.slice(),
  }
}

// Quick actions can enter a series without using the quote type radio.
function restoreSeriesForAddition(total: number) {
  const other = form.quoteType === 'single' && total > 1 ? typeDrafts.get('series') : undefined
  if (!other) return true
  if (total + other.length > 20) {
    errorMessage.value = '加上暂存的系列产品会超过 20 款，请先切回系列调整。'
    return false
  }
  if (!window.confirm('将同时恢复暂存的 ' + other.length + ' 款系列产品，确认继续？')) return false
  form.products.push(...other)
  typeDrafts.delete('series')
  return true
}

function addRegion(index: number) {
  const product = form.products[index]
  if (!product || form.products.length >= 20) return
  errorMessage.value = ''
  if (form.quoteType === 'single' && !typeDrafts.has('series')) {
    changeQuoteType('multi_region')
    return
  }
  const paired = pairedProduct(product)
  const existing = [...form.products, ...(form.quoteType === 'single' ? typeDrafts.get('series') ?? [] : [])]
  if (existing.some(p => p.regionCode === paired.regionCode &&
    p.productName.trim().toLowerCase() === paired.productName.trim().toLowerCase())) {
    errorMessage.value = '已有同名产品的' + quoteRegionLabel(paired.regionCode) + '，请核对产品清单。'
    return
  }
  if (!restoreSeriesForAddition(form.products.length + 1)) return
  product.regionCode ||= 'mainland'
  form.quoteType = 'series'
  form.products.splice(index + 1, 0, paired)
  if (departmentProductIndex.value > index) departmentProductIndex.value++
}

function changeQuoteType(next: QuoteCreateForm['quoteType'], event?: Event) {
  const previous = form.quoteType
  if (next === previous) return
  const first = form.products[0]!
  const rest = typeDrafts.get(next)
  const parkCurrent = (next !== 'series' || rest) && form.products.length > 1
  const reverseSecond = next === 'multi_region' && rest?.[0]?.regionCode === (first.regionCode || 'mainland')
  const notices = []
  if (parkCurrent) notices.push((rest ? '切换后恢复之前暂存的其他款。' : '切换后仅保留第一款继续填写。')
    + '当前其他款会暂存，切回原类型可恢复，关闭窗口后清除。')
  if (reverseSecond) {
    const region = quoteRegionLabel(first.regionCode || 'mainland')
    notices.push('暂存的第二款也是' + region + '。保留第一款' + region + '，将第二款改为'
      + quoteRegionLabel(first.regionCode === 'indonesia' ? 'mainland' : 'indonesia') + '，并保留第二款原有数量、目标价和部门。')
  }
  if (notices.length && !window.confirm(notices.join('\n') + '确认切换？')) {
    if (!event) return
    const radio = event.target as HTMLInputElement
    radio.checked = false
    const old = radio.closest('fieldset')?.querySelector<HTMLInputElement>('input[value="' + previous + '"]')
    if (old) old.checked = true
    return
  }
  if (parkCurrent) typeDrafts.set(previous, form.products.slice(1))
  departmentProductIndex.value = 0
  form.quoteType = next
  if (next === 'single') form.products = [first]
  else if (next === 'multi_region') {
    first.regionCode ||= 'mainland'
    const other = rest?.[0] ?? pairedProduct(first)
    if (reverseSecond) other.regionCode = first.regionCode === 'mainland' ? 'indonesia' : 'mainland'
    form.products = [first, other]
  } else if (rest) {
    form.products = [first, ...rest]
  }
  typeDrafts.delete(next)
}

function addProduct() {
  if (form.products.length >= 20 || (props.mode !== 'clone' && form.quoteType !== 'series')) return
  form.quoteType = 'series'
  form.products.push({ productName: '', quantity: form.products[0]?.quantity ?? 10000, regionCode: form.products[0]?.regionCode || 'mainland', imageFile: null, documentFiles: [],
    targetCustomerPrice: props.mode === 'clone' ? '无' : undefined,
    pricingComponents: isJustPlay.value ? [...(form.products[0]?.pricingComponents ?? ['主体', '配件1'])] : undefined })
}

function removeProduct(index: number) {
  if (form.products.length <= 1 || form.quoteType !== 'series' || form.products[index]?.cloneSourceQuoteId) return
  const product = form.products[index]!
  const promoted = index === 0 ? form.products[1] : undefined
  const message = '移除第 ' + (index + 1) + ' 款「' + (product.productName || '未命名产品') + '」及其图片、附件和分项？'
    + (promoted ? '「' + (promoted.productName || '原第 2 款') + '」将成为新的基准款。' : '')
    + '建单前可撤销最近一次移除。'
  if (!window.confirm(message)) return
  removedProducts.set(form.customer, {
    product, index, sections: form.participatingSections.slice(), promoted,
    followed: !promoted?.participatingSections, promotedSections: promoted ? sectionsForProduct(1) : [],
  })
  if (perProductParticipation.value && index === 0) {
    form.participatingSections = [...sectionsForProduct(1)]
    form.products[1]!.participatingSections = undefined
  }
  form.products.splice(index, 1)
  if (departmentProductIndex.value > index) departmentProductIndex.value--
  else if (departmentProductIndex.value === index) departmentProductIndex.value = Math.min(index, form.products.length - 1)
}

function undoProductRemoval() {
  const removed = lastRemoval.value
  if (!removed || form.products.length >= 20) return
  if (removed.index === 0 && perProductParticipation.value) {
    const first = form.products[0]!
    const unchanged = removed.promoted === first && JSON.stringify(sectionsForProduct(0)) === JSON.stringify(removed.promotedSections)
    first.participatingSections = unchanged && removed.followed ? undefined : form.participatingSections.slice()
    form.participatingSections = removed.sections
  }
  form.products.splice(removed.index, 0, removed.product)
  departmentProductIndex.value = removed.index
  removedProducts.delete(form.customer)
  errorMessage.value = ''
}

function addPricingComponent(productIndex: number) {
  const components = form.products[productIndex]?.pricingComponents
  if (!isJustPlay.value || !components || components.length >= 50) return
  let suffix = components.length
  while (components.some((name) => name.trim() === `配件${suffix}`)) suffix += 1
  components.push(`配件${suffix}`)
  form.products[productIndex]?.componentSources?.push(null)
}

function restoreComponents(product: InternalQuoteCreateProduct, limit = 50) {
  const undo = removedComponents.get(product)
  const names = product.pricingComponents
  if (!undo || !names) return
  const count = Math.min(limit - names.length, undo.names.length)
  if (count < 1) return
  names.splice(undo.at, 0, ...undo.names.splice(0, count))
  product.componentImageFiles?.splice(undo.at, 0, ...undo.images.splice(0, count))
  product.componentSources?.splice(undo.at, 0, ...undo.sources.splice(0, count))
  undo.at += count
  if (!undo.names.length) removedComponents.delete(product)
}

function moveComponent(product: InternalQuoteCreateProduct, index: number, delta: number) {
  const names = product.pricingComponents
  if (!names || index + delta < 1 || index + delta >= names.length) return
  product.componentImageFiles = names.map((_, i) => product.componentImageFiles?.[i] ?? null)
  product.componentSources = names.map((_, i) => product.componentSources?.[i] ?? null)
  for (const rows of [names, product.componentImageFiles, product.componentSources]) {
    const next = index + delta
    ;[rows[index], rows[next]] = [rows[next]!, rows[index]!]
  }
}

function removePricingComponent(productIndex: number, componentIndex: number, count = 1) {
  const product = form.products[productIndex]
  const names = product?.pricingComponents
  if (!product || !names || !isJustPlay.value || componentIndex === 0) return
  const removing = names.slice(componentIndex, componentIndex + count)
  const meaningful = removing.some((name, offset) => !/^配件\d+$/.test(name)
    || product.componentImageFiles?.[componentIndex + offset] || product.componentSources?.[componentIndex + offset])
  if (meaningful && !window.confirm('移除配件「' + removing.join('、') + '」及关联图片和历史来源？可在建单前撤销。')) return
  const images = removing.map((_, i) => product.componentImageFiles?.[componentIndex + i] ?? null)
  const sources = removing.map((_, i) => product.componentSources?.[componentIndex + i] ?? null)
  removedComponents.set(product, { at: componentIndex, names: removing, images, sources })
  names.splice(componentIndex, count)
  product.componentImageFiles?.splice(componentIndex, count)
  product.componentSources?.splice(componentIndex, count)
}

function changeAccessoryCount(productIndex: number, event: Event) {
  const select = event.target as HTMLSelectElement
  const count = Number(select.value)
  const product = form.products[productIndex]
  const components = product?.pricingComponents
  if (!isJustPlay.value || !product || !components || !Number.isInteger(count) || count < 0 || count > 49) return
  if (components.length > count + 1) removePricingComponent(productIndex, count + 1, components.length - count - 1)
  else {
    restoreComponents(product, count + 1)
    while (components.length < count + 1) addPricingComponent(productIndex)
  }
  select.value = String(components.length - 1)
}

function historySelection(product: ApiInternalQuoteHistoryProduct, componentId?: string) {
  const component = product.components.find(item => item.id === componentId)
  const region = product.region_code === 'mainland' ? '大陆价' : product.region_code === 'indonesia' ? '印尼价' : '未分地区'
  return { quote_id: product.quote_id, fingerprint: product.fingerprint, component_id: componentId,
    sourceSections: (componentId && product.component_sections?.[componentId]) || product.participating_sections,
    ...(!componentId && product.paper_options?.length ? { paper_options: product.paper_options, paper_fingerprint: product.paper_fingerprint } : {}),
    label: `${product.quote_no} / ${product.version_label} / ${region} / ${product.product_name}${component ? ` / ${component.name}` : ''}` }
}

function acceptHistory(items: Array<{ product: ApiInternalQuoteHistoryProduct; componentId?: string }>) {
  const target = historyTarget.value
  if (!target) return
  errorMessage.value = ''
  if (target.kind === 'product') {
    const first = form.products[0]!
    const emptyFirst = form.products.length === 1 && !first.productName.trim()
      && first.regionCode === 'mainland' && first.quantity === 10000 && first.targetCustomerPrice === undefined
      && (!isJustPlay.value || first.pricingComponents?.join('\n') === '主体\n配件1')
      && !form.products[0]?.historySource && !form.products[0]?.componentSources?.some(Boolean)
      && !form.products[0]?.imageFile && !form.products[0]?.documentFiles?.length
      && !form.products[0]?.componentImageFiles?.some(Boolean)
    const newCount = target.productIndex !== undefined ? form.products.length : form.products.length - Number(emptyFirst) + items.length
    if (newCount > 20) { errorMessage.value = '一批报价最多 20 款，请减少选择。'; historyTarget.value = null; return }
    if (items.some(({ product }) => isJustPlay.value && !product.components.length)) {
      errorMessage.value = '所选历史 JustPlay 产品尚未建立分项，请先完善原产品分项。'; historyTarget.value = null; return
    }
    const added = items.map(({ product }): InternalQuoteCreateProduct => ({ productName: product.product_name, quantity: product.qty,
      regionCode: product.region_code,
      imageFile: null, documentFiles: [], historySource: historySelection(product),
      historyPaperMode: 'source',
      pricingComponents: isJustPlay.value ? product.components.map(c => c.name) : undefined,
      componentSources: isJustPlay.value ? product.components.map(c => historySelection(product, c.id)) : undefined,
    }))
    if (target.productIndex !== undefined) {
      const current = form.products[target.productIndex]!
      const incoming = added[0]!
      // Keep commercial inputs and local files on the receiving row.
      const images = incoming.pricingComponents?.map(name => {
        const index = current.pricingComponents?.findIndex(c => c.trim() === name.trim()) ?? -1
        return current.componentImageFiles?.[index] ?? null
      })
      const removedImages = current.componentImageFiles?.filter(file => file && !images?.includes(file)) ?? []
      const replacing = current.historySource || current.componentSources?.some(Boolean)
      const changedParts = isJustPlay.value && current.pricingComponents?.join('\n') !== incoming.pricingComponents?.join('\n')
      if (replacing || changedParts || removedImages.length) {
        const details = [
          replacing && '将替换本款原来的历史来源。',
          changedParts && 'JustPlay 分项将改为 ' + incoming.pricingComponents?.join('、') + '。',
          removedImages.length && '以下图片没有同名分项，将被移除 ' + removedImages.map(file => file!.name).join('、') + '。',
          '保留当前地区、数量、目标价、主图和产品资料。确认引用？',
        ].filter(Boolean)
        if (!window.confirm(details.join('\n'))) return
      }
      form.products.splice(target.productIndex, 1, {
        ...incoming, productName: current.productName.trim() || incoming.productName,
        quantity: current.quantity, regionCode: current.regionCode || incoming.regionCode,
        targetCustomerPrice: current.targetCustomerPrice, participatingSections: current.participatingSections,
        imageFile: current.imageFile, documentFiles: current.documentFiles, componentImageFiles: images,
      })
    }
    else {
      if (!restoreSeriesForAddition(newCount)) { historyTarget.value = null; return }
      if (emptyFirst) form.products.splice(0, 1, ...added)
      else form.products.push(...added)
    }
    if (form.quoteType === 'single' && form.products.length > 1) form.quoteType = 'series'
  } else {
    const product = form.products[target.productIndex!]
    if (!product?.pricingComponents) return
    const names = product.pricingComponents
    if (target.componentIndex === undefined && names.length + items.length > 50) {
      errorMessage.value = '每款最多 1 个主体和 49 个配件。'; historyTarget.value = null; return
    }
    if (target.componentIndex !== undefined) {
      const file = product.componentImageFiles?.[target.componentIndex]
      if (file && !window.confirm('将用历史分项替换当前分项，并移除已选图片“' + file.name + '”。确认替换？')) return
    }
    product.componentSources ??= names.map(() => null)
    product.excludedHistorySections = undefined
    product.componentImageFiles ??= names.map(() => null)
    for (const item of items) {
      const name = item.product.components.find(c => c.id === item.componentId)?.name ?? '配件'
      const index = target.componentIndex ?? names.length
      let unique = name
      let suffix = 2
      while (names.some((current, i) => i !== index && current.trim().toLowerCase() === unique.toLowerCase())) unique = `${name.slice(0, 57)} (${suffix++})`
      names[index] = unique
      product.componentSources[index] = historySelection(item.product, item.componentId)
      product.componentImageFiles[index] = null
    }
  }
  historyTarget.value = null
}

function clearHistory(product: InternalQuoteCreateProduct) {
  product.historySource = undefined
  product.componentSources = undefined
  product.excludedHistorySections = undefined
}

function selectProductImage(index: number, event: Event) {
  const input = event.target as HTMLInputElement
  const product = form.products[index]
  if (product) product.imageFile = input.files?.[0] ?? null
}

function selectComponentImage(productIndex: number, componentIndex: number, event: Event) {
  const input = event.target as HTMLInputElement
  const product = form.products[productIndex]
  if (!product) return
  const images = product.componentImageFiles ?? (product.componentImageFiles = [])
  images[componentIndex] = input.files?.[0] ?? null
}

function selectProductDocuments(index: number, event: Event) {
  const input = event.target as HTMLInputElement
  const product = form.products[index]
  if (!product) return
  const existing = product.documentFiles ?? (product.documentFiles = [])
  for (const file of Array.from(input.files ?? [])) {
    if (existing.some((item) => item.file.name === file.name && item.file.size === file.size)) continue
    existing.push({ file, department: sectionsForProduct(index).includes('engineering') ? 'engineering' : 'sales' })
  }
  input.value = ''
}

function removeProductDocument(productIndex: number, documentIndex: number) {
  form.products[productIndex]?.documentFiles?.splice(documentIndex, 1)
}

function closeDocumentPreview() {
  if (documentPreview.value?.url) URL.revokeObjectURL(documentPreview.value.url)
  documentPreview.value = null
}

function openDocumentPreview(file: File) {
  closeDocumentPreview()
  const extension = file.name.split('.').pop()?.toLowerCase() ?? ''
  const kind = ['jpg', 'jpeg', 'png', 'webp'].includes(extension)
    ? 'image'
    : extension === 'pdf' ? 'pdf' : 'file'
  documentPreview.value = {
    file,
    url: kind === 'file' ? '' : URL.createObjectURL(file),
    kind,
  }
}

onBeforeUnmount(() => { cloneGeneration += 1; closeDocumentPreview() })
</script>

<template>
  <Teleport to="body">
    <Transition name="quote-dialog">
      <div v-if="open" class="quote-dialog-backdrop" role="presentation" @mousedown.self="emit('close')">
        <section class="quote-dialog" role="dialog" aria-modal="true" :aria-label="title">
          <header class="quote-dialog-head">
            <div class="quote-dialog-heading">
              <span class="quote-dialog-icon">
                <Copy v-if="mode === 'clone'" aria-hidden="true" />
                <FilePlus2 v-else aria-hidden="true" />
              </span>
              <div>
                <h2>{{ title }}</h2>
                <p>业务部与工程部均可发起；固定部门自动参与，其余部门按本次报价范围选择。</p>
              </div>
            </div>
            <button type="button" class="quote-icon-button" aria-label="关闭" @click="emit('close')">
              <X aria-hidden="true" />
            </button>
          </header>

          <div class="quote-dialog-body">
            <div v-if="mode === 'clone' && sourceQuote" class="quote-copy-note">
              <Copy aria-hidden="true" />
              <span>复制报价 {{ sourceQuote.batchQuoteNo || sourceQuote.quoteNo }} 的全部产品。每款分别保留所选版本的部门明细、图片和参考价格；新单重新核价，原单及已输出文件保持不变。可在下方追加空白产品。</span>
            </div>

            <fieldset class="quote-department-choice">
              <legend>发起部门</legend>
              <label :class="{ active: form.initiatorDepartment === 'sales-business', disabled: !allowedInitiatorDepartments.includes('sales-business') }">
                <input v-model="form.initiatorDepartment" type="radio" value="sales-business" :disabled="!allowedInitiatorDepartments.includes('sales-business')">
                <span class="quote-choice-check"><CheckCircle2 aria-hidden="true" /></span>
                <strong>业务部建单</strong>
                <small>维护报价头及业务部内容，保存完整后直接输出</small>
              </label>
              <label :class="{ active: form.initiatorDepartment === 'engineering', disabled: !allowedInitiatorDepartments.includes('engineering') }">
                <input v-model="form.initiatorDepartment" type="radio" value="engineering" :disabled="!allowedInitiatorDepartments.includes('engineering')">
                <span class="quote-choice-check"><CheckCircle2 aria-hidden="true" /></span>
                <strong>工程部建单</strong>
                <small>发起工程核价，并指定业务负责人</small>
              </label>
            </fieldset>

            <fieldset v-if="mode === 'create'" class="quote-type-choice">
              <legend>报价类型</legend>
              <label :class="{ active: form.quoteType === 'single' }">
                <input type="radio" value="single" :checked="form.quoteType === 'single'" @change="changeQuoteType('single', $event)">
                <strong>单款报价</strong><small>仅建立一款产品</small>
              </label>
              <label :class="{ active: form.quoteType === 'series' }">
                <input type="radio" value="series" :checked="form.quoteType === 'series'" @change="changeQuoteType('series', $event)">
                <strong>系列多款</strong><small>逐款选地区，最多 20 份</small>
              </label>
              <label :class="{ active: form.quoteType === 'multi_region' }">
                <input type="radio" value="multi_region" :checked="form.quoteType === 'multi_region'" @change="changeQuoteType('multi_region', $event)">
                <strong>多地区报价</strong><small>同款大陆价与印尼价</small>
              </label>
            </fieldset>

            <div class="quote-form-grid">
              <label>
                <span>报价号 / 货号 <b>*</b></span>
                <input v-model="form.quoteNo" type="text" placeholder="例如 IQ-HX-2026-0716-06">
              </label>
              <label>
                <span>版本标签 <b>*</b></span>
                <input v-model="form.versionLabel" type="text" placeholder="V1.0">
              </label>
              <label>
                <span>客户 <b>*</b></span>
                <select :value="form.customer" :disabled="mode === 'clone' || busy" @change="changeCustomer">
                  <option value="" disabled>{{ customerOptions.length ? '选择客户' : '当前厂区暂无客户' }}</option>
                  <option v-for="customer in customerOptions" :key="customer" :value="customer">{{ customer }}</option>
                </select>
                <small v-if="customerHint" class="quote-owner-hint" role="status">{{ customerHint }}</small>
                <small v-if="!customerOptions.length" class="quote-owner-hint">请联系本厂业务主管或工程主管先维护客户资料。</small>
              </label>
              <label>
                <span>业务负责人（仅业务部） <b>*</b></span>
                <select v-model="form.businessOwnerId" :disabled="!businessOwners.length" @change="selectBusinessOwner">
                  <option value="" disabled>{{ businessOwners.length ? '选择业务负责人' : '当前厂区暂无具备报价编辑权限的业务部人员' }}</option>
                  <option v-for="owner in businessOwners" :key="owner.id" :value="owner.id">{{ owner.displayName }}（{{ owner.username }}）</option>
                </select>
                <small class="quote-owner-hint">新报价无需人工审核；资料保存完整后可直接输出，并保留版本。</small>
              </label>
              <InternalQuoteTargetInput v-if="mode === 'create'" v-model="form.targetCustomerPrice" :label="form.products.length > 1 ? '默认客人目标价' : '客人目标价'" />
              <div v-else class="clone-target-choice">
                <label><input v-model="uniformCloneTarget" type="checkbox">统一修改全部目标价</label>
                <InternalQuoteTargetInput v-if="uniformCloneTarget" v-model="form.targetCustomerPrice" label="统一客人目标价" />
                <small v-else>按来源版本逐款保留，可在产品清单中修改。</small>
              </div>
              <label>
                <span>预计完成日期</span>
                <input v-model="form.targetDate" type="date">
              </label>
              <label class="wide">
                <span>备注</span>
                <textarea v-model="form.remark" rows="2" placeholder="记录客户要求、报价范围或版本说明" />
              </label>
            </div>

            <section class="quote-product-list">
              <p v-if="cloneLoading" role="status">正在读取全部产品与来源版本…</p>
              <div class="quote-product-list-head">
                <div><strong>产品清单</strong><span>{{ mode === 'clone' ? '只复制原报价时，核对来源后直接点“确认复制并进入协作”。' : isJustPlay ? '每款独立设置配件；新增产品默认复制当前第 1 款的配件个数和名称，之后互不影响。' : '第 1 款为基准款；创建后可把整份部门报价复制到其他款。' }}</span></div>
                <div class="quote-component-actions">
                  <button v-if="mode === 'create' && form.quoteType !== 'multi_region'" type="button" :disabled="busy" @click="historyTarget = { kind: 'product' }"><Copy />引用历史产品</button>
                  <button v-if="form.quoteType === 'series' || mode === 'clone'" type="button" :disabled="busy || cloneLoading || (mode === 'clone' && !cloneReady) || form.products.length >= 20" @click="addProduct"><Plus />{{ mode === 'clone' ? '新增空白产品' : '新增产品' }}</button>
                </div>
              </div>
              <p v-if="form.quoteType === 'multi_region' && mode === 'create'">第二款默认跟随第一款的名称、数量、目标价和部门，可分别修改。建单后两地固定，增加其他产品请切换到系列多款。</p>
              <div v-if="lastRemoval" class="quote-component-actions" role="status">
                <span>已移除「{{ lastRemoval.product.productName || '未命名产品' }}」{{ lastRemoval.index === 0 ? '，当前基准款为「' + (form.products[0]?.productName || '第 1 款') + '」' : '' }}</span>
                <button type="button" :disabled="busy || form.products.length >= 20" @click="undoProductRemoval">撤销移除产品</button>
              </div>
              <div class="quote-product-rows">
                <article v-for="(product, index) in form.products" :key="rowKey(product)" class="quote-product-row">
                  <span class="quote-product-number">{{ String(index + 1).padStart(2, '0') }}<b v-if="index === 0" class="quote-baseline-badge">基准款</b></span>
                  <div v-if="mode === 'clone' && cloneReady && !product.cloneSourceQuoteId" class="quote-blank-notice">
                    <strong>新增空白款</strong> 不带入原款的组装、包装、图片及其他部门明细。
                    <span v-if="isJustPlay">若只需加配件，请移除此款，复制后在“当前配件”中添加。</span>
                  </div>
                  <label v-if="product.cloneSourceQuoteId" class="quote-clone-source"><span>复制来源版本</span><select :value="failedVersions.has(index) ? '' : product.cloneSourceQuoteId" :disabled="busy || cloneLoading" :aria-label="`第 ${index + 1} 款复制来源版本`" @change="selectCloneVersion(index, $event)"><option v-if="failedVersions.has(index)" disabled value="">请重新选择来源版本</option><option v-for="option in cloneOptions[index]" :key="option.quote_id" :value="option.quote_id">{{ option.scenario_name }} · {{ option.version_label }}{{ option.status === 'exported' ? '（已输出）' : '' }}</option></select><small>切换版本时保留手工修改的名称、数量和目标价，明细、图片和配件采用所选版本。</small></label>
                  <label class="quote-product-name"><span>产品名称 <b>*</b></span><input v-model="product.productName" @input="edited(product, 'productName')" :disabled="busy || cloneLoading" type="text" :placeholder="index === 0 ? '填写基准款名称' : `填写第 ${index + 1} 款名称`"></label>
                  <label><span>出货数量 <b>*</b></span><input v-model.number="product.quantity" @input="edited(product, 'quantity')" :disabled="busy || cloneLoading" type="number" min="1" step="1"></label>
                  <div v-if="mode === 'create'" class="quote-product-assets">
                    <div class="quote-product-asset-pickers">
                      <label v-if="!isJustPlay" class="quote-product-image"><span>产品主图</span><input type="file" accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp" @change="selectProductImage(index, $event)"><small><FileImage />{{ product.imageFile?.name || '选择图片' }}</small></label>
                      <button v-if="!isJustPlay && product.imageFile" type="button" class="quote-asset-preview" @click="openDocumentPreview(product.imageFile)"><Eye />预览主图</button>
                      <label v-if="mode === 'create'" class="quote-product-documents"><span>产品资料</span><input type="file" multiple accept=".xls,.xlsx,.doc,.docx,.pdf,.jpg,.jpeg" @change="selectProductDocuments(index, $event)"><small><FileText />添加资料</small></label>
                    </div>
                    <div v-if="product.documentFiles?.length" class="quote-product-document-list">
                      <div v-for="(document, documentIndex) in product.documentFiles" :key="`${document.file.name}-${document.file.size}`">
                        <button type="button" class="quote-document-name" :title="`预览 ${document.file.name}`" @click="openDocumentPreview(document.file)"><Eye />{{ document.file.name }}</button>
                        <select v-model="document.department" :aria-label="`${document.file.name} 分配部门`">
                          <option v-if="!sectionsForProduct(index).includes(document.department)" :value="document.department" disabled>原部门已取消，请重新选择</option>
                          <option v-for="section in documentDepartments(index)" :key="section.code" :value="section.code">{{ section.label }}</option>
                        </select>
                        <button type="button" class="quote-document-remove" :aria-label="`移除 ${document.file.name}`" @click="removeProductDocument(index, documentIndex)"><Trash2 /></button>
                      </div>
                    </div>
                  </div>
                  <div v-if="mode === 'clone'" class="quote-product-region">
                    <span v-if="product.cloneSourceQuoteId" class="quote-region-badge">{{ quoteRegionLabel(product.regionCode) }}</span>
                    <label v-else><span>报价地区</span>
                      <select v-model="product.regionCode" :aria-label="'第 ' + (index + 1) + ' 款报价地区'" required>
                        <option value="mainland">大陆价</option><option value="indonesia">印尼价</option>
                      </select>
                    </label>
                    <small v-if="uniformCloneTarget">目标价 {{ product.targetCustomerPrice }} → {{ form.targetCustomerPrice }}</small>
                    <InternalQuoteTargetInput v-else v-model="product.targetCustomerPrice" @update:model-value="edited(product, 'targetCustomerPrice')" :label="'第 ' + (index + 1) + ' 款目标价'" />
                  </div>
                  <button v-if="form.quoteType === 'series' && form.products.length > 1 && !product.cloneSourceQuoteId" type="button" class="quote-remove-product" :aria-label="'移除第 ' + (index + 1) + ' 款产品（' + quoteRegionLabel(product.regionCode) + '）'" @click="removeProduct(index)"><Trash2 /></button>
                  <div v-if="mode === 'create'" class="quote-product-region">
                    <label><span>报价地区</span>
                      <select v-model="product.regionCode" :aria-label="'第 ' + (index + 1) + ' 款报价地区'" :disabled="form.quoteType === 'multi_region'">
                        <option v-if="!product.regionCode" value="">未分地区</option><option value="mainland">大陆价</option><option value="indonesia">印尼价</option>
                      </select>
                    </label>
                    <InternalQuoteTargetInput v-if="form.products.length > 1 || product.targetCustomerPrice !== undefined" v-model="product.targetCustomerPrice" @update:model-value="edited(product, 'targetCustomerPrice')" :inherit="form.targetCustomerPrice" :label="'第 ' + (index + 1) + ' 款目标价'" />
                    <button v-if="form.quoteType !== 'multi_region'" type="button" :disabled="form.products.length >= 20" @click="addRegion(index)"><Plus />同时报{{ product.regionCode === 'indonesia' ? '大陆价' : '印尼价' }}</button>
                  </div>
                  <div v-if="mode === 'create'" class="quote-history-source">
                    <button type="button" @click="historyTarget = { kind: 'product', productIndex: index }">{{ product.historySource ? '更换整款来源' : '引用整款到本产品' }}</button>
                    <template v-if="product.historySource"><span>整款来源：{{ product.historySource.label }}（含图片及包装资料）</span><button type="button" @click="clearHistory(product)">取消本款引用</button></template>
                    <label v-if="product.historySource || product.componentSources?.some(Boolean)">材料 / 机型参考价<select :value="product.historyReferenceMode ?? 'source'" @change="product.historyReferenceMode = ($event.target as HTMLSelectElement).value as 'source' | 'current'"><option value="source">沿用历史参考价（冲突时提示）</option><option value="current">使用当前参考表重新核价</option></select></label>
                    <div v-if="product.historySource?.paper_options?.length" class="history-paper-prices">
                      <label>纸材价目
                        <select v-model="product.historyPaperMode" :aria-label="`第 ${index + 1} 款纸材价目`">
                          <option value="source">沿用历史纸价</option>
                          <option value="current">使用当前纸价</option>
                        </select>
                      </label>
                      <span v-for="row in product.historySource.paper_options" :key="row.key" :class="{ missing: !row[product.historyPaperMode ?? 'source'] }">
                        {{ row.source?.name || row.current?.name || row.key }}（HKD） · 历史 {{ row.source?.factor ?? '缺失' }} / 当前 {{ row.current?.factor ?? '缺失' }}
                        <template v-if="row.source && row.current && row.source.name !== row.current.name">（现名 {{ row.current.name }}）</template>
                      </span>
                    </div>
                  </div>
                  <section v-if="isJustPlay && !product.cloneSourceQuoteId" class="quote-product-list quote-pricing-component-list quote-product-components">
                    <div class="quote-product-list-head">
                      <div><strong>本款 JustPlay 报价分项</strong><span>1 个主体 + {{ Math.max(0, (product.pricingComponents?.length ?? 1) - 1) }} 个配件；名称可分别修改。</span></div>
                      <div class="quote-component-actions">
                        <label class="quote-accessory-count"><span>配件个数</span><select :value="(product.pricingComponents?.length ?? 1) - 1" :aria-label="`第 ${index + 1} 款配件个数`" @change="changeAccessoryCount(index, $event)"><option v-for="count in 50" :key="count - 1" :value="count - 1">{{ count - 1 }} 个</option></select></label>
                        <button type="button" :disabled="(product.pricingComponents?.length ?? 0) >= 50" @click="addPricingComponent(index)"><Plus />新增配件</button>
                        <button v-if="removedComponents.has(product)" type="button" :disabled="(product.pricingComponents?.length ?? 0) >= 50" @click="restoreComponents(product)">撤销移除</button>
                        <button v-if="mode === 'create'" type="button" :disabled="(product.pricingComponents?.length ?? 0) >= 50" @click="historyTarget = { kind: 'component', productIndex: index }"><Copy />引用历史配件</button>
                      </div>
                    </div>
                    <div class="quote-pricing-component-rows">
                      <div v-for="(_component, componentIndex) in product.pricingComponents" :key="componentIndex" class="quote-component-card">
                        <span>{{ componentIndex === 0 ? '主体' : `配件 ${componentIndex}` }}</span>
                        <input v-model="product.pricingComponents![componentIndex]" type="text" maxlength="64" :aria-label="`第 ${index + 1} 款${componentIndex === 0 ? '主体' : `配件 ${componentIndex}`}名称`" :placeholder="componentIndex === 0 ? '例如：主体' : `例如：配件${componentIndex}`">
                        <button v-if="componentIndex > 0" type="button" :aria-label="`移除第 ${index + 1} 款配件 ${componentIndex}`" @click="removePricingComponent(index, componentIndex)"><Trash2 /></button>
                        <div v-if="componentIndex > 0 && product.pricingComponents!.length > 2" class="component-order">
                          <button type="button" :disabled="componentIndex === 1" @click="moveComponent(product, componentIndex, -1)">上移</button>
                          <button type="button" :disabled="componentIndex === product.pricingComponents!.length - 1" @click="moveComponent(product, componentIndex, 1)">下移</button>
                        </div>
                        <div v-if="mode === 'create'" class="quote-component-asset">
                          <button type="button" @click="historyTarget = { kind: 'component', productIndex: index, componentIndex }">{{ product.componentSources?.[componentIndex] ? '替换历史配件' : '选择历史分项' }}</button>
                          <small v-if="product.componentSources?.[componentIndex]" class="quote-component-source">来源：{{ product.componentSources[componentIndex]!.label }} · 含原分项图片</small>
                          <button v-if="product.componentSources?.[componentIndex]" type="button" @click="product.componentSources![componentIndex] = null">取消分项引用</button>
                          <label class="quote-component-image-picker"><FileImage /><span>{{ product.componentImageFiles?.[componentIndex]?.name || '选择本分项图片' }}</span><input type="file" accept=".jpg,.jpeg,.png,.webp" :aria-label="`第 ${index + 1} 款${_component}图片`" @change="selectComponentImage(index, componentIndex, $event)"></label>
                          <template v-if="product.componentImageFiles?.[componentIndex]">
                            <button type="button" @click="openDocumentPreview(product.componentImageFiles[componentIndex]!)">预览</button>
                            <button type="button" @click="product.componentImageFiles![componentIndex] = null">移除图片</button>
                          </template>
                        </div>
                      </div>
                    </div>
                    <p v-if="mode === 'clone'">空白款只保留分项名称和个数。复制完成后，请在协作页选择对应配件添加图片和明细。</p>
                    <p v-else>图片仅用于当前分项，导出放在对应明细右侧；新增产品只复制分项名称和个数，不复制图片。模具及喷油映射后统一选择明细归属。</p>
                  </section>
                </article>
              </div>
              <p v-if="mode === 'create'">{{ isJustPlay ? '图片在各分项内提供；' : '产品主图与资料在同一区域维护；' }}资料必须分配给参与部门，支持 Excel、Word、PDF 和 JPG/JPEG，创建后继续在对应部门资料栏预览。</p>
            </section>

            <section v-if="mode === 'create'" class="quote-create-baseline">
              <p v-if="form.products.some(p => p.historySource || p.componentSources?.some(Boolean))" class="quote-history-notice">材料、机型和纸材按每款的选择冻结，汇率、倍率及地区运费按新单重新核价。单独引用配件不会复制共享包装。请在输出前核对包装、人工及电子公共费用。</p>
              <div class="quote-baseline-title">
                <Building2 aria-hidden="true" />
                <div><strong>当前厂区：{{ factoryName }}</strong><span>统一车间 {{ factoryId }}-workshop，不在页面内重复切换厂区</span></div>
              </div>
              <div class="quote-participation-heading">
                <strong>参与部门</strong>
                <span>业务部、装配部固定参与</span>
              </div>
              <div v-if="perProductParticipation" class="quote-department-product">
                <label>选择产品
                  <select v-model.number="departmentProductIndex">
                    <option v-for="(product, index) in form.products" :key="index" :value="index">第 {{ index + 1 }} 款{{ product.productName ? ' · ' + product.productName : '' }} · {{ quoteRegionLabel(product.regionCode) }}</option>
                  </select>
                </label>
                <span v-if="departmentProductIndex === 0">其余款默认跟随本款</span>
                <span v-else-if="form.products[departmentProductIndex]?.participatingSections">本款已单独设置</span>
                <span v-else-if="form.products[departmentProductIndex] && historySections(form.products[departmentProductIndex]).size">跟随第 1 款，并补齐本款历史部门</span>
                <span v-else>跟随第 1 款，勾选后单独设置</span>
              </div>
              <div class="quote-segment-pills mandatory">
                <span v-for="segment in mandatorySectionDefinitions" :key="segment.code">
                  <CheckCircle2 aria-hidden="true" />{{ segment.label }} · 固定
                </span>
              </div>
              <div class="quote-optional-segments" aria-label="可选参与部门">
                <label
                  v-for="segment in optionalSectionDefinitions"
                  :key="segment.code"
                  :class="{ active: editingSections.includes(segment.code) }"
                >
                  <input v-model="editingSections" type="checkbox" :value="segment.code" :disabled="!perProductParticipation && form.products.some(p => historySections(p).has(segment.code))">
                  <CheckCircle2 aria-hidden="true" />
                  <span>
                    <strong>{{ segment.label }}</strong>
                    <small>{{ editingSections.includes(segment.code) ? '已选择参与' : '本次不参与' }}</small>
                  </span>
                </label>
              </div>
              <p class="quote-participation-note">未选择的部门不会收到填写任务，也不计入协作进度和最终放行；创建后仍可在协作页添加回来。</p>
              <p v-if="form.products.some(p => p.historySource || p.componentSources?.some(Boolean))" class="quote-participation-note">已按历史整款和所选配件补齐参与部门。{{ perProductParticipation ? '手动取消后，建单前会请你确认排除的部门及费用。' : '如需取消相关部门，请先取消对应引用。' }}</p>
              <p class="quote-participation-note">工程部默认参与，可按产品需要取消；例如搪胶产品不需要工程报价时，取消后无需工程资料即可输出。</p>
              <p><Snowflake aria-hidden="true" />创建后冻结汇率、材料价与机型价参考快照；同步新参考表会产生新 revision。</p>
            </section>

            <p v-if="errorMessage || externalError" class="quote-form-error" role="alert">{{ errorMessage || externalError }}</p>
          </div>

          <div v-if="blankCloneCount" class="quote-clone-recap" aria-live="polite">
            <strong>复制 {{ form.products.length - blankCloneCount }} 款，另建 {{ blankCloneCount }} 款空白产品</strong>
            <label v-if="duplicateBlankNames.length">
              <input v-model="confirmedBlank" type="checkbox" :disabled="busy">
              我确认将同名的{{ duplicateBlankNames.join('、') }}建为空白款，不复制明细
            </label>
          </div>
          <footer class="quote-dialog-actions">
            <button type="button" class="quote-secondary-button" :disabled="busy" @click="emit('close')">取消</button>
            <button type="button" class="quote-primary-button" :disabled="busy || cloneLoading || (mode === 'clone' && !cloneReady) || (duplicateBlankNames.length > 0 && !confirmedBlank) || !businessOwners.length || !customerOptions.length" @click="submit">
              <Copy v-if="mode === 'clone'" aria-hidden="true" />
              <FilePlus2 v-else aria-hidden="true" />
              {{ busy ? '正在提交…' : mode === 'clone' ? '确认复制并进入协作' : '创建并进入协作' }}
            </button>
          </footer>
        </section>
        <div v-if="documentPreview" class="quote-create-preview-backdrop" role="presentation" @mousedown.self="closeDocumentPreview">
          <section class="quote-create-preview" role="dialog" aria-modal="true" :aria-label="`预览 ${documentPreview.file.name}`">
            <header><div><strong>{{ documentPreview.file.name }}</strong><span>{{ (documentPreview.file.size / 1024).toFixed(1) }} KB</span></div><button type="button" aria-label="关闭资料预览" @click="closeDocumentPreview"><X /></button></header>
            <img v-if="documentPreview.kind === 'image'" :src="documentPreview.url" :alt="documentPreview.file.name">
            <iframe v-else-if="documentPreview.kind === 'pdf'" :src="documentPreview.url" :title="documentPreview.file.name" />
            <div v-else class="quote-create-file-preview"><FileText /><strong>文件已加入本款产品资料</strong><span>Excel 和 Word 内容将在报价创建完成后，通过对应部门的资料预览窗口打开。</span></div>
          </section>
        </div>
      </div>
    </Transition>
  </Teleport>
  <InternalQuoteHistoryPicker :open="!!historyTarget && open" :factory-id="factoryId" :customer="form.customer" :is-just-play="isJustPlay" :kind="historyTarget?.kind ?? 'product'" :multiple="historyTarget?.kind === 'product' ? historyTarget.productIndex === undefined : historyTarget?.componentIndex === undefined" @close="historyTarget = null" @confirm="acceptHistory" />
</template>

<style scoped>
.quote-product-region{grid-column:2/-1;display:flex;flex-wrap:wrap;align-items:end;gap:10px;min-width:0}
.quote-product-region>label{width:122px}
.quote-product-region>label select{height:36px;min-width:0;width:100%;padding:0 8px;border:1px solid #cbd5e1;border-radius:7px;background:white;color:#0f172a;font-size:13px}
.clone-target-choice{display:grid;align-content:start;gap:6px;font-size:12px;color:#475569}
.clone-target-choice label{display:flex;align-items:center;gap:6px}
.clone-target-choice input[type=checkbox]{width:16px;height:16px;accent-color:#0f766e}
.quote-product-region .target-input{width:min(260px,100%);font-size:10px;color:#475569;font-weight:800}
.quote-product-number .quote-baseline-badge{position:static;display:block;width:fit-content;margin-top:4px;padding:2px 3px;white-space:nowrap}
.quote-product-region button,.component-order button{display:inline-flex;align-items:center;gap:4px;border:1px solid #99d7cf;border-radius:7px;background:#f0fdfa;color:#0f766e;padding:8px 10px;font-weight:700;font-size:12px}
.quote-product-region svg{width:14px;height:14px}
.component-order{display:flex;grid-column:1/-1;gap:4px}
.component-order button{padding:4px 9px}
.component-order button:disabled{opacity:.5}
@media(max-width:680px){.quote-product-region{grid-column:1/-1}}
.history-paper-prices { display:flex; flex-wrap:wrap; gap:6px 14px; align-items:center; width:100%; font-size:12px; line-height:1.6; color:#475569; }
.history-paper-prices .missing { color:#b91c1c; font-weight:600; }
.quote-department-product{display:flex;flex-wrap:wrap;align-items:center;gap:8px 14px;font-size:12px;color:#475569}
.quote-department-product label{display:flex;align-items:center;gap:8px;max-width:100%;font-weight:600}
.quote-department-product select{min-width:0;max-width:min(38ch,60vw);border:1px solid #cbd5e1;border-radius:8px;background:white;padding:7px;color:#0f172a}
.quote-optional-segments label:focus-within{outline:2px solid #0f766e;outline-offset:2px}
.quote-history-source{grid-column:2/-1;display:flex;flex-wrap:wrap;align-items:center;gap:8px;font-size:12px;color:#475569}.quote-history-source button{border:1px solid #99f6e4;border-radius:7px;background:#f0fdfa;padding:7px;color:#0f766e}.quote-component-source{width:100%;font-size:11px;color:#64748b;overflow-wrap:anywhere}.quote-history-notice{background:#fffbeb;border:1px solid #fde68a;padding:10px!important;color:#92400e!important;border-radius:8px}
.quote-dialog-backdrop{position:fixed;inset:0;z-index:100;display:grid;place-items:center;padding:24px;background:rgb(15 23 42/.5);backdrop-filter:blur(5px)}
.quote-dialog{width:min(980px,100%);max-height:min(920px,calc(100vh - 48px));overflow:auto;border:1px solid #d8e2e7;border-radius:18px;background:#fff;box-shadow:0 30px 80px rgb(15 23 42/.24)}
.quote-dialog-head,.quote-dialog-actions{display:flex;align-items:center;justify-content:space-between;gap:18px;padding:18px 22px;border-color:#e2e8f0;background:#f8fafc}
.quote-dialog-head{border-bottom:1px solid #e2e8f0}.quote-dialog-actions{justify-content:flex-end;border-top:1px solid #e2e8f0}
.quote-dialog-heading{display:flex;min-width:0;align-items:center;gap:13px}.quote-dialog-heading h2{margin:0;color:#0f172a;font-size:20px;font-weight:900}.quote-dialog-heading p{margin:5px 0 0;color:#64748b;font-size:12px;line-height:1.5}
.quote-dialog-icon{display:grid;width:42px;height:42px;flex:0 0 auto;place-items:center;border-radius:12px;background:#ccfbf1;color:#0f766e}.quote-dialog-icon svg,.quote-icon-button svg{width:20px;height:20px}
.quote-icon-button{display:grid;width:36px;height:36px;flex:0 0 auto;place-items:center;border:0;border-radius:9px;background:transparent;color:#64748b}.quote-icon-button:hover{background:#e2e8f0;color:#0f172a}
.quote-dialog-body{display:grid;gap:18px;padding:22px}.quote-copy-note{display:flex;gap:9px;border:1px solid #bfdbfe;border-radius:10px;background:#eff6ff;padding:11px 13px;color:#1e40af;font-size:12px;line-height:1.55}.quote-copy-note svg{width:17px;height:17px;flex:0 0 auto;margin-top:1px}
.quote-department-choice{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:0;padding:0;border:0}.quote-department-choice legend{grid-column:1/-1;margin-bottom:1px;color:#475569;font-size:12px;font-weight:800}.quote-department-choice label{position:relative;display:grid;grid-template-columns:auto 1fr;gap:2px 9px;border:1px solid #dbe5ea;border-radius:11px;padding:13px 14px;cursor:pointer}.quote-department-choice label.active{border-color:#14b8a6;background:#f0fdfa;box-shadow:0 0 0 3px rgb(20 184 166/.09)}.quote-department-choice input{position:absolute;opacity:0}.quote-choice-check{grid-row:1/3;color:#94a3b8}.active .quote-choice-check{color:#0f766e}.quote-choice-check svg{width:18px;height:18px}.quote-department-choice strong{color:#0f172a;font-size:13px}.quote-department-choice small{color:#64748b;font-size:11px;line-height:1.45}
.quote-department-choice label.disabled{cursor:not-allowed;opacity:.48}.quote-department-choice label.disabled:hover{border-color:#dbe5ea;box-shadow:none}
.quote-type-choice{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:9px;margin:0;padding:0;border:0}.quote-type-choice legend{grid-column:1/-1;color:#475569;font-size:12px;font-weight:800}.quote-type-choice label{position:relative;display:grid;gap:3px;border:1px solid #dbe5ea;border-radius:10px;padding:11px 12px;cursor:pointer}.quote-type-choice label.active{border-color:#14b8a6;background:#f0fdfa;box-shadow:0 0 0 3px rgb(20 184 166/.08)}.quote-type-choice input{position:absolute;opacity:0}.quote-type-choice strong{color:#0f172a;font-size:13px}.quote-type-choice small{color:#64748b;font-size:11px}
.quote-form-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}.quote-form-grid label{display:grid;gap:6px}.quote-form-grid label.wide{grid-column:1/-1}.quote-form-grid label>span{color:#475569;font-size:11px;font-weight:800}.quote-form-grid b{color:#dc2626}.quote-form-grid input,.quote-form-grid select,.quote-form-grid textarea{width:100%;border:1px solid #dbe5ea;border-radius:9px;background:#fff;padding:9px 11px;color:#0f172a;font-size:13px;outline:none}.quote-form-grid textarea{resize:vertical}
.quote-owner-hint{color:#64748b;font-size:11px;line-height:1.5}
.quote-product-list{display:grid;gap:10px;border:1px solid #dbe5ea;border-radius:12px;background:#f8fafc;padding:14px}.quote-product-list-head{display:flex;align-items:center;justify-content:space-between;gap:12px}.quote-product-list-head>div{display:grid;gap:3px}.quote-product-list-head strong{color:#0f172a;font-size:14px}.quote-product-list-head span,.quote-product-list>p{margin:0;color:#64748b;font-size:11px;line-height:1.5}.quote-product-list-head button{display:inline-flex;align-items:center;gap:5px;border:1px solid #99f6e4;border-radius:8px;background:#fff;padding:7px 10px;color:#0f766e;font-size:11px;font-weight:900}.quote-product-list-head button svg{width:14px}.quote-product-rows{display:grid;gap:8px}.quote-product-row{position:relative;display:grid;grid-template-columns:34px minmax(170px,1.35fr) minmax(95px,.55fr) minmax(330px,2fr) auto;align-items:start;gap:9px;border:1px solid #e2e8f0;border-radius:10px;background:#fff;padding:10px}.quote-product-number{align-self:center;color:#0f766e;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12px;font-weight:900}.quote-product-row label{display:grid;gap:5px}.quote-product-row label>span{color:#475569;font-size:10px;font-weight:800}.quote-product-row label b{color:#dc2626}.quote-product-row input[type=text],.quote-product-row input[type=number]{min-width:0;width:100%;border:1px solid #dbe5ea;border-radius:8px;padding:8px 9px;color:#0f172a;font-size:12px}.quote-product-image input,.quote-product-documents input{position:absolute;width:1px;height:1px;opacity:0}.quote-product-image small,.quote-product-documents small{display:flex;min-width:0;align-items:center;justify-content:center;gap:5px;overflow:hidden;border:1px dashed #99f6e4;border-radius:8px;padding:8px 9px;color:#0f766e;font-size:11px;text-overflow:ellipsis;white-space:nowrap;cursor:pointer}.quote-product-image small svg,.quote-product-documents small svg{width:14px;flex:0 0 auto}.quote-product-assets{display:grid;gap:7px}.quote-product-asset-pickers{display:grid;grid-template-columns:minmax(120px,1fr) auto minmax(105px,.7fr);align-items:end;gap:6px}.quote-asset-preview{display:inline-flex;height:34px;align-items:center;gap:4px;border:1px solid #99f6e4;border-radius:8px;background:#f0fdfa;padding:0 8px;color:#0f766e;font-size:10px;font-weight:900}.quote-asset-preview svg{width:13px}.quote-product-document-list{display:grid;gap:5px}.quote-product-document-list>div{display:grid;grid-template-columns:minmax(0,1fr) 86px 28px;gap:5px}.quote-document-name{display:flex;min-width:0;align-items:center;gap:5px;overflow:hidden;border:1px solid #dbe5ea;border-radius:7px;background:#fff;padding:6px 7px;color:#475569;font-size:10px;text-align:left;text-overflow:ellipsis;white-space:nowrap}.quote-document-name svg{width:12px;flex:0 0 auto}.quote-product-document-list select{min-width:0;border:1px solid #dbe5ea;border-radius:7px;background:#fff;padding:5px;color:#0f766e;font-size:10px;font-weight:800}.quote-document-remove{display:grid;place-items:center;border:1px solid #fecaca;border-radius:7px;background:#fff;color:#dc2626}.quote-document-remove svg{width:12px}.quote-baseline-badge,.quote-region-badge{position:absolute;top:6px;right:8px;border-radius:999px;padding:3px 6px;font-size:9px}.quote-baseline-badge{background:#ccfbf1;color:#0f766e}.quote-region-badge{right:62px;background:#eff6ff;color:#1d4ed8}.quote-remove-product{display:grid;width:30px;height:30px;place-items:center;border:1px solid #fecaca;border-radius:8px;background:#fff;color:#dc2626}.quote-remove-product svg{width:14px}
.quote-pricing-component-list{border-color:#99f6e4;background:#f0fdfa}.quote-pricing-component-rows{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}.quote-pricing-component-rows .quote-component-card{display:grid;grid-template-columns:auto minmax(0,1fr) 30px;align-items:center;gap:8px;border:1px solid #ccfbf1;border-radius:9px;background:#fff;padding:8px}.quote-pricing-component-rows .quote-component-card>span{color:#0f766e;font-size:11px;font-weight:900}.quote-pricing-component-rows input{min-width:0;border:1px solid #dbe5ea;border-radius:7px;padding:7px 8px;color:#0f172a;font-size:12px}.quote-pricing-component-rows .quote-component-card>button{display:grid;width:30px;height:30px;place-items:center;border:1px solid #fecaca;border-radius:7px;background:#fff;color:#dc2626}.quote-pricing-component-rows .quote-component-card>button svg{width:13px}
.quote-create-preview-backdrop{position:fixed;inset:0;z-index:120;display:grid;place-items:center;padding:28px;background:rgb(15 23 42/.66)}.quote-create-preview{display:grid;width:min(900px,100%);max-height:calc(100vh - 56px);overflow:hidden;border:1px solid #cbd5e1;border-radius:16px;background:#fff;box-shadow:0 28px 80px rgb(15 23 42/.35)}.quote-create-preview header{display:flex;align-items:center;justify-content:space-between;gap:12px;border-bottom:1px solid #e2e8f0;background:#f8fafc;padding:12px 14px}.quote-create-preview header>div{display:grid;min-width:0}.quote-create-preview header strong{overflow:hidden;color:#0f172a;font-size:13px;text-overflow:ellipsis;white-space:nowrap}.quote-create-preview header span{margin-top:2px;color:#64748b;font-size:10px}.quote-create-preview header button{display:grid;width:32px;height:32px;place-items:center;border:0;border-radius:8px;background:#fff;color:#64748b}.quote-create-preview header svg{width:16px}.quote-create-preview>img{display:block;max-width:100%;max-height:calc(100vh - 150px);margin:auto;object-fit:contain}.quote-create-preview>iframe{width:min(900px,90vw);height:calc(100vh - 150px);border:0}.quote-create-file-preview{display:grid;min-height:280px;place-items:center;align-content:center;gap:9px;padding:30px;color:#64748b;text-align:center}.quote-create-file-preview>svg{width:44px;color:#0d9488}.quote-create-file-preview strong{color:#0f172a;font-size:15px}.quote-create-file-preview span{max-width:480px;font-size:12px;line-height:1.6}
.quote-create-baseline{display:grid;gap:12px;border:1px solid #dbe5ea;border-radius:12px;background:#f8fafc;padding:15px}.quote-baseline-title{display:flex;align-items:center;gap:9px}.quote-baseline-title>svg{width:20px;color:#0f766e}.quote-baseline-title div{display:grid}.quote-baseline-title strong{color:#0f172a;font-size:13px}.quote-baseline-title span{margin-top:2px;color:#64748b;font-size:11px}.quote-segment-pills{display:flex;flex-wrap:wrap;gap:7px}.quote-segment-pills span{display:inline-flex;align-items:center;gap:4px;border:1px solid #ccfbf1;border-radius:999px;background:#fff;padding:5px 8px;color:#0f766e;font-size:10px;font-weight:800}.quote-segment-pills svg{width:12px;height:12px}.quote-create-baseline p{display:flex;align-items:flex-start;gap:6px;margin:0;color:#64748b;font-size:11px;line-height:1.5}.quote-create-baseline p svg{width:15px;height:15px;flex:0 0 auto;color:#0d9488}.quote-form-error{margin:0;border-radius:8px;background:#fef2f2;padding:9px 11px;color:#b91c1c;font-size:12px}
.quote-primary-button,.quote-secondary-button{display:inline-flex;min-height:38px;align-items:center;justify-content:center;gap:7px;border-radius:9px;padding:0 16px;font-size:12px;font-weight:900}.quote-primary-button{border:1px solid #0f766e;background:#0f766e;color:#fff}.quote-primary-button:hover{background:#115e59}.quote-secondary-button{border:1px solid #cbd5e1;background:#fff;color:#475569}.quote-primary-button svg{width:16px;height:16px}.quote-dialog-enter-active,.quote-dialog-leave-active{transition:opacity .16s ease}.quote-dialog-enter-active .quote-dialog,.quote-dialog-leave-active .quote-dialog{transition:transform .18s ease}.quote-dialog-enter-from,.quote-dialog-leave-to{opacity:0}.quote-dialog-enter-from .quote-dialog,.quote-dialog-leave-to .quote-dialog{transform:translateY(8px) scale(.985)}
.quote-department-choice small,.quote-form-grid label>span,.quote-baseline-title span,.quote-create-baseline p{font-size:12px}.quote-segment-pills span{font-size:11px}.quote-primary-button,.quote-secondary-button{font-size:13px}.quote-icon-button,.quote-primary-button,.quote-secondary-button,.quote-department-choice label{transition:color .18s ease,background-color .18s ease,border-color .18s ease,box-shadow .18s ease,transform .18s ease}.quote-icon-button:hover,.quote-primary-button:hover,.quote-secondary-button:hover{transform:translateY(-1px)}.quote-icon-button:active,.quote-primary-button:active,.quote-secondary-button:active{transform:translateY(0) scale(.98)}.quote-secondary-button:hover{border-color:#99f6e4;background:#f0fdfa;color:#0f766e}.quote-department-choice label:hover{border-color:#99f6e4;box-shadow:0 8px 18px rgb(15 118 110/.08)}.quote-form-grid input,.quote-form-grid select,.quote-form-grid textarea{transition:border-color .18s ease,box-shadow .18s ease,background-color .18s ease}.quote-form-grid input:hover,.quote-form-grid select:hover,.quote-form-grid textarea:hover{border-color:#94a3b8}.quote-form-grid input:focus,.quote-form-grid select:focus,.quote-form-grid textarea:focus{border-color:#14b8a6;box-shadow:0 0 0 3px rgb(20 184 166/.1)}
.quote-participation-heading{display:flex;align-items:center;justify-content:space-between;gap:12px}.quote-participation-heading strong{color:#0f172a;font-size:13px}.quote-participation-heading span{color:#64748b;font-size:12px}.quote-segment-pills.mandatory span{border-color:#99f6e4;background:#f0fdfa;padding:6px 9px;font-size:11px}.quote-optional-segments{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:7px}.quote-optional-segments label{position:relative;display:flex;align-items:center;gap:7px;min-width:0;border:1px solid #dbe5ea;border-radius:10px;background:#fff;padding:9px;cursor:pointer;transition:border-color .18s ease,background-color .18s ease,box-shadow .18s ease,transform .18s ease}.quote-optional-segments label:hover{border-color:#5eead4;box-shadow:0 7px 16px rgb(15 118 110/.08);transform:translateY(-1px)}.quote-optional-segments label.active{border-color:#14b8a6;background:#f0fdfa;box-shadow:0 0 0 2px rgb(20 184 166/.08)}.quote-optional-segments input{position:absolute;opacity:0}.quote-optional-segments>label>svg{width:16px;height:16px;flex:0 0 auto;color:#cbd5e1}.quote-optional-segments label.active>svg{color:#0f766e}.quote-optional-segments label span{display:grid;min-width:0}.quote-optional-segments strong{overflow:hidden;color:#0f172a;font-size:12px;text-overflow:ellipsis;white-space:nowrap}.quote-optional-segments small{margin-top:2px;color:#64748b;font-size:10px;white-space:nowrap}.quote-create-baseline .quote-participation-note{border-radius:8px;background:#fff7ed;padding:8px 10px;color:#9a3412;font-size:12px}
@media(max-width:760px){.quote-optional-segments{grid-template-columns:repeat(2,minmax(0,1fr))}.quote-type-choice{grid-template-columns:1fr}.quote-product-row{grid-template-columns:30px 1fr}.quote-product-row label,.quote-product-assets{grid-column:2}.quote-product-asset-pickers{grid-template-columns:1fr auto}.quote-product-documents{grid-column:1/-1}.quote-remove-product{grid-column:2}.quote-region-badge{right:8px;top:32px}}
@media(max-width:650px){.quote-dialog-backdrop{padding:0}.quote-dialog{max-height:100vh;border-radius:0}.quote-department-choice,.quote-form-grid,.quote-pricing-component-rows{grid-template-columns:1fr}.quote-form-grid label.wide{grid-column:auto}.quote-dialog-actions{position:sticky;bottom:0}.quote-participation-heading{align-items:flex-start;flex-direction:column;gap:3px}}
@media(prefers-reduced-motion:reduce){.quote-icon-button,.quote-primary-button,.quote-secondary-button,.quote-department-choice label,.quote-optional-segments label,.quote-form-grid input,.quote-form-grid select,.quote-form-grid textarea{transition:none}}
.quote-product-components{grid-column:2/-1;min-width:0;margin-top:4px}
.quote-product-list-head>.quote-component-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.quote-product-row .quote-accessory-count{display:flex;align-items:center;gap:6px}
.quote-accessory-count select{border:1px solid #99f6e4;border-radius:7px;background:#fff;padding:6px;color:#0f766e;font-size:12px}
.quote-product-components .quote-pricing-component-rows label{grid-column:auto}
@media(max-width:760px){.quote-product-components{grid-column:1/-1}.quote-product-components .quote-product-list-head{align-items:flex-start;flex-direction:column}.quote-product-components .quote-pricing-component-rows{grid-template-columns:1fr}}
.quote-component-asset{grid-column:1/-1;display:flex;align-items:center;gap:8px;flex-wrap:wrap}.quote-component-asset label{display:flex;max-width:100%;color:#0f766e;cursor:pointer;font-size:12px}.quote-component-asset label span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.quote-component-asset input{position:absolute;width:1px;height:1px;opacity:0}.quote-component-asset button{font-size:12px;color:#0f766e;border:1px solid #99f6e4;border-radius:6px;padding:4px 8px}
.quote-component-asset .quote-component-image-picker{display:flex;align-items:center;gap:6px;border:1px dashed #99f6e4;border-radius:7px;background:#f0fdfa;padding:7px 9px;min-height:32px}.quote-component-image-picker svg{width:15px;height:15px;flex-shrink:0}
.quote-blank-notice,.quote-clone-recap{background:#fffbeb;color:#92400e;font-size:12px;line-height:1.5;overflow-wrap:anywhere}
.quote-blank-notice{grid-column:1/-1;padding:8px 10px;border:1px solid #fde68a;border-radius:8px}
.quote-clone-recap{padding:8px 20px;border-top:1px solid #fde68a;max-height:22vh;overflow:auto}
.quote-clone-recap label{display:flex;align-items:baseline;gap:6px;margin-top:4px;cursor:pointer}
.quote-clone-source{grid-column:1/-1}.quote-clone-source small{color:#64748b}
</style>
