import { http } from '@/lib/http'
import type { CustomerOrderImportPreview, WarehouseScheduleSyncResult } from '@/types/customerOrder'

export interface CustomerOrderLedgerHttpClient {
  get<T = unknown>(url: string, config?: unknown): Promise<{ data: T }>
  post<T = unknown>(url: string, data?: unknown, config?: unknown): Promise<{ data: T }>
}

export interface CustomerOrderLedgerCapabilities {
  jp_enquiries?: boolean
  huakang_b_export?: boolean
  ledger_export?: boolean
  indonesia_schedule_import?: boolean
  cutting_dispatch_enabled?: boolean
  read: boolean
  write: boolean
  dispatch: boolean
  shipment_confirm: boolean
  inbox_read: boolean
  inbox_receive: boolean
}

interface JpScheduleStage {
  stage: string
  as_of: string
}

export interface CustomerOrderLedgerLine {
  jp_converted?: boolean
  jp_schedule?: JpScheduleStage
  id: string
  factory_id: string
  customer_code: string
  customer_name: string
  reference_no: string
  product_no: string
  quantity: string
  shipped_quantity: string
  remaining_quantity: string
  status: 'active' | 'cancelled'
  version: number
  revision: number
  cutting_dispatched?: boolean
  dispatch_status: 'unsent' | 'sent' | 'changed'
  data: Record<string, unknown>
  created_at: string
  updated_at: string
}

export interface JpEnquiryLedgerLine extends Pick<CustomerOrderLedgerLine,
  'id' | 'factory_id' | 'customer_code' | 'customer_name' | 'reference_no' | 'product_no' |
  'quantity' | 'created_at' | 'updated_at'> {
  status: 'enquiry'
  jp_conflict?: boolean
  jp_schedule?: JpScheduleStage
  data: Record<string, string>
}

export type CustomerOrderLedgerItem = CustomerOrderLedgerLine | JpEnquiryLedgerLine

export interface CustomerOrderLedgerList {
  items: CustomerOrderLedgerItem[]
  total: number
  page: number
  page_size: number
  customers: Array<{ code: string; name: string }>
}

export interface CustomerOrderLedgerDetail {
  jp_enquiry?: JpEnquiryLedgerLine
  line: CustomerOrderLedgerLine
  versions: Array<{ version: number; data: Record<string, unknown>; reason: string; actor: string; created_at: string }>
  dispatches: Array<{ id: string; recipient: string; version: number; status: 'sent' | 'received'; created_at: string; received_at: string | null; received_by: string | null }>
  shipments: Array<{ id: string; quantity: string; ship_date: string; document_no: string; note: string; actor: string; created_at: string; reversed: boolean; reversal_reason: string }>
  sources: Array<{ id: string; file_name: string; kind: string }>
}

export type CustomerOrderLedgerView = 'all' | 'unshipped' | 'shipped' | 'cancelled' | 'needs_info'

function query(params: Record<string, string | number | undefined>) {
  const search = new URLSearchParams()
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== '') search.set(key, String(value))
  })
  return search.toString()
}

export function customerOrderLedgerSourceUrl(sourceId: string, factoryId: string) {
  const base = String(import.meta.env?.VITE_API_BASE_URL ?? '/api').replace(/\/+$/, '')
  return `${base}/customer-order-ledger/sources/${encodeURIComponent(sourceId)}?${query({ factory_id: factoryId })}`
}

