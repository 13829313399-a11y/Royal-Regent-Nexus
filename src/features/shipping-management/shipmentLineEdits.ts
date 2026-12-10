import { toRaw } from 'vue'

export function createShipmentLineEdits<Field extends 'tradingHouse' | 'tradingCompany' | 'brand'>(field: Field) {
  type Line = Partial<Record<Field, string>>
  const edited = new WeakSet<Line>()

  function markEdited(line: Line) {
    edited.add(toRaw(line))
  }

  function edit(line: Line, value: string) {
    line[field] = value
    markEdited(line)
  }

  function applyHeader(lines: readonly Line[], previous: string | undefined, value: string) {
    // Omit the previous value when the header should replace imported values too.
    for (const line of lines) {
      if (!edited.has(toRaw(line)) && (previous === undefined || !line[field] || line[field] === previous)) line[field] = value
    }
  }

  function fromSchedule(line: Line, value: string) {
    return edited.has(toRaw(line)) ? (line[field] ?? '') : value
  }

  function retainEdit<T extends Line>(line: Line, replacement: T): T {
    if (edited.has(toRaw(line))) edit(replacement, line[field] ?? '')
    return replacement
  }

  return { edit, markEdited, applyHeader, fromSchedule, retainEdit }
}
