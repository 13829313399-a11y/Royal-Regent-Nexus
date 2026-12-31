import { computed, onMounted, onBeforeUnmount, ref, watch, type Ref } from 'vue'
import { getWorkbookFiles } from './localWorkbook'
import type { QaEngineeringTest, WorkbookFile } from '../types'

export function savedSample(record: QaEngineeringTest, file?: WorkbookFile) {
  const cover = file?.cover
  if (!cover) return record.sample
  const quantity = /^\d+(?:\s*PCS)?$/i.test(cover.quantity) ? parseInt(cover.quantity, 10) : record.sample.quantity
  return { ...record.sample, name: cover.name || record.sample.name, sku: cover.sku,
    customer: cover.customer, source: cover.source, quantity }
}

export function useWorkbookFiles(records: Ref<QaEngineeringTest[]>, factory: Ref<string>) {
  const fileStates = ref<Record<string, WorkbookFile>>({})
  const ids = computed(() => records.value.filter(r => r.epWorkbookId && (factory.value === 'group' || r.sample.factoryId === factory.value))
    .map(r => r.epWorkbookId!).sort().join(','))
  let running = false
  let disposed = false
  let timer: ReturnType<typeof setInterval>
  async function refresh() {
    if (running || disposed || !ids.value) return
    running = true
    const key = ids.value
    const list = key.split(',')
    try {
      const updated: Record<string, WorkbookFile> = {}
      for (let i = 0; i < list.length; i += 100) Object.assign(updated, await getWorkbookFiles(list.slice(i, i + 100)))
      if (!disposed && key === ids.value) fileStates.value = updated
    } catch {
      if (!disposed && key === ids.value) fileStates.value = Object.fromEntries(list.map(id => [id, {
        ...fileStates.value[id], error: '暂时无法同步工作表。'
      }]))
    } finally {
      running = false
      if (key !== ids.value && !disposed) void refresh()
    }
  }
  watch(ids, () => { void refresh() })
  onMounted(() => {
    void refresh()
    window.addEventListener('focus', refresh)
    timer = setInterval(refresh, 5000)
  })
  onBeforeUnmount(() => {
    disposed = true
    clearInterval(timer)
    window.removeEventListener('focus', refresh)
  })
  const displayRecords = computed(() => records.value.map(record => {
    if (!record.epWorkbookId || record.disabled || record.status === 'review' || record.status === 'archived') return record
    return { ...record, sample: savedSample(record, fileStates.value[record.epWorkbookId]) }
  }))
  return { fileStates, displayRecords, refresh }
}
