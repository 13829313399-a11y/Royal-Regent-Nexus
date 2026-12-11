import { http } from '@/lib/http'

export interface OrderStockReturnLine {
  order_line_id: string
  location_id: string
  location_label: string
  packaging_type: string
  paper_quality: string
  specification: string
  dimension_unit: string
  unit: string
  safe_quantity: string
  blockers: string[]
}

export interface OrderStockReturnCommand {
  factory_id: string
  request_id: string
  expected_revision: number
  source_fingerprint: string
  return_date: string
  reason: string
  action: 'RETURN'
  lines: (Pick<OrderStockReturnLine, 'order_line_id' | 'location_id'> & { quantity: string })[]
}

export interface OrderStockReturnPreview {
  order_no: string
  revision: number
  status: string
  source_fingerprint: string
  blockers: string[]
  lines: OrderStockReturnLine[]
}

const orderReturnPath = (orderNo: string) => `/carton-procurement/orders/${encodeURIComponent(orderNo)}/return-stock`

export const cartonOrderStockReturnApi = {
  async preview(factory: string, orderNo: string, signal?: AbortSignal) {
    const response = await http.get<OrderStockReturnPreview>(orderReturnPath(orderNo), { params: { factory_id: factory }, signal })
    return response.data
  },
  async submit(orderNo: string, body: OrderStockReturnCommand, signal?: AbortSignal) {
    const { action: _action, ...payload } = body
    await http.post(orderReturnPath(orderNo), payload, { signal })
  },
}
