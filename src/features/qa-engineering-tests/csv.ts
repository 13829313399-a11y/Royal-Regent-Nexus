export function csvCell(value: string): string {
  return `"${value.replaceAll('"', '""')}"`
}

export function buildCsv(rows: readonly (readonly string[])[]): string {
  return rows.map(row => row.map(csvCell).join(',')).join('\r\n')
}

/** Minimal RFC 4180 parser for the demo CSV import (comma, quotes, CRLF). */
export function parseCsv(text: string): string[][] {
  const rows: string[][] = []
  let row: string[] = []
  let cell = ''
  let quoted = false

  for (let index = 0; index < text.length; index += 1) {
    const character = text[index]!
    if (quoted) {
      if (character === '"') {
        if (text[index + 1] === '"') {
          cell += '"'
          index += 1
        } else {
          quoted = false
        }
      } else {
        cell += character
      }
      continue
    }
    if (character === '"') {
      quoted = true
    } else if (character === ',') {
      row.push(cell)
      cell = ''
    } else if (character === '\n') {
      row.push(cell)
      rows.push(row)
      row = []
      cell = ''
    } else if (character !== '\r') {
      cell += character
    }
  }

  if (cell.length || row.length) {
    row.push(cell)
    rows.push(row)
  }

  return rows.filter(cells => cells.some(value => value.trim() !== ''))
}
