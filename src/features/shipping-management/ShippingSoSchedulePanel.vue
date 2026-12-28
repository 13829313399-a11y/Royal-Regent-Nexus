<script setup lang="ts">
import { formatTruckTableName } from './truckTableName'
import { sourceProductNames } from './cabinetProductNames'
import { readCartonDimensions } from './cartonDimensions'
import { shippingNumber } from './shipmentNumbers'
import { newId } from './ids'
import { ref } from 'vue'
import ShippingLoadingSheetPanel from './ShippingLoadingSheetPanel.vue'
import ShippingGeneratedDocs from './ShippingGeneratedDocs.vue'
import ShippingW217ExportHistory from './ShippingW217ExportHistory.vue'
import { HUAXING_SHIPPER, supportsW217 } from './contracts'

import type { LoadingDraft, LoadingHeader, LoadingLine, MailReviewTarget } from '@/api/shippingMail'

import type { MailSheetSource } from './mailScheduleChoice'

const props = defineProps<{
  factoryId: string
  initialCabinetTaskId?: string; initialCabinetTaskRevision?: number
}>()
const emit = defineEmits<{
  notify: [message: string]
  back: []
  'review-mail': [mail: MailReviewTarget]
}>()

const cabinetDraft = ref<LoadingDraft | null>(null)
const pickedSchedule = ref(false)
const showArchive = ref(false)

function text(value: unknown) {
  return value == null ? '' : String(value)
}

function toLine(line: Record<string, unknown>, company: string): LoadingLine {
  const productCode = text(line.filingCode) || text(line.product_code)
  const source = line.source && typeof line.source === 'object' ? line.source as Record<string, unknown> : {}
  return {
    id: newId(),
    blankAfter: line.blankAfter === true,
    so: text(line.so ?? line.so_number ?? source.so).trim(),
    country: text(line.country || line.destination_country || source.country),
    pallet: line.pallet == null ? null : Number(line.pallet),
    cartonsEdited: line.cartonsEdited === true,
    tradingCompany: text(line.tradingHouse || line.trading_house || line.tradingCompany
      || line.customer || line.customer_name || company).trim(),
    brand: text(line.brand ?? source.brand),
    contract: text(line.contract),
    filingCode: productCode,
    declareCode: text(line.declareCode || line.declare_code) || productCode,
    coefficient: line.coefficient == null ? null : Number(line.coefficient),
    innerPack: shippingNumber(line.innerPack ?? line.inner_pack),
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
    description: text(line.description || line.product_name || line.name || line.product_name_zh || line.product_name_en),
    productNames: sourceProductNames(line),
    department: text(line.department) || 'W',
    cartonMark: text(line.cartonMark),
  }
}

async function importCabinet(payload: MailSheetSource) {
  const source = payload.header
  const carrier = text(source.transportCompany).trim()
  const port = text(source.originPort).trim()
  const fromMapping = !!carrier && carrier === text(source.factoryCarrier).trim() && !source.transportCompanyEdited
  const sourceSo = text(source.containerSo || source.soNo)
  const header: LoadingHeader = {
    shipper: props.factoryId === 'huaxing' ? HUAXING_SHIPPER : text(source.shipper),
    consignee: text(source.consignee),
    tradingCompany: text(source.tradingHouse || source.tradingCompany || source.customer).trim() || 'DK',
    soNo: sourceSo,
    plannedShipDate: text(source.plannedShipDate),
    terminal: text(source.terminal),
    boxRange: text(source.boxRange),
    consolidation: text(source.consolidation),
    includeConsolidation: typeof source.includeConsolidation === 'boolean' ? source.includeConsolidation : undefined,
    siDeadline: text(source.siDeadline).replace(' ', 'T').slice(0, 16),
    customsCutoff: text(source.customsCutoff).replace(' ', 'T').slice(0, 16),
    etd: text(source.etd),
    eta: text(source.eta),
    warehouseManager: text(source.warehouseManager),
    remark: text(source.remark),
    destination: text(source.destination),
    dischargePort: text(source.dischargePort),
    paymentTerms: text(source.paymentTerms),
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
    originPort: port,
    originPortDetail: text(source.originPortDetail),
    useDetailedAddress: Boolean(source.originPortDetail && source.useDetailedAddress === true),
    transportCompany: fromMapping ? '' : carrier,
    tableName: fromMapping && source.tableName === formatTruckTableName(carrier, port)
      ? formatTruckTableName('', port) : text(source.tableName),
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
    photoNote: text(source.photoNote ?? '注，要照相'),
    department: 'W',
  }
  const contract = text(source.contractNo)
  const distinctContracts = new Set(payload.lines.map((line) => text(line.contract_no || line.contract)).filter(Boolean))
  const lines = payload.lines.map((line) => {
    const mapped = toLine(line, header.tradingCompany)
    if (contract && distinctContracts.size <= 1) mapped.contract = contract
    return mapped
  })
  if (!header.contractNo && distinctContracts.size > 0) header.contractNo = [...distinctContracts][0]
  pickedSchedule.value = !!payload.pickedSchedule
  cabinetDraft.value = {
    sourceFactoryId: payload.sourceFactoryId || props.factoryId,
    number: text(source.number),
    taskId: payload.taskId,
    header,
    lines,
    totals: {},
  }
  emit('notify', `已把 ${payload.filename} 的表头与明细导入柜货单，请核对后导出。`)
}

</script>

<template>
  <section class="space-y-4" aria-label="柜单制单">
    <ShippingGeneratedDocs
      :factory-id="factoryId" module="so" label="柜货单"
      @review-mail="emit('review-mail', $event)"
      :initial-mail-task-id="initialCabinetTaskId" :initial-mail-revision="initialCabinetTaskRevision"
      @import-cabinet="importCabinet"
    />
    <ShippingLoadingSheetPanel :factory-id="factoryId" :initial-draft="cabinetDraft"
      :picked-schedule="pickedSchedule" :initial-task-id="initialCabinetTaskId"
      :initial-task-revision="initialCabinetTaskRevision" export-in-toolbar
      @notify="emit('notify', $event)" @back="emit('back')" />
    <div v-if="supportsW217(factoryId)" class="space-y-2">
      <button type="button" class="text-xs font-medium text-emerald-800 hover:underline" :aria-expanded="showArchive" @click="showArchive = !showArchive">
        {{ showArchive ? '收起旧版柜单历史' : '查看旧版柜单历史' }}
      </button>
      <ShippingW217ExportHistory v-if="showArchive" :factory-id="factoryId" archive-only />
    </div>
  </section>
</template>
