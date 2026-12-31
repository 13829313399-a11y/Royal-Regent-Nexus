import type { ProductionFactoryContextId, Tone } from '../../data/enterpriseMock'
import type { TestPlan } from './applications/application'

export type QaEngineeringTestType =
  | 'ep'
  | 'drop'
  | 'tensile'
  | 'torque'
  | 'transport'
  | 'aging'
  | 'salt-spray'

export type QaEngineeringTestStage = 'EP' | 'FEP' | 'PP'

export type QaEngineeringTestStatus = 'pending' | 'testing' | 'review' | 'archived'

export type QaEngineeringTestListStatus = QaEngineeringTestStatus | 'all' | 'active' | 'disabled'

export type QaEngineeringVerdict = 'pass' | 'fail'

export type QaMeasurementKind = 'numeric' | 'visual'

export type QaItemResult = 'pass' | 'fail'

export interface QaTestItem {
  id: string
  name: string
  clause: string
  kind: QaMeasurementKind
  unit?: string
  limit?: number
  comparator?: 'gte' | 'lte'
  value: number | null
  result: QaItemResult | null
}

export interface QaTimelineEvent {
  id: string
  at: string
  actor: string
  action: string
  note?: string
}

export interface QaAttachment {
  name: string
  kind: 'photo' | 'document' | 'log'
  meta: string
}

export interface QaEngineeringTestSample {
  sku: string
  name: string
  customer: string
  batch: string
  quantity: number
  source: string
  factoryId: ProductionFactoryContextId
}

export type EpFormat = '01' | '02'
export interface WorkbookCover { name: string; sku: string; customer: string; source: string; quantity: string }
export interface WorkbookFile { digest?: string; cover?: WorkbookCover; error?: string }
export interface EpReportData {
  kind?: 'salt-spray' | 'paper'
  format?: EpFormat
  appendixVersion?: 2
  documentName?: string
  cells: Record<string, string>
  checks: Record<number, boolean>
  photos: Record<string, string>
}

// Only passed to the workbook generator. Personal settings stay out of the shared test record.
export interface ReportExport extends EpReportData {
  cover?: { factoryId: ProductionFactoryContextId; testPlan?: TestPlan }
}

export interface QaEngineeringTest {
  id: string
  brand?: string
  requestNo: string
  documentName?: string
  type: QaEngineeringTestType
  stage: QaEngineeringTestStage
  epWorkbookId?: string
  epReviewDigest?: string
  epReviewVersion?: number
  epReport?: EpReportData
  sample: QaEngineeringTestSample
  standard: string
  method: string
  owner: string
  reviewer: string
  priority: 'normal' | 'urgent'
  dueDate: string
  createdAt: string
  archivedAt?: string
  status: QaEngineeringTestStatus
  verdict: QaEngineeringVerdict | null
  reportNo?: string
  returnReason?: string
  disabled?: boolean
  items: QaTestItem[]
  attachments: QaAttachment[]
  timeline: QaTimelineEvent[]
}

export interface QaEngineeringTestInlineDraft {
  owner: string
  priority: 'normal' | 'urgent'
  dueDate: string
}

export interface QaTestItemTemplate {
  name: string
  clause: string
  kind: QaMeasurementKind
  unit?: string
  limit?: number
  comparator?: 'gte' | 'lte'
}

export interface QaTestTypeDefinition {
  id: QaEngineeringTestType
  name: string
  shortName: string
  standard: string
  method: string
  summary: string
  accent: string
  items: QaTestItemTemplate[]
}

export interface QaStatusMeta {
  label: string
  tone: Tone
}

export interface QaEngineeringTestPreset {
  protocol?: QaEngineeringTestDraft['protocol']
  type?: QaEngineeringTestType
  stage?: QaEngineeringTestStage
  name?: string
  customer?: string
}

export interface QaEngineeringTestDraft {
  brand?: string
  protocol?: 'salt-01' | 'paper-01'
  epFormat?: EpFormat
  documentName?: string
  type: QaEngineeringTestType
  stage: QaEngineeringTestStage
  sku: string
  name: string
  customer: string
  batch: string
  quantity: number
  source: string
  dueDate: string
  priority: 'normal' | 'urgent'
  note: string
}

export interface QaEngineeringTestFilters {
  status: QaEngineeringTestListStatus
  type: QaEngineeringTestType | 'all'
  types?: QaEngineeringTestType[]
  excludeDisabled?: boolean
  stage?: QaEngineeringTestStage | 'all'
  year?: string
  query: string
}
