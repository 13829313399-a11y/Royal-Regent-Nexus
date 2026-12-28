import { http } from '../lib/http.js'
import { shippingHistoryDownloadRequest } from './shippingDownload'

export function shippingGuideDownloadUrl(factoryId: string) {
  return http.getUri({ url: '/shipping/guide', params: { factory_id: factoryId, browser_download: true } })
}

export async function openShippingGuide(factoryId: string) {
  const { data } = await http.post<{ filename: string; edit_path: string }>('/shipping/guide/open', null, {
    params: { factory_id: factoryId },
  })
  return data
}

export async function importShippingGuide(factoryId: string, file: File, signal?: AbortSignal) {
  const body = new FormData()
  body.append('file', file)
  const { data } = await http.post<{ filename: string }>('/shipping/guide', body, {
    params: { factory_id: factoryId },
    signal,
  })
  return data
}

export interface FactoryCustomer {
  customer: string
  tradingHouse: string
  brand: string
  country: string
}
export interface ShippingFactoryData {
  english: string
  chinese: string
  local: boolean
  aliases: string[]
  titles: string[]
  carriers: string[]
  customers: FactoryCustomer[]
}
export interface FactorySnapshot extends ShippingFactoryData {
  id: string
  version: number
  active: boolean
}
export interface FactoryAttribution {
  factoryReview?: boolean
  actualFactoryId?: string
  factoryVersion?: number
  factorySnapshot?: FactorySnapshot
}
export type FactoryRow = FactorySnapshot & { used: boolean }
export type FactoryOperation = 'save' | 'enable' | 'disable' | 'delete'
export interface FactoryChange {
  version: number
  actorId: string
  actor: string
  at: string
  action: FactoryOperation | 'create'
  before: (ShippingFactoryData & { active: boolean }) | null
  after: ShippingFactoryData & { active: boolean }
}

export async function listShippingFactories(factoryId: string) {
  return (await http.get<FactoryRow[]>('/shipping/factory-mappings', { params: { factory_id: factoryId } })).data
}

export async function saveShippingFactory(factoryId: string, action: FactoryOperation, row?: FactoryRow, data?: ShippingFactoryData) {
  return (await http.post<FactoryRow>('/shipping/factory-mappings', {
    factory_id: factoryId, id: row?.id ?? '', version: row?.version ?? 0, action, data,
  })).data
}

export async function shippingFactoryHistory(factoryId: string, id: string) {
  return (await http.get<FactoryChange[]>('/shipping/factory-mappings/' + encodeURIComponent(id) + '/history', {
    params: { factory_id: factoryId },
  })).data
}

export interface ShippingMailLine extends FactoryAttribution {
  trading_house?: string
  inner_pack?: number | null
  country?: string
  brand?: string
  product_code?: string
  product_name?: string
  contract_no?: string
  booking_no?: string
  client?: string
  customer_po?: string
  quantity?: number | null
  cartons?: number | null
  boards?: number | null
  cbm?: number | null
  gross_weight?: number | null
  net_weight?: number | null
  factory?: string
  closing?: string
  source_file?: string
}

export interface ShippingAttachment {
  filename: string
  kind?: string
  status?: string
  warnings?: string[]
  text?: string
  layout?: 'cfs_packing_list'
  review_only?: boolean
}

export interface ShippingMailPreview {
  factoryAssignments?: FactoryAttribution[]
  filename: string
  subject?: string
  sender?: string
  received_at?: string
  fields: Record<string, unknown>
  items: ShippingMailLine[]
  attachments: ShippingAttachment[]
  warnings: string[]
  rule_trace?: unknown[]
  parser_version?: string
  status?: string
}

export interface ShippingMailBatch {
  id: string
  factory_id?: string
  source?: string
  file_name?: string
  filename?: string
  subject?: string
  sender?: string
  status: string
  total_count: number
  parsed_count: number
  failed_count: number
  created_at: string
}

export interface ShippingMailBatchItem {
  factory_id?: string
  origin_port_detail?: string
  factoryAssignments?: FactoryAttribution[]
  factoryMatch?: { names: string[]; carriers: string[] }
  id: string
  batch_id?: string
  filename: string
  status: string
  subject?: string
  fields?: Record<string, unknown>
  items?: ShippingMailLine[]
  warnings?: string[]
  attachments?: ShippingAttachment[]
  task_ids?: string[]
  packing_schedule_rows?: number
}

export interface ShippingMailConfirmResult {
  batch: ShippingMailBatch
  tasks: Array<Record<string, unknown>>
}

export async function previewShippingMail(factoryId: string, file: File): Promise<ShippingMailPreview> {
  const form = new FormData()
  form.append('factory_id', factoryId)
  form.append('file', file)
  const { data } = await http.post<ShippingMailPreview>('/shipping/mail/preview', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 120_000,
  })
  if (data.factoryAssignments) data.items = data.items.map((line, i) => ({ ...line, ...data.factoryAssignments?.[i] }))
  return data
}

export async function createShippingMailBatch(factoryId: string, files: File[], duplicateConfirmation?: string) {
  const form = new FormData()
  form.append('factory_id', factoryId)
  if (duplicateConfirmation) form.append('duplicate_confirmation', duplicateConfirmation)
  for (const file of files) form.append('files', file)
  const { data } = await http.post<{ batch: ShippingMailBatch | null; items: ShippingMailBatchItem[]; existing_items?: ShippingMailBatchItem[] }>(
    '/shipping/mail/batches',
    form,
    { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 120_000 },
  )
  return data
}

export async function deleteShippingMailBatch(factoryId: string, batchId: string) {
  const { data } = await http.delete<{ deleted: boolean; items: number }>(`/shipping/mail/batches/${batchId}`, {
    params: { factory_id: factoryId },
  })
  return data
}

export async function getShippingMailBatch(factoryId: string, batchId: string) {
  const { data } = await http.get<{ batch: ShippingMailBatch; items: ShippingMailBatchItem[] }>(
    `/shipping/mail/batches/${batchId}`,
    { params: { factory_id: factoryId } },
  )
  return data
}

export type ShipmentModule = 'so_dk' | 'so_zuru' | 'so_w217' | 'truck_bulk' | 'truck_buzzbee' | 'supplement' | 'loading' | 'truck_export'

export type ShippingLinkTarget = { kind: 'mail' | 'schedule'; id: string }
  | { kind: 'shipment'; id: string; module: ShipmentModule; revision: string }

export interface LinkedMail {
  id: string; batchId: string; filename: string; subject: string; sender: string; receivedAt: string
  so: string; contract: string; company: string; status: string
}

interface LinkedSchedule {
  id: string; so: string; customer: string; plannedDate: string; status: string; port: string
  linked: boolean; available: boolean; revision: string
  lines: Array<{ contract: string; code: string; po: string; quantity: number | null }>
}

export type LinkIssue = LinkedMail & { state: string; reason: string; revision: string }

export interface ShippingTrace {
  state: string; reason: string; retryId: string
  mails: LinkedMail[]
  schedules: LinkedSchedule[]
  shipments: Array<{ id: string; module: ShipmentModule; so: string; createdAt: string; current: boolean }>
  references: Array<{ so: string; mails: LinkedMail[]; schedules: LinkedSchedule[] }>
}

export async function getShippingTrace(factoryId: string, target: ShippingLinkTarget) {
  const version = target.kind === 'shipment' ? { module: target.module, revision: target.revision } : {}
  const { data } = await http.get<ShippingTrace>(`/shipping/links/${target.kind}/${encodeURIComponent(target.id)}`, {
    params: { factory_id: factoryId, ...version },
  })
  return data
}

export async function shippingLinkIssues(factoryId: string) {
  const { data } = await http.get<{ issues: LinkIssue[] }>('/shipping/links/issues', { params: { factory_id: factoryId } })
  return data.issues
}

