import { http } from '@/lib/http'
export type FeeAction='QUOTE'|'PRICE'|'CONFIRM'|'UNCONFIRM'|'DEDUCTION'|'VOID_DEDUCTION'|'FREE_REWORK'
export interface FeeCommand {
 factory_id:'huakang-c';request_id:string;expected_revision:number;action:FeeAction;business_date:string
 processor_id?:string;item_code?:string;process_state?:string;unit?:string;purpose?:string
 task_id?:string;target_id?:string;source_no?:string;amount?:string;free?:boolean;reason:string
}
export interface FeeLine {
 id:string;task_id:string;task_no:string;processor_id:string;processor:string;source_no:string;source_line:string;item_code:string;item_name:string;unit:string
 quantity:string;business_date:string;pricing_basis?:string;quality_status?:string;kind:'NORMAL'|'REWORK'|'DEDUCTION'|'REVERSAL'|'DEDUCTION_REVERSAL';rate:string|null;amount:string|null;free:boolean;quote_id:string;price_basis:string;price_date:string;confirmed:boolean;reversed:boolean
}
export interface FeeReport {
 revision:number;month?:string;archive_version?:string;archive_current?:boolean;archive_status?:'ARCHIVED'|'LEGACY_NO_SNAPSHOT';rows:FeeLine[];pending_count:number;known_signed_amount:string;confirmed_payable:string;processing_amount?:string;deduction_amount?:string
 quotes:{id:string;processor_id:string;processor:string;effective_date:string;item_code:string;process_state:string;unit:string;purpose:string;amount:string;free:boolean;reason:string}[]
 tasks:{id:string;source_no:string;processor:string;item_code:string;unit:string;reversed:boolean}[]
 permissions:{read:boolean;maintain:boolean;confirm:boolean}
 events:{id:string;kind:string;business_date:string;actor_name:string;occurred_at:string;evidence:Record<string,unknown>}[]
}
const base='/warehouse-operations/semi/fees'
export const semiFeesApi={
 async view(q:{processor_id:string;date_from:string;date_to:string;month?:string;archive_version?:string;task_id?:string}) {return (await http.get<FeeReport>(base,{params:{factory_id:'huakang-c',...q}})).data},
 async submit(p:FeeCommand){return (await http.post(base,p)).data},
 async download(q:{processor_id:string;date_from:string;date_to:string;month?:string;archive_version?:string;task_id?:string},version:number){return (await http.get<Blob>(base+'/export',{params:{factory_id:'huakang-c',...q,version},responseType:'blob'})).data},
}
