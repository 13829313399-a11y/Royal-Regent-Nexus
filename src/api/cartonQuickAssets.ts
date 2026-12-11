import { http } from '@/lib/http'
import type { CartonMarkAssetWorkflow } from '@/api/cartonMark'

export type AssetDepartment = 'sales-business' | 'pmc-warehouse' | 'carton' | 'supplier'
export type QuickAssetStatus = 'DRAFT' | 'PENDING' | 'READY' | 'HISTORY'
export type QuickTargetScope = 'ALL' | 'PENDING_SCHEDULE' | 'ORDERS' | 'WAREHOUSE'
export type QuickAssociationTargetScope = QuickTargetScope | 'OPENING_PURCHASES'
export type QuickAssetAudience = 'SUPPLIER' | 'INTERNAL'
export interface QuickTarget {
  kind: 'REGULAR' | 'SCHEDULE' | 'SAMPLE' | 'MISC'
  id: string
  sheet: string
  row: number
  fingerprint: string
  contract_no: string
  customer_name?: string
  item_no?: string
  customer_po?: string
  customer_code?: string
  ordered?: boolean
  order_no?: string
  ordered_at?: string
  schedule_po?: string
  schedule_so?: string
  schedule_state?: 'PENDING' | 'EXTERNAL' | 'REVIEW'
  association_selected?: boolean
  association_locked?: boolean
}
export type QuickTargetRef = Pick<QuickTarget, 'kind' | 'id' | 'sheet' | 'row' | 'fingerprint'>
export interface CartonDocumentContext {
  source: 'MAIN' | 'ARCHIVE' | 'SCHEDULE'
  kind: QuickTarget['kind']
  id: string
  issue_id?: string
  sheet?: string
  row?: number
  fingerprint?: string
}
export function mainDocument(order: { id: string; order_kind?: string; issue_id?: string }): CartonDocumentContext {
  return { source: 'MAIN', kind: order.order_kind === 'WORKSHOP_MISC' ? 'MISC' : order.order_kind === 'SAMPLE' ? 'SAMPLE' : 'REGULAR',
    id: order.id, issue_id: order.issue_id }
}
export interface HistoricalAttachment { id: string; filename: string; version: number; sha256: string }
export interface DocumentListing {
  items: QuickAsset[]
  total: number
  attachments?: HistoricalAttachment[]
  anchor?: QuickTargetRef | null
  document_label?: string
  issue_id?: string
  document_no?: string
}
export type SupplierPickerSource = import('./cartonSupplierPortal').SupplierMarkAsset & { factory_id: string }
export type PickerSource = import('./cartonMark').CartonMarkAsset | SupplierPickerSource
export interface QuickAsset {
  linked_document_no?: string
  issued_original?: boolean
  latest_reviewed_revision?: { id: string; file_name: string; version: number }
  picker_source?: PickerSource
  legacy_source?: boolean
  association_blocker?: string
  can_manage_original?: boolean
  can_rebind_opening?: boolean
  photo_group_id?: string | null
  sharing_mode?: QuickAssetAudience | 'ORDER_BOUND'
  shared_supplier_name?: string
  can_change_audience?: boolean
  can_classify?: boolean
  allowed_statuses?: QuickAssetStatus[]
  can_associate?: boolean
  can_share?: boolean
  required_shared_factory_ids?: string[]
  view_factory_id?: string
  shared_factory_ids?: string[]
  created_by_name?: string
  created_at?: string
  id: string
  factory_id: string
  owner_department: AssetDepartment | null
  owner_supplier_id?: string | null
  purpose: 'MATERIAL' | 'EVIDENCE'
  kind: 'excel' | 'pdf' | 'image' | 'text'
  file_name: string
  content_type: string
  sha256: string
  revision: number
  contract_number: string
  text: string | null
  workflow: CartonMarkAssetWorkflow
  targets: (Omit<QuickTarget, 'fingerprint'> & { fingerprint?: string })[]
  warning: string
}
export interface QuickUploadBody {
  order_context?: CartonDocumentContext
  sharing_mode?: QuickAssetAudience
  request_id: string
  owner_department: AssetDepartment
  text: string
  contract_number: string
  association: 'AUTO' | 'MANUAL' | 'NONE'
  target_scope?: QuickTargetScope
  target?: QuickTargetRef
  targets?: QuickTargetRef[]
  shared_factory_ids?: string[]
  status: QuickAssetStatus
}
const BASE = '/carton-mark/assets/quick'
function scoped(asset: QuickAsset, factory: string) {
  if (!asset.id || (asset.view_factory_id || asset.factory_id) !== factory) throw new Error('资料范围与当前厂区不一致，请重新读取。')
  return asset
}
export function createCartonQuickAssetsApi(client = http) {
  return {
    async list(factory: string, department: AssetDepartment, signal?: AbortSignal, context?: CartonDocumentContext, sourcePicker?: boolean) {
      const { data } = await client.get<DocumentListing>(BASE, {
        params: { factory_id: factory, owner_department: department, ...(sourcePicker && { source_picker: true }), ...(context && { context: JSON.stringify(context) }) }, signal,
      })
      for (const asset of data.items) {
        scoped(asset, factory)
      }
      return data
    },
    async candidates(factory: string, department: AssetDepartment, contract: string, signal?: AbortSignal, scope: QuickAssociationTargetScope = 'ALL', assetId?: string) {
      return (await client.get<{ items: QuickTarget[]; total: number }>(BASE + '/candidates', {
        params: { factory_id: factory, owner_department: department, contract_number: contract, target_scope: scope, asset_id: assetId }, signal,
      })).data.items
    },
    async uploadResult(factory: string, body: QuickUploadBody, signal?: AbortSignal) {
      const { data } = await client.get<QuickAsset>(BASE + '/uploads/' + encodeURIComponent(body.request_id), {
        params: { factory_id: factory }, timeout: 4000, signal,
      })
      scoped(data, factory)
      if (data.owner_department !== body.owner_department || data.purpose !== 'MATERIAL'
        || (body.sharing_mode && data.sharing_mode !== body.sharing_mode))
        throw new Error('保存结果与原文件的提交范围不一致，请核对。')
      return data
    },
    async upload(factory: string, body: QuickUploadBody, file?: File, signal?: AbortSignal) {
      const form = new FormData()
      form.set('metadata', JSON.stringify(body))
      if (file) form.set('file', file)
      const { data } = await client.post<QuickAsset>(BASE, form, {
        params: { factory_id: factory }, headers: { 'Content-Type': 'multipart/form-data' }, timeout: 120000, signal,
      })
      scoped(data, factory)
      if (data.owner_department !== body.owner_department || data.purpose !== 'MATERIAL') throw new Error('保存结果归属不一致，请原样重试核实。')
      if (body.sharing_mode && data.sharing_mode !== body.sharing_mode) throw new Error('共享范围保存结果不一致，请原样重试核实。')
      return data
    },
    async confirm(factory: string, asset: Pick<QuickAsset, 'id' | 'revision'>, requestId: string, signal?: AbortSignal) {
      const { data } = await client.post<QuickAsset>(BASE + '/' + encodeURIComponent(asset.id) + '/classification', {
        revision: asset.revision, request_id: requestId, status: 'READY',
      }, { params: { factory_id: factory }, signal })
      scoped(data, factory)
      if (data.id !== asset.id) throw new Error('保存结果与当前资料不一致，请原样重试核实。')
      return data
    },
    async classify(factory: string, asset: Pick<QuickAsset, 'id' | 'revision'>, status: QuickAssetStatus, requestId: string, signal?: AbortSignal) {
      const { data } = await client.post<QuickAsset>(BASE + '/' + encodeURIComponent(asset.id) + '/classification', {
        revision: asset.revision, request_id: requestId, status,
      }, { params: { factory_id: factory }, signal })
      scoped(data, factory)
      if (data.id !== asset.id) throw new Error('保存结果与当前资料不一致，请原样重试核实。')
      return data
    },
    async associate(factory: string, asset: Pick<QuickAsset, 'id' | 'revision'>, targets: QuickTargetRef[], requestId: string, signal?: AbortSignal, scope: QuickAssociationTargetScope = 'ALL') {
      const { data } = await client.post<QuickAsset>(BASE + '/' + encodeURIComponent(asset.id) + '/associations', {
        revision: asset.revision, request_id: requestId, targets, target_scope: scope,
      }, { params: { factory_id: factory }, signal })
      return scoped(data, factory)
    },
    async share(factory: string, asset: Pick<QuickAsset, 'id' | 'revision'>, factories: string[], requestId: string, signal?: AbortSignal) {
      const { data } = await client.post<QuickAsset>(BASE + '/' + encodeURIComponent(asset.id) + '/sharing', {
        revision: asset.revision, request_id: requestId, shared_factory_ids: factories,
      }, { params: { factory_id: factory }, signal })
      return scoped(data, factory)
    },
    async audience(factory: string, asset: Pick<QuickAsset, 'id' | 'revision'>, mode: QuickAssetAudience, requestId: string, signal?: AbortSignal) {
      const { data } = await client.post<QuickAsset>(BASE + '/' + encodeURIComponent(asset.id) + '/audience', {
        revision: asset.revision, request_id: requestId, sharing_mode: mode,
      }, { params: { factory_id: factory }, signal })
      scoped(data, factory)
      if (data.id !== asset.id) throw new Error('保存结果与当前资料不一致，请原样重试核实。')
      return data
    },
    async document(factory: string, identifier: string, supplier: boolean, signal?: AbortSignal, context?: CartonDocumentContext) {
      return (await client.get<Blob>(BASE + '/' + encodeURIComponent(identifier) + '/document', {
        params: { factory_id: factory, supplier_view: supplier, ...(context && { context: JSON.stringify(context) }) }, responseType: 'blob', signal,
      })).data
    },
  }
}
export const cartonQuickAssetsApi = createCartonQuickAssetsApi()
