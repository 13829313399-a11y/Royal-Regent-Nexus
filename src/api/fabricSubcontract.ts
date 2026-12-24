import { http } from '@/lib/http'

export const processes = ['捆条', '贴合', '电绣', '丝印'] as const
export type Process = typeof processes[number]
export const stageLabels = {
  SELECT: '选入原料', ADD_INPUT: '追加投入', SEND: '原料实发', RAW_RETURN: '原料退回', REWORK: '退厂返工',
  SIGN: '加工厂签收', DELIVER: '加工厂送达', CUTOVER_RAW_RETURN: '期初在外原料退回',
  RECEIVE: '回仓点收', ISSUE: '领用发料', VOID: '更正凭证', SOURCE: '补录来源', CLOSE: '手动结单',
} as const
type EventStage = keyof typeof stageLabels
export type Stage = Exclude<EventStage, 'CUTOVER_RAW_RETURN'>
export const actionLabels = {
  ...stageLabels, SEND: '发给加工厂', DELIVER: '加工厂送回', RECEIVE: '点收已到货', ISSUE: '部门领用',
} as const
export interface Quote {
  id: string; processor_id: string; process: Process; item_code: string; specification: string
  unit: string; unit_price: string; minimum: string; effective_date: string; basis: string; actor: string; recorded_at: string
}
export interface OrderPricing extends Pick<Quote, 'unit'|'unit_price'|'minimum'|'basis'|'effective_date'|'actor'|'recorded_at'> {
  billing_quantity?: string | null; business_date: string
  quote_id: string; original_price: string; price_reason: string
}
export interface FeeLine {
  id: string; receipt_id: string; output_id: string; business_date: string; voucher: string; quantity: string
  unit: string; unit_price: string | null; minimum: string | null; amount: string | null
  pending_amount?: string | null
  physical_quantity: string; physical_unit: string; kind: 'NORMAL' | 'REWORK' | 'MINIMUM'
}
export interface Processor {
  cutoff_day?: number | null
  id: string; code: string; name: string; processes: Process[]; contact: string; phone: string; active: boolean
}
export interface Material {
  revision?: number
  id: string; item_code: string; item_name: string; unit: string; material_category: string
}
export interface Batch extends Material {
  lot: string; roll_no: string; location: string; location_id: string; available?: string; output_id?: string; quality_status?: string; customer_name?: string; cutover_raw_outside?: string
}
export interface ReworkBatch extends Batch {
  available: string; rework_limit: string
}
export interface RawAllocation {
  send_id: string; quantity: string; output_quantity: string
}
export interface RawAllocationFact extends RawAllocation {
  stock_issue_id: string; batch_id: string; root_batch_id: string; customer_name: string; item_code: string
  item_name: string; unit: string; lot: string; roll_no: string; priced_quantity: string; free_quantity: string
}
export interface SubPackage {
  kind: '饼' | '捆'; count: number; quantity_per_package: string
}
export interface SubAttribution {
  quantity: string; sources: string[]
  shares: { customer_name: string; inventory_owner?: string; quantity: string; amounts: Record<string, string>; unpriced: boolean }[]
}
export interface LossApproval {
  id: string; order_id: string; status: 'PENDING' | 'APPROVED' | 'RETURNED'; business_date: string
  submitted_at: string; submitted_by: string; reason: string; decision_note: string
  decided_at: string; decided_by: string; closure_id: string
  shortfalls: NonNullable<OrderEvent['shortfalls']>; raw_loss: RawAllocationFact[]
  rework_loss: { rework_id: string; quantity: string; item_name: string; unit: string }[]
}
export interface Output extends Material {
  article_no?: string; specification?: string; pricing?: OrderPricing | null
  estimated_amount?: string | null; material_id?: string
  planned: string; delivered: string; received: string; outstanding: string; undelivered: string; uncounted: string; available: string
  closed_shortfall?: string; reworked?: string
}
export interface OrderEvent {
  responsibility?: 'US' | 'PROCESSOR' | 'SHARED'
  rework_unit_price?: string | null; fee_reason?: string; allocation_basis?: 'SAME_MATERIAL_WEIGHTED'
  id: string; kind: EventStage; target_id: string; business_date: string; recorded_at: string; quantity: string; unit: string;
  item_name: string; voucher: string; actor: string; voided: boolean; reason?: string; stock_id?: string;
  shortfalls?: { output_id: string; item_name: string; quantity: string; unit: string }[]
  recipient?: string; destination?: string; remaining?: string; returnable?: string; legacy?: boolean
  lot?: string; roll_no?: string; location?: string; batch?: Batch; output_id?: string
  unallocated?: string; raw_source?: Batch & { customer_name?: string }
  attribution?: SubAttribution; allocations?: RawAllocationFact[]; packaging?: SubPackage[]
  rework_id?: string; approval_id?: string; approved_by?: string; cutover?: { import_id: string }
}
export function subcontractReturnable(event: OrderEvent) {
  return event.cutover ? event.returnable : event.unallocated ?? event.returnable
}
export interface EngineeringMaterial extends Material {
  planned: string; net_sent: string
}
export interface SubOrder {
  fee_version?: number
  fee_lines?: FeeLine[]
  order_costs?: { output_id:string; item_name:string; quantity:string; unit:string; currency:string;
    average:string | null; totals:Record<string,string>; pending:boolean }[]
  incidents?: { id:string; handling:'DEDUCTION'|'REMAKE'|'LOSS'; voucher:string; business_date:string;
    reason:string; disposition:string; deduction:string; extra:string; quantity?:string | null; unit:string }[]
  requirements?: EngineeringMaterial[]
  customer_name?: string
  id: string; process: Process; processor: Processor; business_date: string; due_date: string; source_no: string; fkb_no?: string; previous_order_id?: string | null;
  inputs: (Batch & { planned: string; sent: string; returned?: string; net_sent?: string })[]
  outputs: Output[]; batches: Batch[]; rework_batches?: ReworkBatch[]; events: OrderEvent[]
  closure?: OrderEvent | null
  loss_approvals?: LossApproval[]
  trace_attribution?: boolean
  other_movements: { id: string; kind: 'ISSUE'|'TRANSFER'|'RETURN'|'CORRECTION'; business_date: string; actor: string;
    voucher: string; recipient: string; destination: string; item_name: string; quantity: string; unit: string; reversed: boolean }[]
}
export interface SubWorkspace {
  quotes?: Quote[]
  revision: number; processors: Processor[]; materials: Material[]; stock: Batch[]; orders: SubOrder[];
  locations: { id: string; label: string; category: string; status: string }[];
  can_operate: boolean; can_correct: boolean; can_manage: boolean; can_approve_loss?: boolean; can_confirm_settlement?: boolean
}
export interface StatementComparison {
  preview_hash: string
  checks: { row:number; scope:string; supplier:Record<string,string>; system:string | null; issues:string[] }[]
  missing: string[]
}
export interface SettlementPreview {
  start: string; through: string; payable: string | null; preview_hash: string; revision: number; confirmable: boolean
  lines: { id: string; order_id: string; fkb_no?: string; receipt_id?: string; item_code?: string;
    article_no?: string; item_name?: string; voucher: string; kind: string; business_date: string;
    quantity: string | null; unit: string; amount: string | null; carried?: boolean }[]
  history: { id: string; start: string; through: string; payable: string }[]
}
const base = '/warehouse-operations/fabric/subcontract'
export const subcontractApi = {
  async processors(): Promise<SubWorkspace> {
    const response = await http.get<Pick<SubWorkspace, 'processors'|'revision'|'can_manage'|'quotes'|'materials'>>(base+'/processors', {params:{factory_id:'huakang-c'}})
    return {...response.data, orders:[], stock:[], materials:response.data.materials ?? [], locations:[], can_correct:false, can_operate:false}
  },
  async preview(body: Record<string, unknown>) {
    return (await http.post<Pick<SubOrder, 'outputs'>>(base + '/orders/preview', body)).data
  },
  async workspace() { return (await http.get<SubWorkspace>(base, { params: { factory_id: 'huakang-c' } })).data },
  async save(path: string, body: Record<string, unknown>) {
    return (await http.post<{ id?: string; order_id?: string; status?: LossApproval['status']; approval?: LossApproval }>(base + path, body)).data
  },
  async statement(processor_id: string, through: string) {
    return (await http.get<SettlementPreview>(base + '/settlements',
      { params: { factory_id:'huakang-c', processor_id, ...(through ? { through } : {}) } })).data
  },
  async compareStatement(processor_id: string, through: string, file: File) {
    const form = new FormData()
    form.append('file', file)
    return (await http.post<StatementComparison>(base+'/settlements/compare', form,
      { params:{ factory_id:'huakang-c', processor_id, through }, headers:{ 'Content-Type':'multipart/form-data' } })).data
  },
  async statementExport(processor_id: string, through: string, statement_id?: string) {
    return (await http.get<Blob>(base + '/settlements/export',
      { params: { factory_id:'huakang-c', processor_id, ...(through ? { through } : {}),
        ...(statement_id ? { statement_id } : {}) }, responseType:'blob' })).data
  },
  async export(params: { processor_id: string; month?: string; date_from?: string; date_to?: string }) {
    return (await http.get<Blob>(base + '/export', { params: { factory_id: 'huakang-c', ...params }, responseType: 'blob' })).data
  },
}
export function subcontractOrderLink(id: string, record?: string) {
  return { path: '/modules/pmc-warehouse/fabric-warehouse/inventory', query: {
    factory: 'huakang-c', view: 'subcontract', subcontract_id: id, subcontract_record: record,
  } }
}
export const warehouseDay = () => new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date())
export const batchLabel = (b: Batch) => [b.item_code, b.item_name, b.location, b.lot && '缸 ' + b.lot,
  b.roll_no && '卷 ' + b.roll_no, b.available && '可用 ' + b.available + ' ' + b.unit].filter(Boolean).join(' · ')
