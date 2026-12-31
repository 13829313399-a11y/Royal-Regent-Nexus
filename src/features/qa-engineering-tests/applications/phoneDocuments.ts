import { photoLimit, validNoteLimits, type NoteLimits } from './transportPhotos'

// Only paired phones see these short labels. IDs are random aliases, never
// workbook IDs, paths or report numbers. A revision change retires the alias.
export interface PhoneDocument {
  id: string
  label: string
  limit: number
  noteLimits: NoteLimits
}

export function validPhoneDocuments(value: unknown): value is PhoneDocument[] {
  const ids = new Set<string>()
  return Array.isArray(value) && value.every(doc => {
    if (!doc || typeof doc.id !== 'string' || !/^[a-f0-9-]{36}$/.test(doc.id) || ids.has(doc.id)
      || typeof doc.label !== 'string' || !doc.label.trim() || doc.label.length > 180
      || !Number.isInteger(doc.limit) || doc.limit < 0 || doc.limit > photoLimit
      || !validNoteLimits(doc.noteLimits)) return false
    ids.add(doc.id)
    return true
  })
}
