import { http } from '@/lib/http'

export interface OpeningPurchaseRow {
  order_no: string
  item_no: string
  packaging_type: string
  paper_quality?: string
  specification?: string
  dimension_unit?: string
  ordered_quantity: string | number
  received_quantity: string | number
  remaining_quantity: string | number
  unit: string
  customer_code?: string
  contract_no?: string
  unit_price?: string | number
  currency?: string
  due_date?: string
}

export interface OpeningPurchaseResult {
  cutoff_date?: string
  rows: OpeningPurchaseRow[]
  errors: string[]
  warnings: string[]
  fingerprint: string
  order_count: number
  imported_count?: number
}

const base = '/carton-procurement/opening-purchases'

export async function downloadOpeningPurchaseTemplate(factoryId: string) {
  const response = await http.get<Blob>(base + '/template', {
    params: { factory_id: factoryId }, responseType: 'blob',
  })
  return response.data
}

export async function readOpeningPurchaseFile(factoryId: string, file: File, fingerprint?: string) {
  const form = new FormData()
  form.append('factory_id', factoryId)
  form.append('file', file)
  if (fingerprint !== undefined) form.append('expected_fingerprint', fingerprint)
  const response = await http.post<OpeningPurchaseResult>(base + (fingerprint === undefined ? '/preview' : '/confirm'), form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  return response.data
}
