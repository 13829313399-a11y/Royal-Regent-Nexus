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

export async function previewHuakangBSchedule(file: File, origin: 'warehouse' | 'business', asOfDate: string, signal: AbortSignal) {
  const form = new FormData()
  form.append('file', file)
  form.append('as_of_date', asOfDate)
  const started = await http.post<ScheduleJob>(base + '/jobs', form, { params: { ...params, origin },
    headers: { 'Content-Type': 'multipart/form-data' }, signal, timeout: 60_000 })
  const deadline = Date.now() + 300_000
  while (!signal.aborted && Date.now() < deadline) {
    const { data } = await http.get<ScheduleJob>(base + '/jobs/' + started.data.id, { params, signal })
    if (data.status === 'FAILED') throw new Error(data.error || '排期读取失败。')
    if (data.preview) return { id: data.id, preview: data.preview }
    await new Promise(resolve => setTimeout(resolve, 750))
  }
  throw new Error('文件预览超时，请重试。')
}

export async function mapHuakangBSchedule(id: string, overrides: Record<string, string>, signal: AbortSignal) {
  const { data } = await http.post<HuakangBSchedulePreview>(base + '/jobs/' + id + '/mapping', { overrides }, { params, signal })
  return data
}

export async function confirmHuakangBSchedule(id: string, fingerprint: string, overrides: Record<string, string>, signal: AbortSignal) {
  const { data } = await http.post<HuakangBScheduleResult>(base + '/jobs/' + id + '/confirm',
    { fingerprint, overrides }, { params, signal, timeout: 120_000 })
  return data
}

export type HuakangBEvidence = Omit<HuakangBSchedulePreview, 'fingerprint' | 'customers'> & {
  filename: string; record_id: string; batches: HuakangBScheduleResult['batches']
}

export async function listHuakangBEvidence(origin: 'warehouse' | 'business', signal: AbortSignal) {
  const { data } = await http.get<HuakangBEvidence[]>(base + '/evidence', { params: { ...params, origin }, signal })
  return data
}

export async function downloadHuakangBOriginal(digest: string, filename: string) {
  const { data } = await http.get<Blob>(base + '/original', { params: { ...params, digest }, responseType: 'blob' })
  download(data, filename)
}

export async function exportHuakangBHeyuan(file: File, signal: AbortSignal) {
  const form = new FormData()
  form.append('file', file)
  const { data } = await http.post<Blob>(base + '/export-heyuan', form, {
    params, responseType: 'blob', headers: { 'Content-Type': 'multipart/form-data' }, signal, timeout: 245_000,
  })
  if (!signal.aborted) download(data, file.name.replace(/\.xlsx$/i, '') + '_河源业务统一排期.xlsx')
}

function download(data: Blob, filename: string) {
  const url = URL.createObjectURL(data)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 0)
}