export async function dismissShippingLinkIssues(factoryId: string, items: Pick<LinkIssue, 'id' | 'revision'>[]) {
  const { data } = await http.post<{ deleted: number }>('/shipping/links/issues/dismiss', {
    factory_id: factoryId, items,
  }, { timeout: 120_000 })
  return data
}

export async function rematchShippingLinks(factoryId: string, itemId?: string, scheduleId?: string, revision?: string) {
  const { data } = await http.post<{ matched: number }>('/shipping/links/rematch', {
    factory_id: factoryId, item_id: itemId, schedule_id: scheduleId, revision,
  }, { timeout: 120_000 })
  return data
}

export interface ShipmentSummary {
  module: ShipmentModule
  id: string
  revision: string
  soNo: string
  containerType: string
  shipDate: string
  siDeadline: string
  cutoff: string
  port: string
  destination: string
  plCount: number
  cbm: number | null
  special: string
  status: string
  confirmedBy?: string
  confirmedAt?: string
  contractNo: string
  createdAt: string
}

export interface ShipmentLine {
  factorySnapshot?: FactorySnapshot
  contract: string
  filingCode: string
  description: string
  quantity: number | null
  cartons: number | null
  cbm: number | null
}

export interface ShipmentMatchKey {
  customer: string
  contract: string
  filingCode: string
  description: string
}

export type ShipmentReference = Pick<ShipmentSummary, 'id' | 'module' | 'revision'>
export interface ShipmentMatch extends ShipmentReference {
  lineNumber: number
  createdAt: string
  soNo: string
  customerPickup: boolean
  values: Pick<BulkTruckLine, 'quantity' | 'coefficient' | 'cartons' | 'grossWeight' | 'netWeight' | 'cbm' | 'country' | 'cartonDimensions'>
    & { manualCbm: boolean }
}

export async function matchingShipmentLines(factoryId: string, key: ShipmentMatchKey, signal: AbortSignal, source?: ShipmentReference) {
  const { data } = await http.post<{ matches: ShipmentMatch[] }>('/shipping/shipments/matching-lines', {
    factory_id: factoryId, ...key,
    source: source && { id: source.id, module: source.module, revision: source.revision },
  }, { signal })
  return data.matches
}

// Only signal that the register changed. Each tab reads its own authorized rows.
function shipmentChannel(factoryId: string) {
  if (factoryId !== 'huaxing' || typeof BroadcastChannel === 'undefined') return
  try {
    return new BroadcastChannel('rr-shipping-shipments:' + factoryId)
  } catch {
    // Some embedded browsers only support the periodic refresh.
    return undefined
  }
}

function announceShipmentChange(factoryId: string) {
  const channel = shipmentChannel(factoryId)
  try {
    channel?.postMessage('changed')
  } catch {
    // A notification failure must not report a failed export or correction.
  } finally {
    channel?.close()
  }
}

export function onShipmentChange(factoryId: string, listener: () => void) {
  const channel = shipmentChannel(factoryId)
  if (channel) channel.onmessage = event => { if (event.data === 'changed') listener() }
  return () => channel?.close()
}

export async function listShipments(factoryId: string, signal?: AbortSignal) {
  const { data } = await http.get<{ shipments: ShipmentSummary[] }>('/shipping/shipments', {
    params: { factory_id: factoryId }, signal,
  })
  return data.shipments
}

export async function removeShipments(factoryId: string, rows: Pick<ShipmentSummary, 'id' | 'module' | 'revision'>[]) {
  const { data } = await http.post<{ removed: number }>('/shipping/shipments/remove', {
    factory_id: factoryId, items: rows.map(({ id, module, revision }) => ({ id, module, revision })),
  }, { timeout: 120_000 })
  announceShipmentChange(factoryId)
  return data
}

export async function getShipmentLines(factoryId: string, sheetId: string, revision: string, module: ShipmentModule) {
  const { data } = await http.get<{ lines: ShipmentLine[] }>(`/shipping/shipments/${encodeURIComponent(sheetId)}/lines`, {
    params: { factory_id: factoryId, revision, module },
  })
  return data.lines
}

export interface ShipmentConfirmation {
  status: 'shipped'
  confirmedBy: string
  confirmedAt: string
}

export async function confirmShipment(factoryId: string, sheetId: string, revision: string, module: ShipmentModule) {
  const { data } = await http.post<ShipmentConfirmation>(`/shipping/shipments/${encodeURIComponent(sheetId)}/confirm`, {
    factory_id: factoryId, module, revision,
  })
  announceShipmentChange(factoryId)
  return data
}

export interface LoadingSheetRecord {
  id: string
  number: string
  sheetDate: string
  filename: string
  filingCodes?: string[]
  variant?: string
  task_id?: string
  soNo: string
  contractNo: string
  transportCompany: string
  originPort: string
  createdAt: string
  totals: Record<string, number>
}

export interface LoadingSheetDetail extends LoadingSheetRecord {
  sourceFactoryId?: string
  header: LoadingHeader
  lines: LoadingLine[]
}

export async function listLoadingSheets(factoryId: string, variant?: 'dk' | 'hq') {
  const { data } = await http.get<{ sheets: LoadingSheetRecord[] }>('/shipping/loading-sheets', {
    params: { factory_id: factoryId, variant: variant || '' },
  })
  return data.sheets
}

export async function copyShippingDocuments(factoryId: string, kind: 'loading' | 'truck', ids: string[]) {
  const { data } = await http.post<{ copied: number }>('/shipping/exports/copy', {
    factory_id: factoryId, kind, ids,
  }, { timeout: 120_000 })
  return data.copied
}

export async function listShippingSheetBrands(factoryId: string): Promise<string[]> {
  const { data } = await http.get<{ brands: string[] }>('/shipping/loading-sheets/brands', {
    params: { factory_id: factoryId },
  })
  if (!Array.isArray(data?.brands)) throw new Error('品牌名单格式无效')
  return data.brands
}

export async function getLoadingSheet(factoryId: string, sheetId: string) {
  const { data } = await http.get<LoadingSheetDetail>(`/shipping/loading-sheets/${sheetId}`, {
    params: { factory_id: factoryId },
  })
  return data
}

export interface WorkbookPreviewBorder {
  t?: string
  r?: string
  b?: string
  l?: string
}

export interface WorkbookPreviewCell {
  v: string
  rs?: number
  cs?: number
  skip?: boolean
  bg?: string
  color?: string
  bold?: boolean
  italic?: boolean
  underline?: boolean
  fontSize?: number
  fontFamily?: string
  align?: 'left' | 'center' | 'right'
  valign?: 'top' | 'middle' | 'bottom'
  wrap?: boolean
  border?: WorkbookPreviewBorder
}

export interface WorkbookPreviewSheet {
  name: string
  rows: string[][]
  colWidths?: number[]
  rowHeights?: Array<number | null>
  cells?: WorkbookPreviewCell[][]
  totalRows?: number
  totalColumns?: number
  truncated?: boolean
}

export async function updateLoadingSheetHeader(
  factoryId: string,
  sheetId: string,
  header: Partial<Pick<LoadingHeader, 'contractNo' | 'soNo' | 'vessel' | 'voyage' | 'plate' | 'containerNo' | 'sealNo' | 'tareWeight'>>,
) {
  const { data } = await http.patch<{ updated: boolean; filename: string }>(
    `/shipping/loading-sheets/${sheetId}/header`, header, { params: { factory_id: factoryId } },
  )
  if (data.updated) announceShipmentChange(factoryId)
  return data
}

export async function openLoadingSheet(factoryId: string, sheetId: string) {
  const { data } = await http.post<{ opened?: boolean; path: string; filename: string; sheets?: WorkbookPreviewSheet[] }>(`/shipping/loading-sheets/${sheetId}/open`, null, {
    params: { factory_id: factoryId },
  })
  return data
}

export async function downloadLoadingSheet(factoryId: string, sheetId: string) {
  const { data, headers } = await requestShippingHistoryDownload('loading', factoryId, sheetId)
  return { blob: data, filename: attachmentFilename(headers['content-disposition']) }
}

