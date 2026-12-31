import { requestsTransportReport } from './application'
import type { ApplicationRecord } from './applicationRecords'
import { appendPhotoNotes, photoLimit, type PhotoNotes, type TransportPhoto } from './transportPhotos'

export interface PhotoDocuments {
  records: ApplicationRecord[]
  editing?: ApplicationRecord
  dirty: boolean
  warning: string
  save: (target: ApplicationRecord, photos: TransportPhoto[], notes: PhotoNotes) => Promise<ApplicationRecord | void>
}

// A saved revision must never replace unsaved edits, even when another tab has since updated it.
export function photoDocumentProblem(record: ApplicationRecord, editing: ApplicationRecord | undefined, dirty: boolean) {
  if (!requestsTransportReport(record.form.description)) return '无运输附页'
  if (editing?.id === record.id) {
    if (editing.workbookId !== record.workbookId) return '请重新打开该申请单'
    if (dirty) return '当前单有修改，请先保存'
  }
  return ''
}

export function withAddedPhotos(record: ApplicationRecord, photos: TransportPhoto[], notes: PhotoNotes) {
  const existing = record.form.transportPhotos ?? []
  if (record.photoCount && existing.length !== record.photoCount) throw new Error('该文档的原照片未加载，请重新选择。')
  if (!photos.length || existing.length + photos.length > photoLimit) throw new Error('请核对照片数量。')
  const transportPhotoNotes = appendPhotoNotes(record.form.transportPhotoNotes, notes)
  return { ...record.form, transportPhotos: [...existing, ...photos],
    ...(Object.keys(transportPhotoNotes).length && { transportPhotoNotes }) }
}
