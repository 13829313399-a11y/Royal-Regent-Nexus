import { http } from '@/lib/http'

export type BuzzBeeSheet = string
export interface WorkbookColumn { key: string; label: string; letter: string }
export interface WorkbookRow {
  id: string
  sheet: BuzzBeeSheet
  position: number
  linked: boolean
  values: Record<string, string>
  display: Record<string, string>
  versions: Record<string, number>
}
export interface WorkbookPage {
  initialized: boolean
  import_token?: string
  last_import?: ImportReport
  can_write: boolean
  can_export: boolean
  import_enabled: boolean
  filename: string
  revision: number
  total: number
  page_size: number
  rows: WorkbookRow[]
  sheets: Array<{ key: BuzzBeeSheet; label: string; columns: WorkbookColumn[] }>
}
export interface WorkbookChange {
  row_id: string
  sheet: BuzzBeeSheet
  field: string
  value: string
  base_value: string
  base_version: number
}
export interface ImportReport {
  kept_layout?: boolean
  duplicate?: boolean
  initialized: boolean
  imported: number
  updated: number
  unmatched: number
  ambiguous: number
  unkeyed: number
  conflicts: number
  issues: Array<{kind: string; sheet: string; row: number; field: string; column?: string}>
}
function createWorkbook(factoryId: string, customer: string) {
  const isBuzzBee = factoryId === 'huaxing' && customer === 'buzzbee'
  const base = isBuzzBee ? '/customer-order-ledger/schedule/buzzbee' : '/customer-order-ledger/workbooks/' + encodeURIComponent(customer)
  const factory = { factory_id: factoryId }
  const fileTimeout = isBuzzBee ? 300_000 : 180_000

  async function exportBlob() {
    return (await http.get<Blob>(base + '/export', { params: factory, responseType: 'blob', timeout: fileTimeout })).data
  }

  return {
    exportBlob,
    async read(sheet: BuzzBeeSheet, page: number, q: string) {
      return (await http.get<WorkbookPage>(base, { params: { ...factory, sheet, page, q, whole_sheet: true } })).data
    },
    async revisionSettings() {
      return (await http.get<{item_sheets:string[]; revision:number; import_enabled:boolean; import_token:string}>(base + '/revision', {params:factory})).data
    },
    async revision() {
      return (await http.get<{ revision: number }>(base + '/revision', {params: factory})).data.revision
    },
    async save(edits: WorkbookChange[]) {
      return (await http.patch<{ updated: number; preserved: number }>(base + '/cells', { edits }, { params: factory })).data
    },
    async importFile(file: File, token?: string, revision?: number) {
      const body = new FormData()
      body.append('file', file)
      if (token !== undefined) body.append('expected_import', token)
      if (revision !== undefined) body.append('expected_revision', String(revision))
      return (await http.post<ImportReport>(base + '/import', body, {
        params: factory, headers: { 'Content-Type': 'multipart/form-data' }, timeout: fileTimeout,
      })).data
    },
    async download(filename: string) {
      const data = await exportBlob()
      const url = URL.createObjectURL(data)
      try {
        const link = document.createElement('a')
        link.href = url
        link.download = filename.replace(/\.xlsx$/i, '') + '_线上排期.xlsx'
        document.body.appendChild(link)
        link.click()
        link.remove()
      } finally { setTimeout(() => URL.revokeObjectURL(url), 1000) }
    },
  }
}

export const buzzbeeSchedule = createWorkbook('huaxing', 'buzzbee')
export const customerWorkbook = createWorkbook

export function importSummary(r: ImportReport) {
  if (r.duplicate) return '这份排期已导入过，线上数据已保留。'
  if (r.initialized) return `已按上传工作簿初始化，共 ${r.imported} 行。`
  const layoutNotice = r.kept_layout ? ' 线上存在文件未覆盖或重复的明细，本次沿用原工作簿版式。' : ''
  const added = r.imported ? `已导入 ${r.imported} 行，` : ''
  return `${added}已更新 ${r.updated} 个单元格；未匹配 ${r.unmatched} 行、重复身份 ${r.ambiguous} 行、无订单标识 ${r.unkeyed} 行，保留冲突 ${r.conflicts} 处。` + layoutNotice
}