export async function deleteLoadingSheet(factoryId: string, sheetId: string, revision?: string) {
  const { data } = await http.delete<{ deleted: boolean }>(`/shipping/loading-sheets/${sheetId}`, {
    params: { factory_id: factoryId, revision },
  })
  if (data.deleted) announceShipmentChange(factoryId)
  return data
}

export async function confirmShippingMailBatch(
  batchId: string,
  factoryId: string,
  itemIds: string[],
  fields: Record<string, string> = {},
  modules?: string[],
) {
  const { data } = await http.post<ShippingMailConfirmResult>(
    `/shipping/mail/batches/${batchId}/confirm`,
    { factory_id: factoryId, item_ids: itemIds, fields, ...(modules?.length ? { modules } : {}) },
    { timeout: 120_000 },
  )
  if (modules?.length) announceShipmentChange(factoryId)
  return data
}

export async function importShippingPackingSchedule(batchId: string, factoryId: string, itemId: string) {
  const { data } = await http.post<ShippingMailConfirmResult>(
    `/shipping/mail/batches/${batchId}/packing-schedule`,
    { factory_id: factoryId, item_id: itemId },
    { timeout: 120_000 },
  )
  return data
}

export async function listShippingMailCarriers(factoryId: string): Promise<string[]> {
  const { data } = await http.get<{ factory_id: string; carriers: string[] }>('/shipping/mail/carriers', {
    params: { factory_id: factoryId },
  })
  if (data.factory_id !== factoryId || !Array.isArray(data.carriers) || !data.carriers.every(name => typeof name === 'string')) {
    throw new Error('未能读取本厂运输公司')
  }
  return data.carriers
}

export async function listShippingMailBatches(factoryId: string) {
  const { data } = await http.get<{ batches: ShippingMailBatch[] }>('/shipping/mail/batches', {
    params: { factory_id: factoryId },
  })
  return data.batches
}

export type MailReviewTarget = Pick<LinkedMail, 'batchId' | 'id'> & { factoryId: string }

export interface ShippingMailSoCandidate {
  id: string
  batch_id: string
  source: string
  filename: string
  subject: string
  received_at: string
  created_at: string
  status: string
  contract_no: string
  so_number: string
}

export async function listShippingMailSoCandidates(factoryId: string, signal: AbortSignal) {
  const { data } = await http.get<{ sourceFactoryId: string; rows: ShippingMailSoCandidate[] }>(
    '/shipping/mail/so-candidates', { params: { factory_id: factoryId }, signal },
  )
  if (data.sourceFactoryId !== factoryId || !Array.isArray(data.rows)) {
    throw new Error('邮件来源厂区不一致，请重新选择本厂邮件。')
  }
  return data.rows
}

export type ShippingMailCargoFields = Pick<ShippingMailLine, 'trading_house' | 'client' | 'contract_no' |
  'customer_po' | 'product_code' | 'product_name' | 'quantity' | 'cartons' | 'inner_pack' | 'gross_weight' |
  'net_weight' | 'cbm' | 'country' | 'brand' | 'booking_no'> & {
  so_number?: string
  customer?: string
  po_no?: string
  declare_code?: string
  product_name_zh?: string
  product_name_en?: string
  destination_country?: string
  coefficient?: number | null
  gross_per_carton?: number | null
  net_per_carton?: number | null
  carton_volume?: number | null
  cbm_per_carton?: number | null
  carton_length?: number | null
  carton_width?: number | null
  carton_height?: number | null
}

export type ShippingMailCargo = Pick<ShippingMailSoCandidate, 'id' | 'batch_id' | 'so_number' | 'contract_no'> & {
  sourceFactoryId: string
  fields: ShippingMailCargoFields
  items: ShippingMailCargoFields[]
}

export async function getShippingMailCargo(factoryId: string, mail: ShippingMailSoCandidate, signal: AbortSignal) {
  const { id, batch_id, so_number, contract_no } = mail
  const { data } = await http.get<ShippingMailCargo>('/shipping/mail/so-candidates/' + encodeURIComponent(id), {
    params: { factory_id: factoryId, batch_id, so_number, contract_no }, signal,
  })
  if (data.sourceFactoryId !== factoryId || data.id !== id || data.batch_id !== batch_id ||
      data.so_number !== so_number || data.contract_no !== contract_no || !Array.isArray(data.items) || !data.fields) {
    throw new Error('邮件与所选记录不一致，请重新选择。')
  }
  return data
}

export interface SyncedShippingMail {
  id: string
  batch_id: string
  factory_id: string
  filename: string
  subject: string
  status: string
  created_at: string
  task_ids: string[]
}

export async function listSyncedShippingMail(factoryId: string, signal: AbortSignal): Promise<SyncedShippingMail[]> {
  const { data } = await http.get<{ synced_items: SyncedShippingMail[] }>(
    '/shipping/mail/batches', { params: { factory_id: factoryId, synced_summary: true }, signal },
  )
  if (!Array.isArray(data.synced_items)) throw new Error('无法读取本厂同步邮件列表')
  return data.synced_items
}

export interface ShippingMailAccount {
  configured: boolean
  factory_id: string
  host: string
  port: number
  username: string
  use_ssl: boolean
  folder: string
  enabled: boolean
  has_password: boolean
  last_sync_at: string
  last_status: string
  last_error: string
}

export interface ShippingMailSyncRun {
  id: string
  factory_id: string
  trigger: string
  status: string
  fetched: number
  imported: number
  confirmed: number
  failed: number
  message: string
  started_at: string
  finished_at: string
}

export async function getShippingMailAccount(factoryId: string) {
  const { data } = await http.get<{ account: ShippingMailAccount }>('/shipping/mail/account', {
    params: { factory_id: factoryId },
  })
  return data.account
}

export interface ShippingBillMailCandidate {
  id: string
  subject: string
  sender: string
  customer: string
  contract_no: string
  attachment: string
  cartons: number | null
  cbm: number | null
}

export async function listShippingBillMailCandidates(factoryId: string) {
  const { data } = await http.get<{ rows: ShippingBillMailCandidate[]; truncated: boolean }>(
    '/shipping/mail/bill-candidates',
    { params: { factory_id: factoryId } },
  )
  return data
}

export async function saveShippingMailAccount(payload: {
  factory_id: string
  host: string
  port: number
  username: string
  password: string
  use_ssl: boolean
  folder: string
  enabled: boolean
}) {
  const { data } = await http.put<{ account: ShippingMailAccount }>('/shipping/mail/account', payload)
  return data.account
}

export async function testShippingMailAccount(factoryId: string, password = '') {
  const { data } = await http.post<{ ok: boolean; message: string }>('/shipping/mail/account/test', {
    factory_id: factoryId,
    password,
  })
  return data
}

export async function syncShippingMailAccount(
  factoryId: string,
  options: { sinceDays?: number; limit?: number; includeSynced?: boolean; requestId?: string } = {},
) {
  const { data } = await http.post<{ run: ShippingMailSyncRun }>('/shipping/mail/account/sync', {
    factory_id: factoryId,
    since_days: options.sinceDays ?? 8,
    limit: options.limit ?? 50,
    include_synced: options.includeSynced ?? false,
    request_id: options.requestId,
  }, {
    timeout: 900_000,
  })
  announceShipmentChange(factoryId)
  return data.run
}

export async function listShippingMailRuns(factoryId: string) {
  const { data } = await http.get<{ runs: ShippingMailSyncRun[] }>('/shipping/mail/account/runs', {
    params: { factory_id: factoryId },
  })
  return data.runs
}

export type ShipmentProductNames = {
  zh: string
  en: string
  custom?: string
  display?: 'zh' | 'en' | 'both' | 'custom'
}
export type CabinetSharedField = 'contract' | 'country' | 'remark' | 'extraRemark' | 'so'

