import type { CartonMarkAutoCheckResponse, CartonMarkDocumentContentCheckResponse, CartonMarkQcRecord, CartonMarkComparisonItem } from '@/api/cartonMark'
import type { ProductionFactoryContextId } from '@/data/enterpriseMock'

export interface CartonMarkTemplateRecord {
  id: string
  factoryId: ProductionFactoryContextId
  factoryName: string
  customerName: string
  po: string
  item: string
  contractNumber: string
  fileName: string
  fileSize: number
  uploadedAt: string
  version: number
  pdfUrl?: string
  fileBlob?: Blob
  excelFileName?: string
  excelFileSize?: number
  excelUrl?: string
  documentCheckResult?: CartonMarkDocumentContentCheckResponse
  documentCheckErrorMessage?: string
  documentCheckedAt?: string
  checkStatus: string
  qcReady: boolean
  createdByName: string
  manualReleased: boolean
  manualReleaseReason: string
  manualReleaseSourceStatus: string
  manualReleasedByName: string
  manualReleasedAt: string
}

export interface CartonMarkPhotoRecord {
  server?: CartonMarkQcRecord
  id: string
  templateId: string
  factoryId: ProductionFactoryContextId
  factoryName: string
  customerName: string
  po: string
  item: string
  contractNumber: string
  fileName: string
  fileSize: number
  uploadedAt: string
  sequence: number
  status: string
  reviewedAt?: string
  reviewedBy?: string
  autoCheckResult?: CartonMarkAutoCheckResponse
  autoCheckErrorMessage?: string
  autoCheckedAt?: string
  imageUrl?: string
  imageBlob?: Blob
  frontFileName?: string
  frontFileSize?: number
  frontImageUrl?: string
  frontImageBlob?: Blob
  sideFileName?: string
  sideFileSize?: number
  sideImageUrl?: string
  sideImageBlob?: Blob
}

export interface StoredCartonMarkPhotoRecord extends Omit<CartonMarkPhotoRecord, 'imageUrl' | 'frontImageUrl' | 'sideImageUrl' | 'factoryId' | 'factoryName' | 'contractNumber'> {
  contractNumber?: string
  factoryId?: ProductionFactoryContextId
  factoryName?: string
}

export type CartonMarkPhotoSide = 'front' | 'side'
export type CartonMarkWorkspaceMode = 'warehouse' | 'qa' | 'qc'

export interface LeftLabelFeedback {
  total: number
  passed: number
  issues: CartonMarkComparisonItem[]
}
