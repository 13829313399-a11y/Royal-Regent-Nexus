<script setup lang="ts">
import ShippingSpacerButton from './ShippingSpacerButton.vue'
import { computed, nextTick, onMounted, ref, useId } from 'vue'
import { ChevronDown, Download, Plus, Trash2 } from '@lucide/vue'
import { draftLoadingSheet, exportW217Draft, getW217Draft, type W217Draft, type W217Header, type W217Line } from '@/api/shippingMail'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { getApiErrorMessage } from '@/lib/http'
import { formatBusinessDate } from '@/lib/dateTime'
import ShippingBrandField from './ShippingBrandField.vue'
import ShippingWeightOptions from './ShippingWeightOptions.vue'
import { useShipmentWeightMapping } from './useShipmentWeightMapping'
import ShippingScheduleRowFeedback from './ShippingScheduleRowFeedback.vue'
import { newId } from './ids'
import { CUBIC_FEET_PER_CBM, roundShippingNumber, shipmentCbm, shippingNumber } from './shipmentNumbers'
import { factoryScheduleLineSource, findLoadingProducts } from './shippingLoadingSources'
import { scheduleRowLookupHint, useFactoryScheduleRowLookup } from './useFactoryScheduleRowLookup'
import { reconcileW217MailLines, w217CartonVolume, w217MailHeaderFields, w217SourceDefaults, w217SourceLine, type W217MailSource, type W217SourceRow } from './w217SourceLines'

type EditableW217Line = W217SourceRow & { editorId: string }

const props = defineProps<{ factoryId: string; exportInToolbar?: boolean }>()
const emit = defineEmits<{ notify: [message: string]; back: []; exported: [] }>()
const draft = ref<{ header: W217Draft['header']; lines: EditableW217Line[] }>()
const loading = ref(true)
const saving = ref(false)
const sourceBusy = ref(false)
const draftReady = computed(() => !!draft.value && !loading.value && !saving.value && !sourceBusy.value)
const missingCartons = computed(() => (draft.value?.lines ?? []).flatMap((line, index) => needsCartonCount(line) ? [index + 1] : []))
const canExport = computed(() => draftReady.value && !missingCartons.value.length && !rowLookup.pending.value && !weightMapping.pending.value)
const productQuery = ref('')
const priorSource = ref<{ lines: EditableW217Line[]; undoHeader?: () => void } | null>(null)
const message = ref('')
const error = ref('')
const w217Form = ref<HTMLFormElement>()
const detailRows = ref<HTMLTableSectionElement>()
const addDetailButton = ref<HTMLButtonElement>()
const headerId = useId()
const headerInputClass = 'h-9 min-w-0 rounded-lg border border-emerald-100 bg-white px-2 text-[12px] text-emerald-950 focus-visible:outline-2 focus-visible:outline-emerald-500'
const manualTitle = ref<string | null>(null)
const tableName = computed({
  get() {
    if (manualTitle.value !== null) return manualTitle.value
    const company = draft.value?.header.transportCompany?.trim()
    return company ? `${company}派3T车出货如下` : ''
  },
  set(value: string) { manualTitle.value = value },
})

function finishTitleEdit() {
  if (!manualTitle.value?.trim()) manualTitle.value = null
}

const weightMapping = useShipmentWeightMapping(() => props.factoryId, () => draft.value?.lines ?? [])
const rowLookup = useFactoryScheduleRowLookup<EditableW217Line>({
  factoryId: () => props.factoryId,
  lines: () => draft.value?.lines ?? [],
  apply(line, row) {
    const mapped = w217SourceLine(factoryScheduleLineSource(row))
    Object.assign(line, mapped, { filingCode: line.filingCode, grossPerCarton: line.grossPerCarton, netPerCarton: line.netPerCarton, boards: line.boards ?? mapped.boards, sourceTotals: mapped.sourceTotals })
    priorSource.value = null
  },
})

