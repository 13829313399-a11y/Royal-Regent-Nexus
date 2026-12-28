import { http } from '@/lib/http'

const endpoint = '/warehouse-operations/fabric/cutover'
const params = { factory_id: 'huakang-c' }

export const cutoverChecks = ['已退待补', '裁床已发未签', '待审业务'] as const
export type CutoverCheck = typeof cutoverChecks[number]
export type CutoverAction = 'ALL' | 'ERROR'

export interface CutoverCommand {
  cutoff: string
  source_no: string
  request_id: string
}

export interface CutoverRow {
  sheet: string
  row: number
  source_id: string
  old_sheet: string
  old_row: string
  label: string
  action: 'NEW' | 'LINKED' | 'VERIFIED' | 'ERROR'
  errors: string[]
  href?: string
  target?: string
}

export interface CutoverBatch {
  id: string
  source_no: string
  cutoff: string
  filename: string
  actor_name: string
  occurred_at: string
  totals: Partial<Record<CutoverRow['action'], number>>
}

export interface CutoverPreview extends Partial<CutoverBatch> {
  visible_total: number
  counts: Record<string, { rows: number; errors: number }>
  rows: CutoverRow[]
  missing: { kind: CutoverCheck; reference: string; voucher: string; quantity: string; href: string }[]
  error_count: number
  token: string
}

function form(command: CutoverCommand, file: File) {
  const data = new FormData()
  for (const [key, value] of Object.entries({ ...params, ...command })) data.append(key, value)
  data.append('file', file)
  return data
}

export const fabricCutoverApi = {
  async history() {
    return (await http.get<{ can_import: boolean; history: CutoverBatch[] }>(endpoint, { params })).data
  },
  async template() {
    return (await http.get<Blob>(endpoint + '/template', { params, responseType: 'blob' })).data
  },
  async preview(command: CutoverCommand, file: File, page: number, action: CutoverAction) {
    const data = form(command, file)
    data.append('page', String(page))
    data.append('action', action)
    return (await http.postForm<CutoverPreview>(endpoint + '/preview', data)).data
  },
  async apply(command: CutoverCommand, file: File, token: string, confirmations: CutoverCheck[]) {
    const data = form(command, file)
    data.append('token', token)
    for (const check of confirmations) data.append('confirmations', check)
    return (await http.postForm<CutoverPreview>(endpoint + '/apply', data)).data
  },
  async status(requestId: string) {
    return (await http.get<{ id: string | null }>(endpoint + '/requests/' + requestId, { params })).data
  },
  async batch(id: string, page: number, action: CutoverAction) {
    return (await http.get<CutoverPreview>(endpoint + '/batches/' + id, { params: { ...params, page, action } })).data
  },
}
