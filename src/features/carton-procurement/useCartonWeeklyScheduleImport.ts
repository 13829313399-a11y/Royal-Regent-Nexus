import { computed, ref, watch } from 'vue'
import { cartonProcurementApi, type CartonCustomerResponse, type CartonImportBatchResponse } from '@/api/cartonProcurement'
import { emptyScheduleImportScope, scheduleScopeErrors } from '@/api/cartonScheduleCoverage'
import { getApiErrorMessage } from '@/lib/http'

interface Options {
  factory: () => string
  customers: () => readonly CartonCustomerResponse[]
  apiConnected: () => boolean
  canImport: () => boolean
  showSummary: () => boolean
  refreshSummary: () => void
  refreshEvidence: () => Promise<void> | undefined
  clearCustomerFilter: () => void
  clearNotice: () => void
  reportFailure: (message: string, tone?: 'warning' | 'error') => void
  reportEmpty: (batch: CartonImportBatchResponse) => void
  connected: () => void
  message: (message: string) => void
}

export function useCartonWeeklyScheduleImport(options: Options) {
  const weeklyImportCustomerCode = ref('')
  const weeklyImportScope = ref(emptyScheduleImportScope())
  watch(weeklyImportCustomerCode, () => { weeklyImportScope.value = { ...weeklyImportScope.value, full_scope_confirmed: false } })
  let weeklyImportGeneration = 0
  const selectedWeeklyFileName = ref('')
  const importingWeekly = ref(false)
  const activeWeeklyBatch = ref<CartonImportBatchResponse | null>(null)
  const weeklyImportCustomers = computed(() => options.customers().filter(customer => customer.factory_id === options.factory()))
  const weeklyImportCustomer = computed(() => weeklyImportCustomers.value.find(customer => customer.customer_code === weeklyImportCustomerCode.value))
  function restoreWeeklyImport(batch: CartonImportBatchResponse) {
    activeWeeklyBatch.value = batch
    selectedWeeklyFileName.value = batch.original_filename
    if (options.showSummary()) options.refreshSummary()
  }

  async function importWeeklyFile(file: File) {
    if (importingWeekly.value) return false
    options.clearNotice()
    if (!weeklyImportCustomer.value || !options.apiConnected() || !options.canImport()) {
      return '请先选择当前厂区基础资料中的排期客户。'
    }
    const scopeErrors = scheduleScopeErrors(weeklyImportScope.value)
    if (scopeErrors.length) return scopeErrors.join(' ')
    const factoryId = options.factory(), customerCode = weeklyImportCustomer.value.customer_code
    const scope = { ...weeklyImportScope.value }
    const generation = ++weeklyImportGeneration
    importingWeekly.value = true
    let importedBatch: CartonImportBatchResponse | null = null
    try {
      const batch = await cartonProcurementApi.uploadWeeklySchedule(factoryId, file, customerCode, scope)
      importedBatch = batch
      if (factoryId !== options.factory() || generation !== weeklyImportGeneration) return false
      const rows = batch.parse_summary.rows ?? []
      options.clearCustomerFilter()
      restoreWeeklyImport(batch)
      await options.refreshEvidence()
      if (factoryId !== options.factory() || generation !== weeklyImportGeneration) return false
      options.connected()
      const skipped = batch.parse_summary.supplement_report
      const message = skipped?.length
        ? `补导有 ${skipped.length} 行未替换。${skipped[0]?.reason}。详见核对历史。`
        : batch.duplicate
        ? `排期“${file.name}”已导入过，已恢复原核对结果；没有重复生成异常。`
        : `排期已核对 ${batch.parse_summary.row_count ?? rows.length} 行：匹配 ${batch.parse_summary.matched_count ?? 0} 行，待处理 ${batch.parse_summary.issue_count ?? 0} 行；未创建任何正式订单。`
      options.message(batch.parse_summary.reimported_from_batch_id && !batch.duplicate
        ? `已重新导入为新批次，原撤销记录保留。${message}` : message)
      options.reportEmpty(batch)
      return true
    } catch (error) {
      if (factoryId !== options.factory() || generation !== weeklyImportGeneration) return false
      if (importedBatch) {
        options.reportFailure('排期已保存，请刷新后在核对历史查看本批。读取失败：' + getApiErrorMessage(error), 'warning')
        return true
      }
      return '排期导入失败：' + getApiErrorMessage(error)
    } finally {
      if (generation === weeklyImportGeneration) importingWeekly.value = false
    }
  }

  function invalidateWeeklyImport() {
    weeklyImportGeneration++
    importingWeekly.value = false
    weeklyImportScope.value = emptyScheduleImportScope()
    weeklyImportCustomerCode.value = ''
  }
  function resetWeeklyBatch(clearFilename = false) {
    activeWeeklyBatch.value = null
    if (clearFilename) selectedWeeklyFileName.value = ''
  }
  function clearWithdrawnWeekly(batchId: string) {
    if (activeWeeklyBatch.value?.id !== batchId) return
    resetWeeklyBatch(true)
    options.refreshSummary()
  }

  return {
    weeklyImportCustomerCode, weeklyImportScope, selectedWeeklyFileName,
    importingWeekly, activeWeeklyBatch, weeklyImportCustomers, weeklyImportCustomer, importWeeklyFile, invalidateWeeklyImport, resetWeeklyBatch, clearWithdrawnWeekly,
  }
}
