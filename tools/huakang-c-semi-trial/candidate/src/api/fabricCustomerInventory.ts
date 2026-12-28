import { http } from '@/lib/http'

export const unassignedCustomer = '未注明客户'
const path = '/warehouse-operations/fabric'
const factory_id = 'huakang-c'

export interface CustomerInventoryQuery {
  through?: string
  customer?: string
  search?: string
  warehouse?: string
  location_key?: string
  currency?: string
}
export interface CustomerInventoryQuantities {
  unit: string
  quantity: string
  unpriced_quantity: string
  conversion_quantity: string
}
export interface CustomerInventoryBatch extends CustomerInventoryQuantities {
  id: string; original_batch_id: string; item_code: string; item_name: string
  customer_name: string; currency: string; amount: string | null
  unit_price: string | null; price_unit: string; price_basis: string
  status: 'VALUED' | 'UNPRICED' | 'CONVERSION'
  source_no: string; source_document: string; receipt_date: string
  warehouse: string; location: string; location_key: string
}
export interface CustomerInventoryItem extends CustomerInventoryQuantities {
  item_code: string; item_name: string; amount: string | null; batches: CustomerInventoryBatch[]
}
export interface CustomerInventoryGroup {
  customer_name: string; currency: string; amount: string | null; batch_count: number
  units: CustomerInventoryQuantities[]; items: CustomerInventoryItem[]
}
export interface CustomerInventoryReport {
  version: string; groups: CustomerInventoryGroup[]; units: CustomerInventoryQuantities[]; batch_count: number
  options: { customers: string[]; currencies: string[]; warehouses: string[]; locations: { key: string; label: string; warehouse: string }[] }
}

export const fabricCustomerInventoryApi = {
  async suggestions(search: string, signal?: AbortSignal) {
    return (await http.get<{ items: string[] }>(`${path}/customer-names`, { params: { factory_id, search }, signal })).data.items
  },
  async report(query: CustomerInventoryQuery, signal?: AbortSignal) {
    return (await http.get<CustomerInventoryReport>(`${path}/customer-inventory`, { params: { factory_id, ...query }, signal })).data
  },
  async export(query: CustomerInventoryQuery, version: string) {
    return (await http.get<Blob>(`${path}/customer-inventory`, { params: { factory_id, ...query, export: true, version }, responseType: 'blob' })).data
  },
}
