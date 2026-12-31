import type { ApplicationForm, TransportColumn, testRows } from './application'

export const transportColumns = 'MNOPQRS'
export const transportWidths = [36, 12, 10, 10, 10, 64, 11] as const
export const transportWidth = transportWidths.reduce((a, b) => a + b, 0) * 8
// Rows after the photo area precede its caption. The existing '' anchor
// still means the first row below the caption, before the standard checks.
export const upperPhotoAnchor = 'photoAbove'
export const photoAnchor = 'photo'
export const upperFooterAnchor = 'footerAbove'
export const footerAnchor = 'footer'
// The original footer groups are still used by saved reports at the bottom of the sheet.
export const upperAtButton = 'footerUp'
export const lowerAtButton = 'footerDown'
export const atFooterButton = (after: string) => after === upperAtButton || after === lowerAtButton
const areas = [upperPhotoAnchor, photoAnchor, upperFooterAnchor, footerAnchor] as const
export type TransportArea = typeof areas[number]
const areaAnchors = new Set<string>([...areas, upperAtButton, lowerAtButton])
export const transportChecks = {
  check: '测试前检查',
  size: '包装尺寸 Master Carton Size',
  weight: '包装重量 Master Carton Weight',
}

const transportTests = new Map([
  [36, '投掷 TOY DROP'], [31, '运输（震箱）Vibration Test'], [32, '掷箱（投箱）Carton Drop'],
])
export const transportItemChoices = [transportChecks.size, transportChecks.weight, ...transportTests.values()]
const testKey = /^test:[1-9]\d*$/
export const canDeleteTransportRow = (key: string) =>
  key.startsWith('extra:') || Object.hasOwn(transportChecks, key) || testKey.test(key)

export function validTransportOmissions(keys: unknown, itemIds: Set<number>) {
  return keys === undefined || (Array.isArray(keys) && keys.length === new Set(keys).size
    && keys.every(key => {
      if (typeof key !== 'string') return false
      if (Object.hasOwn(transportChecks, key)) return true
      if (!testKey.test(key)) return false
      const id = Number(key.slice(5))
      // Old records could retain omitted picker defaults after a plan change.
      return itemIds.has(id) || transportTests.has(id)
    }))
}

export type TransportInsert = {
  key: string
  after: string
  item?: string
  extendDown?: true
  // The photo arrows have individual slots. The two footer arrows share one.
  fillsShortcut?: true
}
// An upward extension can put blank rows above the original editable cell.
export type TransportMerge = { rows: string[]; start: TransportColumn; end: TransportColumn; source?: string }
export type TransportSpan = { row: number; col: number; rowspan: number; colspan: number; sourceRow?: number }
type Test = ReturnType<typeof testRows>[number][number]

