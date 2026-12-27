import { computed, ref, shallowRef, watch } from 'vue'
import type { WarehouseDocumentInput, WarehouseOperationKind } from '@/api/warehouseOperations'
import { http, getApiErrorMessage } from '@/lib/http'

export interface CorrectionCheck {
  allowed: boolean
  revision: number
  original_id: string
  business_date: string
  requires_review: boolean
  message: string
  related: Array<{
    id: string
    kind: WarehouseOperationKind
    voucher: string
    line: string
    date: string
    quantity: string
    unit: string
  }>
  changes: Array<{ location: string; item_code: string; unit: string; from_quantity: string; to_quantity: string }>
}

export type CheckResult =
  | { status: 'ready' | 'blocked'; data: CorrectionCheck }
  | { status: 'checking' | 'failed' | 'stale' | 'missing'; message: string }

export function useSemiCorrection(getDraft: () => WarehouseDocumentInput | undefined) {
  const retry = ref(0)
  const result = shallowRef<CheckResult>()
  const input = computed(() => {
    const draft = getDraft()
    return draft?.kind === 'CORRECTION' && draft.original_id ? draft : undefined
  })
  watch(
    [
      input,
      () => input.value?.business_date,
      () => input.value?.original_id,
      () => input.value?.expected_revision,
      retry,
    ],
    async ([draft, day, id, revision], _, onCleanup) => {
      result.value = undefined
      if (!draft) return
      draft.confirmed = false
      if (!day || !id) {
        result.value = { status: 'missing', message: '请核对原单和本次冲销日期' }
        return
      }
      const abort = new AbortController()
      onCleanup(() => abort.abort())
      result.value = { status: 'checking', message: '正在核对原单、库存和后续凭证…' }
      try {
        const { data } = await http.get<CorrectionCheck>('/warehouse-operations/semi/correction-check', {
          params: { factory_id: 'huakang-c', original_id: id, business_date: day },
          signal: abort.signal,
        })
        if (abort.signal.aborted) return
        if (
          data?.original_id !== id ||
          data.business_date !== day ||
          typeof data.allowed !== 'boolean' ||
          !Array.isArray(data.changes) ||
          !Array.isArray(data.related)
        ) {
          result.value = { status: 'failed', message: '没有取得本单的核对结果，请重新核对。' }
        } else if (data.revision !== revision) {
          result.value = { status: 'stale', message: '原单或相关业务有变动，请重新读取原单。' }
        } else {
          result.value = { status: data.allowed ? 'ready' : 'blocked', data }
        }
      } catch (e) {
        if (!abort.signal.aborted)
          result.value = { status: 'failed', message: getApiErrorMessage(e) || '核对未完成，请稍后重试。' }
      }
    },
    { flush: 'sync' },
  )
  const blocked = computed(() => !!input.value && result.value?.status !== 'ready')
  return {
    result,
    blocked,
    retry: () => {
      retry.value++
    },
  }
}
