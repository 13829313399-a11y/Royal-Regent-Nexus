<script setup lang="ts">
import ShippingSpacerButton from './ShippingSpacerButton.vue'
import { newId } from './ids'
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { Check, ChevronDown, Download, Plus, Trash2 } from '@lucide/vue'
import { isAxiosError } from 'axios'
import { getApiErrorMessage } from '@/lib/http'
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuGroup, DropdownMenuItem, DropdownMenuLabel, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import {
  draftSupplementSheet,
  exportSupplementSheet,
  deleteGeneratedDoc,
  downloadGeneratedDoc,
  importSupplementTruckSource,
  listSupplementTruckSources,
  getLoadingSheet,
  listGeneratedDocs,
  listLoadingSheets,
  openGeneratedDoc,
  type GeneratedDoc,
  type LoadingSheetRecord,
  type SupplementDraft,
  type SupplementLine,
  type SupplementTruckSource,
  type WorkbookPreviewSheet,
} from '@/api/shippingMail'
import type { LoadingSheetDetail } from '@/api/shippingMail'
import { filingCodeFilename } from './contracts'
import ShippingWorkbookPreviewModal from './ShippingWorkbookPreviewModal.vue'

const props = defineProps<{ factoryId: string }>()
const emit = defineEmits<{ notify: [message: string]; back: [] }>()

const sheets = ref<LoadingSheetRecord[]>([])
const truckSheets = ref<SupplementTruckSource[]>([])
const sourceListError = ref('')
let importVersion = 0
let importedSource = ''
const LAST_TASK_KEY = `shipping-supplement-last-task:${props.factoryId}`
const LAST_SOURCE_KEY = `shipping-supplement-last-source:${props.factoryId}`
const selectedSheetId = ref('')
const sheetSearch = ref('')
const generatedDocs = ref<GeneratedDoc[]>([])
const generatedSearch = ref('')
const generatedViewed = ref<Record<string, string>>({})
const generatedDeleteArmed = ref(false)
const selectedGenerated = ref<string[]>([])
const draft = ref<SupplementDraft | null>(null)
const loading = ref(false)
const exporting = ref(false)
const message = ref('')
const previewState = ref<{ doc: GeneratedDoc; filename: string; path: string; sheets: WorkbookPreviewSheet[] } | null>(null)

const sourceGroups = computed(() => {
  const cabinets = sheets.value.map(sheet => ({
    key: `dk:${sheet.id}`, filename: sheet.filename, created: sheet.createdAt || '',
    codes: [sheet.contractNo, ...(sheet.filingCodes ?? []), sheet.soNo], detail: sheet.contractNo,
  }))
  const trucks = truckSheets.value.map(sheet => ({
    key: `truck:${sheet.id}`, kind: sheet.kind, filename: sheet.filename, created: sheet.createdAt,
    codes: [...sheet.contractNos, ...sheet.filingCodes, ...sheet.soNos, sheet.vehicle],
    detail: sheet.contractNos[0] || sheet.soNos[0] || sheet.vehicle,
  }))
  return [
    { type: 'dk', label: 'DK柜货单', options: cabinets },
    { type: 'truck', label: 'SO 出货单 · W217 车', options: trucks.filter(sheet => sheet.kind === 'w217') },
    { type: 'truck', label: '车的出货单 · 盐田散货 W 车', options: trucks.filter(sheet => sheet.kind === 'bulk') },
  ]
})

const selectedSource = computed(() => sourceGroups.value.flatMap(group => group.options)
  .find(sheet => sheet.key === selectedSheetId.value))

const sourceMenus = computed(() => {
  const query = sheetSearch.value.trim().toLowerCase()
  return [{ type: 'dk', label: 'DK柜货单' }, { type: 'truck', label: 'W车单' }].map(menu => ({
    ...menu,
    groups: sourceGroups.value.filter(group => group.type === menu.type).map(group => ({
      ...group, options: group.options.filter(sheet => [sheet.filename, ...sheet.codes].join(' ').toLowerCase().includes(query)),
    })).filter(group => group.options.length),
  }))
})

