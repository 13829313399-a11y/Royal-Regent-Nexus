import { http } from '@/lib/http'

export interface POPriceReference {
  revision: number
  file_name: string
  count: number
  updated_at: string
  can_write?: boolean
}
const path = (customer: string) => `/customer-order-prices/${encodeURIComponent(customer)}`
export const customerOrderPrices = {
  async status(factory: string, customer: string) {
    return (await http.get<POPriceReference>(path(customer), { params: { factory_id: factory } })).data
  },
  async upload(factory: string, customer: string, revision: number, file: File) {
    const body = new FormData()
    body.append('factory_id', factory)
    body.append('expected_revision', String(revision))
    body.append('file', file)
    return (await http.post<POPriceReference>(path(customer), body, { headers: { 'Content-Type': 'multipart/form-data', 'X-Customer-PO-Prices': '1' } })).data
  },
  async download(factory: string, customer: string, kind: 'template' | 'current') {
    return (await http.get<Blob>(`${path(customer)}/${kind}`, { params: { factory_id: factory }, responseType: 'blob' })).data
  },
}
