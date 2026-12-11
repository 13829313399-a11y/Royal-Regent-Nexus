import { computed, reactive, ref } from 'vue'
import { cartonProcurementApi, type CartonImportBatchResponse, type CartonImportPreviewRow } from '@/api/cartonProcurement'
import { getApiErrorMessage } from '@/lib/http'
import type { CartonTone, InspectionReminderRow } from './demoData'

interface Options {
  factory: () => string
  viewer: () => string
  active: () => boolean
  modeActive: () => boolean
  matchesCustomer: (customer: string) => boolean
  includesSearch: (terms: string[]) => boolean
  clearNotice: () => void
  reportFailure: (message: string, tone?: 'warning' | 'error') => void
  reportEmpty: (batch: CartonImportBatchResponse) => void
  connected: () => void
  message: (message: string) => void
}

export function useCartonInspectionSchedule(options: Options) {
  const inspectionFileInput = ref<HTMLInputElement | null>(null)
  const selectedInspectionFileName = ref('')
  const inspectionAdvanceDays = ref(3)
  const importingInspection = ref(false)
  const selectedInspectionBatchId = ref('')
  const localInspectionChecks = reactive<InspectionReminderRow[]>([])
  const scheduleHistoryLoading = ref(false), scheduleHistoryError = ref('')
  const importDetailLoading = ref(false), importDetailError = ref('')
  const activeInspectionBatch = ref<CartonImportBatchResponse | null>(null)
  let scheduleHistorySequence = 0, importDetailSequence = 0
  async function viewImportResult(batch: CartonImportBatchResponse) {
    const token = ++importDetailSequence, factory = options.factory(), viewer = options.viewer()
    importDetailLoading.value = true; importDetailError.value = ''
    try {
      const data = batch.detail_loaded === false ? await cartonProcurementApi.importDetail(factory, batch.id) : batch
      if (token !== importDetailSequence || factory !== options.factory() || viewer !== options.viewer()
        || !options.active()) return
      if (data.id !== batch.id || (data.factory_id && data.factory_id !== factory) || data.import_type !== 'INSPECTION_SCHEDULE') {
        throw new Error('查货明细与当前批次不一致，请重试')
      }
      if (data.status === 'REJECTED') throw new Error('该批次已撤销，请刷新历史列表')
      restoreInspectionImport(data)
    } catch (cause) { if (token === importDetailSequence) importDetailError.value = getApiErrorMessage(cause) }
    finally { if (token === importDetailSequence) importDetailLoading.value = false }
  }

  async function loadScheduleHistory(restore = true) {
    if (!options.modeActive()) return
    const token = ++scheduleHistorySequence, factory = options.factory(), viewer = options.viewer()
    const current = () => token === scheduleHistorySequence && factory === options.factory()
      && viewer === options.viewer() && options.active()
    scheduleHistoryLoading.value = true; scheduleHistoryError.value = ''
    try {
      const page = await cartonProcurementApi.listImportsPage(factory, { types: ['INSPECTION_SCHEDULE'], limit: 20, offset: 0 })
      if (!current()) return
      if (!restore) return
      const selected = activeInspectionBatch.value
      const batch = page.items.find(item => item.id === selected?.id)
        ?? (selected ? { ...selected, detail_loaded: false } : page.items.find(item => item.status !== 'REJECTED'))
      if (batch?.status === 'REJECTED') {
        activeInspectionBatch.value = null; selectedInspectionBatchId.value = ''; selectedInspectionFileName.value = ''
        localInspectionChecks.splice(0)
      } else if (batch) {
        await viewImportResult(batch)
      }
    } catch (cause) { if (current()) { scheduleHistoryError.value = getApiErrorMessage(cause); throw cause } }
    finally { if (token === scheduleHistorySequence) scheduleHistoryLoading.value = false }
  }

  const visibleInspectionChecks = computed(() => localInspectionChecks.filter((row) =>
    options.matchesCustomer(row.customer)
    && options.includesSearch([
      row.reference,
      row.poNumbers,
      row.customer,
      row.itemNo,
      row.productName,
      row.result,
      row.requiredDeliveryDate,
    ]),
  ))

  const inspectionPage = ref(1)
  const inspectionPageCount = computed(() => Math.max(1, Math.ceil(visibleInspectionChecks.value.length / 50)))
  const pagedInspectionChecks = computed(() => visibleInspectionChecks.value.slice((inspectionPage.value - 1) * 50, inspectionPage.value * 50))

  function triggerInspectionImport() {
    inspectionFileInput.value?.click()
  }

  function restoreInspectionImport(batch: CartonImportBatchResponse) {
    activeInspectionBatch.value = batch
    if (batch.status === 'REJECTED') return
    selectedInspectionBatchId.value = batch.id
    const rows = batch.parse_summary.rows ?? []
    selectedInspectionFileName.value = batch.original_filename
    inspectionAdvanceDays.value = batch.parse_summary.advance_days ?? inspectionAdvanceDays.value
    localInspectionChecks.splice(0, localInspectionChecks.length, ...rows.map(mapInspectionPreview))
    options.message(`已查看 ${batch.original_filename} 的历史交期提醒：${batch.parse_summary.reminder_count ?? rows.length} 条。`)
  }

  function mapInspectionPreview(row: CartonImportPreviewRow, index: number): InspectionReminderRow {
    const result = ({
      READY: '纸箱已备齐',
      UPCOMING: '待提前交货',
      DUE_SOON: '交货临近',
      OVERDUE: '交货已逾期',
      MISSING_ORDER: '未匹配订单',
      AMBIGUOUS: '待人工关联',
      INVALID_DATE: '送货日期待补充',
      REVIEW_REQUIRED: '待人工确认',
    } as Record<string, string>)[row.reminder_status ?? ''] ?? '待核对'
    const tone: CartonTone = row.reminder_status === 'READY'
      ? 'green'
      : ['OVERDUE', 'MISSING_ORDER'].includes(row.reminder_status ?? '')
        ? 'red'
        : ['DUE_SOON', 'AMBIGUOUS', 'INVALID_DATE'].includes(row.reminder_status ?? '')
          ? 'amber'
          : 'blue'
    return {
      reference: row.reference ?? row.contract_no ?? '',
      poNumbers: row.po_numbers ?? '',
      customer: row.customer_name || row.source_customer_name || '未识别客户',
      itemNo: row.item_no ?? '',
      productName: row.product_name ?? '',
      quantity: Number(row.quantity ?? 0),
      cartonRule: row.carton_rule ?? '',
      inspectionWindow: row.inspection_window || row.source_inspection_window || '',
      linkedOrder: row.order_no ?? '—',
      suggestion: row.suggestion ?? '请人工复核',
      id: `INSP-${row.source_sheet ?? 'S'}-${row.source_row ?? index + 1}`,
      result,
      tone,
      inspectionStartDate: row.inspection_start_date ?? '',
      requiredDeliveryDate: row.required_delivery_date ?? '',
      advanceDays: Number(row.advance_days ?? inspectionAdvanceDays.value),
      daysUntilDelivery: row.days_until_delivery ?? null,
      orderStatus: row.order_status ?? '',
      reminderStatus: row.reminder_status ?? 'INVALID_DATE',
    }
  }

  async function handleInspectionFile(event: Event) {
    options.clearNotice()
    const input = event.target as HTMLInputElement
    const file = input.files?.[0]
    if (!file) return
    selectedInspectionFileName.value = file.name
    input.value = ''
    importingInspection.value = true
    const factoryId = options.factory()
    let importedBatch: CartonImportBatchResponse | null = null
    inspectionAdvanceDays.value = Math.max(0, Math.min(30, Math.round(Number(inspectionAdvanceDays.value) || 0)))
    try {
      const batch = await cartonProcurementApi.uploadInspectionSchedule(
        factoryId,
        file,
        inspectionAdvanceDays.value,
      )
      importedBatch = batch
      if (factoryId !== options.factory()) return
      const rows = batch.parse_summary.rows ?? []
      restoreInspectionImport(batch)
      options.connected()
      const message = batch.duplicate
        ? `查货合同“${file.name}”已按提前 ${inspectionAdvanceDays.value} 天核对过，已恢复原提醒结果。`
        : `查货合同已核对 ${batch.parse_summary.row_count ?? rows.length} 行：生成 ${batch.parse_summary.reminder_count ?? 0} 条提醒，其中逾期 ${batch.parse_summary.overdue_count ?? 0} 条、临近 ${batch.parse_summary.due_soon_count ?? 0} 条；未创建订单或库存。`
      options.message(batch.parse_summary.reimported_from_batch_id && !batch.duplicate
        ? `已重新导入为新批次，原撤销记录保留。${message}` : message)
      options.reportEmpty(batch)
    } catch (error) {
      if (factoryId === options.factory()) options.reportFailure(importedBatch
        ? `查货合同“${file.name}”已保存为批次 ${importedBatch.id}，排期读取失败：${getApiErrorMessage(error)}。请刷新查看，勿重复导入。`
        : `查货合同导入失败：${getApiErrorMessage(error)}`, importedBatch ? 'warning' : 'error')
    } finally {
      importingInspection.value = false
    }
  }

  function invalidateInspection() { scheduleHistorySequence++; importDetailSequence++ }
  function resetInspection(full = false) {
    invalidateInspection()
    activeInspectionBatch.value = null
    localInspectionChecks.splice(0)
    selectedInspectionBatchId.value = ''
    if (full) {
      selectedInspectionFileName.value = ''
      scheduleHistoryError.value = ''
      importDetailError.value = ''
    }
  }
  function clearWithdrawnInspection(batchId: string) {
    if (selectedInspectionBatchId.value !== batchId) return
    selectedInspectionFileName.value = ''
    selectedInspectionBatchId.value = ''
    localInspectionChecks.splice(0)
  }

  return {
    inspectionFileInput, selectedInspectionFileName, inspectionAdvanceDays, importingInspection,
    scheduleHistoryLoading, scheduleHistoryError, importDetailLoading, importDetailError,
    visibleInspectionChecks, inspectionPage, inspectionPageCount, pagedInspectionChecks,
    loadScheduleHistory, resetInspection, invalidateInspection, clearWithdrawnInspection,
    triggerInspectionImport, handleInspectionFile,
  }
}
