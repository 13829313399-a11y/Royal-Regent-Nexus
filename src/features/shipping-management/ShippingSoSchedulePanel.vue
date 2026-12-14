<script setup lang="ts">
import { readCartonDimensions } from './cartonDimensions'
import { newId } from './ids'
import { computed, nextTick, ref, watch } from 'vue'
import { Download } from '@lucide/vue'
import ShippingLoadingSheetPanel from './ShippingLoadingSheetPanel.vue'
import ShippingGeneratedDocs from './ShippingGeneratedDocs.vue'
import ShippingW217ExportHistory from './ShippingW217ExportHistory.vue'
import ShippingW217SheetPanel from './ShippingW217SheetPanel.vue'
import { supportsW217 } from './contracts'
import type { LoadingDraft, LoadingHeader, LoadingLine } from '@/api/shippingMail'
import type { W217MailSource } from './w217SourceLines'

const props = defineProps<{
  factoryId: string; preferW217?: boolean; initialMailTaskId?: string; initialMailRevision?: number
  initialCabinetTaskId?: string; initialCabinetTaskRevision?: number
}>()
const emit = defineEmits<{ notify: [message: string]; back: []; 'select-sheet': [sheet: 'cabinet' | 'w217'] }>()

const cabinetSearch = ref('')
const cabinetDraft = ref<LoadingDraft | null>(null)
const sheetTypes = [
  { id: 'cabinet', label: 'DK 柜货单' },
  { id: 'w217', label: 'W柜' },
] as const
const showSheetToolbar = computed(() => supportsW217(props.factoryId))
const requestedSheet = computed(() => props.preferW217 && showSheetToolbar.value ? 'w217' : 'cabinet')
const activeSheet = ref<(typeof sheetTypes)[number]['id']>(requestedSheet.value)
const openedW217 = ref(activeSheet.value === 'w217')
const workspace = ref<HTMLElement>()
const cabinetPanel = ref<InstanceType<typeof ShippingLoadingSheetPanel>>()
const w217Panel = ref<InstanceType<typeof ShippingW217SheetPanel>>()
const w217History = ref<InstanceType<typeof ShippingW217ExportHistory>>()
const exportPanel = computed(() => activeSheet.value === 'w217' ? w217Panel.value : cabinetPanel.value)
const exportLabel = computed(() => activeSheet.value === 'w217' ? '生成 W 柜出货单' : '生成 DK 柜货单')

async function selectSheet(sheet: typeof activeSheet.value) {
  if (activeSheet.value === sheet) return
  if (sheet === 'w217') openedW217.value = true
  activeSheet.value = sheet
  emit('select-sheet', sheet)
  await nextTick()
  workspace.value?.scrollIntoView?.({ block: 'start' })
}

watch(() => props.factoryId, () => {
  activeSheet.value = requestedSheet.value
  openedW217.value = activeSheet.value === 'w217'
})

watch(requestedSheet, sheet => {
  activeSheet.value = sheet
  if (sheet === 'w217') openedW217.value = true
})

function text(value: unknown) {
  return value == null ? '' : String(value)
}

function toLine(line: Record<string, unknown>): LoadingLine {
  const productCode = text(line.filingCode) || text(line.product_code)
  const source = line.source && typeof line.source === 'object' ? line.source as Record<string, unknown> : {}
  return {
    id: newId(),
    blankAfter: line.blankAfter === true,
    tradingCompany: text(line.tradingCompany) || 'DK',
    brand: text(line.brand ?? source.brand),
    contract: text(line.contract),
    filingCode: productCode,
    declareCode: text(line.declareCode) || productCode,
    coefficient: line.coefficient == null ? null : Number(line.coefficient),
    quantity: line.quantity == null ? null : Number(line.quantity),
    cartons: line.cartons == null ? null : Number(line.cartons),
    grossWeight: line.grossWeight == null ? null : Number(line.grossWeight),
    netWeight: line.netWeight == null ? null : Number(line.netWeight),
    cartonVolume: line.cartonVolume == null ? null : Number(line.cartonVolume),
    cbm: line.cbm == null ? null : Number(line.cbm),
    cartonDimensions: readCartonDimensions(line.cartonDimensions),
    ...(line.cbmOverride == null ? {} : { cbmOverride: Number(line.cbmOverride) }),
    category: text(line.category) || '塑胶',
    grossPerCarton: line.grossPerCarton == null ? null : Number(line.grossPerCarton),
    netPerCarton: line.netPerCarton == null ? null : Number(line.netPerCarton),
    description: text(line.description),
    department: text(line.department) || 'W',
    cartonMark: text(line.cartonMark),
  }
}

