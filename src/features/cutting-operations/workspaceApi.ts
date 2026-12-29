import { http } from '@/lib/http'
import { CUTTING_FACTORY } from './navigation'
import type { CuttingOrder } from './ordersApi'
import type { UsageIssue } from './usageApi'
export interface Page<T> { data:T[];total:number;page:number;page_size:number;token?:string }
export interface Identity { line_id:string;order_no:string;customer:string;item_no:string }
export interface TaskRow extends Identity {
  order_progress?:{ completed:number; handed:number; target_sets:number|null; product_name:string; requested_ship_date?:string|null }
  version?:number;plan_version?:number;settlement_version?:number|null
  mode?:'sets'|'parts'|null;actual_supply?:string|null;actual_review_pending?:boolean;reported_sets?:number
  unhanded?:number;pending_receipt?:number;missing_day?:string|null;handover_draft_id?:string|null
  task_id:string;task_name:string;resource_name:string;execution:string;planned:number;reported:boolean;has_fact:boolean;daily_document_id?:string|null
  finished_early?:boolean;next_plan_day?:string|null;handed?:number
  day_completed:number;day_handed:number;completed:number;target_sets:number;returned:number;accepted:number;historical:boolean;reasons:string[]
}
export interface WorkOrder extends Identity {
  version?:number;reasons?:string[];handed?:number;unhanded?:number
  product_name:string; quantity?:string|number|null; unit?:string|null; target_sets:number|null
  needs_receipt:boolean; has_bom:boolean; reconciliation:boolean; scheduled:boolean; stale:boolean
  started_on:string|null; completed:number; task_rows:TaskRow[]
}
export interface OrderAttention {line_id:string;reasons:string[];unhanded:number}
export interface TaskView extends Page<TaskRow> {
  attention?:OrderAttention[]
  orders?:WorkOrder[]
  day:string;stats:{pending_tasks?:number;tasks:number;reported:number;unreported:number;planned:number;completed:number;handed:number;abnormal:number;unplanned_facts:number;order_changes?:number;waiting_acceptance?:number;waiting_handover?:number;unhanded?:number;abnormal_orders?:number}
}
export interface PlanningView extends Page<CuttingOrder> { stats:{total:number;scheduled:number;unscheduled:number;partial:number;review:number} }
export interface InventoryDocument {id:string;day:string;quantity:string}
export interface InventoryBatch extends InventoryDocument {
  batch_id:string;lot:string;roll_no:string;location:string;received_quantity:string
  returnable_quantity:string;return_reason:string;receipts:InventoryDocument[]
}
export interface InventoryRequest extends InventoryDocument {issues:InventoryBatch[]}
export interface InventoryRow extends UsageIssue, Identity {
  unsigned_quantity:string;issue_count?:number;requested_quantity?:string;returnable_quantity?:string;requests?:InventoryRequest[]
}
export interface InventoryMaterial {key:string;code:string;name:string;spec:string;color:string;unit:string}
export interface InventoryView extends Page<InventoryRow> {units:Record<string,Record<string,string>>;day?:string;material?:InventoryMaterial|null}
export interface StockInventoryRow extends InventoryMaterial {internal_quantity:string;outsourced_quantity:string;total_quantity:string}
export interface StockInventoryView extends Page<StockInventoryRow> {day:string}
export interface InventoryOrderBalance extends Identity {
  received_quantity:string;remaining_quantity:string;remaining_percent:string|null
  locations:Array<{execution:'internal'|'outsourced';name:string}>
}
export interface InventoryOrderBalances extends Page<InventoryOrderBalance> {
  day:string;material:InventoryMaterial|null;internal_quantity:string;outsourced_quantity:string;total_quantity:string
}
export interface CostRow extends Identity {normal:Record<string,string>;loss:Record<string,string>;completed:Record<string,string|null>;wip:Record<string,string|null>;pending_pricing:number;allocation_pending:number}
export interface CostView extends Page<CostRow> {currencies:Record<string,{normal:string;loss:string;completed:string|null;wip:string|null}>;pending_pricing:number}
export type FinancialDomain='period'|'settlement'|'payment'
export interface FrozenRecord {kind:FinancialDomain;event_id:string;document_id:string;version:number;month:string;valid:boolean;actor:string;date:string}
export interface MonthView {month:string;domains:Array<{kind:FinancialDomain;available:boolean;reason?:string;states?:Record<string,number>;count?:number}>;frozen:FrozenRecord[]}
export interface ActivityRow {order_no?:string|null;price_evidence?:{line_id:string;task_id:string;unit_price:string;currency:string;evidence:string};source:string;id:string;line_id:string;version:number;action:string;occurred_at:string;business_day:string|null;document_id:string;actor:string;reason:string;related_id:string|null;month:string|null}
const get=async<T>(path:string,params:Record<string,unknown>={})=>(await http.get<T>(`/cutting-operations/workspace/${path}`,{params:{factory_id:CUTTING_FACTORY,...params}})).data
export const workspaceApi={
  planning:(params:Record<string,unknown>)=>get<PlanningView>('planning',params),
  tasks:(params:Record<string,unknown>)=>get<TaskView>('tasks',params),
  inventory:(params:Record<string,unknown>)=>get<InventoryView>('inventory',params),
  stockInventory:(params:Record<string,unknown>)=>get<StockInventoryView>('inventory',{...params,view:'stock'}),
  orderStockBalances:(params:Record<string,unknown>)=>get<InventoryOrderBalances>('inventory',{...params,view:'order-balances'}),
  costs:(params:Record<string,unknown>)=>get<CostView>('costs',params),
  activity:(params:Record<string,unknown>)=>get<Page<ActivityRow>>('activity',params),
  masters:()=>get<{bom:number;draft:number;material:number;resource:number}>('masters'),
  monthly:(month:string)=>get<MonthView>(`months/${month}`),
}
export const businessDay=()=>new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date())