const headerFields: { key: Exclude<keyof W217Draft['header'], 'titleEdited'>; label: string; type: 'text' | 'date'; options?: string[] }[] = [
  { key: 'recipient', label: '收件人', type: 'text' },
  { key: 'secondRecipient', label: '第二收件人', type: 'text' },
  { key: 'truckHead', label: '车头注明', type: 'text' },
  { key: 'sheetDate', label: '出货日期', type: 'date' },
  { key: 'transportCompany', label: '运输公司', type: 'text' },
  { key: 'tradeTerm', label: '成交方式', type: 'text', options: ['FOB', 'EXW'] },
  { key: 'preparer', label: '制表人', type: 'text', options: ['农建壮', '谢小美'] },
  { key: 'preparedDate', label: '制表日期', type: 'date' },
]
const identifiers = [
  { key: 'tradingHouse', label: '洋行', width: 'w-[76px]' },
  { key: 'contract', label: '合约', width: 'w-[114px]' },
  { key: 'filingCode', label: '工厂备案货号', width: 'w-[128px]' },
  { key: 'declareCode', label: '出货申报货号', width: 'w-[128px]' },
] as const
const rates = [
  { key: 'grossPerCarton', total: 'grossWeight', label: '每箱毛重' },
  { key: 'netPerCarton', total: 'netWeight', label: '每箱净重' },
  { key: 'cartonVolume', total: 'cbm', label: '每箱体积' },
] as const
const details = [
  { key: 'brand', label: '品牌', width: 'w-[104px]' },
  { key: 'so', label: 'SO', width: 'w-[144px]' },
  { key: 'po', label: 'PO', width: 'w-[100px]' },
  { key: 'shippingNote', label: '船期', width: 'w-[132px]' },
  { key: 'remark', label: '备注', width: 'w-[168px]' },
] as const
const inputClass = 'w-full rounded border border-emerald-100 bg-white px-1.5 h-8 text-emerald-950 focus-visible:outline-2 focus-visible:outline-emerald-500'

function isLookupField(key: (typeof identifiers)[number]['key']) {
  return key === 'contract' || key === 'filingCode'
}

function emptyLine(): EditableW217Line {
  return {
    editorId: newId(), tradingHouse: '', contract: '', filingCode: '', declareCode: '', piecesPerCarton: null, quantity: null,
    cartons: null, boards: null, country: '', grossPerCarton: null, netPerCarton: null, cartonVolume: null,
    brand: '', so: '', po: '', shippingNote: '', remark: '',
  }
}

function isEmptyLine(line: W217Line) {
  return Object.entries(line).every(([field, value]) => field === 'editorId' || field === 'blankAfter' || value == null || (typeof value === 'string' && !value.trim()))
}

function trimTrailingEmptyLines<T extends W217Line>(lines: T[]) {
  let end = lines.length
  while (end > 0 && isEmptyLine(lines[end - 1]!)) end -= 1
  return lines.slice(0, end)
}

function toggleSpacer(line: EditableW217Line) {
  line.blankAfter = !line.blankAfter
  priorSource.value = null
}

async function addLine() {
  if (!draft.value) return
  priorSource.value = null
  const index = draft.value.lines.push(emptyLine()) - 1
  await nextTick()
  detailRows.value?.querySelectorAll('tr[data-shipping-detail]')[index]?.querySelector('input')?.focus()
}

async function removeLine(index: number) {
  if (!draft.value) return
  priorSource.value = null
  draft.value.lines.splice(index, 1)
  const adjacentIndex = Math.min(index, draft.value.lines.length - 1)
  await nextTick()
  const adjacent = detailRows.value?.querySelectorAll('tr[data-shipping-detail]')[adjacentIndex]?.querySelector<HTMLButtonElement>('button[title="删除明细"]')
  const focusTarget = adjacent ?? addDetailButton.value
  focusTarget?.focus()
}

function inputNumber(event: Event) {
  return shippingNumber((event.target as HTMLInputElement).value)
}

function needsCartonCount(line: W217SourceRow) {
  return !!line.sourceTotals && (line.cartons === null || !Number.isInteger(line.cartons) || line.cartons <= 0)
}

function setCartons(line: EditableW217Line, event: Event) {
  line.cartons = inputNumber(event)
  const sourceTotals = line.sourceTotals
  if (!sourceTotals) return
  if (sourceTotals.cbm !== null) line.cartonVolume = w217CartonVolume(sourceTotals, needsCartonCount(line) ? null : line.cartons)
}