export interface LoadingLine extends FactoryAttribution {
  mailCargo?: boolean
  so?: string
  sharedCells?: Partial<Record<CabinetSharedField, string>>
  cabinetRemark?: string
  extraRemark?: string
  productNames?: ShipmentProductNames
  innerPack?: number | null
  customer?: string
  country?: string
  cartonDimensions?: import('@/features/shipping-management/cartonDimensions').CartonDimensions | null
  cartonVolume?: number | null
  cbmOverride?: number | null
  blankAfter?: boolean
  id: string
  tradingCompany: string
  tradingCompanyEdited?: boolean
  brand?: string
  contract: string
  filingCode: string
  declareCode: string
  coefficient?: number | null
  quantity: number | null
  cartons: number | null
  cartonsEdited?: boolean
  grossWeight: number | null
  netWeight: number | null
  cbm: number | null
  category: string
  grossPerCarton: number | null
  netPerCarton: number | null
  description: string
  department: string
  pallet?: number | null
  cartonMark?: string
  source?: {
    contract: string
    tradingHouse: string
    country: string
    brand: string
    so: string
    shippingNote: string
    remark: string
    grossWeight: number | null
    netWeight: number | null
    cbm: number | null
  }
}

export interface LoadingHeader {
  includeExtraRemark?: boolean
  originPortDetail?: string
  useDetailedAddress?: boolean
  customerPickup?: boolean
  endCustomer?: string
  dischargePort?: string
  plannedShipDate?: string
  customer?: string
  terminal?: string
  boxRange?: string
  consolidation?: string
  includeConsolidation?: boolean
  siDeadline?: string
  customsCutoff?: string
  etd?: string
  eta?: string
  warehouseManager?: string
  remark?: string
  destination?: string
  paymentTerms?: string
  factoryCarrier?: string
  shipper: string
  consignee: string
  tradingCompany: string
  soNo: string
  contractNo?: string
  filingCode?: string
  vessel: string
  voyage: string
  containerType: string
  cutoff: string
  sheetDate: string
  preparer: string
  brandNote: string
  poNo?: string
  originPort: string
  transportCompany: string
  tableName?: string
  number: string
  plate: string
  containerNo: string
  sealNo: string
  tareWeight: string
  destinationCountry: string
  bookingDate: string
  bookingNo?: string
  tradeTerm?: string
  shippingClerk?: string
  truckHead?: string
  cartonMark?: string
  photoNote: string
  department: string
}

export interface LoadingDraft {
  shipperFromMail?: boolean
  sourceFactoryId?: string
  number: string
  cabinetNumberOverride?: string
  header: LoadingHeader
  lines: LoadingLine[]
  totals: Record<string, number>
  taskId: string
}

export interface ProductSearchItem extends FactoryAttribution {
  mail_so?: string
  trading_house?: string
  product_name_en?: string
  product_name_zh?: string
  schedule_product_names?: Partial<ShipmentProductNames>
  inner_pack?: number | null
  declare_code?: string
  declareCode?: string
  destination_country?: string
  product_code: string
  product_name?: string
  quantity?: number | null
  cartons?: number | null
  coefficient?: number | null
  gross_weight?: number | null
  net_weight?: number | null
  cbm?: number | null
  contract_no?: string
  customer_po?: string
  country?: string
  consignee?: string
  so_number?: string
  brand?: string
  customer?: string
  source?: string
}

export async function searchScheduleProducts(factoryId: string, q: string) {
  const { data } = await http.get<{ items: ProductSearchItem[] }>('/shipping/loading-sheets/product-search', {
    params: { factory_id: factoryId, q },
  })
  return data.items
}

export async function lookupScheduleLines(factoryId: string, q: string) {
  const { data } = await http.get<{ lines: Array<Record<string, unknown>> }>('/shipping/loading-sheets/schedule-lines', {
    params: { factory_id: factoryId, q },
  })
  return data.lines
}

export async function draftLoadingSheet(factoryId: string, taskId: string, variant: 'dk' | 'w217' | 'hq' = 'dk'): Promise<LoadingDraft> {
  const { data } = await http.post<LoadingDraft>('/shipping/loading-sheets/draft', {
    factory_id: factoryId,
    task_id: taskId,
    variant,
  })
  return data
}

export async function getNextCabinetNumber(factoryId: string): Promise<string> {
  const { data } = await http.get<{ number: string }>('/shipping/loading-sheets/next-number', {
    params: { factory_id: factoryId },
  })
  return data.number
}

async function generateSheet(url: string, factoryId: string, fields: object) {
  const { data, headers } = await http.post<{ filename: string; number?: string }>(url, {
    factory_id: factoryId,
    ...fields,
  }, { params: { generate_only: true }, timeout: 120_000 })
  announceShipmentChange(factoryId)
  // Older services still respond with an attachment. Use only its metadata, never resubmit.
  const filename = data?.filename || attachmentFilename(headers['content-disposition'])
  if (!filename) throw new Error('未收到生成结果，请先检查下方记录。')
  return { filename, number: data?.number ?? String(headers['x-cabinet-number'] || '') }
}

export async function exportLoadingSheet(factoryId: string, draft: LoadingDraft, variant: 'dk' | 'hq' = 'dk', overwriteSheetId = '') {
  return generateSheet('/shipping/loading-sheets/export', factoryId, {
    sourceFactoryId: draft.sourceFactoryId ?? factoryId,
    taskId: draft.taskId,
    header: draft.header,
    lines: draft.lines,
    variant,
    ...(draft.cabinetNumberOverride ? { cabinetNumberOverride: draft.cabinetNumberOverride } : {}),
    ...(overwriteSheetId ? { sheetId: overwriteSheetId } : {}),
  })
}

export interface ZuruLine extends FactoryAttribution {
  id: string
  tradingHouse: string
  contract: string
  filingCode: string
  declareCode: string
  brand: string
  coefficient?: number | null
  quantity: number | null
  cartons: number | null
  grossWeight: number | null
  netWeight: number | null
  cbm: number | null
  cbmPerCarton?: number | null
  country: string
  grossPerCarton: number | null
  netPerCarton: number | null
  remark: string
  po: string
}

export interface ZuruHeader {
  factoryCarrier?: string
  toNames: string[]
  fromName: string
  sheetDate: string
  cutoff: string
  number: string
  soNo: string
  vesselVoyage: string
  blNo: string
  transportCompany: string
  containerType: string
  tradeTerm: string
  plate: string
  containerNo: string
  sealNo: string
  tareWeight: string
  originPort: string
  destinationCountry: string
}

export interface ZuruDraft {
  sourceFactoryId?: string
  taskId: string
  header: ZuruHeader
  lines: ZuruLine[]
  totals: Record<string, number>
}

export async function draftZuruSheet(factoryId: string, taskId: string): Promise<ZuruDraft> {
  const { data } = await http.post<ZuruDraft>('/shipping/loading-sheets/zuru/draft', {
    factory_id: factoryId,
    task_id: taskId,
  })
  return data
}

export async function exportZuruSheet(factoryId: string, draft: ZuruDraft): Promise<Blob> {
  const { data } = await http.post('/shipping/loading-sheets/zuru/export', {
    factory_id: factoryId,
    sourceFactoryId: draft.sourceFactoryId ?? factoryId,
    taskId: draft.taskId,
    header: draft.header,
    lines: draft.lines,
  }, { responseType: 'blob', timeout: 120_000 })
  announceShipmentChange(factoryId)
  return data as Blob
}

export interface ProductHistoryRecord {
  id: string
  product_code: string
  product_name: string
  category: string
  gross_per_carton: string
  net_per_carton: string
  customer: string
  source: string
  updated_at: string
}

export async function importProductHistory(factoryId: string, customer: string, files: File[]) {
  const form = new FormData()
  form.append('factory_id', factoryId)
  form.append('customer', customer)
  for (const file of files) form.append('files', file)
  const { data } = await http.post<{
    created: number
    updated: number
    total: number
    records: ProductHistoryRecord[]
  }>('/shipping/product-history/import', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 120_000,
  })
  return data
}