const filteredGenerated = computed(() => {
  const query = generatedSearch.value.trim().toLowerCase()
  return query ? generatedDocs.value.filter((doc) => doc.filename.toLowerCase().includes(query)) : generatedDocs.value
})

const totals = computed(() => {
  const sum = (key: keyof SupplementLine) => (draft.value?.lines ?? [])
    .reduce((total, line) => total + (Number(line[key]) || 0), 0)
  const gw = sum('gw')
  const tare = sum('tare')
  return { ctns: sum('ctns'), pallet: sum('pallet'), qty: sum('qty'), cbm: sum('cbm'), gw, tare, vgm: gw + tare }
})

const summary = computed(() => {
  const map = new Map<string, { itemNo: string; salesConf: string; pcs: number; ctns: number }>()
  for (const line of draft.value?.lines ?? []) {
    const key = JSON.stringify([line.itemNo, line.salesConf])
    const entry = map.get(key) ?? { itemNo: line.itemNo, salesConf: line.salesConf, pcs: 0, ctns: 0 }
    entry.pcs += Number(line.qty) || 0
    entry.ctns += Number(line.ctns) || 0
    map.set(key, entry)
  }
  return [...map.values()]
})

async function loadSheets() {
  const [cabinets, trucks] = await Promise.allSettled([
    listLoadingSheets(props.factoryId, 'dk'), listSupplementTruckSources(props.factoryId),
  ])
  const errors = []
  if (cabinets.status === 'fulfilled') {
    sheets.value = [...cabinets.value].sort((a, b) => String(b.createdAt || '').localeCompare(String(a.createdAt || '')))
  } else errors.push(`读取柜货单失败：${getApiErrorMessage(cabinets.reason)}`)
  if (trucks.status === 'fulfilled') truckSheets.value = trucks.value
  else errors.push(`读取 W 车出货单失败：${getApiErrorMessage(trucks.reason)}`)
  sourceListError.value = errors.join('；')
}

function generatedKey(id: string) {
  return `supplement-generated-viewed:${props.factoryId}:${id}`
}

function isGeneratedUnread(doc: GeneratedDoc) {
  return generatedViewed.value[doc.id] !== doc.created_at
}

function markGeneratedViewed(doc: GeneratedDoc) {
  window.localStorage.setItem(generatedKey(doc.id), doc.created_at)
  generatedViewed.value = { ...generatedViewed.value, [doc.id]: doc.created_at }
}

async function loadGeneratedDocs() {
  try {
    generatedDocs.value = await listGeneratedDocs(props.factoryId, 'supplement')
    const cutoff = Date.now() - 30 * 60 * 1000
    for (const doc of generatedDocs.value) {
      if (!window.localStorage.getItem(generatedKey(doc.id)) && Date.parse(doc.created_at || '') < cutoff) {
        window.localStorage.setItem(generatedKey(doc.id), doc.created_at)
      }
    }
    generatedViewed.value = Object.fromEntries(generatedDocs.value.map((doc) => [doc.id, window.localStorage.getItem(generatedKey(doc.id)) || '']))
    selectedGenerated.value = selectedGenerated.value.filter((id) => generatedDocs.value.some((doc) => doc.id === id))
  } catch {
    generatedDocs.value = []
  }
}

function toggleGenerated(doc: GeneratedDoc) {
  selectedGenerated.value = selectedGenerated.value.includes(doc.id)
    ? selectedGenerated.value.filter((id) => id !== doc.id)
    : [...selectedGenerated.value, doc.id]
}

async function removeSelectedGenerated() {
  if (!selectedGenerated.value.length) return
  for (const id of [...selectedGenerated.value]) {
    try { await deleteGeneratedDoc(props.factoryId, id) } catch { /* continue */ }
  }
  selectedGenerated.value = []
  await loadGeneratedDocs()
}

