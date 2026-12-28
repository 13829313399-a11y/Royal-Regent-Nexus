import { http } from '@/lib/http'
import type { Command } from './api'
import type { WarehouseMaterial } from './materialsApi'
import type { CuttingOrder } from './ordersApi'
import { subtractQuantities, displayQuantity } from './quantityMath'

type Source = {line_id:string; version:number}
export interface DirectLine extends Source {
  order_no:string; product_no:string; bom_version:number; row:number; stage:string
  code:string; name:string; unit:string; fabric:boolean; warehouse:WarehouseMaterial|null
  theoretical:string; applied:string; remaining:string
}
export interface Pick extends DirectLine {
  quantity:string; chosen:WarehouseMaterial|null; basis:string; included:boolean
}
export interface Preview { lines:DirectLine[]; revision:number; fingerprint:string }
export interface Batch extends Command {
  orders:Source[]; fingerprint:string; business_date:string; due_date:string|null
  parts:Array<{line_id:string;row:number;material_id:string;material_revision:number;quantity:string;mapping_basis:string}>
}
export interface Result { batch_id:string; ids:string[]; groups:{material:WarehouseMaterial;quantity:string;count:number}[] }
// In-memory only. Authorization revalidation can remount the page during a write.
export const pendingBatches = new Map<string,Batch>()
const url='/cutting-operations/material-requests'
export const directApi={
  async preview(orders:Source[]):Promise<Preview>{
    return (await http.post(url+'/preview',{orders},{params:{factory_id:'huakang-c'}})).data
  },
  async submit(body:Batch):Promise<Result>{return (await http.post(url+'/submit',body)).data},
  async recover(body:Batch):Promise<{state:'committed';result:Result}|{state:'abandoned'}>{
    return (await http.post(url+'/recover',body)).data
  },
}

export function eligible(order:CuttingOrder) {
  return !order.needs_receipt && order.snapshot.status==='active' && !!order.current?.data.bom &&
    !order.current.data.purchase_reconciliation_required
}

export function checkPick(line:Pick) {
  if(!line.included)return ''
  if(!line.chosen)return '请对应仓库物料'
  if(line.chosen.id!==line.warehouse?.id && line.basis.trim().length<4)return '请补充对应依据'
  if(!/^\d{1,12}(?:\.\d{1,6})?$/.test(line.quantity)||!/[1-9]/.test(line.quantity))return '请填写正数，最多六位小数'
  if(subtractQuantities(line.remaining,line.quantity)?.startsWith('-'))return '超过未申请量'
  return ''
}

export function groupsOf(picks:Pick[]) {
  const result=new Map<string,{label:WarehouseMaterial|null;lines:Pick[];key:string}>()
  for(const line of picks){
    const m=line.chosen
    const key=m?JSON.stringify([m.id,m.revision,m.unit]):JSON.stringify([null,line.line_id,line.row])
    const g=result.get(key)??{label:m, lines:[], key}
    g.lines.push(line)
    result.set(key,g)
  }
  return [...result.values()].sort((a,b)=>b.lines.length-a.lines.length).map(g=>{
    const included=g.lines.filter(l=>l.included)
    const error=included.map(checkPick).find(Boolean)
    const sum=error?undefined:subtractQuantities('0',...included.map(l=>'-'+l.quantity))
    return {...g,error,count:included.length,total:sum===undefined?'—':displayQuantity(sum)}
  })
}
