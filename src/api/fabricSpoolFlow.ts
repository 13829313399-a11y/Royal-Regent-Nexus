import { http } from '@/lib/http'

export interface Balances {
  variance: number; received: number; issued: number; collected: number; sent_back: number
  full: number; outside: number; empty: number; due: number
}
export interface Account extends Balances {
  account: string; supplier: string; recipient?: string
}
export interface Movement {
  balance: number; occurred_at: string
  reversible: boolean; id: string; kind: string; label: string; business_date: string; supplier: string; recipient: string
  quantity: number; source_no: string; item_code: string; original_id: string; actor: string; note: string
  supplier_account: string; recipient_account?: string
}
export interface Flow {
  totals: Balances; recipients: Account[]; suppliers: Account[]; entries: Movement[]
  business_date: string; can_operate: boolean; can_correct: boolean; revision: number
}
export type Action = 'COLLECT' | 'SEND_BACK'
export interface Handoff {
  reverse_id?: string; request_id: string; factory_id: string; action: Action; business_date: string; account: string
  revision: number; quantity: number; note: string
}
export type BatchHandoff = Omit<Handoff, 'reverse_id' | 'account' | 'quantity'> & {
  lines: { account: string; quantity: number }[]
}
export type SpoolRequest = Handoff | BatchHandoff
const path = '/warehouse-operations/fabric/spools/flow'
export const flowApi = {
  async load(factory_id: string) {
    return (await http.get<Flow>(path, { params: { factory_id } })).data
  },
  async save(body: SpoolRequest) {
    return (await http.post<{ id: string }>('lines' in body ? path + '/batch' : path, body)).data
  },
  async download(factory_id: string, revision: number) {
    return (await http.get<Blob>(path + '/export', { params: { factory_id, revision }, responseType: 'blob' })).data
  },
}