async function removeAllGenerated() {
  if (!generatedDocs.value.length) return
  if (!generatedDeleteArmed.value) {
    generatedDeleteArmed.value = true
    window.setTimeout(() => { generatedDeleteArmed.value = false }, 5000)
    return
  }
  for (const doc of [...generatedDocs.value]) {
    try { await deleteGeneratedDoc(props.factoryId, doc.id) } catch { /* continue */ }
  }
  generatedDeleteArmed.value = false
  await loadGeneratedDocs()
}

async function downloadGenerated(doc: GeneratedDoc) {
  try {
    const blob = await downloadGeneratedDoc(props.factoryId, doc.id)
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = doc.filename
    link.click()
    URL.revokeObjectURL(url)
    emit('notify', `已下载 ${doc.filename}，并按月存入 D:\\导入文件\\补料单`)
  } catch (error) {
    message.value = `下载失败：${getApiErrorMessage(error)}`
  }
}

async function openGenerated(doc: GeneratedDoc) {
  markGeneratedViewed(doc)
  message.value = ''
  try {
    const result = await openGeneratedDoc(props.factoryId, doc.id)
    emit('notify', result.opened ? `已在 WPS 打开 ${doc.filename}` : `已保存 ${result.path}`)
  } catch (error) {
    message.value = `打开失败：${getApiErrorMessage(error)}`
  }
}

async function removeGenerated(doc: GeneratedDoc) {
  try {
    await deleteGeneratedDoc(props.factoryId, doc.id)
    await loadGeneratedDocs()
  } catch (error) {
    message.value = `删除失败：${getApiErrorMessage(error)}`
  }
}

async function loadSheet(key: string) {
  selectedSheetId.value = key
  const version = ++importVersion
  message.value = ''
  loading.value = true
  try {
    const id = key.slice(key.indexOf(':') + 1)
    const next = key.startsWith('dk:')
      ? await importCabinet(await getLoadingSheet(props.factoryId, id))
      : await importSupplementTruckSource(props.factoryId, id)
    if (version !== importVersion) return
    draft.value = next
    importedSource = key
    window.localStorage.setItem(LAST_SOURCE_KEY, key)
    emit('notify', `已从 ${selectedSource.value?.filename || '出货单'} 导入补料单。`)
  } catch (error) {
    if (version !== importVersion) return
    selectedSheetId.value = importedSource
    message.value = `导入出货单失败：${getApiErrorMessage(error)}`
    if (isAxiosError(error) && [404, 409].includes(error.response?.status ?? 0)) await loadSheets()
  } finally {
    if (version === importVersion) loading.value = false
  }
}

async function importCabinet(detail: LoadingSheetDetail) {
  if (!detail.task_id) throw new Error('该柜货单没有关联船务排期，无法导入')
  const base = await draftSupplementSheet(props.factoryId, detail.task_id)
  base.header.to = detail.header.consignee || base.header.to
  base.header.vessel = detail.header.vessel || base.header.vessel
  base.header.portOfLoading = detail.header.originPort || base.header.portOfLoading
  base.header.portOfDischarge = detail.header.destinationCountry || base.header.portOfDischarge
  const exportCountry = String(detail.header.destinationCountry || '').trim()
  if (exportCountry) base.header.customerMarket = exportCountry
  base.header.receipt = '中国'
  base.header.etd = detail.sheetDate || base.header.etd
  base.header.date = detail.sheetDate || base.header.date
  const contracts = [...new Set([
    String(detail.header.contractNo || '').trim(),
    ...(detail.lines ?? []).map((line) => String(line.contract || '').trim()),
  ].filter(Boolean))]
  if (contracts.length) base.header.invoice = contracts.join(' / ')
  base.lines = detail.lines.map((line) => ({
    id: newId(),
    blankAfter: line.blankAfter,
    mixNo: '',
    containerNo: detail.header.containerNo || '',
    sealNo: detail.header.sealNo || '',
    size: detail.header.containerType || '',
    itemNo: line.filingCode || line.declareCode || '',
    description: line.description || '',
    salesConf: line.contract || '',
    po: line.cartonMark || '',
    ctns: line.cartons ?? null,
    pallet: '',
    qty: line.quantity ?? null,
    booking: detail.header.soNo || '',
    deliveryDate: detail.sheetDate || '',
    cbmPerCarton: line.cbm && line.cartons ? Number(line.cbm) / Number(line.cartons) : null,
    cbm: line.cbm ?? null,
    gwPerCarton: line.grossWeight && line.cartons ? Number(line.grossWeight) / Number(line.cartons) : null,
    gw: line.grossWeight ?? null,
    pack: line.coefficient != null ? String(line.coefficient) : '',
    tare: 0,
    vgm: line.grossWeight ?? null,
  }))
  return base
}

