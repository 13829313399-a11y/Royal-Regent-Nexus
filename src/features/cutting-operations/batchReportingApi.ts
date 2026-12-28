import { http } from '@/lib/http'
import type { CUTTING_FACTORY } from './navigation'
import type { ProductionInput, ReportCommand } from './reportingApi'
import type { BatchKind } from './workbenchTasks'

export interface ReportBatch {
  factory_id: typeof CUTTING_FACTORY
  operation_id: string
  kind: BatchKind
  rows: Array<{
    line_id: string
    expected_version: number
    document_id: string
    initial_resource?: ReportCommand['initial_resource']
    entry: ProductionInput
  }>
}
type Submitted = { count: number }
type Recovery = { state: 'committed'; result: Submitted } | { state: 'abandoned' }

const path = '/cutting-operations/report-batches'
export const batchReportingApi = {
  async submit(body: ReportBatch) {
    return (await http.post<Submitted>(path, body)).data
  },
  async recover(command: ReportBatch) {
    return (await http.post<Recovery>(path + '/recover', { command })).data
  },
}