async function importCabinet(payload: { taskId: string; filename: string; header: Record<string, unknown>; lines: Array<Record<string, unknown>> }) {
  const source = payload.header
  const header: LoadingHeader = {
    shipper: text(source.shipper) || '华兴玩具制品（河源）有限公司',
    consignee: text(source.consignee),
    tradingCompany: 'DK',
    soNo: text(source.soNo),
    contractNo: text(source.contractNo),
    filingCode: text(source.filingCode),
    vessel: text(source.vessel),
    voyage: text(source.voyage),
    containerType: text(source.containerType),
    cutoff: text(source.cutoff),
    sheetDate: text(source.sheetDate) || new Date().toISOString().slice(0, 10),
    preparer: text(source.preparer) || '农建壮',
    brandNote: text(source.brandNote),
    poNo: text(source.poNo) || text(source.cartonMark),
    originPort: text(source.originPort) || '盐田',
    transportCompany: text(source.transportCompany) || '成隆达',
    tableName: text(source.tableName),
    number: text(source.number),
    plate: text(source.plate),
    containerNo: text(source.containerNo),
    sealNo: text(source.sealNo),
    tareWeight: text(source.tareWeight),
    destinationCountry: text(source.destinationCountry),
    bookingDate: text(source.bookingDate),
    bookingNo: text(source.bookingNo),
    tradeTerm: text(source.tradeTerm) || 'FOB',
    shippingClerk: text(source.shippingClerk),
    truckHead: text(source.truckHead),
    cartonMark: text(source.cartonMark) || text(source.poNo),
    photoNote: text(source.photoNote) || '注，要照相',
    department: 'W',
  }
  const contract = text(source.contractNo)
  const distinctContracts = new Set(payload.lines.map((line) => text(line.contract_no || line.contract)).filter(Boolean))
  const lines = payload.lines.map((line) => {
    const mapped = toLine(line)
    if (contract && distinctContracts.size <= 1) mapped.contract = contract
    return mapped
  })
  if (!header.contractNo && distinctContracts.size > 0) header.contractNo = [...distinctContracts][0]
  cabinetDraft.value = {
    number: text(source.number),
    taskId: payload.taskId,
    header,
    lines,
    totals: {},
  }
  emit('notify', `已把 ${payload.filename} 的表头与明细导入柜货单，请核对后导出。`)
}

async function importW217(payload: W217MailSource, onImported?: () => void) {
  const panel = w217Panel.value
  const factoryId = props.factoryId
  const imported = await panel?.importMailDetails(payload)
  if (imported && w217Panel.value === panel && props.factoryId === factoryId) onImported?.()
}
</script>

<template>
  <section ref="workspace" class="scroll-mt-28 space-y-4" aria-label="SO出货表">
    <ShippingGeneratedDocs
      :factory-id="factoryId" module="so" label="SO 出货表" :w217-target="activeSheet === 'w217'"
      :initial-mail-task-id="initialMailTaskId || initialCabinetTaskId" :initial-mail-revision="initialMailRevision ?? initialCabinetTaskRevision"
      @import-cabinet="importCabinet" @import-w217="importW217"
    />
    <div v-show="activeSheet === 'cabinet'" class="space-y-4">
      <div v-if="!showSheetToolbar" class="rounded-xl border border-emerald-100/80 bg-gradient-to-b from-white to-emerald-50/50 px-3 py-2.5">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex flex-wrap items-center gap-2">
            <h2 class="text-[14px] font-bold text-emerald-950">SO 出货表</h2>
            <p class="text-[10px] text-slate-500">柜货单模块 · 使用 DK 盐田 W11 柜模板，填色与公式与原表一致</p>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <input
              v-model="cabinetSearch"
              type="search"
              aria-label="搜索合同号或备案货号"
              placeholder="搜索合同号 / 备案货号"
              class="h-8 w-[200px] rounded-lg border border-emerald-200 bg-white px-2.5 text-[11px] text-slate-800 outline-none placeholder:text-slate-400 focus:border-emerald-500"
            >
            <button type="button" class="text-[12px] font-semibold text-emerald-800 hover:underline" @click="emit('back')">← 返回工厂排期单</button>
          </div>
        </div>
      </div>
      <ShippingLoadingSheetPanel ref="cabinetPanel" :factory-id="factoryId" :initial-draft="cabinetDraft" :initial-task-id="initialCabinetTaskId" :initial-task-revision="initialCabinetTaskRevision" :search-query="cabinetSearch" :export-in-toolbar="showSheetToolbar" @notify="emit('notify', $event)" @back="emit('back')" />
    </div>
    <div v-if="openedW217 && showSheetToolbar" v-show="activeSheet === 'w217'" class="space-y-4">
      <ShippingW217SheetPanel ref="w217Panel" :factory-id="factoryId" export-in-toolbar @notify="emit('notify', $event)" @back="emit('back')" @exported="w217History?.refresh()" />
      <ShippingW217ExportHistory ref="w217History" :factory-id="factoryId" :import-disabled="!w217Panel?.canRestore" @import="(id, filename) => w217Panel?.importSavedExport(id, filename)" />
    </div>

    <div v-if="showSheetToolbar" class="sticky bottom-0 z-20 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-white px-3 py-2 shadow-sm" role="group" aria-label="选择并生成 SO 出货单">
      <div class="flex flex-wrap items-center gap-1.5" role="group" aria-label="表格类型">
        <span class="mr-1 text-[12px] font-semibold text-emerald-950">表格类型</span>
        <button v-for="sheet in sheetTypes" :key="sheet.id" type="button" :aria-pressed="activeSheet === sheet.id" class="h-9 whitespace-nowrap rounded-lg border border-emerald-200 bg-white px-3 text-[12px] font-semibold text-emerald-900 hover:bg-emerald-50 focus-visible:outline-2 focus-visible:outline-emerald-500 aria-pressed:border-emerald-300 aria-pressed:bg-emerald-100 aria-pressed:text-emerald-950" @click="selectSheet(sheet.id)">
          {{ sheet.label }}
        </button>
      </div>
      <button type="button" class="inline-flex h-9 items-center gap-1.5 whitespace-nowrap rounded-lg bg-emerald-700 px-3 text-[12px] font-semibold text-white hover:bg-emerald-800 focus-visible:outline-2 focus-visible:outline-emerald-500 disabled:opacity-60" :disabled="!exportPanel?.canExport" @click="exportPanel?.requestExport()">
        <Download class="size-3.5" aria-hidden="true" />{{ exportPanel?.exporting ? '生成中…' : exportLabel }}
      </button>
    </div>
  </section>
</template>
