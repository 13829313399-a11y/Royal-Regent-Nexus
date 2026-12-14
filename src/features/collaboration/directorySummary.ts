import { ref } from 'vue'
import { defineStore } from 'pinia'
import type { LocationQuery } from 'vue-router'
import { directoryApi, type DirectorySummary } from '@/api/directory'

export const useDirectorySummary = defineStore('directory-summary', () => {
  const lastQuery = ref<LocationQuery>({})
  const summary = ref<DirectorySummary | null>(null)
  let controller: AbortController | null = null
  function clear() {
    controller?.abort()
    controller = null
    summary.value = null
    lastQuery.value = {}
  }
  async function refresh() {
    if (controller || document.hidden || !navigator.onLine) return
    const request = (controller = new AbortController())
    try {
      const value = await directoryApi.getSummary(request.signal)
      if (!request.signal.aborted) summary.value = value
    } catch {
      if (!request.signal.aborted) summary.value = null
    } finally {
      if (controller === request) controller = null
    }
  }
  return { summary, lastQuery, refresh, clear }
})
