import type { CartonImportPreviewRow } from '@/api/cartonProcurement'

export function hasMotherClue(row: CartonImportPreviewRow) {
  return Boolean(row.mother_hint || row.split_source || row.note?.includes('拆单'))
}

export function hasPauseClue(row: CartonImportPreviewRow) {
  return row.note?.includes('暂停') ?? false
}

export function hasSchedulePurchaseRisk(row: CartonImportPreviewRow) {
  return hasPauseClue(row) || hasMotherClue(row)
}

export function scheduleAmount(value: string) {
  return value.replace(/(\.\d*?[1-9])0+$|\.0+$/, '$1')
}