function updateCartonTotals(line: SupplementLine) {
  if (line.cbmPerCarton != null && line.ctns != null) {
    line.cbm = Math.round(line.ctns * line.cbmPerCarton * 1000) / 1000
  }
  if (line.gwPerCarton != null && line.ctns != null) {
    line.gw = Math.round(line.ctns * line.gwPerCarton * 1000) / 1000
  }
  updateVgm(line)
}

function updateVgm(line: SupplementLine) {
  line.vgm = (Number(line.gw) || 0) + (Number(line.tare) || 0)
}

function addLine() {
  if (!draft.value) return
  draft.value.lines.push({
    id: newId(), mixNo: '', containerNo: '', sealNo: '', size: draft.value.lines[0]?.size ?? '',
    itemNo: '', description: '', salesConf: '', po: '', ctns: null, pallet: '', qty: null,
    booking: '', deliveryDate: '', cbmPerCarton: null, cbm: null, gwPerCarton: null, gw: null,
    pack: '', tare: null, vgm: null,
  })
}

async function download() {
  if (!draft.value) return
  exporting.value = true
  try {
    const blob = await exportSupplementSheet(props.factoryId, draft.value)
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filingCodeFilename(draft.value.lines, '.xlsx', '补料单')
    link.click()
    URL.revokeObjectURL(url)
    await loadGeneratedDocs()
    emit('notify', '补料单已生成并下载，并按月存入 D:\\导入文件\\补料单。')
  } catch (error) {
    message.value = `导出失败：${getApiErrorMessage(error)}`
  } finally {
    exporting.value = false
  }
}

onMounted(async () => {
  await Promise.all([loadSheets(), loadGeneratedDocs()])
  if (importVersion) return
  const source = window.localStorage.getItem(LAST_SOURCE_KEY)
  if (source) {
    if (sourceGroups.value.some(group => group.options.some(sheet => sheet.key === source))) {
      await loadSheet(source)
    }
    return
  }
  const lastTask = window.localStorage.getItem(LAST_TASK_KEY)
  if (!lastTask) return
  const version = ++importVersion
  loading.value = true
  try {
    const previous = await draftSupplementSheet(props.factoryId, lastTask)
    if (version === importVersion) draft.value = previous
  } catch (error) {
    if (version === importVersion) message.value = `生成补料单失败：${getApiErrorMessage(error)}`
  } finally {
    if (version === importVersion) loading.value = false
  }
})
onBeforeUnmount(() => { importVersion++ })
</script>

