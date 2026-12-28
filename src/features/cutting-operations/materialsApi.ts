import { http } from '@/lib/http'
import type { Command, MaterialData } from './api'
export type MaterialAction = 'request' | 'receive' | 'void' | 'close' | 'reuse'
export interface WarehouseMaterial { id: string; code: string; name: string; revision: number; unit: string; category: string; spec: string; color: string }
interface Receiver { username:string; name:string; department:string; role:string }
export interface MaterialCommand extends Command { lines?: Array<{ original_id:string; quantity:string }>; business_date: string; original_id?: string; quantity?: string; task_id?: string; plan_version?: number; row?: number; material_id?: string; material_revision?: number; mapping_basis?: string; due_date?: string|null }
export interface MaterialRequestRow {
  due_date?: string|null; accepted_plan_version?: number; history?: Array<{id:string;original_id:string;kind:string;date:string;occurred_at:string;actor:string;reason:string;quantity:string;reversed:boolean;plan_version?:number|null}>
  id: string; date: string; quantity: string; issued_quantity: string; unit: string; item_code: string; item_name: string; closed: boolean; close_reason: string; reason: string
  context: { scope?:'order'; target_sets?:number; order_version?:number; batch_id?:string; group_quantity?:string; dispatch_id?: string; bom_id?: string; resource_id?: string; resource_version?: number; order_no: string; plan_version: number|null; bom_version: number; task_id: string; task_name: string; resource_name: string; execution: string; row: number; mapping_basis: string; cutting_material: MaterialData & {code:string}; warehouse_material: WarehouseMaterial }
  issues: Array<{ id:string; batch_id?:string; source_no?:string; date:string; quantity:string; received_quantity:string; returned_quantity:string; reversed:boolean; lot:string; roll_no:string; location:string }>
  receipts: Array<{id:string;original_id:string;date:string;quantity:string;reason:string;actor:string;receiver?:Receiver|null;occurred_at?:string;reversed:boolean}>
}
export interface MaterialTotals {
  basis_plan_version?:number|null;basis_target_sets?:number|null
  dispatch_id: string; bom_id: string; bom_version: number; task_id: string; resource_id: string; resource_version: number; row: number
  task_name: string; material_name: string; unit: string; theoretical_quantity: string|null
  requested_quantity: string; effective_requested_quantity: string; issued_quantity: string; received_quantity: string; returned_quantity: string; net_received_quantity: string; outstanding_quantity: string; exceeds_theoretical: boolean
}
export interface MaterialLedger { receiver?:Receiver|null; revision: number; requests: MaterialRequestRow[]; totals?: MaterialTotals[] }
export interface SupplyTask {task_id:string;resource_id:string;target_sets:number;date_basis:'actual'|'estimated'}
export interface SupplyStatus {
  ids:string[]; date:string|null; ready:boolean; supported:number
  rows:Array<{row:number; unit:string; required:string; available:string; shortage:string}>
}
export interface PlanSupply { direct:boolean; snapshot:string; tasks:Record<string,SupplyStatus> }
const base = '/cutting-operations'
export const materialApi = {
  async planSupply(id:string,version:number,tasks:SupplyTask[]):Promise<PlanSupply> {
    return (await http.post(`${base}/orders/${encodeURIComponent(id)}/plan-supply`,
      {factory_id:'huakang-c',expected_version:version,tasks})).data
  },
  async catalog(q='',page=1):Promise<{items:WarehouseMaterial[];total:number;page:number}> { return (await http.get(`${base}/warehouse-materials`,{params:{factory_id:'huakang-c',q,page}})).data },
  async read(id:string):Promise<MaterialLedger> { return (await http.get(`${base}/orders/${encodeURIComponent(id)}/materials`,{params:{factory_id:'huakang-c'}})).data },
  async post(id:string,action:MaterialAction,body:MaterialCommand) { return (await http.post(`${base}/orders/${encodeURIComponent(id)}/materials/${action}`,body)).data },
  async recover(id:string,action:MaterialAction,command:MaterialCommand):Promise<{state:'committed'|'abandoned'}> { return (await http.post(`${base}/orders/${encodeURIComponent(id)}/material-operations/recover`,{action,command})).data },
}