export function createCustomerOrderLedgerApi(client: CustomerOrderLedgerHttpClient = http) {
  const base = '/customer-order-ledger'
  return {
    async capabilities(factoryId: string) {
      return (await client.get<CustomerOrderLedgerCapabilities>(`${base}/capabilities?${query({ factory_id: factoryId })}`)).data
    },
    async list(factoryId: string, options: { customerCode?: string; view?: CustomerOrderLedgerView; jpEnquiries?: 'include' | 'only'; q?: string; page?: number; pageSize?: number } = {}) {
      return (await client.get<CustomerOrderLedgerList>(`${base}/lines?${query({
        factory_id: factoryId,
        customer_code: options.customerCode,
        view: options.view ?? 'all',
        jp_enquiries: options.jpEnquiries,
        q: options.q,
        page: options.page ?? 1,
        page_size: options.pageSize ?? 50,
      })}`)).data
    },
    async exportHeyuan(factoryId: string, filters: { customerCode: string; view: CustomerOrderLedgerView | 'enquiries'; q: string }, signal: AbortSignal) {
      const params = query({ factory_id: factoryId, customer_code: filters.customerCode, view: filters.view, q: filters.q })
      const { data } = await client.post<Blob>(`${base}${factoryId === 'huakang-b' ? '/huakang-b' : ''}/export-heyuan?${params}`, null,
        { responseType: 'blob', timeout: 245000, signal })
      if (!(data instanceof Blob) || !data.size || /json|text\//i.test(data.type)) throw new Error('没有收到有效的排期文件')
      return data
    },
    async detail(id: string, factoryId: string) {
      return (await client.get<CustomerOrderLedgerDetail>(`${base}/lines/${encodeURIComponent(id)}?${query({ factory_id: factoryId })}`)).data
    },
    async importIndonesia(id: string, factoryId: string, revision: number, source: 'RRI' | 'RRM') {
      return (await client.post<{ id: number }>(`${base}/lines/${encodeURIComponent(id)}/indonesia-schedule?${query({ factory_id: factoryId })}`,
        { expected_revision: revision, source }, { headers: { 'X-Nexus-Shipping': '1' } })).data
    },
    async amend(id: string, factoryId: string, payload: { expected_revision: number; quantity: string; requested_ship_date: string; note: string; reason: string }) {
      return (await client.post<CustomerOrderLedgerLine>(`${base}/lines/${encodeURIComponent(id)}/amend?${query({ factory_id: factoryId })}`, payload)).data
    },
    async cancel(id: string, factoryId: string, payload: { expected_revision: number; reason: string }) {
      return (await client.post<CustomerOrderLedgerLine>(`${base}/lines/${encodeURIComponent(id)}/cancel?${query({ factory_id: factoryId })}`, payload)).data
    },
    async restore(id: string, factoryId: string, payload: { expected_revision: number; reason: string; confirmed: true; notify_recipients: boolean }) {
      return (await client.post<CustomerOrderLedgerLine>(`${base}/lines/${encodeURIComponent(id)}/restore?${query({ factory_id: factoryId })}`, payload)).data
    },
    async dispatch(id: string, factoryId: string, payload: { expected_revision: number; recipients: Array<'pmc' | 'warehouse' | 'injection' | 'cutting'> }) {
      return (await client.post<CustomerOrderLedgerLine>(`${base}/lines/${encodeURIComponent(id)}/dispatch?${query({ factory_id: factoryId })}`, payload)).data
    },
    async confirmShipment(id: string, factoryId: string, payload: { expected_revision: number; idempotency_key: string; quantity: string; ship_date: string; document_no: string; note: string }) {
      return (await client.post<CustomerOrderLedgerLine>(`${base}/lines/${encodeURIComponent(id)}/shipments?${query({ factory_id: factoryId })}`, payload)).data
    },
    async reverseShipment(id: string, factoryId: string, payload: { expected_revision: number; reason: string }) {
      return (await client.post<CustomerOrderLedgerLine>(`${base}/shipments/${encodeURIComponent(id)}/reverse?${query({ factory_id: factoryId })}`, payload)).data
    },
    async previewOrderOnly(customerCode: string, poFiles: File[], receivedDate: string, factoryId: string) {
      const payload = new FormData()
      payload.append('factory_id', factoryId)
      payload.append('received_date', receivedDate)
      poFiles.forEach(file => payload.append('po_files', file))
      return (await client.post<CustomerOrderImportPreview>(`${base}/preview/${encodeURIComponent(customerCode)}`, payload,
        { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 300_000 })).data
    },
    async importConfirmed(customerCode: string, payload: FormData) {
      return (await client.post<{ items: CustomerOrderLedgerLine[]; created_count: number; existing_count: number; reconciled_count: number; advisory_count?: number; schedule_sync?: { initialized: boolean; native_output_required?: boolean; added: number; reused: number; pending: number }; warnings?: string[]; unapplied_count?: number; warehouse_sync?: WarehouseScheduleSyncResult | null; warehouse_retry_file?: { file_name: string; content_base64: string } }>(
        `${base}/imports/${encodeURIComponent(customerCode)}`,
        payload,
        // Leave room for the bounded worker to stop and return its final save/sync result.
        { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 300_000 },
      )).data
    },
  }
}

export const customerOrderLedgerApi = createCustomerOrderLedgerApi()