export async function listProductHistory(factoryId: string, customer = '') {
  const { data } = await http.get<{ records: ProductHistoryRecord[] }>('/shipping/product-history', {
    params: { factory_id: factoryId, customer },
  })
  return data.records
}

export interface TruckLine extends FactoryAttribution {
  id: string
  department: string
  tradingHouse: string
  contract: string
  filingCode: string
  declareCode: string
  name: string
  country: string
  category: string
  quantity: number | null
  coefficient: number | null
  pieces: number | null
  grossWeight: number | null
  netWeight: number | null
  cbm: number | null
  cartonMark: string
  totalCartons: string
  grossPerCarton: number | null
  netPerCarton: number | null
  remark: string
}

export interface TruckHeader {
  factoryCarrier?: string
  transport?: string
  shipper: string
  consignee: string
  reference: string
  toName: string
  vehicle: string
  cfs: string
  tradeTerm: string
  cc: string
  tableName: string
  consolidator: string
  scheduleText: string
  brandNote: string
  plate: string
  cutoff: string
  sheetDate: string
  preparer: string
  bookingDate: string
}

export interface TruckDraft {
  sourceFactoryId?: string
  taskId: string
  header: TruckHeader
  lines: TruckLine[]
  totals: Record<string, number>
}

export async function draftTruckSheet(factoryId: string, taskId: string): Promise<TruckDraft> {
  const { data } = await http.post<TruckDraft>('/shipping/loading-sheets/truck/draft', {
    factory_id: factoryId,
    task_id: taskId,
  })
  return data
}

export async function exportTruckSheet(factoryId: string, draft: TruckDraft): Promise<Blob> {
  const { data } = await http.post('/shipping/loading-sheets/truck/export', {
    factory_id: factoryId,
    sourceFactoryId: draft.sourceFactoryId ?? factoryId,
    taskId: draft.taskId,
    header: draft.header,
    lines: draft.lines,
  }, { responseType: 'blob', timeout: 120_000 })
  announceShipmentChange(factoryId)
  return data as Blob
}

export type TruckSharedField = 'country' | 'so' | 'remark' | 'extraRemark'

export interface BulkTruckLine extends FactoryAttribution {
  mailCargo?: boolean
  mailSo?: string
  productNames?: ShipmentProductNames
  innerPack?: number | null
  tradingHouseEdited?: boolean
  sharedCells?: Partial<Record<TruckSharedField, string>>
  extraRemark?: string
  soEdited?: boolean
  countryEdited?: boolean
  cartonDimensions?: LoadingLine['cartonDimensions']
  cbmOverride?: number | null
  cartonVolume?: number | null
  blankAfter?: boolean
  id: string
  tradingHouse: string
  contract: string
  filingCode: string
  declareCode: string
  coefficient: number | null
  name?: string
  quantity: number | null
  cartons: number | null
  boards: string
  grossWeight: number | null
  netWeight: number | null
  cbm: number | null
  country: string
  grossPerCarton: number | null
  netPerCarton: number | null
  cbmPerCarton: number | null
  brand: string
  so: string
  po: string
  shippingNote: string
  remark: string
  manual?: boolean
}

export type TruckCargoType = '散货' | '柜货'

export interface BulkTruckHeader {
  includeExtraRemark?: boolean
  vessel?: string
  voyage?: string
  originPortDetail?: string
  useDetailedAddress?: boolean
  mailSoNumbers?: string[]
  customerPickup?: boolean
  warehouseName?: string
  warehouseAddress?: string
  sharedTruck?: string
  includeConsolidation?: boolean
  loadingNote?: string
  warehouseManager?: string
  preparedDate?: string
  factoryCarrier?: string
  toNames: string[]
  fromName: string
  sheetDate: string
  vehicle: string
  transport: string
  truckType: string
  tradeTerm: string
  tableName: string
  tableNameEdited?: boolean
  cutoff: string
  originPort: string
  cargoType?: TruckCargoType
  filenameOverride?: string
  brandName?: string
  brandNote?: string
  contractNo?: string
  poNo?: string
  orderNo?: string
  filingCode?: string
  bookingNo?: string
  transportCompanyName?: string
  remark?: string
  shipper?: string
  consignee?: string
  country?: string
  arrivalCutoff?: string
  tradingHouse?: string
  plate?: string
  warehouseNo?: string
  consolidator?: string
  truckCount?: string | number
}

export interface BulkTruckDraft {
  shipperFromMail?: boolean
  sourceFactoryId?: string
  taskId: string
  header: BulkTruckHeader
  lines: BulkTruckLine[]
  totals: Record<string, number>
}

export async function draftBulkTruckSheet(factoryId: string, taskId: string): Promise<BulkTruckDraft> {
  const { data } = await http.post<BulkTruckDraft>('/shipping/loading-sheets/bulk-truck/draft', {
    factory_id: factoryId,
    task_id: taskId,
  })
  return data
}

export async function exportBulkTruckSheet(factoryId: string, draft: BulkTruckDraft) {
  return generateSheet('/shipping/loading-sheets/bulk-truck/export', factoryId, {
    sourceFactoryId: draft.sourceFactoryId ?? factoryId,
    taskId: draft.taskId,
    header: draft.header,
    lines: draft.lines,
  })
}

export interface W217Header {
  factoryCarrier?: string
  recipient: string
  secondRecipient: string
  truckHead: string
  soNo?: string | null
  vesselVoyage?: string | null
  blNo?: string | null
  sheetDate: string | null
  title: string
  titleEdited?: boolean | null
  tradeTerm: string
  preparer: string
  preparedDate: string | null
  brand: string
  tradingHouse: string
  transportCompany: string
}

export interface W217Line extends FactoryAttribution {
  cartonDimensions?: LoadingLine['cartonDimensions']
  cbmOverride?: number | null
  blankAfter?: boolean
  tradingHouse: string
  contract: string
  filingCode: string
  declareCode: string
  piecesPerCarton: number | null
  quantity: number | null
  cartons: number | null
  boards: number | null
  country: string
  grossPerCarton: number | null
  netPerCarton: number | null
  cartonVolume: number | null
  brand: string
  so: string
  po: string
  shippingNote: string
  remark: string
}

export interface W217Draft {
  sourceFactoryId?: string
  sourceTaskId?: string
  header: W217Header
  lines: W217Line[]
  cbmDivisor?: 35.34 | 35.4 | null
}

export type ShipmentWorkbookKind = 'dk' | 'truck' | 'w217'
export type ImportedShipmentWorkbook =
  | { kind: 'dk'; draft: LoadingDraft }
  | { kind: 'truck'; draft: BulkTruckDraft }
  | { kind: 'w217'; draft: W217Draft }

export async function importShipmentWorkbook(factoryId: string, kind: ShipmentWorkbookKind, file: File) {
  const data = new FormData()
  data.append('factory_id', factoryId)
  data.append('kind', kind)
  data.append('file', file)
  const result = await http.post<ImportedShipmentWorkbook>('/shipping/loading-sheets/import-workbook', data, { timeout: 120_000 })
  return result.data
}

export async function getW217Draft(factoryId: string): Promise<W217Draft> {
  const { data } = await http.get<W217Draft>('/shipping/loading-sheets/w217/draft', { params: { factory_id: factoryId } })
  return data
}

export async function exportW217Draft(factoryId: string, draft: W217Draft) {
  const { data, headers } = await http.post<Blob>('/shipping/loading-sheets/w217/export', {
    ...draft,
    sourceFactoryId: draft.sourceFactoryId ?? factoryId,
    factory_id: factoryId,
  }, { responseType: 'blob' })
  announceShipmentChange(factoryId)
  const filename = attachmentFilename(headers['content-disposition'])
  if (!filename) throw new Error('未收到 W 车文件名，请从导出记录下载')
  return { blob: data, filename }
}

function attachmentFilename(disposition: unknown) {
  const encoded = String(disposition ?? '').match(/filename\*=UTF-8''([^;]+)/i)?.[1]
  return encoded ? decodeURIComponent(encoded) : ''
}

