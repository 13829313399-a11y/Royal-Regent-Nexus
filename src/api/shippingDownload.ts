import { http } from '../lib/http.js'

const historyPaths = {
  loading: '/shipping/loading-sheets',
  generated: '/shipping/generated-docs',
  w217: '/shipping/loading-sheets/w217/exports',
} as const

export function shippingHistoryDownloadRequest(kind: keyof typeof historyPaths, factoryId: string, id: string) {
  return {
    url: `${historyPaths[kind]}/${encodeURIComponent(id)}/download`,
    params: { factory_id: factoryId },
  }
}

export function shippingHistoryDownloadUrl(kind: keyof typeof historyPaths, factoryId: string, id: string) {
  const request = shippingHistoryDownloadRequest(kind, factoryId, id)
  return http.getUri({ ...request, params: { ...request.params, browser_download: true } })
}
