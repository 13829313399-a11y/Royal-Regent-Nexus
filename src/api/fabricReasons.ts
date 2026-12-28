import { http } from '@/lib/http'

export interface Category {
  id: number
  name: string
  on: boolean
}
export interface Reason extends Category {
  category_id: number
  pages: string[]
  origin: string
  sort: number
}
export interface Use {
  id: number
  doc: string
  date: string
  name: string
  category: string
  category_id: number
  biz: string
  page: string
  person: string
  reference: string
  material: string
  amount: string
  unit: string
  reason: string
}
export interface Catalog {
  categories: Category[]
  reasons: Reason[]
  pages: Record<string, [string, string]>
  month: string
  can_manage: boolean
  can_track: boolean
  revision: number
  usage: Use[]
}
export type ReasonEdit = { id?: number; name: string; on: boolean; category_id?: number; sort?: number; pages?: string[] }
export type SaveReason = ReasonEdit & { factory_id: 'huakang-c'; request_id: string; revision: number }

const path = '/fabric-warehouse/master/reasons'
const factory = { factory_id: 'huakang-c' }
export const reasonApi = {
  async list(month?: string) {
    return (await http.get<Catalog>(path, { params: { ...factory, month } })).data
  },
  async choices() {
    return (await http.get<Record<string, string[]>>(path + '/choices', { params: factory })).data
  },
  async save(body: SaveReason) {
    return (await http.post<{ saved_id: number; revision: number }>(path + (body.pages ? '' : '/categories'), body)).data
  },
}