export interface W217ExportRecord {
  id: string
  trackViews: boolean
  filename: string
  createdAt: string
  truckHead: string
  title: string
  sheetDate: string | null
  lineCount: number
  filingCodes: string[]
  soNos: string[]
  contractNos: string[]
  exceptionReason: string
}

const w217ExportsPath = '/shipping/loading-sheets/w217/exports'

export async function getW217ExportDraft(factoryId: string, id: string) {
  const { data } = await http.get<W217Draft>(`${w217ExportsPath}/${encodeURIComponent(id)}/draft`, {
    params: { factory_id: factoryId },
  })
  return data
}

export async function listW217Exports(factoryId: string) {
  const { data } = await http.get<{ records: W217ExportRecord[] }>(w217ExportsPath, { params: { factory_id: factoryId } })
  return data.records
}

export async function downloadW217Export(factoryId: string, id: string) {
  const { data, headers } = await requestShippingHistoryDownload('w217', factoryId, id)
  return { blob: data, filename: attachmentFilename(headers['content-disposition']) }
}

export async function renameW217Export(factoryId: string, id: string, filename: string) {
  const { data } = await http.patch<{ filename: string }>(`${w217ExportsPath}/${encodeURIComponent(id)}/filename`, { filename }, {
    params: { factory_id: factoryId },
  })
  return data
}

export async function openW217Export(factoryId: string, id: string) {
  const { data } = await http.post<{ filename: string; path: string }>(`${w217ExportsPath}/${encodeURIComponent(id)}/open`, null, {
    params: { factory_id: factoryId }, timeout: 120_000,
  })
  return data
}

export async function previewW217Export(factoryId: string, id: string) {
  const { data } = await http.post<{ filename: string; sheets: WorkbookPreviewSheet[] }>(
    `${w217ExportsPath}/${encodeURIComponent(id)}/preview`, null, { params: { factory_id: factoryId } },
  )
  return data
}

export async function setW217ExportException(factoryId: string, id: string, reason: string) {
  const { data } = await http.patch<{ exceptionReason: string }>(`${w217ExportsPath}/${encodeURIComponent(id)}/exception`, { reason }, {
    params: { factory_id: factoryId },
  })
  return data
}

export async function deleteW217Exports(factoryId: string, ids: string[]) {
  const { data } = await http.post<{ deleted: number }>(`${w217ExportsPath}/bulk-delete`, { ids }, { params: { factory_id: factoryId } })
  if (data.deleted) announceShipmentChange(factoryId)
  return data
}

export interface SupplementLine extends FactoryAttribution {
  blankAfter?: boolean
  id: string
  mixNo: string
  containerNo: string
  sealNo: string
  size: string
  itemNo: string
  description: string
  salesConf: string
  po: string
  ctns: number | null
  pallet: string
  qty: number | null
  booking: string
  deliveryDate: string
  cbmPerCarton: number | null
  cbm: number | null
  gwPerCarton: number | null
  gw: number | null
  pack: string
  tare: number | null
  vgm: number | null
}

export interface SupplementHeader {
  containerTares?: Record<string, number | null>
  filenameOverride?: string
  brandName?: string
  bookingNo?: string
  sourceSoNo?: string
  receiptManual?: boolean
  to: string
  from: string
  subject: string
  ref: string
  date: string
  customerMarket: string
  vessel: string
  portOfLoading: string
  portOfDischarge: string
  etd: string
  invoice: string
  origin: string
  receipt: string
}

export interface SupplementDraft {
  sourceFactoryId?: string
  purchaseOrderPairs?: [string, string][]
  taskId: string
  header: SupplementHeader
  lines: SupplementLine[]
  totals: Record<string, number | null>
}

export interface SupplementTruckSource {
  id: string
  kind: 'w217' | 'bulk'
  filename: string
  createdAt: string
  vehicle: string
  contractNos: string[]
  filingCodes: string[]
  soNos: string[]
}

const supplementTruckSourcesPath = '/shipping/loading-sheets/supplement/truck-sources'

export async function listSupplementTruckSources(factoryId: string) {
  const { data } = await http.get<{ records: SupplementTruckSource[] }>(supplementTruckSourcesPath, {
    params: { factory_id: factoryId },
  })
  return data.records
}

export async function importSupplementTruckSource(factoryId: string, id: string) {
  const { data } = await http.get<SupplementDraft>(`${supplementTruckSourcesPath}/${encodeURIComponent(id)}`, {
    params: { factory_id: factoryId },
  })
  return data
}

export async function draftSupplementSheet(factoryId: string, taskId: string): Promise<SupplementDraft> {
  const { data } = await http.post<SupplementDraft>('/shipping/loading-sheets/supplement/draft', {
    factory_id: factoryId,
    task_id: taskId,
  })
  return data
}

export async function lookupSupplementPurchaseOrders(factoryId: string, pairs: [string, string][]) {
  const { data } = await http.post<{ purchase_orders: Array<string | null> }>('/shipping/loading-sheets/supplement/purchase-orders', {
    factory_id: factoryId,
    pairs,
  })
  return data.purchase_orders
}

export async function exportSupplementSheet(factoryId: string, draft: SupplementDraft) {
  const { data, headers } = await http.post<Blob>('/shipping/loading-sheets/supplement/export', {
    factory_id: factoryId,
    sourceFactoryId: draft.sourceFactoryId ?? factoryId,
    taskId: draft.taskId,
    header: draft.header,
    lines: draft.lines,
  }, { responseType: 'blob', timeout: 120_000 })
  announceShipmentChange(factoryId)
  return { blob: data, filename: attachmentFilename(headers['content-disposition']) }
}

export interface CustomsDoc {
  id: string
  filename: string
  subject: string
  port: string
  container_type: string
  si_cutoff: string
  special_note: string
  size: number
  created_at: string
  read: boolean
}

export async function listCustomsDocs(factoryId: string) {
  const { data } = await http.get<{ docs: CustomsDoc[]; unread: number }>('/shipping/customs-docs', {
    params: { factory_id: factoryId },
  })
  return data
}

export async function markCustomsDocsRead(factoryId: string) {
  const { data } = await http.post<{ marked: number }>('/shipping/customs-docs/read', { factory_id: factoryId })
  return data
}

export async function downloadCustomsDoc(factoryId: string, docId: string) {
  const { data } = await http.get(`/shipping/customs-docs/${docId}/download`, {
    params: { factory_id: factoryId },
    responseType: 'blob',
    timeout: 120_000,
  })
  return data as Blob
}

export async function importFactorySchedule(factoryId: string, history = false) {
  const { data } = await http.post<{
    factory_id: string
    created: number
    updated: number
    groups: number
    lines: number
    history?: boolean
    matched?: number
  }>('/shipping/schedule-import', null, { params: { factory_id: factoryId, history }, timeout: 120_000 })
  return data
}

export interface CodeMappingImportRow {
  sourceFactoryId?: string
  sizeSpecId?: string
  legacySizeSpecId?: string
  rawLength?: string
  rawWidth?: string
  rawHeight?: string
  cartonLength?: string
  cartonWidth?: string
  cartonHeight?: string
  cuft?: string
  date: string
  contractNo: string
  code: string
  name: string
  quantity: string
  cartons: string
  perCarton: string
  category: string
  note: string
  gross: string
  net: string
  volume: string
  source: string
  country: string
  customer: string
  transport: string
  containerMode: string
  trip: string
  containerType: string
  plate: string
  containerNo: string
  sealNo: string
  port: string
  mode: string
  po: string
  status: string
  tone: 'blue' | 'orange' | 'red'
}

export async function fetchMappingYear(factoryId: string, year: string) {
  const { data } = await http.get<CodeMappingImportRow[]>('/shipping/code-mappings/registration', {
    params: { factory_id: factoryId, year },
  })
  // The original register API returned unmarked rows from a factory-specific path.
  for (const row of data) row.sourceFactoryId ??= factoryId
  return data
}