// Keep inserted rows attached to the preceding standard row, never to a sheet
// coordinate. An unticked test temporarily falls back to its visible predecessor.
export function transportStructure(form: ApplicationForm, plan: Test[]) {
  const selected = new Set(form.items)
  const omitted = new Set(form.transportOmitted)
  const links = new Map<string, Test>()
  // Saved reports without the picker flag retain their original automatic rows.
  const standard = form.transportPickMode ? ['check'] : Object.keys(transportChecks)
  const available = new Map<string, Test>()
  const predecessor = new Map<string, string>()
  const order = (id: number) => id === 31 ? 1 : id === 32 ? 2 : 0
  for (const test of [...plan].sort((a, b) => order(a.id) - order(b.id))) {
    const key = 'test:' + test.id
    if (selected.has(test.id)) {
      const choice = (form.transportPickMode || omitted.has(key)) && transportTests.get(test.id)
      if (choice) available.set(choice, test)
      else links.set(key, test)
      if (!choice || omitted.has(key)) standard.push(key)
    }
    predecessor.set(key, standard[standard.length - 1]!)
  }
  const inserts = new Map<string, TransportInsert[]>()
  const picked = new Map<string, string>()
  for (const { key, after, item, extendDown, fillsShortcut } of form.transportRows ?? []) {
    const anchor = predecessor.get(after) ?? after
    if (!inserts.has(anchor)) inserts.set(anchor, [])
    inserts.get(anchor)!.push({
      key, after: anchor, ...(item && { item }), ...(extendDown && { extendDown }), ...(fillsShortcut && { fillsShortcut }),
    })
    if (item) {
      picked.set(key, item)
      const test = available.get(item)
      const values = form.transport?.[key]
      // Never hide independent measurements, or share one pair across duplicate rows.
      if (test && !values?.N && !values?.S) links.set(key, test)
      available.delete(item)
    }
  }
  const rows: TransportInsert[] = []
  const keys: string[] = []
  const photoIndex = inserts.get(upperPhotoAnchor)?.length ?? 0
  const captionIndex = photoIndex + (inserts.get(photoAnchor)?.length ?? 0)
  for (const after of [upperPhotoAnchor, photoAnchor, '', ...standard, upperAtButton, lowerAtButton, upperFooterAnchor, footerAnchor]) {
    // An omitted default remains an anchor for the independent rows added after it.
    if (after && !areaAnchors.has(after) && !omitted.has(after)) keys.push(after)
    for (const row of inserts.get(after) ?? []) {
      keys.push(row.key)
      rows.push(row)
    }
  }
  const legacyLower = keys.length - (inserts.get(footerAnchor)?.length ?? 0)
  const legacyUpper = legacyLower - (inserts.get(upperFooterAnchor)?.length ?? 0)
  const footerIndex = legacyUpper - (inserts.get(lowerAtButton)?.length ?? 0)
  const upperFooterIndex = footerIndex - (inserts.get(upperAtButton)?.length ?? 0)
  const boundaries = [photoIndex, captionIndex, upperFooterIndex, footerIndex, legacyUpper, legacyLower]

  // Re-evaluate the range when an item moves or a linked cover field changes.
  // A merge can only hide empty cells and their generated default captions.
  const positions = new Map(keys.map((key, i) => [key, i]))
  const merges: TransportMerge[] = []
  const spans: TransportSpan[] = []
  const occupied = new Set<number>()
  for (const { rows: range, start, end, source } of form.transportMerges ?? []) {
    const row = positions.get(range[0]!)
    const col = transportColumns.indexOf(start)
    const last = transportColumns.indexOf(end)
    if (row === undefined || col < 0 || last < col || (range.length === 1 && col === last)) continue
    const owner = source === undefined ? 0 : range.indexOf(source)
    if (owner < 0 || range.slice(0, owner).some(key => !key.startsWith('extra:'))) continue
    if (boundaries.some(boundary => row < boundary && row + range.length > boundary)) continue
    const cells: number[] = []
    const safe = range.every((key, offset) => {
      if (keys[row + offset] !== key) return false
      const test = links.get(key)
      for (let i = col; i <= last; i++) {
        const cell = (row + offset) * transportColumns.length + i
        if (occupied.has(cell)) return false
        cells.push(cell)
        const field = transportColumns[i] as TransportColumn
        if (form.transport?.[key]?.splits?.[field]?.length) return false
        if (offset === owner && i === col) continue
        if (field === 'M' && (picked.has(key) || (form.transportPickMode && key === 'check')
          || (test?.other && form[test.other].trim()))) return false
        const value = test && field === 'N' ? form.samples[test.sample]
          : test && field === 'S' ? form.results[test.result] : form.transport?.[key]?.[field]
        if (value?.trim()) return false
      }
      return true
    })
    if (!safe) continue
    cells.forEach(cell => occupied.add(cell))
    merges.push({ rows: [...range], start, end, ...(owner && { source }) })
    spans.push({ row, col, rowspan: range.length, colspan: last - col + 1, ...(owner && { sourceRow: row + owner }) })
  }
  return { keys, links, rows, picked, merges, spans, photoIndex, captionIndex, upperFooterIndex, footerIndex, legacyUpper, legacyLower, boundaries }
}

export function validTransportRows(rows: TransportInsert[] | undefined, itemIds: Set<number>) {
  if (rows === undefined) return true
  if (!Array.isArray(rows)) return false
  const seen = new Set<string>()
  const filled = new Set<string>()
  for (const row of rows) {
    if (!row || typeof row.key !== 'string' || !/^extra:[1-9]\d*$/.test(row.key)
      || !Number.isSafeInteger(Number(row.key.slice(6))) || seen.has(row.key)) return false
    if (typeof row.after !== 'string' || (row.after && !areaAnchors.has(row.after) && !Object.hasOwn(transportChecks, row.after)
      && (!testKey.test(row.after) || !itemIds.has(Number(row.after.slice(5)))))) return false
    if (row.extendDown !== undefined && (row.extendDown !== true
      || (row.after !== upperPhotoAnchor && row.after !== upperFooterAnchor))) return false
    if (row.fillsShortcut !== undefined) {
      const slot = atFooterButton(row.after) ? footerAnchor : row.after
      if (row.fillsShortcut !== true || filled.has(slot)
        || (!atFooterButton(row.after) && row.after !== upperPhotoAnchor && row.after !== photoAnchor)) return false
      filled.add(slot)
    }
    seen.add(row.key)
  }
  return !rows.some(row => atFooterButton(row.after)) || filled.has(footerAnchor)
}

export function validTransportMerges(form: ApplicationForm, plan: Test[]) {
  const merges = form.transportMerges
  if (merges === undefined) return true
  return Array.isArray(merges) && merges.every(m => m && Array.isArray(m.rows) && m.rows.length
    && m.rows.every((key: unknown) => typeof key === 'string')
    && (m.source === undefined || typeof m.source === 'string' && m.rows.includes(m.source))
    && typeof m.start === 'string' && /^[M-S]$/.test(m.start)
    && typeof m.end === 'string' && /^[M-S]$/.test(m.end))
    && transportStructure(form, plan).merges.length === merges.length
}
