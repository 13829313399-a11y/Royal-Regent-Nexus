import type { BulkTruckLine, CabinetSharedField, LoadingHeader, LoadingLine, TruckSharedField } from '@/api/shippingMail'
import { newId } from './ids'

export const sharedLabels = { contract: '合同号', country: '目的国', so: 'SO', remark: '备注', extraRemark: '备注2' } as const
export type SharedField = CabinetSharedField | TruckSharedField
type MergeLine = { sharedCells?: Partial<Record<SharedField, string>>; blankAfter?: boolean; source?: LoadingLine['source'] }
export type CellRange = { first: number; last: number }
export type CabinetCell = CellRange & { span: number; sourceCountry?: string }
export type CellSelection = CellRange & { value: string }

export function rangeLabel({ first, last }: CellRange) {
  return first === last ? `第${first + 1}行` : `第${first + 1}–${last + 1}行`
}

// A saved sheet predating per-row remarks has just one cabinet-wide value.
export function usesWholeRemark(lines: LoadingLine[], header?: LoadingHeader) {
  return !!header?.remark && lines.every(line => line.cabinetRemark === undefined)
}

export function cellValue(line: LoadingLine | BulkTruckLine, field: SharedField, cell: CabinetCell, header?: LoadingHeader) {
  if (!('tradingCompany' in line)) return line[field] || ''
  if (field === 'so') return line.so ?? line.source?.so ?? ''
  if (field === 'remark') return line.cabinetRemark ?? header?.remark ?? ''
  if (field === 'extraRemark') return line.extraRemark ?? ''
  if (field === 'country') return line.country?.trim() || cell.sourceCountry || (!line.mailCargo && header?.destinationCountry) || ''
  return line.contract || header?.contractNo || ''
}

// Keep group identity on the lines so deleting a row cannot shift a merge onto another item.
export function columnCells(lines: MergeLine[], field: SharedField, wholeRemark = false) {
  const result: CabinetCell[] = []
  for (let first = 0; first < lines.length;) {
    const key = lines[first]!.sharedCells?.[field]
    let last = first
    let span = 1
    while (last + 1 < lines.length && (wholeRemark || (key && key === lines[last + 1]!.sharedCells?.[field]))) {
      span += lines[last]!.blankAfter ? 2 : 1
      last++
    }
    const cell: CabinetCell = { first, last, span }
    for (let i = first; i <= last; i++) {
      // Clearing a shared input must leave a single fallback, even across different source orders.
      if (field === 'country') cell.sourceCountry ||= lines[i]!.source?.country?.trim()
      result.push(cell)
    }
    first = last + 1
  }
  return result
}

export function cabinetCells(lines: LoadingLine[], wholeRemark: boolean) {
  return {
    contract: columnCells(lines, 'contract'),
    country: columnCells(lines, 'country'),
    remark: columnCells(lines, 'remark', wholeRemark),
    extraRemark: columnCells(lines, 'extraRemark'),
    so: columnCells(lines, 'so'),
  }
}

// A spacer that crosses a rowspan must skip the occupied columns.
export function spacerWidths(cells: ReturnType<typeof cabinetCells>, index: number, columns: number, extraRemark: boolean) {
  if (columns === 18) return [columns]
  const base = columns - Number(extraRemark)
  const occupied = [
    cells.contract[index]!.last > index && 2,
    cells.country[index]!.last > index && base - 12,
    cells.remark[index]!.last > index && base - 6,
    extraRemark && cells.extraRemark[index]!.last > index && columns - 6,
    cells.so[index]!.last > index && columns - 3,
  ]
  return freeWidths(occupied, columns)
}

export function freeWidths(occupied: (number | false)[], columns: number) {
  const widths: number[] = []
  let start = 0
  for (const col of occupied) {
    if (col === false) continue
    if (col > start) widths.push(col - start)
    start = col + 1
  }
  widths.push(columns - start)
  return widths
}

export function setCellGroup(lines: MergeLine[], field: SharedField, range: CellRange, merge: boolean) {
  const { first, last } = range
  const id = merge ? newId() : undefined
  for (let i = first; i <= last; i++) {
    const line = lines[i]!
    const groups = { ...line.sharedCells }
    if (id) groups[field] = id
    else delete groups[field]
    if (Object.keys(groups).length) line.sharedCells = groups
    else delete line.sharedCells
  }
}

export function retainSharedCells(line: LoadingLine, replacement: LoadingLine) {
  if (line.sharedCells) replacement.sharedCells = { ...line.sharedCells }
  if (line.sharedCells?.contract) replacement.contract = line.contract
  if (line.sharedCells?.country) replacement.country = line.country
  if (line.cabinetRemark !== undefined) replacement.cabinetRemark = line.cabinetRemark
  if (line.extraRemark !== undefined) replacement.extraRemark = line.extraRemark
  if (line.so !== undefined || line.source?.so || line.sharedCells?.so) replacement.so = line.so ?? line.source?.so ?? ''
  return replacement
}

// Cancellation keeps the draft editable, but neither the text nor its merge belongs to the saved sheet.
export function exportLine<T extends LoadingLine | BulkTruckLine>(line: T, includeExtraRemark?: boolean): T {
  if (includeExtraRemark === true || (line.extraRemark === undefined && !line.sharedCells?.extraRemark)) return line
  const copy = { ...line }
  delete copy.extraRemark
  if (copy.sharedCells?.extraRemark) {
    copy.sharedCells = { ...copy.sharedCells }
    delete copy.sharedCells.extraRemark
    if (!Object.keys(copy.sharedCells).length) delete copy.sharedCells
  }
  return copy
}

// Keep a summary for consumers of the legacy header. The v4 workbook prints per-line notes.
export function cabinetRemark(lines: LoadingLine[], original?: string) {
  if (!lines.some(line => line.cabinetRemark !== undefined)) return original
  const values = lines.map(line => line.cabinetRemark?.trim() || '')
  if (values.every(value => value === values[0])) return values[0] || ''
  const notes: string[] = []
  for (let first = 0; first < values.length;) {
    const value = values[first]
    let last = first
    while (last + 1 < values.length && values[last + 1] === value) last++
    if (value) notes.push(rangeLabel({ first, last }) + ' ' + value)
    first = last + 1
  }
  return notes.join(' / ')
}