export async function exportCodeMappingRows(factoryId: string, date: string, rows: Array<Record<string, unknown>>) {
  const { data, headers } = await http.post<Blob>('/shipping/code-mappings/export', {
    factory_id: factoryId,
    date,
    rows,
  }, { responseType: 'blob' })
  const filename = attachmentFilename(headers['content-disposition'])
  if (!filename) throw new Error('未收到货号映射文件名')
  return { blob: data, filename }
}

export async function importCodeMappingFile(factoryId: string, file: File): Promise<{ filename: string; rows: CodeMappingImportRow[]; count: number }> {
  const form = new FormData()
  form.append('factory_id', factoryId)
  form.append('file', file)
  const { data } = await http.post<{ filename: string; rows: CodeMappingImportRow[]; count: number }>('/shipping/code-mappings/import', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 120_000,
  })
  return data
}

export interface ScheduleFileImportResult {
  sheet_count?: number
  changed_rows?: number
  protected_rows?: number
  batch_id?: string | null
  matched?: number
  filename: string
  size_mappings?: CodeMappingImportRow[]
  rows: number
  groups: number
  created: number
  updated: number
  undated_rows?: number
  task_ids?: string[]
  skipped_rows?: number
  skipped_locations?: { sheet: string; row: number }[]
  unrecognized_sheets?: string[]
}

export interface ScheduleColumn {
  index: number
  label: string
}

export interface ScheduleMapping {
  sheet: string
  header_row: number
  columns: Record<string, ScheduleColumn>
}

export interface ScheduleSheetPreview {
  issue?: string
  sheet: string
  header_row: number
  columns: (ScheduleColumn & { letter: string; sample: string })[]
  suggestions: Record<string, number>
}

export interface SchedulePreview extends ScheduleSheetPreview {
  sheets: { name: string; reason: string }[]
  others?: ScheduleSheetPreview[]
}

export interface ScheduleImportBatch {
  id: string
  filename: string
  at: string
  rows: {
    token: string; protected: string; sheet: string; row: number | null
    contract: string; code: string; customer: string; name: string; po: string; date: string; quantity: number | null
  }[]
}

export async function listScheduleImports(factoryId: string) {
  return (await http.get<ScheduleImportBatch[]>('/shipping/schedule-import/history', {
    params: { factory_id: factoryId },
  })).data
}

export async function deleteScheduleRows(factoryId: string, batchId: string, tokens: string[]) {
  return (await http.post<{ deleted: number }>('/shipping/schedule-import/delete-rows', {
    factory_id: factoryId, batch_id: batchId, tokens,
  }, { timeout: 120_000 })).data
}

function scheduleFileForm(factoryId: string, file: File, password: string) {
  const form = new FormData()
  form.append('factory_id', factoryId)
  form.append('file', file)
  if (password) form.append('password', password)
  return form
}

export async function previewScheduleFile(factoryId: string, file: File, password = '', sheet = '', headerRow = 0,
  headerRows?: Record<string, number>) {
  const form = scheduleFileForm(factoryId, file, password)
  if (sheet) form.append('sheet', sheet)
  if (headerRow) form.append('header_row', String(headerRow))
  if (headerRows) form.append('header_rows', JSON.stringify(headerRows))
  return (await http.post<SchedulePreview>('/shipping/schedule-import/preview', form, {
    headers: { 'Content-Type': 'multipart/form-data' }, timeout: 120_000,
  })).data
}

export async function importFactoryScheduleFile(factoryId: string, file: File, password = '', mapping?: ScheduleMapping | ScheduleMapping[]): Promise<ScheduleFileImportResult> {
  const form = scheduleFileForm(factoryId, file, password)
  if (mapping) form.append('mapping', JSON.stringify(mapping))
  const endpoint = mapping ? '/shipping/schedule-import/mapped' : '/shipping/schedule-import/file'
  const { data } = await http.post<ScheduleFileImportResult>(endpoint, form, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 120_000,
  })
  return data
}

export interface GeneratedDoc {
  id: string
  module: string
  origin_port_detail?: string
  filename: string
  filename_override?: string
  email_name?: string
  brand_name?: string
  task_id: string
  created_at: string
}

export async function listGeneratedDocs(factoryId: string, module: string, includeTaskId?: string) {
  const { data } = await http.get<{ docs: GeneratedDoc[] }>('/shipping/generated-docs', {
    params: { factory_id: factoryId, module, ...(includeTaskId ? { include_task_id: includeTaskId } : {}) },
  })
  return data.docs
}

export interface GeneratedDocDetail extends GeneratedDoc {
  shipperFromMail?: boolean
  sourceFactoryId?: string
  header: Record<string, unknown>
  lines: Array<Record<string, unknown>>
}

export async function getGeneratedDoc(factoryId: string, docId: string, options?: { mailSource: boolean }) {
  const { data } = await http.get<GeneratedDocDetail>(`/shipping/generated-docs/${docId}`, {
    params: { factory_id: factoryId, ...(options?.mailSource ? { mail_source: true } : {}) },
  })
  return data
}

export async function updateGeneratedDoc(
  factoryId: string,
  docId: string,
  header: Record<string, unknown>,
  lines: Array<Record<string, unknown>>,
  sourceFactoryId = factoryId,
) {
  const { data } = await http.patch<GeneratedDocDetail>(`/shipping/generated-docs/${docId}`, {
    factory_id: factoryId,
    sourceFactoryId,
    header,
    lines,
  })
  announceShipmentChange(factoryId)
  return data
}

async function requestShippingHistoryDownload(kind: Parameters<typeof shippingHistoryDownloadRequest>[0], factoryId: string, id: string) {
  const { url, params } = shippingHistoryDownloadRequest(kind, factoryId, id)
  const response = await http.get<Blob>(url, { params, responseType: 'blob', timeout: 120_000 })
  announceShipmentChange(factoryId)
  return response
}

export async function downloadGeneratedDoc(factoryId: string, docId: string) {
  const { data } = await requestShippingHistoryDownload('generated', factoryId, docId)
  return data
}

export async function downloadGeneratedDocAttachment(factoryId: string, docId: string) {
  const { data, headers } = await requestShippingHistoryDownload('generated', factoryId, docId)
  return { blob: data, filename: attachmentFilename(headers['content-disposition']) }
}

export async function previewGeneratedDoc(factoryId: string, docId: string) {
  const { data } = await http.post<{ opened: boolean; path: string; filename?: string; sheets?: WorkbookPreviewSheet[] }>(
    `/shipping/generated-docs/${docId}/preview`, null, { params: { factory_id: factoryId }, timeout: 120_000 },
  )
  return data
}

export async function previewLoadingSheet(factoryId: string, sheetId: string) {
  const { data } = await http.post<{ opened: boolean; path: string; filename?: string; sheets?: WorkbookPreviewSheet[] }>(
    `/shipping/loading-sheets/${sheetId}/preview`, null, { params: { factory_id: factoryId } },
  )
  return data
}

export async function renameLoadingSheet(factoryId: string, id: string, filename: string) {
  const { data } = await http.patch<{ filename: string }>(`/shipping/loading-sheets/${encodeURIComponent(id)}/filename`, { filename }, {
    params: { factory_id: factoryId },
  })
  return data
}

export async function updateGeneratedDocHeader(factoryId: string, docId: string, header: {
  contractNo?: string; plate?: string; remark?: string; filenameOverride?: string; cargoType?: TruckCargoType
}) {
  const { data } = await http.patch<{ updated: boolean; filename: string }>(
    `/shipping/generated-docs/${docId}/header`, header, { params: { factory_id: factoryId } },
  )
  if (data.updated) announceShipmentChange(factoryId)
  return data
}

export async function openGeneratedDoc(factoryId: string, docId: string) {
  const { data } = await http.post<{ opened: boolean; path: string; filename?: string; sheets?: WorkbookPreviewSheet[] }>(
    `/shipping/generated-docs/${docId}/open`, null, { params: { factory_id: factoryId } },
  )
  return data
}

