import type { QaEngineeringTest } from '../types'

export const workbookRecordPrefix = 'rr.qa.workbook.v1:'

export function loadWorkbookRecords(base: QaEngineeringTest[]) {
  const saved: QaEngineeringTest[] = []
  for (let i = 0; i < window.localStorage.length; i++) {
    const key = window.localStorage.key(i)
    if (!key?.startsWith(workbookRecordPrefix)) continue
    const value = window.localStorage.getItem(key)
    if (value) saved.push(JSON.parse(value))
  }
  const ids = new Set(saved.map(record => record.id))
  return [...saved, ...base.filter(record => !record.epWorkbookId && !ids.has(record.id))]
}

export function persistWorkbookChanges(before: QaEngineeringTest[], after: QaEngineeringTest[]) {
  const previous = new Map(before.filter(row => row.epWorkbookId).map(row => [row.epWorkbookId, row]))
  for (const record of after) {
    const id = record.epWorkbookId
    if (!id) continue
    if (previous.get(id) !== record) window.localStorage.setItem(workbookRecordPrefix + id, JSON.stringify(record))
    previous.delete(id)
  }
  for (const id of previous.keys()) window.localStorage.removeItem(workbookRecordPrefix + id)
}
