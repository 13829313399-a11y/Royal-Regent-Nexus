import type { WorkSheet } from 'xlsx'
import { numToChinese } from '../../utils/poNumber'
// Render the same approved worksheet used by Excel. DOM text nodes keep supplier and item text inert.
export async function printContractSheet(sheet: WorkSheet, authorize: () => Promise<boolean>) {
  const { utils } = await import('xlsx')
  const range = utils.decode_range(sheet['!ref'] || 'A1:J1'),
    merges = sheet['!merges'] || []
  const frame = document.createElement('iframe')
  frame.title = '采购合同打印'
  frame.style.cssText = 'position:fixed;left:-200vw;width:297mm;height:210mm;border:0'
  document.body.appendChild(frame)
  const doc = frame.contentDocument,
    win = frame.contentWindow
  if (!doc || !win) {
    frame.remove()
    throw new Error('无法打开合同打印视图')
  }
  const style = doc.createElement('style')
  style.textContent =
    '@page{size:A4 landscape;margin:9mm}*{box-sizing:border-box;color:#000!important;background:white!important;box-shadow:none!important;animation:none!important}body{margin:0;font:10pt "Microsoft YaHei",sans-serif}table{width:100%;border-collapse:collapse;table-layout:fixed}td{border:1px solid #333;padding:1.2mm;overflow-wrap:anywhere;white-space:pre-wrap}tr{break-inside:avoid}'
  doc.head.appendChild(style)
  doc.title = '采购合同'
  const table = doc.createElement('table'),
    cols = doc.createElement('colgroup')
  for (let c = 0; c < 10; c++) {
    const col = doc.createElement('col')
    const size = sheet['!cols']?.[c]
    if (size?.wch) col.style.width = size.wch + 'ch'
    cols.appendChild(col)
  }
  table.appendChild(cols)
  for (let r = 0; r <= range.e.r; r++) {
    const tr = table.insertRow()
    for (let c = 0; c < 10; c++) {
      const span = merges.find((m) => m.s.r <= r && m.e.r >= r && m.s.c <= c && m.e.c >= c)
      if (span && (span.s.r !== r || span.s.c !== c)) continue
      const cell = tr.insertCell()
      if (span) {
        cell.rowSpan = span.e.r - r + 1
        cell.colSpan = Math.min(9, span.e.c) - c + 1
      }
      const data = sheet[utils.encode_cell({ r, c })]
      // The browser's SheetJS formatter cannot render WPS's DBNum2 currency format.
      if (c === 6 && sheet[`E${r + 1}`]?.v === '大写' && data?.t === 'n') {
        const words = numToChinese(data.v)
        cell.textContent = (data.v < 0 ? '负' : '') + words + (words.endsWith('角') ? '整' : '')
      } else cell.textContent = data ? utils.format_cell(data) : ''
    }
  }
  doc.body.appendChild(table)
  if (!(await authorize())) {
    frame.remove()
    return
  }
  win.addEventListener('afterprint', () => frame.remove(), { once: true })
  try {
    win.focus()
    win.print()
  } catch (e) {
    frame.remove()
    throw e
  }
}
