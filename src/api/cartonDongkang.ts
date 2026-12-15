import { http } from '@/lib/http'

export type MatchState = 'MATCH' | 'NO_RECEIPT' | 'NO_BILL' | 'DIFFERENT' | 'UNPRICED' | 'REVIEW'
export interface ComparedNote {
  number: string
  bill: { file: number; row: number; amount: string; date: string; weight: string | null } | null
  sources: string[]
  accepted: string[]
  amount: string | null
  difference: string | null
  status: MatchState
  issues: string[]
}
export interface Comparison {
  period: string; factory_id: string; currency: string; source_fingerprint: string
  gross: string; deducted: string; net: string; inbound: string | null; difference: string | null
  files: { filename: string; count: number; gross: string; sheet: string; net: string
    deductions: { row: number; amount: string; label: string }[] }[]
  rows: ComparedNote[]
}
export async function compareDongkang(factory: string, period: string, currency: string, files: File[], signal: AbortSignal) {
  const form = new FormData()
  form.set('factory_id', factory)
  form.set('period', period)
  form.set('currency', currency)
  for (const file of files) form.append('files', file)
  return (await http.post<Comparison>('/carton-procurement/monthly-settlements/compare', form, {
    headers: { 'Content-Type': 'multipart/form-data' }, signal, timeout: 60000,
  })).data
}