function setRate(line: EditableW217Line, field: (typeof rates)[number], event: Event) {
  line[field.key] = inputNumber(event)
  if (field.key !== 'cartonVolume') weightMapping.manual(line)
  if (line.sourceTotals) line.sourceTotals[field.total] = null
}

function importHeader(header: W217Header, source: W217MailSource['header']) {
  const fields = w217MailHeaderFields(source)
  const undo: Array<() => void> = []
  function setField<K extends keyof typeof fields>(key: K, value: W217Header[K]) {
    const previous = header[key]
    if (!value || previous === value) return
    header[key] = value
    undo.push(() => {
      if (header[key] === value) header[key] = previous
    })
  }
  for (const key of Object.keys(fields) as (keyof typeof fields)[]) setField(key, fields[key])
  const previousTitle = manualTitle.value
  const importedCompany = header.transportCompany
  manualTitle.value = null
  return () => {
    if (manualTitle.value === null && header.transportCompany === importedCompany) manualTitle.value = previousTitle
    undo.forEach(restore => restore())
  }
}

function applySource(lines: W217SourceRow[], mailHeader?: W217MailSource['header']) {
  const current = draft.value
  if (!current) return
  const sourceName = mailHeader ? '邮件信息资料' : '货号搜索'
  const incoming = lines.filter(line => !isEmptyLine(line)).map(line => ({ ...line, editorId: newId() }))
  if (!incoming.length) {
    error.value = `${sourceName}没有可带入的出货明细。`
    return
  }
  priorSource.value = {
    lines: current.lines,
    undoHeader: mailHeader ? importHeader(current.header, mailHeader) : undefined,
  }
  const existing = mailHeader ? [] : trimTrailingEmptyLines(current.lines)
  current.lines = [...existing, ...incoming]
  error.value = ''
  message.value = mailHeader
    ? `已从邮件信息资料带入表头和 ${incoming.length} 行明细。`
    : `已从货号搜索带入 ${incoming.length} 行明细。`
}

function undoSource() {
  if (!draft.value || !priorSource.value) return
  draft.value.lines = priorSource.value.lines
  priorSource.value.undoHeader?.()
  priorSource.value = null
  error.value = ''
  message.value = '已撤销本次带入。'
}

function productKey(line: W217Line) {
  return `${line.contract.trim().toLowerCase()}|${line.filingCode.trim()}`
}

async function addProductMatches() {
  const query = productQuery.value.trim()
  if (!query || !draftReady.value || !draft.value) return
  sourceBusy.value = true
  message.value = error.value = ''
  try {
    const products = await findLoadingProducts(props.factoryId, query)
    if (!products.length) {
      error.value = '未找到匹配的合同号或备案货号。'
      return
    }
    const existing = new Set(draft.value.lines.map(productKey))
    const added: W217SourceRow[] = []
    for (const product of products) {
      const line = w217SourceLine({ ...product })
      const key = productKey(line)
      if (!line.filingCode || existing.has(key)) continue
      existing.add(key)
      added.push(line)
    }
    if (added.length) applySource(added)
    else message.value = '匹配的货号已在明细中。'
  } catch (failure) {
    error.value = `搜索出货明细失败：${getApiErrorMessage(failure)}`
  } finally {
    sourceBusy.value = false
  }
}

async function importMailDetails(source: W217MailSource) {
  if (!draftReady.value) {
    error.value = '请等当前 W217 操作完成后再次导入。'
    return
  }
  sourceBusy.value = true
  message.value = error.value = ''
  try {
    const defaults = w217SourceDefaults(source.header)
    let lines = source.lines.map(line => w217SourceLine(line, defaults))
    const contracts = new Set(lines.map(line => line.contract).filter(Boolean))
    if (source.taskId && contracts.size <= 1) {
      try {
        const scheduled = await draftLoadingSheet(props.factoryId, source.taskId)
        const current = w217SourceDefaults({ ...scheduled.header })
        const scheduledLines = scheduled.lines.map(line => {
          const mapped = w217SourceLine({ ...line }, { ...current, po: '' })
          return { ...mapped, contract: line.source?.contract ?? mapped.contract }
        })
        lines = reconcileW217MailLines(lines, scheduledLines)
      } catch {
        // Keep the lines already validated through the shared mail source.
      }
    }
    applySource(lines, source.header)
  } catch (failure) {
    error.value = `导入邮件明细失败：${getApiErrorMessage(failure)}`
  } finally {
    sourceBusy.value = false
  }
}

