import { http } from '@/lib/http'
import type { WarehouseLocation } from './warehouseOperations'

export type SemiMasterKind = 'PROCESS_STATE' | 'PRODUCT' | 'PARTNER' | 'UNIT'
export type SemiPartnerType = 'EXTERNAL_PROCESSOR' | 'INTERNAL_WORKSHOP' | 'PACKAGING' | 'SOURCE_DEPT'
export interface MasterUsage {
  document_count: number
  stock_batches: number
  stock_totals: { unit: string; quantity: string }[]
  unfinished_count: number
  unfinished: { id: string; source_no: string; quantity: string; unit: string }[]
  version: string
}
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
  ledger_name?: string
  aliases?: string[]
  source_evidence?: string
  usage?: MasterUsage
}
export type SemiMasterInput = Omit<
  SemiMasterRecord,
  'revision' | 'partner_type_label' | 'usage' | 'ledger_name' | 'aliases'
> & {
  factory_id: 'huakang-c'
  request_id: string
  expected_revision: number
  rename_reason?: string
  rename_confirmed?: boolean
  impact_version?: string
}
export interface SemiCatalog {
  records: SemiMasterRecord[]
  locations: WarehouseLocation[]
  can_manage: boolean
}
const base = '/warehouse-operations/semi'

export const semiMasterApi = {
  async catalog() {
    return (await http.get<SemiCatalog>(`${base}/master`, { params: { factory_id: 'huakang-c' } })).data
  },
  async checkUnitName(unit_id: string, name: string) {
    return (
      await http.get<{ issue: string }>(`${base}/master/unit-name`, {
        params: { factory_id: 'huakang-c', unit_id, name },
      })
    ).data
  },
  async save(input: SemiMasterInput) {
    return (await http.post<SemiMasterRecord>(`${base}/master`, input)).data
  },
  async presets(request_id: string) {
    return (
      await http.post<{ records: SemiMasterRecord[]; skipped: number }>(`${base}/master/process-states/presets`, {
        factory_id: 'huakang-c',
        request_id,
      })
    ).data
  },
  async previewLocations(input: { request_id: string; warehouse: string; bins: string }) {
    return (
      await http.post<{ warehouse: string; additions: string[]; existing: string[] }>(
        `${base}/locations/bulk/preview`,
        { factory_id: 'huakang-c', ...input },
      )
    ).data
  },
  async addLocations(input: { request_id: string; warehouse: string; bins: string }) {
    return (
      await http.post<{ created: number; skipped: number }>(`${base}/locations/bulk`, {
        factory_id: 'huakang-c',
        ...input,
      })
    ).data
  },
}
