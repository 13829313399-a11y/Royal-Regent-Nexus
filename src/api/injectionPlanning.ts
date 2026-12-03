import { http } from '@/lib/http'
import type { PlanningFactory } from '@/features/injection-planning/navigation'

export interface Access {
  factory_id: PlanningFactory
  enabled: boolean
  optimizer_enabled?: boolean
  readiness_enabled?: boolean
  readiness_template_available?: boolean
  authorization_version: number
  actions: string[]
}

export function planningApi(factory: PlanningFactory, signal: AbortSignal, recheck?: () => void) {
  function denied(path: string, error: unknown): never {
    const status = (error as { response?: { status: number } })?.response?.status
    if (path !== '/access' && !signal.aborted && (status === 401 || status === 403 || status === 503))
      recheck?.()
    throw error
  }
  const config = { params: { factory_id: factory }, signal }
  return {
    async get<T>(path: string, params: Record<string, string | number> = {}) {
      return (
        await http
          .get<T>('/injection-planning' + path, {
            ...config,
            params: { ...params, factory_id: factory },
          })
          .catch((error) => denied(path, error))
      ).data
    },
    async post<T>(path: string, body: unknown) {
      // A cold full-factory projection can outlast the default 15 s HTTP budget.
      const requestConfig = (path.startsWith('/assist/') || path.startsWith('/optimizer/')) ? { ...config, timeout: 60_000 } : config
      return (
        await http.post<T>('/injection-planning' + path, body, requestConfig).catch((error) => denied(path, error))
      ).data
    },
    async upload(file: File, mode: string) {
      return (
        await http.post<{ id: string; state: string }>('/injection-planning/imports/sources', file, {
          ...config,
          params: { ...config.params, mode },
          headers: { 'Content-Type': 'application/octet-stream' },
        })
      ).data
    },
    async fieldTemplate() {
      const response = await http.get<Blob>('/injection-planning/readiness/template', { ...config, responseType: 'blob' }).catch(e => denied('/readiness/template', e))
      if (signal.aborted) return
      const url = URL.createObjectURL(response.data)
      const link = document.createElement('a')
      link.href = url
      link.download = '华兴现场资料核对模板.xlsx'
      try { link.click() } finally { setTimeout(() => URL.revokeObjectURL(url), 1000) }
    },
    async download(id: string) {
      const result = await http.get<Blob>('/injection-planning/imports/' + id + '/source', {
        ...config,
        responseType: 'blob',
      })
      if (signal.aborted) return
      const url = URL.createObjectURL(result.data)
      try {
        const a = document.createElement('a')
        a.href = url
        a.download = '接管原件.xlsx'
        a.click()
      } finally {
        setTimeout(() => URL.revokeObjectURL(url), 1000)
      }
    },
  }
}
export type PlanningApi = ReturnType<typeof planningApi>
