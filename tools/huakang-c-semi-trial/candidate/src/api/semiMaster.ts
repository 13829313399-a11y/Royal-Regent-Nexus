import { http } from '@/lib/http'
import type { WarehouseLocation } from './warehouseOperations'

export type SemiMasterKind = 'PROCESS_STATE' | 'PRODUCT' | 'PARTNER' | 'UNIT'
export type SemiPartnerType = 'EXTERNAL_PROCESSOR' | 'INTERNAL_WORKSHOP' | 'PACKAGING' | 'SOURCE_DEPT'
export interface SemiMasterRecord {
  id: string
  kind: SemiMasterKind
  code: string
  name: string
  status: 'ACTIVE' | 'INACTIVE'
  revision: number
  position?: number
  style_no?: string
  part?: string
  unit_code?: string
  partner_type?: SemiPartnerType
  partner_type_label?: string
  contact?: string
  phone?: string
}
export type SemiMasterInput = Omit<SemiMasterRecord, 'revision' | 'partner_type_label'> & {
  factory_id: 'huakang-c'; request_id: string; expected_revision: number
}
export interface SemiCatalog { records: SemiMasterRecord[]; locations: WarehouseLocation[]; can_manage: boolean }
const base = '/warehouse-operations/semi'

export const semiMasterApi = {
  async catalog() {
    return (await http.get<SemiCatalog>(`${base}/master`, { params: { factory_id: 'huakang-c' } })).data
  },
  async save(input: SemiMasterInput) {
    return (await http.post<SemiMasterRecord>(`${base}/master`, input)).data
  },
  async presets(request_id: string) {
    return (await http.post<{ records: SemiMasterRecord[]; skipped: number }>(`${base}/master/process-states/presets`, { factory_id: 'huakang-c', request_id })).data
  },
  async addLocations(input: { request_id: string; warehouse: string; bins: string }) {
    return (await http.post<{ created: number; skipped: number }>(`${base}/locations/bulk`, { factory_id: 'huakang-c', ...input })).data
  },
}
