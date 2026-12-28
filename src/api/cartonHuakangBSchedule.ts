import { http } from '@/lib/http'

const base = '/carton-procurement/huakang-b-schedule'
const params = { factory_id: 'huakang-b' }

export interface HuakangBMappingRow {
  remembered?: boolean
  source_customer: string
  customer_code: string
  customer_name: string
  state: 'MAPPED' | 'AMBIGUOUS' | 'UNMATCHED' | 'RESTRICTED'
  active_count: number
  history_count: number
  source_rows: number[]
  history_rows: number[]
  candidate_codes: string[]
}

export interface HuakangBSchedulePreview {
  source_sheet?: string
  source_warnings?: string[]
  jp_customer?: string
  section_counts?: Record<string, number>
  jp_complete?: boolean
  jp_changes?: {
    holds: Record<string, string>
    inspected: number
    changed: string[]
    cancelled: string[]
    restored: string[]
  }
  held_items?: string[]
  order_count?: number
  ledger?: { created: number; updated: number; unchanged: number }
  fingerprint: string
  archive_key: string
  as_of_date: string
  active_count: number
  history_count: number
  customer_count: number
  unresolved_count: number
  mapping: HuakangBMappingRow[]
  customers: { code: string; name: string }[]
}

interface ScheduleJob {
  id: string
  status: 'PROCESSING' | 'READY' | 'FAILED' | 'COMPLETED'
  error?: string
  preview?: HuakangBSchedulePreview
}

export interface HuakangBScheduleResult {
  preview: HuakangBSchedulePreview
  batches: { batch_id: string; customer_code: string; row_count: number; history_count: number; duplicate: boolean }[]
}

export function releaseHuakangBPreview(id: string) {
  // Closing the page may interrupt this request. The server TTL is still the fallback.
  return http.post(base + '/jobs/' + id + '/release', null, { params }).catch(() => undefined)
}

export async function previewHuakangBSchedule(
  file: File, origin: 'warehouse' | 'business', asOfDate: string, signal: AbortSignal,
  pending?: { id?: string; started: (id: string) => void; failed: () => void },
) {
  let id = pending?.id
  if (!id) {
    const form = new FormData()
    form.append('file', file)
    form.append('as_of_date', asOfDate)
    if (pending) form.append('temporary', 'true')
    const started = await http.post<ScheduleJob>(base + '/jobs', form, { params: { ...params, origin },
      headers: { 'Content-Type': 'multipart/form-data' }, signal, timeout: 60_000 })
    id = started.data.id
    pending?.started(id)
  }
  const deadline = Date.now() + 300_000
  while (!signal.aborted && Date.now() < deadline) {
    const { data } = await http.get<ScheduleJob>(base + '/jobs/' + id, { params, signal })
    if (data.status === 'FAILED') {
      if (!signal.aborted) pending?.failed()
      throw new Error(data.error || '排期读取失败。')
    }
    if (data.preview) return { id: data.id, preview: data.preview }
    await new Promise(resolve => setTimeout(resolve, 750))
  }
  throw new Error('文件预览超时，请重试。')
}

export async function mapHuakangBSchedule(id: string, overrides: Record<string, string>, signal: AbortSignal, asOfDate?: string) {
  const { data } = await http.post<HuakangBSchedulePreview>(base + '/jobs/' + id + '/mapping', { overrides, as_of_date: asOfDate }, { params, signal })
  return data
}

export async function confirmHuakangBSchedule(id: string, fingerprint: string, overrides: Record<string, string>, signal: AbortSignal, asOfDate?: string) {
  const { data } = await http.post<HuakangBScheduleResult>(base + '/jobs/' + id + '/confirm',
    { fingerprint, overrides, as_of_date: asOfDate }, { params, signal, timeout: 120_000 })
  return data
}

export type HuakangBEvidence = Omit<HuakangBSchedulePreview, 'fingerprint' | 'customers'> & {
  filename: string; record_id: string; batches: HuakangBScheduleResult['batches']
}

export async function listHuakangBEvidence(origin: 'warehouse' | 'business', signal: AbortSignal) {
  const { data } = await http.get<HuakangBEvidence[]>(base + '/evidence', { params: { ...params, origin }, signal })
  return data
}

export async function downloadHuakangBArchive(batchId: string, digest: string, filename: string,
  kind: 'original' | 'archive-heyuan', signal: AbortSignal) {
  const { data } = await http.get<Blob>(base + '/' + kind, {
    params: { ...params, batch_id: batchId, digest }, responseType: 'blob', signal, timeout: 245_000,
  })
  if (signal.aborted) return
  if (kind === 'archive-heyuan') downloadHuakangBHeyuan(data, filename)
  else download(data, filename)
}

export async function prepareHuakangBHeyuan(source: File | string, signal: AbortSignal) {
  const options = { params, responseType: 'blob' as const, signal, timeout: 245_000 }
  if (typeof source === 'string') {
    const { data } = await http.post<Blob>(base + '/jobs/' + source + '/export-heyuan', null, options)
    return data
  }
  const form = new FormData()
  form.append('file', source)
  const { data } = await http.post<Blob>(base + '/export-heyuan', form, {
    ...options, headers: { 'Content-Type': 'multipart/form-data' },
  })
  return data
}

export function downloadHuakangBHeyuan(data: Blob, filename: string) {
  download(data, filename.replace(/\.xlsx$/i, '') + '_河源业务统一排期.xlsx')
}

function download(data: Blob, filename: string) {
  const url = URL.createObjectURL(data)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 0)
}
