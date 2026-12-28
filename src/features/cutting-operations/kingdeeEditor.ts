import type { KingdeeLine, KingdeeStyle } from './bomImportApi'

export type EditableLine = KingdeeLine & { key: number; deleted: boolean; original?: KingdeeLine }
export type EditableStyle = { source: KingdeeStyle; chosen: boolean; rows: EditableLine[] }

export function openStyle(source: KingdeeStyle): EditableStyle {
  return { source, chosen: !source.exists,
    rows: source.lines.map(original => ({ ...original, original, key: original.row, deleted: false })) }
}
export function adjustment(line: EditableLine) {
  const { row, deleted, department, part, quantity, unit, material_id, version, original } = line
  if (deleted) return row ? { row, deleted } : null
  if (original && !material_id && !line.source_row && original.quantity === quantity && original.unit === unit &&
    original.department === department && original.part === part) return null
  return { row, department, part, quantity, unit, source_row: line.source_row, material_id, material_version: version }
}
export function selectionOf(styles: EditableStyle[]) {
  return JSON.stringify(styles.filter(s => s.chosen).map(s => ({
    code: s.source.code, edits: s.rows.map(adjustment).filter(Boolean),
  })))
}
export function uncovered(style: EditableStyle) {
  const covered = new Set(style.rows.filter(l => !l.deleted && l.department === '裁床').map(l => l.part))
  return style.source.parts.filter(p => !covered.has(p.code))
}
export function totals(style: EditableStyle) {
  const sums = new Map<string, bigint>()
  for (const line of style.rows) {
    if (line.deleted || line.department !== '裁床') continue
    const [whole, fraction = ''] = line.quantity.split('.')
    const value = BigInt(whole + fraction.padEnd(6, '0'))
    sums.set(line.unit, (sums.get(line.unit) ?? 0n) + value)
  }
  return [...sums].map(([unit, value]) => {
    const digits = String(value).padStart(7, '0')
    return (digits.slice(0, -6) + '.' + digits.slice(-6)).replace(/\.?0+$/, '') + ' ' + unit + '／套'
  }).join(' · ') || '无裁床用料'
}