<template>
  <section class="space-y-4" aria-label="补料单">
    <div class="rounded-xl border border-emerald-100/80 bg-gradient-to-b from-white to-emerald-50/50 p-4">
      <div class="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 class="text-[16px] font-bold text-emerald-950">补料单 / SHIPMENT ADVICE</h2>
          <p class="mt-0.5 text-[11px] text-slate-500">选择已导出的柜货单或 W 车出货单，核对明细后导出补料单。</p>
        </div>
        <div class="flex items-center gap-3">
          <button type="button" class="text-[13px] font-semibold text-emerald-800 hover:underline" @click="emit('back')">← 返回工厂排期单</button>
        </div>
      </div>
      <div class="mt-3 flex flex-wrap items-center gap-2">
        <input v-model="sheetSearch" type="search" placeholder="搜索合同号 / 备案货号" class="h-9 w-36 rounded-lg border border-emerald-200 px-2 text-[11px]">
        <DropdownMenu v-for="menu in sourceMenus" :key="menu.type" :modal="false">
          <DropdownMenuTrigger
            :aria-label="menu.label" :disabled="exporting"
            class="inline-flex h-9 max-w-full items-center gap-2 rounded-lg border border-emerald-200 bg-white px-3 text-xs font-semibold text-emerald-900 hover:bg-emerald-50 focus-visible:outline-2 focus-visible:outline-emerald-600 data-[state=open]:bg-emerald-50"
          >
            <span class="shrink-0">{{ menu.label }}</span>
            <span v-if="selectedSource?.key.startsWith(menu.type + ':')" class="max-w-32 truncate text-[11px] font-normal">{{ selectedSource.filename }}</span>
            <ChevronDown aria-hidden="true" class="size-3.5 shrink-0" />
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start" :collision-padding="8" :aria-label="menu.label" class="w-80 max-w-[calc(100vw-1rem)] border border-emerald-100 bg-white">
            <DropdownMenuGroup v-for="group in menu.groups" :key="group.label" :aria-label="group.label">
              <DropdownMenuLabel v-if="menu.type === 'truck'" class="text-[11px] text-slate-500">{{ group.label }}</DropdownMenuLabel>
              <DropdownMenuItem
                v-for="sheet in group.options" :key="sheet.key" class="justify-between focus:bg-emerald-50"
                @select="sheet.key !== selectedSheetId && loadSheet(sheet.key)"
              >
                <span class="min-w-0">
                  <span class="block break-all text-xs font-semibold">{{ sheet.filename }}</span>
                  <span class="block break-words text-[11px] text-slate-600">{{ sheet.created.replace('T', ' ') }}{{ sheet.detail ? ' · ' + sheet.detail : '' }}</span>
                </span>
                <Check v-if="sheet.key === selectedSheetId" aria-label="已选" class="size-4 text-emerald-700" />
              </DropdownMenuItem>
            </DropdownMenuGroup>
            <DropdownMenuItem v-if="!menu.groups.length" disabled>
              {{ sheetSearch.trim() ? '没有匹配的单据' : '暂无已导出的' + menu.label }}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
        <div class="ml-auto flex flex-wrap items-center gap-2">
          <button type="button" class="h-9 rounded-lg border border-emerald-200 bg-white px-3 text-[12px] font-semibold text-emerald-800" @click="emit('back')">← 返回工厂排期</button>
          <button type="button" class="inline-flex h-9 items-center gap-1.5 rounded-lg bg-emerald-700 px-4 text-[12px] font-semibold text-white disabled:opacity-60" :disabled="!draft || loading || exporting" @click="download">
            <Download class="size-3.5" />{{ exporting ? '生成中…' : '导出补料单' }}
          </button>
        </div>
      </div>
      <p v-if="sourceListError" class="mt-2 text-[11px] text-rose-600">{{ sourceListError }}</p>
      <p v-if="message" class="mt-2 text-[11px] text-rose-600">{{ message }}</p>
      <p v-if="loading" class="mt-2 text-[11px] text-slate-500">正在生成…</p>
    </div>

    <template v-if="draft">
      <div class="rounded-xl border border-emerald-100/80 bg-white p-4">
        <div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label class="text-[11px] text-slate-500">To / 收件人
            <input v-model="draft.header.to" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">From / 发件人
            <input v-model="draft.header.from" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">Subject / 主题
            <input v-model="draft.header.subject" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">REF# / 参考号
            <input v-model="draft.header.ref" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">Date / 日期
            <input v-model="draft.header.date" type="date" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">Customer / Market（客户 / 市场）
            <input v-model="draft.header.customerMarket" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">Name of Vessel / 船名
            <input v-model="draft.header.vessel" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">Port of Loading / 装货港
            <input v-model="draft.header.portOfLoading" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">Port of Discharge / 卸货港
            <input v-model="draft.header.portOfDischarge" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">E.T.D. / 预计开船日
            <input v-model="draft.header.etd" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">Invoice No./Date / 发票号及日期
            <input v-model="draft.header.invoice" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">Country of Origin / 原产国
            <input v-model="draft.header.origin" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">Place of receipt / 收货地
            <input v-model="draft.header.receipt" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">Total no. of cartons / 总箱数
            <input :value="totals.ctns" readonly class="mt-1 h-9 w-full rounded-lg border border-emerald-100 bg-slate-50 px-2 text-[12px]">
          </label>
        </div>
      </div>

      <div class="overflow-x-auto rounded-xl border border-emerald-100/80 bg-white">
        <div class="flex justify-end gap-2 border-b border-emerald-100 px-3 py-2">
          <button type="button" class="h-9 rounded-lg border border-emerald-200 bg-white px-3 text-[11px] font-semibold text-emerald-800" @click="emit('back')">← 返回工厂排期</button>
          <button type="button" class="inline-flex h-9 items-center gap-1 rounded-lg bg-emerald-700 px-3 text-[11px] font-semibold text-white disabled:opacity-60" :disabled="!draft || loading || exporting" @click="download">
            <Download class="size-3.5" />{{ exporting ? '生成中…' : '导出补料单' }}
          </button>
        </div>
        <table class="w-full min-w-[1700px] text-left text-[11px]">
          <thead class="bg-emerald-50 text-emerald-900/70">
            <tr>
              <th scope="col" class="w-[72px] px-2 py-2 text-left">分隔</th>
              <th class="px-2 py-2">No.<span class="block text-[9px] font-normal text-emerald-700/60">序号</span></th>
              <th class="px-2 py-2">Mix#<span class="block text-[9px] font-normal text-emerald-700/60">混装号</span></th>
              <th class="px-2 py-2">Container#<span class="block text-[9px] font-normal text-emerald-700/60">柜号</span></th>
              <th class="px-2 py-2">Seal#<span class="block text-[9px] font-normal text-emerald-700/60">封条号</span></th>
              <th class="px-2 py-2">Size<span class="block text-[9px] font-normal text-emerald-700/60">柜型</span></th>
              <th class="px-2 py-2">Item#<span class="block text-[9px] font-normal text-emerald-700/60">货号</span></th>
              <th class="px-2 py-2">Description<span class="block text-[9px] font-normal text-emerald-700/60">品名</span></th>
              <th class="px-2 py-2">Sales Conf#<span class="block text-[9px] font-normal text-emerald-700/60">销售合同号</span></th>
              <th class="px-2 py-2">P.O. No.#<span class="block text-[9px] font-normal text-emerald-700/60">订单号</span></th>
              <th class="px-2 py-2">Ctns<span class="block text-[9px] font-normal text-emerald-700/60">箱数</span></th>
              <th class="px-2 py-2">pallet<span class="block text-[9px] font-normal text-emerald-700/60">卡板数</span></th>
              <th class="px-2 py-2">Qty (Pcs)<span class="block text-[9px] font-normal text-emerald-700/60">数量</span></th>
              <th class="px-2 py-2">Booking#<span class="block text-[9px] font-normal text-emerald-700/60">订舱号</span></th>
              <th class="px-2 py-2">Delivery Date<span class="block text-[9px] font-normal text-emerald-700/60">交货日期</span></th>
              <th class="px-2 py-2">cbm<span class="block text-[9px] font-normal text-emerald-700/60">体积</span></th>
              <th class="px-2 py-2">G.W (kgs)<span class="block text-[9px] font-normal text-emerald-700/60">毛重</span></th>
              <th class="px-2 py-2">pack (pcs)<span class="block text-[9px] font-normal text-emerald-700/60">每箱数量</span></th>
              <th class="px-2 py-2">Tare (kgs)<span class="block text-[9px] font-normal text-emerald-700/60">柜重</span></th>
              <th class="px-2 py-2">VGM (kgs)<span class="block text-[9px] font-normal text-emerald-700/60">总重</span></th>
            </tr>
          </thead>
          <tbody class="divide-y divide-emerald-50">
            <template v-for="(line, index) in draft.lines" :key="line.id">
              <tr data-shipping-detail>
                <td class="px-1 py-1 text-center"><ShippingSpacerButton :row-number="index + 1" :active="line.blankAfter" @toggle="line.blankAfter = !line.blankAfter" /></td>
                <td class="px-1 py-1 text-center">{{ index + 1 }}</td>
                <td class="px-1 py-1"><input v-model="line.mixNo" class="h-7 w-12 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1"><input v-model="line.containerNo" class="h-7 w-24 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1"><input v-model="line.sealNo" class="h-7 w-24 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1"><input v-model="line.size" class="h-7 w-14 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1"><input v-model="line.itemNo" class="h-7 w-20 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1"><input v-model="line.description" class="h-7 w-52 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1"><input v-model="line.salesConf" class="h-7 w-24 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1"><input v-model="line.po" class="h-7 w-20 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1"><input v-model.number="line.ctns" type="number" class="h-7 w-16 rounded border border-emerald-100 px-1 text-right" @input="updateCartonTotals(line)"></td>
                <td class="px-1 py-1"><input v-model="line.pallet" class="h-7 w-10 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1"><input v-model.number="line.qty" type="number" class="h-7 w-16 rounded border border-emerald-100 px-1 text-right"></td>
                <td class="px-1 py-1"><input v-model="line.booking" class="h-7 w-24 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1"><input v-model="line.deliveryDate" class="h-7 w-24 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1"><input v-model.number="line.cbm" type="number" class="h-7 w-14 rounded border border-emerald-100 px-1 text-right"></td>
                <td class="px-1 py-1"><input v-model.number="line.gw" type="number" class="h-7 w-16 rounded border border-emerald-100 px-1 text-right" @input="updateVgm(line)"></td>
                <td class="px-1 py-1"><input v-model="line.pack" class="h-7 w-10 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1"><input v-model.number="line.tare" type="number" class="h-7 w-14 rounded border border-emerald-100 px-1 text-right" @input="updateVgm(line)"></td>
                <td class="px-1 py-1"><input v-model.number="line.vgm" type="number" class="h-7 w-16 rounded border border-emerald-100 bg-slate-50 px-1 text-right" readonly></td>
                <td class="px-1 py-1 text-center">
                  <button type="button" class="text-rose-500" aria-label="删除明细" @click="draft.lines.splice(index, 1)"><Trash2 class="size-3.5" /></button>
                </td>
              </tr>
              <tr v-if="line.blankAfter" aria-label="空白分隔行"><td colspan="21" class="h-6 bg-white"></td></tr>
            </template>
            <tr class="bg-emerald-50/60 font-semibold text-emerald-950">
              <td class="px-2 py-2" colspan="10">合计</td>
              <td class="px-2 py-2 text-right">{{ totals.ctns }}</td>
              <td class="px-2 py-2 text-right">{{ totals.pallet }}</td>
              <td class="px-2 py-2 text-right">{{ totals.qty }}</td>
              <td colspan="2"></td>
              <td class="px-2 py-2 text-right">{{ totals.cbm.toFixed(2) }}</td>
              <td class="px-2 py-2 text-right">{{ totals.gw.toFixed(2) }}</td>
              <td></td>
              <td class="px-2 py-2 text-right">{{ totals.tare.toFixed(2) }}</td>
              <td class="px-2 py-2 text-right">{{ totals.vgm.toFixed(2) }}</td>
              <td></td>
            </tr>
          </tbody>
        </table>
        <div class="p-3">
          <button type="button" class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-emerald-200 px-3 text-[12px] font-semibold text-emerald-800" @click="addLine">
            <Plus class="size-3.5" />添加明细
          </button>
        </div>
      </div>

      <div v-if="summary.length" class="rounded-xl border border-emerald-100/80 bg-white p-4">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h3 class="text-[13px] font-bold text-slate-800">补料表</h3>
        </div>
        <table class="mt-2 w-full max-w-2xl text-left text-[11px]">
          <thead class="bg-slate-50 text-slate-500">
            <tr>
              <th class="px-2 py-1.5">Item#<span class="block text-[9px] font-normal text-slate-400">货号</span></th>
              <th class="px-2 py-1.5 text-right">Pcs<span class="block text-[9px] font-normal text-slate-400">数量</span></th>
              <th class="px-2 py-1.5 text-right">Ctns<span class="block text-[9px] font-normal text-slate-400">箱数</span></th>
              <th class="px-2 py-1.5">Sales Conf#<span class="block text-[9px] font-normal text-slate-400">销售合同号</span></th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-100">
            <tr v-for="entry in summary" :key="`${entry.itemNo}-${entry.salesConf}`">
              <td class="px-2 py-1.5 font-semibold text-slate-800">{{ entry.itemNo }}</td>
              <td class="px-2 py-1.5 text-right tabular-nums">{{ entry.pcs }}</td>
              <td class="px-2 py-1.5 text-right tabular-nums">{{ entry.ctns }}</td>
              <td class="px-2 py-1.5">{{ entry.salesConf }}</td>
            </tr>
          </tbody>
        </table>
      </div>

    </template>
      <div v-if="generatedDocs.length" class="rounded-xl border border-emerald-100/80 bg-white p-4">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h3 class="text-[13px] font-bold text-slate-800">已生成补料单</h3>
          <div class="flex flex-wrap items-center gap-2">
            <input v-model="generatedSearch" type="search" placeholder="搜索补料单文件名" class="h-8 w-48 rounded-lg border border-emerald-200 px-2 text-[11px]">
            <button type="button" class="rounded-lg border border-rose-200 px-2 py-1 text-[11px] font-semibold text-rose-600 disabled:opacity-40" :disabled="!selectedGenerated.length" @click="removeSelectedGenerated">删除选中{{ selectedGenerated.length ? ` (${selectedGenerated.length})` : '' }}</button>
            <button type="button" class="rounded-lg border px-2 py-1 text-[11px] font-semibold" :class="generatedDeleteArmed ? 'border-rose-300 bg-rose-50 text-rose-700' : 'border-rose-200 text-rose-600'" @click="removeAllGenerated">{{ generatedDeleteArmed ? '确认一键删除' : '一键删除' }}</button>
            <button type="button" class="text-[11px] text-emerald-700" @click="loadGeneratedDocs">刷新</button>
          </div>
        </div>
        <div class="mt-2 divide-y divide-slate-100">
          <div v-for="doc in filteredGenerated" :key="doc.id" class="flex flex-wrap items-center justify-between gap-2 py-1.5 text-[11px]">
            <span class="flex min-w-0 flex-1 items-center gap-1.5">
              <input type="checkbox" :aria-label="`选择 ${doc.filename}`" :checked="selectedGenerated.includes(doc.id)" @change="toggleGenerated(doc)">
              <span v-if="isGeneratedUnread(doc)" class="size-1.5 shrink-0 rounded-full bg-rose-500"></span>
              <span class="truncate font-semibold text-emerald-700">{{ doc.filename }}</span>
            </span>
            <span class="tabular-nums text-slate-400">{{ String(doc.created_at || '').replace('T', ' ').slice(0, 16) }}</span>
            <span class="flex gap-3">
              <button type="button" class="text-emerald-700 hover:underline" @click="downloadGenerated(doc)">下载</button>
              <button type="button" class="text-emerald-700 hover:underline" @click="openGenerated(doc)">打开</button>
              <button type="button" class="text-rose-600 hover:underline" @click="removeGenerated(doc)">删除</button>
            </span>
          </div>
        </div>
      </div>

    <ShippingWorkbookPreviewModal
      v-if="previewState"
      :filename="previewState.filename"
      :path="previewState.path"
      :sheets="previewState.sheets"
      can-download
      @close="previewState = null"
      @download="downloadGenerated(previewState.doc)"
    />
  </section>
</template>
