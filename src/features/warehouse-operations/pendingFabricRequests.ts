import { reactive } from 'vue'
import type { ManualFabricSource, PurchaseScope } from '@/api/fabricProcurement'
import type { SaveMasterRequest, LocationManage, MasterRecord } from '@/api/fabricMaster'
import type { CutoffCommand, MonthCloseResult, MonthCommand } from '@/api/fabricMonthClose'
import type { WarehouseDocumentInput } from '@/api/warehouseOperations'

// Keep unknown writes through a login redirect, isolated by submitting account.
// Spreadsheet files and master edits stay in memory. Source creation retains its submitted request for this tab.
export interface PendingFabricImport {
  customerChoices?: Record<string, string>
  file: File
  scope: PurchaseScope
  token: string
  requestId: string
  actorId: string | undefined
  inFlight: boolean
}
export interface PendingFabricMasterSave {
  body: SaveMasterRequest
  actorId: string | undefined
  inFlight: boolean
}
export const pendingFabricImports = reactive(new Map<string, PendingFabricImport>())

const sourceKey = (actor: string, kind: ManualFabricSource['source_type']) => `fabric:source-request:${actor}:${kind}`
export function readPendingFabricSource(actor: string, kind: ManualFabricSource['source_type']): ManualFabricSource | undefined {
  if (!actor) return undefined
  try {
    const stored = sessionStorage.getItem(sourceKey(actor, kind))
    if (!stored) return undefined
    const request = JSON.parse(stored) as ManualFabricSource
    return request?.source_type === kind && typeof request?.request_id === 'string' ? request : undefined
  } catch { return undefined }
}

export function keepPendingFabricSource(actor: string, kind: ManualFabricSource['source_type'], request?: ManualFabricSource) {
  if (!actor) return
  try {
    if (request) sessionStorage.setItem(sourceKey(actor, kind), JSON.stringify(request))
    else sessionStorage.removeItem(sourceKey(actor, kind))
  } catch { /* The open form still retains its request when session storage is unavailable. */ }
}
export type PendingFabricMonthControl =
  | { action: 'cutoff'; command: CutoffCommand }
  | { action: 'lock'; command: MonthCommand; review?: MonthCloseResult['lock_review'] }
  | { action: 'unlock'; command: MonthCommand }

const monthControlKey = (actor: string) => `fabric:month-control-request:${actor}`
export function readPendingMonthControl(actor: string): PendingFabricMonthControl | undefined {
  try {
    const stored = sessionStorage.getItem(monthControlKey(actor))
    if (!stored) return undefined
    const request = JSON.parse(stored) as PendingFabricMonthControl
    return request?.command?.request_id && ['cutoff', 'lock', 'unlock'].includes(request.action) ? request : undefined
  } catch { return undefined }
}

export function keepPendingMonthControl(actor: string, request?: PendingFabricMonthControl) {
  try {
    if (request) sessionStorage.setItem(monthControlKey(actor), JSON.stringify(request))
    else sessionStorage.removeItem(monthControlKey(actor))
  } catch { /* The active dialog still retains the original command. */ }
}

export interface PendingSupplierMovement {
  command: WarehouseDocumentInput
  mode: 'full' | 'partial'
  reason: string
}
const supplierMovementKey = (actor: string) => `fabric:supplier-movement-request:${actor}`
export function readPendingSupplierMovement(actor: string): PendingSupplierMovement | undefined {
  try {
    const stored = sessionStorage.getItem(supplierMovementKey(actor))
    if (!stored) return undefined
    const request = JSON.parse(stored) as PendingSupplierMovement
    return request?.command?.request_id && ['SUPPLIER_RETURN', 'SUPPLIER_REPLACEMENT'].includes(request.command.kind)
      ? request : undefined
  } catch { return undefined }
}

export function keepPendingSupplierMovement(actor: string, request?: PendingSupplierMovement) {
  try {
    if (request) sessionStorage.setItem(supplierMovementKey(actor), JSON.stringify(request))
    else sessionStorage.removeItem(supplierMovementKey(actor))
  } catch { /* The active form still retains the original command. */ }
}

export const pendingFabricMasterSaves = reactive(new Map<string, PendingFabricMasterSave>())
export interface PendingFabricLocationManage {
  body: LocationManage
  records: MasterRecord[]
  actorId: string | undefined
  inFlight: boolean
}
export const pendingFabricLocationManage = reactive(new Map<string, PendingFabricLocationManage>())
