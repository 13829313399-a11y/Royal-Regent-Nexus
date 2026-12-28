import type { orderPrompt } from '../orders/prompts'
import type { api, Material } from '../../api/client'
import type { toast } from '../../components/ui/toast'
import type { shipmentState } from './state'
import type { SheetEdit } from '../../utils/shipmentSheet'
import type { ShipmentImportItem } from '../../utils/shipmentImport'
import type { MergedEditorRow } from '../../utils/shipmentMergedEditor'
import type { cartonLayout } from '../../utils/shipmentOrder'
export interface ShipmentSummary {
  id: number
  customer?: string
  container_no?: string
  container_count?: number
  ship_date?: string
  load_date?: string
  bl_no?: string
  rate?: number
  status?: string
  created_at?: string
  item_count?: number
}

export interface ShipmentItem {
  purchase_charge_ratio?: number
  purchase_basis_id?: number
  purchase_charge_limit?: number | null
  _rowKey?: number
  material_snapshot?: Material
  carton_no?: string
  id?: number
  outbound_id?: number
  material_id?: number
  seq?: number
  kg?: number
  qty?: number
  cartons?: number
  carton_group?: string
  qty_per_carton?: string
  weighing_qty?: number
  purchase_unit?: string
  pallet?: string
  price?: number
  currency?: string
  po_no?: string
  po_date?: string
  supplier?: string
  customs_company?: string
  bl_head?: string
  contract_no?: string
  contract_date?: string
  invoice_no?: string
  invoice_date?: string
  invoice_price?: number
  product_use?: string
  formula_name?: string
}

export interface ShipmentDetail extends ShipmentSummary {
  items?: ShipmentItem[]
}

export interface OutByMat {
  purchase_charge_ratio?: number
  purchase_basis_id?: number
  purchase_charge_limit?: number | null
  outbound_id: number
  po_item_id?: number
  material_id?: number
  code?: string
  name_zh?: string
  spec?: string
  po_no?: string
  supplier?: string
  out_date?: string
  outbound_qty?: number
  allocated_other?: number
  allocated_current?: number
  allocatable_qty?: number
  price?: number
  currency?: string
  purchase_unit?: string
  po_date?: string
  customs_company?: string
}

export interface ShipmentForm {
  customer?: string
  container_no?: string
  container_count?: number
  ship_date?: string
  load_date?: string
  bl_no?: string
  rate?: number
  status?: string
}

export const STATUS = [
  { value: 'draft', label: '草稿', color: 'default' as const },
  { value: 'loaded', label: '已装箱', color: 'processing' as const },
  { value: 'shipped', label: '已出运', color: 'warning' as const },
  { value: 'arrived', label: '已到港', color: 'success' as const },
]

export const CURR = [
  { value: 'IDR', label: '印尼盾 IDR' },
  { value: '¥', label: '¥' },
  { value: 'HK$', label: 'HK$' },
  { value: 'US$', label: 'US$' },
  { value: '€', label: '€' },
  { value: '£', label: '£' },
  { value: '¥(JPY)', label: '¥(JPY)' },
]

export const UNIT_LIST = ['KGM', 'PCE', 'SET', 'TNE']

