import { strToU8, zipSync } from 'fflate'
/** Explicit text cells preserve business codes and prevent spreadsheet formula evaluation. */
const esc = (s: string) =>
  s
    .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F]/g, '')
    .replace(/[&<>"']/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&apos;' })[ch]!)
type Cell = string | { number: string } | null | undefined
function column(n: number) {
  let out = ''
  for (n++; n; n = Math.floor((n - 1) / 26)) out = String.fromCharCode(65 + ((n - 1) % 26)) + out
  return out
}
type Sheet = { headers: string[]; rows: Cell[][]; name: string }
function sheetXml(headers: string[], rows: Cell[][]) {
  const rr: Cell[][] = [headers, ...rows]
  const cells = rr
    .map(
      (row, i) =>
        '<row r="' +
        (i + 1) +
        '">' +
        row
          .map((val, j) => {
            const ref = column(j) + (i + 1)
            // A historical paper may omit the other party, line or reference. Keep its column blank.
            if (val == null || (typeof val === 'object' && val.number == null)) return '<c r="' + ref + '"/>'
            if (typeof val !== 'string' && /^-?\d+(?:\.\d+)?$/.test(val.number))
              return '<c r="' + ref + '"><v>' + val.number + '</v></c>'
            const t = typeof val === 'string' ? val : val.number
            return '<c r="' + ref + '" t="inlineStr"><is><t xml:space="preserve">' + esc(String(t)) + '</t></is></c>'
          })
          .join('') +
        '</row>',
    )
    .join('')
  return (
    '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols><col min="1" max="' +
    headers.length +
    '" width="21" customWidth="1"/></cols><sheetData>' +
    cells +
    '</sheetData><autoFilter ref="A1:' +
    column(headers.length - 1) +
    rr.length +
    '"/></worksheet>'
  )
}
export function semiWorkbook(headers: string[], rows: Cell[][], sheet: string, summary?: Sheet) {
  const ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
  const rel = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
  const pkg = 'http://schemas.openxmlformats.org/package/2006/relationships'
  const sheets: Sheet[] = [{ headers, rows, name: sheet }, ...(summary ? [summary] : [])]
  const files: Record<string, string> = {
    '[Content_Types].xml':
      '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>' +
      sheets
        .map(
          (_, i) =>
            '<Override PartName="/xl/worksheets/sheet' +
            (i + 1) +
            '.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>',
        )
        .join('') +
      '</Types>',
    '_rels/.rels':
      '<Relationships xmlns="' +
      pkg +
      '"><Relationship Id="rId1" Type="' +
      rel +
      '/officeDocument" Target="xl/workbook.xml"/></Relationships>',
    'xl/workbook.xml':
      '<workbook xmlns="' +
      ns +
      '" xmlns:r="' +
      rel +
      '"><sheets>' +
      sheets
        .map((s, i) => '<sheet name="' + esc(s.name) + '" sheetId="' + (i + 1) + '" r:id="rId' + (i + 1) + '"/>')
        .join('') +
      '</sheets></workbook>',
    'xl/_rels/workbook.xml.rels':
      '<Relationships xmlns="' +
      pkg +
      '">' +
      sheets
        .map(
          (_, i) =>
            '<Relationship Id="rId' +
            (i + 1) +
            '" Type="' +
            rel +
            '/worksheet" Target="worksheets/sheet' +
            (i + 1) +
            '.xml"/>',
        )
        .join('') +
      '</Relationships>',
  }
  sheets.forEach((s, i) => (files['xl/worksheets/sheet' + (i + 1) + '.xml'] = sheetXml(s.headers, s.rows)))
  return zipSync(
    Object.fromEntries(
      Object.entries(files).map(([k, v]) => [
        k,
        strToU8('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' + v),
      ]),
    ),
  )
}
export function downloadSemiWorkbook(
  headers: string[],
  rows: Cell[][],
  sheet: string,
  filename: string,
  summary?: Sheet,
) {
  const bytes = semiWorkbook(headers, rows, sheet, summary)
  const url = URL.createObjectURL(
    new Blob([new Uint8Array(bytes)], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' }),
  )
  const a = document.createElement('a')
  a.href = url
  a.download = filename + '.xlsx'
  document.body.append(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 5000)
}
