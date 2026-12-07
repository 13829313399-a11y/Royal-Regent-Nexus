export interface OutboundRow {
  id: number
  po_item_id?: number
  po_no?: string
  material_id?: number
  qty?: number
  out_date?: string
  notes?: string
  created_at?: string
  material_name?: string
  spec?: string
  product_code?: string
  supplier?: string
  received_qty?: number
  total_out?: number
  available_qty?: number
  allocated_qty?: number
  unallocated_qty?: number
}
export interface SummaryRow {
  po_no?: string
  material_id?: number
  total_out?: number
}
export interface StockRow {
  po_item_id: number
  po_id: number
  po_no?: string
  supplier?: string
  material_id?: number
  product_code?: string
  material_name?: string
  spec?: string
  purchase_qty?: number
  received_qty?: number
  total_out?: number
  available_qty?: number
  purchase_unit?: string
}
export interface LedgerRow {
  movement_id: string
  po_item_id: number
  movement_date?: string
  movement_type: 'receipt' | 'outbound'
  reference_no?: string
  po_no?: string
  product_code?: string
  material_name?: string
  spec?: string
  in_qty?: number
  out_qty?: number
  balance?: number
  notes?: string
}
export interface AuditRow {
  id: number
  occurred_at?: string
  username?: string
  module?: string
  action?: string
  entity_type?: string
  entity_id?: string
  summary?: string
  ip_address?: string
}