const calculated = computed(() => (draft.value?.lines ?? []).map(line => {
  const cartons = needsCartonCount(line) ? null : roundShippingNumber(line.cartons)
  const multiply = (rate: number | null) => cartons !== null && rate !== null ? cartons * rate : null
  const wholeWeight = (rate: number | null) => {
    const amount = multiply(rate)
    // Match the Excel formula when a binary product is just below a decimal half.
    return amount === null ? null : roundShippingNumber(Number(amount.toFixed(12)))
  }
  return {
    quantity: line.piecesPerCarton === null ? line.quantity : multiply(line.piecesPerCarton),
    cartons, boards: line.boards, gross: wholeWeight(line.grossPerCarton), net: wholeWeight(line.netPerCarton),
    cbm: shipmentCbm(cartons, line.cartonVolume),
  }
}))
const emptyTotals = { quantity: 0, cartons: 0, boards: 0, gross: 0, net: 0, cbm: 0 }
const totals = computed(() => calculated.value.reduce<typeof emptyTotals>((sum, row) => ({
  quantity: sum.quantity + (row.quantity ?? 0), cartons: sum.cartons + (row.cartons ?? 0),
  boards: sum.boards + (row.boards ?? 0), gross: sum.gross + (row.gross ?? 0),
  net: sum.net + (row.net ?? 0), cbm: sum.cbm + (row.cbm ?? 0),
}), emptyTotals))

onMounted(async () => {
  try {
    const { header } = await getW217Draft(props.factoryId)
    const savedTitle = header.title.trim()
    // Earlier exports used the same ending without “派”.
    const generatedTitle = /^(.*?)派?3T车出货如下$/.exec(savedTitle)
    const wasEdited = header.titleEdited ?? (!!savedTitle && !generatedTitle)
    manualTitle.value = wasEdited && savedTitle ? header.title : null
    const previousCompany = !wasEdited ? generatedTitle?.[1]?.trim() : ''
    draft.value = {
      header: {
        ...header,
        preparedDate: formatBusinessDate(new Date().toISOString()),
        brand: header.brand ?? '',
        transportCompany: header.transportCompany?.trim() || previousCompany || '',
      },
      lines: [emptyLine()],
    }
  } catch (failure) {
    error.value = getApiErrorMessage(failure)
  } finally {
    loading.value = false
  }
})

async function save() {
  if (!draft.value || !canExport.value) return
  saving.value = true
  message.value = error.value = ''
  try {
    const { header, lines } = draft.value
    finishTitleEdit()
    if (!header.truckHead.replace(/\s+/g, '').replace(/车+$/, '')) {
      error.value = '请填写车头注明后再生成 W 车出货单'
      return
    }
    const { blob, filename } = await exportW217Draft(props.factoryId, {
      header: {
        ...header,
        transportCompany: header.transportCompany?.trim() ?? '',
        title: tableName.value,
        titleEdited: manualTitle.value !== null,
        sheetDate: header.sheetDate || null,
        preparedDate: header.preparedDate || null,
      },
      lines: trimTrailingEmptyLines(lines.map(({ editorId, sourceTotals, ...line }) => line)),
    })
    priorSource.value = null
    emit('exported')
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    link.click()
    URL.revokeObjectURL(url)
    message.value = `${filename} 已保存并下载`
    emit('notify', message.value)
  } catch (failure) {
    error.value = getApiErrorMessage(failure)
  } finally {
    saving.value = false
  }
}

function requestExport() {
  if (canExport.value) w217Form.value?.requestSubmit()
}

defineExpose({ canExport, exporting: saving, requestExport, importMailDetails })
</script>

