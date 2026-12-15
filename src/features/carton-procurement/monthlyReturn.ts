import { shallowRef, watch, type WatchSource } from 'vue'

export interface MonthlyReturnContext {
  sourceKey: string
  customerKey: string
  search: string
}

// Keep the anchor in the page, never in a URL or persisted across users.
export function useMonthlyReturnContext(scope: WatchSource[]) {
  const returnContext = shallowRef<MonthlyReturnContext>()
  function clearReturnContext() { returnContext.value = undefined }
  watch(scope, clearReturnContext, { flush: 'sync' })
  return { returnContext, clearReturnContext }
}