export const BL_HEAD_LIST = ['華登製品實業有限公司', '華登(全球)有限公司', '东莞市雅洛轩进出口贸易有限公司']
export type ShipmentContext = ReturnType<typeof shipmentState> & {
  readOnly: boolean
  prompt: typeof orderPrompt
  message: typeof toast
  api: typeof api
  matMap: Map<number, any>
  orderedItems: (values: ShipmentItem[]) => ShipmentItem[]
  items: ShipmentItem[]
  outCandidates: OutByMat[]
  selectedOutIds: (string | number)[]
  consolidatedItems: MergedEditorRow<ShipmentItem>[]
  showConsolidated: boolean
  consolidatedCartons: ReturnType<typeof cartonLayout>
  customsOptions: { value: string; label: string }[]
  cartonRows: ReturnType<typeof cartonLayout>
  outByMat: Map<number, number>
  num: (n: unknown) => number
  decimals: (n: unknown) => number
  filtered: ShipmentSummary[]
  statsByStatus: Map<string, number>
  customerStats: [string, number][]
  tot: { qty: number; net: number; gross: number; cartons: number; cbm: number; amount: number }
  recordSheetUndo(): any
  resetSheetUndo(): any
  undoSheetEdit(): any
  setItems(update: ShipmentItem[] | ((current: ShipmentItem[]) => ShipmentItem[]), trackUndo?: boolean): any
  requestMergeCartons(): any
  mergeCartons(): any
  unmergeCartons(): any
  selectedSourceKeys(): any
  load(): Promise<any>
  loadCustomers(): Promise<any>
  loadLatestSchedule(): Promise<any>
  buildMatToPo(): Promise<Map<number, { po: any; it: any }>>
  makeItem(
    m: any,
    qty: number,
    opts?: { poInfo?: { po: any; it: any }; poNo?: string; productUse?: string; outboundId?: number },
  ): ShipmentItem
  loadMatsByCodes(codes: string[]): Promise<Map<string, any[]>>
  appendItems(newItems: ShipmentItem[]): any
  loadMatsForItems(idsRaw: (number | undefined)[], force?: boolean): Promise<any>
  calc(it: ShipmentItem & { sources?: ShipmentItem[] }, physicalCartons?: number): {
    m: any
    grossTotal: number
    netTotal: number
    cbmEach: number
    cbmTotal: number
    invoiceAmount: number
    purchaseAmount: number
  }
  effectiveWeighingQty(it: ShipmentItem, material: any): number
  partitionOf(poNo?: string): '' | 'RRI' | 'RRM'
  applyPartition(merged: ShipmentItem[]): any
  pullFromSchedule(): Promise<any>
  loadOutbound(shipmentId?: number): Promise<any>
  closeOutboundLink(): any
  openOutboundLink(row: ShipmentItem): Promise<any>
  confirmOutboundLink(): Promise<any>
  loadProductCodes(): Promise<any>
  closeOutboundPicker(): any
  pullFromOutbound(): Promise<any>
  loadManMats(code: string): Promise<any>
  pullManual(): Promise<any>
  openTools(): Promise<any>
  pullTools(): any
  openCreate(): any
  openEdit(s: ShipmentSummary): Promise<any>
  save(closeAfterSave?: boolean): Promise<boolean>
  closeEditor(): any
  requestCloseEditor(): any
  requestDiscardChanges(): any
  del(id: number): Promise<any>
  delSelected(): Promise<any>
  computeValidation(): Promise<{ hard: string[]; warn: string[] }>
  runValidation(): Promise<any>
  exportShipmentExcel(): Promise<any>
  patchItem(i: number, k: keyof ShipmentItem, v: any): any
  editSheetCells(edits: SheetEdit[]): any
  mergedCellValue(row: number, field: string): string | number | undefined
  sheetDisplayValue(row: number, col: number): string | number | undefined
  writeMergedCells(edits: SheetEdit[], batch: boolean, _synchronous?: boolean): Promise<any>
  kgForItem(it: ShipmentItem, m: any): number
  patchQtyOrPack(i: number, k: 'qty' | 'qty_per_carton', v: any): any
  patchMatDim(materialId: number | undefined, field: string, value: any): any
  addItem(): any
  delItem(i: number): any
  fillItemDown(sourceIndex: number, targetIndex: number, field: keyof ShipmentItem): any
  readPurchaseBasis(items: ShipmentItem[], shipmentId?: number): Promise<ShipmentItem[]>
  requestCancelOutboundLink(row: ShipmentItem): void
  redoSheetEdit(): void
  runImport(imported: ShipmentImportItem[], targets: number[], reviewedTargets?: readonly (number | undefined)[]): any
}