<template>
  <form ref="w217Form" class="overflow-hidden rounded-xl border border-emerald-100 bg-white" aria-label="W 车出货表" @submit.prevent="save">
    <div class="flex flex-wrap items-center justify-between gap-3 border-b border-emerald-100 bg-emerald-50/60 px-4 py-3">
      <h2 class="text-sm font-bold text-emerald-950">W 车出货单</h2>
      <div class="flex flex-wrap items-center gap-2">
        <button type="button" class="h-9 rounded-lg px-2 text-[12px] font-semibold text-emerald-800 hover:underline" @click="emit('back')">返回工厂排期单</button>
        <button v-if="!exportInToolbar" type="submit" class="inline-flex h-9 items-center gap-1.5 rounded-lg bg-emerald-700 px-3 text-[12px] font-semibold text-white hover:bg-emerald-800 disabled:opacity-60" :disabled="!canExport">
          <Download class="size-3.5" aria-hidden="true" />{{ saving ? '保存中…' : '保存并下载' }}
        </button>
      </div>
    </div>
    <p v-if="error" class="px-4 pt-3 text-[12px] font-medium text-rose-700" role="alert">{{ error }}</p>
    <p v-else-if="sourceBusy || message || !draft" class="px-4 pt-3 text-[12px] text-emerald-800" role="status">{{ sourceBusy ? '正在读取出货资料…' : message || '正在读取 W217 车出货表…' }}</p>
    <fieldset v-if="draft" class="min-w-0" :disabled="saving || sourceBusy">
      <div class="grid gap-3 px-4 py-4 sm:grid-cols-2 xl:grid-cols-4">
        <div v-for="field in headerFields" :key="field.key" class="grid min-w-0 gap-1 text-[11px] text-slate-600">
          <label :for="`${headerId}-${field.key}`">{{ field.label }}</label>
          <div class="relative min-w-0">
            <input :id="`${headerId}-${field.key}`" v-model="draft.header[field.key]" :type="field.type" :class="[headerInputClass, 'block w-full', { 'pr-10': field.options }]">
            <DropdownMenu v-if="field.options">
              <DropdownMenuTrigger as-child>
                <button type="button" :aria-label="`选择${field.label}`" class="absolute inset-y-px right-px inline-flex w-8 items-center justify-center rounded-r-lg border-l border-emerald-100 text-emerald-800 hover:bg-emerald-50 focus-visible:ring-2 focus-visible:ring-emerald-400">
                  <ChevronDown class="size-4" aria-hidden="true" />
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" :side-offset="4" :aria-label="`${field.label}选项`" class="rounded-lg border border-emerald-100 bg-white">
                <DropdownMenuItem v-for="option in field.options" :key="option" class="text-[12px]" @select="draft.header[field.key] = option">{{ option }}</DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </div>
        <ShippingBrandField v-model="draft.header.brand" :factory-id="factoryId" class="xl:col-span-2" />
        <div class="grid min-w-0 gap-1 text-[11px] text-slate-600 xl:col-span-2">
          <label :for="`${headerId}-title`">表格名称</label>
          <input :id="`${headerId}-title`" v-model="tableName" type="text" placeholder="可手填，留空按运输公司生成" :class="headerInputClass" @blur="finishTitleEdit">
        </div>
      </div>
      <div class="flex flex-wrap items-center justify-end gap-2 border-t border-emerald-100 px-4 py-2.5" role="group" aria-label="W217 明细来源">
        <p class="mr-auto text-[11px] text-slate-500">{{ scheduleRowLookupHint }}</p>
        <input v-model="productQuery" type="search" aria-label="搜索 W217 合同号或备案货号" placeholder="合同号 / 备案货号" class="h-9 w-[180px] max-w-full rounded-lg border border-emerald-200 bg-white px-2.5 text-[12px]" @keydown.enter.prevent="addProductMatches">
        <button type="button" :disabled="!productQuery.trim()" class="h-9 rounded-lg bg-emerald-700 px-3 text-[12px] font-semibold text-white disabled:opacity-40" @click="addProductMatches">搜索并添加</button>
        <button v-if="exportInToolbar" type="button" :disabled="!canExport" class="inline-flex h-9 items-center gap-1.5 rounded-lg bg-emerald-700 px-3 text-[12px] font-semibold text-white hover:bg-emerald-800 focus-visible:outline-2 focus-visible:outline-emerald-500 disabled:opacity-60" @click="requestExport">
          <Download class="size-3.5" aria-hidden="true" />{{ saving ? '导出中…' : '导出W车' }}
        </button>
        <button v-if="priorSource" type="button" class="h-9 px-2 text-[12px] text-emerald-800 hover:underline" @click="undoSource">撤销带入</button>
      </div>
      <p v-if="missingCartons.length" class="px-4 pb-2 text-[12px] text-amber-800" role="alert">
        第 {{ missingCartons.join('、') }} 行缺少实箱数。请填写正整数箱数，系统会按每箱重量计算毛重和净重，并换算体积，再生成出货单。
      </p>
      <div class="overflow-x-auto border-t border-emerald-100 focus-visible:outline-2 focus-visible:outline-emerald-500" tabindex="0" role="region" aria-label="W217 出货明细">
        <p v-if="weightMapping.incomplete.value" class="px-2 py-1 text-[11px] text-amber-800">部分货号映射未能读取。<button type="button" class="underline" :disabled="weightMapping.pending.value" @click="weightMapping.retry">重新读取</button></p>
        <table class="w-full min-w-[1790px] table-fixed text-[11px] text-emerald-950">
          <thead class="bg-emerald-50 text-left text-emerald-900">
            <tr class="*:py-2 *:font-semibold">
              <th scope="col" class="w-[72px] px-2 py-2 text-left">分隔</th>
              <th scope="col" class="w-10 px-1.5">序号</th>
              <th v-for="field in identifiers" :key="field.key" scope="col" class="px-1.5" :class="field.width">{{ field.label }}</th>
              <th scope="col" class="w-20 px-2.5 text-right">每箱件数</th>
              <th scope="col" class="w-[78px] px-2.5 text-right">数量</th>
              <th scope="col" class="w-[60px] px-2.5 text-right">箱数</th>
              <th scope="col" class="w-[58px] px-2.5 text-right">毛重</th>
              <th scope="col" class="w-[58px] px-2.5 text-right">净重</th>
              <th scope="col" class="w-[66px] px-2.5 text-right">CBM</th>
              <th scope="col" class="w-[72px] px-1.5">出口国家</th>
              <th v-for="field in rates" :key="field.key" scope="col" class="w-[72px] px-1.5">{{ field.label }}{{ field.key === 'cartonVolume' ? ' (ft³)' : '' }}</th>
              <th v-for="field in details" :key="field.key" scope="col" class="px-1.5" :class="field.width">{{ field.label }}</th>
              <th scope="col" class="w-[60px] px-2.5 text-right">板数</th>
              <th scope="col" class="w-11 px-1.5 text-center">操作</th>
            </tr>
          </thead>
          <tbody ref="detailRows" class="divide-y divide-emerald-100
            [&_output]:flex [&_output]:h-8 [&_output]:items-center [&_output]:justify-end
            [&_output]:rounded [&_output]:bg-slate-50 [&_output]:px-1.5 [&_output]:tabular-nums
            [&_output]:ring-1 [&_output]:ring-inset [&_output]:ring-emerald-100
            [&_output:empty]:bg-transparent [&_output:empty]:ring-0" @input="priorSource = null">
            <tr v-if="!draft.lines.length">
              <td colspan="23" class="px-3 py-4 text-slate-500">暂无明细</td>
            </tr>
            <template v-for="(line, index) in draft.lines" :key="line.editorId">
              <tr data-shipping-detail class="align-top *:px-1 *:py-1.5 odd:bg-emerald-50/25">
                <td class="px-1 py-1 text-center"><ShippingSpacerButton :row-number="index + 1" :active="line.blankAfter" @toggle="toggleSpacer(line)" /></td>
                <th scope="row" class="text-center font-medium tabular-nums"><span class="block py-2">{{ index + 1 }}</span></th>
                <td v-for="field in identifiers" :key="field.key">
                  <input v-model="line[field.key]" :aria-label="`第${index + 1}行${field.label}`" :class="inputClass"
                    @input="isLookupField(field.key) && rowLookup.clear(line)" @change="isLookupField(field.key) && rowLookup.match(line)"
                    @keydown.enter="isLookupField(field.key) && rowLookup.enter($event, line)">
                  <ShippingScheduleRowFeedback v-if="field.key === 'filingCode'" :feedback="rowLookup.feedback(line)" :row-number="index + 1" @choose="rowLookup.choose(line, $event)" />
                  <ShippingWeightOptions v-if="field.key === 'filingCode'" :key="line.filingCode" :options="weightMapping.options(line)" :unmatched="weightMapping.unmatched(line)" :row-number="index + 1" @choose="weightMapping.choose(line, $event)" />
                </td>
                <td>
                  <input :value="line.piecesPerCarton" type="number" min="0" step="1" :aria-label="`第${index + 1}行每箱件数`" :class="inputClass" class="text-right tabular-nums" @input="line.piecesPerCarton = inputNumber($event)">
                </td>
                <td>
                  <input v-if="line.piecesPerCarton === null" :value="line.quantity" type="number" min="0" step="1" :aria-label="`第${index + 1}行数量`" :class="inputClass" class="text-right tabular-nums" @input="line.quantity = inputNumber($event)">
                  <output v-else :aria-label="`第${index + 1}行数量`" title="箱数 × 每箱件数">{{ calculated[index]?.quantity }}</output>
                </td>
                <td><input :value="line.cartons" type="number" :min="line.sourceTotals ? 1 : 0" step="1" :aria-label="`第${index + 1}行箱数`" :aria-invalid="needsCartonCount(line) ? 'true' : undefined" :class="inputClass" class="text-right tabular-nums" @input="setCartons(line, $event)"></td>
                <td><output :aria-label="`第${index + 1}行毛重`" title="箱数 × 每箱毛重，四舍五入取整">{{ calculated[index]?.gross }}</output></td>
                <td><output :aria-label="`第${index + 1}行净重`" title="箱数 × 每箱净重，四舍五入取整">{{ calculated[index]?.net }}</output></td>
                <td><output :aria-label="`第${index + 1}行CBM`" :title="`箱数 ×（每箱体积 ÷ ${CUBIC_FEET_PER_CBM}）`">{{ calculated[index]?.cbm?.toFixed(2) }}</output></td>
                <td><input v-model="line.country" :aria-label="`第${index + 1}行出口国家`" :class="inputClass"></td>
                <td v-for="field in rates" :key="field.key"><input :value="line[field.key]" type="number" min="0" step="any" :aria-label="`第${index + 1}行${field.label}`" :class="inputClass" @input="setRate(line, field, $event)"></td>
                <td v-for="field in details" :key="field.key"><input v-model="line[field.key]" :aria-label="`第${index + 1}行${field.label}`" :class="inputClass"></td>
                <td><input :value="line.boards" type="number" min="0" step="any" :aria-label="`第${index + 1}行板数`" :class="inputClass" class="text-right tabular-nums" @input="line.boards = inputNumber($event)"></td>
                <td class="text-center">
                  <button type="button" :aria-label="`删除第 ${index + 1} 行明细`" title="删除明细" class="inline-flex size-8 items-center justify-center rounded text-rose-600 hover:bg-rose-50 hover:text-rose-800 focus-visible:outline-2 focus-visible:outline-rose-500" @click="removeLine(index)">
                    <Trash2 class="size-4" aria-hidden="true" />
                  </button>
                </td>
              </tr>
              <tr v-if="line.blankAfter" aria-label="空白分隔行"><td colspan="23" class="h-6 bg-white"></td></tr>
            </template>
          </tbody>
          <tfoot class="bg-emerald-50 font-semibold tabular-nums">
            <tr class="*:px-2.5 *:py-2 text-right">
              <th scope="row" colspan="7" class="text-left">合计</th>
              <td>{{ totals.quantity }}</td><td>{{ totals.cartons }}</td>
              <td>{{ totals.gross }}</td><td>{{ totals.net }}</td><td>{{ totals.cbm.toFixed(2) }}</td>
              <td colspan="9" /><td>{{ totals.boards }}</td><td />
            </tr>
          </tfoot>
        </table>
      </div>
      <div class="border-t border-emerald-100 px-3 py-2.5">
        <button ref="addDetailButton" type="button" class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-emerald-200 bg-white px-3 text-[12px] font-semibold text-emerald-800 hover:bg-emerald-50 focus-visible:outline-2 focus-visible:outline-emerald-500" @click="addLine">
          <Plus class="size-3.5" aria-hidden="true" />添加明细
        </button>
      </div>
    </fieldset>
  </form>
</template>