export async function previewCustomsWorkbook(factoryId: string, docId: string) {
  const { data } = await http.post<{ filename: string; sheets: WorkbookPreviewSheet[] }>(
    `/shipping/customs-docs/${docId}/preview`, null, { params: { factory_id: factoryId } },
  )
  return data
}

export async function openCustomsDoc(factoryId: string, docId: string) {
  const { data } = await http.post<{ opened: boolean; path: string }>(
    `/shipping/customs-docs/${docId}/open`, null, { params: { factory_id: factoryId } },
  )
  return data
}

export async function deleteGeneratedDoc(factoryId: string, docId: string) {
  const { data } = await http.delete<{ deleted: boolean }>(`/shipping/generated-docs/${docId}`, {
    params: { factory_id: factoryId },
  })
  if (data.deleted) announceShipmentChange(factoryId)
  return data
}

export async function deleteCustomsDoc(factoryId: string, docId: string) {
  const { data } = await http.delete<{ deleted: boolean }>(`/shipping/customs-docs/${docId}`, {
    params: { factory_id: factoryId },
  })
  return data
}

export async function saveGeneratedDoc(factoryId: string, docId: string) {
  const { data } = await http.post<{ saved: boolean; path: string }>(
    `/shipping/generated-docs/${docId}/save`, null, { params: { factory_id: factoryId } },
  )
  return data
}

export async function saveCustomsDoc(factoryId: string, docId: string) {
  const { data } = await http.post<{ saved: boolean; path: string }>(
    `/shipping/customs-docs/${docId}/save`, null, { params: { factory_id: factoryId } },
  )
  return data
}

export async function generateShippingDocs(factoryId: string, taskId: string, modules: string[]) {
  const { data } = await http.post<{ docs: Array<{ module: string; filename: string; id: string }> }>(
    '/shipping/generated-docs/generate',
    { factory_id: factoryId, task_id: taskId, modules },
    { timeout: 120_000 },
  )
  if (data.docs.length) announceShipmentChange(factoryId)
  return data
}

export interface ShippingScheduleRow extends FactoryAttribution {
  mail_so?: string
  schedule_product_names?: Partial<ShipmentProductNames>
  inner_pack?: number | null
  mail_task_id?: string
  task_id: string
  so_number: string
  customer: string
  container_type: string
  port: string
  destination_country: string
  planned_ship_date: string
  si_deadline: string
  cutoff_date: string
  status: string
  contract_no: string
  product_code: string
  declare_code?: string
  product_name: string
  product_name_en?: string
  customer_po: string
  trading_house?: string
  country?: string
  brand?: string
  quantity: number | null
  cartons: number | null
  gross_weight?: number | null
  net_weight?: number | null
  cbm: number | null
  order_date: string
  inspection_date: string
  requested_ship_date: string
  sales_order_no: string
  packing: number | null
  standard: string
  shipping_note?: string
  remark: string
}

/** 工厂排期单明细：一个备案货号可能对应多个合同号，接口已按 合同 × 货号 拆行。 */
export async function listScheduleRows(factoryId: string, pair?: { contract_no: string; product_code?: string }) {
  const { data } = await http.get<{ rows: ShippingScheduleRow[]; tasks: number }>(
    '/shipping/schedule/rows',
    { params: { factory_id: factoryId, ...pair } },
  )
  return data
}

export async function getMailScheduleCandidates(factoryId: string, query: {
  contract_no: string
  bookings: string[]
  purchase_orders: string[]
  product_codes: string[]
  truck: boolean
}, signal?: AbortSignal) {
  const { data } = await http.post<{ sourceFactoryId: string; rows: ShippingScheduleRow[] }>(
    '/shipping/schedule/mail-candidates', { ...query, factory_id: factoryId }, { signal },
  )
  if (data.sourceFactoryId !== factoryId) throw new Error('排单厂区不一致，请重新选择本厂邮件。')
  return data.rows
}

export interface PalletStatsSummary {
  totalPallets: number
  totalContainers: number
  estimatedCost: number
  recordCount: number
  customerCount: number
}

export interface PalletStatsGroup {
  key: string
  factoryId: string
  factoryName: string
  customer: string
  spec: string
  unitPrice: number
  containerCount: number
  totalPallets: number
  estimatedCost: number
  recordCount: number
}

export type PalletRecordType = 'manual' | 'loading_sheet' | 'generated_doc'

export interface PalletStatsDetail {
  id: string
  factoryId: string
  originFactoryId?: string
  factoryName: string
  date: string
  customer: string
  containerNo: string
  containerType: string
  soNo: string
  contractNo: string
  filingCodes: string[]
  spec: string
  cartons: number
  pallets: number
  unitPrice: number
  estimatedCost: number
  source: string
  isContainer: boolean
  recordType: PalletRecordType
  editable: boolean
  remark: string
}

export interface PalletStatsResponse {
  year: string
  month: string
  factoryId: string
  customer: string
  q: string
  availableFactories: Array<{ id: string; name: string }>
  availableCustomers: string[]
  availableYears: string[]
  availableMonths: string[]
  excludedCount: number
  summary: PalletStatsSummary
  groups: PalletStatsGroup[]
  details: PalletStatsDetail[]
}

export interface ManualPalletRecordPayload {
  factory_id: string
  ship_date: string
  customer: string
  container_no?: string
  container_type?: string
  so_no?: string
  contract_no?: string
  filing_codes?: string
  spec?: string
  cartons?: number
  pallets: number
  unit_price?: number | null
  is_container?: boolean
  remark?: string
  record_type?: PalletRecordType
  origin_factory_id?: string
}

export interface PalletBatchDeleteItem {
  id: string
  factoryId: string
  originFactoryId?: string
  recordType: PalletRecordType
}

export interface PalletGroupUpdatePayload {
  items: PalletBatchDeleteItem[]
  factory_id: string
  customer: string
  spec: string
  container_count: number
  total_pallets: number
  unit_price: number
  estimated_cost?: number | null
  cost_overridden?: boolean
}

export interface PalletBatchDeleteResult {
  deletedManualCount: number
  excludedSyncCount: number
  totalRemoved: number
}

export async function fetchShippingPalletStats(params: {
  factory_id?: string
  year?: string
  month?: string
  customer?: string
  unit_price?: number
  q?: string
}): Promise<PalletStatsResponse> {
  const { data } = await http.get<PalletStatsResponse>('/shipping/pallet-stats', { params })
  return data
}

export async function exportShippingPalletStats(params: {
  factory_id?: string
  year?: string
  month?: string
  customer?: string
  unit_price?: number
  q?: string
}): Promise<Blob> {
  const { data } = await http.get('/shipping/pallet-stats/export', {
    params,
    responseType: 'blob',
    timeout: 120_000,
  })
  return data as Blob
}

export async function createShippingPalletRecord(payload: ManualPalletRecordPayload) {
  const { data } = await http.post('/shipping/pallet-stats/records', payload)
  return data
}

export async function updateShippingPalletRecord(recordId: string, payload: ManualPalletRecordPayload) {
  const { data } = await http.put(`/shipping/pallet-stats/records/${encodeURIComponent(recordId)}`, payload)
  return data
}

export async function updateShippingPalletGroup(payload: PalletGroupUpdatePayload) {
  const { data } = await http.put<{ updatedCount: number }>('/shipping/pallet-stats/groups', payload)
  return data
}

export async function batchDeleteShippingPalletRecords(items: PalletBatchDeleteItem[]): Promise<PalletBatchDeleteResult> {
  const { data } = await http.post<PalletBatchDeleteResult>('/shipping/pallet-stats/records/batch-delete', { items })
  return data
}

export async function restoreExcludedShippingPalletRecords(factoryId: string = 'all'): Promise<{ restoredCount: number }> {
  const { data } = await http.post<{ restoredCount: number }>('/shipping/pallet-stats/restore-excluded', {
    factory_id: factoryId,
  })
  return data
}
