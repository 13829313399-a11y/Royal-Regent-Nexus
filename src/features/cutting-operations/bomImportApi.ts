import { http } from '@/lib/http'
import { CUTTING_FACTORY } from './navigation'
import type { BomData, Command, MasterRecord } from './api'

export interface BomPreview {
  file_name: string
  file_sha256: string
  fingerprint: string | null
  issues: { sheet: string; row: number | null; message: string }[]
  candidate: {
    code: string
    existing_id: string | null
    expected_version: number
    data: BomData
    material_rows: (BomData['requirements'][number] & { row: number; material_code: string; material_name: string })[]
  } | null
}
export interface BomImportCommand extends Command {
  fingerprint: string
  file_sha256: string
  file_name: string
}
export interface BomImportResult { record: MasterRecord; file_name: string; file_sha256: string }

type Fabric = { code: string; name: string; version: number; unit: string }
export type Department = '裁床' | '手工' | '车缝' | '手工／车缝' | '委外' | '其他'
export interface KingdeeLine {
  row: number; code: string; name: string; quantity: string; unit: string; fabric: boolean
  attribute: string; department: Department; part: string | null
  material_id?: string; version?: number; source_row?: number
}
export type KingdeeStyle = KingdeePreview['styles'][number]
export interface KingdeePreview {
  file_name: string
  file_sha256: string
  fingerprint: string | null
  errors: string[]
  materials: Record<string, Fabric>
  missing: Fabric[]
  styles: {
    code: string; item_no: string; name: string; version: string; row: number; pieces: number; yards: string
    parts: { code: string; name: string; pieces: number; row: number; part_row: number; material: string; quantity: string }[]
    materials: { code: string; total: string; unit: string; attribute: string; rows: number[] }[]
    lines: KingdeeLine[]
    exists?: boolean
    excluded: { row: number; name: string; code: string; quantity: string; unit: string; fabric: boolean }[]
  }[]
}
export interface KingdeeCommand extends BomImportCommand { create_materials: boolean; selection?: string }
export interface KingdeeResult { codes: string[]; created_materials: number }

const base = '/cutting-operations/bom-import'
function upload(file: File, command?: BomImportCommand) {
  const body = new FormData()
  body.append('factory_id', CUTTING_FACTORY)
  body.append('bom_file', file)
  if (command) {
    for (const key of ['operation_id', 'expected_version', 'reason', 'fingerprint', 'file_sha256'] as const) {
      body.append(key, String(command[key]))
    }
  }
  return body
}
const options = { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 60000 }
const kingdee = '/cutting-operations/kingdee-import'
export const bomImportApi = {
  async previewKingdee(file: File, selection?: string): Promise<KingdeePreview> {
    const body = upload(file)
    if (selection) body.append('selection', selection)
    return (await http.post(`${kingdee}/preview`, body, options)).data
  },
  async confirmKingdee(file: File, command: KingdeeCommand): Promise<KingdeeResult> {
    const body = upload(file, command)
    body.append('create_materials', String(command.create_materials))
    if (command.selection) body.append('selection', command.selection)
    return (await http.post(`${kingdee}/confirm`, body, options)).data
  },
  async recoverKingdee(command: KingdeeCommand): Promise<{state: 'committed'; result: KingdeeResult} | {state: 'abandoned'}> {
    return (await http.post(`${kingdee}/recover`, { command })).data
  },
  async template(): Promise<Blob> {
    return (await http.get(`${base}/template`, { params: { factory_id: CUTTING_FACTORY }, responseType: 'blob' })).data
  },
  async preview(file: File): Promise<BomPreview> {
    return (await http.post(`${base}/preview`, upload(file), options)).data
  },
  async confirm(file: File, command: BomImportCommand): Promise<BomImportResult> {
    return (await http.post(`${base}/confirm`, upload(file, command), options)).data
  },
  async recover(command: BomImportCommand): Promise<{state: 'committed'; result: BomImportResult} | {state: 'abandoned'}> {
    return (await http.post(`${base}/recover`, { command })).data
  },
}
