import type { CartonExceptionResponse, CartonImportPreviewRow, CartonScheduleOrder } from '@/api/cartonProcurement'
import type { ScheduleOrderReminder } from '@/lib/cartonScheduleDeadline'
export type BusinessOrderAlertKind = 'SCHEDULE_HOLD' | 'MISSING_ORDER' | 'NEW_ORDER' | 'QUANTITY_INCREASE' | 'QUANTITY_DECREASE' | 'QUANTITY_REVIEW' | 'SCHEDULE_CANCELLED' | 'CANCELLED_AFTER_ORDER'

export interface BusinessOrderAlert {
  id: string
  alertNo: string
  kind: BusinessOrderAlertKind
  customerCode: string
  customerName: string
  contractNo: string
  itemNo: string
  productName: string
  scheduleQuantity: number
  orderQuantity: number
  differenceQuantity: number
  orderNo: string
  orderStatus: string
  sourceFilename: string
  sourceOperatorName: string
  sourceCreatedAt: string
  suggestion: string
  exception: CartonExceptionResponse | null
  batchId: string
  status: CartonExceptionResponse['status']
  reminder: ScheduleOrderReminder | null
  sourceRow: CartonImportPreviewRow | null
  order: CartonScheduleOrder | null
}
