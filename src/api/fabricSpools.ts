import { http } from '@/lib/http'

export type SpoolPartyType = 'SUPPLIER' | 'WORKSHOP'
export type SpoolDirection = 'LEND' | 'RETURN'

export interface SpoolEntryCreate {
  factory_id: string
  request_id: string
  business_date: string
  party_type: SpoolPartyType
  party_name: string
  direction: SpoolDirection
  quantity: number
  note: string
}

export interface SpoolParty {
  party_key: string
  party_name: string
  party_type: SpoolPartyType
  lent: number
  returned: number
  outstanding: number
}

export interface SpoolEntry extends Omit<SpoolEntryCreate, 'factory_id'> {
  party_key: string
  lent: number
  returned: number
  actor_name: string
  occurred_at: string
}

export interface SpoolLedger {
  factory_id: string
  business_date: string
  revision: number
  outstanding: number
  can_operate: boolean
  parties: SpoolParty[]
  entries: (SpoolEntry & { outstanding: number })[]
}

const path = '/warehouse-operations/fabric/spools'

export const fabricSpoolApi = {
  async ledger(factory_id: string, signal?: AbortSignal) {
    return (await http.get<SpoolLedger>(path, { params: { factory_id }, signal })).data
  },
  async post(command: SpoolEntryCreate) {
    return (await http.post<SpoolEntry>(path, command)).data
  },
  async export(factory_id: string, revision: number) {
    return (await http.get<Blob>(`${path}/export`, { params: { factory_id, revision }, responseType: 'blob' })).data
  },
}
